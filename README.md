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

- 保存时，`watch` 在后台立即检查并写入日志；隐藏模式下若存在活动用户会话会弹出可关闭的错误窗口，并在项目根目录写入精确到毫秒的错误日志。无用户会话时只写毫秒错误日志。
- 提交时，`pre-commit` 与 `prepare-commit-msg` hook 检查暂存区；违规直接非零退出，提交被拦下。普通 `git commit --no-verify` 仍会执行 `prepare-commit-msg`，因此也会被本地拦截。
- 1000 行是**硬上限**，源码配置不能调高，只能在打包前调低或按需增删规则。
- 人写代码和 Agent 写代码共用同一套规则：没有“Agent 例外”。

> 它不能替代 review，但能把最容易失控的机械问题挡在 review 之前。

**默认配置：每个代码文件不超过 1000 行。** 开箱即用。规则写在源码 `lineguard_config.py` 中，打包进 exe 后不能再改；要开关内置规则、添加逐行正则、接入外部 linter，或调整扩展名与排除目录，需改源码并重新打包。

## 核心特性

- **一个文件就是安装器。** 不需要目标项目安装 Python，也不需要记命令。复制到项目根目录，以管理员身份运行即可。
- **保存时后台监控。** `watch` 以 SYSTEM 系统级启动任务在开机后运行，未登录也监控；不显示黑窗口或控制台。Windows 下用目录变更事件驱动，空闲时不反复遍历项目。有活动用户会话时发现违规会弹出可关闭的错误窗口，监控不中断；无用户会话时只写项目根目录的 `lineguard-errors-YYYY-MM-DD_HH-MM-SS-mmm.log`（本地时间，精确到毫秒）。停止、结束或卸载监控需要管理员权限。
- **扩展名保护默认开启。** 监控中的代码文件不能随意改成其他扩展名；`watch` 按 inode 发现后会恢复原路径。确需修改时，须最高管理员同意：停止或卸载监控后再改，或改源码配置 `PROTECT_EXTENSION_RENAME` 并重新打包。
- **提交时拦得住。** `pre-commit` 与 `prepare-commit-msg` hook 检查**暂存区**内容；文件超限或违反规则时直接以非零退出码阻止提交。普通 `git commit --no-verify` 会跳过 `pre-commit`/`commit-msg`，但仍执行 `prepare-commit-msg`，因此同样会被拦下。
- **规则能扩展。** 内置规则可开关；支持逐行正则规则和任意外部命令。修改这些规则需要改 `lineguard_config.py` 并重新打包。
- **安装后不易误删。** 核心文件通过管理员 ACL 与 Windows 高完整性标签保护；普通权限不能删除或改写，管理员可以卸载。
- **默认值明确。** 1000 行是硬上限，源码配置不能调高；可以在打包前调低，或按需增删检查范围。

## Quick Start

1. 从仓库下载 [`dist/LineGuard.exe`](dist/LineGuard.exe)。
2. 把 `LineGuard.exe` 放到**目标项目根目录**（桌面下的子文件夹或磁盘下的子文件夹可以；桌面目录本身、磁盘根目录、UNC 共享根目录会被拒绝）。启动失败（如路径限制）时，交互控制台会弹出可关闭提示，告知完整失败原因。
3. **以管理员身份运行 `LineGuard.exe`**：右键选择“以管理员身份运行”，或双击后在 Windows UAC 提示中由你确认“是”。安装完成后会打印摘要，无需再手动运行。

> 安装、`stop` 与 `watch` 需要管理员权限，会弹出 Windows UAC 让用户确认；取消 UAC 会报错退出。安装器需要管理员权限来安装 hook、启动监听并设置 ACL/高完整性保护。安装器控制台会显示安装摘要，`watch` 在后台隐藏运行。`check` 不需要管理员权限。非管理员启动 `watch` 时会请求 UAC，待用户确认后再以管理员运行。若该目录已有保存监听在运行，再次双击或启动安装器/`watch` 会拒绝本次重复启动，并在交互控制台弹出可关闭提示：“重复启动已被拒绝，请先管理员 stop 再启动”。停止监听、结束进程或卸载需要管理员权限；非管理员运行 `stop` 时会请求 UAC 并等待用户确认。若 Windows UAC 被设为“从不通知”（`ConsentPromptBehaviorAdmin=0`），LineGuard 拒绝静默提权，并提示到“更改用户账户控制设置”启用提示后重试。启动失败（如路径限制、UAC 取消）时，交互控制台会弹出可关闭提示，内容为完整失败原因。

