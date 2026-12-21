#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lintGuard: 给 AI Coding Agent 加硬规范，支持一键安装、git hook 拦截与保存监听。"""
from __future__ import annotations

import argparse, datetime, os, re, shlex, shutil, subprocess, sys, time

from lintguard_config import (
    CONFIG, EXCLUDE_DIRS, INCLUDE_DIRS, INCLUDE_EXTENSIONS, MAX_LINES_HARD_CAP,
    PROTECT_EXTENSION_RENAME, PURE_CODE_EXTENSIONS,
)
from lintguard_protect import restore_extension_renames, snapshot_meta
from lintguard_proc import (
    WatchRunningError,
    existing_watch_message,
    find_existing_watch,
    pid_is_alive,
    remove_watch_pid,
    stop_watch_task,
)
from lintguard_win import (
    GuardError,
    ViolationNotifier,
    _desktop_candidates,
    apply_acl,
    close_change_notification,
    console_is_independent,
    create_startup_task,
    disable_console_quick_edit,
    drain_change_notification,
    elevate_and_wait,
    elevate_detached,
    find_hook_path,
    format_violation_message,
    hide_own_console,
    install_hook,
    is_admin,
    is_desktop_itself,
    is_drive_root,
    is_frozen,
    is_unc_root,
    is_windows,
    issues_signature,
    kill_watch_instances,
    kill_watch_tree,
    next_change_notification,
    norm_path,
    open_change_notification,
    program_dir,
    protected_paths,
    remove_startup_task,
    remove_startup_shortcut,
    reset_acl,
    shortcut_name,
    show_message_box,
    start_watch_process,
    uninstall_hooks,
    validate_install_root,
    wait_change_notification,
    watch_log_path,
    watch_pid_path,
    watch_task_argument,
    watch_task_name,
    write_watch_pid,
)

VERSION = "1.0.0"
STATE_DIR = ".lintguard"
DEFAULT_MAX_LINES = MAX_LINES_HARD_CAP
WATCH_INTERVAL = 1.0
DEFAULT_EXTENSIONS = list(INCLUDE_EXTENSIONS)
DEFAULT_EXCLUDE_DIRS = list(EXCLUDE_DIRS)
DEFAULT_INCLUDE_DIRS = list(INCLUDE_DIRS)
CONFLICT_RE = re.compile(r"^(<{7}|={7}|>{7}|\|{7})(\s|$)")
BUILTIN_RULE_KEYS = ("max_lines", "conflict_markers", "trailing_whitespace", "final_newline")

def _utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except Exception:
            pass

def eprint(*args):
    print(*args, file=sys.stderr)
def default_config():
    return merge_config(CONFIG)

def load_config(root=None, create_if_missing=False):
    """Load built-in source CONFIG. root / create_if_missing are ignored."""
    return merge_config(CONFIG)

def _norm_ext(ext):
    ext = ext.lower()
    return ext if ext.startswith(".") else "." + ext

def _fallback_config():
    return {
        "max_lines": DEFAULT_MAX_LINES,
        "include_extensions": list(DEFAULT_EXTENSIONS),
        "include_dirs": list(DEFAULT_INCLUDE_DIRS),
        "exclude_dirs": list(DEFAULT_EXCLUDE_DIRS),
        "exclude_files": [],
        "protect_extension_rename": bool(PROTECT_EXTENSION_RENAME),
        "rules": {k: k != "final_newline" for k in BUILTIN_RULE_KEYS},
        "max_lines_extensions": list(PURE_CODE_EXTENSIONS),
        "rule_exemptions": {},
        "regex_rules": [],
        "external_commands": [],
    }

