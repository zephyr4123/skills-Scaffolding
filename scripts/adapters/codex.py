"""Codex 适配：第三方插件、config.toml、项目记忆 SessionStart hook、全局 AGENTS.md 中的记忆读写规则。

Codex 只自动加载 AGENTS.md 且不支持 include，项目记忆索引经 SessionStart hook 注入；
hook 脚本与读写规则取自跨引擎共享的 engines/project-memory/。
"""

import json
import re
import shlex
from pathlib import Path

from adapters.plugin_cli import PluginCli, install_plugins
from common import (
    ACTION, FIX, MEMORY_DIR, OK, Machine, Result, read_block, remove_block, upsert_block, write_if_changed,
)

LABEL = "Codex"
PLUGIN_CLI = PluginCli(
    engine="codex",
    command="codex",
    install_verb="add",
    # Codex 的列表会把市场里没装的插件也列出来（状态 not installed），不能只看名字出现没有
    installed_line=r"^{id}\s+installed\b",
    market_line=r"^{name}\s",
)
HOOK_FILENAME = "project_memory.py"
RULES_TAG = "skills-scaffolding:codex-memory-rules"
RULES_NOTE = "由 skills-scaffolding/scripts/install.py 写入：改源文件 engines/project-memory/memory-rules.md 后重装，不要直接改这里"
# 今天之前的研究版（codex-memory-research）用的区块标记，装新版时顺手清掉
_LEGACY_RULES_RE = re.compile(r"\n*<!-- codex-memory:begin.*?<!-- codex-memory:end -->\n?", re.S)
CONTEXT_WINDOW = "1000000"  # 写满 100 万，实际生效多少由 Codex 按模型上限自己截


def install(m: Machine, apply: bool) -> list[Result]:
    return install_plugins(PLUGIN_CLI, apply) + config(m, apply) + memory(m, apply)


def uninstall(m: Machine) -> list[Result]:
    results: list[Result] = []
    path, data, changed = _hooks_json_with(m, None)
    if changed:
        write_if_changed(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        results.append((FIX, "hooks.json 移除项目记忆 hook"))
    script = m.codex_home / "hooks" / HOOK_FILENAME
    if script.exists():
        script.unlink()
        results.append((FIX, f"删除 {script}"))
        try:
            script.parent.rmdir()  # 只在空目录时成功，不碰用户自己放的 hook
        except OSError:
            pass
    agents = m.codex_home / "AGENTS.md"
    if agents.exists() and read_block(agents.read_text(encoding="utf-8"), RULES_TAG):
        write_if_changed(agents, remove_block(agents.read_text(encoding="utf-8"), RULES_TAG))
        results.append((FIX, "全局 AGENTS.md 移除记忆读写规则"))
    return results


# ---------- config.toml ----------

def config(m: Machine, apply: bool) -> list[Result]:
    path = m.codex_home / "config.toml"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new = _set_top_level_key(text, "model_context_window", CONTEXT_WINDOW)
    new = _set_table_key(new, "features", "memories", "false")
    if new == text:
        return [(OK, "config.toml：上下文窗口 100 万、原生 memories 已关闭")]
    if apply:
        write_if_changed(path, new)
    return [(FIX, "config.toml：model_context_window = 1000000、[features] memories = false")]


def _set_top_level_key(text: str, key: str, value: str) -> str:
    lines = text.splitlines(keepends=True)
    first_table = next((i for i, l in enumerate(lines) if re.match(r"\s*\[", l)), len(lines))
    for i in range(first_table):
        if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
            lines[i] = f"{key} = {value}\n"
            return "".join(lines)
    # 顶层键必须写在第一个表头之前，否则会被 TOML 归进那张表
    at = first_table
    while at > 0 and not lines[at - 1].strip():
        at -= 1
    if at > 0 and not lines[at - 1].endswith("\n"):
        lines[at - 1] += "\n"
    lines.insert(at, f"{key} = {value}\n")
    return "".join(lines)


def _set_table_key(text: str, table: str, key: str, value: str) -> str:
    lines = text.splitlines(keepends=True)
    header = re.compile(rf"\s*\[{re.escape(table)}\]\s*(#.*)?$")
    start = next((i for i, l in enumerate(lines) if header.match(l.rstrip("\n"))), None)
    if start is None:
        base = text.rstrip("\n")
        return (base + "\n\n" if base else "") + f"[{table}]\n{key} = {value}\n"
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"\s*\[", lines[i])), len(lines))
    for i in range(start + 1, end):
        if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
            lines[i] = f"{key} = {value}\n"
            return "".join(lines)
    lines.insert(start + 1, f"{key} = {value}\n")
    return "".join(lines)