安装器会自动完成：

- 使用打包进 exe 的源码配置；使用阶段没有配置文件，不能修改或删除内置规则
- 安装 git `pre-commit` 与 `prepare-commit-msg` hook（已有 hook 会分别备份为 `*.lineguard.bak` 并在检查通过后继续调用）
- 启动保存监听并创建最高权限的 Windows 开机自启/系统级启动任务（AtStartup，SYSTEM；开机未登录也监控）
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

1. 安装后，Agent 修改或保存文件时查看 watch 日志（`%LOCALAPPDATA%\LineGuard\logs\watch-<hash>.log`）和项目根目录的 `lineguard-errors-YYYY-MM-DD_HH-MM-SS-mmm.log`（文件名与正文时间戳均精确到毫秒）；隐藏后台发现违规时，有活动用户会话还会弹出可关闭的错误窗口，无用户会话时只写毫秒错误日志。也可以直接运行 `LineGuard.exe check` 获取即时反馈。
2. Agent 提交前由 `pre-commit` 与 `prepare-commit-msg` hook 强制验证；失败输出就是下一轮修复的指令。普通 `--no-verify` 不能跳过本地检查。
3. 对 Agent 明确三条纪律：**不得绕过 hook、不得删除保护文件、不得调高 1000 行上限**。

核心规则写在工具里，不写在提示词里；Agent 可以换，规则不会换。

## 功能

| 能力 | 说明 |
|---|---|
| 1000 行硬上限 | 默认 1000 行通过，1001 行失败；源码配置不能调高超过 1000 |
| 内置规范 | git 冲突标记、行尾空白、文件末尾缺少换行（空文件除外） |
| 暂存区检查 | `check --staged` 使用 git index 内容，避免工作区已改短但暂存区仍超限 |
| 保存监听 | 开机自启/系统级启动任务（AtStartup，SYSTEM）；开机未登录也监控。后台隐藏运行，无窗口。Windows 下事件驱动监听保存，空闲不遍历项目；有活动用户会话时违规弹窗可关闭，并始终写入根目录毫秒错误日志。已有监听时拒绝再启动，交互启动会弹窗提示“重复启动已被拒绝，请先管理员 stop 再启动”。停止/结束/卸载需管理员 |
| 扩展名保护 | 默认开启。监控代码文件被改成不同扩展名时，按 inode 自动恢复原路径；原路径已被占用则不覆盖，只记录问题。同扩展名重命名允许。关闭需改 `PROTECT_EXTENSION_RENAME` 并重新打包 |
| 提交拦截 | git `pre-commit` 与 `prepare-commit-msg` hook 在违规时返回非零退出码；普通 `--no-verify` 仍会被后者拦截 |
| 规则扩展 | 打包前在 `lineguard_config.py` 中设置 `rules`、`regex_rules`、`external_commands` |
| 可复现安装 | 无参数 exe 自动安装；`--no-elevate`/`--no-acl` 等隐藏开关用于测试 |
| 停止监听 | `LineGuard.exe stop` 只停止当前 watch 与正在运行的开机任务实例，保留 hook、ACL、任务注册和配置；下次开机任务仍会启动 |
| 管理员卸载 | `LineGuard.exe uninstall` 清理 hook、监听、开机自启/系统级启动任务（AtStartup，SYSTEM）和 ACL |

## 源码配置（打包前）

默认配置就是**每个代码文件不超过 1000 行**。规则只来自源码模块 `lineguard_config.py` 中的 `CONFIG`。`check` 与 `watch` 都读取这份内置配置。

exe 打包后不能再改内部配置或规范。使用阶段没有配置文件，不能修改或删除内置规则。要改规则：编辑 `lineguard_config.py`，然后运行 `build.ps1` 重新打包 exe。

`max_lines` 仍不能超过 1000 硬上限，可以在打包前调低。

