#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lintGuard Windows/安装辅助：路径校验、UAC、ACL、计划任务与后台 watch。"""
from __future__ import annotations

import ctypes, hashlib, os, shutil, subprocess, sys, threading
from ctypes import wintypes

STATE_DIR = ".lintguard"
OLD_HOOK_NAME = "pre-commit.lintguard.bak"
HOOK_NAMES = ("pre-commit", "prepare-commit-msg")
HOOK_MARK_PREFIX = "# lintGuard"
_BG_PROCS = []

def is_windows():
    return os.name == "nt"

def is_frozen():
    return bool(getattr(sys, "frozen", False))

def _entry_script():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "lintguard.py"))

def self_argv():
    if is_frozen():
        return [os.path.abspath(sys.executable)]
    return [sys.executable, _entry_script()]

def program_dir():
    return os.path.dirname(os.path.abspath(sys.executable if is_frozen() else _entry_script()))

def norm_path(path):
    path = os.path.abspath(os.path.expandvars(os.path.expanduser(str(path))))
    if is_windows():
        path = os.path.normcase(path)
    return path.rstrip("\\/") or path

class GuardError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code

def _run_git(root, args):
    try:
        return subprocess.run(["git", "-C", root] + list(args), capture_output=True)
    except (FileNotFoundError, OSError):
        class _MissingGit(object):
            returncode, stdout, stderr = 127, b"", b"git not found"
        return _MissingGit()

def _is_git_repo(root):
    proc = _run_git(root, ["rev-parse", "--is-inside-work-tree"])
    return proc.returncode == 0 and proc.stdout.decode("utf-8", "replace").strip() == "true"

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

UAC_PROMPT_SUPPRESSED_MSG = (
    "Windows UAC 提示当前被关闭（ConsentPromptBehaviorAdmin=0），"
    "lintGuard 不会静默自动提权。请到 Windows‘更改用户账户控制设置’启用提示后重试。"
)

def uac_prompt_suppressed():
    """True when Windows would silently elevate instead of showing a UAC prompt."""
    if not is_windows():
        return False
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
        )
        try:
            enable_lua, _ = winreg.QueryValueEx(key, "EnableLUA")
            consent, _ = winreg.QueryValueEx(key, "ConsentPromptBehaviorAdmin")
        finally:
            winreg.CloseKey(key)
        return int(enable_lua) == 0 or int(consent) == 0
    except Exception:
        return False

def _ensure_uac_prompt_available():
    if uac_prompt_suppressed():
        raise GuardError(UAC_PROMPT_SUPPRESSED_MSG)

class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
    ]

def _runas_target(extra_args):
    if is_frozen():
        return os.path.abspath(sys.executable), subprocess.list2cmdline(extra_args)
    return sys.executable, subprocess.list2cmdline([_entry_script()] + list(extra_args))

def _raise_runas_error(err, cancel_message):
    raise GuardError(cancel_message if err in (1223, 5)
                     else "无法请求管理员权限 (WinError %s)" % err)

def elevate_and_wait(extra_args, cancel_message=None, nshow=1):
    if not is_windows():
        raise GuardError("当前系统不支持 UAC 提权")
    _ensure_uac_prompt_available()
    file_, params = _runas_target(extra_args)
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040
    info.lpVerb = "runas"
    info.lpFile = file_
    info.lpParameters = params
    info.lpDirectory = program_dir()
    info.nShow = int(nshow)
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        _raise_runas_error(ctypes.GetLastError(),
                           cancel_message or "UAC 提权被取消或失败，安装已中止")
    if not info.hProcess:
        raise GuardError("提权进程未能启动")
    ctypes.windll.kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(info.hProcess)
    return int(code.value)

def elevate_detached(extra_args, cancel_message=None, nshow=1):
    if not is_windows():
        raise GuardError("当前系统不支持 UAC 提权")
    _ensure_uac_prompt_available()
    file_, params = _runas_target(extra_args)
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040
    info.lpVerb = "runas"
    info.lpFile = file_
    info.lpParameters = params
    info.lpDirectory = program_dir()
    info.nShow = int(nshow)
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        _raise_runas_error(ctypes.GetLastError(),
                           cancel_message or "UAC 提权被取消或失败，watch 已中止")
    if info.hProcess:
        ctypes.windll.kernel32.CloseHandle(info.hProcess)
    return 0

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

