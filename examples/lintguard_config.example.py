# -*- coding: utf-8 -*-
"""示例：在打包前把这些字段写入 lintguard_config.py 的 CONFIG，然后重新打包。"""

CONFIG_PATCH = {
    "max_lines": 1000,
    "include_extensions": [".py", ".js", ".ts", ".tsx", ".java", ".go", ".rs", ".cs", ".cpp", ".h"],
    "include_dirs": ["src", "tests"],
    "exclude_dirs": [".git", ".lintguard", "node_modules", "vendor", "dist", "build", "target", "venv", ".venv"],
    "exclude_files": [],
    "rules": {
        "max_lines": True,
        "conflict_markers": True,
        "trailing_whitespace": True,
        "final_newline": False,
    },
    "max_lines_extensions": [".py", ".js", ".ts", ".java", ".go", ".rs", ".cs", ".cpp", ".h"],
    "rule_exemptions": {},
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
}
