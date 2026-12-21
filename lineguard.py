#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LineGuard: 代码行数与规范 lint，支持一键安装、pre-commit 拦截与保存监听。"""
from __future__ import annotations

import argparse, ctypes, hashlib, json, os, re, shlex, shutil, subprocess, sys, time
from ctypes import wintypes

VERSION = "1.0.0"
CONFIG_NAME = ".lineguard.json"
STATE_DIR = ".lineguard"
HOOK_MARK = "# LineGuard pre-commit hook"
OLD_HOOK_NAME = "pre-commit.lineguard.bak"
DEFAULT_MAX_LINES = 1000
WATCH_INTERVAL = 1.0
_BG_PROCS = []
DEFAULT_EXTENSIONS = (
    ".py .pyw .js .jsx .ts .tsx .mjs .cjs .java .kt .kts .scala .groovy "
    ".c .h .cc .cpp .cxx .hpp .hh .cs .go .rs .rb .php .swift .m .mm "
    ".sh .bash .zsh .ps1 .psm1 .bat .cmd .sql .r .lua .pl .pm .vue .svelte "
    ".css .scss .less .sass .html .htm .xml .json .yml .yaml .toml .ini .cfg "
    ".cmake .gradle .dart .ex .exs .erl .hs .clj .fs .fsx .vb .pas"
).split()
DEFAULT_EXCLUDE_DIRS = (
    ".git .lineguard node_modules vendor dist build target venv .venv env .env "
    "__pycache__ .tox .mypy_cache .pytest_cache .idea .vs .gradle coverage .next out bin obj"
).split()
CONFLICT_RE = re.compile(r"^(<{7}|={7}|>{7}|\|{7})(\s|$)")
BUILTIN_RULE_KEYS = ("max_lines", "conflict_markers", "trailing_whitespace", "final_newline")

def _utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except Exception:
            pass

def is_windows():
    return os.name == "nt"

def is_frozen():
    return bool(getattr(sys, "frozen", False))

def self_argv():
    if is_frozen():
        return [os.path.abspath(sys.executable)]
    return [sys.executable, os.path.abspath(__file__)]

def program_dir():
    return os.path.dirname(os.path.abspath(sys.executable if is_frozen() else __file__))

def norm_path(path):
    path = os.path.abspath(os.path.expandvars(os.path.expanduser(str(path))))
    if is_windows():
        path = os.path.normcase(path)
    return path.rstrip("\\/") or path

def eprint(*args):
    print(*args, file=sys.stderr)

class GuardError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code

def _desktop_candidates():
    found = []
    if is_windows():
        try:
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            for csidl in (0x10, 0):
                if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0:
                    found.append(buf.value)
        except Exception:
            pass
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            )
            try:
                val, _ = winreg.QueryValueEx(key, "Desktop")
                found.append(os.path.expandvars(val))
            finally:
                winreg.CloseKey(key)
        except Exception:
            pass
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    extras = [os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Desktop"),
              os.path.join(home, "OneDrive", "桌面")]
    for env_name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        base = os.environ.get(env_name)
        if base:
            extras.extend([os.path.join(base, "Desktop"), os.path.join(base, "桌面")])
    found.extend(extras)
    result, seen = [], set()
    for item in found:
        if item:
            n = norm_path(item)
            if n not in seen:
                seen.add(n)
                result.append(n)
    return result

def is_drive_root(path):
    raw = os.path.abspath(path)
    drive, tail = os.path.splitdrive(raw)
    if drive and tail in ("\\", "/", ""):
        return True
    drive, tail = os.path.splitdrive(norm_path(path))
    return bool(drive) and tail in ("\\", "/", "")

def is_unc_root(path):
    raw = os.path.abspath(path).replace("/", "\\")
    if not raw.startswith("\\\\"):
        raw = str(path).replace("/", "\\")
        if not raw.startswith("\\\\"):
            return False
    parts = [p for p in raw.rstrip("\\").split("\\") if p]
    return len(parts) <= 2

def is_desktop_itself(path):
    return norm_path(path) in set(_desktop_candidates())

def validate_install_root(path):
    if not path or not str(path).strip():
        raise GuardError("安装路径为空")
    abs_path = os.path.abspath(path)
    if not os.path.isdir(abs_path):
        raise GuardError("安装路径不存在或不是目录: %s" % abs_path)
    if is_drive_root(abs_path):
        raise GuardError("拒绝安装到磁盘根目录: %s" % abs_path)
    if is_unc_root(abs_path):
        raise GuardError("拒绝安装到 UNC 共享根目录: %s" % abs_path)
    if is_desktop_itself(abs_path):
        raise GuardError("拒绝安装到桌面目录本身: %s（允许桌面下的子文件夹）" % abs_path)
    return abs_path

def is_admin():
    if not is_windows():
        return bool(getattr(os, "geteuid", lambda: 1)() == 0)
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False

