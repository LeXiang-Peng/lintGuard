# LineGuard

**A Windows-first line-limit linter with a 1000-line hard cap, save-time feedback, and a commit-time hard gate.**

[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)](#)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Version: 1.0.0](https://img.shields.io/badge/version-1.0.0-blue)](#)
[![Single executable](https://img.shields.io/badge/single-exe-111111)](#quick-start)

LineGuard 是一个给代码文件设置 **1000 行硬上限** 的 lint 工具。把单个 `LineGuard.exe` 放进项目根目录，双击即可完成安装：保存时自动检查并提示，提交前由 git hook 硬拦截；同时支持内置规则、正则规则和外部 linter 命令扩展。

> 适合希望用最低配置成本，把“文件不要无限膨胀”和基础规范变成团队硬约束的项目。

## 为什么是 LineGuard

- **一个文件就是安装器。** 不需要目标项目安装 Python，也不需要记命令。复制到项目根目录，双击运行即可。
- **保存时看得见。** `watch` 会监听文件变化，在独立控制台输出问题，并写入用户日志，编辑器外也能看到结果。
- **提交时拦得住。** `pre-commit` hook 检查**暂存区**内容；文件超限或违反规则时直接以非零退出码阻止提交。
- **规则能扩展。** 内置规则可开关；支持逐行正则规则和任意外部命令，无需修改工具源码。
- **安装后不易误删。** 核心文件通过管理员 ACL 与 Windows 高完整性标签保护；普通权限不能删除或改写，管理员可以卸载。
- **默认值明确。** 1000 行是硬上限，不能通过配置调高；可以调低，或按需增删检查范围。

## Quick Start

1. 从仓库下载 [`dist/LineGuard.exe`](dist/LineGuard.exe)。
2. 把 `LineGuard.exe` 放到**目标项目根目录**（桌面下的子文件夹或磁盘下的子文件夹可以；桌面目录本身、磁盘根目录、UNC 共享根目录会被拒绝）。
3. **双击运行**，在 UAC 提示中允许管理员权限。安装完成后会打印摘要，无需再手动运行。

安装器会自动完成：

- 写入 `.lineguard.json` 默认配置（已有配置不覆盖）
- 安装 git `pre-commit` hook（已有 hook 会备份并继续调用）
- 启动保存监听并创建 Windows 启动快捷方式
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

## 功能

| 能力 | 说明 |
|---|---|
| 1000 行硬上限 | 默认 1000 行通过，1001 行失败；配置不能调高超过 1000 |
| 内置规范 | git 冲突标记、行尾空白、文件末尾缺少换行（空文件除外） |
| 暂存区检查 | `check --staged` 使用 git index 内容，避免工作区已改短但暂存区仍超限 |
| 保存监听 | `watch` 轮询变更文件并输出问题，同时写日志 |
| 提交拦截 | git pre-commit hook 在违规时返回非零退出码 |
| 规则扩展 | `rules` 开关、`regex_rules` 逐行正则、`external_commands` 外部命令 |
| 可复现安装 | 无参数 exe 自动安装；`--no-elevate`/`--no-acl` 等隐藏开关用于测试 |
| 管理员卸载 | `LineGuard.exe uninstall` 清理 hook、配置、监听和 ACL |

## 配置

配置文件为项目根目录的 `.lineguard.json`。默认 1000 行，不能调高；可以调低。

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

卸载会恢复 ACL、停止 watch、删除启动快捷方式和 `.lineguard` 状态，并恢复旧的 pre-commit hook。若仍有残留，可按 README 中的 `icacls` 步骤重置后删除。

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

构建产物：

- `dist\LineGuard.exe`
- 工作区根目录 `LineGuard.exe`（构建脚本会复制）

源码运行：

```powershell
python lineguard.py check --root <项目根>
python lineguard.py watch --root <项目根>
```

## 项目结构

```text
lineguard/
├─ lineguard.py                  # 单文件工具与安装器
├─ tests/test_lineguard.py       # 单元测试 + 临时 git 仓库端到端测试
├─ examples/lineguard.example.json
├─ build.ps1                     # PyInstaller 构建脚本
├─ dist/LineGuard.exe            # 发布用可执行文件
├─ README.md
├─ LICENSE
└─ .gitignore
```

## 开发与测试

当前测试覆盖 17 个用例，包括：

- 1000 行通过 / 1001 行失败、`max_lines` 硬上限
- 内置规则与开关、正则规则、外部命令
- 扩展名/排除目录、非法配置
- `--staged` 暂存区检查
- 临时 git 仓库的 hook 安装、提交阻断、旧 hook 保留
- 安装路径限制
- watch 手动与自动启动、日志

## Contributing

欢迎提交 issue 或 pull request：请保持单个可执行文件安装体验，新增规则优先通过配置扩展，不要引入目标项目的运行时依赖。提交前请运行完整测试。

## License

[MIT](LICENSE) © 2026 LeXiang-Peng
