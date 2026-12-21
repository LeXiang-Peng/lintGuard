# 源码配置

lintGuard 的规则**只来自** [`../lintguard_config.py`](../lintguard_config.py) 中的 `CONFIG`。打包后的 exe 不读取任何配置文件；使用阶段不能修改或删除内置规则。

修改流程：编辑 `lintguard_config.py` → 运行 `build.ps1` → 重新分发 `lintGuard.exe`。

## 默认配置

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
        "final_newline": False,
    },
    "max_lines_extensions": [".py", ".js", ".java"],
    "rule_exemptions": {},
    "regex_rules": [],
    "external_commands": [],
}
```

| 字段 | 说明 |
|---|---|
| `max_lines` | 默认示例规则 1000 行，只作用于 `max_lines_extensions` 中的纯代码文件；可通过 `rules.max_lines` 关闭 |
| `include_extensions` | 参与通用检查的扩展名（含样式、模板、数据与配置格式） |
| `include_dirs` | 为空扫描全项目；非空时只扫描这些相对项目根目录的文件夹及其子目录 |
| `exclude_dirs` | 支持目录名（任意层级）或相对路径前缀（如 `src/generated`）；**排除优先于包含** |
| `exclude_files` | 额外排除的文件名或通配符 |
| `protect_extension_rename` | 扩展名保护开关，默认开启 |
| `rules` | 内置规则开关：`max_lines`、`conflict_markers`、`trailing_whitespace`、`final_newline`（默认关闭） |
| `max_lines_extensions` | 受行数上限约束的纯代码扩展名；默认不含 CSS、JSON、HTML、YAML 等 |
| `rule_exemptions` | 按扩展名额外豁免内置规则，默认空对象 |
| `regex_rules` | 逐行正则规则，匹配即违规；支持 `extensions` 过滤 |
| `external_commands` | 外部 linter 命令；非零退出即拦截，命令不存在也报错 |

完整示例见 [`../examples/lintguard_config.example.py`](../examples/lintguard_config.example.py)。

## 行数上限与末尾换行

`max_lines` 只约束纯代码文件（如 `.py`、`.js`、`.ts`、`.java`、`.go`、`.rs` 等）。CSS/SCSS、HTML/Vue/Svelte、JSON/YAML/TOML/INI 等样式、模板、数据与配置格式不受行数上限约束，但仍参与冲突标记、行尾空白、自定义正则与外部 linter 检查。可调整允许清单：

```python
"max_lines_extensions": [".py", ".js", ".java"],
```

`final_newline` 默认关闭，所有文件都不要求末尾换行；需要时可在源码配置中显式设为 `True`。如需对某个扩展名额外豁免内置规则，可使用 `rule_exemptions`（默认空）：

```python
"rule_exemptions": {".js": ["max_lines"]}
```

## 包含与排除文件夹

`include_dirs` 与 `exclude_dirs` 都相对**项目根目录**，路径用 `/`，不能写绝对路径、盘符或 `..`。

```python
INCLUDE_DIRS = ["src", "tests"]
EXCLUDE_DIRS = [".git", "node_modules", "src/generated"]
CONFIG["include_dirs"] = list(INCLUDE_DIRS)
CONFIG["exclude_dirs"] = list(EXCLUDE_DIRS)
```

- `include_dirs` 非空时只检查列出的文件夹及其子目录；不存在的目录跳过，嵌套路径去重。
- `exclude_dirs` 写目录名时任意层级生效；写相对路径时排除该目录及子目录。
- **排除优先于包含**：目录即使落在 `include_dirs` 内，只要命中 `exclude_dirs` 就不会检查。

## 自定义正则规则

匹配即违规；把规则写进 `CONFIG["regex_rules"]` 后重新打包：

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

## 外部 linter

命令对本次检查到的文件运行；非零退出码即拦截，并显示其输出。命令不存在也会报错。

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

## 扩展名保护

默认开启。`watch` 保存监控代码文件的 `(st_dev, st_ino)`；目录变更后，若上一快照中的代码文件 inode 出现在同一项目内、扩展名不同的路径上（包括改成非代码扩展名），会把文件恢复回原路径，并写入 `extension_change` 问题到根目录毫秒错误日志，同时走可关闭通知。

- **管理员同意方式**：以管理员停止或卸载监控后再改扩展名；或把 `PROTECT_EXTENSION_RENAME` 设为 `False` 后重新打包。
- **原路径占用时不覆盖**，只记录问题。
- **同扩展名重命名允许**，例如 `a.py` → `b.py`；文件被删除（inode 不存在）不误判。
- 仅本地监控，依赖 watch 运行；Windows 上 `st_ino` 为 0 时回退到卷序列号与文件索引。

## 重新打包

```powershell
cd lintGuard
powershell -File .\build.ps1
```

构建产物：`dist\lintGuard.exe` 与工作区根目录 `lintGuard.exe`。