# ---------- 项目记忆：SessionStart hook + 全局读写规则 ----------

def _hook_entry(script: Path) -> dict:
    # 定义保持稳定：Codex 按 hooks.json 里的定义算信任哈希，改一个字段就要用户重新 /hooks 信任
    return {
        "matcher": "startup|resume|clear|compact",
        "hooks": [{
            "type": "command",
            # -I：hook 以会话 cwd（任意项目目录）运行，防止项目里的同名模块劫持 import
            "command": f"python3 -I {shlex.quote(str(script))} --engine codex",
            "timeout": 5,
            # 200 行索引约 6000 token；Codex 默认上限 2500，超出会被截成预览
            "additionalContextLimit": 6000,
        }],
    }


def _without_our_hook(groups: list) -> list:
    kept = []
    for group in groups:
        handlers = group.get("hooks", [])
        others = [h for h in handlers if HOOK_FILENAME not in h.get("command", "")]
        if len(others) == len(handlers):
            kept.append(group)
        elif others:
            kept.append({**group, "hooks": others})
    return kept


def _hooks_json_with(m: Machine, entry: dict | None) -> tuple[Path, dict, bool]:
    path = m.codex_home / "hooks.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"hooks": {}}
    hooks = data.setdefault("hooks", {})
    before = json.dumps(hooks, sort_keys=True)
    # 本系统的组永远放在末尾：用户原有组的位置不动，Codex 的信任记录按位置索引
    groups = _without_our_hook(hooks.get("SessionStart", []))
    if entry:
        groups.append(entry)
    if groups:
        hooks["SessionStart"] = groups
    else:
        hooks.pop("SessionStart", None)
    return path, data, json.dumps(hooks, sort_keys=True) != before


def memory(m: Machine, apply: bool) -> list[Result]:
    results: list[Result] = []
    script = m.codex_home / "hooks" / HOOK_FILENAME
    src = (MEMORY_DIR / HOOK_FILENAME).read_text(encoding="utf-8")

    path, data, hooks_changed = _hooks_json_with(m, _hook_entry(script))
    if hooks_changed:
        results.append((FIX, "hooks.json 写入项目记忆 SessionStart hook"))
        if apply:
            write_if_changed(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            # hook 定义一变，Codex 的信任记录随之失效；用户重新信任之前 hook 静默不执行
            results.append((ACTION, "打开 codex 输入 /hooks，审核并信任 project_memory.py，记忆注入才会生效"))

    if not script.exists() or script.read_text(encoding="utf-8") != src:
        results.append((FIX, f"安装 hook 脚本 {script}"))
        if apply:
            write_if_changed(script, src)

    agents = m.codex_home / "AGENTS.md"
    text = agents.read_text(encoding="utf-8") if agents.exists() else ""
    rules = (MEMORY_DIR / "memory-rules.md").read_text(encoding="utf-8")
    new = upsert_block(_LEGACY_RULES_RE.sub("\n", text), RULES_TAG, rules, note=RULES_NOTE)
    if new != text:
        results.append((FIX, "全局 AGENTS.md 写入 Codex 记忆读写规则"))
        if apply:
            write_if_changed(agents, new)

    return results or [(OK, "项目记忆 hook 与读写规则已就位")]
