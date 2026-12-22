# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "lintguard.py")
sys.path.insert(0, ROOT)
import lintguard  # noqa: E402
import lintguard_agent as agent  # noqa: E402


def lines_file(n):
    return "\n".join("line %d" % i for i in range(1, n + 1)) + "\n"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def run_hook(payload, root, agent=None, raw=None, env=None):
    argv = [sys.executable, SRC, "hook", "--root", root]
    if agent:
        argv += ["--agent", agent]
    return subprocess.run(
        argv, input=raw if raw is not None else json.dumps(payload, ensure_ascii=False),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=60,
    )


def claude_write(path, content):
    return {"tool_name": "Write", "tool_input": {"file_path": path, "content": content}}


class HookTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lintguard-agent-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_claude_write_denies_1001_lines(self):
        target = os.path.join(self.dir, "big.py")
        r = run_hook(claude_write(target, lines_file(1001)), self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        out = data["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("max_lines", out["permissionDecisionReason"])
        self.assertIn("1001", out["permissionDecisionReason"])
        self.assertFalse(os.path.exists(target))

    def test_claude_write_allows_1000_lines(self):
        r = run_hook(claude_write(os.path.join(self.dir, "ok.py"), lines_file(1000)), self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")
        self.assertEqual(r.stderr.strip(), "")

    def test_claude_edit_denies_before_write(self):
        path = os.path.join(self.dir, "edit.py")
        write(path, lines_file(990))
        old = "line 990"
        new = old + "\n" + "\n".join("extra %d" % i for i in range(20))
        payload = {"tool_name": "Edit", "tool_input": {
            "file_path": path, "old_string": old, "new_string": new}}
        r = run_hook(payload, self.dir)
        data = json.loads(r.stdout)
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("1010", data["hookSpecificOutput"]["permissionDecisionReason"])
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().splitlines()), 990)

    def test_claude_multiedit_denies(self):
        path = os.path.join(self.dir, "multi.py")
        write(path, lines_file(990))
        payload = {"tool_name": "MultiEdit", "tool_input": {
            "file_path": path,
            "edits": [
                {"old_string": "line 990\n", "new_string": "line 990\n" + lines_file(11)},
            ]}}
        r = run_hook(payload, self.dir)
        data = json.loads(r.stdout)
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_edit_with_missing_old_string_does_not_block(self):
        path = os.path.join(self.dir, "nomatch.py")
        write(path, lines_file(990))
        payload = {"tool_name": "Edit", "tool_input": {
            "file_path": path, "old_string": "not in file", "new_string": "anything"}}
        r = run_hook(payload, self.dir)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "")

    def test_cursor_write_payload_and_allow(self):
        target = os.path.join(self.dir, "cursor.py")
        payload = {"hook_event_name": "preToolUse", "cursor_version": "2026.12.15",
                   "tool_name": "Write",
                   "tool_input": {"path": target, "contents": lines_file(1001)}}
        r = run_hook(payload, self.dir)
        data = json.loads(r.stdout)
        self.assertEqual(data["permission"], "deny")
        self.assertIn("max_lines", data["agent_message"])
        ok = dict(payload)
        ok["tool_input"] = {"path": target, "contents": lines_file(1000)}
        r2 = run_hook(ok, self.dir)
        self.assertEqual(json.loads(r2.stdout), {"permission": "allow"})

    def test_copilot_gets_top_level_permission_decision(self):
        env = dict(os.environ, COPILOT_PROJECT_DIR=self.dir)
        payload = claude_write(os.path.join(self.dir, "copilot.py"), lines_file(1001))
        r = run_hook(payload, self.dir, env=env)
        data = json.loads(r.stdout)
        self.assertEqual(data["permissionDecision"], "deny")
        self.assertIn("max_lines", data["permissionDecisionReason"])

    def test_codex_apply_patch_add_denies(self):
        patch = "*** Begin Patch\n*** Add File: big.py\n" + \
                "".join("+line %d\n" % i for i in range(1, 1002)) + "*** End Patch\n"
        payload = {"tool_name": "apply_patch", "turn_id": "t1",
                   "tool_input": {"command": patch}}
        r = run_hook(payload, self.dir, agent="codex")
        data = json.loads(r.stdout)
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("max_lines", data["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "big.py")))

    def test_codex_apply_patch_update_counts_proposed_content(self):
        path = os.path.join(self.dir, "big.py")
        write(path, lines_file(999))
        patch = ("*** Begin Patch\n*** Update File: big.py\n@@\n"
                 " line 998\n line 999\n+extra 1\n+extra 2\n*** End Patch\n")
        payload = {"tool_name": "apply_patch", "turn_id": "t1",
                   "tool_input": {"command": patch}}
        r = run_hook(payload, self.dir, agent="codex")
        data = json.loads(r.stdout)
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("1001", data["hookSpecificOutput"]["permissionDecisionReason"])
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().splitlines()), 999)

    def test_codex_apply_patch_allows_valid(self):
        patch = "*** Begin Patch\n*** Add File: ok.py\n+print(1)\n*** End Patch\n"
        payload = {"tool_name": "apply_patch", "turn_id": "t1",
                   "tool_input": {"command": patch}}
        r = run_hook(payload, self.dir, agent="codex")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "")

    def test_malformed_apply_patch_is_blocked(self):
        payload = {"tool_name": "apply_patch", "turn_id": "t1",
                   "tool_input": {"command": "*** Begin Patch\n*** Update File: x.py\nnot a hunk\n*** End Patch"}}
        r = run_hook(payload, self.dir, agent="codex")
        data = json.loads(r.stdout)
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("无法", data["hookSpecificOutput"]["permissionDecisionReason"])

    def test_outside_root_excluded_and_non_code_are_allowed(self):
        other = tempfile.mkdtemp(prefix="lintguard-outside-")
        self.addCleanup(shutil.rmtree, other, True)
        for target in (
            os.path.join(other, "outside.py"),
            os.path.join(self.dir, "node_modules", "vendor.py"),
            os.path.join(self.dir, "README.md"),
            os.path.join(self.dir, "data.json"),
        ):
            r = run_hook(claude_write(target, lines_file(1001)), self.dir)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "", target)

    def test_hook_blocks_malformed_stdin(self):
        r = run_hook(None, self.dir, raw="not json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("lintGuard", r.stderr)


class ConfigPatchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lintguard-agent-cfg-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.orig = lintguard.CONFIG
        self.addCleanup(setattr, lintguard, "CONFIG", self.orig)

    def test_regex_rule_checks_proposed_content(self):
        cfg = copy.deepcopy(self.orig)
        cfg["regex_rules"] = [{"id": "no_todo", "pattern": "TODO", "message": "不允许 TODO"}]
        lintguard.CONFIG = cfg
        path = os.path.join(self.dir, "a.py")
        code, out, _err = agent.handle_hook(
            json.dumps({"tool_name": "Write", "tool_input": {
                "file_path": path, "content": "x = 1  # TODO\n"}}), root=self.dir)
        self.assertEqual(code, 0)
        self.assertIn("no_todo", json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_external_command_checks_proposed_content(self):
        cfg = copy.deepcopy(self.orig)
        script = "import sys; sys.exit(1 if 'BAD' in open(sys.argv[1], encoding='utf-8').read() else 0)"
        cfg["external_commands"] = [{"id": "block_bad",
                                     "command": [sys.executable, "-c", script]}]
        lintguard.CONFIG = cfg
        path = os.path.join(self.dir, "a.py")
        code, out, _err = agent.handle_hook(
            json.dumps({"tool_name": "Write", "tool_input": {
                "file_path": path, "content": "BAD = 1\n"}}), root=self.dir)
        self.assertEqual(code, 0)
        data = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(data["permissionDecision"], "deny")
        self.assertIn("block_bad", data["permissionDecisionReason"])
        code2, out2, _err = agent.handle_hook(
            json.dumps({"tool_name": "Write", "tool_input": {
                "file_path": path, "content": "GOOD = 1\n"}}), root=self.dir)
        self.assertEqual(code2, 0)
        self.assertEqual(out2, "")


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lintguard-agent-install-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _agents_doc(self, rel):
        with open(os.path.join(self.dir, rel.replace("/", os.sep)), encoding="utf-8") as fh:
            return json.load(fh)

    def test_install_writes_three_and_is_idempotent(self):
        installed, skipped = agent.install_agent_hooks(self.dir)
        self.assertEqual(installed, ["claude", "cursor", "codex"])
        self.assertEqual(skipped, [])
        for rel in (".claude/settings.json", ".cursor/hooks.json", ".codex/hooks.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.dir, rel.replace("/", os.sep))))
        agent.install_agent_hooks(self.dir)
        claude = self._agents_doc(".claude/settings.json")
        cursor = self._agents_doc(".cursor/hooks.json")
        codex = self._agents_doc(".codex/hooks.json")
        self.assertEqual(len(claude["hooks"]["PreToolUse"]), 1)
        self.assertEqual(len(cursor["hooks"]["preToolUse"]), 1)
        self.assertEqual(len(codex["hooks"]["PreToolUse"]), 1)
        claude_handler = claude["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertEqual(claude_handler["onFailure"], "block")
        self.assertIn("-EncodedCommand ", claude_handler["command"])
        decoded = base64.b64decode(claude_handler["command"].split()[-1]).decode("utf-16-le")
        self.assertIn("hook", decoded)
        self.assertIn(self.dir, decoded)
        self.assertTrue(cursor["hooks"]["preToolUse"][0]["failClosed"])
        self.assertEqual(cursor["hooks"]["preToolUse"][0]["command"], claude_handler["command"])
        self.assertNotIn("onFailure", codex["hooks"]["PreToolUse"][0]["hooks"][0])

    def test_install_preserves_existing_and_uninstall_only_removes_ours(self):
        claude_path = os.path.join(self.dir, ".claude", "settings.json")
        cursor_path = os.path.join(self.dir, ".cursor", "hooks.json")
        write(claude_path, json.dumps({
            "permissions": {"allow": ["Bash(ls)"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "echo existing"}]}]},
        }))
        write(cursor_path, json.dumps({
            "version": 1, "hooks": {"afterFileEdit": [{"command": "echo after"}]}}))
        agent.install_agent_hooks(self.dir)
        claude = self._agents_doc(".claude/settings.json")
        self.assertEqual(claude["permissions"], {"allow": ["Bash(ls)"]})
        self.assertEqual(len(claude["hooks"]["PreToolUse"]), 2)
        cursor = self._agents_doc(".cursor/hooks.json")
        self.assertEqual(cursor["hooks"]["afterFileEdit"], [{"command": "echo after"}])
        self.assertEqual(len(cursor["hooks"]["preToolUse"]), 1)
        agent.uninstall_agent_hooks(self.dir)
        claude2 = self._agents_doc(".claude/settings.json")
        self.assertEqual(claude2["permissions"], {"allow": ["Bash(ls)"]})
        self.assertEqual(len(claude2["hooks"]["PreToolUse"]), 1)
        self.assertEqual(claude2["hooks"]["PreToolUse"][0]["matcher"], "Bash")
        cursor2 = self._agents_doc(".cursor/hooks.json")
        self.assertEqual(cursor2["hooks"]["afterFileEdit"], [{"command": "echo after"}])
        self.assertNotIn("preToolUse", cursor2["hooks"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".codex", "hooks.json")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".codex")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".lintguard", "agent_hooks.json")))

    def test_invalid_existing_json_is_left_untouched(self):
        cursor_path = os.path.join(self.dir, ".cursor", "hooks.json")
        write(cursor_path, "{ not json")
        installed, skipped = agent.install_agent_hooks(self.dir)
        self.assertEqual(installed, ["claude", "codex"])
        self.assertTrue(any("cursor" in item for item in skipped))
        with open(cursor_path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{ not json")
        self.assertTrue(os.path.isfile(os.path.join(self.dir, ".claude", "settings.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, ".codex", "hooks.json")))

    def test_encoded_command_never_contains_double_slash(self):
        root = os.path.join(self.dir, "x" + chr(0xF0FF))
        command = agent.hook_command(root)
        self.assertNotIn("//", command)
        decoded = base64.b64decode(command.split()[-1]).decode("utf-16-le")
        self.assertIn("hook", decoded)

    def test_generated_command_denies_via_powershell_and_cmd(self):
        if os.name != "nt":
            self.skipTest("Windows shell command")
        agent.install_agent_hooks(self.dir)
        command = self._agents_doc(".claude/settings.json")["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        target = os.path.join(self.dir, "blocked.py")
        payload = json.dumps(claude_write(target, lines_file(1001)))
        ps1 = os.path.join(self.dir, "run-hook.ps1")
        cmd = os.path.join(self.dir, "run-hook.cmd")
        write(ps1, command + "\n")
        write(cmd, "@echo off\r\n" + command + "\r\n")
        for argv in (
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1],
            ["cmd.exe", "/d", "/c", cmd],
        ):
            r = subprocess.run(argv, input=payload, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        bash = r"C:\Program Files\Git\bin\bash.exe"
        if os.path.isfile(bash):
            r = subprocess.run([bash, "-lc", command], input=payload, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertFalse(os.path.exists(target))

    def test_codex_expression_works_as_powershell_command(self):
        if os.name != "nt":
            self.skipTest("Windows shell command")
        agent.install_agent_hooks(self.dir)
        command = self._agents_doc(".codex/hooks.json")["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        patch = "*** Begin Patch\n*** Add File: big.py\n" + \
                "".join("+x = %d\n" % i for i in range(1001)) + "*** End Patch\n"
        payload = json.dumps({"tool_name": "apply_patch", "turn_id": "t", "tool_input": {"command": patch}})
        wrapper = os.path.join(self.dir, "codex-wrapper.ps1")
        write(wrapper, command + "\n")
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", wrapper],
            input=payload, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