def merge_config(raw):
    if not isinstance(raw, dict):
        raise GuardError("源码配置必须是对象")
    cfg = _fallback_config()
    if "max_lines" in raw:
        try:
            cfg["max_lines"] = int(raw["max_lines"])
        except (TypeError, ValueError):
            raise GuardError("max_lines 必须是整数")
        if cfg["max_lines"] < 1:
            raise GuardError("max_lines 必须 >= 1")
        if cfg["max_lines"] > DEFAULT_MAX_LINES:
            raise GuardError("max_lines 不能超过硬上限 %d" % DEFAULT_MAX_LINES)
    for key in ("include_extensions", "exclude_files", "max_lines_extensions"):
        if key in raw:
            if not isinstance(raw[key], list) or not all(isinstance(x, str) for x in raw[key]):
                raise GuardError("%s 必须是字符串数组" % key)
            cfg[key] = list(raw[key])
    for key in ("include_dirs", "exclude_dirs"):
        if key in raw:
            if not isinstance(raw[key], list) or not all(isinstance(x, str) for x in raw[key]):
                raise GuardError("%s 必须是字符串数组" % key)
            cfg[key] = [normalize_rel_dir(x, key) for x in raw[key]]
        else:
            cfg[key] = [normalize_rel_dir(x, key) for x in cfg[key]]
    cfg["include_extensions"] = [_norm_ext(e) for e in cfg["include_extensions"]]
    cfg["max_lines_extensions"] = [_norm_ext(e) for e in cfg["max_lines_extensions"]]
    if "protect_extension_rename" in raw:
        cfg["protect_extension_rename"] = bool(raw["protect_extension_rename"])
    if "rules" in raw:
        if not isinstance(raw["rules"], dict):
            raise GuardError("rules 必须是对象")
        for key in BUILTIN_RULE_KEYS:
            if key in raw["rules"]:
                cfg["rules"][key] = bool(raw["rules"][key])
    if "rule_exemptions" in raw:
        if not isinstance(raw["rule_exemptions"], dict):
            raise GuardError("rule_exemptions 必须是对象")
        exemptions = {}
        for ext, names in raw["rule_exemptions"].items():
            if not isinstance(ext, str) or not ext.strip():
                raise GuardError("rule_exemptions 的扩展名必须是非空字符串")
            if (not isinstance(names, list) or not all(isinstance(x, str) for x in names)
                    or any(x not in BUILTIN_RULE_KEYS for x in names)):
                raise GuardError("rule_exemptions.%s 必须是内置规则名字符串数组" % ext)
            exemptions[_norm_ext(ext)] = list(names)
        cfg["rule_exemptions"] = exemptions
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

def _fwd(path):
    return (path or "").replace("\\", "/")


def _path_key(path):
    p = _fwd(path).strip("/")
    return p.lower() if os.name == "nt" else p


def _rel_under(rel, prefix):
    if prefix == "":
        return True
    rk, pk = _path_key(rel), _path_key(prefix)
    return rk == pk or rk.startswith(pk + "/")


