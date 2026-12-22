# -*- coding: utf-8 -*-
"""Cursor 适配器（.cursor/hooks.json 的 preToolUse）。"""
from __future__ import annotations

import json
import os

from .base import (
    AdapterError, AgentAdapter, TIMEOUT, is_empty_doc, strip_plain_hooks,
)

HOOKS = ".cursor/hooks.json"
EVENT = "preToolUse"
MATCHER = "Write|Edit|MultiEdit|apply_patch"


class CursorAdapter(AgentAdapter):
    id = "cursor"
    name = "Cursor"

    def claims(self, payload, env):
        if env.get("CURSOR_PROJECT_DIR") or env.get("CURSOR_VERSION"):
            return True
        return payload.get("hook_event_name") == EVENT or "cursor_version" in payload

    def install(self, ctx):
        doc = strip_plain_hooks(ctx.load(HOOKS), EVENT, ctx.known)
        doc.setdefault("version", 1)
        hooks = doc.setdefault("hooks", {})
        if not isinstance(hooks, dict):
            raise AdapterError("Cursor hook 配置的 hooks 必须是对象")
        entries = hooks.setdefault(EVENT, [])
        if not isinstance(entries, list):
            raise AdapterError("Cursor hook 配置的 hooks.%s 必须是数组" % EVENT)
        entries.append({
            "command": ctx.command, "matcher": MATCHER,
            "timeout": TIMEOUT, "failClosed": True,
        })
        ctx.save(HOOKS, doc)

    def uninstall(self, ctx):
        if not os.path.isfile(ctx.path(HOOKS)):
            return
        doc = strip_plain_hooks(ctx.load(HOOKS), EVENT, ctx.known)
        if HOOKS in ctx.created and is_empty_doc(doc):
            ctx.remove(HOOKS)
        else:
            ctx.save(HOOKS, doc)

    def allow(self, payload):
        return 0, json.dumps({"permission": "allow"}, ensure_ascii=True), ""

    def deny(self, payload, message):
        data = {"permission": "deny", "user_message": message, "agent_message": message}
        return 0, json.dumps(data, ensure_ascii=True), ""
