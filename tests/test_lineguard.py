# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "lineguard.py")
sys.path.insert(0, ROOT)
import lineguard  # noqa: E402


def py_cmd(*args):
    return [sys.executable, SRC] + list(args)


def run_lg(args, cwd=None, timeout=30):
    return subprocess.run(
        py_cmd(*args),
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def write(path, content, newline=True):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = content if content.endswith("\n") or not newline else content + "\n"
    if not newline and data.endswith("\n"):
        data = data[:-1]
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(data if newline else content)


def lines_file(n, extra=""):
    body = "\n".join("line %d%s" % (i, extra) for i in range(1, n + 1))
    return body + "\n"


class TempProject:
    def __init__(self, git=False):
        self.dir = tempfile.mkdtemp(prefix="lineguard-")
        self.git = git
        if git:
            self._git(["init"])
            self._git(["config", "user.email", "lg@example.test"])
            self._git(["config", "user.name", "LineGuard Test"])
            self._git(["config", "commit.gpgsign", "false"])

    def _git(self, args):
        proc = subprocess.run(["git", "-C", self.dir] + args, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr or proc.stdout)
        return proc

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class LineGuardUnitTests(unittest.TestCase):
    def setUp(self):
        self.proj = TempProject()
        self.addCleanup(self.proj.cleanup)

    def test_1000_pass_1001_fail(self):
        ok = os.path.join(self.proj.dir, "ok.py")
        bad = os.path.join(self.proj.dir, "bad.py")
        write(ok, lines_file(1000), newline=False)
        write(bad, lines_file(1001), newline=False)
        r1 = run_lg(["check", "--root", self.proj.dir, "--files", ok])
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        r2 = run_lg(["check", "--root", self.proj.dir, "--files", bad])
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
        out = r2.stdout + r2.stderr
        self.assertIn("bad.py", out)
        self.assertIn("1001", out)
        self.assertIn("1000", out)
        self.assertIn("max_lines", out)

    def test_builtin_rules_and_disable(self):
        conflict = os.path.join(self.proj.dir, "c.py")
        trail = os.path.join(self.proj.dir, "t.py")
        nonew = os.path.join(self.proj.dir, "n.py")
        write(conflict, "<<<<<<< HEAD\na\n=======\nb\n>>>>>>> br\n", newline=False)
        write(trail, "hello \n", newline=False)
        write(nonew, "hello", newline=False)
        r = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("conflict_markers", r.stdout)
        self.assertIn("trailing_whitespace", r.stdout)
        self.assertIn("final_newline", r.stdout)
        cfg = lineguard.default_config()
        cfg["rules"]["conflict_markers"] = False
        cfg["rules"]["trailing_whitespace"] = False
        cfg["rules"]["final_newline"] = False
        lineguard.write_config(self.proj.dir, cfg)
        r2 = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

    def test_regex_and_external(self):
        path = os.path.join(self.proj.dir, "a.py")
        write(path, "print('TODO')\n", newline=False)
        cfg = lineguard.default_config()
        cfg["regex_rules"] = [{"id": "no_todo", "pattern": "TODO", "message": "no todo"}]
        cfg["external_commands"] = [{
            "id": "failcmd",
            "command": [sys.executable, "-c", "import sys; sys.exit(3)"],
        }]
        with open(os.path.join(self.proj.dir, ".lineguard.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        r = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no_todo", r.stdout)
        self.assertIn("failcmd", r.stdout)

        cfg["regex_rules"] = []
        cfg["external_commands"] = [{
            "id": "okcmd",
            "command": [sys.executable, "-c", "import sys; sys.exit(0)"],
        }]
        write(path, "print('ok')\n", newline=False)
        with open(os.path.join(self.proj.dir, ".lineguard.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        r2 = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

        cfg["external_commands"] = [{"id": "missing", "command": "lineguard-no-such-cmd-xyz"}]
        with open(os.path.join(self.proj.dir, ".lineguard.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        r3 = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r3.returncode, 2, r3.stdout + r3.stderr)
        self.assertIn("找不到外部命令", r3.stdout)

    def test_invalid_config(self):
        with open(os.path.join(self.proj.dir, ".lineguard.json"), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        r = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r.returncode, 2)
        cfg = lineguard.default_config()
        cfg["regex_rules"] = [{"id": "bad", "pattern": "(", "message": "x"}]
        with open(os.path.join(self.proj.dir, ".lineguard.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        r2 = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r2.returncode, 2)
        self.assertIn("非法", r2.stderr)

    def test_max_lines_hard_cap(self):
        cfg = lineguard.default_config()
        cfg["max_lines"] = 1000
        lineguard.write_config(self.proj.dir, cfg)
        r_ok = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        cfg["max_lines"] = 1001
        with open(os.path.join(self.proj.dir, ".lineguard.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        r_bad = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r_bad.returncode, 2, r_bad.stdout + r_bad.stderr)
        self.assertIn("1000", r_bad.stderr)
        self.assertNotIn("Traceback", r_bad.stdout + r_bad.stderr)
        with self.assertRaises(lineguard.GuardError):
            lineguard.merge_config({"max_lines": 5000})

    def test_extensions_and_excludes(self):
        write(os.path.join(self.proj.dir, "keep.py"), lines_file(1001), newline=False)
        write(os.path.join(self.proj.dir, "skip.txt"), lines_file(1001), newline=False)
        os.makedirs(os.path.join(self.proj.dir, "node_modules"), exist_ok=True)
        write(os.path.join(self.proj.dir, "node_modules", "mod.py"), lines_file(1001), newline=False)
        os.makedirs(os.path.join(self.proj.dir, ".git"), exist_ok=True)
        write(os.path.join(self.proj.dir, ".git", "x.py"), lines_file(1001), newline=False)
        r = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("keep.py", r.stdout)
        self.assertNotIn("skip.txt", r.stdout)
        self.assertNotIn("node_modules", r.stdout)
        cfg = lineguard.default_config()
        cfg["include_extensions"] = [".txt"]
        cfg["exclude_dirs"] = list(cfg["exclude_dirs"]) + ["skipdir"]
        lineguard.write_config(self.proj.dir, cfg)
        r2 = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r2.returncode, 1, r2.stdout)
        self.assertIn("skip.txt", r2.stdout)
        self.assertNotIn("keep.py", r2.stdout)

    def test_path_limits(self):
        desktop = os.path.abspath(os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"))
        self.assertTrue(lineguard.is_desktop_itself(desktop) or lineguard.is_desktop_itself(
            lineguard._desktop_candidates()[0]))
        self.assertTrue(lineguard.is_drive_root("C:\\"))
        self.assertTrue(lineguard.is_unc_root("\\\\server\\share"))
        self.assertFalse(lineguard.is_unc_root("\\\\server\\share\\folder"))
        sub = os.path.join(desktop, "lineguard-allow-subdir-not-exist-check")
        # subdirectory of desktop is allowed even if we only validate logic via helpers
        self.assertFalse(lineguard.is_desktop_itself(os.path.join(desktop, "test")))
        self.assertFalse(lineguard.is_drive_root(self.proj.dir))
        with self.assertRaises(lineguard.GuardError):
            lineguard.validate_install_root("C:\\")
        desk = lineguard._desktop_candidates()[0]
        if os.path.isdir(desk):
            with self.assertRaises(lineguard.GuardError):
                lineguard.validate_install_root(desk)
            r = run_lg(["install", "--root", desk, "--no-elevate", "--no-acl", "--no-watch"])
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertFalse(os.path.exists(os.path.join(desk, ".lineguard.json")))
        r2 = run_lg(["install", "--root", "C:\\", "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r2.returncode, 2)
        allowed = lineguard.validate_install_root(self.proj.dir)
        self.assertTrue(os.path.isdir(allowed))
        desk_sub = os.path.join(desk, "test") if os.path.isdir(desk) else self.proj.dir
        if os.path.isdir(desk_sub):
            self.assertEqual(os.path.abspath(lineguard.validate_install_root(desk_sub)), os.path.abspath(desk_sub))

    def test_missing_git_is_graceful(self):
        old_path = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = r"C:\Windows\System32;C:\Windows"
            self.assertFalse(lineguard.is_git_repo(self.proj.dir))
            r_inst = run_lg(["install", "--root", self.proj.dir, "--no-elevate", "--no-acl", "--no-watch"])
            self.assertEqual(r_inst.returncode, 0, r_inst.stdout + r_inst.stderr)
            self.assertIn("跳过", r_inst.stdout)
            self.assertNotIn("Traceback", r_inst.stdout + r_inst.stderr)
            r_staged = run_lg(["check", "--root", self.proj.dir, "--staged"])
            self.assertEqual(r_staged.returncode, 2, r_staged.stdout + r_staged.stderr)
            combined = r_staged.stdout + r_staged.stderr
            self.assertNotIn("Traceback", combined)
            self.assertTrue("git" in combined.lower() or "找不到" in combined)
        finally:
            os.environ["PATH"] = old_path


class LineGuardGitE2ETests(unittest.TestCase):
    def setUp(self):
        self.proj = TempProject(git=True)
        self.addCleanup(self.proj.cleanup)

    def test_staged_reads_index(self):
        path = os.path.join(self.proj.dir, "big.py")
        write(path, lines_file(1001), newline=False)
        self.proj._git(["add", "big.py"])
        write(path, "short\n", newline=False)
        r = run_lg(["check", "--root", self.proj.dir, "--staged"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("1001", r.stdout)
        self.assertIn("max_lines", r.stdout)
        r2 = run_lg(["check", "--root", self.proj.dir, "--files", path])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

    def test_install_hook_blocks_commit_and_keeps_old_hook(self):
        hooks = os.path.join(self.proj.dir, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        old = os.path.join(hooks, "pre-commit")
        marker = os.path.join(self.proj.dir, "old-hook-ran.txt")
        with open(old, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("#!/bin/sh\necho old-hook > \"%s\"\n" % marker.replace("\\", "/"))
        r = run_lg(["install", "--root", self.proj.dir, "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.proj.dir, ".lineguard.json")))
        self.assertTrue(os.path.isfile(os.path.join(hooks, "pre-commit.lineguard.bak")))
        write(os.path.join(self.proj.dir, "too_long.py"), lines_file(1001), newline=False)
        self.proj._git(["add", "too_long.py"])
        commit = subprocess.run(
            ["git", "-C", self.proj.dir, "commit", "-m", "too long"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertNotEqual(commit.returncode, 0, commit.stdout + commit.stderr)
        write(os.path.join(self.proj.dir, "too_long.py"), lines_file(10), newline=False)
        self.proj._git(["add", "too_long.py"])
        commit2 = subprocess.run(
            ["git", "-C", self.proj.dir, "commit", "-m", "fixed"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(commit2.returncode, 0, commit2.stdout + commit2.stderr)
        self.assertTrue(os.path.isfile(marker), "旧 hook 应继续被调用")

    def test_nongit_install_skips_hook(self):
        proj = TempProject(git=False)
        self.addCleanup(proj.cleanup)
        r = run_lg(["install", "--root", proj.dir, "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("跳过", r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(proj.dir, ".lineguard.json")))

    def test_existing_config_not_overwritten(self):
        cfg = {"max_lines": 42, "include_extensions": [".py"], "exclude_dirs": [".git"],
               "rules": {"max_lines": True, "conflict_markers": True,
                         "trailing_whitespace": True, "final_newline": True},
               "regex_rules": [], "external_commands": []}
        path = os.path.join(self.proj.dir, ".lineguard.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        r = run_lg(["install", "--root", self.proj.dir, "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(path, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["max_lines"], 42)


class LineGuardWatchTests(unittest.TestCase):
    def setUp(self):
        self.proj = TempProject()
        self.addCleanup(self.proj.cleanup)

    def test_watch_detects_save(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        proc = subprocess.Popen(
            py_cmd("watch", "--root", self.proj.dir, "--interval", "0.3", "--no-elevate"),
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

        self.addCleanup(_stop)
        time.sleep(1.2)
        write(os.path.join(self.proj.dir, "ok.py"), lines_file(1001), newline=False)
        deadline = time.time() + 8
        hit = False
        while time.time() < deadline:
            text = "".join(buf)
            if "max_lines" in text or "1001" in text:
                hit = True
                break
            time.sleep(0.2)
        _stop()
        self.assertTrue(hit, "watch 未报告超限文件:\n" + "".join(buf))
        pid_path = lineguard.watch_pid_path(self.proj.dir)
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        with open(pid_path, "r", encoding="utf-8") as fh:
            self.assertEqual(int(fh.read().strip()), proc.pid)
        try:
            os.remove(lineguard.watch_log_path(self.proj.dir))
        except OSError:
            pass

    def test_watch_once(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        r = run_lg(["watch", "--root", self.proj.dir, "--once", "--no-elevate"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log_path = lineguard.watch_log_path(self.proj.dir)
        self.assertTrue(os.path.isfile(log_path), log_path)
        with open(log_path, "r", encoding="utf-8") as fh:
            logged = fh.read()
        self.assertIn("LineGuard watch", logged)
        pid_path = lineguard.watch_pid_path(self.proj.dir)
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        try:
            os.remove(log_path)
        except OSError:
            pass

    def test_watch_hidden_once_writes_pid_and_log(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        r = run_lg(["watch", "--root", self.proj.dir, "--once", "--hidden", "--no-elevate"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log_path = lineguard.watch_log_path(self.proj.dir)
        self.assertTrue(os.path.isfile(log_path), log_path)
        with open(log_path, "r", encoding="utf-8") as fh:
            logged = fh.read()
        self.assertIn("LineGuard watch", logged)
        pid_path = lineguard.watch_pid_path(self.proj.dir)
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        try:
            os.remove(log_path)
        except OSError:
            pass

    def test_start_watch_writes_user_log(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        log_path = lineguard.watch_log_path(self.proj.dir)
        pid = lineguard.start_watch_process(self.proj.dir)

        def _cleanup():
            lineguard.kill_watch_tree(pid)
            deadline_kill = time.time() + 5
            while time.time() < deadline_kill:
                probe = subprocess.run(["tasklist", "/FI", "PID eq %s" % pid], capture_output=True, text=True)
                if str(pid) not in (probe.stdout or ""):
                    break
                time.sleep(0.1)
            try:
                os.remove(log_path)
            except OSError:
                pass

        self.addCleanup(_cleanup)
        cmdline = ""
        deadline_cmd = time.time() + 5
        while time.time() < deadline_cmd:
            probe = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % pid],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            cmdline = (probe.stdout or "").strip()
            if cmdline:
                break
            time.sleep(0.1)
        self.assertIn("--hidden", cmdline, "自动启动的 watch 未带 --hidden: %s" % cmdline)
        deadline = time.time() + 8
        logged = ""
        while time.time() < deadline:
            if os.path.isfile(log_path):
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    logged = fh.read()
                if "LineGuard watch" in logged:
                    break
            time.sleep(0.2)
        self.assertIn("LineGuard watch", logged, "自动启动的 watch 未写入用户日志: %s" % log_path)

    def test_install_watch_pipe_returns(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        log_path = lineguard.watch_log_path(self.proj.dir)
        started = time.time()
        r = run_lg(
            ["install", "--root", self.proj.dir, "--no-elevate", "--no-acl", "--no-shortcut"],
            timeout=5,
        )
        elapsed = time.time() - started
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(elapsed, 5, "捕获输出的 install 未在 5 秒内返回")
        pid_path = os.path.join(self.proj.dir, ".lineguard", "watch.pid")
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        with open(pid_path, "r", encoding="utf-8") as fh:
            pid = int(fh.read().strip())

        def _cleanup():
            lineguard.kill_watch_tree(pid)
            try:
                os.remove(log_path)
            except OSError:
                pass

        self.addCleanup(_cleanup)
        probe = subprocess.run(["tasklist", "/FI", "PID eq %s" % pid], capture_output=True, text=True)
        self.assertIn(str(pid), probe.stdout or "", "watch 进程不存在: %s" % pid)
        deadline = time.time() + 8
        logged = ""
        while time.time() < deadline:
            if os.path.isfile(log_path):
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    logged = fh.read()
                if "LineGuard watch" in logged:
                    break
            time.sleep(0.2)
        self.assertIn("LineGuard watch", logged, "watch 日志无输出: %s" % log_path)

    def test_watch_task_name_stable(self):
        name = lineguard.watch_task_name(self.proj.dir)
        self.assertTrue(name.startswith("LineGuard-watch-"))
        self.assertEqual(name, lineguard.watch_task_name(self.proj.dir))
        self.assertEqual(lineguard.shortcut_name(self.proj.dir), name + ".lnk")
        parser = lineguard.build_parser()
        ns = parser.parse_args(["watch", "--root", self.proj.dir, "--no-elevate", "--once"])
        self.assertTrue(ns.no_elevate)
        self.assertTrue(ns.once)
        ns_hidden = parser.parse_args(
            ["watch", "--root", self.proj.dir, "--no-elevate", "--once", "--hidden"])
        self.assertTrue(ns_hidden.hidden)
        argument = lineguard.watch_task_argument(self.proj.dir)
        self.assertIn("--hidden", argument)
        self.assertIn("watch --root", argument)
        self.assertIsInstance(lineguard.console_is_independent(), bool)


class LineGuardCliTests(unittest.TestCase):
    def test_help_and_version(self):
        r = run_lg(["--help"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("check", r.stdout)
        r2 = run_lg(["--version"])
        self.assertEqual(r2.returncode, 0)
        self.assertIn("LineGuard", r2.stdout)


if __name__ == "__main__":
    unittest.main()
