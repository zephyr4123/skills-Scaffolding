"""Antigravity 适配：本脚手架自有的插件，以及 agy 的自动压缩阈值。

- 插件：把项目记忆的读写规则、跨引擎共享常驻规则、SessionStart hook 装配进 ~/.gemini/config/plugins/skills-scaffolding/。
  该目录整个归本脚手架所有：不改用户自己的 hooks.json 与 rules/，卸载即删除该目录，
  也可用 `agy plugin disable skills-scaffolding` 停用。
- 自动压缩阈值：agy 只从环境变量 AGY_CLI_AUTO_COMPACT_OVERRIDE 读取（settings.json 没有对应键），
  因此写进 shell 配置文件里的受管区块，只对从终端启动的 agy 生效。
其余无需适配：项目 AGENTS.md 由 Antigravity 原生读取；skill 根 ~/.agents/skills 与 Codex 共用，由 install.py 统一链接。
"""

import json
import re
import shutil
from pathlib import Path

from common import (
    ACTION, FIX, MEMORY_DIR, OK, REPO, RULES_DIR, SHARED_RULES, SHELL, SKIP, Machine, Result,
    read_block, remove_block, render_frontmatter, upsert_block, write_if_changed,
)

LABEL = "Antigravity"
PLUGIN_NAME = "skills-scaffolding"
SOURCE_DIR = REPO / "engines" / "antigravity"  # 插件清单与 hook 定义的源文件
# 插件内路径 → 源文件（原样复制的文件）。hook 进程的工作目录是插件目录，hooks.json 以相对路径调用脚本
PLUGIN_FILES = {
    "plugin.json": SOURCE_DIR / "plugin.json",
    "hooks.json": SOURCE_DIR / "hooks.json",
    "rules/AGENTS.md": MEMORY_DIR / "memory-rules.md",
    "project_memory.py": MEMORY_DIR / "project_memory.py",
}

AUTO_COMPACT_VAR = "AGY_CLI_AUTO_COMPACT_OVERRIDE"
AUTO_COMPACT_THRESHOLD = "400K"  # 与 Claude Code 的自动压缩阈值对齐
ENV_TAG = "skills-scaffolding:antigravity-env"
_EXPORT_LINE = f"export {AUTO_COMPACT_VAR}={AUTO_COMPACT_THRESHOLD}"
_ENV_BLOCK = f"# agy 自动压缩阈值，与 Claude Code 对齐；agy 只从环境变量读取此值\n{_EXPORT_LINE}"
_USER_DEFINED_RE = re.compile(rf"^\s*(export\s+)?{AUTO_COMPACT_VAR}=", re.M)


def install(m: Machine, apply: bool) -> list[Result]:
    return plugin(m, apply) + auto_compact(m, apply)


def uninstall(m: Machine) -> list[Result]:
    return _remove_plugin(m) + _remove_auto_compact(m)


# ---------- 插件 ----------

def plugin_dir(m: Machine) -> Path:
    return m.antigravity_home / "plugins" / PLUGIN_NAME


def _owned(root: Path) -> bool:
    """目录里的 plugin.json 声明的是本插件，才算归本脚手架所有。"""
    manifest = root / "plugin.json"
    try:
        return json.loads(manifest.read_text(encoding="utf-8")).get("name") == PLUGIN_NAME
    except (OSError, json.JSONDecodeError):
        return False


def _plugin_contents() -> dict[str, str]:
    files = {rel: src.read_text(encoding="utf-8") for rel, src in PLUGIN_FILES.items()}
    # 共享规则源文件只存纯 Markdown 正文；Antigravity 非 AGENTS.md 的规则文件需要 frontmatter trigger
    for rule in SHARED_RULES:
        body = (RULES_DIR / rule.filename).read_text(encoding="utf-8")
        frontmatter = {"trigger": rule.trigger, "description": rule.description}
        files[f"rules/{rule.filename}"] = render_frontmatter(frontmatter, "\n" + body)
    return files


def plugin(m: Machine, apply: bool) -> list[Result]:
    root = plugin_dir(m)
    if root.exists() and not _owned(root):
        return [(SKIP, f"{root} 已存在且不是本脚手架的插件，不接管")]
    expected = _plugin_contents()
    results: list[Result] = []
    for rel, text in expected.items():
        dest = root / rel
        if dest.is_file() and dest.read_text(encoding="utf-8") == text:
            continue
        results.append((FIX, f"插件 {PLUGIN_NAME}：写入 {rel}"))
        if apply:
            write_if_changed(dest, text)
    rules_dir = root / "rules"
    if rules_dir.is_dir():
        for extra in sorted(rules_dir.glob("*.md")):
            rel = f"rules/{extra.name}"
            if rel in expected:
                continue
            results.append((FIX, f"插件 {PLUGIN_NAME}：移除过期 {rel}"))
            if apply:
                extra.unlink()
    return results or [(OK, f"插件 {PLUGIN_NAME} 已就位（记忆读写规则 + {len(SHARED_RULES)} 份共享规则 + SessionStart hook）")]


def _remove_plugin(m: Machine) -> list[Result]:
    root = plugin_dir(m)
    if not (root.is_dir() and _owned(root)):
        return []
    if root.is_symlink():
        root.unlink()  # 手工链到别处的插件目录：只撤链接，不删链接指向的内容
    else:
        shutil.rmtree(root)
    return [(FIX, f"删除插件目录 {root}")]


# ---------- 自动压缩阈值 ----------

def _rc_target(m: Machine) -> Path | None:
    """shell 配置文件的实际位置：配置文件是符号链接（如指向 dotfiles 仓库）时，写入其指向的文件，不破坏链接。"""
    rc = m.shell_rc
    return rc.resolve() if rc is not None else None


def auto_compact(m: Machine, apply: bool) -> list[Result]:
    rc = _rc_target(m)
    if rc is None:
        return [(ACTION, f"当前 shell 不是 zsh，脚手架不修改其配置：如需设置 agy 自动压缩阈值，在 shell 配置中加入 `{_EXPORT_LINE}`")]
    text = rc.read_text(encoding="utf-8") if rc.exists() else ""
    if _USER_DEFINED_RE.search(remove_block(text, ENV_TAG, style=SHELL)):
        return [(SKIP, f"{rc} 中已自行设置 {AUTO_COMPACT_VAR}，不覆盖")]
    new = upsert_block(text, ENV_TAG, _ENV_BLOCK, style=SHELL)
    if new == text:
        return [(OK, f"agy 自动压缩阈值 {AUTO_COMPACT_THRESHOLD} 已写入 {rc}")]
    results = [(FIX, f"{rc} 写入 agy 自动压缩阈值 {AUTO_COMPACT_THRESHOLD}")]
    if apply:
        write_if_changed(rc, new)
        # 环境变量只在 shell 启动时读入：已打开的终端读不到，从中启动的 agy 仍按服务端默认值压缩
        results.append((ACTION, f"已打开的终端执行 `source {rc}`（或新开终端）后再启动 agy，新阈值才会生效；在 agy 中输入 /context 可确认"))
    return results


def _remove_auto_compact(m: Machine) -> list[Result]:
    rc = _rc_target(m)
    if rc is None or not rc.is_file():
        return []
    text = rc.read_text(encoding="utf-8")
    if read_block(text, ENV_TAG, style=SHELL) is None:
        return []
    write_if_changed(rc, remove_block(text, ENV_TAG, style=SHELL))
    return [(FIX, f"从 {rc} 移除 agy 自动压缩阈值")]