def find_hooks_dir(root):
    if not _is_git_repo(root):
        return None
    proc = _run_git(root, ["rev-parse", "--git-path", "hooks"])
    if proc.returncode != 0:
        return None
    hooks = proc.stdout.decode("utf-8", "replace").strip()
    if not os.path.isabs(hooks):
        hooks = os.path.join(root, hooks)
    return os.path.abspath(hooks)

def find_hook_path(root, name="pre-commit"):
    hooks = find_hooks_dir(root)
    return os.path.join(hooks, name) if hooks else None

def hook_backup_name(hook_name):
    return "%s.lintguard.bak" % hook_name

def is_lintguard_hook(content):
    return HOOK_MARK_PREFIX in (content or "")

def _read_hook_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""

def hook_script(root, hook_name, bak_name=None):
    runner = self_argv()
    quoted = " ".join('"%s"' % p.replace("\\", "/") for p in runner)
    root_fwd = os.path.abspath(root).replace("\\", "/")
    bak_name = bak_name or hook_backup_name(hook_name)
    mark = "%s %s hook" % (HOOK_MARK_PREFIX, hook_name)
    return (
        "#!/bin/sh\n%s\nROOT=\"%s\"\n%s check --staged --root \"$ROOT\"\n"
        "status=$?\nif [ $status -ne 0 ]; then\n  exit $status\nfi\n"
        "HOOK_DIR=$(dirname \"$0\")\nOLD=\"$HOOK_DIR/%s\"\n"
        "if [ -f \"$OLD\" ]; then\n  if [ -x \"$OLD\" ]; then\n    \"$OLD\" \"$@\"\n"
        "  else\n    sh \"$OLD\" \"$@\"\n  fi\n  exit $?\nfi\nexit 0\n"
    ) % (mark, root_fwd, quoted, bak_name)

def install_one_hook(root, hooks_dir, hook_name):
    hook = os.path.join(hooks_dir, hook_name)
    bak_name = hook_backup_name(hook_name)
    bak = os.path.join(hooks_dir, bak_name)
    if os.path.isfile(hook):
        existing = _read_hook_text(hook)
        if not is_lintguard_hook(existing):
            if not os.path.exists(bak):
                shutil.copy2(hook, bak)
                print("已备份旧 hook -> %s" % bak)
            else:
                print("检测到已有旧 hook 备份，保持不变: %s" % bak)
        else:
            print("检测到已安装的 lintGuard hook，将更新。")
    with open(hook, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(hook_script(root, hook_name, bak_name))
    try:
        os.chmod(hook, 0o755)
    except OSError:
        pass
    print("已安装 git %s hook: %s" % (hook_name, hook))
    return hook

def install_hook(root):
    if not shutil.which("git"):
        print("未找到 git，已跳过 git hook 安装。")
        return "skipped"
    if not _is_git_repo(root):
        print("未检测到 git 仓库，已跳过 git hook 安装。")
        return "skipped"
    hooks_dir = find_hooks_dir(root)
    if not hooks_dir:
        print("未检测到 git hooks 目录，已跳过 git hook 安装。")
        return "skipped"
    os.makedirs(hooks_dir, exist_ok=True)
    installed = [install_one_hook(root, hooks_dir, name) for name in HOOK_NAMES]
    return installed[0]

def uninstall_hooks(root):
    hooks_dir = find_hooks_dir(root)
    if not hooks_dir:
        return
    for name in HOOK_NAMES:
        hook = os.path.join(hooks_dir, name)
        if not os.path.isfile(hook) or not is_lintguard_hook(_read_hook_text(hook)):
            continue
        bak = os.path.join(hooks_dir, hook_backup_name(name))
        os.remove(hook)
        if os.path.isfile(bak):
            shutil.move(bak, hook)

def protected_paths(root):
    paths = [os.path.join(root, STATE_DIR), os.path.join(root, "lintGuard.exe")]
    if is_frozen():
        paths.append(os.path.abspath(sys.executable))
    hooks_dir = find_hooks_dir(root)
    if hooks_dir:
        for name in HOOK_NAMES:
            paths.append(os.path.join(hooks_dir, name))
            bak = os.path.join(hooks_dir, hook_backup_name(name))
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

def watch_log_path(root):
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    digest = hashlib.sha1(norm_path(root).encode("utf-8")).hexdigest()[:10]
    return os.path.join(base, "lintGuard", "logs", "watch-%s.log" % digest)

def watch_pid_path(root):
    return os.path.join(os.path.abspath(root), STATE_DIR, "watch.pid")

SW_HIDE = 0
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002

class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]

