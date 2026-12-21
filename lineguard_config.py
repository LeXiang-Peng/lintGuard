# -*- coding: utf-8 -*-
"""LineGuard 源码配置。

只有修改本文件并重新打包，才能改变检查规则。
exe 运行时读取打包进去的 CONFIG，不会读取或生成 .lineguard.json。
max_lines 不能超过 1000 硬上限。
"""
from __future__ import annotations

MAX_LINES_HARD_CAP = 1000

INCLUDE_EXTENSIONS = (
    ".py .pyw .js .jsx .ts .tsx .mjs .cjs .java .kt .kts .scala .groovy "
    ".c .h .cc .cpp .cxx .hpp .hh .cs .go .rs .rb .php .swift .m .mm "
    ".sh .bash .zsh .ps1 .psm1 .bat .cmd .sql .r .lua .pl .pm .vue .svelte "
    ".css .scss .less .sass .html .htm .xml .json .yml .yaml .toml .ini .cfg "
    ".cmake .gradle .dart .ex .exs .erl .hs .clj .fs .fsx .vb .pas"
).split()

EXCLUDE_DIRS = (
    ".git .lineguard node_modules vendor dist build target venv .venv env .env "
    "__pycache__ .tox .mypy_cache .pytest_cache .idea .vs .gradle coverage .next out bin obj"
).split()

# 空列表表示扫描整个项目；非空时只扫描这些相对项目根目录的文件夹及其子目录。
INCLUDE_DIRS = []

# 默认开启：监控中的代码文件被改成不同扩展名时，watch 会按 inode 恢复原路径。
# 关闭后需改本文件并重新打包；管理员也可停止/卸载监控后再改扩展名。
PROTECT_EXTENSION_RENAME = True

CONFIG = {
    "max_lines": 1000,
    "include_extensions": list(INCLUDE_EXTENSIONS),
    "include_dirs": list(INCLUDE_DIRS),
    "exclude_dirs": list(EXCLUDE_DIRS),
    "exclude_files": [".lineguard.json"],
    "protect_extension_rename": bool(PROTECT_EXTENSION_RENAME),
    "rules": {
        "max_lines": True,
        "conflict_markers": True,
        "trailing_whitespace": True,
        "final_newline": True,
    },
    "regex_rules": [],
    "external_commands": [],
}
