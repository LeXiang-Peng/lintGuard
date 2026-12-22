# -*- coding: utf-8 -*-
"""写前适配器公共协议与配置读写助手。"""
from __future__ import annotations

import base64
import json
import os
import re

TIMEOUT = 30


class AdapterError(Exception):
    pass


def is_ours_command(command, known):
    if not isinstance(command, str):
        return False
    if command in known:
        return True
    text = command
    encoded = re.search(r"-EncodedCommand\s+([A-Za-z0-9+/=]+)", command, re.IGNORECASE)
    if encoded:
        try:
            text += "\n" + base64.b64decode(encoded.group(1)).decode("utf-16-le", "ignore")
        except Exception:
            pass
    return "hook" in text and "--root" in text and "lintguard" in text.lower()


def strip_matcher_groups(doc, known):
    """移除 Claude / Codex 风格 matcher group 中的 lintGuard handler。"""
    hooks = doc.get("hooks") if isinstance(doc, dict) else None
    if not isinstance(hooks, dict):
        return doc
    for event in list(hooks):
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            if not isinstance(group, dict):
                kept_groups.append(group)
                continue
            handlers = group.get("hooks")
            if not isinstance(handlers, list):
                kept_groups.append(group)
                continue
            kept = [h for h in handlers
                    if not (isinstance(h, dict) and is_ours_command(h.get("command"), known))]
            if kept:
                if len(kept) != len(handlers):
                    group = dict(group)
                    group["hooks"] = kept
                kept_groups.append(group)
        if kept_groups:
            hooks[event] = kept_groups
        else:
            hooks.pop(event, None)
    if not hooks:
        doc.pop("hooks", None)
    return doc


def strip_plain_hooks(doc, event, known):
    """移除 Cursor 风格直接 entry 中的 lintGuard hook。"""
    hooks = doc.get("hooks") if isinstance(doc, dict) else None
    entries = hooks.get(event) if isinstance(hooks, dict) else None
    if not isinstance(entries, list):
        return doc
    kept = [e for e in entries
            if not (isinstance(e, dict) and is_ours_command(e.get("command"), known))]
    if kept:
        hooks[event] = kept
    else:
        hooks.pop(event, None)
    if not hooks:
        doc.pop("hooks", None)
    return doc


def append_matcher_group(doc, event, matcher, handler):
    if not isinstance(doc, dict):
        raise AdapterError("hook 配置顶层必须是 JSON 对象")
    hooks = doc.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise AdapterError("hook 配置的 hooks 必须是对象")
    groups = hooks.setdefault(event, [])
    if not isinstance(groups, list):
        raise AdapterError("hook 配置的 hooks.%s 必须是数组" % event)
    groups.append({"matcher": matcher, "hooks": [handler]})
    return doc


def is_empty_doc(doc):
    if not isinstance(doc, dict):
        return False
    return not doc or set(doc) <= {"version"} or (
        set(doc) <= {"version", "hooks"} and not doc.get("hooks"))


class AdapterContext:
    """安装 / 卸载时传给适配器的项目上下文与读写助手。"""

    def __init__(self, root, command, agent_command, known, created):
        self.root = os.path.abspath(root)
        self.command = command
        self.agent_command = agent_command
        self.known = set(known or ())
        self.created = set(created or ())

    def path(self, rel):
        return os.path.join(self.root, rel.replace("/", os.sep))

    def load(self, rel):
        path = self.path(rel)
        if not os.path.exists(path):
            return {}
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                doc = json.load(fh)
        except (OSError, ValueError) as exc:
            raise AdapterError("%s 无法解析为 JSON: %s" % (rel, exc))
        if not isinstance(doc, dict):
            raise AdapterError("%s 顶层必须是 JSON 对象" % rel)
        return doc

    def save(self, rel, doc):
        path = self.path(rel)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if not os.path.exists(path):
            self.created.add(rel)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=2)
            fh.write("\n")

    def remove(self, rel):
        try:
            os.remove(self.path(rel))
        except OSError:
            return
        parent = os.path.dirname(self.path(rel))
        try:
            if os.path.isdir(parent) and not os.listdir(parent):
                os.rmdir(parent)
        except OSError:
            pass

    def drop_if_empty(self, rel, doc):
        if rel in self.created and is_empty_doc(doc):
            self.remove(rel)
        else:
            self.save(rel, doc)


class AgentAdapter:
    """实现一个 Agent 的写前适配器所需的最小接口。

    install / uninstall 负责配置落盘与清理；claims 负责按 hook 载荷自动识别；
    allow / deny 负责返回该 Agent 的 hook 响应格式。
    """

    id = ""
    name = ""

    def claims(self, payload, env):
        return False

    def normalize(self, payload):
        """把 Agent 的 hook 载荷转成 (tool_name, tool_input)；默认适配 Claude 风格。"""
        name = str(payload.get("tool_name") or payload.get("toolName") or "").strip()
        args = payload.get("tool_input")
        if args is None:
            args = payload.get("toolInput")
        if args is None:
            args = payload.get("toolArgs", payload.get("tool_args"))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                return "", {}
        return name, args if isinstance(args, dict) else {}

    def install(self, ctx):
        raise NotImplementedError

    def uninstall(self, ctx):
        raise NotImplementedError

    def allow(self, payload):
        return 0, "", ""

    def deny(self, payload, message):
        raise NotImplementedError