def process_image_path(pid):
    if not is_windows() or not pid:
        return None
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(32768)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
    except Exception:
        return None
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)
    return None

def parent_pid_of(pid):
    if not is_windows() or not pid:
        return None
    snap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap in (0, -1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF):
        return None
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not ctypes.windll.kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            return None
        target = int(pid)
        while True:
            if int(entry.th32ProcessID) == target:
                ppid = int(entry.th32ParentProcessID)
                return ppid if ppid and ppid != target else None
            if not ctypes.windll.kernel32.Process32NextW(snap, ctypes.byref(entry)):
                return None
    except Exception:
        return None
    finally:
        ctypes.windll.kernel32.CloseHandle(snap)

def watch_tree_root_pid(pid):
    current = int(pid)
    # 仅 PyInstaller onefile 需要上溯：父子进程映像同为 lintGuard.exe。
    # 源码运行时父进程也可能是 python.exe，不能按同名映像爬升。
    if not (is_windows() and is_frozen()):
        return current
    image = process_image_path(current)
    seen = set()
    while current and current not in seen:
        seen.add(current)
        ppid = parent_pid_of(current)
        if not ppid:
            break
        parent_image = process_image_path(ppid)
        if image and parent_image and norm_path(parent_image) == norm_path(image):
            current = ppid
            continue
        break
    return current

def console_is_independent():
    if not is_windows():
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        buf = (wintypes.DWORD * 64)()
        count = int(kernel32.GetConsoleProcessList(buf, 64) or 0)
        if count <= 0:
            return False
        own = norm_path(sys.executable)
        for i in range(min(count, 64)):
            pid = int(buf[i])
            image = process_image_path(pid)
            if not image:
                if pid != os.getpid():
                    return False
                continue
            if norm_path(image) != own:
                return False
        return True
    except Exception:
        return False

def hide_own_console():
    if not is_windows():
        return False
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if not hwnd:
            return False
        if not console_is_independent():
            return False
        ctypes.windll.user32.ShowWindow(hwnd, SW_HIDE)
        return True
    except Exception:
        return False

def disable_console_quick_edit():
    """Prevent a click inside the console from pausing install output."""
    if not is_windows():
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-10)
        mode = wintypes.DWORD()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        new_mode = (mode.value & ~0x0040) | 0x0080
        return bool(kernel32.SetConsoleMode(handle, new_mode))
    except Exception:
        return False

def write_watch_pid(root, pid=None):
    state = os.path.join(os.path.abspath(root), STATE_DIR)
    os.makedirs(state, exist_ok=True)
    value = int(pid if pid is not None else os.getpid())
    if is_windows():
        value = watch_tree_root_pid(value)
    with open(watch_pid_path(root), "w", encoding="utf-8") as fh:
        fh.write(str(value))
    return value

def kill_watch_tree(pid):
    if not pid:
        return
    targets = []
    try:
        targets.append(watch_tree_root_pid(int(pid)))
    except Exception:
        pass
    targets.append(int(pid))
    seen = set()
    for target in targets:
        if target in seen:
            continue
        seen.add(target)
        subprocess.run(["taskkill", "/PID", str(target), "/T", "/F"], capture_output=True)

def kill_watch_instances(root):
    """Stop watch processes for this root; do not match install/stop/uninstall."""
    from lintguard_proc import kill_matching_watch_instances
    return kill_matching_watch_instances(root)

def startup_dir():
    appdata = os.environ.get("APPDATA")
    return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup") if appdata else None

def watch_id_hash(root):
    return hashlib.sha1(norm_path(root).encode("utf-8")).hexdigest()[:10]

