# -*- coding: utf-8 -*-
"""Watch 扩展名保护：按 inode 识别代码文件被改扩展名，并在原路径空闲时恢复。"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

ADMIN_HINT = "管理员可停止/卸载监控后修改"
GENERIC_READ = 0x80000000
FILE_SHARE_ALL = 0x00000007
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
INVALID_HANDLE_VALUES = (-1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF)


class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", wintypes.FILETIME),
        ("ftLastAccessTime", wintypes.FILETIME),
        ("ftLastWriteTime", wintypes.FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


def _fwd(path):
    return (path or "").replace("\\", "/")


def _path_key(path):
    p = _fwd(path).strip("/")
    return p.lower() if os.name == "nt" else p


def _ext(path):
    return os.path.splitext(path)[1].lower()


def _handle_invalid(handle):
    if handle in (None, 0):
        return True
    try:
        value = int(handle)
    except (TypeError, ValueError):
        return True
    return value in INVALID_HANDLE_VALUES


def windows_file_id(path):
    """Return (volume_serial, file_index) when st_ino is unavailable."""
    if os.name != "nt":
        return None
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateFileW(
        os.path.abspath(path), 0, FILE_SHARE_ALL, None, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS, None)
    if _handle_invalid(handle):
        return None
    try:
        info = BY_HANDLE_FILE_INFORMATION()
        if not kernel32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            return None
        index = (int(info.nFileIndexHigh) << 32) | int(info.nFileIndexLow)
        if not index:
            return None
        return (int(info.dwVolumeSerialNumber), index)
    except Exception:
        return None
    finally:
        try:
            kernel32.CloseHandle(handle)
        except Exception:
            pass


def file_identity(path, st=None):
    """Stable file id: (st_dev, st_ino), with Windows/ino=0 fallback. None if unusable."""
    try:
        st = st or os.stat(path)
    except OSError:
        return None
    ino = int(getattr(st, "st_ino", 0) or 0)
    dev = int(getattr(st, "st_dev", 0) or 0)
    if ino:
        return ("stat", dev, ino)
    win_id = windows_file_id(path)
    if win_id:
        return ("win", win_id[0], win_id[1])
    return None


def snapshot_meta(full):
    try:
        st = os.stat(full)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, file_identity(full, st))


def snapshot_ident(meta):
    if not meta:
        return None
    if isinstance(meta, (tuple, list)) and len(meta) >= 3:
        return meta[2]
    if isinstance(meta, dict):
        return meta.get("ident")
    return None


def _excluded_dir(rel, cfg):
    rel_n = _fwd(rel).strip("/")
    parts = [p for p in rel_n.split("/") if p and p != "."]
    egg = (lambda n: n.lower().endswith(".egg-info")) if os.name == "nt" else (lambda n: n.endswith(".egg-info"))
    if any(egg(p) for p in parts):
        return True
    cur = "/".join(parts)
    for pat in cfg.get("exclude_dirs") or []:
        pat_n = _fwd(pat).strip("/")
        if pat_n == "":
            return True
        if "/" not in pat_n:
            if any(_path_key(p) == _path_key(pat_n) for p in parts):
                return True
        else:
            pk, ck = _path_key(pat_n), _path_key(cur)
            if ck == pk or ck.startswith(pk + "/"):
                return True
    return False


def iter_project_all_files(root, cfg):
    """Yield every file under the project, including non-code extensions."""
    root = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = ""
        dirnames[:] = [d for d in dirnames
                       if not _excluded_dir((d if not rel_dir else rel_dir + "/" + d), cfg)]
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if rel.startswith(".."):
                continue
            yield full, rel


def _index_identities(root, cfg):
    found = {}
    for full, rel in iter_project_all_files(root, cfg):
        ident = file_identity(full)
        if not ident:
            continue
        found.setdefault(ident, []).append((full, rel))
    return found


def _issue(path, message):
    class _Issue(object):
        def __init__(self):
            self.path, self.rule_id, self.message, self.line = path, "extension_change", message, None

        def format(self):
            return "  [%s] %s" % (self.rule_id, self.message)

    return _Issue()


def make_extension_issue(issue_cls, path, message):
    if issue_cls is None:
        return _issue(path, message)
    return issue_cls(path, "extension_change", message)


def restore_extension_renames(root, cfg, prev_snap, issue_cls=None, now_snap=None):
    """Restore code files whose inode now sits on a different extension.

    Same-extension rename is allowed. Missing inode (deleted) is ignored.
    Never overwrite an occupied original path.
    """
    if not cfg.get("protect_extension_rename", True):
        return []
    if not prev_snap:
        return []
    root = os.path.abspath(root)
    if now_snap is not None:
        code_index = {}
        for rel, meta in now_snap.items():
            ident = snapshot_ident(meta)
            if ident:
                code_index.setdefault(ident, []).append(
                    (os.path.join(root, rel.replace("/", os.sep)), rel))
        missing = any(
            snapshot_ident(meta) and snapshot_ident(meta) not in code_index
            for meta in prev_snap.values())
        current = _index_identities(root, cfg) if missing else code_index
    else:
        current = _index_identities(root, cfg)
    issues = []
    seen = set()
    for old_rel, meta in prev_snap.items():
        ident = snapshot_ident(meta)
        if not ident:
            continue
        old_ext = _ext(old_rel)
        matches = current.get(ident) or []
        if not matches:
            continue
        old_full = os.path.join(root, old_rel.replace("/", os.sep))
        for new_full, new_rel in matches:
            if _path_key(new_rel) == _path_key(old_rel):
                continue
            if _ext(new_rel) == old_ext:
                continue
            key = (ident, _path_key(old_rel), _path_key(new_rel))
            if key in seen:
                continue
            seen.add(key)
            occupied = os.path.exists(old_full)
            if occupied:
                msg = ("代码文件扩展名被修改: %s -> %s。原路径已存在，未覆盖。%s。"
                       % (old_rel, new_rel, ADMIN_HINT))
                issues.append(make_extension_issue(issue_cls, old_rel, msg))
                continue
            try:
                parent = os.path.dirname(old_full)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                os.rename(new_full, old_full)
            except OSError as exc:
                msg = ("代码文件扩展名被修改: %s -> %s。恢复失败: %s。%s。"
                       % (old_rel, new_rel, exc, ADMIN_HINT))
                issues.append(make_extension_issue(issue_cls, old_rel, msg))
                continue
            msg = ("代码文件扩展名被修改: %s -> %s。已恢复为原路径。%s。"
                   % (old_rel, new_rel, ADMIN_HINT))
            issues.append(make_extension_issue(issue_cls, old_rel, msg))
            current = _index_identities(root, cfg)
            break
    return issues
