# -*- coding: utf-8 -*-
"""lintGuard 源码配置。

规则只来自本文件的 CONFIG。只有修改本文件并重新打包，才能改变检查规则。
打包进 exe 后不可改；使用阶段没有配置文件。
默认示例规则：纯代码文件不超过 1000 行。可通过本文件开关内置规则、添加正则规则和外部 linter。
"""
from __future__ import annotations

MAX_LINES_HARD_CAP = 1000

# 纯代码扩展名：只有这些文件受 max_lines 行数上限约束。
PURE_CODE_EXTENSIONS = (
    ".py .pyw .js .jsx .ts .tsx .mjs .cjs .java .kt .kts .scala .groovy "
    ".c .h .cc .cpp .cxx .hpp .hh .cs .go .rs .rb .php .swift .m .mm "
    ".sh .bash .zsh .ps1 .psm1 .bat .cmd .sql .r .lua .pl .pm "
    ".cmake .gradle .dart .ex .exs .erl .hs .clj .fs .fsx .vb .pas"
).split()

# 样式、模板、数据与配置格式：只做通用卫生检查，不受行数上限约束。
NON_CODE_EXTENSIONS = (
    ".vue .svelte "
    ".css .scss .less .sass .html .htm .xml .json .yml .yaml .toml .ini .cfg "
).split()

INCLUDE_EXTENSIONS = tuple(PURE_CODE_EXTENSIONS + NON_CODE_EXTENSIONS)

EXCLUDE_DIRS = (
    ".git .lintguard node_modules vendor dist build target venv .venv env .env "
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
    "exclude_files": [],
    "protect_extension_rename": bool(PROTECT_EXTENSION_RENAME),
    "rules": {
        "max_lines": True,
        "conflict_markers": True,
        "trailing_whitespace": True,
        "final_newline": False,
    },
    "max_lines_extensions": list(PURE_CODE_EXTENSIONS),
    # 可按扩展名额外豁免内置规则。
    "rule_exemptions": {},
    "regex_rules": [],
    "external_commands": [],
}
