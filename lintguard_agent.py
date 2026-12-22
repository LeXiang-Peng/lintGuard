# -*- coding: utf-8 -*-
"""AI Coding Agent 写前拦截核心；各 Agent 的安装与协议见 lintguard_adapters/。"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile

from lintguard_adapters import get_adapter, get_adapters, unadapted_notices
from lintguard_adapters.base import AdapterContext
from lintguard_win import self_argv

STATE_FILE = os.path.join(".lintguard", "agent_hooks.json")
MAX_SHOWN_ISSUES = 8


class HookInputError(Exception):
    pass


def _first(mapping, *keys):
    for key in keys:
        value = mapping.get(key)
        if value is not None:
            return value
    return None


def _load_json(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def hook_expr(root, agent=None):
    """PowerShell 表达式；Codex 在 Windows 上会自行用 powershell -Command 包裹。"""
    argv = self_argv() + ["hook", "--root", os.path.abspath(root)]
    if agent:
        argv.extend(["--agent", agent])
    return "& " + " ".join(_ps_quote(a) for a in argv)


def hook_command(root, agent=None):
    """供各 Agent 执行的 shell 命令；EncodedCommand 避免 bash/cmd/PowerShell 引号差异。"""
    base_expr = hook_expr(root, agent)
    for pad in range(64):
        expr = (" " * pad) + base_expr
        encoded = base64.b64encode(expr.encode("utf-16-le")).decode("ascii")
        # Cursor 的 JSONC 解析器会删掉字符串里的 //；前导空格可改变编码对齐而不影响语义。
        if "//" not in encoded:
            break
    return ('powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass '
            '-EncodedCommand %s' % encoded)


def _state_path(root):
    return os.path.join(os.path.abspath(root), STATE_FILE)


def _load_state(root):
    try:
        state = _load_json(_state_path(root))
    except (OSError, ValueError):
        return {"commands": {}, "created": []}
    if not isinstance(state, dict):
        return {"commands": {}, "created": []}
    commands = state.get("commands")
    created = state.get("created")
    return {
        "commands": dict(commands) if isinstance(commands, dict) else {},
        "created": [p for p in created if isinstance(p, str)] if isinstance(created, list) else [],
    }


def _save_state(root, state):
    path = _state_path(root)
    try:
        _write_json(path, state)
    except OSError:
        pass


def _print_unadapted_notices(root):
    try:
        notices = unadapted_notices(root)
    except Exception:
        return
    for item in notices:
        print("提示: 检测到 %s，但还没有已注册的写前适配器；无法在写入前自动拦截。" % item["name"])
        print("      请遵守项目的代码硬规范，不要写入违规代码；保存监听与 git hook 仍会兜底。")
        print("      适配器接入见 docs/adapters.md。")


def install_agent_hooks(root):
    """按注册表调用各 Agent 适配器，保留配置中其他人的内容。"""
    root = os.path.abspath(root)
    state = _load_state(root)
    known = set(str(v) for v in state["commands"].values())
    created = set(state["created"])
    command = hook_command(root)
    installed, commands, skipped = [], {}, []
    for adapter in get_adapters():
        ctx = AdapterContext(root, command, hook_command(root, adapter.id), known, created)
        try:
            adapter.install(ctx)
        except Exception as exc:
            skipped.append("%s (%s)" % (adapter.id, exc))
            print("警告: 已跳过 %s 写前 hook: %s" % (adapter.id, exc))
            continue
        created |= ctx.created
        commands[adapter.id] = command
        installed.append(adapter.id)
    _save_state(root, {"commands": commands, "created": sorted(created)})
    _print_unadapted_notices(root)
    return installed, skipped


def uninstall_agent_hooks(root):
    """调用所有已注册适配器，只移除它们自己写入的 hook 条目。"""
    root = os.path.abspath(root)
    state = _load_state(root)
    known = set(str(v) for v in state["commands"].values())
    created = set(state["created"])
    for adapter in get_adapters():
        ctx = AdapterContext(root, "", "", known, created)
        try:
            adapter.uninstall(ctx)
        except Exception:
            continue
    try:
        os.remove(_state_path(root))
    except OSError:
        pass


def _text_of_file(path):
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8", "replace")


def _tool_kind(name):
    n = name.strip().lower().replace("-", "_").replace(" ", "_")
    if n in {"write", "write_file", "writefile", "write_to_file", "create", "create_file"}:
        return "write"
    if n in {"edit", "edit_file", "editfile", "multiedit", "multi_edit", "str_replace",
             "str_replace_editor", "replace_in_file", "edit_file_v2"}:
        return "edit"
    if n == "apply_patch" or n.endswith("_apply_patch"):
        return "patch"
    return None


def _abs_path(root, cwd, raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    path = os.path.expandvars(os.path.expanduser(raw.strip()))
    if not os.path.isabs(path):
        path = os.path.join(cwd or root, path)
    return os.path.abspath(path)


def _relative_to_root(root, full):
    if not full:
        return None
    root_n = os.path.normcase(os.path.abspath(root))
    full_n = os.path.normcase(os.path.abspath(full))
    try:
        if os.path.commonpath([root_n, full_n]) != root_n or root_n == full_n:
            return None
    except ValueError:
        return None
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    if rel == "." or rel.startswith("../") or rel == "..":
        return None
    return rel


def _apply_edit_ops(text, ops):
    for item in ops:
        if not isinstance(item, dict):
            raise HookInputError("编辑指令格式无法识别")
        old = _first(item, "old_string", "oldString", "old_str", "oldText", "search")
        new = _first(item, "new_string", "newString", "new_str", "newText", "replace")
        if not isinstance(old, str) or not isinstance(new, str):
            raise HookInputError("编辑指令缺少 old_string / new_string")
        count = text.count(old)
        if count == 0:
            return None
        if item.get("replace_all"):
            text = text.replace(old, new)
        elif count == 1:
            text = text.replace(old, new, 1)
        else:
            return None
    return text


def _write_change(args, root, cwd):
    path = _first(args, "file_path", "filePath", "path", "target_file", "filename")
    content = _first(args, "content", "contents", "text", "file_text", "fileText", "new_content")
    if not isinstance(content, str):
        raise HookInputError("Write 工具缺少要写入的文本")
    full = _abs_path(root, cwd, path)
    if not full:
        raise HookInputError("Write 工具缺少文件路径")
    return [(full, content)]


def _edit_change(args, root, cwd):
    path = _first(args, "file_path", "filePath", "path", "target_file", "filename")
    full = _abs_path(root, cwd, path)
    if not full:
        raise HookInputError("Edit 工具缺少文件路径")
    current = _text_of_file(full)
    if current is None:
        return [(full, None)]
    edits = args.get("edits")
    ops = edits if isinstance(edits, list) else [args]
    proposed = _apply_edit_ops(current, ops)
    if proposed is None:
        # 实际工具通常会因找不到/命中多处而自行失败，这里不需要再拦截。
        return []
    return [(full, proposed)]


def _is_patch_header(line):
    return (line.startswith("*** Add File: ") or line.startswith("*** Update File: ")
            or line.startswith("*** Delete File: ") or line.strip() == "*** End Patch")


def _apply_hunks(text, hunks):
    current = text.splitlines()
    cursor = 0
    for hunk in hunks:
        old, new = [], []
        for line in hunk:
            if line.startswith("+"):
                new.append(line[1:])
            elif line.startswith("-"):
                old.append(line[1:])
            elif line.startswith(" "):
                old.append(line[1:])
                new.append(line[1:])
            elif line == "":
                old.append("")
                new.append("")
            else:
                raise HookInputError("无法解析 apply_patch 的修改行")
        if not old:
            raise HookInputError("apply_patch 的修改块缺少上下文")
        start = -1
        for pos in range(cursor, len(current) - len(old) + 1):
            if current[pos:pos + len(old)] == old:
                start = pos
                break
        if start < 0:
            for pos in range(0, cursor):
                if current[pos:pos + len(old)] == old:
                    start = pos
                    break
        if start < 0:
            raise HookInputError("apply_patch 的上下文与当前文件不匹配")
        current[start:start + len(old)] = new
        cursor = start + len(new)
    return "\n".join(current) + ("\n" if text.endswith("\n") else "")


def _patch_changes(args, root, cwd):
    raw = args if isinstance(args, str) else _first(args, "command", "input", "patch", "content")
    if not isinstance(raw, str) or not raw.strip():
        raise HookInputError("apply_patch 缺少补丁内容")
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    if lines and lines[0].strip() == "*** Begin Patch":
        i = 1
    pending = {}
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.strip() == "*** End Patch":
            break
        if not line.startswith("*** "):
            raise HookInputError("apply_patch 格式无法识别")
        if line.startswith("*** Add File: "):
            full = _abs_path(root, cwd, line[len("*** Add File: "):])
            i += 1
            content = []
            while i < len(lines) and not _is_patch_header(lines[i]):
                text = lines[i]
                content.append(text[1:] if text.startswith("+") else text)
                i += 1
            pending[full] = "\n".join(content)
        elif line.startswith("*** Delete File: "):
            full = _abs_path(root, cwd, line[len("*** Delete File: "):])
            pending[full] = None
            i += 1
        elif line.startswith("*** Update File: "):
            full = _abs_path(root, cwd, line[len("*** Update File: "):])
            i += 1
            new_full = full
            if i < len(lines) and lines[i].startswith("*** Move to: "):
                new_full = _abs_path(root, cwd, lines[i][len("*** Move to: "):])
                i += 1
            hunks, cur = [], []
            while i < len(lines) and not _is_patch_header(lines[i]):
                item = lines[i]
                if item.startswith("@@"):
                    if cur:
                        hunks.append(cur)
                    cur = []
                elif item.startswith("*** End of File"):
                    pass
                else:
                    cur.append(item)
                i += 1
            if cur:
                hunks.append(cur)
            base = pending.get(full, _text_of_file(full)) if full in pending else _text_of_file(full)
            if base is None:
                raise HookInputError("apply_patch 要修改的文件不存在或无法读取")
            updated = _apply_hunks(base, hunks)
            if new_full != full:
                pending.pop(full, None)
            pending[new_full] = updated
        elif line.startswith("*** "):
            raise HookInputError("apply_patch 包含未知的段落")
        else:
            i += 1
    return [(path, text) for path, text in pending.items() if path is not None and text is not None]


def _proposals(kind, args, root, cwd):
    if kind == "write":
        return _write_change(args, root, cwd)
    if kind == "edit":
        return _edit_change(args, root, cwd)
    if kind == "patch":
        return _patch_changes(args, root, cwd)
    return []


def check_proposed(root, cfg, rel, text):
    """对“尚未落盘”的候选文本运行内置/正则/外部命令规则。"""
    import lintguard as lg
    if not lg.is_code_file(rel, cfg):
        return []
    if lg.match_exclude_file(rel, cfg) or not lg.file_in_scan_scope(rel, cfg):
        return []
    if "\x00" in text[:8192]:
        return []
    issues = lg.check_text(rel, text, cfg)
    if not cfg.get("external_commands"):
        return issues
    with tempfile.TemporaryDirectory(prefix="lintguard-hook-") as tmp:
        shadow = os.path.join(tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(shadow), exist_ok=True)
        with open(shadow, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        ext_issues, _env_error = lg.run_external(
            root, cfg, [rel], path_map={rel: shadow})
        for issue in ext_issues:
            issue.message = issue.message.replace(shadow, rel).replace(
                shadow.replace("\\", "/"), rel)
        issues.extend(ext_issues)
    return issues


def format_block_message(issues):
    grouped = {}
    for issue in issues:
        grouped.setdefault(getattr(issue, "path", "."), []).append(issue)
    lines = ["lintGuard 已阻止本次写入：预计违反 %d 条规则，文件未写入。" % len(issues)]
    shown = 0
    for path, items in grouped.items():
        if shown >= MAX_SHOWN_ISSUES:
            break
        lines.append("FAIL %s" % path)
        for issue in items:
            if shown >= MAX_SHOWN_ISSUES:
                break
            lines.append(issue.format())
            shown += 1
    if len(issues) > shown:
        lines.append("… 另有 %d 条问题。" % (len(issues) - shown))
    lines.append("请修改内容后重新发起写入。")
    return "\n".join(lines)


def _no_adapter_response(payload, hint):
    suffix = ("（--agent %s）" % hint) if hint else ""
    message = ("lintGuard: 未找到适用于本次调用的写前适配器%s；无法在写入前自动检查，本次工具调用已放行。"
               "请仍遵守项目的代码硬规范，不要写入违规代码；保存监听与 git commit 仍会检查。"
               "适配器接入见 docs/adapters.md。" % suffix)
    cursor_like = (payload.get("hook_event_name") == "preToolUse" or "cursor_version" in payload
                   or os.environ.get("CURSOR_PROJECT_DIR") or os.environ.get("CURSOR_VERSION"))
    allowed = json.dumps({"permission": "allow"}, ensure_ascii=True) if cursor_like else ""
    return 0, allowed, message


def resolve_adapter(payload, hint=None):
    """按载荷特征或 --agent 找到一个已注册的适配器；找不到时返回 None。"""
    env = os.environ
    if env.get("COPILOT_PROJECT_DIR") or env.get("COPILOT_HOOK_DIR"):
        return get_adapter("claude")
    if hint:
        return get_adapter(hint)
    if (payload.get("hook_event_name") == "preToolUse" or "cursor_version" in payload
            or env.get("CURSOR_PROJECT_DIR") or env.get("CURSOR_VERSION")):
        return get_adapter("cursor")
    for adapter in get_adapters():
        if adapter.claims(payload, env):
            return adapter
    return None


def _hook_root(payload, root):
    if not root:
        root = _first(payload, "cwd", "workspaceRoot", "workspace_root")
        if not root:
            roots = _first(payload, "workspace_roots", "workspaceRoots")
            root = roots[0] if isinstance(roots, list) and roots else os.getcwd()
    return os.path.abspath(root)


def handle_hook(raw, root=None, agent_hint=None):
    """处理一条 PreToolUse JSON，返回 (returncode, stdout, stderr)。"""
    try:
        payload = json.loads((raw or "").lstrip("\ufeff"))
    except ValueError:
        return 2, "", "lintGuard hook: 输入不是合法 JSON，已阻止本次工具调用。"
    if not isinstance(payload, dict):
        return 2, "", "lintGuard hook: 输入格式无法识别，已阻止本次工具调用。"
    adapter = resolve_adapter(payload, agent_hint)
    if adapter is None:
        return _no_adapter_response(payload, agent_hint)
    root = _hook_root(payload, root)
    if not os.path.isdir(root):
        return adapter.deny(payload, "lintGuard hook: 项目根目录不存在: %s" % root)
    try:
        import lintguard as lg
        cfg = lg.load_config(root)
        normalized = adapter.normalize(payload)
        if normalized is None:
            return adapter.allow(payload)
        name, args = normalized
        kind = _tool_kind(name)
        if kind is None:
            return adapter.allow(payload)
        cwd = _first(payload, "cwd") or root
        proposals = _proposals(kind, args, root, cwd)
        issues = []
        for full, text in proposals:
            rel = _relative_to_root(root, full)
            if rel is None or text is None:
                continue
            issues.extend(check_proposed(root, cfg, rel, text))
        if not issues:
            return adapter.allow(payload)
        return adapter.deny(payload, format_block_message(issues))
    except HookInputError as exc:
        return adapter.deny(payload, "lintGuard 无法确认本次写入是否合规，已阻止：%s" % exc)
    except Exception as exc:  # fail closed: never let a broken guard silently allow writes
        return adapter.deny(payload, "lintGuard 写前检查出错，已阻止：%s" % exc)


def cmd_hook(root=None, agent=None, raw=None, out=None, err=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    if raw is None:
        try:
            raw = sys.stdin.read()
        except Exception as exc:
            err.write("lintGuard hook: 无法读取输入: %s\n" % exc)
            return 2
    code, stdout_text, stderr_text = handle_hook(raw, root=root, agent_hint=agent)
    if stdout_text:
        out.write(stdout_text + "\n")
        out.flush()
    if stderr_text:
        err.write(stderr_text + "\n")
        err.flush()
    return code
