# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import datetime
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from io import StringIO

ERROR_LOG_RE = re.compile(
    r"^lintguard-errors-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{3}\.log$")
ERROR_STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "lintguard.py")
sys.path.insert(0, ROOT)
import lintguard  # noqa: E402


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


def source_config():
    return copy.deepcopy(lintguard.CONFIG)


def run_main(args):
    out, err = StringIO(), StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout, sys.stderr = out, err
        code = lintguard.main(args)
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    return code, out.getvalue(), err.getvalue()


class patched_config:
    def __init__(self, cfg):
        self.cfg = cfg
        self.orig = None

    def __enter__(self):
        self.orig = lintguard.CONFIG
        lintguard.CONFIG = self.cfg
        return self.cfg

    def __exit__(self, exc_type, exc, tb):
        lintguard.CONFIG = self.orig
        return False


class TempProject:
    def __init__(self, git=False):
        self.dir = tempfile.mkdtemp(prefix="lintguard-")
        self.git = git
        if git:
            self._git(["init"])
            self._git(["config", "user.email", "lg@example.test"])
            self._git(["config", "user.name", "lintGuard Test"])
            self._git(["config", "commit.gpgsign", "false"])

    def _git(self, args):
        proc = subprocess.run(["git", "-C", self.dir] + args, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr or proc.stdout)
        return proc

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class LintGuardUnitTests(unittest.TestCase):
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
        cfg = source_config()
        cfg["rules"]["conflict_markers"] = False
        cfg["rules"]["trailing_whitespace"] = False
        cfg["rules"]["final_newline"] = False
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code, 0, out + err)

    def test_json_exempt_from_line_limit_and_final_newline(self):
        payload = "{\n" + ",\n".join(
            '  "item_%d": %d' % (i, i) for i in range(1, 1501)) + "\n}"
        self.assertGreater(len(payload.splitlines()), 1000)
        json_path = os.path.join(self.proj.dir, "qa-result.json")
        write(json_path, payload, newline=False)
        upper_path = os.path.join(self.proj.dir, "DATA.JSON")
        write(upper_path, payload, newline=False)
        r = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("通过", r.stdout)

        py_path = os.path.join(self.proj.dir, "still_checked.py")
        write(py_path, lines_file(1001).rstrip("\n"), newline=False)
        r2 = run_lg(["check", "--root", self.proj.dir, "--files", py_path])
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
        self.assertIn("max_lines", r2.stdout)
        self.assertIn("final_newline", r2.stdout)

        cfg = source_config()
        cfg["rule_exemptions"] = {}
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir, "--files", json_path])
        self.assertEqual(code, 1, out + err)
        self.assertIn("max_lines", out)
        self.assertIn("final_newline", out)

    def test_json_exemptions_keep_other_builtin_rules(self):
        payload = "<<<<<<< HEAD\n{\n" + ",\n".join(
            '  "item_%d": %d' % (i, i) for i in range(1, 1501)) + "\n} \n"
        path = os.path.join(self.proj.dir, "conflict.json")
        write(path, payload, newline=False)
        r = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("conflict_markers", r.stdout)
        self.assertIn("trailing_whitespace", r.stdout)
        self.assertNotIn("max_lines", r.stdout)
        self.assertNotIn("final_newline", r.stdout)

    def test_rule_exemptions_config_validation(self):
        cfg = source_config()
        cfg["rule_exemptions"] = {"json": ["max_lines"]}
        merged = lintguard.merge_config(cfg)
        self.assertEqual(merged["rule_exemptions"], {".json": ["max_lines"]})
        for bad in ([], {".json": "max_lines"}, {".json": ["unknown_rule"]}, {"": ["max_lines"]}):
            cfg = source_config()
            cfg["rule_exemptions"] = bad
            with self.assertRaises(lintguard.GuardError):
                lintguard.merge_config(cfg)

    def test_regex_and_external(self):
        path = os.path.join(self.proj.dir, "a.py")
        write(path, "print('TODO')\n", newline=False)
        cfg = source_config()
        cfg["regex_rules"] = [{"id": "no_todo", "pattern": "TODO", "message": "no todo"}]
        cfg["external_commands"] = [{
            "id": "failcmd",
            "command": [sys.executable, "-c", "import sys; sys.exit(3)"],
        }]
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code, 1, out + err)
        self.assertIn("no_todo", out)
        self.assertIn("failcmd", out)

        cfg["regex_rules"] = []
        cfg["external_commands"] = [{
            "id": "okcmd",
            "command": [sys.executable, "-c", "import sys; sys.exit(0)"],
        }]
        write(path, "print('ok')\n", newline=False)
        with patched_config(cfg):
            code2, out2, err2 = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code2, 0, out2 + err2)

        cfg["external_commands"] = [{"id": "missing", "command": "lintguard-no-such-cmd-xyz"}]
        with patched_config(cfg):
            code3, out3, err3 = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code3, 2, out3 + err3)
        self.assertIn("找不到外部命令", out3)

    def test_invalid_config(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        cfg = source_config()
        cfg["regex_rules"] = [{"id": "bad", "pattern": "(", "message": "x"}]
        with self.assertRaises(lintguard.GuardError) as ctx:
            lintguard.merge_config(cfg)
        self.assertIn("非法", str(ctx.exception))
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code, 2, out + err)
        self.assertIn("非法", err)

    def test_max_lines_hard_cap(self):
        write(os.path.join(self.proj.dir, "ok.py"), lines_file(1000), newline=False)
        r_ok = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        cfg = source_config()
        cfg["max_lines"] = 1001
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code, 2, out + err)
        self.assertIn("1000", err)
        self.assertNotIn("Traceback", out + err)
        with self.assertRaises(lintguard.GuardError):
            lintguard.merge_config({"max_lines": 5000})

    def test_source_default_config(self):
        cfg = lintguard.load_config(self.proj.dir)
        self.assertEqual(cfg["max_lines"], 1000)
        self.assertEqual(lintguard.CONFIG["max_lines"], 1000)
        self.assertIn(".py", cfg["include_extensions"])
        self.assertEqual(cfg["include_dirs"], [])
        self.assertIn("node_modules", cfg["exclude_dirs"])
        self.assertTrue(cfg["rules"]["max_lines"])
        self.assertEqual(cfg["rule_exemptions"][".json"], ["max_lines", "final_newline"])
        self.assertTrue(cfg["protect_extension_rename"])
        self.assertTrue(lintguard.PROTECT_EXTENSION_RENAME)
        self.assertEqual(cfg["exclude_files"], [])
        self.assertEqual(lintguard.CONFIG["exclude_files"], [])
        self.assertFalse(hasattr(lintguard, "config_path"))
        self.assertFalse(hasattr(lintguard, "cleanup_legacy_config"))
        self.assertFalse(hasattr(lintguard, "CONFIG_NAME"))
        write(os.path.join(self.proj.dir, "ok.py"), lines_file(1000), newline=False)
        r = run_lg(["check", "--root", self.proj.dir])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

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
        cfg = source_config()
        cfg["include_extensions"] = [".txt"]
        cfg["exclude_dirs"] = list(cfg["exclude_dirs"]) + ["skipdir"]
        with patched_config(cfg):
            code2, out2, err2 = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code2, 1, out2 + err2)
        self.assertIn("skip.txt", out2)
        self.assertNotIn("keep.py", out2)

    def test_path_limits(self):
        desktop = os.path.abspath(os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"))
        self.assertTrue(lintguard.is_desktop_itself(desktop) or lintguard.is_desktop_itself(
            lintguard._desktop_candidates()[0]))
        self.assertTrue(lintguard.is_drive_root("C:\\"))
        self.assertTrue(lintguard.is_unc_root("\\\\server\\share"))
        self.assertFalse(lintguard.is_unc_root("\\\\server\\share\\folder"))
        sub = os.path.join(desktop, "lintguard-allow-subdir-not-exist-check")
        # subdirectory of desktop is allowed even if we only validate logic via helpers
        self.assertFalse(lintguard.is_desktop_itself(os.path.join(desktop, "test")))
        self.assertFalse(lintguard.is_drive_root(self.proj.dir))
        with self.assertRaises(lintguard.GuardError):
            lintguard.validate_install_root("C:\\")
        desk = lintguard._desktop_candidates()[0]
        if os.path.isdir(desk):
            with self.assertRaises(lintguard.GuardError):
                lintguard.validate_install_root(desk)
            r = run_lg(["install", "--root", desk, "--no-elevate", "--no-acl", "--no-watch"])
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r2 = run_lg(["install", "--root", "C:\\", "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r2.returncode, 2)
        allowed = lintguard.validate_install_root(self.proj.dir)
        self.assertTrue(os.path.isdir(allowed))
        desk_sub = os.path.join(desk, "test") if os.path.isdir(desk) else self.proj.dir
        if os.path.isdir(desk_sub):
            self.assertEqual(os.path.abspath(lintguard.validate_install_root(desk_sub)), os.path.abspath(desk_sub))

    def test_missing_git_is_graceful(self):
        old_path = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = r"C:\Windows\System32;C:\Windows"
            self.assertFalse(lintguard.is_git_repo(self.proj.dir))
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

    def test_include_dirs_only_specified(self):
        write(os.path.join(self.proj.dir, "root.py"), lines_file(1001), newline=False)
        write(os.path.join(self.proj.dir, "src", "ok.py"), lines_file(2), newline=False)
        write(os.path.join(self.proj.dir, "lib", "bad.py"), lines_file(1001), newline=False)
        cfg = source_config()
        cfg["include_dirs"] = ["src"]
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("root.py", out)
        self.assertNotIn("bad.py", out)

    def test_include_dirs_nested_dedupe(self):
        write(os.path.join(self.proj.dir, "src", "a.py"), "print(1)\n", newline=False)
        write(os.path.join(self.proj.dir, "src", "app", "b.py"), "print(2)\n", newline=False)
        cfg = source_config()
        cfg["include_dirs"] = ["src", "src/app", "src\\app"]
        merged = lintguard.merge_config(cfg)
        rels = [rel for _full, rel in lintguard.iter_project_files(self.proj.dir, merged)]
        self.assertEqual(sorted(rels), ["src/a.py", "src/app/b.py"])
        self.assertEqual(len(rels), len(set(rels)))

    def test_exclude_dirs_name_and_relpath(self):
        write(os.path.join(self.proj.dir, "keep.py"), lines_file(2), newline=False)
        write(os.path.join(self.proj.dir, "pkg", "skipdir", "a.py"), lines_file(1001), newline=False)
        write(os.path.join(self.proj.dir, "src", "generated", "b.py"), lines_file(1001), newline=False)
        write(os.path.join(self.proj.dir, "src", "main.py"), lines_file(1001), newline=False)
        cfg = source_config()
        cfg["exclude_dirs"] = list(cfg["exclude_dirs"]) + ["skipdir", "src\\generated"]
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        text = (out + err).replace("\\", "/")
        self.assertEqual(code, 1, text)
        self.assertIn("src/main.py", text)
        self.assertNotIn("skipdir", text)
        self.assertNotIn("generated", text)

    def test_exclude_overrides_include(self):
        write(os.path.join(self.proj.dir, "src", "keep.py"), lines_file(2), newline=False)
        write(os.path.join(self.proj.dir, "src", "generated", "bad.py"), lines_file(1001), newline=False)
        cfg = source_config()
        cfg["include_dirs"] = ["src"]
        cfg["exclude_dirs"] = list(cfg["exclude_dirs"]) + ["src/generated"]
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        self.assertEqual(code, 0, out + err)

    def test_empty_include_dirs_scans_all(self):
        write(os.path.join(self.proj.dir, "a.py"), lines_file(2), newline=False)
        write(os.path.join(self.proj.dir, "pkg", "b.py"), lines_file(1001), newline=False)
        cfg = source_config()
        cfg["include_dirs"] = []
        with patched_config(cfg):
            code, out, err = run_main(["check", "--root", self.proj.dir])
        text = (out + err).replace("\\", "/")
        self.assertEqual(code, 1, text)
        self.assertIn("pkg/b.py", text)

    def test_error_log_name_and_body_use_milliseconds(self):
        now = datetime.datetime(2026, 12, 21, 8, 9, 10, 123456)
        name = lintguard.error_log_name(now)
        self.assertEqual(name, "lintguard-errors-2026-12-21_08-09-10-123.log")
        self.assertEqual(os.path.basename(lintguard.error_log_path(self.proj.dir, now)), name)
        issue = lintguard.Issue("bad.py", "max_lines", "实际 1001 行，上限 1000 行")
        path = lintguard.append_error_log(self.proj.dir, [issue], ["bad.py"], now=now)
        self.assertEqual(os.path.basename(path), name)
        with open(path, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("======== 2026-12-21 08:09:10.123 ========", content)
        self.assertIn("bad.py", content)
        self.assertIn("max_lines", content)

    def test_invalid_include_exclude_paths(self):
        cases = (
            ("include_dirs", ["C:\\Windows"]),
            ("include_dirs", ["/abs"]),
            ("include_dirs", ["../x"]),
            ("exclude_dirs", ["src/../../etc"]),
            ("exclude_dirs", ["D:/tmp"]),
        )
        for key, value in cases:
            cfg = source_config()
            cfg[key] = value
            with self.assertRaises(lintguard.GuardError):
                lintguard.merge_config(cfg)
            with patched_config(cfg):
                code, out, err = run_main(["check", "--root", self.proj.dir])
            self.assertEqual(code, 2, out + err)
            self.assertNotIn("Traceback", out + err)


class LintGuardGitE2ETests(unittest.TestCase):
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
        self.assertTrue(os.path.isfile(os.path.join(hooks, "pre-commit.lintguard.bak")))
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

    def _commit(self, message, extra=None):
        args = ["git", "-C", self.proj.dir, "commit"]
        if extra:
            args.extend(extra)
        args.extend(["-m", message])
        return subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    def test_no_verify_commit_blocked_and_normal_commit_succeeds(self):
        r = run_lg(["install", "--root", self.proj.dir, "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        hooks = os.path.join(self.proj.dir, ".git", "hooks")
        self.assertTrue(os.path.isfile(os.path.join(hooks, "prepare-commit-msg")))
        write(os.path.join(self.proj.dir, "too_long.py"), lines_file(1001), newline=False)
        self.proj._git(["add", "too_long.py"])
        blocked = self._commit("too long", extra=["--no-verify"])
        blocked_out = blocked.stdout + blocked.stderr
        self.assertNotEqual(blocked.returncode, 0, blocked_out)
        self.assertIn("max_lines", blocked_out)
        write(os.path.join(self.proj.dir, "trail.py"), "hello \n", newline=False)
        self.proj._git(["add", "trail.py"])
        blocked2 = self._commit("trail", extra=["--no-verify"])
        blocked2_out = blocked2.stdout + blocked2.stderr
        self.assertNotEqual(blocked2.returncode, 0, blocked2_out)
        self.assertIn("trailing_whitespace", blocked2_out)
        self.proj._git(["rm", "--cached", "-f", "trail.py"])
        os.remove(os.path.join(self.proj.dir, "trail.py"))
        write(os.path.join(self.proj.dir, "too_long.py"), lines_file(10), newline=False)
        self.proj._git(["add", "too_long.py"])
        ok = self._commit("fixed", extra=["--no-verify"])
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        self.proj._git(["add", "ok.py"])
        normal = self._commit("normal")
        self.assertEqual(normal.returncode, 0, normal.stdout + normal.stderr)

    def test_old_prepare_commit_msg_hook_kept_and_uninstall_restores(self):
        hooks = os.path.join(self.proj.dir, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        old_pre = os.path.join(hooks, "pre-commit")
        old_prep = os.path.join(hooks, "prepare-commit-msg")
        pre_marker = os.path.join(self.proj.dir, "old-pre-ran.txt")
        prep_marker = os.path.join(self.proj.dir, "old-prepare-ran.txt")
        with open(old_pre, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("#!/bin/sh\necho old-pre > \"%s\"\n" % pre_marker.replace("\\", "/"))
        with open(old_prep, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("#!/bin/sh\necho old-prepare > \"%s\"\n" % prep_marker.replace("\\", "/"))
        r = run_lg(["install", "--root", self.proj.dir, "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(hooks, "pre-commit.lintguard.bak")))
        self.assertTrue(os.path.isfile(os.path.join(hooks, "prepare-commit-msg.lintguard.bak")))
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        self.proj._git(["add", "ok.py"])
        commit = self._commit("keep old prepare")
        self.assertEqual(commit.returncode, 0, commit.stdout + commit.stderr)
        self.assertTrue(os.path.isfile(pre_marker), "旧 pre-commit hook 应继续被调用")
        self.assertTrue(os.path.isfile(prep_marker), "旧 prepare-commit-msg hook 应继续被调用")
        lintguard.uninstall_hooks(self.proj.dir)
        with open(old_pre, "r", encoding="utf-8") as fh:
            self.assertIn("old-pre", fh.read())
        with open(old_prep, "r", encoding="utf-8") as fh:
            self.assertIn("old-prepare", fh.read())
        self.assertFalse(os.path.exists(os.path.join(hooks, "pre-commit.lintguard.bak")))
        self.assertFalse(os.path.exists(os.path.join(hooks, "prepare-commit-msg.lintguard.bak")))

    def test_nongit_install_skips_hook(self):
        proj = TempProject(git=False)
        self.addCleanup(proj.cleanup)
        r = run_lg(["install", "--root", proj.dir, "--no-elevate", "--no-acl", "--no-watch"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("跳过", r.stdout)


class LintGuardWatchTests(unittest.TestCase):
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
        pid_path = lintguard.watch_pid_path(self.proj.dir)
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        with open(pid_path, "r", encoding="utf-8") as fh:
            self.assertEqual(int(fh.read().strip()), proc.pid)
        try:
            os.remove(lintguard.watch_log_path(self.proj.dir))
        except OSError:
            pass

    def test_watch_once(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        r = run_lg(["watch", "--root", self.proj.dir, "--once", "--no-elevate"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log_path = lintguard.watch_log_path(self.proj.dir)
        self.assertTrue(os.path.isfile(log_path), log_path)
        with open(log_path, "r", encoding="utf-8") as fh:
            logged = fh.read()
        self.assertIn("lintGuard watch", logged)
        pid_path = lintguard.watch_pid_path(self.proj.dir)
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        try:
            os.remove(log_path)
        except OSError:
            pass

    def test_watch_hidden_once_writes_pid_and_log(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        r = run_lg(["watch", "--root", self.proj.dir, "--once", "--hidden", "--no-elevate", "--no-notify"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log_path = lintguard.watch_log_path(self.proj.dir)
        self.assertTrue(os.path.isfile(log_path), log_path)
        with open(log_path, "r", encoding="utf-8") as fh:
            logged = fh.read()
        self.assertIn("lintGuard watch", logged)
        pid_path = lintguard.watch_pid_path(self.proj.dir)
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        try:
            os.remove(log_path)
        except OSError:
            pass

    def test_start_watch_writes_user_log(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        log_path = lintguard.watch_log_path(self.proj.dir)
        pid = lintguard.start_watch_process(self.proj.dir)

        def _cleanup():
            lintguard.kill_watch_tree(pid)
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
                if "lintGuard watch" in logged:
                    break
            time.sleep(0.2)
        self.assertIn("lintGuard watch", logged, "自动启动的 watch 未写入用户日志: %s" % log_path)

    def test_install_watch_pipe_returns(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        log_path = lintguard.watch_log_path(self.proj.dir)
        started = time.time()
        r = run_lg(
            ["install", "--root", self.proj.dir, "--no-elevate", "--no-acl", "--no-shortcut"],
            timeout=5,
        )
        elapsed = time.time() - started
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(elapsed, 5, "捕获输出的 install 未在 5 秒内返回")
        pid_path = os.path.join(self.proj.dir, ".lintguard", "watch.pid")
        self.assertTrue(os.path.isfile(pid_path), pid_path)
        with open(pid_path, "r", encoding="utf-8") as fh:
            pid = int(fh.read().strip())

        def _cleanup():
            lintguard.kill_watch_tree(pid)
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
                if "lintGuard watch" in logged:
                    break
            time.sleep(0.2)
        self.assertIn("lintGuard watch", logged, "watch 日志无输出: %s" % log_path)

    def test_watch_task_name_stable(self):
        name = lintguard.watch_task_name(self.proj.dir)
        self.assertTrue(name.startswith("lintGuard-watch-"))
        self.assertEqual(name, lintguard.watch_task_name(self.proj.dir))
        self.assertEqual(lintguard.shortcut_name(self.proj.dir), name + ".lnk")
        parser = lintguard.build_parser()
        ns = parser.parse_args(["watch", "--root", self.proj.dir, "--no-elevate", "--once"])
        self.assertTrue(ns.no_elevate)
        self.assertTrue(ns.once)
        ns_hidden = parser.parse_args(
            ["watch", "--root", self.proj.dir, "--no-elevate", "--once", "--hidden"])
        self.assertTrue(ns_hidden.hidden)
        ns_notify = parser.parse_args(
            ["watch", "--root", self.proj.dir, "--no-elevate", "--once", "--hidden", "--no-notify"])
        self.assertTrue(ns_notify.no_notify)
        argument = lintguard.watch_task_argument(self.proj.dir)
        self.assertIn("--hidden", argument)
        self.assertIn("watch --root", argument)
        self.assertIsInstance(lintguard.console_is_independent(), bool)

    def _error_logs(self):
        return [name for name in os.listdir(self.proj.dir) if ERROR_LOG_RE.match(name)]

    def test_watch_once_writes_dated_error_log(self):
        write(os.path.join(self.proj.dir, "bad.py"), lines_file(1001), newline=False)
        r = run_lg(["watch", "--root", self.proj.dir, "--once", "--hidden",
                    "--no-elevate", "--no-notify"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        logs = self._error_logs()
        self.assertEqual(len(logs), 1, logs)
        log_name = logs[0]
        log_path = os.path.join(self.proj.dir, log_name)
        self.assertTrue(os.path.isfile(log_path), log_path)
        with open(log_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertRegex(content, ERROR_STAMP_RE)
        self.assertIn("检查文件数:", content)
        self.assertIn("bad.py", content)
        self.assertIn("max_lines", content)
        self.assertIn("1001", content)
        user_log = lintguard.watch_log_path(self.proj.dir)
        self.assertNotEqual(os.path.abspath(log_path), os.path.abspath(user_log))
        try:
            os.remove(user_log)
        except OSError:
            pass

    def test_watch_once_no_error_log_when_clean(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
        r = run_lg(["watch", "--root", self.proj.dir, "--once", "--no-elevate", "--no-notify"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._error_logs(), [])
        try:
            os.remove(lintguard.watch_log_path(self.proj.dir))
        except OSError:
            pass

    def test_watch_event_detects_save_and_writes_error_log(self):
        write(os.path.join(self.proj.dir, "ok.py"), "print(1)\n", newline=False)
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
                os.remove(lintguard.watch_log_path(self.proj.dir))
            except OSError:
                pass

        self.addCleanup(_stop)
        time.sleep(1.2)
        write(os.path.join(self.proj.dir, "ok.py"), lines_file(1001), newline=False)
        deadline = time.time() + 8
        hit = False
        log_path = None
        while time.time() < deadline:
            text = "".join(buf)
            logs = self._error_logs()
            if ("max_lines" in text or "1001" in text) and logs:
                log_path = os.path.join(self.proj.dir, logs[0])
                hit = True
                break
            time.sleep(0.2)
        _stop()
        self.assertTrue(hit, "事件驱动 watch 未报告超限或未写毫秒日志:\n" + "".join(buf))
        with open(log_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertRegex(content, ERROR_STAMP_RE)
        self.assertIn("检查文件数:", content)
        self.assertIn("max_lines", content)

    def test_no_notify_hidden_once_returns_quickly(self):
        write(os.path.join(self.proj.dir, "bad.py"), lines_file(1001), newline=False)
        started = time.time()
        r = run_lg(["watch", "--root", self.proj.dir, "--once", "--hidden",
                    "--no-elevate", "--no-notify"], timeout=8)
        self.assertLess(time.time() - started, 8)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        try:
            os.remove(lintguard.watch_log_path(self.proj.dir))
        except OSError:
            pass

    def test_notify_dedup_and_nonblocking(self):
        calls = []
        entered = threading.Event()
        release = threading.Event()

        def fake_box(title, text):
            calls.append((title, text))
            entered.set()
            release.wait(5)
            return 1

        notifier = lintguard.ViolationNotifier(enabled=True, shower=fake_box)
        started = time.time()
        first = notifier.notify("sig-a", "error A")
        elapsed = time.time() - started
        self.assertTrue(first)
        self.assertLess(elapsed, 0.5, "通知阻塞了调用方")
        self.assertTrue(entered.wait(2), "通知线程未调用 MessageBox mock")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "lintGuard")
        self.assertFalse(notifier.notify("sig-a", "error A again"))
        self.assertFalse(notifier.notify("sig-b", "error B"))
        self.assertEqual(len(calls), 1, "通知线程发生堆积")
        release.set()
        notifier.wait_idle(timeout=3)
        deadline = time.time() + 3
        while time.time() < deadline and len(calls) < 2:
            time.sleep(0.05)
        self.assertEqual(len(calls), 2, "错误变化后应再次提示")
        self.assertIn("error B", calls[1][1])
        self.assertFalse(notifier.notify("sig-b", "error B again"))
        notifier.clear()
        entered.clear()
        release.set()
        self.assertTrue(notifier.notify("sig-b", "error B after clear"))
        notifier.wait_idle(timeout=3)
        self.assertGreaterEqual(len(calls), 3)

        disabled = lintguard.ViolationNotifier(enabled=False, shower=fake_box)
        before = len(calls)
        self.assertFalse(disabled.notify("sig-c", "should not show"))
        time.sleep(0.1)
        self.assertEqual(len(calls), before)

    def test_startup_task_atstartup_system_highest_hidden(self):
        import lintguard_win as win
        ps = win.startup_task_register_ps(self.proj.dir)
        self.assertIn("New-ScheduledTaskTrigger -AtStartup", ps)
        self.assertNotIn("AtLogOn", ps)
        self.assertIn("NT AUTHORITY\\SYSTEM", ps)
        self.assertIn("ServiceAccount", ps)
        self.assertIn("Highest", ps)
        self.assertIn("--hidden", ps)
        self.assertIn("-Force", ps)
        self.assertIn(lintguard.watch_task_name(self.proj.dir), ps)
        self.assertIn("watch --root", ps)
        remove_ps = win.startup_task_remove_ps(self.proj.dir)
        self.assertIn("Stop-ScheduledTask", remove_ps)
        self.assertLess(remove_ps.find("Stop-ScheduledTask"),
                        remove_ps.find("Unregister-ScheduledTask"))

    def test_session0_notify_wts_and_skip_without_session(self):
        import lintguard_win as win
        calls = {"box": 0, "wts": []}

        class Kernel(object):
            def __init__(self, session, console):
                self.session, self.console = session, console

            def GetCurrentProcessId(self):
                return 42

            def ProcessIdToSessionId(self, pid, out):
                out._obj.value = self.session
                return 1

            def WTSGetActiveConsoleSessionId(self):
                return self.console

        class User32(object):
            def MessageBoxW(self, *args):
                calls["box"] += 1
                return 1

        class Wts(object):
            def WTSSendMessageW(self, server, session, title, tlen, text, mlen,
                                flags, timeout, resp, wait):
                calls["wts"].append(int(session))
                resp._obj.value = 1
                return 1

        class Windll(object):
            def __init__(self, session, console):
                self.kernel32 = Kernel(session, console)
                self.user32 = User32()
                self.wtsapi32 = Wts()

        old = win.ctypes.windll
        try:
            win.ctypes.windll = Windll(0, 0xFFFFFFFF)
            self.assertEqual(win.show_message_box("lintGuard", "no session"), 0)
            self.assertEqual(calls["box"], 0)
            self.assertEqual(calls["wts"], [])
            win.ctypes.windll = Windll(0, 0)
            self.assertEqual(win.show_message_box("lintGuard", "console 0"), 0)
            win.ctypes.windll = Windll(0, 1)
            self.assertEqual(win.show_message_box("lintGuard", "session0"), 1)
            self.assertEqual(calls["wts"], [1])
            self.assertEqual(calls["box"], 0)
            win.ctypes.windll = Windll(1, 1)
            self.assertEqual(win.show_message_box("lintGuard", "user session"), 1)
            self.assertEqual(calls["box"], 1)
            self.assertEqual(calls["wts"], [1])
        finally:
            win.ctypes.windll = old


class LintGuardCliTests(unittest.TestCase):
    def test_help_and_version(self):
        r = run_lg(["--help"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("check", r.stdout)
        r2 = run_lg(["--version"])
        self.assertEqual(r2.returncode, 0)
        self.assertIn("lintGuard", r2.stdout)


if __name__ == "__main__":
    unittest.main()
