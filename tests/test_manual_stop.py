# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "lintguard.py")
sys.path.insert(0, ROOT)
import lintguard  # noqa: E402
import lintguard_proc  # noqa: E402


def py_cmd(*args):
    return [sys.executable, SRC] + list(args)


def run_lg(args, timeout=30):
    return subprocess.run(
        py_cmd(*args), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout,
    )


def write(path, content):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = content if content.endswith("\n") else content + "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(data)


def pid_alive(pid):
    probe = subprocess.run(["tasklist", "/FI", "PID eq %s" % pid], capture_output=True, text=True)
    return str(pid) in (probe.stdout or "")


def wait_pid_file(root, timeout=8):
    path = lintguard.watch_pid_path(root)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as fh:
                raw = fh.read().strip()
            if raw.isdigit() and pid_alive(int(raw)):
                return int(raw)
        time.sleep(0.1)
    raise AssertionError("watch.pid 未就绪: %s" % path)


def wait_dead(pid, timeout=8):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.1)
    return False


class ManualStopTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lintguard-stop-")
        write(os.path.join(self.dir, "ok.py"), "print(1)\n")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.addCleanup(self._cleanup_watch)

    def _cleanup_watch(self):
        try:
            lintguard.cmd_stop(self.dir, elevate=False)
        except Exception:
            pass
        pid_path = lintguard.watch_pid_path(self.dir)
        if os.path.isfile(pid_path):
            try:
                with open(pid_path, "r", encoding="utf-8") as fh:
                    pid = int(fh.read().strip())
                lintguard.kill_watch_tree(pid)
            except Exception:
                pass
        try:
            os.remove(lintguard.watch_log_path(self.dir))
        except OSError:
            pass

    def _start_watch(self):
        proc = subprocess.Popen(
            py_cmd("watch", "--root", self.dir, "--interval", "0.3", "--no-elevate", "--no-notify"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace",
        )
        def _stop_proc():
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
        self.addCleanup(_stop_proc)
        pid = wait_pid_file(self.dir)
        return proc, pid

    def test_cmdline_watch_root_quoted_and_unquoted(self):
        quoted = '"C:\\Tools\\lintGuard.exe" watch --root "C:\\work\\my proj" --hidden'
        plain = "C:\\Python\\python.exe C:\\src\\lintguard.py watch --root C:\\work\\proj --hidden"
        self.assertEqual(lintguard_proc.cmdline_watch_root(quoted), "C:\\work\\my proj")
        self.assertEqual(lintguard_proc.cmdline_watch_root(plain), "C:\\work\\proj")
        self.assertIsNone(lintguard_proc.cmdline_watch_root(
            '"C:\\Tools\\lintGuard.exe" install --root "C:\\work\\proj" --no-watch'))
        self.assertIsNone(lintguard_proc.cmdline_watch_root(
            '"C:\\Tools\\lintGuard.exe" stop --root "C:\\work\\proj"'))
        self.assertTrue(lintguard_proc.same_root("C:\\work\\proj", "C:/work/proj"))

    def test_install_refuses_when_watch_running_then_stop_allows_reinstall(self):
        proc, pid = self._start_watch()
        refused = run_lg(["install", "--root", self.dir, "--no-elevate", "--no-acl", "--no-shortcut"])
        self.assertNotEqual(refused.returncode, 0, refused.stdout + refused.stderr)
        self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
        text = refused.stdout + refused.stderr
        self.assertIn("检测到该目录已有保存监听运行", text)
        self.assertIn("本次重复启动已被拒绝，未启动新监听", text)
        self.assertIn("lintGuard.exe stop --root", text)
        self.assertIn("请先以管理员身份运行", text)
        self.assertIn("停止旧监听，再重新运行安装器/watch", text)
        self.assertTrue(pid_alive(pid), "旧 watch 不应被安装器杀掉")
        self.assertIsNone(proc.poll())
        stopped = run_lg(["stop", "--root", self.dir, "--no-elevate"])
        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertTrue(wait_dead(pid), "stop 后旧 watch 仍存活")
        again = run_lg(["install", "--root", self.dir, "--no-elevate", "--no-acl", "--no-shortcut"])
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        new_pid = wait_pid_file(self.dir)
        self.assertTrue(pid_alive(new_pid))
        self.assertNotEqual(new_pid, pid)

    def test_watch_conflict_and_once_keeps_pid(self):
        proc, pid = self._start_watch()
        conflict = run_lg(["watch", "--root", self.dir, "--no-elevate", "--no-notify"], timeout=8)
        self.assertEqual(conflict.returncode, 2, conflict.stdout + conflict.stderr)
        conflict_text = conflict.stdout + conflict.stderr
        self.assertIn("本次重复启动已被拒绝，未启动新监听", conflict_text)
        self.assertIn("lintGuard.exe stop --root", conflict_text)
        self.assertIn("停止旧监听，再重新运行安装器/watch", conflict_text)
        self.assertTrue(pid_alive(pid))
        once = run_lg(["watch", "--root", self.dir, "--once", "--no-elevate", "--no-notify"])
        self.assertEqual(once.returncode, 0, once.stdout + once.stderr)
        with open(lintguard.watch_pid_path(self.dir), "r", encoding="utf-8") as fh:
            self.assertEqual(int(fh.read().strip()), pid)
        self.assertTrue(pid_alive(pid))
        self.assertIsNone(proc.poll())

    def test_stop_is_idempotent(self):
        first = run_lg(["stop", "--root", self.dir, "--no-elevate"])
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("没有保存监听", first.stdout)
        proc, pid = self._start_watch()
        stopped = run_lg(["stop", "--root", self.dir, "--no-elevate"])
        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertTrue(wait_dead(pid))
        second = run_lg(["stop", "--root", self.dir, "--no-elevate"])
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("没有保存监听", second.stdout)
        self.assertFalse(pid_alive(pid))

    def test_help_lists_stop(self):
        r = run_lg(["--help"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("stop", r.stdout)

    def test_duplicate_start_dialog_only_when_interactive(self):
        self._start_watch()
        calls = []

        def fake_box(title, text):
            calls.append((title, text))
            return 1

        args = ["install", "--root", self.dir, "--no-elevate", "--no-acl", "--no-shortcut"]
        with mock.patch.object(lintguard, "show_message_box", side_effect=fake_box):
            with mock.patch.object(sys.stdout, "isatty", return_value=False), \
                    mock.patch.object(sys.stderr, "isatty", return_value=False):
                code = lintguard.main(args)
            self.assertEqual(code, 2)
            self.assertEqual(calls, [])

            with mock.patch.object(sys.stdout, "isatty", return_value=True), \
                    mock.patch.object(sys.stderr, "isatty", return_value=False):
                code = lintguard.main(args)
            self.assertEqual(code, 2)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], "lintGuard 重复启动")
            self.assertIn("本次重复启动已被拒绝，未启动新监听", calls[0][1])
            self.assertIn("lintGuard.exe stop --root", calls[0][1])


if __name__ == "__main__":
    unittest.main()
