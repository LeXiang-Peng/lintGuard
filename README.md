<div align="center">

# lintGuard

**给 AI Coding Agent 加硬规范。**

把项目规则变成保存时可见、提交时必拦的失败条件。单个 exe，无运行时配置。

[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)](#)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Version: 1.0.0](https://img.shields.io/badge/version-1.0.0-blue)](#)
[![Single executable](https://img.shields.io/badge/single-exe-111111)](#三分钟上手)
[![Tests: 63 passed](https://img.shields.io/badge/tests-63%20passed-brightgreen)](#开发)

</div>

lintGuard 是 Windows 上的 AI Coding Agent 硬规范工具。它把“别写太长、别留冲突标记、别违反规则”从提示词变成工具层的硬失败：**保存时提示，提交时拦截，开机后持续监控**。

单个 `lintGuard.exe` 放到项目根目录即可安装，目标项目不需要 Python，也没有运行时配置文件。

> [!NOTE]
> 内置示例规则：**纯代码文件单文件 1000 行上限**（CSS、JSON、HTML 等样式/模板/数据/配置格式不受行数限制；末尾换行不做要求）。规则可在源码 [`lintguard_config.py`](lintguard_config.py) 中扩展，打包后固化在 exe 内；使用阶段没有配置文件，不能修改或删除内置规则。

## 核心特性

- **提交硬拦截** — `pre-commit` + `prepare-commit-msg` 双 hook；普通 `git commit --no-verify` 也会被拦下。
- **后台保存监听** — 隐藏运行、无黑窗口；SYSTEM `AtStartup` 开机自启，未登录也监控。
- **清晰反馈** — 违规弹出可关闭错误窗口，并写入项目根目录的毫秒错误日志。
- **规则可扩展** — 源码配置内置规则开关、逐行正则规则和外部 linter。
- **安装保护** — 单文件安装，ACL + 高完整性标签保护核心文件。

## 三分钟上手

1. 从 [`dist/lintGuard.exe`](dist/lintGuard.exe) 下载可执行文件。
2. 把 `lintGuard.exe` 放到**目标项目根目录**。
3. **以管理员身份运行**：右键选择“以管理员身份运行”，或双击后在 Windows UAC 弹窗中点击“是”。

安装完成后会打印摘要，无需再手动运行。安装器会自动完成：

- 安装 git `pre-commit` 与 `prepare-commit-msg` hook；已有 hook 备份为 `*.lintguard.bak`，检查通过后继续调用
- 启动隐藏后台监听，并创建最高权限的 SYSTEM 开机任务（`AtStartup`）
- 设置 ACL 与高完整性保护

> [!IMPORTANT]
> 安装、`stop`、`watch` 会弹出 Windows UAC，由你确认；取消 UAC 会中止。
> 桌面目录本身、盘符根目录、UNC 共享根目录会被拒绝；启动失败会弹出 `lintGuard 无法启动` 提示。
> 已有监听时再次运行会被拒绝并弹出 `lintGuard 重复启动` 提示；先运行 `lintGuard.exe stop`，再重新启动。

## 实际效果

```text
$ git commit -m "add feature"
lintGuard: 发现 1 个问题
FAIL src/app.py
  [max_lines] 实际 1001 行，上限 1000 行
结果: 失败
```

修复后：

```text
$ git commit -m "add feature"
lintGuard: 通过（检查 1 个文件）
[main 1a2b3c4] add feature
```

保存时触发违规，项目根目录会生成 `lintguard-errors-YYYY-MM-DD_HH-MM-SS-mmm.log`。

## 常用命令

```text
lintGuard.exe check
lintGuard.exe check --staged
lintGuard.exe check --files src\app.py
lintGuard.exe watch
lintGuard.exe stop
lintGuard.exe uninstall
```

| 命令 | 用途 |
|---|---|
| `check` | 检查项目或指定文件；`--staged` 读取 git 暂存区 |
| `watch` | 前台监听调试；后台监听由系统任务/安装器启动 |
| `stop` | 管理员停止当前监听与运行中的 SYSTEM 任务实例；保留 hooks、ACL 与任务注册 |
| `uninstall` | 管理员彻底卸载：停止监听、删除任务、恢复 hooks 与 ACL |

退出码：`0` 通过，`1` 规则违规，`2` 配置、用法、安装或环境错误。

## 源码配置（仅打包前）

规则**只来自** [`lintguard_config.py`](lintguard_config.py) 的 `CONFIG`；打包后的 exe 不再读取任何配置文件。修改规则需编辑源码并运行 `build.ps1` 重新打包。

```python
CONFIG = {
    "max_lines": 1000,
    "max_lines_extensions": [".py", ".js", ".java"],
    "include_extensions": [".py", ".js", ".ts"],
    "include_dirs": [],
    "exclude_dirs": [".git", "node_modules", "dist", "build"],
    "rules": {"final_newline": False},
    "regex_rules": [],
    "external_commands": [],
}
```

- `include_dirs` 为空扫描全项目；非空只扫描这些文件夹。
- `exclude_dirs` 支持目录名或相对路径前缀，**排除优先于包含**。
- `regex_rules`：逐行正则，匹配即违规。
- `external_commands`：外部 linter，非零退出即拦截。
- `max_lines_extensions`：受行数上限约束的纯代码扩展名；CSS/JSON/HTML/YAML 等不受行数限制。
- `rules.final_newline` 默认关闭：所有文件都不要求末尾换行。
- `rule_exemptions`：按扩展名额外豁免内置规则，默认空。

完整字段、示例与扩展名保护说明见 [`docs/configuration.md`](docs/configuration.md) 与 [`examples/lintguard_config.example.py`](examples/lintguard_config.example.py)。

## 边界

> [!WARNING]
> **本地 hook 不是绝对安全边界。** 修改 `core.hooksPath`、使用 `git commit-tree` 等 plumbing 命令、换机器提交或走服务端/网页提交仍可能绕过本地检查。最终门禁建议在 CI 中运行同样检查并启用分支保护。

- 保存监听只提示，**不阻止编辑器保存**；硬拦截发生在 `git commit`。
- 扩展名保护依赖 watch 运行；原路径被占用时不覆盖。
- 仅支持 Windows；exe 未签名；非 git 项目不安装 hooks。
- 打包后不能改配置；规则固化在 exe 内。

更多行为、日志、安装细节与故障排查见 [`docs/behavior.md`](docs/behavior.md)。

## 开发

```powershell
python -m unittest discover -s tests -v
powershell -File .\build.ps1
```

- 入口：[`lintguard.py`](lintguard.py)
- 源码配置：[`lintguard_config.py`](lintguard_config.py)
- Windows/安装辅助：[`lintguard_win.py`](lintguard_win.py)
- 测试：[`tests/`](tests)

## Contributing

欢迎提交 issue 或 pull request。请保持单个可执行文件的安装体验，新增规则优先通过 `lintguard_config.py` 扩展并重新打包，不要引入目标项目的运行时依赖。

## License

[MIT](LICENSE) © 2026 LeXiang-Peng