def normalize_rel_dir(value, key):
    raw = _fwd(value).strip()
    if raw in ("", ".", "./"):
        return ""
    if re.match(r"^[A-Za-z]:", raw) or raw.startswith("/"):
        raise GuardError("%s 不能使用绝对路径或盘符: %s" % (key, value))
    parts = []
    for part in raw.strip("/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise GuardError("%s 不能包含 ..: %s" % (key, value))
        parts.append(part)
    return "/".join(parts)


def is_excluded_dir(rel, cfg):
    rel_n = _fwd(rel).strip("/")
    parts = [p for p in rel_n.split("/") if p and p != "."]
    egg = (lambda n: n.lower().endswith(".egg-info")) if os.name == "nt" else (lambda n: n.endswith(".egg-info"))
    if any(egg(p) for p in parts):
        return True
    cur = "/".join(parts)
    for pat in cfg.get("exclude_dirs") or []:
        if pat == "":
            return True
        if "/" not in pat:
            if any(_path_key(p) == _path_key(pat) for p in parts):
                return True
        elif _rel_under(cur, pat):
            return True
    return False


def file_in_scan_scope(rel, cfg):
    rel_n = _fwd(rel)
    includes = list(cfg.get("include_dirs") or [])
    if includes and not any(_rel_under(rel_n, inc) for inc in includes):
        return False
    parts = [p for p in rel_n.split("/") if p]
    acc = []
    for part in parts[:-1]:
        acc.append(part)
        if is_excluded_dir("/".join(acc), cfg):
            return False
    return True


def _dedupe_include_dirs(dirs):
    if any(d == "" for d in dirs):
        return [""]
    ordered = sorted(dirs, key=lambda d: (_path_key(d).count("/"), _path_key(d)))
    kept = []
    for item in ordered:
        if any(_rel_under(item, prev) for prev in kept):
            continue
        kept.append(item)
    return kept

def match_exclude_file(rel, cfg):
    rel_n, base = rel.replace("\\", "/"), os.path.basename(rel.replace("\\", "/"))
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
    includes = _dedupe_include_dirs(list(cfg.get("include_dirs") or []))
    if not includes or includes == [""]:
        starts = [root]
    else:
        starts, seen_starts = [], set()
        for inc in includes:
            full = os.path.abspath(os.path.join(root, inc.replace("/", os.sep)))
            if not os.path.isdir(full):
                continue
            key = _path_key(os.path.relpath(full, root))
            if key in seen_starts:
                continue
            seen_starts.add(key)
            starts.append(full)
    seen_files = set()
    for start in starts:
        start_rel = os.path.relpath(start, root).replace("\\", "/")
        if start_rel == ".":
            start_rel = ""
        if start_rel and is_excluded_dir(start_rel, cfg):
            continue
        for dirpath, dirnames, filenames in os.walk(start):
            rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
            if rel_dir == ".":
                rel_dir = ""
            dirnames[:] = [d for d in dirnames
                           if not is_excluded_dir((d if not rel_dir else rel_dir + "/" + d), cfg)]
            for name in filenames:
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace("\\", "/")
                key = _path_key(rel)
                if key in seen_files or match_exclude_file(rel, cfg) or not is_code_file(full, cfg):
                    continue
                if not file_in_scan_scope(rel, cfg):
                    continue
                seen_files.add(key)
                yield full, rel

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
    ext = os.path.splitext(rel)[1].lower()
    exempt = set((cfg.get("rule_exemptions") or {}).get(ext) or ())
    nlines, limit = count_lines(text), int(cfg["max_lines"])
    if (rules.get("max_lines", True) and "max_lines" not in exempt and nlines > limit
            and ext in {_norm_ext(e) for e in cfg.get("max_lines_extensions", PURE_CODE_EXTENSIONS)}):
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
    if (rules.get("final_newline", True) and "final_newline" not in exempt
            and text != "" and not text.endswith("\n")):
        issues.append(Issue(rel, "final_newline", "文件末尾缺少换行"))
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
            if not file_in_scan_scope(rel, cfg):
                continue
            data, display = read_staged_bytes(root, rel), rel
        else:
            full = item if os.path.isabs(item) else os.path.join(root, item)
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root).replace("\\", "/")
            if (not is_code_file(full, cfg)) or match_exclude_file(rel, cfg):
                continue
            if not file_in_scan_scope(rel, cfg):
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
        print("lintGuard: 通过（检查 %d 个文件）" % len(checked))
        return
    grouped = {}
    for issue in issues:
        grouped.setdefault(issue.path, []).append(issue)
    print("lintGuard: 发现 %d 个问题" % len(issues))
    for path, items in grouped.items():
        print("FAIL %s" % path)
        for issue in items:
            print(issue.format())
    print("结果: 失败")

def cmd_check(root, staged=False, files=None):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise GuardError("项目根目录不存在: %s" % root)
    cfg = load_config(root)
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
        meta = snapshot_meta(full)
        if meta is None:
            continue
        snap[rel] = meta
    return snap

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

def _error_log_now(now=None):
    return now if now is not None else datetime.datetime.now()


