# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
import lintguard_win as win  # noqa: E402


class UacPromptTests(unittest.TestCase):
    def _patch_shell(self, fake_shell):
        old_shell = win.ctypes.windll.shell32.ShellExecuteExW
        win.ctypes.windll.shell32.ShellExecuteExW = fake_shell
        self.addCleanup(lambda: setattr(win.ctypes.windll.shell32, "ShellExecuteExW", old_shell))

    def test_elevate_refuses_when_uac_prompt_suppressed(self):
        calls = []

        def fake_shell(*_args, **_kwargs):
            calls.append(1)
            return 1

        old_suppressed = win.uac_prompt_suppressed
        self.addCleanup(lambda: setattr(win, "uac_prompt_suppressed", old_suppressed))
        win.uac_prompt_suppressed = lambda: True
        self._patch_shell(fake_shell)
        with self.assertRaises(win.GuardError) as ctx_wait:
            win.elevate_and_wait(["stop"])
        self.assertIn("ConsentPromptBehaviorAdmin=0", str(ctx_wait.exception))
        self.assertIn("不会静默自动提权", str(ctx_wait.exception))
        self.assertIn("更改用户账户控制设置", str(ctx_wait.exception))
        with self.assertRaises(win.GuardError) as ctx_detached:
            win.elevate_detached(["watch"])
        self.assertIn("ConsentPromptBehaviorAdmin=0", str(ctx_detached.exception))
        self.assertEqual(calls, [], "UAC 提示被关闭时不得调用 ShellExecuteExW")

    def test_elevate_calls_shell_when_uac_prompt_enabled(self):
        calls = []

        def fake_shell(*_args, **_kwargs):
            calls.append(1)
            return 0

        old_suppressed = win.uac_prompt_suppressed
        self.addCleanup(lambda: setattr(win, "uac_prompt_suppressed", old_suppressed))
        win.uac_prompt_suppressed = lambda: False
        self._patch_shell(fake_shell)
        with self.assertRaises(win.GuardError) as ctx_wait:
            win.elevate_and_wait(["stop"])
        self.assertNotIn("ConsentPromptBehaviorAdmin=0", str(ctx_wait.exception))
        self.assertEqual(len(calls), 1)
        with self.assertRaises(win.GuardError) as ctx_detached:
            win.elevate_detached(["watch"])
        self.assertNotIn("ConsentPromptBehaviorAdmin=0", str(ctx_detached.exception))
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
