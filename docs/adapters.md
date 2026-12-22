# Agent 适配器

写前拦截按适配器拆分：核心负责解析工具载荷、生成候选内容和跑规则；适配器负责某个 Agent 的配置安装、载荷识别与 hook 回包格式。

| 适配器 id | 覆盖 | 配置文件 |
|---|---|---|
| `claude` | Claude Code、Copilot CLI | `.claude/settings.json` |
| `cursor` | Cursor | `.cursor/hooks.json` |
| `codex` | Codex | `.codex/hooks.json` |

内置实现位于 [`../lintguard_adapters/`](../lintguard_adapters)：`base.py` 是接口和配置助手，其余文件是参考实现。

## 新增一个适配器

1. 在 `lintguard_adapters/` 新建 `<id>.py`，继承 `AgentAdapter`。
2. 实现下面的接口，并在 `lintguard_adapters/__init__.py` 的 `ADAPTERS` 中注册实例。
3. 运行测试、`build.ps1` 重新打包。

```python
import json
import os

from .base import AgentAdapter, TIMEOUT, append_matcher_group, strip_matcher_groups


class MyAgentAdapter(AgentAdapter):
    id = "myagent"
    name = "My Agent"

    def claims(self, payload, env):
        return payload.get("hook_event_name") == "MyAgentPreToolUse"

    def normalize(self, payload):
        call = payload.get("tool_call") or {}
        return call.get("name", ""), call.get("arguments") or {}

    def install(self, ctx):
        rel = ".myagent/hooks.json"
        doc = ctx.load(rel)
        strip_matcher_groups(doc, ctx.known)
        append_matcher_group(doc, "PreToolUse", "Write|Edit", {
            "type": "command", "command": ctx.command, "timeout": TIMEOUT,
        })
        ctx.save(rel, doc)

    def uninstall(self, ctx):
        rel = ".myagent/hooks.json"
        if not os.path.isfile(ctx.path(rel)):
            return
        doc = strip_matcher_groups(ctx.load(rel), ctx.known)
        ctx.drop_if_empty(rel, doc)

    def deny(self, payload, message):
        return 0, json.dumps({"decision": "block", "reason": message}), ""
```

## 接口

- `claims(payload, env)`：只凭 hook 载荷和环境变量判断是否由本适配器处理。不要抢占其他 Agent 的载荷形状；例如 Claude 风格要排除 `turn_id` 和 `cursor_version`。返回 `True` 表示认领。
- `normalize(payload)`：把 Agent 的载荷转成 `(tool_name, tool_input)`。默认读取 `tool_name` / `toolName` 和 `tool_input` / `toolInput` / `toolArgs`。`tool_input` 约定见下节。
- `install(ctx)` / `uninstall(ctx)`：读写本 Agent 的配置。异常会被安装器捕获并打印警告，其他适配器继续工作。
- `allow(payload)` / `deny(payload, message)`：返回 `(returncode, stdout, stderr)`。默认放行是空 stdout、退出码 0；拒绝通常是退出码 0 + JSON。需要退出码 2 的 Agent 也可以直接返回。
- 安装上下文 `ctx`：
  - `ctx.command`：自动识别入口命令（推荐嵌入）。`ctx.agent_command`：带 `--agent <id>` 的显式入口，适用于载荷无法自动识别的 Agent。
  - `ctx.load(rel)` / `ctx.save(rel, doc)` / `ctx.path(rel)` / `ctx.remove(rel)`：JSON 读写与文件清理。
  - `ctx.known`：之前安装记录的 lintGuard 命令集合，用于重复安装时识别旧条目；`ctx.created`：本次新建的文件（卸载时用于 `drop_if_empty`）。
  - `strip_matcher_groups` / `strip_plain_hooks` / `append_matcher_group`：Claude/Codex 风格和 Cursor 风格 JSON 的公共助手；可参考三个内置适配器。

## normalize 的约定输入

`tool_name` 识别为 `Write`、`Edit`、`MultiEdit` 或 `apply_patch`（及其常见别名）。适配器只需映射自己的载荷，规则检查由核心统一完成：

- **Write**：`{"file_path": "...", "content": "..."}`（也接受 `path` / `contents` / `file_text` 等字段）。
- **Edit**：`{"file_path": "...", "old_string": "...", "new_string": "...", "replace_all": false}`；`MultiEdit` 用 `edits` 数组。
- **apply_patch**：`{"input": "*** Begin Patch..."}`（Codex / DSH 风格）。

如果 Agent 只提供“修改后文本”，可直接归一为 Write；如果提供补丁，可归一为 apply_patch 或自行还原成 Write 的完整内容。

## 未适配的 Agent

- 安装器只调用已注册的适配器；某个适配器缺失或被跳过，不会影响其他适配器，也不会生成该 Agent 的半成品配置。
- 安装时若检测到 Qoder CN、OpenCode、DeepSeek Harness 等已知但未适配的 Agent（见 `lintguard_adapters/__init__.py` 的 `KNOWN_UNADAPTED`），会提醒用户**遵守代码硬规范、不要写入违规代码**，并说明没有写前适配器。它不阻塞安装；保存监听与 git hook 仍照常工作。
- `lintGuard.exe hook` 收到未注册的 `--agent <id>`、或没有适配器认领的载荷时：**退出码 0 放行**，向 stderr 提醒调用方/用户遵守代码硬规范并说明没有适配器；不抛异常、不误拦截。能显示 stderr 的 Agent 也会看到这条提醒。
- 新增同 `id` 的适配器并注册后，对应提示自动消失。

## 测试

参考 [`../tests/test_agent_hooks.py`](../tests/test_agent_hooks.py) 的 `AdapterRegistryTests`：其中用一个临时适配器验证注册、安装、识别、拒绝、卸载，以及适配器异常不影响其他适配器。
