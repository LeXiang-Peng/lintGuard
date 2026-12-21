# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import os
import shutil
import sys
import tempfile
import unittest
from io import StringIO

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
import lintguard  # noqa: E402
import lintguard_config  # noqa: E402


def lines_file(n):
    return "\n".join("line %d" % i for i in range(1, n + 1))


def write(path, content):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def run_main(args):
    out, err = StringIO(), StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout, sys.stderr = out, err
        code = lintguard.main(args)
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    return code, out.getvalue(), err.getvalue()


class RuleScopeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lintguard-scope-")
        self.addCleanup(lambda: shutil.rmtree(self.dir, ignore_errors=True))

    def test_non_code_files_not_line_limited(self):
        for i, ext in enumerate(lintguard_config.NON_CODE_EXTENSIONS):
            write(os.path.join(self.dir, "data%d%s" % (i, ext)), lines_file(1001))
        write(os.path.join(self.dir, "STYLE.CSS"), lines_file(1001))
        code, out, err = run_main(["check", "--root", self.dir])
        self.assertEqual(code, 0, out + err)
        self.assertIn("通过", out)

    def test_pure_code_files_still_line_limited(self):
        exts = (".py", ".js", ".JAVA", ".ts", ".go", ".rs")
        for ext in exts:
            write(os.path.join(self.dir, "code%s" % ext), lines_file(1001))
        code, out, err = run_main(["check", "--root", self.dir])
        self.assertEqual(code, 1, out + err)
        for ext in exts:
            self.assertIn("code%s" % ext, out)
        self.assertEqual(out.count("[max_lines]"), len(exts))

    def test_config_controls_line_limit_scope(self):
        raw = copy.deepcopy(lintguard.CONFIG)
        raw["include_extensions"] = [".txt"]
        cfg = lintguard.merge_config(raw)
        self.assertEqual(lintguard.check_text("notes.txt", lines_file(1001), cfg), [])
        raw["max_lines_extensions"] = ["TXT"]
        cfg = lintguard.merge_config(raw)
        self.assertEqual(cfg["max_lines_extensions"], [".txt"])
        issues = lintguard.check_text("notes.txt", lines_file(1001), cfg)
        self.assertEqual([issue.rule_id for issue in issues], ["max_lines"])
        raw["max_lines_extensions"] = "txt"
        with self.assertRaises(lintguard.GuardError):
            lintguard.merge_config(raw)

    def test_rule_exemptions_can_disable_line_limit_for_code(self):
        raw = copy.deepcopy(lintguard.CONFIG)
        raw["rule_exemptions"] = {".js": ["max_lines"]}
        cfg = lintguard.merge_config(raw)
        self.assertEqual(lintguard.check_text("big.js", lines_file(1001), cfg), [])

    def test_only_max_lines_is_builtin(self):
        write(os.path.join(self.dir, "noise.py"), "<<<<<<< HEAD\nhello \n=======\n>>>>>>> br")
        code, out, err = run_main(["check", "--root", self.dir])
        self.assertEqual(code, 0, out + err)
        cfg = lintguard.merge_config(lintguard.CONFIG)
        self.assertEqual(set(cfg["rules"]), {"max_lines"})


if __name__ == "__main__":
    unittest.main()
