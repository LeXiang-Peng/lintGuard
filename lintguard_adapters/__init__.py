# -*- coding: utf-8 -*-
"""内置写前适配器注册表，以及“已安装但尚未适配”的 Agent 提示数据。"""
from __future__ import annotations

import os
import shutil

from .claude import ClaudeAdapter
from .cursor import CursorAdapter
from .codex import CodexAdapter

ADAPTERS = (ClaudeAdapter(), CursorAdapter(), CodexAdapter())
ALIASES = {"copilot": "claude"}

# 这些 Agent 已在本机有存在痕迹，但还没有内置适配器；安装时只提示，不写配置。
KNOWN_UNADAPTED = (
    {
        "id": "qoder",
        "name": "Qoder CN",
        "paths": ("~/.qoder-cn", "~/.qoder", "~/.lingma", "project:.qoder"),
        "commands": ("qoder", "qoder-cn", "lingma"),
    },
    {
        "id": "opencode",
        "name": "OpenCode",
        "paths": ("~/.config/opencode", "~/.opencode", "project:.opencode"),
        "commands": ("opencode",),
    },
    {
        "id": "dsh",
        "name": "DeepSeek Harness",
        "paths": ("~/.dsh", "project:.dsh"),
        "commands": ("dsh",),
    },
)


def get_adapters():
    return ADAPTERS


def get_adapter(agent_id):
    wanted = ALIASES.get(agent_id, agent_id)
    for adapter in ADAPTERS:
        if adapter.id == wanted:
            return adapter
    return None


def unadapted_notices(root):
    """返回在当前机器 / 项目中检测到、但还没有适配器的 Agent 列表。"""
    adapted = {adapter.id for adapter in ADAPTERS}
    home = os.path.expanduser("~")
    notices = []
    for item in KNOWN_UNADAPTED:
        if item["id"] in adapted:
            continue
        present = False
        for marker in item["paths"]:
            if marker.startswith("project:"):
                path = os.path.join(root, marker[8:].replace("/", os.sep))
            elif marker.startswith("~/"):
                path = os.path.join(home, marker[2:].replace("/", os.sep))
            else:
                path = marker
            if os.path.exists(path):
                present = True
                break
        if not present:
            present = any(shutil.which(cmd) for cmd in item["commands"])
        if present:
            notices.append(item)
    return notices
