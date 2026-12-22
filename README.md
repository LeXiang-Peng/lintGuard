<div align="center">

# lintGuard

**给 AI Coding Agent 加硬规范。**

把项目规则变成 AI Agent 写前拦截、提交时必拦的失败条件。单个 exe，无运行时配置。

[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)](#)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Single executable](https://img.shields.io/badge/single-exe-111111)](#快速开始)

</div>

AI Coding Agent 会写代码，但不一定会遵守团队规范。lintGuard 把规范放进工具层：**写前拦截，保存时提示，提交时必拦**。默认只保留一条内置约束——纯代码文件不超过 1000 行；需要更多检查时，在源码配置里添加自己的正则规则或外部 linter。

## 核心特性

- **单一内置规则** — 纯代码文件 1000 行上限；CSS、JSON、HTML 等样式、模板、数据与配置格式不受行数限制。
- **写前拦截** — 为 Claude Code / Copilot CLI、Codex、Cursor 安装 PreToolUse hook；违规的写入与编辑在落盘前被拒绝。
- **适配器扩展** — 适配器位于 [`lintguard_adapters/`](lintguard_adapters)；未适配的 Agent 不会被误写配置，安装时会提示。
- **保存时提示** — 后台隐藏监听，违规时弹窗并写入错误日志，不阻塞编辑器保存。
- **提交时硬拦截** — 同时使用 `pre-commit` 与 `prepare-commit-msg`，普通 `git commit --no-verify` 也会被拦下。
- **用户自定义规则** — 支持逐行正则、外部 linter，以及包含目录、排除目录和扩展名范围配置。
- **安装保护** — 单文件安装，ACL 与高完整性标签保护核心文件。

## 快速开始

1. 下载 [`dist/lintGuard.exe`](dist/lintGuard.exe)
2. 把 `lintGuard.exe` 放到**目标项目根目录**
3. **以管理员身份运行**

安装器会自动完成：

- 安装 git hooks；已有 hook 会备份，并在检查通过后继续调用
- 安装 AI Agent 写前 hook（Claude Code / Copilot CLI、Codex、Cursor；保留已有配置）
- 启动隐藏的后台保存监听，并创建 SYSTEM 开机任务
- 设置 ACL 与高完整性保护

> [!IMPORTANT]
> 安装、`watch`、`stop` 会请求 Windows UAC，由你确认；取消 UAC 会中止。`check` 不需要管理员权限。已有监听时，先运行 `lintGuard.exe stop` 再重新启动。

## 实际效果

```text
$ git commit -m "add feature"
lintGuard: 发现 1 个问题
FAIL src/app.py
  [max_lines] 实际 1001 行，上限 1000 行
结果: 失败
```

## 常用命令

| 命令 | 用途 |
|---|---|
| `lintGuard.exe check` | 检查整个项目 |
| `lintGuard.exe check --staged` | 检查 git 暂存区 |
| `lintGuard.exe check --files src\app.py` | 检查指定文件 |
| `lintGuard.exe watch` | 前台运行监听（调试） |
| `lintGuard.exe stop` | 停止当前监听，保留 hooks、ACL 与开机任务 |
| `lintGuard.exe uninstall` | 彻底卸载：停止监听、删除任务、恢复 hooks 与 ACL |

## 配置

规则来自 [`lintguard_config.py`](lintguard_config.py)，打包后固化在 exe 内，使用阶段没有运行时配置文件。修改规则后运行 `build.ps1` 重新打包。

默认配置只开启纯代码的 `max_lines`。自定义规则写在 `regex_rules` 和 `external_commands` 中：

```python
CONFIG = {
    "max_lines": 1000,
    "max_lines_extensions": [".py", ".js", ".java"],
    "include_extensions": [".py", ".js", ".ts"],
    "include_dirs": [],
    "exclude_dirs": [".git", "node_modules", "dist", "build"],
    "regex_rules": [],
    "external_commands": [],
}
```

- `max_lines_extensions`：受行数上限约束的纯代码扩展名。
- `include_dirs` / `exclude_dirs`：限定扫描范围；排除优先于包含。
- `regex_rules`：逐行正则规则，匹配即违规。
- `external_commands`：外部 linter，非零退出即拦截。

完整字段、示例与扩展名保护说明见 [`docs/configuration.md`](docs/configuration.md) 与 [`examples/lintguard_config.example.py`](examples/lintguard_config.example.py)。

## 边界

- 本地 hook 不是绝对安全边界；修改 `core.hooksPath`、使用 plumbing 命令或走服务端提交仍可能绕过。需要强门禁时，请在 CI 中运行同样的检查。
- 写前拦截依赖 Agent 的 PreToolUse hook，只覆盖文件写入工具；shell 命令或未接入 hook 的工具仍可绕过。保存监听只提示，`git commit` 仍是硬拦截。
- 未内置适配器的 Agent 只提醒遵守代码硬规范、不写 hook，也不影响其他功能。
- 仅支持 Windows；exe 未签名；非 git 项目只安装监听与 AI Agent hook，不安装 git hooks。
- 打包后不能修改规则；需要修改源码并重新打包。

更多行为、日志与故障排查见 [`docs/behavior.md`](docs/behavior.md)。

## 开发

```powershell
python -m unittest discover -s tests -v
powershell -File .\build.ps1
```

入口是 [`lintguard.py`](lintguard.py)，源码配置是 [`lintguard_config.py`](lintguard_config.py)，测试位于 [`tests/`](tests)。

接入新 Agent 见 [`docs/adapters.md`](docs/adapters.md) 与 [`examples/agent_adapter_example.py`](examples/agent_adapter_example.py)。

## Contributing

欢迎提交 issue 或 pull request。请保持单文件安装体验，新增规则优先通过 [`lintguard_config.py`](lintguard_config.py) 配置并重新打包，不要引入目标项目的运行时依赖。

## License

[MIT](LICENSE) © 2026 LeXiang-Peng
