<div align="center">

# lintGuard

**给 AI Coding Agent 加硬规范。**

把项目规则变成保存时可见、提交时必拦的失败条件。单个 exe，无运行时配置。

[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)](#)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Single executable](https://img.shields.io/badge/single-exe-111111)](#快速开始)

</div>

lintGuard 是 Windows 上的 AI Coding Agent 硬规范工具。内置约束只有一个：纯代码文件不超过 1000 行；CSS、JSON、HTML 等样式、模板、数据与配置格式不受行数限制。也可在源码中配置逐行正则和外部 linter。

## 快速开始

1. 下载 [`dist/lintGuard.exe`](dist/lintGuard.exe)
2. 放到目标项目根目录
3. 以管理员身份运行

安装器会配置 git 提交拦截、隐藏的后台保存监听和 SYSTEM 开机任务。提交拦截同时覆盖 `pre-commit` 与 `prepare-commit-msg`，`git commit --no-verify` 同样会被拦下。

> [!IMPORTANT]
> 安装、`watch`、`stop` 会请求 Windows UAC；`check` 不需要管理员权限。已有监听时先执行 `lintGuard.exe stop` 再重新运行。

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
| `lintGuard.exe check --staged` | 检查暂存区 |
| `lintGuard.exe check --files src\app.py` | 检查指定文件 |
| `lintGuard.exe watch` | 前台运行监听（调试） |
| `lintGuard.exe stop` | 停止当前监听 |
| `lintGuard.exe uninstall` | 卸载 lintGuard |

## 配置

规则来自 [`lintguard_config.py`](lintguard_config.py)，打包后固化在 exe 内；修改后运行 `build.ps1` 重新打包。

默认只开启纯代码的 `max_lines`。需要额外检查时，可配置 `regex_rules`（逐行正则）和 `external_commands`（外部 linter）；包含范围、排除目录和扩展名范围也都在同一文件中。完整字段与示例见 [`docs/configuration.md`](docs/configuration.md)。

## 边界

- 本地 hook 不是绝对安全边界；需要强门禁时请在 CI 中运行同样的检查。
- 保存监听只提示，不阻止保存；硬拦截发生在 `git commit`。
- 仅支持 Windows；exe 未签名；打包后不能修改规则。

更多行为与日志说明见 [`docs/behavior.md`](docs/behavior.md)。

## 开发

```powershell
python -m unittest discover -s tests -v
powershell -File .\build.ps1
```

欢迎提交 issue 或 pull request。入口是 [`lintguard.py`](lintguard.py)，源码配置是 [`lintguard_config.py`](lintguard_config.py)。

## License

[MIT](LICENSE) © 2026 LeXiang-Peng
