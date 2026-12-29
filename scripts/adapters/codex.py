"""Codex 适配：第三方插件、config.toml、项目记忆 SessionStart hook、全局 AGENTS.md 中的记忆读写与表达风格规则。

Codex 只自动加载 AGENTS.md 且不支持 include，项目记忆索引经 SessionStart hook 注入；
hook 脚本与读写规则取自 engines/project-memory/，表达风格规则取自跨引擎共享的 engines/rules/。
"""

import json
import os
import re
import selectors
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from adapters.plugin_cli import PluginCli, install_plugins
from common import (
    ACTION, FAIL, FIX, MEMORY_DIR, OK, RULES_DIR, SKIP, Machine, Result,
    read_block, remove_block, upsert_block, write_if_changed,
)

LABEL = "Codex"
HOOK_FILENAME = "project_memory.py"
MEMORY_RULES_TAG = "skills-scaffolding:codex-memory-rules"
MEMORY_RULES_NOTE = "由 skills-scaffolding/scripts/install.py 写入：改源文件 engines/project-memory/memory-rules.md 后重装，不要直接改这里"
REPORTING_RULES_TAG = "skills-scaffolding:codex-reporting-rules"
REPORTING_RULES_NOTE = "由 skills-scaffolding/scripts/install.py 写入：改源文件 engines/rules/reporting.md 后重装，不要直接改这里"
# 早期研究版（codex-memory-research）用的区块标记，装新版时顺手清掉
_LEGACY_RULES_RE = re.compile(r"\n*<!-- codex-memory:begin.*?<!-- codex-memory:end -->\n?", re.S)
CONTEXT_WINDOW = "1000000"        # 写满 100 万，实际生效多少由 Codex 按模型上限自己截
PROJECT_DOC_MAX_BYTES = "65536"   # Codex 默认 32 KiB 会把较长项目 AGENTS.md 截断在 UTF-8 字符中间；用户已自定时不覆盖
HOOK_QUERY_TIMEOUT = 10


def _parse_codex_plugin(output: str, plugin_id: str) -> str:
    data = json.loads(output)
    if not isinstance(data, dict) or not isinstance(data.get("installed"), list):
        raise ValueError("缺少 installed 列表")
    for item in data["installed"]:
        if isinstance(item, dict) and item.get("pluginId") == plugin_id and item.get("installed"):
            return "enabled" if item.get("enabled", True) else "disabled"
    return "absent"


def _parse_codex_market(output: str, name: str) -> bool:
    data = json.loads(output)
    if not isinstance(data, dict) or not isinstance(data.get("marketplaces"), list):
        raise ValueError("缺少 marketplaces 列表")
    return any(isinstance(m, dict) and m.get("name") == name for m in data["marketplaces"])


PLUGIN_CLI = PluginCli(
    engine="codex",
    command="codex",
    install_verb="add",
    # 必须按市场过滤：裸 `codex plugin list` 会请求远程目录，网络受限时挂起直至超时
    list_args=lambda market: ["plugin", "list", "--marketplace", market, "--json"],
    market_list_args=("plugin", "marketplace", "list", "--json"),
    parse_plugin=_parse_codex_plugin,
    parse_market=_parse_codex_market,
)


def install(m: Machine, apply: bool) -> list[Result]:
    return (
        install_plugins(PLUGIN_CLI, apply)
        + config(m, apply)
        + memory(m, apply)
        + reporting(m, apply)
        + agents_override(m)
    )


