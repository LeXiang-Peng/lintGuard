# -*- coding: utf-8 -*-
"""Codex 适配器（.codex/hooks.json 的 PreToolUse / apply_patch）。"""
from __future__ import annotations

import json
import os

from .base import AgentAdapter, TIMEOUT, append_matcher_group, strip_matcher_groups
from .claude import claude_deny

HOOKS = ".codex/hooks.json"
MATCHER = "apply_patch|Edit|Write"


class CodexAdapter(AgentAdapter):
    id = "codex"
    name = "Codex"

    def claims(self, payload, env):
        return payload.get("tool_name") == "apply_patch" or "turn_id" in payload

    def install(self, ctx):
        doc = strip_matcher_groups(ctx.load(HOOKS), ctx.known)
        handler = {"type": "command", "command": ctx.command, "timeout": TIMEOUT}
        append_matcher_group(doc, "PreToolUse", MATCHER, handler)
        ctx.save(HOOKS, doc)

    def uninstall(self, ctx):
        if not os.path.isfile(ctx.path(HOOKS)):
            return
        doc = strip_matcher_groups(ctx.load(HOOKS), ctx.known)
        ctx.drop_if_empty(HOOKS, doc)

    def deny(self, payload, message):
        return 0, json.dumps(claude_deny(message), ensure_ascii=True), ""