def error_log_name(now=None):
    now = _error_log_now(now)
    return "lintguard-errors-%s-%03d.log" % (
        now.strftime("%Y-%m-%d_%H-%M-%S"), now.microsecond // 1000)


def error_log_path(root, now=None):
    return os.path.join(os.path.abspath(root), error_log_name(now))


def append_error_log(root, issues, checked, now=None):
    now = _error_log_now(now)
    path = error_log_path(root, now)
    stamp = "%s.%03d" % (now.strftime("%Y-%m-%d %H:%M:%S"), now.microsecond // 1000)
    lines = [
        "======== %s ========" % stamp,
        "项目: %s" % os.path.abspath(root),
        "检查文件数: %d" % len(checked or []),
        "问题数: %d" % len(issues or []),
    ]
    grouped = {}
    for issue in issues or []:
        grouped.setdefault(issue.path, []).append(issue)
    for rel, items in grouped.items():
        lines.append("FAIL %s" % rel)
        for issue in items:
            lines.append(issue.format())
    lines.append("")
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def show_violation_dialog(title, text):
    return show_message_box(title, text)


def _watch_run_check(root, cfg, files=None):
    if files is None:
        files = [full for full, _rel in iter_project_files(root, cfg)]
    issues, checked, env_error = check_files(root, cfg, files, staged=False)
    print_report(issues, checked)
    sys.stdout.flush()
    return issues, checked, env_error


def _watch_after_check(root, issues, checked, notifier):
    if not issues:
        notifier.clear()
        return None
    path = append_error_log(root, issues, checked)
    print("错误日志: %s" % path, flush=True)
    notifier.notify(issues_signature(issues), format_violation_message(root, issues, checked, path))
    return path


def refuse_if_watch_running(root, again="安装器"):
    pid = find_existing_watch(root, exclude_pid=os.getpid())
    if pid:
        raise WatchRunningError(existing_watch_message(root, pid, again))


def cmd_watch(root, once=False, interval=WATCH_INTERVAL, hidden=False, notify=True, elevated=False):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise GuardError("项目根目录不存在: %s" % root)
    if (not once) and (not elevated):
        refuse_if_watch_running(root, " watch")
    if hidden:
        hide_own_console()
    try:
        if once:
            if not find_existing_watch(root, exclude_pid=os.getpid()):
                write_watch_pid(root)
        else:
            write_watch_pid(root)
    except OSError:
        pass
    cfg = load_config(root)
    log_path = watch_log_path(root)
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logfh = open(log_path, "a", encoding="utf-8", buffering=1)
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = _Tee(old_out, logfh), _Tee(old_err, logfh)
    notifier = ViolationNotifier(enabled=bool(hidden and notify), shower=show_violation_dialog)
    change_handle = None
    try:
        print("lintGuard watch: 监听 %s" % root)
        print("日志: %s" % log_path)
        print("说明: 保存监听只检查并提示，不能阻止编辑器保存；提交拦截由 git pre-commit 与 prepare-commit-msg hook 完成。")
        issues, checked, env_error = _watch_run_check(root, cfg)
        _watch_after_check(root, issues, checked, notifier)
        notifier.wait_idle(1.0)
        if once:
            notifier.wait_idle()
            return 2 if env_error else (1 if issues else 0)
        prev = snapshot_files(root, cfg)
        if is_windows():
            change_handle = open_change_notification(root)
        debounce = max(0.2, float(interval))
        wait_ms = int(max(200, min(debounce, 1.0) * 1000))
        try:
            while True:
                if change_handle:
                    state = wait_change_notification(change_handle, wait_ms)
                    if state is None:
                        close_change_notification(change_handle)
                        change_handle = None
                        continue
                    if not state:
                        continue
                    if not next_change_notification(change_handle):
                        close_change_notification(change_handle)
                        change_handle = None
                    else:
                        time.sleep(debounce)
                        if not drain_change_notification(change_handle):
                            close_change_notification(change_handle)
                            change_handle = None
                else:
                    time.sleep(debounce)
                try:
                    cfg = load_config(root)
                except GuardError as exc:
                    eprint("配置错误: %s" % exc)
                    continue
                now = snapshot_files(root, cfg)
                ext_issues = restore_extension_renames(
                    root, cfg, prev, issue_cls=Issue, now_snap=now)
                if ext_issues:
                    now = snapshot_files(root, cfg)
                changed = [os.path.join(root, rel.replace("/", os.sep))
                           for rel, meta in now.items() if prev.get(rel) != meta]
                prev = now
                if not changed and not ext_issues:
                    continue
                if ext_issues:
                    print("lintGuard watch: 检测到 %d 个扩展名变更" % len(ext_issues), flush=True)
                    for issue in ext_issues:
                        print("FAIL %s" % issue.path)
                        print(issue.format())
                if changed:
                    print("lintGuard watch: 检测到 %d 个文件变更" % len(changed), flush=True)
                    issues, checked, env_error = _watch_run_check(root, cfg, files=changed)
                else:
                    issues, checked, env_error = [], [], False
                issues = list(ext_issues) + list(issues)
                _watch_after_check(root, issues, checked, notifier)
                notifier.wait_idle(0.2)
        except KeyboardInterrupt:
            print("lintGuard watch: 已停止")
            return 0
    finally:
        if change_handle:
            close_change_notification(change_handle)
        sys.stdout, sys.stderr = old_out, old_err
        try:
            logfh.close()
        except Exception:
            pass

def ensure_state_dir(root):
    state = os.path.join(root, STATE_DIR)
    os.makedirs(state, exist_ok=True)
    readme = os.path.join(state, "README.txt")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("lintGuard 状态目录。请勿手动删除；卸载需要管理员权限。\n")
    return state

def stop_existing_watch(root):
    pid_path = watch_pid_path(root)
    stopped = False
    if os.path.isfile(pid_path):
        try:
            with open(pid_path, "r", encoding="utf-8") as fh:
                pid = int(fh.read().strip())
            if pid > 0 and pid_is_alive(pid):
                kill_watch_tree(pid)
                print("已停止保存监听进程 PID %s" % pid)
                time.sleep(0.3)
                stopped = True
        except (OSError, ValueError):
            pass
    if find_existing_watch(root):
        stopped = True
    kill_watch_instances(root)
    stop_watch_task(root)
    remove_watch_pid(root)
    return stopped


def cmd_stop(root, elevate=True, elevated=False):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise GuardError("项目根目录不存在: %s" % root)
    if elevated and is_windows() and not is_admin():
        raise GuardError("提权后仍无管理员权限，stop 已中止")
    if elevate and is_windows() and not is_admin():
        print("当前不是管理员，正在请求 UAC 提权...")
        code = elevate_and_wait(
            ["stop", "--root", root, "--elevated"],
            cancel_message="UAC 提权被取消或失败，停止监听已中止")
        if code != 0:
            raise GuardError("提权停止监听失败，退出码 %s" % code, code=code or 2)
        print("提权停止监听已完成。")
        return 0
    running = find_existing_watch(root)
    stop_existing_watch(root)
    if not running:
        print("当前没有保存监听在运行。")
        return 0
    print("已停止保存监听。hooks、ACL 与开机任务仍保留；下次开机任务仍会启动。")
    return 0

def cmd_install(root, elevate=True, acl=True, watch=True, shortcut=True, elevated=False):
    root = validate_install_root(root)
    print("lintGuard 安装目录: %s" % root)
    if watch:
        refuse_if_watch_running(root, "安装器")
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
    if watch:
        refuse_if_watch_running(root, "安装器")
    load_config(root)
    hook_status = install_hook(root)
    ensure_state_dir(root)
    watch_status, shortcut_status = "skipped", "skipped"
    if watch:
        start_watch_process(root)
        watch_status = "started"
    if shortcut and watch:
        create_startup_task(root)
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
    print("配置: 源码内置（打包后不可改）")
    print("hook: %s" % hook_status)
    print("watch: %s" % watch_status)
    if watch:
        print("watch 日志: %s" % watch_log_path(root))
    print("startup-task: %s" % shortcut_status)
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
    remove_startup_task(root)
    pid_path = watch_pid_path(root)
    if os.path.isfile(pid_path):
        try:
            pid = int(open(pid_path, "r", encoding="utf-8").read().strip())
            kill_watch_tree(pid)
        except Exception:
            pass
    kill_watch_instances(root)
    remove_startup_shortcut(root)
    uninstall_hooks(root)
    state = os.path.join(root, STATE_DIR)
    if os.path.isdir(state):
        shutil.rmtree(state, ignore_errors=True)
    print("lintGuard 已卸载: %s" % root)
    return 0

def build_parser():
    parser = argparse.ArgumentParser(prog="lintGuard",
                                     description="lintGuard：给 AI Coding Agent 加硬规范。默认示例规则为单文件 1000 行上限。")
    parser.add_argument("--version", action="store_true", help="显示版本")
    sub = parser.add_subparsers(dest="command")
    p_check = sub.add_parser("check", help="检查项目或指定文件")
    p_check.add_argument("--root", default=".")
    p_check.add_argument("--staged", action="store_true")
    p_check.add_argument("--files", nargs="*")
    p_watch = sub.add_parser("watch", help="监听保存并自动检查")
    p_watch.add_argument("--root", default=".")
    p_watch.add_argument("--once", action="store_true")
    p_watch.add_argument("--interval", type=float, default=WATCH_INTERVAL)
    p_watch.add_argument("--hidden", action="store_true", help="隐藏控制台，在后台监控")
    p_watch.add_argument("--no-notify", action="store_true", help=argparse.SUPPRESS)
    p_watch.add_argument("--no-elevate", action="store_true", help=argparse.SUPPRESS)
    p_watch.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
    p_inst = sub.add_parser("install", help="安装到项目根目录")
    p_inst.add_argument("--root", default=None)
    p_inst.add_argument("--no-elevate", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--no-acl", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--no-watch", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--no-shortcut", action="store_true", help=argparse.SUPPRESS)
    p_inst.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
    p_un = sub.add_parser("uninstall", help="管理员卸载")
    p_un.add_argument("--root", default=None)
    p_stop = sub.add_parser("stop", help="管理员停止保存监听")
    p_stop.add_argument("--root", default=None)
    p_stop.add_argument("--no-elevate", action="store_true", help=argparse.SUPPRESS)
    p_stop.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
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
    if argv[0] in ("check", "watch", "install", "uninstall", "stop"):
        return False
    return all(a.split("=")[0] in flags for a in argv)

def resolve_check_root(ns_root):
    if ns_root and ns_root != ".":
        return os.path.abspath(ns_root)
    return default_root(None)

def _stdio_interactive():
    try:
        return bool(sys.stdout.isatty() or sys.stderr.isatty())
    except Exception:
        return False

def is_generic_elevate_failure(exc):
    msg = str(exc)
    return (msg.startswith("提权安装失败，退出码")
            or msg.startswith("提权停止监听失败，退出码"))

def _cli_command(argv):
    if looks_like_install_flags(argv):
        return "install"
    if argv and argv[0] in ("check", "watch", "install", "uninstall", "stop"):
        return argv[0]
    return None

def maybe_show_startup_error(exc, command):
    if command == "check" or is_generic_elevate_failure(exc) or not _stdio_interactive():
        return
    title = "lintGuard 重复启动" if isinstance(exc, WatchRunningError) else "lintGuard 无法启动"
    try:
        show_message_box(title, str(exc))
    except Exception:
        pass

def main(argv=None):
    _utf8_stdio()
    disable_console_quick_edit()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    command = _cli_command(argv)
    try:
        if argv in (["--version"], ["-V"]):
            print("lintGuard %s" % VERSION)
            return 0
        if looks_like_install_flags(argv):
            ns = parser.parse_args(argv)
            no_watch = bool(ns.no_watch or ns.once)
            return cmd_install(default_root(ns.root), elevate=not ns.no_elevate, acl=not ns.no_acl,
                               watch=not no_watch, shortcut=not (ns.no_shortcut or no_watch),
                               elevated=ns.elevated)
        ns = parser.parse_args(argv)
        if ns.version:
            print("lintGuard %s" % VERSION)
            return 0
        if ns.command == "check":
            return cmd_check(resolve_check_root(ns.root), staged=ns.staged, files=ns.files)
        if ns.command == "watch":
            root = resolve_check_root(ns.root)
            if (not ns.once) and (not ns.elevated):
                refuse_if_watch_running(root, " watch")
            if is_windows() and (not ns.no_elevate) and (not is_admin()):
                if ns.elevated:
                    raise GuardError("提权后仍无管理员权限，watch 已中止")
                extra = ["watch", "--root", root, "--elevated"]
                if ns.once:
                    extra.append("--once")
                if ns.hidden:
                    extra.append("--hidden")
                if ns.no_notify:
                    extra.append("--no-notify")
                if float(ns.interval) != float(WATCH_INTERVAL):
                    extra.extend(["--interval", str(ns.interval)])
                nshow = 0 if ns.hidden else 1
                if ns.once:
                    return elevate_and_wait(
                        extra, cancel_message="UAC 提权被取消或失败，watch 已中止", nshow=nshow)
                elevate_detached(extra, nshow=nshow)
                print("已请求管理员权限启动 watch。")
                return 0
            if ns.elevated and is_windows() and not is_admin():
                raise GuardError("提权后仍无管理员权限，watch 已中止")
            return cmd_watch(root, once=ns.once, interval=ns.interval, hidden=ns.hidden,
                             notify=not ns.no_notify, elevated=ns.elevated)
        if ns.command == "install":
            return cmd_install(default_root(ns.root), elevate=not ns.no_elevate, acl=not ns.no_acl,
                               watch=not ns.no_watch, shortcut=not (ns.no_shortcut or ns.no_watch),
                               elevated=ns.elevated)
        if ns.command == "uninstall":
            return cmd_uninstall(default_root(ns.root))
        if ns.command == "stop":
            return cmd_stop(default_root(ns.root), elevate=not ns.no_elevate, elevated=ns.elevated)
        parser.print_help()
        return 2
    except GuardError as exc:
        eprint("错误: %s" % exc)
        maybe_show_startup_error(exc, command)
        return exc.code if exc.code in (1, 2) else 2
    except BrokenPipeError:
        return 0

if __name__ == "__main__":
    sys.exit(main())
