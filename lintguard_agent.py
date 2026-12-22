# -*- coding: utf-8 -*-
"""AI Coding Agent 写前拦截：PreToolUse hook 与配置安装。"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile

from lintguard_win import GuardError, self_argv

TIMEOUT = 30
CLAUDE_SETTINGS = ".claude/settings.json"
CURSOR_HOOKS = ".cursor/hooks.json"
CODEX_HOOKS = ".codex/hooks.json"
STATE_FILE = os.path.join(".lintguard", "agent_hooks.json")
CLAUDE_MATCHER = "Write|Edit|MultiEdit"
CURSOR_MATCHER = "Write|Edit|MultiEdit|apply_patch"
CODEX_MATCHER = "apply_patch|Edit|Write"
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


def _looks_like_our_command(command):
    if not isinstance(command, str):
        return False
    return "hook" in command and "--root" in command and "lintguard" in command.lower()


def _is_our_command(command, known):
    if not isinstance(command, str):
        return False
    return command in known or _looks_like_our_command(command)


def _strip_claude_like(doc, known):
    hooks = doc.get("hooks") if isinstance(doc, dict) else None
    if not isinstance(hooks, dict):
        return doc
    for event in list(hooks):
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            if not isinstance(group, dict):
                kept_groups.append(group)
                continue
            handlers = group.get("hooks")
            if not isinstance(handlers, list):
                kept_groups.append(group)
                continue
            kept = [h for h in handlers
                    if not (isinstance(h, dict) and _is_our_command(h.get("command"), known))]
            if kept:
                if len(kept) != len(handlers):
                    group = dict(group)
                    group["hooks"] = kept
                kept_groups.append(group)
        if kept_groups:
            hooks[event] = kept_groups
        else:
            hooks.pop(event, None)
    if not hooks:
        doc.pop("hooks", None)
    return doc


def _strip_cursor(doc, known):
    hooks = doc.get("hooks") if isinstance(doc, dict) else None
    if not isinstance(hooks, dict):
        return doc
    for event in list(hooks):
        entries = hooks.get(event)
        if not isinstance(entries, list):
            continue
        kept = [e for e in entries
                if not (isinstance(e, dict) and _is_our_command(e.get("command"), known))]
        if kept:
            hooks[event] = kept
        else:
            hooks.pop(event, None)
    if not hooks:
        doc.pop("hooks", None)
    return doc


def _claude_handler(command, with_on_failure=True):
    handler = {"type": "command", "command": command, "timeout": TIMEOUT}
    if with_on_failure:
        handler["onFailure"] = "block"
    return handler


def _insert_claude_like(doc, event, matcher, handler):
    if not isinstance(doc, dict):
        raise GuardError("agent hook 配置必须是 JSON 对象")
    hooks = doc.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise GuardError("agent hook 配置的 hooks 必须是对象")
    groups = hooks.setdefault(event, [])
    if not isinstance(groups, list):
        raise GuardError("agent hook 配置的 hooks.%s 必须是数组" % event)
    groups.append({"matcher": matcher, "hooks": [handler]})


def _insert_cursor(doc, command, matcher):
    if not isinstance(doc, dict):
        raise GuardError("Cursor hook 配置必须是 JSON 对象")
    doc.setdefault("version", 1)
    hooks = doc.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise GuardError("Cursor hook 配置的 hooks 必须是对象")
    entries = hooks.setdefault("preToolUse", [])
    if not isinstance(entries, list):
        raise GuardError("Cursor hook 配置的 hooks.preToolUse 必须是数组")
    entries.append({
        "command": command, "matcher": matcher,
        "timeout": TIMEOUT, "failClosed": True,
    })


def _is_empty_doc(doc):
    if not isinstance(doc, dict):
        return False
    return not doc or set(doc) <= {"version"} or (
        set(doc) <= {"version", "hooks"} and not doc.get("hooks"))


def install_agent_hooks(root):
    """写入 Claude Code / Cursor / Codex 的项目级写前 hook，保留已有配置。"""
    root = os.path.abspath(root)
    state = _load_state(root)
    known = set(str(v) for v in state["commands"].values())
    created = set(state["created"])
    claude_cmd = hook_command(root)
    cursor_cmd = claude_cmd
    codex_cmd = hook_command(root, "codex")
    plans = (
        ("claude", CLAUDE_SETTINGS, claude_cmd, CLAUDE_MATCHER, True),
        ("cursor", CURSOR_HOOKS, cursor_cmd, CURSOR_MATCHER, False),
        ("codex", CODEX_HOOKS, codex_cmd, CODEX_MATCHER, True),
    )
    installed, commands, skipped = [], {}, []
    for agent, rel, command, matcher, claude_like in plans:
        path = os.path.join(root, rel.replace("/", os.sep))
        existed = os.path.exists(path)
        try:
            doc = _load_json(path) if existed else {}
            if agent == "cursor":
                doc = _strip_cursor(doc, known)
                _insert_cursor(doc, command, matcher)
            else:
                doc = _strip_claude_like(doc, known)
                with_failure = agent == "claude"
                _insert_claude_like(doc, "PreToolUse", matcher,
                                    _claude_handler(command, with_failure))
            _write_json(path, doc)
        except (OSError, ValueError, GuardError) as exc:
            skipped.append("%s (%s)" % (agent, exc))
            print("警告: 已跳过 %s 写前 hook: %s" % (rel, exc))
            continue
        if not existed:
            created.add(rel)
        commands[agent] = command
        installed.append(agent)
    _save_state(root, {"commands": commands, "created": sorted(created)})
    return installed, skipped


def uninstall_agent_hooks(root):
    """只移除 lintGuard 写入的 hook，保留同一文件中其他用户的 hook。"""
    root = os.path.abspath(root)
    state = _load_state(root)
    known = set(str(v) for v in state["commands"].values())
    created = set(state["created"])
    for rel, cursor in ((CLAUDE_SETTINGS, False), (CURSOR_HOOKS, True), (CODEX_HOOKS, False)):
        path = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            continue
        try:
            doc = _load_json(path)
            doc = _strip_cursor(doc, known) if cursor else _strip_claude_like(doc, known)
            if rel in created and _is_empty_doc(doc):
                os.remove(path)
                parent = os.path.dirname(path)
                if os.path.isdir(parent) and not os.listdir(parent):
                    os.rmdir(parent)
                continue
            _write_json(path, doc)
        except (OSError, ValueError):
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


def _tool_name(payload):
    return str(_first(payload, "tool_name", "toolName") or "").strip()


def _tool_input(payload):
    value = _first(payload, "tool_input", "toolInput", "toolArgs", "tool_args")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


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


def detect_agent(payload, hint=None):
    env = os.environ
    if env.get("COPILOT_PROJECT_DIR") or env.get("COPILOT_HOOK_DIR"):
        return "copilot"
    if payload.get("hook_event_name") == "preToolUse" or "cursor_version" in payload:
        return "cursor"
    if hint in ("claude", "cursor", "copilot", "codex"):
        return hint
    if payload.get("tool_name") == "apply_patch" or "turn_id" in payload:
        return "codex"
    if "timestamp" in payload and "session_id" in payload and "transcript_path" not in payload:
        return "copilot"
    return "claude"


def _allow_response(agent):
    if agent == "cursor":
        return 0, json.dumps({"permission": "allow"}, ensure_ascii=True), ""
    return 0, "", ""


def _deny_response(agent, message):
    if agent == "cursor":
        data = {"permission": "deny", "user_message": message, "agent_message": message}
    elif agent == "copilot":
        data = {"permissionDecision": "deny", "permissionDecisionReason": message}
    else:
        data = {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": message,
        }}
    return 0, json.dumps(data, ensure_ascii=True), ""


def handle_hook(raw, root=None, agent_hint=None):
    """处理一条 PreToolUse JSON，返回 (returncode, stdout, stderr)。"""
    try:
        payload = json.loads((raw or "").lstrip("\ufeff"))
    except ValueError:
        return 2, "", "lintGuard hook: 输入不是合法 JSON，已阻止本次工具调用。"
    if not isinstance(payload, dict):
        return 2, "", "lintGuard hook: 输入格式无法识别，已阻止本次工具调用。"
    if not root:
        root = _first(payload, "cwd", "workspaceRoot", "workspace_root")
        if not root:
            roots = _first(payload, "workspace_roots", "workspaceRoots")
            root = roots[0] if isinstance(roots, list) and roots else os.getcwd()
    root = os.path.abspath(root)
    agent = detect_agent(payload, agent_hint)
    if not os.path.isdir(root):
        return _deny_response(agent, "lintGuard hook: 项目根目录不存在: %s" % root)
    try:
        import lintguard as lg
        cfg = lg.load_config(root)
        name = _tool_name(payload)
        kind = _tool_kind(name)
        if kind is None:
            return _allow_response(agent)
        args = _tool_input(payload)
        cwd = _first(payload, "cwd") or root
        proposals = _proposals(kind, args, root, cwd)
        issues = []
        for full, text in proposals:
            rel = _relative_to_root(root, full)
            if rel is None or text is None:
                continue
            issues.extend(check_proposed(root, cfg, rel, text))
        if not issues:
            return _allow_response(agent)
        return _deny_response(agent, format_block_message(issues))
    except HookInputError as exc:
        return _deny_response(agent, "lintGuard 无法确认本次写入是否合规，已阻止：%s" % exc)
    except Exception as exc:  # fail closed: never let a broken guard silently allow writes
        return _deny_response(agent, "lintGuard 写前检查出错，已阻止：%s" % exc)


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
