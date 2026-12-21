# LineGuard

**Agent 写得越快，工程边界越要硬。**

LineGuard 是为 AI Coding Agent 时代准备的 Windows 代码硬护栏：把“单文件不超过 1000 行”和基础规范变成可执行、可阻断提交的 lint 规则，防止 Agent 在高速迭代中把项目写成难以维护的泥球。

[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)](#)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Version: 1.0.0](https://img.shields.io/badge/version-1.0.0-blue)](#)
[![Single executable](https://img.shields.io/badge/single-exe-111111)](#quick-start)

## 为什么需要 LineGuard

AI Coding Agent 很会写代码，但也很容易制造工程问题：

- **文件越写越长**：不断往已有文件里追加逻辑，直到变成 2000 行、3000 行的“大泥球”。
- **局部正确、整体失控**：每次只改一点，但重复代码、TODO、冲突标记、格式噪声不断累积。
- **只靠提示词约束不住**：要求 Agent“保持代码整洁”是软约束，下一次生成就可能忘记。
- **问题留到 review 才暴露**：人类要花时间指出本可由工具直接拦住的问题。

**LineGuard 的思路：不要把规范寄托在 Agent 的自觉上，而是把规范变成它会立刻撞上的失败条件。**

- 保存时，`watch` 在后台立即检查并写入日志，Agent 和开发者都能看到。
- 提交时，`pre-commit` hook 检查暂存区；违规直接非零退出，提交被拦下。
- 1000 行是**硬上限**，配置不能调高，只能调低或按需增删规则。
- 人写代码和 Agent 写代码共用同一套规则：没有“Agent 例外”。

> 它不能替代 review，但能把最容易失控的机械问题挡在 review 之前。

**默认配置：每个代码文件不超过 1000 行。** 开箱即用，不需要先写规则；之后可以继续添加新约束：开关内置规则、添加逐行正则、接入外部 linter，或调整检查的扩展名与排除目录。

## 核心特性

- **一个文件就是安装器。** 不需要目标项目安装 Python，也不需要记命令。复制到项目根目录，以管理员身份运行即可。
- **保存时后台监控。** `watch` 以管理员权限在后台隐藏运行，不显示黑窗口；检查结果写入用户日志。停止、结束或卸载监控需要管理员权限。
- **提交时拦得住。** `pre-commit` hook 检查**暂存区**内容；文件超限或违反规则时直接以非零退出码阻止提交。
- **规则能扩展。** 内置规则可开关；支持逐行正则规则和任意外部命令，无需修改工具源码。
- **安装后不易误删。** 核心文件通过管理员 ACL 与 Windows 高完整性标签保护；普通权限不能删除或改写，管理员可以卸载。
- **默认值明确。** 1000 行是硬上限，不能通过配置调高；可以调低，或按需增删检查范围。

## Quick Start

1. 从仓库下载 [`dist/LineGuard.exe`](dist/LineGuard.exe)。
2. 把 `LineGuard.exe` 放到**目标项目根目录**（桌面下的子文件夹或磁盘下的子文件夹可以；桌面目录本身、磁盘根目录、UNC 共享根目录会被拒绝）。
3. **以管理员身份运行 `LineGuard.exe`**：右键选择“以管理员身份运行”，或双击后在 UAC 提示中点击“是”。安装完成后会打印摘要，无需再手动运行。

> 安装器需要管理员权限来写入配置、安装 hook、启动监听并设置 ACL/高完整性保护；取消 UAC 会报错退出。安装器控制台会显示安装摘要，`watch` 在后台隐藏运行。`check` 不需要管理员权限。`watch` 需要管理员权限：非管理员启动时会请求 UAC 并以管理员重新运行，取消 UAC 会报错退出。停止、结束或卸载监控进程需要管理员权限。

安装器会自动完成：

- 写入 `.lineguard.json` 默认配置（已有配置不覆盖）
- 安装 git `pre-commit` hook（已有 hook 会备份并继续调用）
- 启动保存监听并创建最高权限的 Windows 登录计划任务（登录后以管理员启动 watch）
- 设置 ACL 与高完整性保护

> 保存监听用于**提示**；提交前 hook 才是**硬拦截**。这是跨编辑器场景下最可靠的边界。

## Demo

```text
$ git commit -m "add feature"
LineGuard: 发现 1 个问题
FAIL src/app.py
  [max_lines] 实际 1001 行，上限 1000 行
结果: 失败
```

修复后：

```text
$ git commit -m "add feature"
LineGuard: 通过（检查 1 个文件）
[main 1a2b3c4] add feature
```

## 给 Agent 的使用方式

1. 安装后，Agent 修改或保存文件时查看 watch 日志（`%LOCALAPPDATA%\LineGuard\logs\watch-<hash>.log`）；也可以直接运行 `LineGuard.exe check` 获取即时反馈。
2. Agent 提交前由 `pre-commit` hook 强制验证；失败输出就是下一轮修复的指令。
3. 对 Agent 明确三条纪律：**不得绕过 hook、不得删除保护文件、不得调高 1000 行上限**。

核心规则写在工具里，不写在提示词里；Agent 可以换，规则不会换。

## 功能

| 能力 | 说明 |
|---|---|
| 1000 行硬上限 | 默认 1000 行通过，1001 行失败；配置不能调高超过 1000 |
| 内置规范 | git 冲突标记、行尾空白、文件末尾缺少换行（空文件除外） |
| 暂存区检查 | `check --staged` 使用 git index 内容，避免工作区已改短但暂存区仍超限 |
| 保存监听 | `watch` 需管理员权限；后台隐藏运行，轮询变更文件并写日志。停止/结束/卸载需管理员 |
| 提交拦截 | git pre-commit hook 在违规时返回非零退出码 |
| 规则扩展 | `rules` 开关、`regex_rules` 逐行正则、`external_commands` 外部命令 |
| 可复现安装 | 无参数 exe 自动安装；`--no-elevate`/`--no-acl` 等隐藏开关用于测试 |
| 管理员卸载 | `LineGuard.exe uninstall` 清理 hook、配置、监听、登录计划任务和 ACL |

## 配置

默认配置就是**每个代码文件不超过 1000 行**；之后可以添加新约束。配置文件为项目根目录的 `.lineguard.json`：1000 行不能调高，可以调低，并按需启用内置规则、正则规则或外部命令。

```json
{
  "max_lines": 1000,
  "include_extensions": [".py", ".js", ".ts", ".tsx", ".java", ".go", ".rs"],
  "exclude_dirs": [".git", ".lineguard", "node_modules", "vendor", "dist", "build"],
  "exclude_files": ["generated.py"],
  "rules": {
    "max_lines": true,
    "conflict_markers": true,
    "trailing_whitespace": true,
    "final_newline": true
  },
  "regex_rules": [],
  "external_commands": []
}
```

### 自定义正则规则

匹配即违规：

```json
{
  "regex_rules": [
    {
      "id": "no_todo",
      "pattern": "TODO",
      "message": "不允许留下 TODO",
      "extensions": [".py", ".js"]
    }
  ]
}
```

### 外部 linter

命令对本次检查到的文件运行；非零退出码即拦截，并显示其输出。命令不存在也会报错。

```json
{
  "external_commands": [
    {
      "id": "py_compile",
      "command": ["python", "-m", "py_compile"],
      "extensions": [".py"]
    },
    {
      "id": "eslint",
      "command": "npx eslint",
      "extensions": [".js", ".ts"]
    }
  ]
}
```

`--staged` 模式下，行数、内置规则和正则规则读取暂存区；外部命令仍对工作区路径执行。

## 命令行

```text
LineGuard.exe --help
LineGuard.exe --version
LineGuard.exe check
LineGuard.exe check --root D:\work\my-project
LineGuard.exe check --staged
LineGuard.exe check --files src\app.py
LineGuard.exe watch
LineGuard.exe uninstall
```

退出码：

- `0`：通过
- `1`：规则违规
- `2`：配置、用法、安装或环境错误

## 安装细节

- 无参数运行 = 安装到 exe 所在目录。
- 安装器需要以管理员身份运行（右键“以管理员身份运行”或双击后允许 UAC 提权）；取消 UAC 会报错退出。
- `watch` 需要管理员权限。非管理员运行 `watch` 时会请求 UAC 并以管理员重新启动；取消 UAC 会报错退出。`--once` 会等待提权后的进程并返回其退出码。
- 安装后与登录自启的 `watch` 使用 `--hidden`，在后台隐藏运行，不显示黑窗口。手动前台运行 `watch`（不带 `--hidden`）仍可在当前控制台调试。
- 停止、结束（`Stop-Process` / 结束进程）或卸载监控需要管理员权限。
- `check` 不需要管理员权限。
- 登录自启使用最高权限登录计划任务（`LineGuard-watch-<hash>`，当前用户、登录时、RunLevel Highest，Action 含 `watch --hidden`），不再使用普通权限启动快捷方式。
- 安装路径限制：桌面目录本身（含 OneDrive 重定向桌面）、盘符根目录、UNC 共享根目录会被拒绝；桌面下/磁盘下的子文件夹允许。
- 不是 git 仓库时，安装会跳过 hook 并提示，不会执行 `git init`。
- 已存在 `.lineguard.json` 时保留用户配置；非法 JSON 或非法正则返回退出码 2。
- 安装后核心文件（`LineGuard.exe`、`.lineguard.json`、git hook、`.lineguard\`）受管理员 ACL 与高完整性标签保护；普通权限不能删除或改写，管理员可以删除/卸载。
- 保存监听日志：`%LOCALAPPDATA%\LineGuard\logs\watch-<hash>.log`。

### 卸载

以管理员身份运行：

```text
LineGuard.exe uninstall
```

卸载会恢复 ACL、停止 watch、删除登录计划任务、旧启动快捷方式和 `.lineguard` 状态，并恢复旧的 pre-commit hook。若仍有残留，可按 README 中的 `icacls` 步骤重置后删除。

## 边界与限制

- **保存监听不能阻止编辑器保存。** 它是保存后的自动检查提示；真正硬拦截发生在 `git commit` 时。VS Code 的 `onWillSaveTextDocument` API 也不能取消保存。
- **仅支持 Windows。** 安装器依赖 Windows UAC、`icacls` 与高完整性标签。
- **提交拦截依赖 git。** 非 git 项目只安装配置和 watch，不安装 hook。
- **exe 未签名。** Windows SmartScreen 可能提示未知发布者；可自行从源码构建。
- **安装后修改配置需要管理员权限。** 核心文件受高完整性保护。

## 从源码开发

要求：Python 3、PyInstaller（构建 exe 时）。

```powershell
cd lineguard
python -m unittest tests.test_lineguard -v
powershell -File .\build.ps1
```

源码已拆成多个模块，便于遵守单文件 1000 行硬上限；`build.ps1` 仍用 PyInstaller 打成**一个** `LineGuard.exe`。入口是 `lineguard.py`，Windows/安装辅助在 `lineguard_win.py`。

构建产物：

- `dist\LineGuard.exe`
- 工作区根目录 `LineGuard.exe`（构建脚本会复制）

源码运行：

```powershell
python lineguard.py check --root <项目根>
python lineguard.py watch --root <项目根>
python lineguard.py watch --root <项目根> --hidden
```

`watch` 需要管理员权限；源码运行时若当前不是管理员，会请求 UAC。`--hidden` 用于后台隐藏运行。`check` 不需要管理员。源码运行时 `lineguard.py` 会导入同目录的 `lineguard_win.py`。

## 项目结构

```text
lineguard/
├─ lineguard.py                  # CLI 入口：lint、check/watch、安装与卸载编排
├─ lineguard_win.py              # Windows/安装辅助：路径校验、UAC、ACL、计划任务、后台 watch
├─ tests/test_lineguard.py       # 单元测试 + 临时 git 仓库端到端测试
├─ examples/lineguard.example.json
├─ build.ps1                     # PyInstaller 构建脚本（仍发布单个 exe）
├─ dist/LineGuard.exe            # 发布用可执行文件
├─ README.md
├─ LICENSE
└─ .gitignore
```

## 开发与测试

测试仍通过 `import lineguard` 调用 CLI 入口及其 re-export。当前测试覆盖 19 个用例，包括：

- 1000 行通过 / 1001 行失败、`max_lines` 硬上限
- 内置规则与开关、正则规则、外部命令
- 扩展名/排除目录、非法配置
- `--staged` 暂存区检查
- 临时 git 仓库的 hook 安装、提交阻断、旧 hook 保留
- 安装路径限制
- watch 手动与自动启动、后台 `--hidden`、PID 与日志（测试使用 `--no-elevate`，不弹 UAC）
- 登录计划任务名稳定可查，任务参数含 `--hidden`

## Contributing

欢迎提交 issue 或 pull request：请保持单个可执行文件安装体验，新增规则优先通过配置扩展，不要引入目标项目的运行时依赖。提交前请运行完整测试。

## License

[MIT](LICENSE) © 2026 LeXiang-Peng
