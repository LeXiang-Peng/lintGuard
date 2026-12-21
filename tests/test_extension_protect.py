# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ERROR_LOG_RE = re.compile(
    r"^lineguard-errors-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{3}\.log$")
ERROR_STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "lineguard.py")
sys.path.insert(0, ROOT)
import lineguard  # noqa: E402
import lineguard_protect  # noqa: E402


def py_cmd(*args):
    return [sys.executable, SRC] + list(args)


def write(path, content):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = content if content.endswith("\n") else content + "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(data)


class TempProject:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="lineguard-ext-")

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class ExtensionProtectTests(unittest.TestCase):
    def setUp(self):
        self.proj = TempProject()
        self.addCleanup(self.proj.cleanup)
        self.cfg = lineguard.load_config(self.proj.dir)

    def _snap(self):
        return lineguard.snapshot_files(self.proj.dir, self.cfg)

    def test_snapshot_records_inode(self):
        path = os.path.join(self.proj.dir, "keep.py")
        write(path, "print(1)\n")
        snap = self._snap()
        self.assertIn("keep.py", snap)
        ident = lineguard_protect.snapshot_ident(snap["keep.py"])
        self.assertIsNotNone(ident)
        st = os.stat(path)
        if int(getattr(st, "st_ino", 0) or 0):
            self.assertEqual(ident[0], "stat")
            self.assertEqual(ident[1], int(st.st_dev))
            self.assertEqual(ident[2], int(st.st_ino))

    def test_rename_extension_restored(self):
        src = os.path.join(self.proj.dir, "app.py")
        dst = os.path.join(self.proj.dir, "app.txt")
        write(src, "print('keep')\n")
        prev = self._snap()
        os.rename(src, dst)
        issues = lineguard_protect.restore_extension_renames(
            self.proj.dir, self.cfg, prev, issue_cls=lineguard.Issue)
        self.assertTrue(os.path.isfile(src), "扩展名变更后应恢复原路径")
        self.assertFalse(os.path.exists(dst))
        with open(src, "r", encoding="utf-8") as fh:
            self.assertIn("keep", fh.read())
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].rule_id, "extension_change")
        self.assertIn("app.py -> app.txt", issues[0].message)
        self.assertIn("管理员可停止/卸载监控后修改", issues[0].message)

    def test_same_extension_rename_allowed(self):
        src = os.path.join(self.proj.dir, "old.py")
        dst = os.path.join(self.proj.dir, "new.py")
        write(src, "print(2)\n")
        prev = self._snap()
        os.rename(src, dst)
        issues = lineguard_protect.restore_extension_renames(
            self.proj.dir, self.cfg, prev, issue_cls=lineguard.Issue)
        self.assertEqual(issues, [])
        self.assertTrue(os.path.isfile(dst))
        self.assertFalse(os.path.exists(src))

    def test_occupied_original_not_overwritten(self):
        src = os.path.join(self.proj.dir, "main.py")
        dst = os.path.join(self.proj.dir, "main.bak")
        write(src, "print('old')\n")
        prev = self._snap()
        os.rename(src, dst)
        write(src, "print('new')\n")
        issues = lineguard_protect.restore_extension_renames(
            self.proj.dir, self.cfg, prev, issue_cls=lineguard.Issue)
        self.assertTrue(os.path.isfile(src))
        self.assertTrue(os.path.isfile(dst), "原路径占用时不得覆盖，改名文件应保留")
        with open(src, "r", encoding="utf-8") as fh:
            self.assertIn("new", fh.read())
        with open(dst, "r", encoding="utf-8") as fh:
            self.assertIn("old", fh.read())
        self.assertEqual(len(issues), 1)
        self.assertIn("未覆盖", issues[0].message)
        self.assertIn("main.py -> main.bak", issues[0].message)

    def test_deleted_file_not_treated_as_rename(self):
        src = os.path.join(self.proj.dir, "gone.py")
        write(src, "print(3)\n")
        prev = self._snap()
        os.remove(src)
        issues = lineguard_protect.restore_extension_renames(
            self.proj.dir, self.cfg, prev, issue_cls=lineguard.Issue)
        self.assertEqual(issues, [])
        self.assertFalse(os.path.exists(src))

    def test_switch_off_does_not_restore(self):
        src = os.path.join(self.proj.dir, "free.py")
        dst = os.path.join(self.proj.dir, "free.txt")
        write(src, "print(4)\n")
        prev = self._snap()
        os.rename(src, dst)
        cfg = dict(self.cfg)
        cfg["protect_extension_rename"] = False
        issues = lineguard_protect.restore_extension_renames(
            self.proj.dir, cfg, prev, issue_cls=lineguard.Issue)
        self.assertEqual(issues, [])
        self.assertTrue(os.path.isfile(dst))
        self.assertFalse(os.path.exists(src))

    def test_ino_zero_fallback_identity(self):
        path = os.path.join(self.proj.dir, "fid.py")
        write(path, "print(5)\n")

        class FakeStat(object):
            st_ino = 0
            st_dev = 1

        ident = lineguard_protect.file_identity(path, FakeStat())
        real = lineguard_protect.file_identity(path)
        self.assertIsNotNone(real)
        if os.name == "nt":
            self.assertIsNotNone(ident)
            self.assertEqual(ident[0], "win")
        else:
            self.assertEqual(ident, real)

    def test_watch_restores_and_writes_dated_log(self):
        src = os.path.join(self.proj.dir, "watchme.py")
        dst = os.path.join(self.proj.dir, "watchme.txt")
        write(src, "print(6)\n")
        proc = subprocess.Popen(
            py_cmd("watch", "--root", self.proj.dir, "--interval", "0.3",
                   "--no-elevate", "--no-notify"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace",
        )
        buf = []

        def _reader():
            try:
                for line in proc.stdout:
                    buf.append(line)
            except Exception:
                pass

        threading.Thread(target=_reader, daemon=True).start()

        def _stop():
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
            if proc.stdout:
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            try:
                os.remove(lineguard.watch_log_path(self.proj.dir))
            except OSError:
                pass

        self.addCleanup(_stop)
        time.sleep(1.2)
        os.rename(src, dst)
        deadline = time.time() + 8
        log_path = None
        hit = False
        while time.time() < deadline:
            restored = os.path.isfile(src) and not os.path.exists(dst)
            logs = [name for name in os.listdir(self.proj.dir) if ERROR_LOG_RE.match(name)]
            text = "".join(buf)
            if restored and logs and "extension_change" in text:
                log_path = os.path.join(self.proj.dir, logs[0])
                hit = True
                break
            time.sleep(0.2)
        _stop()
        self.assertTrue(hit, "watch 未恢复扩展名或未写毫秒日志:\n" + "".join(buf))
        with open(log_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertRegex(content, ERROR_STAMP_RE)
        self.assertIn("extension_change", content)
        self.assertIn("watchme.py -> watchme.txt", content)
        self.assertIn("管理员可停止/卸载监控后修改", content)


if __name__ == "__main__":
    unittest.main()