def shortcut_name(root):
    return "lintGuard-watch-%s.lnk" % watch_id_hash(root)

def watch_task_name(root):
    return "lintGuard-watch-%s" % watch_id_hash(root)

def _ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"

def _win_start_arg(value):
    text = str(value)
    if text == "" or any(ch in text for ch in ' \t"'):
        return '"' + text.replace('"', '\\"') + '"'
    return text

def current_user_id():
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or os.environ.get("COMPUTERNAME") or ""
    if domain and user:
        return "%s\\%s" % (domain, user)
    return user

def remove_startup_shortcut(root):
    folder = startup_dir()
    if not folder:
        return
    lnk = os.path.join(folder, shortcut_name(root))
    if os.path.isfile(lnk):
        try:
            os.remove(lnk)
            print("已删除旧启动快捷方式: %s" % lnk)
        except OSError as exc:
            print("无法删除旧启动快捷方式 %s: %s" % (lnk, exc))

SYSTEM_TASK_USER = "NT AUTHORITY\\SYSTEM"

def startup_task_register_ps(root):
    name = watch_task_name(root)
    root_abs = os.path.abspath(root)
    execute = self_argv()[0]
    argument = watch_task_argument(root_abs)
    return (
        "$ErrorActionPreference = 'Stop'; "
        "$action = New-ScheduledTaskAction -Execute %s -Argument %s -WorkingDirectory %s; "
        "$trigger = New-ScheduledTaskTrigger -AtStartup; "
        "$principal = New-ScheduledTaskPrincipal -UserId %s -LogonType ServiceAccount -RunLevel Highest; "
        "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero); "
        "Register-ScheduledTask -TaskName %s -Action $action -Trigger $trigger "
        "-Principal $principal -Settings $settings -Force | Out-Null; "
        "$task = Get-ScheduledTask -TaskName %s -ErrorAction Stop; "
        "if ($task.Principal.RunLevel.ToString() -ne 'Highest') { throw 'RunLevel 不是 Highest' }; "
        "if ($task.Principal.UserId -notmatch 'SYSTEM') { throw 'Principal 不是 SYSTEM' }"
    ) % (_ps_quote(execute), _ps_quote(argument), _ps_quote(root_abs),
         _ps_quote(SYSTEM_TASK_USER), _ps_quote(name), _ps_quote(name))

def startup_task_remove_ps(root):
    name = watch_task_name(root)
    return (
        "$ErrorActionPreference = 'SilentlyContinue'; "
        "Stop-ScheduledTask -TaskName %s; "
        "$t = Get-ScheduledTask -TaskName %s -ErrorAction SilentlyContinue; "
        "if ($t) { Unregister-ScheduledTask -TaskName %s -Confirm:$false }"
    ) % (_ps_quote(name), _ps_quote(name), _ps_quote(name))