def uninstall(m: Machine) -> list[Result]:
    results: list[Result] = []
    path, data, changed, shifted = _hooks_json_with(m, None)
    if changed:
        write_if_changed(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        results.append((FIX, "hooks.json 移除项目记忆 hook"))
        if shifted:
            results.append((ACTION, "hooks.json 中后续 SessionStart hook 位置前移，请在 codex 中输入 /hooks 重新确认其余 hook 的信任状态"))
    script = m.codex_home / "hooks" / HOOK_FILENAME
    if script.exists():
        script.unlink()
        results.append((FIX, f"删除 {script}"))
        try:
            script.parent.rmdir()  # 只在空目录时成功，不碰用户自己放的 hook
        except OSError:
            pass
    agents = m.codex_home / "AGENTS.md"
    if agents.exists():
        text = agents.read_text(encoding="utf-8")
        for tag, label in ((MEMORY_RULES_TAG, "记忆读写规则"), (REPORTING_RULES_TAG, "表达风格规则")):
            if read_block(text, tag):
                text = remove_block(text, tag)
                results.append((FIX, f"全局 AGENTS.md 移除{label}"))
        write_if_changed(agents, text)
    return results


# ---------- config.toml ----------

def config(m: Machine, apply: bool) -> list[Result]:
    path = m.codex_home / "config.toml"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new = text
    changes: list[str] = []

    updated = _set_top_level_key(new, "model_context_window", CONTEXT_WINDOW)
    if updated != new:
        new = updated
        changes.append(f"model_context_window = {CONTEXT_WINDOW}")

    if not _has_top_level_key(new, "project_doc_max_bytes"):
        new = _set_top_level_key(new, "project_doc_max_bytes", PROJECT_DOC_MAX_BYTES)
        changes.append(f"project_doc_max_bytes = {PROJECT_DOC_MAX_BYTES}")

    updated = _set_table_key(new, "features", "memories", "false")
    if updated != new:
        new = updated
        changes.append("[features] memories = false")

    if not changes:
        return [(OK, "config.toml：上下文窗口 100 万、项目文档上限已配置、原生 memories 已关闭")]
    if apply:
        write_if_changed(path, new)
    return [(FIX, "config.toml：" + "、".join(changes))]


def _has_top_level_key(text: str, key: str) -> bool:
    lines = text.splitlines(keepends=True)
    first_table = next((i for i, l in enumerate(lines) if re.match(r"\s*\[", l)), len(lines))
    return any(re.match(rf"\s*{re.escape(key)}\s*=", lines[i]) for i in range(first_table))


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


# ---------- 项目记忆：SessionStart hook + 信任校验 + 全局读写规则 ----------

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


def _is_our_handler(handler: dict, script: Path) -> bool:
    """按解析后的脚本路径精确识别本脚手架的 hook，避免误伤同名子串（如 another_project_memory.py）。"""
    command = handler.get("command")
    if not isinstance(command, str):
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    target = script.resolve()
    for tok in tokens:
        if tok.startswith("-"):
            continue
        try:
            if Path(tok).expanduser().resolve() == target:
                return True
        except OSError:
            continue
    return False


def _hooks_json_with(m: Machine, entry: dict | None) -> tuple[Path, dict, bool, bool]:
    """返回 (hooks.json 路径, 更新后的数据, 是否有改动, 卸载时是否导致后续用户组下标前移)。

    Codex 按 SessionStart 数组下标记录信任哈希：
    - 更新时必须原位替换，绝不把已存在的受管组挪到末尾，避免打乱用户后续新增的 hook 信任；
    - 首次安装时追加到末尾，不移动已有用户组。
    """
    path = m.codex_home / "hooks.json"
    script = m.codex_home / "hooks" / HOOK_FILENAME
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"hooks": {}}
    hooks = data.setdefault("hooks", {})
    before = json.dumps(hooks, sort_keys=True)
    old_groups = hooks.get("SessionStart", [])

    new_groups: list[dict] = []
    replaced = False
    removed_any = False
    shifted = False

    for group in old_groups:
        handlers = group.get("hooks", [])
        ours = [h for h in handlers if _is_our_handler(h, script)]
        if not ours:
            if removed_any:
                shifted = True
            new_groups.append(group)
            continue
        others = [h for h in handlers if not _is_our_handler(h, script)]
        if entry is None:
            if others:
                if removed_any:
                    shifted = True
                new_groups.append({**group, "hooks": others})
            else:
                removed_any = True
            continue
        if others:
            # 同一组混有用户自己的 handler：保留用户组原位，我们的条目在循环后追加到末尾
            new_groups.append({**group, "hooks": others})
        elif not replaced:
            new_groups.append(entry)
            replaced = True
        else:
            removed_any = True

    if entry is not None and not replaced:
        new_groups.append(entry)

    if new_groups:
        hooks["SessionStart"] = new_groups
    else:
        hooks.pop("SessionStart", None)

    return path, data, json.dumps(hooks, sort_keys=True) != before, shifted


