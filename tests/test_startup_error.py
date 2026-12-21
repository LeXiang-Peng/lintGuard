# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
import lineguard  # noqa: E402


class StartupErrorDialogTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lineguard-startup-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.calls = []

    def fake_box(self, title, text):
        self.calls.append((title, text))
        return 1

    def run_main(self, args, stdout_tty, stderr_tty=False):
        with mock.patch.object(lineguard, "show_message_box", side_effect=self.fake_box):
            with mock.patch.object(sys.stdout, "isatty", return_value=stdout_tty), \
                    mock.patch.object(sys.stderr, "isatty", return_value=stderr_tty):
                return lineguard.main(args)

    def test_path_reject_dialog_when_interactive(self):
        args = ["install", "--root", "C:\\", "--no-elevate", "--no-acl", "--no-watch"]
        code = self.run_main(args, stdout_tty=True)
        self.assertEqual(code, 2)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "LineGuard 无法启动")
        self.assertIn("拒绝安装到磁盘根目录", self.calls[0][1])

        self.calls[:] = []
        desk = lineguard._desktop_candidates()[0]
        if os.path.isdir(desk):
            code = self.run_main(
                ["install", "--root", desk, "--no-elevate", "--no-acl", "--no-watch"],
                stdout_tty=False, stderr_tty=True)
            self.assertEqual(code, 2)
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(self.calls[0][0], "LineGuard 无法启动")
            self.assertIn("拒绝安装到桌面目录本身", self.calls[0][1])

    def test_cmd_install_path_reject_no_dialog_when_not_interactive(self):
        with self.assertRaises(lineguard.GuardError) as ctx:
            lineguard.validate_install_root("C:\\")
        self.assertIn("拒绝安装到磁盘根目录", str(ctx.exception))
        code = self.run_main(
            ["install", "--root", "C:\\", "--no-elevate", "--no-acl", "--no-watch"],
            stdout_tty=False, stderr_tty=False)
        self.assertEqual(code, 2)
        self.assertEqual(self.calls, [])

    def test_check_does_not_show_startup_dialog(self):
        missing = os.path.join(self.dir, "missing-root")
        code = self.run_main(["check", "--root", missing], stdout_tty=True, stderr_tty=True)
        self.assertEqual(code, 2)
        self.assertEqual(self.calls, [])

    def test_watch_running_keeps_duplicate_title(self):
        err = lineguard.WatchRunningError("本次重复启动已被拒绝，未启动新监听")
        with mock.patch.object(lineguard, "cmd_install", side_effect=err):
            code = self.run_main(
                ["install", "--root", self.dir, "--no-elevate", "--no-acl", "--no-watch"],
                stdout_tty=True)
        self.assertEqual(code, 2)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "LineGuard 重复启动")
        self.assertIn("本次重复启动已被拒绝", self.calls[0][1])

    def test_generic_elevate_failure_does_not_repeat_dialog(self):
        with mock.patch.object(lineguard, "is_windows", return_value=True), \
                mock.patch.object(lineguard, "is_admin", return_value=False), \
                mock.patch.object(lineguard, "elevate_and_wait", return_value=2):
            code = self.run_main(
                ["install", "--root", self.dir, "--no-acl", "--no-watch"],
                stdout_tty=True)
        self.assertEqual(code, 2)
        self.assertEqual(self.calls, [])
        self.assertTrue(lineguard.is_generic_elevate_failure(
            lineguard.GuardError("提权安装失败，退出码 2")))
        self.assertTrue(lineguard.is_generic_elevate_failure(
            lineguard.GuardError("提权停止监听失败，退出码 2")))

        self.calls[:] = []
        with mock.patch.object(lineguard, "is_windows", return_value=True), \
                mock.patch.object(lineguard, "is_admin", return_value=False), \
                mock.patch.object(lineguard, "elevate_and_wait", return_value=2):
            code = self.run_main(["stop", "--root", self.dir], stdout_tty=True)
        self.assertEqual(code, 2)
        self.assertEqual(self.calls, [])

    def test_uac_cancel_still_shows_dialog(self):
        cancel = lineguard.GuardError("UAC 提权被取消或失败，安装已中止")
        with mock.patch.object(lineguard, "is_windows", return_value=True), \
                mock.patch.object(lineguard, "is_admin", return_value=False), \
                mock.patch.object(lineguard, "elevate_and_wait", side_effect=cancel):
            code = self.run_main(
                ["install", "--root", self.dir, "--no-acl", "--no-watch"],
                stdout_tty=True)
        self.assertEqual(code, 2)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "LineGuard 无法启动")
        self.assertIn("UAC 提权被取消或失败", self.calls[0][1])


if __name__ == "__main__":
    unittest.main()
