<div align="center">

# lintGuard

**给 AI Coding Agent 加硬规范。**

把项目规则变成保存时可见、提交时必拦的硬规范。内置示例规则是单文件 1000 行硬上限；还可通过源码配置添加内置规则、正则规则、外部 linter。

[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)](#)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Version: 1.0.0](https://img.shields.io/badge/version-1.0.0-blue)](#)
[![Single executable](https://img.shields.io/badge/single-exe-111111)](#三分钟上手)
[![Tests: 57 passed](https://img.shields.io/badge/tests-57%20passed-brightgreen)](#开发)

</div>

lintGuard 是给 Windows 项目准备的 AI Coding Agent 硬规范工具。它把项目规则变成**保存时可见、提交时必拦**的失败条件，避免规范只停留在提示词里。

单个 `lintGuard.exe` 放到项目根目录即可安装，目标项目不需要 Python，也不需要写任何运行时配置文件。

> [!NOTE]
> **内置示例规则（默认）：每个代码文件不超过 1000 行。** 规则只存在于源码 [`lintguard_config.py`](lintguard_config.py)，打包进 exe 后不可改；使用阶段没有配置文件。还可通过源码配置开关内置规则、添加正则规则和外部 linter。

## 为什么需要 lintGuard

AI Coding Agent 很会写代码，但也很容易制造工程问题：

- **文件越写越长**：不断往已有文件追加逻辑，直到变成难以维护的大文件。
- **局部正确、整体失控**：每次只改一点，但冲突标记、格式噪声、TODO 和重复代码不断累积。
- **只靠提示词约束不住**：要求 Agent“保持代码整洁”是软约束，下一次生成就可能忘记。
- **问题留到 review 才暴露**：人类要花时间指出本可由工具直接拦住的问题。

**lintGuard 不把规范寄托在 Agent 的自觉上，而是把规范变成它立刻会撞上的失败条件：**

- **保存时**：后台 `watch` 检查并提示，写入项目根目录的毫秒错误日志。
- **提交时**：`pre-commit` 与 `prepare-commit-msg` hook 检查暂存区，违规直接阻止提交。
- **长期运行**：SYSTEM 开机任务在未登录时也会启动监控。
- **改扩展名**：监控中的代码文件被改成其他扩展名时，按 inode 自动恢复原路径。

## 核心能力

| 能力 | 说明 |
|---|---|
| **默认示例规则 1000 行** | 内置示例：1000 行通过，1001 行失败；可在源码配置中调低或关闭，并继续叠加其他规则 |
| **可扩展规则** | 源码配置可开关内置规则，并添加正则规则、外部 linter |
| **提交硬拦截** | `pre-commit` + `prepare-commit-msg` 双 hook；普通 `git commit --no-verify` 也会被拦下 |
| **后台保存监听** | 隐藏运行、无黑窗口；Windows 下目录变更事件驱动，空闲不遍历项目 |
| **开机自启** | SYSTEM `AtStartup` 系统级任务；开机未登录也监控，不依赖用户会话 |
| **违规通知** | 有活动用户会话时弹可关闭错误窗口；始终写入根目录毫秒错误日志 |
| **扩展名保护** | 按 inode 发现代码文件被改扩展名并恢复原路径；原路径占用时不覆盖 |
| **源码配置** | 规则在打包前写入 `lintguard_config.py`；exe 运行时不读任何配置文件 |
| **可重复安装** | 无参数运行 exe 即安装；已有监听时拒绝重复启动并弹窗提示先 `stop` |
| **安装保护** | ACL + Windows 高完整性标签保护核心文件；普通权限不能删除/改写 |

## 三分钟上手

1. 从 [`dist/lintGuard.exe`](dist/lintGuard.exe) 下载可执行文件。
2. 把 `lintGuard.exe` 放到**目标项目根目录**。
3. **以管理员身份运行**：右键选择“以管理员身份运行”，或双击后在 Windows UAC 弹窗中点击“是”。

安装完成后会打印摘要，无需再手动运行。安装器会自动完成：

- 安装 git `pre-commit` 与 `prepare-commit-msg` hook；已有 hook 备份为 `*.lintguard.bak`，检查通过后继续调用
- 启动隐藏后台监听，并创建最高权限的 SYSTEM 开机任务（`AtStartup`）
- 设置 ACL 与高完整性保护

> [!IMPORTANT]
> - **需要管理员权限**：安装、`stop`、`watch` 会弹出 Windows UAC，由你确认后才会继续；取消 UAC 会中止。若 Windows UAC 被设为“从不通知”，lintGuard 会拒绝静默提权并提示先启用 UAC 提示。
> - **路径限制**：桌面目录本身、盘符根目录、UNC 共享根目录会被拒绝；桌面下或磁盘下的子文件夹可以。启动失败时会弹出标题为 `lintGuard 无法启动` 的提示框说明原因。
> - **重复启动**：已有监听时再次运行 exe 会被拒绝并弹出 `lintGuard 重复启动` 提示，不会杀掉旧监听。先以管理员身份运行 `lintGuard.exe stop`，再重新启动。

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

保存时触发违规，项目根目录会生成：

```text
lintguard-errors-2026-12-21_20-12-30-987.log
```

## 工作方式

| 触发 | 行为 |
|---|---|
| 系统开机 | SYSTEM 计划任务（`AtStartup`）启动隐藏 `watch`，未登录也监控 |
| 保存文件 | 事件驱动 `watch` 检查变更文件，弹窗提示并写入毫秒错误日志 |
| `git commit` | `pre-commit` 检查暂存区；失败则中止提交 |
| `git commit --no-verify` | 跳过 `pre-commit` 但 `prepare-commit-msg` 仍检查并中止提交 |
| 修改代码扩展名 | 按 inode 识别并恢复原路径，写入 `extension_change` 日志 |
| 再次启动 exe | 检测到旧监听，拒绝并弹窗；需管理员 `stop` 后再启动 |
| `lintGuard.exe uninstall` | 恢复 ACL、停止监听、删除任务并恢复旧 hooks |

**保存监听用于提示，提交前 hook 才是硬拦截。** 这是跨编辑器场景下最可靠的边界。

## 常用命令

```text
lintGuard.exe --help
lintGuard.exe check
lintGuard.exe check --root D:\work\my-project
lintGuard.exe check --staged
lintGuard.exe check --files src\app.py
lintGuard.exe watch
lintGuard.exe stop
lintGuard.exe stop --root D:\work\my-project
lintGuard.exe uninstall
```

| 命令 | 用途 |
|---|---|
| `check` | 检查项目或指定文件；`--staged` 读取 git 暂存区内容 |
| `watch` | 前台监听调试；安装后的后台监听由系统任务/安装器启动 |
| `stop` | 管理员停止当前监听与运行中的 SYSTEM 任务实例；保留 hooks、ACL、任务注册；下次开机仍会启动 |
| `uninstall` | 管理员彻底卸载：停止监听、删除任务、恢复 hooks 与 ACL |
| `--help` / `--version` | 查看帮助 / 版本 |

退出码：`0` 通过，`1` 规则违规，`2` 配置、用法、安装或环境错误。

## 源码配置（仅打包前）

规则**只来自** [`lintguard_config.py`](lintguard_config.py) 中的 `CONFIG`。打包后的 exe 不再读取任何配置文件。要调整规则：编辑源码 → 运行 `build.ps1` → 重新分发 exe。

```python
PROTECT_EXTENSION_RENAME = True

CONFIG = {
    "max_lines": 1000,
    "include_extensions": [".py", ".js", ".ts", ".tsx", ".java", ".go", ".rs"],
    "include_dirs": [],
    "exclude_dirs": [".git", ".lintguard", "node_modules", "vendor", "dist", "build"],
    "exclude_files": [],
    "protect_extension_rename": True,
    "rules": {
        "max_lines": True,
        "conflict_markers": True,
        "trailing_whitespace": True,
        "final_newline": True,
    },
    "regex_rules": [],
    "external_commands": [],
}
```

- `max_lines`：默认示例规则 1000 行，可在打包前调低或通过 `rules.max_lines` 关闭。
- `include_dirs`：空列表扫描全项目；非空时只扫描这些相对项目根目录的文件夹及其子目录。
- `exclude_dirs`：支持目录名（任意层级）或相对路径前缀（如 `src/generated`）；**排除优先于包含**。
- `regex_rules`：逐行正则，匹配即违规；支持 `extensions` 过滤。
- `external_commands`：外部 linter 命令；非零退出即拦截，命令不存在也报错。
- `protect_extension_rename`：扩展名保护开关，默认开启。

完整示例见 [`examples/lintguard_config.example.py`](examples/lintguard_config.example.py)。

### 自定义规则示例

```python
"regex_rules": [
    {
        "id": "no_todo",
        "pattern": "TODO",
        "message": "不允许留下 TODO",
        "extensions": [".py", ".js"],
    }
],
"external_commands": [
    {
        "id": "py_compile",
        "command": ["python", "-m", "py_compile"],
        "extensions": [".py"],
    }
],
```

修改源码配置后重新打包：

```powershell
powershell -File .\build.ps1
```

## 文件与日志

| 内容 | 位置 |
|---|---|
| 源码配置（仅源码阶段） | [`lintguard_config.py`](lintguard_config.py) |
| 后台运行日志 | `%LOCALAPPDATA%\lintGuard\logs\watch-<hash>.log` |
| 违规错误日志 | 项目根目录 `lintguard-errors-YYYY-MM-DD_HH-MM-SS-mmm.log`（毫秒精度） |
| 监听状态 | 项目根目录 `.lintguard\`（`watch.pid` / `README.txt`） |

- 错误日志仅在发现违规时生成，正文包含毫秒时间戳、项目路径、检查文件数、问题列表。
- 同一批错误不会重复弹窗；错误内容变化后会再次提示；关闭弹窗不影响监控。
- 无用户登录时只写错误日志；有活动用户会话时才会弹窗。

## 边界与限制

> [!WARNING]
> **本地 hook 不是绝对安全边界。** 修改 `core.hooksPath`、使用 `git commit-tree` 等 plumbing 命令、在未安装 lintGuard 的机器上提交，或走服务端/网页提交，仍可能绕过本地检查。最终门禁建议在 CI 中运行同样的检查并启用分支保护。

- **保存监听不阻止编辑器保存**：它是保存后的自动检查提示；VS Code 的 `onWillSaveTextDocument` API 也不能取消保存。
- **扩展名保护是保存后的本地恢复**：依赖监控运行；原路径被占用不覆盖；停止/卸载监控后可改；inode 不可用或跨盘移动时无法恢复。
- **开机自启是 SYSTEM AtStartup**：系统开机后即使尚未登录也会启动 watch；无活动用户会话时只写日志。
- **仅支持 Windows**：依赖 UAC、`icacls`、高完整性标签与计划任务。
- **提交拦截依赖 git**：非 git 项目只安装 watch，不安装 hooks。
- **exe 未签名**：SmartScreen 可能提示未知发布者；可自行从源码构建。
- **打包后不能改配置**：规则固化在 exe 内，修改必须改源码并重新打包。

## 开发

要求：Python 3、PyInstaller（构建 exe 时）。

```powershell
python -m unittest discover -s tests -v
powershell -File .\build.ps1
```

构建产物：

- `dist\lintGuard.exe`
- 工作区根目录 `lintGuard.exe`

源码运行：

```powershell
python lintguard.py check --root <项目根>
python lintguard.py watch --root <项目根> --hidden
```

项目结构：

```text
lintguard.py                  # CLI 入口：lint、check/watch、安装/停止/卸载
lintguard_config.py           # 源码配置：打包前修改，运行时只读 CONFIG
lintguard_protect.py          # 扩展名保护：inode 快照与恢复
lintguard_win.py              # UAC、ACL、计划任务、隐藏 watch、通知
lintguard_proc.py             # 同目录 watch 进程检测与命令行匹配
tests/                        # 57 项测试：规则、hook、watch、UAC、路径、扩展名
examples/lintguard_config.example.py
build.ps1
dist/lintGuard.exe
LICENSE
README.md
```

测试覆盖：默认示例规则 1000/1001 边界、内置/正则/外部规则、`--staged`、双 hook 与 `--no-verify` 拦截、后台事件驱动监听、毫秒错误日志、扩展名保护、SYSTEM 开机任务、UAC 与启动失败提示、重复启动拒绝等。

## Contributing

欢迎提交 issue 或 pull request。请保持**单个可执行文件安装**体验，新增规则优先通过 `lintguard_config.py` 扩展并重新打包，不要引入目标项目的运行时依赖。提交前请运行完整测试。

## License

[MIT](LICENSE) © 2026 LeXiang-Peng
