# 行为、日志与边界

## 安装器会做什么

无参数运行 `lintGuard.exe` 会安装到 exe 所在目录：

1. 安装 git `pre-commit` 与 `prepare-commit-msg` hook；已有 hook 分别备份为 `*.lintguard.bak`，检查通过后继续调用。
2. 写入 Claude Code / Copilot CLI、Cursor、Codex 的写前 hook；保留已有配置。
3. 启动隐藏后台 `watch`，并创建最高权限的 SYSTEM 开机任务（`AtStartup`）。
4. 设置 ACL 与 Windows 高完整性标签保护核心文件。
5. 使用打包进 exe 的源码配置；使用阶段没有配置文件，不能修改或删除内置规则。

## 权限与路径

- 安装、`stop`、`watch` 需要管理员权限，会弹出 Windows UAC 由用户确认；取消 UAC 会中止。
- 若 Windows UAC 被设为“从不通知”（`ConsentPromptBehaviorAdmin=0`），lintGuard 拒绝静默提权，并提示到“更改用户账户控制设置”启用提示后重试。
- 安装路径不能是桌面目录本身、盘符根目录或 UNC 共享根目录；桌面下或磁盘下的子文件夹允许。
- 启动失败（如路径限制、UAC 取消）时，交互控制台会弹出 `lintGuard 无法启动` 提示，内容为完整失败原因。`check` 不弹此窗口。
- 已有监听时再次启动会被拒绝并弹出 `lintGuard 重复启动` 提示，不会杀掉旧监听；先以管理员身份运行 `lintGuard.exe stop`，再重新启动。

## 后台监听

- 以 SYSTEM 计划任务（`AtStartup`）开机启动，**未登录也监控**；不显示黑窗口或控制台。
- Windows 下使用目录变更通知（`FindFirstChangeNotificationW`）事件驱动，空闲时不遍历项目。
- 有活动用户会话时，违规会弹出标题为 `lintGuard` 的可关闭错误窗口，包含项目根、前几条 FAIL 摘要和错误日志路径；无用户会话时只写错误日志。
- 弹窗不阻塞监控主循环；同一批错误不会重复弹出，错误内容变化后会再次提示。
- 手动前台运行 `watch`（不带 `--hidden`）用于调试，违规信息输出到控制台。
- 测试/自动场景可用隐藏开关 `--no-notify` 关闭弹窗。

## 日志

| 内容 | 位置 |
|---|---|
| 后台运行日志 | `%LOCALAPPDATA%\lintGuard\logs\watch-<hash>.log` |
| 违规错误日志 | 项目根目录 `lintguard-errors-YYYY-MM-DD_HH-MM-SS-mmm.log`（本地时间，毫秒精度） |
| 监听状态 | 项目根目录 `.lintguard\`（`watch.pid` / `README.txt`） |

- 错误日志仅在 watch 发现违规时生成；文件名与正文时间戳均精确到毫秒。
- 正文包含项目路径、检查文件数、问题列表。
- `.log` 不在默认代码扩展名内，不参与 lint。

## 提交拦截

- `pre-commit` 与 `prepare-commit-msg` 都执行 `check --staged`，检查的是 git 暂存区内容。
- 普通 `git commit --no-verify` 会跳过 `pre-commit` / `commit-msg`，但仍执行 `prepare-commit-msg`，因此同样会被本地拦截。
- `check --staged` 用 git index 内容，工作区已改短但暂存区仍是超限版本时仍会拦截。

## 写前拦截（AI Agent hooks）

- 安装器写入 `.claude/settings.json`（Claude Code；Copilot CLI 也会读取）、`.cursor/hooks.json` 与 `.codex/hooks.json`，只追加 lintGuard 条目；卸载时移除这些条目，保留其他设置和 hook。
- `Write`、`Edit`、`MultiEdit`、`apply_patch` 执行前检查候选内容，违规时返回 deny；Agent 会收到 FAIL 摘要，文件不会落盘。规则与 `check` 相同，外部命令检查的是临时副本。
- 只覆盖对应文件写入工具；shell 命令、未接入 hook 的工具或关闭 hook 仍可绕过。Codex 首次使用需在 `/hooks` 中信任项目 hook；Copilot CLI 需信任项目目录。
- 适配器注册表见 `lintguard_adapters/`。未适配的 Agent 不写配置；检测到 Qoder CN、OpenCode、DeepSeek Harness 等已知未适配 Agent 时，安装器会提醒用户遵守代码硬规范、不要写入违规代码。`hook` 遇到未注册的 `--agent` 或未识别的载荷会退出码 0 放行并在 stderr 提醒遵守硬规范，不会崩溃或误拦截。新增适配器见 `docs/adapters.md`。
- 保存监听与 git hooks 保持不变，作为额外兜底。

## 停止与卸载

```text
lintGuard.exe stop
lintGuard.exe uninstall
```

- `stop`：停止当前 watch 与运行中的 SYSTEM 任务实例，删除 `watch.pid`；保留 hooks、ACL 与任务注册。下次开机任务仍会启动。无监听时也返回 0。
- `uninstall`：管理员彻底卸载，恢复 ACL、停止并删除开机任务、删除 `.lintguard` 状态，恢复旧的 `pre-commit` 与 `prepare-commit-msg` hook。
- 非管理员运行 `stop` 会请求 UAC；`check` 不需要管理员权限。

## 边界与限制

- **保存监听不阻止编辑器保存**：它是保存后的自动检查提示；VS Code 的 `onWillSaveTextDocument` API 也不能取消保存。
- **本地 hook 不是绝对安全边界**：修改 `core.hooksPath`、使用 `git commit-tree` 等 plumbing 命令、在未安装 lintGuard 的机器上提交，或走服务端/网页提交，仍可能绕过本地检查。最终门禁建议在 CI 中运行同样检查并启用分支保护。
- **扩展名保护是本地恢复**：依赖监控运行；原路径占用时不覆盖；停止/卸载监控后可改；inode 不可用或跨盘移动时无法恢复。
- **仅支持 Windows**：依赖 UAC、`icacls`、高完整性标签与计划任务。
- **提交拦截依赖 git**：非 git 项目只安装 watch，不安装 hooks。
- **exe 未签名**：SmartScreen 可能提示未知发布者；可自行从源码构建。
- **打包后不能改配置**：规则固化在 exe 内，修改必须改源码并重新打包。

## 故障排查

- **双击后窗口一闪而过**：启动失败会在交互控制台弹出 `lintGuard 无法启动`，按提示处理；旧版本窗口若标题变成“选择 …”，按 Enter/Esc 恢复后更新。
- **重复启动弹窗**：先管理员 `lintGuard.exe stop`，再重新运行 `lintGuard.exe`。
- **`git commit` 没有跑 hook**：确认 `.git\hooks\pre-commit` / `prepare-commit-msg` 存在且包含 `lintGuard`；worktree 使用实际 hooks 目录。
- **普通权限删不掉 lintGuard 文件**：这是 ACL 保护；请用管理员 `lintGuard.exe uninstall`。
- **watch 没有提示**：确认监听进程存在；可查看 `%LOCALAPPDATA%\lintGuard\logs\watch-<hash>.log` 或手动运行 `lintGuard.exe watch`。
- **外部命令报找不到**：确认命令在 PATH 中，或把 `command` 写成可执行文件完整路径。