def _list_codex_hooks(m: Machine) -> list[dict]:
    """调用 Codex 原生 app-server 的 hooks/list 接口，获取 Codex 实际判定的信任与启用状态。"""
    env = {**os.environ, "CODEX_HOME": str(m.codex_home)}
    proc = subprocess.Popen(
        ["codex", "app-server"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env,
    )
    try:
        payload = "".join(json.dumps(msg) + "\n" for msg in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"clientInfo": {"name": "skills-scaffolding", "version": "1.0"}}},
            {"jsonrpc": "2.0", "method": "initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "hooks/list", "params": {}},
        )).encode("utf-8")
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(payload)
        proc.stdin.flush()

        deadline = time.monotonic() + HOOK_QUERY_TIMEOUT
        buf = bytearray()
        fd = proc.stdout.fileno()
        with selectors.DefaultSelector() as sel:
            sel.register(fd, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError(f"codex app-server hooks/list 超时（>{HOOK_QUERY_TIMEOUT}s）")
                if not sel.select(remaining):
                    continue
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf.extend(chunk)
                while b"\n" in buf:
                    raw_line, _, rest = buf.partition(b"\n")
                    buf = bytearray(rest)
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    msg = json.loads(line)
                    if msg.get("id") != 2:
                        continue
                    if "error" in msg:
                        err = msg["error"]
                        raise RuntimeError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
                    data = msg.get("result", {}).get("data")
                    if not isinstance(data, list):
                        raise RuntimeError("hooks/list 返回格式缺少 data 列表")
                    return [h for entry in data if isinstance(entry, dict) for h in entry.get("hooks", [])]
        stderr = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
        raise RuntimeError(stderr.splitlines()[-1][:200] if stderr else "codex app-server 提前退出，未返回 hooks/list")
    except (OSError, json.JSONDecodeError) as e:
        raise RuntimeError(str(e)) from e
    finally:
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _verify_hook_trust(m: Machine, script: Path) -> Result | None:
    if not shutil.which("codex"):
        return (SKIP, "找不到 codex 命令，未校验 project_memory.py 的信任状态")
    try:
        hooks = _list_codex_hooks(m)
    except RuntimeError as e:
        return (FAIL, f"校验 project_memory.py hook 信任状态失败：{e}")
    hooks_path = (m.codex_home / "hooks.json").resolve()
    matched = [
        h for h in hooks
        if isinstance(h, dict)
        and h.get("eventName") == "sessionStart"
        and h.get("sourcePath")
        and Path(h["sourcePath"]).resolve() == hooks_path
        and _is_our_handler(h, script)
    ]
    if not matched:
        return (ACTION, "Codex 未加载 project_memory.py hook，请检查 hooks.json 或打开 codex 输入 /hooks 确认")
    hook = matched[0]
    if not hook.get("enabled", True):
        return (ACTION, "project_memory.py hook 在 Codex 中已被禁用，请打开 codex 输入 /hooks 启用")
    status = hook.get("trustStatus")
    if status == "trusted":
        return None
    if status == "modified":
        return (ACTION, "project_memory.py hook 定义或位置已变化，请打开 codex 输入 /hooks 重新信任")
    return (ACTION, "project_memory.py hook 尚未信任，请打开 codex 输入 /hooks 审核并信任")


def memory(m: Machine, apply: bool) -> list[Result]:
    results: list[Result] = []
    script = m.codex_home / "hooks" / HOOK_FILENAME
    src = (MEMORY_DIR / HOOK_FILENAME).read_text(encoding="utf-8")

    path, data, hooks_changed, _ = _hooks_json_with(m, _hook_entry(script))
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
    new = upsert_block(_LEGACY_RULES_RE.sub("\n", text), MEMORY_RULES_TAG, rules, note=MEMORY_RULES_NOTE)
    if new != text:
        results.append((FIX, "全局 AGENTS.md 写入 Codex 记忆读写规则"))
        if apply:
            write_if_changed(agents, new)

    if not hooks_changed:
        trust = _verify_hook_trust(m, script)
        if trust:
            if not results and trust[0] == SKIP:
                return [(OK, "项目记忆 hook 文件与读写规则已就位"), trust]
            results.append(trust)

    return results or [(OK, "项目记忆 hook（已信任）与读写规则已就位")]


# ---------- 全局表达风格规则与 override 遮蔽检查 ----------

def reporting(m: Machine, apply: bool) -> list[Result]:
    agents = m.codex_home / "AGENTS.md"
    text = agents.read_text(encoding="utf-8") if agents.exists() else ""
    body = (RULES_DIR / "reporting.md").read_text(encoding="utf-8")
    new = upsert_block(text, REPORTING_RULES_TAG, body, note=REPORTING_RULES_NOTE)
    if new == text:
        return [(OK, "全局 AGENTS.md 表达风格规则已就位")]
    if apply:
        write_if_changed(agents, new)
    return [(FIX, "全局 AGENTS.md 写入表达风格规则")]


def agents_override(m: Machine) -> list[Result]:
    override = m.codex_home / "AGENTS.override.md"
    if override.is_file() and override.read_text(encoding="utf-8").strip():
        return [(ACTION, f"{override} 非空，会遮蔽全局 AGENTS.md（导致记忆规则与表达风格不生效）；请合并内容后移除或清空该文件")]
    return []