```python
PROTECT_EXTENSION_RENAME = True

CONFIG = {
    "max_lines": 1000,
    "include_extensions": [".py", ".js", ".ts", ".tsx", ".java", ".go", ".rs"],
    "include_dirs": [],
    "exclude_dirs": [".git", ".lineguard", "node_modules", "vendor", "dist", "build"],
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

### 扩展名保护

默认开启（`PROTECT_EXTENSION_RENAME = True`，对应 `CONFIG["protect_extension_rename"]`）。`watch` 快照保存监控代码文件的 `(st_dev, st_ino)`。目录变更事件到达后，若上一快照中的代码文件 inode 出现在同一项目内、扩展名不同的路径上（包括改成非代码扩展名），会把该文件 rename 回原路径，并写入 `extension_change` 问题到根目录毫秒错误日志，同时走现有可关闭通知。日志会写明 `old -> new`，以及“管理员可停止/卸载监控后修改”。

- **管理员同意方式：** 以管理员停止或卸载监控后再改扩展名；或把源码中的 `PROTECT_EXTENSION_RENAME` 设为 `False` 后重新打包。打包后的 exe 不能在运行时改这个开关。
- **原路径占用时不覆盖。** 若原路径已经存在，只记录问题，不覆盖现有文件。
- **同扩展名重命名允许。** 例如 `a.py` 改名为 `b.py` 不会被恢复。文件被删除（inode 已不存在）不会误判为改扩展名。
- **仅本地监控，不是绝对安全边界。** 保护依赖本机 `watch` 进程仍在运行；停止监控、换机器、或 inode 不可用时无法恢复。Windows 上若 `st_ino` 为 0，会回退到卷序列号与文件索引；跨盘移动通常会改变身份，因而不会按同一文件恢复。

### 包含与排除文件夹

`include_dirs` 与 `exclude_dirs` 都相对**项目根目录**，路径用 `/`，不要写绝对路径、盘符或 `..`。

- `include_dirs` 为空（默认 `[]`）时扫描整个项目；非空时只检查这些文件夹及其子目录。不存在的目录会跳过，嵌套路径会去重。
- `exclude_dirs` 可写目录名（任意层级生效，如 `node_modules`）或相对路径前缀（如 `src/generated`，排除该目录及子目录）。名称以 `.egg-info` 结尾的目录仍默认排除。
- **排除优先于包含**：即使某目录落在 `include_dirs` 内，只要命中 `exclude_dirs` 就不会检查。
- `include_extensions` 与 `exclude_files` 仍然生效。

只检查 `src` 与 `tests`，并排除生成代码：

```python
INCLUDE_DIRS = ["src", "tests"]
EXCLUDE_DIRS = [".git", "node_modules", "src/generated"]
CONFIG["include_dirs"] = list(INCLUDE_DIRS)
CONFIG["exclude_dirs"] = list(EXCLUDE_DIRS)
```

### 自定义正则规则

匹配即违规。把规则写进 `CONFIG["regex_rules"]` 后重新打包：

```python
"regex_rules": [
    {
        "id": "no_todo",
        "pattern": "TODO",
        "message": "不允许留下 TODO",
        "extensions": [".py", ".js"],
    }
]
```

### 外部 linter

命令对本次检查到的文件运行；非零退出码即拦截，并显示其输出。命令不存在也会报错。把命令写进 `CONFIG["external_commands"]` 后重新打包：

```python
"external_commands": [
    {
        "id": "py_compile",
        "command": ["python", "-m", "py_compile"],
        "extensions": [".py"],
    },
    {
        "id": "eslint",
        "command": "npx eslint",
        "extensions": [".js", ".ts"],
    },
]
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
LineGuard.exe stop
LineGuard.exe stop --root D:\work\my-project
LineGuard.exe uninstall
```

退出码：

- `0`：通过
- `1`：规则违规
- `2`：源码配置、用法、安装或环境错误

## 安装细节

- 无参数运行 = 安装到 exe 所在目录。
- 若检测到该目录已有保存监听在运行，安装器或再次启动的 `watch` 会拒绝本次重复启动，不会启动新监听，也不会自动关闭旧监听。交互控制台（含双击 `LineGuard.exe`）会弹出可关闭提示，说明重复启动已被拒绝，请先管理员 stop 再启动。请先以管理员身份运行 `LineGuard.exe stop --root "<项目根>"`（非管理员会请求 UAC，由用户在弹窗中确认），再重新运行安装器或 `watch`。测试管道或后台非交互启动只写 stderr，不弹窗。
- 安装器控制台已禁用 QuickEdit（选择模式），鼠标点击不会让安装暂停；旧版本若窗口标题变成“选择 …”，按 Enter/Esc 恢复后更新到当前版本。
- 安装器需要以管理员身份运行（右键“以管理员身份运行”或双击后在 UAC 提示中确认）；取消 UAC 会报错退出。
- `watch` 需要管理员权限。非管理员运行 `watch` 时会请求 UAC，待用户确认后再以管理员重新启动；取消 UAC 会报错退出。`--once` 会等待提权后的进程并返回其退出码。
- 若 Windows UAC 被设为“从不通知”，`ShellExecuteEx runas` 会按系统策略静默提升。LineGuard 检测到提示被关闭后拒绝静默提权，并提示启用 UAC 后再试。
- 安装后与开机自启/系统级启动任务（AtStartup，SYSTEM）的 `watch` 使用 `--hidden`，在后台隐藏运行，不显示黑窗口或任何控制台窗口。手动前台运行 `watch`（不带 `--hidden`）仍可在当前控制台调试，违规信息输出到控制台。
- 隐藏后台模式发现违规时，用独立线程提示：有活动用户会话时弹出标题为 `LineGuard` 的错误窗口，内容包括项目根目录、前几条 FAIL 摘要和错误日志路径；点击“确定”即可关闭。SYSTEM 在会话 0 运行时，弹窗发送到当前活动控制台会话。无用户会话时跳过弹窗，只写毫秒错误日志。弹窗不阻塞监控主循环，同一批错误不会重复弹出，错误内容变化后会再次提示。测试或自动场景可用隐藏开关 `--no-notify` 关闭弹窗。
- Windows 下 `watch` 使用目录变更通知等待文件新增、改名、大小或最后写入变化，只在真正变化后扫描并检查；空闲时不按间隔遍历项目。非 Windows 或系统 API 失败时回退为轮询。`--interval` 用于回退轮询和变更后的短暂合并等待。
- 停止监听请运行 `LineGuard.exe stop`。`stop` 只结束当前 watch 进程和正在运行的 SYSTEM 任务实例，删除 `watch.pid`，不卸载 hooks、ACL、任务注册或配置；下次开机任务仍会启动。彻底移除请用 `uninstall`。
- 停止、结束（`Stop-Process` / 结束进程）或卸载监控需要管理员权限。非管理员运行 `stop` 会请求 UAC，由用户在弹窗中确认。
- `check` 不需要管理员权限。
- 开机自启/系统级启动任务（AtStartup，SYSTEM）使用最高权限计划任务（`LineGuard-watch-<hash>`，Principal `NT AUTHORITY\SYSTEM`、LogonType ServiceAccount、RunLevel Highest，触发器 AtStartup，Action 含 `watch --hidden`），不再使用普通权限启动快捷方式。开机自启的含义是：**系统开机后即使尚未有用户登录也会启动 watch 并持续监控**。再次安装时会用 `-Force` 覆盖同名旧 AtLogOn 任务。
- 安装路径限制：桌面目录本身（含 OneDrive 重定向桌面）、盘符根目录、UNC 共享根目录会被拒绝；桌面下/磁盘下的子文件夹允许。启动失败（如上述路径限制）时，交互控制台会弹出标题为 `LineGuard 无法启动` 的可关闭提示，内容为完整失败原因；测试管道或后台非交互启动只写 stderr，不弹窗。`check` 不弹此窗口。重复启动仍使用标题 `LineGuard 重复启动`。
- 不是 git 仓库时，安装会跳过 hook 并提示，不会执行 `git init`。
- 安装使用打包进 exe 的源码配置。使用阶段没有配置文件，不能修改或删除内置规则。源码配置非法（例如非法正则）时返回退出码 2。
- 安装后核心文件（`LineGuard.exe`、`pre-commit` / `prepare-commit-msg` hook 及其 `.lineguard.bak` 备份、`.lineguard\`）受管理员 ACL 与高完整性标签保护；普通权限不能删除或改写，管理员可以删除/卸载。`.lineguard` 状态目录（`watch.pid` / `README.txt`）保持不变。
- 保存监听运行日志：`%LOCALAPPDATA%\LineGuard\logs\watch-<hash>.log`。
- 违规错误日志：仅在 watch 发现违规时，于**项目根目录**写入 `lineguard-errors-YYYY-MM-DD_HH-MM-SS-mmm.log`（本地时间，精确到毫秒；文件名不含冒号，Windows 合法）。每次违规用当前时间生成文件名；正文时间戳为 `YYYY-MM-DD HH:MM:SS.mmm`，并含问题列表和检查文件数。无违规时不创建该文件。它与上面的用户运行日志不是同一个文件。`.log` 不在默认代码扩展名内，不参与 lint。

### 停止监听

以管理员身份运行：

```text
LineGuard.exe stop
LineGuard.exe stop --root D:\work\my-project
```

非管理员运行 `stop` 时会请求 UAC，由用户在弹窗中确认。`stop` 只停止该目录的保存监听进程树，并结束正在运行的 SYSTEM 开机任务实例（保留任务注册），然后删除 `watch.pid`。它不会卸载 hooks、ACL、开机任务或配置。没有监听时也会提示并返回 0。停止后如需再次安装或启动监听，先 `stop` 再运行安装器或 `watch`。下次开机时，已保留的启动任务仍会拉起 watch。

### 卸载

以管理员身份运行：

```text
LineGuard.exe uninstall
```

卸载需要管理员权限。卸载会恢复 ACL、先停止再删除开机自启/系统级启动任务（AtStartup，SYSTEM）、停止 watch、删除旧启动快捷方式和 `.lineguard` 状态，并恢复旧的 `pre-commit` 与 `prepare-commit-msg` hook。`uninstall` 才是彻底卸载；`stop` 只停止监听。停止或结束监控同样需要管理员权限。若仍有残留，可按 README 中的 `icacls` 步骤重置后删除。

## 边界与限制

- **保存监听不能阻止编辑器保存。** 它是保存后的自动检查提示；真正硬拦截发生在 `git commit` 时。VS Code 的 `onWillSaveTextDocument` API 也不能取消保存。隐藏模式下的违规弹窗可以关闭，关闭后监控继续运行。
- **扩展名保护是保存后的本地恢复，不是绝对安全边界。** 监控运行期间会把代码文件从不同扩展名恢复回原路径；原路径占用时不覆盖。停止/卸载监控后即可修改。inode 不可用、跨盘移动或监控未运行时无法恢复。
- **开机自启/系统级启动任务（AtStartup，SYSTEM）在未登录时也会监控。** 系统开机后即以 SYSTEM 启动 watch。无活动用户会话时只写毫秒错误日志；有活动用户会话时才会弹窗。
- **仅支持 Windows。** 安装器依赖 Windows UAC、`icacls` 与高完整性标签。
- **提交拦截依赖 git。** 非 git 项目只安装 watch，不安装 hook。普通 `git commit --no-verify` 会跳过 `pre-commit` 与 `commit-msg`，但 **仍会执行 `prepare-commit-msg`**；该 hook 非零退出会中止提交，因此常规 `--no-verify` 不能绕过本地 lint。
- **本地 hook 不是绝对安全边界。** 修改 `core.hooksPath`、改用 plumbing 命令（如 `git commit-tree`）、在未安装 LineGuard 的机器上提交，或走服务端/网页提交，仍可能绕过本地检查。最终门禁建议使用 GitHub Actions 与分支保护，在合并前强制跑同样的检查。
- **exe 未签名。** Windows SmartScreen 可能提示未知发布者；可自行从源码构建。
- **打包后不能改配置。** 规则固化在 exe 内；修改需编辑 `lineguard_config.py` 并重新打包。

## 从源码开发

要求：Python 3、PyInstaller（构建 exe 时）。

```powershell
cd lineguard
python -m unittest tests.test_lineguard tests.test_extension_protect tests.test_manual_stop tests.test_uac_prompt tests.test_startup_error -v
powershell -File .\build.ps1
```

源码已拆成多个模块，便于遵守单文件 1000 行硬上限；`build.ps1` 仍用 PyInstaller 打成**一个** `LineGuard.exe`。入口是 `lineguard.py`，源码配置在 `lineguard_config.py`，扩展名保护在 `lineguard_protect.py`，Windows/安装辅助在 `lineguard_win.py`。修改规则后必须重新打包；已发布的 exe 使用阶段没有配置文件，不能改规则。

构建产物：

- `dist\LineGuard.exe`
- 工作区根目录 `LineGuard.exe`（构建脚本会复制）

源码运行：

```powershell
python lineguard.py check --root <项目根>
python lineguard.py watch --root <项目根>
python lineguard.py watch --root <项目根> --hidden
```

`watch` 需要管理员权限；源码运行时若当前不是管理员，会请求 UAC 并由用户确认。`--hidden` 用于后台隐藏运行。`--no-notify` 仅用于测试或自动场景，避免弹出违规窗口。`check` 不需要管理员。源码运行时 `lineguard.py` 会导入同目录的 `lineguard_config.py` 与 `lineguard_win.py`。

## 项目结构

```text
lineguard/
├─ lineguard.py                  # CLI 入口：lint、check/watch、安装与卸载编排
├─ lineguard_config.py           # 源码配置：打包前修改，运行时只读这份 CONFIG
├─ lineguard_protect.py          # watch 扩展名保护：inode 快照、改扩展名检测与恢复
├─ lineguard_win.py              # Windows/安装辅助：路径校验、UAC、ACL、计划任务、后台 watch
├─ lineguard_proc.py             # 检测同目录 watch 进程，匹配带/不带引号的 --root
├─ tests/test_lineguard.py       # 单元测试 + 临时 git 仓库端到端测试
├─ tests/test_manual_stop.py     # 已有监听时拒绝安装/启动，管理员 stop 后再启动
├─ tests/test_uac_prompt.py      # UAC 提示关闭时拒绝静默提权，不调用 ShellExecuteExW
├─ tests/test_startup_error.py   # 启动失败（路径限制等）交互弹窗告知原因
├─ tests/test_extension_protect.py  # 扩展名保护：inode 恢复、占用不覆盖、开关与 watch 日志
├─ examples/lineguard_config.example.py
├─ build.ps1                     # PyInstaller 构建脚本（仍发布单个 exe）
├─ dist/LineGuard.exe            # 发布用可执行文件
├─ README.md
├─ LICENSE
└─ .gitignore
```

## 开发与测试

测试仍通过 `import lineguard` 调用 CLI 入口及其 re-export。自定义规则通过 monkeypatch `lineguard.CONFIG` 或 `merge_config` 加进程内 `main` 验证。当前测试覆盖包括：

- 1000 行通过 / 1001 行失败、`max_lines` 硬上限、源码默认配置
- 无运行时配置入口；默认 `exclude_files` 为空
- 内置规则与开关、正则规则、外部命令
- 扩展名/排除目录、包含目录、排除优先、非法包含/排除路径、非法源码配置
- `--staged` 暂存区检查
- 临时 git 仓库的 hook 安装、提交阻断、旧 hook 保留
- `git commit --no-verify` 超限被阻止、正常提交成功、旧 `prepare-commit-msg` hook 保留，以及卸载后恢复两个 hook
- 安装路径限制
- watch 手动与自动启动、后台 `--hidden`、PID 与日志（测试使用 `--no-elevate`，不弹 UAC）
- 事件驱动 watch 仍能检测保存；违规时写入根目录毫秒错误日志（文件名与正文精确到毫秒），无违规不生成
- 隐藏模式违规通知去重、不阻塞主循环；`--no-notify` 关闭弹窗（测试不弹真实 MessageBox）
- 开机自启/系统级启动任务名稳定可查，任务参数含 AtStartup、SYSTEM、Highest 与 `--hidden`
- 会话 0 通知走活动控制台会话；无用户会话时跳过弹窗且不崩溃；会话大于 0 仍用 MessageBox
- UAC 提示被关闭时拒绝静默提权且不调用 `ShellExecuteExW`；提示可用时才请求 UAC（测试 mock，不弹真实窗口）
- 扩展名保护：真实临时文件 rename 后按 inode 恢复；同扩展名重命名允许；原路径占用不覆盖；`protect_extension_rename` 关闭不恢复；watch 集成写入毫秒错误日志（`--no-elevate --no-notify`）
- 已有监听时 install/`watch` 拒绝启动且旧进程仍存活，提示含“本次重复启动已被拒绝”；交互控制台会调用一次重复启动弹窗，非交互不弹窗；`stop --no-elevate` 后旧 watch 消失，再次 install 成功；`--once` 可与现有监听并存且不覆盖 `watch.pid`；`stop` 幂等
- 启动失败（如路径限制）时交互控制台弹出 `LineGuard 无法启动` 并含完整原因；非交互与 `check` 不弹；通用提权失败不重复弹窗；UAC 取消仍弹窗

## Contributing

欢迎提交 issue 或 pull request：请保持单个可执行文件安装体验，新增规则优先通过 `lineguard_config.py` 扩展并重新打包，不要引入目标项目的运行时依赖。提交前请运行完整测试。

## License

[MIT](LICENSE) © 2026 LeXiang-Peng
