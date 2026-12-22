# -*- coding: utf-8 -*-
"""示例适配器模板：复制到 lintguard_adapters/ 后按自己的 Agent 协议修改。"""
from __future__ import annotations

import json
import os

from lintguard_adapters.base import (
    AgentAdapter, TIMEOUT, append_matcher_group, strip_matcher_groups,
)


class ExampleAgentAdapter(AgentAdapter):
    id = "example-agent"
    name = "Example Agent"

    def claims(self, payload, env):
        return payload.get("hook_event_name") == "ExamplePreToolUse"

    def normalize(self, payload):
        call = payload.get("tool_call") or {}
        return call.get("name", ""), call.get("arguments") or {}

    def install(self, ctx):
        rel = ".example-agent/hooks.json"
        doc = ctx.load(rel)
        strip_matcher_groups(doc, ctx.known)
        append_matcher_group(doc, "PreToolUse", "Write|Edit", {
            "type": "command", "command": ctx.command, "timeout": TIMEOUT,
        })
        ctx.save(rel, doc)

    def uninstall(self, ctx):
        rel = ".example-agent/hooks.json"
        if not os.path.isfile(ctx.path(rel)):
            return
        doc = strip_matcher_groups(ctx.load(rel), ctx.known)
        ctx.drop_if_empty(rel, doc)

    def deny(self, payload, message):
        return 0, json.dumps({"decision": "block", "reason": message}), ""