class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
    ]

def elevate_and_wait(extra_args):
    if not is_windows():
        raise GuardError("当前系统不支持 UAC 提权")
    if is_frozen():
        file_, params = os.path.abspath(sys.executable), subprocess.list2cmdline(extra_args)
    else:
        file_ = sys.executable
        params = subprocess.list2cmdline([os.path.abspath(__file__)] + list(extra_args))
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040
    info.lpVerb = "runas"
    info.lpFile = file_
    info.lpParameters = params
    info.lpDirectory = program_dir()
    info.nShow = 1
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        err = ctypes.GetLastError()
        raise GuardError("UAC 提权被取消或失败，安装已中止" if err in (1223, 5)
                         else "无法请求管理员权限 (WinError %s)" % err)
    if not info.hProcess:
        raise GuardError("提权进程未能启动")
    ctypes.windll.kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(info.hProcess)
    return int(code.value)

def _icacls(args):
    proc = subprocess.run(["icacls"] + args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        detail = ((proc.stdout or "") + (proc.stderr or "")).strip()
        raise GuardError("ACL 设置失败: icacls %s\n%s" % (" ".join(args), detail))
    return proc

def apply_acl(path):
    if not os.path.exists(path):
        return
    is_dir = os.path.isdir(path)
    oi = "(OI)(CI)" if is_dir else ""
    _icacls([path, "/inheritance:r"])
    names = ["Everyone", "Authenticated Users", "Users"]
    user = os.environ.get("USERNAME")
    domain = os.environ.get("USERDOMAIN")
    if user:
        names.append(user)
        if domain:
            names.append("%s\\%s" % (domain, user))
    for name in names:
        subprocess.run(["icacls", path, "/remove:g", name], capture_output=True)
        subprocess.run(["icacls", path, "/remove:d", name], capture_output=True)
    _icacls([path, "/grant:r", "Administrators:%sF" % oi, "SYSTEM:%sF" % oi, "Users:%sRX" % oi])
    proc = subprocess.run(["icacls", path, "/setowner", "Administrators"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        detail = ((proc.stdout or "") + (proc.stderr or "")).strip()
        raise GuardError("ACL 设置失败: 无法将所有者改为 Administrators\n%s" % detail)
    _icacls([path, "/setintegritylevel", "(OI)(CI)High" if is_dir else "High"])

def reset_acl(path, recursive=True):
    if not os.path.exists(path):
        return
    args_reset = [path, "/reset", "/C"]
    args_grant_tail = ["/C"]
    if recursive:
        args_reset.append("/T")
        args_grant_tail.append("/T")
    subprocess.run(["icacls"] + args_reset, capture_output=True)
    subprocess.run(["icacls", path, "/remove:d", "Users"], capture_output=True)
    user = os.environ.get("USERNAME") or "Users"
    subprocess.run(["icacls", path, "/grant", "%s:(F)" % user] + args_grant_tail, capture_output=True)
    level = "(OI)(CI)Medium" if os.path.isdir(path) else "Medium"
    args_il = [path, "/setintegritylevel", level, "/C"]
    if recursive:
        args_il.append("/T")
    subprocess.run(["icacls"] + args_il, capture_output=True)

def find_hook_path(root):
    if not is_git_repo(root):
        return None
    proc = run_git(root, ["rev-parse", "--git-path", "hooks"])
    if proc.returncode != 0:
        return None
    hooks = proc.stdout.decode("utf-8", "replace").strip()
    if not os.path.isabs(hooks):
        hooks = os.path.join(root, hooks)
    return os.path.join(os.path.abspath(hooks), "pre-commit")

def protected_paths(root):
    paths = [os.path.join(root, CONFIG_NAME), os.path.join(root, STATE_DIR),
             os.path.join(root, "LineGuard.exe")]
    if is_frozen():
        paths.append(os.path.abspath(sys.executable))
    hook = find_hook_path(root)
    if hook:
        paths.append(hook)
        bak = os.path.join(os.path.dirname(hook), OLD_HOOK_NAME)
        if os.path.exists(bak):
            paths.append(bak)
    state = os.path.join(root, STATE_DIR)
    if os.path.isdir(state):
        for dirpath, _dirs, filenames in os.walk(state):
            paths.append(dirpath)
            paths.extend(os.path.join(dirpath, name) for name in filenames)
    uniq, seen = [], set()
    for p in paths:
        n = norm_path(p)
        if n not in seen and os.path.exists(p):
            seen.add(n)
            uniq.append(p)
    return uniq

def default_config():
    return {
        "max_lines": DEFAULT_MAX_LINES,
        "include_extensions": list(DEFAULT_EXTENSIONS),
        "exclude_dirs": list(DEFAULT_EXCLUDE_DIRS),
        "exclude_files": [CONFIG_NAME],
        "rules": {k: True for k in BUILTIN_RULE_KEYS},
        "regex_rules": [],
        "external_commands": [],
    }

def config_path(root):
    return os.path.join(root, CONFIG_NAME)

def write_config(root, cfg):
    with open(config_path(root), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

def load_config(root, create_if_missing=False):
    path = config_path(root)
    if not os.path.isfile(path):
        if create_if_missing:
            cfg = default_config()
            write_config(root, cfg)
            return cfg
        return default_config()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except json.JSONDecodeError as exc:
        raise GuardError("配置文件 JSON 非法: %s (%s)" % (path, exc))
    except OSError as exc:
        raise GuardError("无法读取配置文件: %s (%s)" % (path, exc))
    if not isinstance(raw, dict):
        raise GuardError("配置文件必须是 JSON 对象: %s" % path)
    return merge_config(raw)

def _norm_ext(ext):
    ext = ext.lower()
    return ext if ext.startswith(".") else "." + ext

def merge_config(raw):
    cfg = default_config()
    if "max_lines" in raw:
        try:
            cfg["max_lines"] = int(raw["max_lines"])
        except (TypeError, ValueError):
            raise GuardError("max_lines 必须是整数")
        if cfg["max_lines"] < 1:
            raise GuardError("max_lines 必须 >= 1")
        if cfg["max_lines"] > DEFAULT_MAX_LINES:
            raise GuardError("max_lines 不能超过硬上限 %d" % DEFAULT_MAX_LINES)
    for key in ("include_extensions", "exclude_dirs", "exclude_files"):
        if key in raw:
            if not isinstance(raw[key], list) or not all(isinstance(x, str) for x in raw[key]):
                raise GuardError("%s 必须是字符串数组" % key)
            cfg[key] = list(raw[key])
    cfg["include_extensions"] = [_norm_ext(e) for e in cfg["include_extensions"]]
    if "rules" in raw:
        if not isinstance(raw["rules"], dict):
            raise GuardError("rules 必须是对象")
        for key in BUILTIN_RULE_KEYS:
            if key in raw["rules"]:
                cfg["rules"][key] = bool(raw["rules"][key])
    cfg["regex_rules"] = []
    if "regex_rules" in raw:
        if not isinstance(raw["regex_rules"], list):
            raise GuardError("regex_rules 必须是数组")
        for i, rule in enumerate(raw["regex_rules"]):
            if not isinstance(rule, dict):
                raise GuardError("regex_rules[%d] 必须是对象" % i)
            rid = str(rule.get("id") or "regex_%d" % (i + 1))
            pattern = rule.get("pattern")
            if not isinstance(pattern, str) or not pattern:
                raise GuardError("正则规则 %s 缺少 pattern" % rid)
            try:
                cre = re.compile(pattern)
            except re.error as exc:
                raise GuardError("正则规则 %s 非法: %s" % (rid, exc))
            exts = rule.get("extensions")
            if exts is not None and (not isinstance(exts, list) or not all(isinstance(x, str) for x in exts)):
                raise GuardError("正则规则 %s 的 extensions 必须是字符串数组" % rid)
            cfg["regex_rules"].append({
                "id": rid, "pattern": pattern, "regex": cre,
                "message": str(rule.get("message") or "匹配自定义正则规则"),
                "extensions": [_norm_ext(e) for e in exts] if exts else None,
            })
    cfg["external_commands"] = []
    if "external_commands" in raw:
        if not isinstance(raw["external_commands"], list):
            raise GuardError("external_commands 必须是数组")
        for i, item in enumerate(raw["external_commands"]):
            cfg["external_commands"].append(normalize_external(item, i))
    return cfg

def normalize_external(item, index):
    if isinstance(item, str):
        if not item.strip():
            raise GuardError("external_commands[%d] 为空" % index)
        return {"id": "external_%d" % (index + 1), "command": item.strip(), "extensions": None}
    if not isinstance(item, dict):
        raise GuardError("external_commands[%d] 必须是字符串或对象" % index)
    cid = str(item.get("id") or "external_%d" % (index + 1))
    command = item.get("command")
    if isinstance(command, list):
        if not command or not all(isinstance(x, str) for x in command):
            raise GuardError("外部命令 %s 的 command 数组非法" % cid)
    elif not (isinstance(command, str) and command.strip()):
        raise GuardError("外部命令 %s 缺少 command" % cid)
    exts = item.get("extensions")
    if exts is not None:
        if not isinstance(exts, list) or not all(isinstance(x, str) for x in exts):
            raise GuardError("外部命令 %s 的 extensions 必须是字符串数组" % cid)
        exts = [_norm_ext(e) for e in exts]
    return {"id": cid, "command": command, "extensions": exts}

def run_git(root, args):
    try:
        return subprocess.run(["git", "-C", root] + list(args), capture_output=True)
    except (FileNotFoundError, OSError):
        class _MissingGit(object):
            returncode, stdout, stderr = 127, b"", b"git not found"
        return _MissingGit()

def is_git_repo(root):
    proc = run_git(root, ["rev-parse", "--is-inside-work-tree"])
    return proc.returncode == 0 and proc.stdout.decode("utf-8", "replace").strip() == "true"

def staged_code_files(root):
    proc = run_git(root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"])
    if proc.returncode != 0:
        raise GuardError("无法读取 git 暂存区")
    return [n for n in proc.stdout.decode("utf-8", "replace").split("\0") if n]

def read_staged_bytes(root, relpath):
    proc = run_git(root, ["show", ":%s" % relpath.replace("\\", "/")])
    if proc.returncode != 0:
        raise GuardError("无法读取暂存文件: %s" % relpath)
    return proc.stdout

def is_excluded_dir(name, cfg):
    return name in set(cfg["exclude_dirs"]) or name.endswith(".egg-info")

def match_exclude_file(rel, cfg):
    rel_n, base = rel.replace("\\", "/"), os.path.basename(rel.replace("\\", "/"))
    if base == CONFIG_NAME:
        return True
    for pat in cfg.get("exclude_files") or []:
        p = pat.replace("\\", "/")
        if p in (rel_n, base):
            return True
        rx = "^" + re.escape(p).replace(r"\*", ".*").replace(r"\?", ".") + "$"
        if re.fullmatch(rx, rel_n) or re.fullmatch(rx, base):
            return True
    return False

def is_code_file(path, cfg):
    return os.path.splitext(path)[1].lower() in set(cfg["include_extensions"])

def iter_project_files(root, cfg):
    root = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not is_excluded_dir(d, cfg)]
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            if match_exclude_file(rel, cfg):
                continue
            if is_code_file(full, cfg):
                yield full, rel.replace("\\", "/")

def looks_binary(data):
    return b"\0" in data[:8192]

def decode_text(data):
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8", "replace")

def count_lines(text):
    return 0 if text == "" else len(text.splitlines())

class Issue:
    def __init__(self, path, rule_id, message, line=None):
        self.path, self.rule_id, self.message, self.line = path, rule_id, message, line

    def format(self):
        if self.line:
            return "  [%s] L%s %s" % (self.rule_id, self.line, self.message)
        return "  [%s] %s" % (self.rule_id, self.message)

def check_text(rel, text, cfg):
    issues, rules, lines = [], cfg["rules"], text.splitlines()
    nlines, limit = count_lines(text), int(cfg["max_lines"])
    if rules.get("max_lines", True) and nlines > limit:
        issues.append(Issue(rel, "max_lines", "实际 %d 行，上限 %d 行" % (nlines, limit)))
    if rules.get("conflict_markers", True):
        for i, line in enumerate(lines, 1):
            if CONFLICT_RE.match(line):
                issues.append(Issue(rel, "conflict_markers", "发现 git 冲突标记", i))
    if rules.get("trailing_whitespace", True):
        for i, raw in enumerate(text.splitlines(True), 1):
            body = raw[:-1] if raw.endswith("\n") else raw
            if body.endswith("\r"):
                body = body[:-1]
            if body.endswith(" ") or body.endswith("\t"):
                issues.append(Issue(rel, "trailing_whitespace", "行尾存在空白", i))
    if rules.get("final_newline", True) and text != "" and not text.endswith("\n"):
        issues.append(Issue(rel, "final_newline", "文件末尾缺少换行"))
    ext = os.path.splitext(rel)[1].lower()
    for rule in cfg.get("regex_rules") or []:
        if rule.get("extensions") and ext not in rule["extensions"]:
            continue
        cre = rule.get("regex") or re.compile(rule["pattern"])
        for i, line in enumerate(lines, 1):
            if cre.search(line):
                issues.append(Issue(rel, rule["id"], rule["message"], i))
    return issues

def check_files(root, cfg, files, staged=False):
    issues, checked = [], []
    for item in files:
        if staged:
            rel = item.replace("\\", "/")
            if (not is_code_file(rel, cfg)) or match_exclude_file(rel, cfg):
                continue
            if any(is_excluded_dir(p, cfg) for p in rel.split("/")[:-1]):
                continue
            data, display = read_staged_bytes(root, rel), rel
        else:
            full = item if os.path.isabs(item) else os.path.join(root, item)
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root).replace("\\", "/")
            if (not is_code_file(full, cfg)) or match_exclude_file(rel, cfg):
                continue
            with open(full, "rb") as fh:
                data = fh.read()
            display = rel if not rel.startswith("..") else full.replace("\\", "/")
        if looks_binary(data):
            continue
        checked.append(display)
        issues.extend(check_text(display, decode_text(data), cfg))
    ext_issues, env_error = run_external(root, cfg, checked)
    issues.extend(ext_issues)
    return issues, checked, env_error

def command_argv(command):
    return list(command) if isinstance(command, list) else shlex.split(command, posix=(os.name != "nt"))

def run_external(root, cfg, files):
    issues, env_error = [], False
    if not files:
        return issues, env_error
    for spec in cfg.get("external_commands") or []:
        selected = [rel for rel in files
                    if not spec.get("extensions") or os.path.splitext(rel)[1].lower() in spec["extensions"]]
        if not selected:
            continue
        argv = command_argv(spec["command"])
        if not argv:
            issues.append(Issue(".", spec["id"], "外部命令为空"))
            env_error = True
            continue
        exe = argv[0]
        found = shutil.which(exe) or (exe if os.path.isfile(exe) or os.path.isfile(os.path.join(root, exe)) else None)
        if not found:
            issues.append(Issue(".", spec["id"], "找不到外部命令: %s" % exe))
            env_error = True
            continue
        work_files = [os.path.join(root, f.replace("/", os.sep)) for f in selected]
        try:
            proc = subprocess.run(argv + work_files, cwd=root, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
        except FileNotFoundError:
            issues.append(Issue(".", spec["id"], "找不到外部命令: %s" % exe))
            env_error = True
            continue
        except OSError as exc:
            issues.append(Issue(".", spec["id"], "外部命令无法执行: %s" % exc))
            env_error = True
            continue
        if proc.returncode != 0:
            output = ((proc.stdout or "") + (proc.stderr or "")).strip()
            msg = "外部命令退出码 %d" % proc.returncode
            if output:
                msg += " | " + output.replace("\n", " / ")
            issues.append(Issue(".", spec["id"], msg))
    return issues, env_error

def print_report(issues, checked):
    if not issues:
        print("LineGuard: 通过（检查 %d 个文件）" % len(checked))
        return
    grouped = {}
    for issue in issues:
        grouped.setdefault(issue.path, []).append(issue)
    print("LineGuard: 发现 %d 个问题" % len(issues))
    for path, items in grouped.items():
        print("FAIL %s" % path)
        for issue in items:
            print(issue.format())
    print("结果: 失败")

def cmd_check(root, staged=False, files=None):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise GuardError("项目根目录不存在: %s" % root)
    cfg = load_config(root, create_if_missing=False)
    if staged:
        if not shutil.which("git"):
            raise GuardError("找不到 git，无法执行 --staged 检查")
        if not is_git_repo(root):
            raise GuardError("--staged 需要 git 仓库")
        issues, checked, env_error = check_files(root, cfg, staged_code_files(root), staged=True)
    elif files:
        issues, checked, env_error = check_files(root, cfg, files, staged=False)
    else:
        targets = [full for full, _rel in iter_project_files(root, cfg)]
        issues, checked, env_error = check_files(root, cfg, targets, staged=False)
    print_report(issues, checked)
    if env_error:
        return 2
    return 1 if issues else 0

def snapshot_files(root, cfg):
    snap = {}
    for full, rel in iter_project_files(root, cfg):
        try:
            st = os.stat(full)
        except OSError:
            continue
        snap[rel] = (st.st_mtime_ns, st.st_size)
    return snap

def watch_log_path(root):
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    digest = hashlib.sha1(norm_path(root).encode("utf-8")).hexdigest()[:10]
    return os.path.join(base, "LineGuard", "logs", "watch-%s.log" % digest)

class _Tee(object):
    def __init__(self, primary, logfh):
        self.primary, self.logfh = primary, logfh
    def write(self, data):
        for stream in (self.primary, self.logfh):
            try: stream.write(data)
            except Exception: pass
        return len(data) if isinstance(data, str) else 0
    def flush(self):
        for stream in (self.primary, self.logfh):
            try: stream.flush()
            except Exception: pass

def cmd_watch(root, once=False, interval=WATCH_INTERVAL):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise GuardError("项目根目录不存在: %s" % root)
    cfg = load_config(root, create_if_missing=False)
    log_path = watch_log_path(root)
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logfh = open(log_path, "a", encoding="utf-8", buffering=1)
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = _Tee(old_out, logfh), _Tee(old_err, logfh)
    try:
        print("LineGuard watch: 监听 %s" % root)
        print("日志: %s" % log_path)
        print("说明: 保存监听只检查并提示，不能阻止编辑器保存；提交拦截由 git pre-commit hook 完成。")
        code = cmd_check(root, staged=False)
        if once:
            return code
        prev = snapshot_files(root, cfg)
        try:
            while True:
                time.sleep(max(0.2, float(interval)))
                try:
                    cfg = load_config(root, create_if_missing=False)
                except GuardError as exc:
                    eprint("配置错误: %s" % exc)
                    continue
                now = snapshot_files(root, cfg)
                changed = [os.path.join(root, rel.replace("/", os.sep))
                           for rel, meta in now.items() if prev.get(rel) != meta]
                prev = now
                if not changed:
                    continue
                print("LineGuard watch: 检测到 %d 个文件变更" % len(changed), flush=True)
                issues, checked, env_error = check_files(root, cfg, changed, staged=False)
                print_report(issues, checked)
                sys.stdout.flush()
        except KeyboardInterrupt:
            print("LineGuard watch: 已停止")
            return 0
    finally:
        sys.stdout, sys.stderr = old_out, old_err
        try:
            logfh.close()
        except Exception:
            pass

def hook_script(root):
    runner = self_argv()
    quoted = " ".join('"%s"' % p.replace("\\", "/") for p in runner)
    root_fwd = os.path.abspath(root).replace("\\", "/")
    return (
        "#!/bin/sh\n%s\nROOT=\"%s\"\n%s check --staged --root \"$ROOT\"\n"
        "status=$?\nif [ $status -ne 0 ]; then\n  exit $status\nfi\n"
        "HOOK_DIR=$(dirname \"$0\")\nOLD=\"$HOOK_DIR/%s\"\n"
        "if [ -f \"$OLD\" ]; then\n  if [ -x \"$OLD\" ]; then\n    \"$OLD\" \"$@\"\n"
        "  else\n    sh \"$OLD\" \"$@\"\n  fi\n  exit $?\nfi\nexit 0\n"
    ) % (HOOK_MARK, root_fwd, quoted, OLD_HOOK_NAME)

def install_hook(root):
    if not shutil.which("git"):
        print("未找到 git，已跳过 pre-commit hook 安装。")
        return "skipped"
    if not is_git_repo(root):
        print("未检测到 git 仓库，已跳过 pre-commit hook 安装。")
        return "skipped"
    hook = find_hook_path(root)
    hooks_dir = os.path.dirname(hook)
    os.makedirs(hooks_dir, exist_ok=True)
    bak = os.path.join(hooks_dir, OLD_HOOK_NAME)
    if os.path.isfile(hook):
        try:
            with open(hook, "r", encoding="utf-8", errors="replace") as fh:
                existing = fh.read()
        except OSError:
            existing = ""
        if HOOK_MARK not in existing:
            if not os.path.exists(bak):
                shutil.copy2(hook, bak)
                print("已备份旧 hook -> %s" % bak)
            else:
                print("检测到已有旧 hook 备份，保持不变: %s" % bak)
        else:
            print("检测到已安装的 LineGuard hook，将更新。")
    with open(hook, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(hook_script(root))
    try:
        os.chmod(hook, 0o755)
    except OSError:
        pass
    print("已安装 git pre-commit hook: %s" % hook)
    return hook

def startup_dir():
    appdata = os.environ.get("APPDATA")
    return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup") if appdata else None

def shortcut_name(root):
    return "LineGuard-watch-%s.lnk" % hashlib.sha1(norm_path(root).encode("utf-8")).hexdigest()[:10]

def _ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"

def _win_start_arg(value):
    text = str(value)
    if text == "" or any(ch in text for ch in ' \t"'):
        return '"' + text.replace('"', '\\"') + '"'
    return text

def create_startup_shortcut(root):
    if not is_windows():
        print("非 Windows，跳过启动快捷方式。")
        return None
    folder = startup_dir()
    if not folder:
        raise GuardError("无法定位 Windows 启动文件夹")
    os.makedirs(folder, exist_ok=True)
    lnk = os.path.join(folder, shortcut_name(root))
    target = self_argv()[0]
    if is_frozen():
        args = 'watch --root "%s"' % os.path.abspath(root)
    else:
        args = '"%s" watch --root "%s"' % (os.path.abspath(__file__), os.path.abspath(root))
    ps = ("$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut(%s); "
          "$s.TargetPath = %s; $s.Arguments = %s; $s.WorkingDirectory = %s; "
          "$s.WindowStyle = 7; $s.Save()") % (
              _ps_quote(lnk), _ps_quote(target), _ps_quote(args), _ps_quote(os.path.abspath(root)))
    proc = subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not os.path.isfile(lnk):
        detail = ((proc.stdout or "") + (proc.stderr or "")).strip()
        raise GuardError("创建启动快捷方式失败: %s" % (detail or lnk))
    print("已创建启动快捷方式: %s" % lnk)
    return lnk

def start_watch_process(root):
    root_abs = os.path.abspath(root)
    argv = self_argv() + ["watch", "--root", root_abs]
    log_path = watch_log_path(root)
    if is_windows():
        # Start-Process 使用独立控制台，且不把安装器的 stdout/stderr 管道交给 watch。
        arg_items = ",".join(_ps_quote(_win_start_arg(a)) for a in argv[1:])
        ps = (
            "$ErrorActionPreference = 'Stop'; "
            "$env:PYINSTALLER_RESET_ENVIRONMENT = '1'; "
            "Get-ChildItem Env: | Where-Object { $_.Name -like '_PYI*' -or $_.Name -like '_MEIPASS*' } | "
            "ForEach-Object { Remove-Item -LiteralPath ('Env:' + $_.Name) -ErrorAction SilentlyContinue }; "
            "$p = Start-Process -FilePath %s -ArgumentList @(%s) -WorkingDirectory %s "
            "-WindowStyle Normal -PassThru; "
            "if ($null -eq $p) { throw 'Start-Process 未返回进程' }; "
            "[Console]::Out.Write($p.Id)"
        ) % (_ps_quote(argv[0]), arg_items, _ps_quote(root_abs))
        launched = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=root_abs, stdin=subprocess.DEVNULL,
        )
        if launched.returncode != 0:
            detail = ((launched.stdout or "") + (launched.stderr or "")).strip()
            raise GuardError("启动保存监听失败: %s" % (detail or launched.returncode))
        raw = (launched.stdout or "").strip()
        try:
            pid = int(raw.splitlines()[-1].strip())
        except (TypeError, ValueError, IndexError):
            raise GuardError("启动保存监听失败: 未能取得 PID (%s)" % raw)
    else:
        proc = subprocess.Popen(argv, cwd=root_abs, stdin=subprocess.DEVNULL, start_new_session=True)
        _BG_PROCS.append(proc)
        pid = proc.pid
    state = os.path.join(root, STATE_DIR)
    os.makedirs(state, exist_ok=True)
    with open(os.path.join(state, "watch.pid"), "w", encoding="utf-8") as fh:
        fh.write(str(pid))
    print("已启动保存监听进程 PID %s（可见控制台）" % pid)
    print("watch 日志: %s" % log_path)
    return pid

def ensure_state_dir(root):
    state = os.path.join(root, STATE_DIR)
    os.makedirs(state, exist_ok=True)
    readme = os.path.join(state, "README.txt")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("LineGuard 状态目录。请勿手动删除；卸载需要管理员权限。\n")
    return state

def cmd_install(root, elevate=True, acl=True, watch=True, shortcut=True, elevated=False):
    root = validate_install_root(root)
    print("LineGuard 安装目录: %s" % root)
    if elevated and is_windows() and not is_admin():
        raise GuardError("提权后仍无管理员权限，安装已中止")
    if elevate and is_windows() and not is_admin():
        print("当前不是管理员，正在请求 UAC 提权...")
        child_args = ["install", "--root", root, "--elevated"]
        if not acl:
            child_args.append("--no-acl")
        if not watch:
            child_args.append("--no-watch")
        if not shortcut:
            child_args.append("--no-shortcut")
        code = elevate_and_wait(child_args)
        if code != 0:
            raise GuardError("提权安装失败，退出码 %s" % code, code=code or 2)
        print("提权安装已完成。")
        return 0
    if acl and is_windows() and not is_admin():
        raise GuardError("设置 ACL 需要管理员权限；测试请使用 --no-elevate --no-acl")
    cfg_file = config_path(root)
    if os.path.isfile(cfg_file):
        print("保留已有配置: %s" % cfg_file)
        load_config(root, create_if_missing=False)
    else:
        write_config(root, default_config())
        print("已写入默认配置: %s" % cfg_file)
        load_config(root, create_if_missing=False)
    hook_status = install_hook(root)
    ensure_state_dir(root)
    watch_status, shortcut_status = "skipped", "skipped"
    if watch:
        start_watch_process(root)
        watch_status = "started"
    if shortcut and watch:
        create_startup_shortcut(root)
        shortcut_status = "created"
    acl_status = "skipped"
    if acl:
        if not is_windows():
            raise GuardError("ACL 保护仅支持 Windows")
        for path in protected_paths(root):
            apply_acl(path)
        acl_status = "applied"
        print("已设置 ACL 与高完整性保护核心文件。")
    else:
        print("已跳过 ACL 设置（测试开关）。")
    print("----- 安装摘要 -----")
    print("路径: %s" % root)
    print("配置: %s" % cfg_file)
    print("hook: %s" % hook_status)
    print("watch: %s" % watch_status)
    if watch:
        print("watch 日志: %s" % watch_log_path(root))
    print("shortcut: %s" % shortcut_status)
    print("ACL: %s" % acl_status)
    print("退出码: 0")
    return 0

def cmd_uninstall(root):
    root = os.path.abspath(root)
    if is_windows() and not is_admin():
        raise GuardError("卸载需要管理员权限")
    if is_windows():
        reset_acl(root, recursive=False)
        hook = find_hook_path(root)
        if hook:
            reset_acl(os.path.dirname(hook), recursive=False)
        for path in protected_paths(root):
            reset_acl(path)
        reset_acl(os.path.join(root, STATE_DIR))
    pid_path = os.path.join(root, STATE_DIR, "watch.pid")
    if os.path.isfile(pid_path):
        try:
            pid = int(open(pid_path, "r", encoding="utf-8").read().strip())
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        except Exception:
            pass
    folder = startup_dir()
    if folder:
        lnk = os.path.join(folder, shortcut_name(root))
        if os.path.isfile(lnk):
            os.remove(lnk)
    hook = find_hook_path(root)
    if hook and os.path.isfile(hook):
        try:
            with open(hook, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read()
        except OSError:
            content = ""
        if HOOK_MARK in content:
            bak = os.path.join(os.path.dirname(hook), OLD_HOOK_NAME)
            os.remove(hook)
            if os.path.isfile(bak):
                shutil.move(bak, hook)
    cfg = config_path(root)
    if os.path.isfile(cfg):
        os.remove(cfg)
    state = os.path.join(root, STATE_DIR)
    if os.path.isdir(state):
        shutil.rmtree(state, ignore_errors=True)
    print("LineGuard 已卸载: %s" % root)
    return 0

def build_parser():
    parser = argparse.ArgumentParser(prog="LineGuard",
                                     description="LineGuard 代码行数 lint：默认 1000 行上限。")
    parser.add_argument("--version", action="store_true", help="显示版本")
    sub = parser.add_subparsers(dest="command")
    p_check = sub.add_parser("check", help="检查项目或指定文件")
    p_check.add_argument("--root", default=".")
    p_check.add_argument("--staged", action="store_true")
    p_check.add_argument("--files", nargs="*")
    p_watch = sub.add_parser("watch", help="轮询监听保存并自动检查")
    p_watch.add_argument("--root", default=".")
    p_watch.add_argument("--once", action="store_true")
    p_watch.add_argument("--interval", type=float, default=WATCH_INTERVAL)
    p_inst = sub.add_parser("install", help="安装到项目根目录")
    p_inst.add_argument("--root", default=None)
    p_inst.add_argument("--no-elevate", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--no-acl", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--no-watch", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--no-shortcut", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
    p_un = sub.add_parser("uninstall", help="管理员卸载")
    p_un.add_argument("--root", default=None)
    for flag in ("--root",):
        parser.add_argument(flag, default=None, help=argparse.SUPPRESS)
    for flag in ("--no-elevate", "--no-acl", "--no-watch", "--no-shortcut", "--elevated", "--once"):
        parser.add_argument(flag, action="store_true", help=argparse.SUPPRESS)
    return parser

def default_root(explicit=None):
    if explicit:
        return os.path.abspath(explicit)
    return program_dir() if is_frozen() else os.getcwd()

def looks_like_install_flags(argv):
    flags = {"--root", "--no-elevate", "--no-acl", "--no-watch", "--no-shortcut", "--elevated", "--once"}
    if not argv:
        return True
    if argv[0] in ("-h", "--help", "--version", "-V"):
        return False
    if argv[0] in ("check", "watch", "install", "uninstall"):
        return False
    return all(a.split("=")[0] in flags for a in argv)

def resolve_check_root(ns_root):
    if ns_root and ns_root != ".":
        return os.path.abspath(ns_root)
    return default_root(None)

def main(argv=None):
    _utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    try:
        if argv in (["--version"], ["-V"]):
            print("LineGuard %s" % VERSION)
            return 0
        if looks_like_install_flags(argv):
            ns = parser.parse_args(argv)
            no_watch = bool(ns.no_watch or ns.once)
            return cmd_install(default_root(ns.root), elevate=not ns.no_elevate, acl=not ns.no_acl,
                               watch=not no_watch, shortcut=not (ns.no_shortcut or no_watch),
                               elevated=ns.elevated)
        ns = parser.parse_args(argv)
        if ns.version:
            print("LineGuard %s" % VERSION)
            return 0
        if ns.command == "check":
            return cmd_check(resolve_check_root(ns.root), staged=ns.staged, files=ns.files)
        if ns.command == "watch":
            return cmd_watch(resolve_check_root(ns.root), once=ns.once, interval=ns.interval)
        if ns.command == "install":
            return cmd_install(default_root(ns.root), elevate=not ns.no_elevate, acl=not ns.no_acl,
                               watch=not ns.no_watch, shortcut=not (ns.no_shortcut or ns.no_watch),
                               elevated=ns.elevated)
        if ns.command == "uninstall":
            return cmd_uninstall(default_root(ns.root))
        parser.print_help()
        return 2
    except GuardError as exc:
        eprint("错误: %s" % exc)
        return exc.code if exc.code in (1, 2) else 2
    except BrokenPipeError:
        return 0

if __name__ == "__main__":
    sys.exit(main())
