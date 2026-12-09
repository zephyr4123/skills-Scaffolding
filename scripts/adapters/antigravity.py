"""Antigravity 适配：把项目记忆的读写规则与 SessionStart hook 装配成本脚手架自有的插件。

插件目录 ~/.gemini/config/plugins/skills-scaffolding/ 整个归本脚手架所有：不改用户自己的 hooks.json 与 rules/，
卸载即删除该目录，也可用 `agy plugin disable skills-scaffolding` 停用。
其余无需适配：项目 AGENTS.md 由 Antigravity 原生读取；skill 根 ~/.agents/skills 与 Codex 共用，由 install.py 统一链接。
"""

import json
import shutil
from pathlib import Path

from common import FIX, MEMORY_DIR, OK, REPO, SKIP, Machine, Result, write_if_changed

LABEL = "Antigravity"
PLUGIN_NAME = "skills-scaffolding"
SOURCE_DIR = REPO / "engines" / "antigravity"  # 插件清单与 hook 定义的源文件
# 插件内路径 → 源文件。hook 进程的工作目录是插件目录，hooks.json 以相对路径调用脚本
PLUGIN_FILES = {
    "plugin.json": SOURCE_DIR / "plugin.json",
    "hooks.json": SOURCE_DIR / "hooks.json",
    "rules/AGENTS.md": MEMORY_DIR / "memory-rules.md",
    "project_memory.py": MEMORY_DIR / "project_memory.py",
}


def plugin_dir(m: Machine) -> Path:
    return m.antigravity_home / "plugins" / PLUGIN_NAME


def _owned(root: Path) -> bool:
    """目录里的 plugin.json 声明的是本插件，才算归本脚手架所有。"""
    manifest = root / "plugin.json"
    try:
        return json.loads(manifest.read_text(encoding="utf-8")).get("name") == PLUGIN_NAME
    except (OSError, json.JSONDecodeError):
        return False


def install(m: Machine, apply: bool) -> list[Result]:
    root = plugin_dir(m)
    if root.exists() and not _owned(root):
        return [(SKIP, f"{root} 已存在且不是本脚手架的插件，不接管")]
    results: list[Result] = []
    for rel, src in PLUGIN_FILES.items():
        dest = root / rel
        text = src.read_text(encoding="utf-8")
        if dest.is_file() and dest.read_text(encoding="utf-8") == text:
            continue
        results.append((FIX, f"插件 {PLUGIN_NAME}：写入 {rel}"))
        if apply:
            write_if_changed(dest, text)
    return results or [(OK, f"插件 {PLUGIN_NAME} 已就位（记忆读写规则 + SessionStart hook）")]


def uninstall(m: Machine) -> list[Result]:
    root = plugin_dir(m)
    if not (root.is_dir() and _owned(root)):
        return []
    if root.is_symlink():
        root.unlink()  # 手工链到别处的插件目录：只撤链接，不删链接指向的内容
    else:
        shutil.rmtree(root)
    return [(FIX, f"删除插件目录 {root}")]