def remove_startup_task(root):
    if not is_windows():
        return
    name = watch_task_name(root)
    subprocess.run(["schtasks", "/End", "/TN", name],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
    subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                    startup_task_remove_ps(root)],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
    subprocess.run(["schtasks", "/Delete", "/TN", name, "/F"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")

def watch_task_argument(root):
    root_abs = os.path.abspath(root)
    if is_frozen():
        return 'watch --root "%s" --hidden' % root_abs
    return '"%s" watch --root "%s" --hidden' % (_entry_script(), root_abs)

def create_startup_task(root):
    if not is_windows():
        print("非 Windows，跳过开机计划任务。")
        return None
    if not is_admin():
        raise GuardError("创建最高权限开机计划任务需要管理员权限")
    name = watch_task_name(root)
    proc = subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                           startup_task_register_ps(root)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        detail = ((proc.stdout or "") + (proc.stderr or "")).strip()
        raise GuardError("创建开机计划任务失败: %s" % (detail or name))
    print("已创建最高权限开机计划任务: %s" % name)
    remove_startup_shortcut(root)
    return name

create_logon_task = create_startup_task
remove_logon_task = remove_startup_task

FILE_NOTIFY_CHANGE_FILE_NAME = 0x00000001
FILE_NOTIFY_CHANGE_DIR_NAME = 0x00000002
FILE_NOTIFY_CHANGE_SIZE = 0x00000008
FILE_NOTIFY_CHANGE_LAST_WRITE = 0x00000010
WATCH_CHANGE_FLAGS = (
    FILE_NOTIFY_CHANGE_FILE_NAME | FILE_NOTIFY_CHANGE_DIR_NAME
    | FILE_NOTIFY_CHANGE_SIZE | FILE_NOTIFY_CHANGE_LAST_WRITE
)
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x00000102
MB_OK = 0x00000000
MB_ICONERROR = 0x00000010
MB_SETFOREGROUND = 0x00010000
MB_TOPMOST = 0x00040000
NOTIFY_ISSUE_LIMIT = 5


def _handle_invalid(handle):
    if handle in (None, 0):
        return True
    try:
        value = int(handle)
    except (TypeError, ValueError):
        return True
    return value in (-1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF)


def _kernel32_watch():
    kernel32 = ctypes.windll.kernel32
    kernel32.FindFirstChangeNotificationW.argtypes = [
        wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
    kernel32.FindFirstChangeNotificationW.restype = wintypes.HANDLE
    kernel32.FindNextChangeNotification.argtypes = [wintypes.HANDLE]
    kernel32.FindNextChangeNotification.restype = wintypes.BOOL
    kernel32.FindCloseChangeNotification.argtypes = [wintypes.HANDLE]
    kernel32.FindCloseChangeNotification.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    return kernel32


def open_change_notification(root):
    if not is_windows():
        return None
    try:
        handle = _kernel32_watch().FindFirstChangeNotificationW(
            os.path.abspath(root), True, WATCH_CHANGE_FLAGS)
    except Exception:
        return None
    return None if _handle_invalid(handle) else handle


def next_change_notification(handle):
    if not is_windows() or _handle_invalid(handle):
        return False
    try:
        return bool(_kernel32_watch().FindNextChangeNotification(handle))
    except Exception:
        return False


def close_change_notification(handle):
    if not is_windows() or _handle_invalid(handle):
        return
    try:
        _kernel32_watch().FindCloseChangeNotification(handle)
    except Exception:
        pass


def wait_change_notification(handle, timeout_ms):
    """True=changed, False=timeout, None=API failure."""
    if not is_windows() or _handle_invalid(handle):
        return None
    try:
        result = int(_kernel32_watch().WaitForSingleObject(handle, int(timeout_ms)))
    except Exception:
        return None
    if result == WAIT_OBJECT_0:
        return True
    if result == WAIT_TIMEOUT:
        return False
    return None


def drain_change_notification(handle):
    while True:
        state = wait_change_notification(handle, 0)
        if state is None:
            return False
        if not state:
            return True
        if not next_change_notification(handle):
            return False


WTS_NO_SESSION = 0xFFFFFFFF


def current_process_session_id():
    if not is_windows():
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        session_id = wintypes.DWORD()
        pid = int(kernel32.GetCurrentProcessId())
        if not kernel32.ProcessIdToSessionId(pid, ctypes.byref(session_id)):
            return None
        return int(session_id.value)
    except Exception:
        return None


def active_console_session_id():
    if not is_windows():
        return None
    try:
        sid = int(ctypes.windll.kernel32.WTSGetActiveConsoleSessionId())
    except Exception:
        return None
    if sid in (0, WTS_NO_SESSION, 0xFFFFFFFFFFFFFFFF):
        return None
    return sid


def _wts_send_message(session_id, title, text, flags):
    title_s, text_s = str(title), str(text)
    response = wintypes.DWORD()
    wchar = ctypes.sizeof(wintypes.WCHAR)
    ok = ctypes.windll.wtsapi32.WTSSendMessageW(
        None, int(session_id), title_s, len(title_s) * wchar,
        text_s, len(text_s) * wchar, int(flags), 0, ctypes.byref(response), True)
    if not ok:
        return 0
    return int(response.value)


def show_message_box(title, text):
    if not is_windows():
        return 0
    try:
        flags = MB_OK | MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST
        session_id = current_process_session_id()
        if session_id == 0:
            target = active_console_session_id()
            if not target:
                return 0
            return int(_wts_send_message(target, title, text, flags) or 0)
        return int(ctypes.windll.user32.MessageBoxW(None, str(text), str(title), flags))
    except Exception:
        return 0


def issues_signature(issues):
    return "\n".join(
        "%s|%s|%s|%s" % (getattr(i, "path", ""), getattr(i, "rule_id", ""),
                         getattr(i, "line", "") or "", getattr(i, "message", ""))
        for i in (issues or [])
    )


def format_violation_message(root, issues, checked, error_log):
    lines = [
        "lintGuard 发现代码规范问题。",
        "",
        "项目: %s" % os.path.abspath(root),
        "检查文件数: %d" % len(checked or []),
        "问题数: %d" % len(issues or []),
        "",
    ]
    shown = 0
    grouped = {}
    for issue in issues or []:
        grouped.setdefault(issue.path, []).append(issue)
    for path, items in grouped.items():
        if shown >= NOTIFY_ISSUE_LIMIT:
            break
        lines.append("FAIL %s" % path)
        for issue in items:
            if shown >= NOTIFY_ISSUE_LIMIT:
                break
            lines.append(issue.format())
            shown += 1
    remain = max(0, len(issues or []) - shown)
    if remain:
        lines.append("其余 %d 条见错误日志。" % remain)
    lines.extend([
        "",
        "错误日志: %s" % error_log,
        "",
        "监控仍在后台继续运行。点击“确定”关闭本窗口。",
    ])
    return "\n".join(lines)


class ViolationNotifier(object):
    def __init__(self, enabled=True, shower=None):
        self.enabled = bool(enabled)
        self.shower = shower or show_message_box
        self._lock = threading.Lock()
        self._last_sig = None
        self._thread = None
        self._pending = None

    def notify(self, signature, text):
        if not self.enabled or not signature:
            return False
        with self._lock:
            if signature == self._last_sig:
                return False
            if self._thread is not None and self._thread.is_alive():
                self._pending = (signature, text)
                return False
            self._start_locked(signature, text)
            return True

    def clear(self):
        with self._lock:
            self._last_sig = None
            self._pending = None

    def wait_idle(self, timeout=None):
        thread = None
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _start_locked(self, signature, text):
        self._last_sig = signature
        self._pending = None
        self._thread = threading.Thread(
            target=self._run, args=(text,), name="lintGuardNotify", daemon=True)
        self._thread.start()

    def _run(self, text):
        try:
            self.shower("lintGuard", text)
        except Exception:
            pass
        with self._lock:
            pending = self._pending
            self._pending = None
            if pending and pending[0] != self._last_sig:
                self._start_locked(pending[0], pending[1])


def start_watch_process(root, no_elevate=None):
    root_abs = os.path.abspath(root)
    if no_elevate is None:
        no_elevate = not is_admin()
    argv = self_argv() + ["watch", "--root", root_abs, "--hidden"]
    if no_elevate:
        argv.append("--no-elevate")
    log_path = watch_log_path(root)
    if is_windows():
        # Start-Process 隐藏启动独立进程，且不把安装器的 stdout/stderr 管道交给 watch。
        arg_items = ",".join(_ps_quote(_win_start_arg(a)) for a in argv[1:])
        ps = (
            "$ErrorActionPreference = 'Stop'; "
            "$env:PYINSTALLER_RESET_ENVIRONMENT = '1'; "
            "Get-ChildItem Env: | Where-Object { $_.Name -like '_PYI*' -or $_.Name -like '_MEIPASS*' } | "
            "ForEach-Object { Remove-Item -LiteralPath ('Env:' + $_.Name) -ErrorAction SilentlyContinue }; "
            "$p = Start-Process -FilePath %s -ArgumentList @(%s) -WorkingDirectory %s "
            "-WindowStyle Hidden -PassThru; "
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
    try:
        write_watch_pid(root, pid)
    except OSError:
        state = os.path.join(root, STATE_DIR)
        os.makedirs(state, exist_ok=True)
        with open(watch_pid_path(root), "w", encoding="utf-8") as fh:
            fh.write(str(pid))
    print("已在后台启动保存监听进程 PID %s" % pid)
    print("watch 日志: %s" % log_path)
    return pid
