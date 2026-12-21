#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Watch process discovery: match watch command lines and same-root listeners."""
from __future__ import annotations

import ctypes, json, os, shutil, subprocess, sys
from ctypes import wintypes

from lineguard_win import (
    GuardError, is_windows, kill_watch_tree, norm_path, parent_pid_of,
    watch_pid_path, watch_task_name, watch_tree_root_pid, _ps_quote,
)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class WatchRunningError(GuardError):
    """Raised when install/watch is refused because a listener is already running."""


def pid_is_alive(pid):
    if not pid:
        return False
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if not is_windows():
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return int(code.value) == 259
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def parse_cmdline(cmdline):
    if not cmdline:
        return []
    if not is_windows():
        import shlex
        return shlex.split(cmdline)
    argc = ctypes.c_int(0)
    ctypes.windll.shell32.CommandLineToArgvW.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    ctypes.windll.shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    argv = ctypes.windll.shell32.CommandLineToArgvW(str(cmdline), ctypes.byref(argc))
    if not argv:
        return []
    try:
        return [argv[i] for i in range(int(argc.value))]
    finally:
        ctypes.windll.kernel32.LocalFree(argv)


def cmdline_watch_root(cmdline):
    """Return --root value if cmdline is a watch command; None if not watch; '' if watch without --root."""
    args = parse_cmdline(cmdline)
    if not any(str(a).lower() == "watch" for a in args):
        return None
    for i, arg in enumerate(args):
        if arg == "--root" and i + 1 < len(args):
            return args[i + 1]
        if str(arg).startswith("--root="):
            return str(arg).split("=", 1)[1]
    return ""


def same_root(left, right):
    if not left or not right:
        return False
    try:
        return norm_path(left) == norm_path(right)
    except Exception:
        return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def _candidate_filter():
    names = ["LineGuard.exe", "python.exe", "pythonw.exe", "python3.exe",
             os.path.basename(sys.executable or "")]
    uniq = []
    for name in names:
        if name and name not in uniq:
            uniq.append(name)
    return " OR ".join("Name='%s'" % n.replace("'", "") for n in uniq)


def powershell_exe():
    found = shutil.which("powershell") or shutil.which("powershell.exe")
    if found:
        return found
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return candidate if os.path.isfile(candidate) else "powershell.exe"


def iter_candidate_processes():
    if not is_windows():
        return []
    ps = (
        "$rows = @(Get-CimInstance Win32_Process -Filter \"%s\" | "
        "Select-Object ProcessId, CommandLine); "
        "if ($rows.Count -eq 0) { '[]' } else { $rows | ConvertTo-Json -Compress }"
    ) % _candidate_filter()
    try:
        proc = subprocess.run(
            [powershell_exe(), "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return []
    raw = (proc.stdout or "").strip() or "[]"
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    rows = []
    for item in data or []:
        try:
            pid = int(item.get("ProcessId"))
        except (TypeError, ValueError, AttributeError):
            continue
        rows.append((pid, item.get("CommandLine") or ""))
    return rows


def process_command_line(pid):
    for item_pid, cmd in iter_candidate_processes():
        if item_pid == int(pid):
            return cmd or None
    if not is_windows() or not pid:
        return None
    ps = "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)
    try:
        proc = subprocess.run(
            [powershell_exe(), "-NoProfile", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    text = (proc.stdout or "").strip()
    return text or None


def read_watch_pid(root):
    path = watch_pid_path(root)
    if not os.path.isfile(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return 0


def related_self_pids():
    pids = {os.getpid()}
    try:
        pids.add(int(watch_tree_root_pid(os.getpid()) or 0))
    except Exception:
        pass
    try:
        ppid = parent_pid_of(os.getpid())
        if ppid:
            pids.add(int(ppid))
    except Exception:
        pass
    pids.discard(0)
    return pids


def list_watch_pids(root, exclude_pid=None):
    root_abs = os.path.abspath(root)
    exclude = related_self_pids()
    if exclude_pid:
        try:
            exclude.add(int(exclude_pid))
        except (TypeError, ValueError):
            pass
    found = []
    file_pid = read_watch_pid(root)
    if file_pid and file_pid not in exclude and pid_is_alive(file_pid):
        cmd = process_command_line(file_pid)
        watch_root = cmdline_watch_root(cmd) if cmd else None
        if (not cmd) or watch_root == "" or same_root(watch_root, root_abs):
            found.append(file_pid)
    for pid, cmd in iter_candidate_processes():
        if pid in exclude or pid in found or not cmd:
            continue
        watch_root = cmdline_watch_root(cmd)
        if watch_root and same_root(watch_root, root_abs):
            found.append(pid)
    return found


def find_existing_watch(root, exclude_pid=None):
    pids = list_watch_pids(root, exclude_pid=exclude_pid)
    return pids[0] if pids else None


def existing_watch_message(root, pid, again="安装器"):
    return (
        "检测到该目录已有保存监听运行 (PID %s)。"
        "本次重复启动已被拒绝，未启动新监听。"
        "请先以管理员身份运行 `LineGuard.exe stop --root \"%s\"` "
        "停止旧监听，再重新运行安装器/watch。"
        % (pid, os.path.abspath(root))
    )


def kill_matching_watch_instances(root):
    """Stop watch processes for this root; ignore install/stop/uninstall."""
    if not is_windows():
        return
    me = os.getpid()
    for pid in list_watch_pids(root):
        if pid == me:
            continue
        kill_watch_tree(pid)


def stop_watch_task(root):
    """End a running startup task but keep the task registration."""
    if not is_windows():
        return
    name = watch_task_name(root)
    subprocess.run(["schtasks", "/End", "/TN", name],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        subprocess.run(
            [powershell_exe(), "-NoProfile", "-WindowStyle", "Hidden", "-Command",
             "Stop-ScheduledTask -TaskName %s -ErrorAction SilentlyContinue" % _ps_quote(name)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        pass


def remove_watch_pid(root):
    path = watch_pid_path(root)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass
