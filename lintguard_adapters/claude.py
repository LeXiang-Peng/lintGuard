# -*- coding: utf-8 -*-
"""Claude Code 适配器；Copilot CLI 复用同一个 .claude/settings.json hook。"""
from __future__ import annotations

import json
import os

from .base import AgentAdapter, TIMEOUT, append_matcher_group, strip_matcher_groups

SETTINGS = ".claude/settings.json"
MATCHER = "Write|Edit|MultiEdit"


def is_copilot(payload, env=None):
    env = os.environ if env is None else env
    if env.get("COPILOT_PROJECT_DIR") or env.get("COPILOT_HOOK_DIR"):
        return True
    return ("timestamp" in payload and "session_id" in payload
            and "transcript_path" not in payload)


def claude_deny(message):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": message,
    }}


class ClaudeAdapter(AgentAdapter):
    id = "claude"
    name = "Claude Code / Copilot CLI"

    def claims(self, payload, env):
        if env.get("COPILOT_PROJECT_DIR") or env.get("COPILOT_HOOK_DIR"):
            return True
        if payload.get("hook_event_name") == "preToolUse" or "cursor_version" in payload:
            return False
        if payload.get("tool_name") == "apply_patch" or "turn_id" in payload:
            return False
        return payload.get("hook_event_name") == "PreToolUse"

    def install(self, ctx):
        doc = strip_matcher_groups(ctx.load(SETTINGS), ctx.known)
        handler = {"type": "command", "command": ctx.command,
                   "timeout": TIMEOUT, "onFailure": "block"}
        append_matcher_group(doc, "PreToolUse", MATCHER, handler)
        ctx.save(SETTINGS, doc)

    def uninstall(self, ctx):
        if not os.path.isfile(ctx.path(SETTINGS)):
            return
        doc = strip_matcher_groups(ctx.load(SETTINGS), ctx.known)
        ctx.drop_if_empty(SETTINGS, doc)

    def deny(self, payload, message):
        if is_copilot(payload, os.environ):
            data = {"permissionDecision": "deny", "permissionDecisionReason": message}
        else:
            data = claude_deny(message)
        return 0, json.dumps(data, ensure_ascii=True), ""
