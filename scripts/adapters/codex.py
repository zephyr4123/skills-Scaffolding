"""Codex 适配：第三方插件、config.toml、项目记忆 SessionStart hook、全局 AGENTS.md 中的记忆读写与跨引擎共享规则。

Codex 只自动加载 AGENTS.md 且不支持 include，项目记忆索引经 SessionStart hook 注入；
hook 脚本与读写规则取自 engines/project-memory/，常驻规则取自跨引擎共享的 engines/rules/。
"""

import copy
import json
import os
import re
import selectors
import shlex
import shutil
import subprocess
import time
import tomllib
from pathlib import Path

from adapters.plugin_cli import PluginCli, install_plugins
from common import (
    ACTION, FAIL, FIX, MEMORY_DIR, OK, RULES_DIR, SHARED_RULES, SKIP, Machine, Result,
    read_block, remove_block, upsert_block, write_if_changed,
)

LABEL = "Codex"
HOOK_FILENAME = "project_memory.py"
MEMORY_RULES_TAG = "skills-scaffolding:codex-memory-rules"
MEMORY_RULES_NOTE = "由 skills-scaffolding/scripts/install.py 写入：改源文件 engines/project-memory/memory-rules.md 后重装，不要直接改这里"
# 早期研究版（codex-memory-research）用的区块标记，装新版时顺手清掉
_LEGACY_RULES_RE = re.compile(r"\n*<!-- codex-memory:begin.*?<!-- codex-memory:end -->\n?", re.S)
_OWNED_HOOK_MARKER = "SessionStart hook：把当前项目的 .memory/MEMORY.md 索引注入会话上下文"
_PYTHON_BIN_RE = re.compile(r"^python(3(\.\d+)?)?$")
_PYTHON_FLAGS = {"-I", "-B", "-E", "-s", "-S", "-u", "-O", "-OO"}

CONTEXT_WINDOW = 1000000          # 写满 100 万，实际生效多少由 Codex 按模型上限自己截
AUTO_COMPACT_LIMIT = 400000       # 与 Claude Code、Antigravity 的 400K 自动压缩阈值对齐
PROJECT_DOC_MAX_BYTES = 65536     # Codex 默认 32 KiB 会截断较长项目 AGENTS.md；用户已自定时不覆盖
HOOK_QUERY_TIMEOUT = 10


def _write_user_file(path: Path, text: str) -> bool:
    """写入用户配置文件；若是符号链接（如指向 dotfiles 仓库），写入其指向文件而不破坏链接。"""
    target = path.resolve() if path.is_symlink() else path
    return write_if_changed(target, text)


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
        + shared_rules(m, apply)
        + agents_override(m)
    )


def uninstall(m: Machine) -> list[Result]:
    results: list[Result] = []
    path, data, changed, shifted = _hooks_json_with(m, None)
    if changed:
        _write_user_file(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        results.append((FIX, "hooks.json 移除项目记忆 hook"))
        if shifted:
            results.append((ACTION, "hooks.json 中后续 SessionStart hook 位置前移，请在 codex 中输入 /hooks 重新确认其余 hook 的信任状态"))
    script = m.codex_home / "hooks" / HOOK_FILENAME
    if script.exists() or script.is_symlink():
        src = (MEMORY_DIR / HOOK_FILENAME).read_text(encoding="utf-8")
        content = script.read_text(encoding="utf-8", errors="ignore") if (script.is_file() and not script.is_symlink()) else ""
        if not script.is_symlink() and (content == src or _OWNED_HOOK_MARKER in content):
            script.unlink()
            results.append((FIX, f"删除 {script}"))
            try:
                script.parent.rmdir()  # 只在空目录时成功，不碰用户自己放的 hook
            except OSError:
                pass
        else:
            results.append((SKIP, f"{script} 不属于本脚手架，保留不删"))
    agents = m.codex_home / "AGENTS.md"
    if agents.exists():
        original = agents.read_text(encoding="utf-8")
        text = original
        tags = [(MEMORY_RULES_TAG, "记忆读写规则")] + [(r.codex_tag, r.label) for r in SHARED_RULES]
        for tag, label in tags:
            if read_block(text, tag):
                text = remove_block(text, tag)
                results.append((FIX, f"全局 AGENTS.md 移除{label}"))
        if text != original:
            _write_user_file(agents, text)
    return results


# ---------- config.toml：解析确认 → 结构感知编辑 → 写前语义复核 ----------

def config(m: Machine, apply: bool) -> list[Result]:
    path = m.codex_home / "config.toml"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        before = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return [(FAIL, f"config.toml 语法有误，未修改：{e}")]

    expected = copy.deepcopy(before)
    new = text
    changes: list[str] = []

    if before.get("model_context_window") != CONTEXT_WINDOW:
        new = _set_top_level_key(new, "model_context_window", str(CONTEXT_WINDOW))
        expected["model_context_window"] = CONTEXT_WINDOW
        changes.append(f"model_context_window = {CONTEXT_WINDOW}")

    if before.get("model_auto_compact_token_limit") != AUTO_COMPACT_LIMIT:
        new = _set_top_level_key(new, "model_auto_compact_token_limit", str(AUTO_COMPACT_LIMIT))
        expected["model_auto_compact_token_limit"] = AUTO_COMPACT_LIMIT
        changes.append(f"model_auto_compact_token_limit = {AUTO_COMPACT_LIMIT}")

    if "project_doc_max_bytes" not in before:
        new = _set_top_level_key(new, "project_doc_max_bytes", str(PROJECT_DOC_MAX_BYTES))
        expected["project_doc_max_bytes"] = PROJECT_DOC_MAX_BYTES
        changes.append(f"project_doc_max_bytes = {PROJECT_DOC_MAX_BYTES}")

    features = before.get("features")
    if not (isinstance(features, dict) and features.get("memories") is False):
        if features is not None and not isinstance(features, dict):
            return [(FAIL, "config.toml 中 features 不是表结构，无法自动设置 memories = false")]
        new = _set_table_key(new, "features", "memories", "false")
        expected.setdefault("features", {})["memories"] = False
        changes.append("[features] memories = false")

    if not changes:
        return [(OK, "config.toml：上下文窗口 100 万、自动压缩 400K、项目文档上限已配置、原生 memories 已关闭")]

    # 写入前用标准库复解析并比对全量语义：杜绝重复键、语法损坏或把配置插进多行字符串
    try:
        after = tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        after = None
    if after != expected:
        return [(FAIL, f"config.toml 使用了内联表或点分键等结构，无法安全自动修改，请手动设置：{'、'.join(changes)}")]

    if apply:
        _write_user_file(path, new)
    return [(FIX, "config.toml：" + "、".join(changes))]


def _toml_scan_lines(lines: list[str]) -> list[tuple[bool, bool]]:
    """逐行扫描 TOML，返回每行的 (行首是否处于多行字符串内, 是否为表头行)。"""
    result: list[tuple[bool, bool]] = []
    delim: str | None = None
    for line in lines:
        started_in_ml = delim is not None
        is_header = not started_in_ml and line.lstrip(" \t").startswith("[")
        i, n = 0, len(line)
        while i < n:
            if delim is not None:
                if delim == '"""' and line[i] == "\\":
                    i += 2
                    continue
                if line.startswith(delim, i) and not (i + 3 < n and line[i + 3] == delim[0]):
                    i += 3
                    delim = None
                    continue
                i += 1
                continue
            ch = line[i]
            if ch == "#":
                break
            if line.startswith('"""', i):
                delim = '"""'
                i += 3
            elif line.startswith("'''", i):
                delim = "'''"
                i += 3
            elif ch == '"':
                i += 1
                while i < n and line[i] != '"':
                    i += 2 if line[i] == "\\" else 1
                i += 1
            elif ch == "'":
                i += 1
                while i < n and line[i] != "'":
                    i += 1
                i += 1
            else:
                i += 1
        result.append((started_in_ml, is_header))
    return result


def _key_re(key: str) -> re.Pattern:
    k = re.escape(key)
    return re.compile(rf"""^\s*(?:{k}|"{k}"|'{k}')\s*=""")


def _set_top_level_key(text: str, key: str, value: str) -> str:
    lines = text.splitlines(keepends=True)
    scanned = _toml_scan_lines(lines)
    first_table = next((i for i, (_, is_hdr) in enumerate(scanned) if is_hdr), len(lines))
    pat = _key_re(key)
    for i in range(first_table):
        if not scanned[i][0] and pat.match(lines[i]):
            lines[i] = f"{key} = {value}\n"
            return "".join(lines)
    # 顶层键必须写在第一个表头之前，否则会被 TOML 归进那张表
    at = first_table
    while at > 0 and not scanned[at - 1][0] and not lines[at - 1].strip():
        at -= 1
    if at > 0 and not lines[at - 1].endswith("\n"):
        lines[at - 1] += "\n"
    lines.insert(at, f"{key} = {value}\n")
    return "".join(lines)


def _set_table_key(text: str, table: str, key: str, value: str) -> str:
    lines = text.splitlines(keepends=True)
    scanned = _toml_scan_lines(lines)
    t = re.escape(table)
    header = re.compile(rf"""^\s*\[\s*(?:{t}|"{t}"|'{t}')\s*\]\s*(#.*)?$""")
    start = next(
        (i for i, (in_ml, is_hdr) in enumerate(scanned) if is_hdr and not in_ml and header.match(lines[i].rstrip("\n"))),
        None,
    )
    if start is None:
        base = text.rstrip("\n")
        return (base + "\n\n" if base else "") + f"[{table}]\n{key} = {value}\n"
    end = next((i for i in range(start + 1, len(lines)) if scanned[i][1]), len(lines))
    pat = _key_re(key)
    for i in range(start + 1, end):
        if not scanned[i][0] and pat.match(lines[i]):
            lines[i] = f"{key} = {value}\n"
            return "".join(lines)
    if not lines[start].endswith("\n"):
        lines[start] += "\n"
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
    """按受管命令结构精确识别本脚手架的 hook：command 类型、python 调用目标脚本且带 --engine codex。"""
    kind = handler.get("type") if "type" in handler else handler.get("handlerType")
    if kind != "command":
        return False
    command = handler.get("command")
    if not isinstance(command, str):
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if not tokens or not _PYTHON_BIN_RE.match(Path(tokens[0]).name):
        return False
    i = 1
    while i < len(tokens) and tokens[i] in _PYTHON_FLAGS:
        i += 1
    if i >= len(tokens):
        return False
    try:
        if Path(tokens[i]).expanduser().resolve() != script.resolve():
            return False
    except (OSError, RuntimeError):
        return False
    rest = tokens[i + 1:]
    return any(
        (tok == "--engine" and idx + 1 < len(rest) and rest[idx + 1] == "codex") or tok == "--engine=codex"
        for idx, tok in enumerate(rest)
    )


def _hooks_json_with(m: Machine, entry: dict | None) -> tuple[Path, dict, bool, bool]:
    """返回 (hooks.json 路径, 更新后的数据, 是否有改动, 卸载时是否导致后续用户组下标前移)。

    Codex 按 SessionStart 数组下标记录信任哈希：
    - 更新时原位替换，不把已存在的受管组挪到末尾，避免打乱用户后续新增的 hook 信任；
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
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        init_req = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"clientInfo": {"name": "skills-scaffolding", "version": "1.0"}},
        }) + "\n"
        list_reqs = "".join(json.dumps(msg) + "\n" for msg in (
            {"jsonrpc": "2.0", "method": "initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "hooks/list", "params": {}},
        ))
        proc.stdin.write(init_req.encode("utf-8"))
        proc.stdin.flush()

        deadline = time.monotonic() + HOOK_QUERY_TIMEOUT
        out_buf = bytearray()
        err_tail = bytearray()
        sent_list = False
        out_fd = proc.stdout.fileno()
        err_fd = proc.stderr.fileno()

        # 同时排空 stdout 与 stderr，防止开启详细日志（如 RUST_LOG=trace）时 stderr 管道写满导致死锁
        with selectors.DefaultSelector() as sel:
            sel.register(out_fd, selectors.EVENT_READ, "out")
            sel.register(err_fd, selectors.EVENT_READ, "err")
            while sel.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError(f"codex app-server hooks/list 超时（>{HOOK_QUERY_TIMEOUT}s）")
                for key, _ in sel.select(remaining):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        sel.unregister(key.fd)
                        if key.data == "out":
                            break
                        continue
                    if key.data == "err":
                        err_tail.extend(chunk)
                        if len(err_tail) > 4096:
                            del err_tail[:-4096]
                        continue
                    out_buf.extend(chunk)
                    while b"\n" in out_buf:
                        raw_line, _, rest = out_buf.partition(b"\n")
                        out_buf = bytearray(rest)
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        msg = json.loads(line)
                        if msg.get("id") == 1 and not sent_list:
                            if "error" in msg:
                                err = msg["error"]
                                raise RuntimeError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
                            sent_list = True
                            proc.stdin.write(list_reqs.encode("utf-8"))
                            proc.stdin.flush()
                            continue
                        if msg.get("id") != 2:
                            continue
                        if "error" in msg:
                            err = msg["error"]
                            raise RuntimeError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
                        data = msg.get("result", {}).get("data")
                        if not isinstance(data, list):
                            raise RuntimeError("hooks/list 返回格式缺少 data 列表")
                        return [h for entry in data if isinstance(entry, dict) for h in entry.get("hooks", [])]
                else:
                    continue
                break
        stderr = err_tail.decode("utf-8", errors="replace").strip()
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
            _write_user_file(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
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
            _write_user_file(agents, new)

    if not hooks_changed:
        trust = _verify_hook_trust(m, script)
        if trust:
            if not results and trust[0] == SKIP:
                return [(OK, "项目记忆 hook 文件与读写规则已就位"), trust]
            results.append(trust)

    return results or [(OK, "项目记忆 hook（已信任）与读写规则已就位")]


# ---------- 跨引擎共享常驻规则与 override 遮蔽检查 ----------

def shared_rules(m: Machine, apply: bool) -> list[Result]:
    agents = m.codex_home / "AGENTS.md"
    original = agents.read_text(encoding="utf-8") if agents.exists() else ""
    text = original
    results: list[Result] = []
    for rule in SHARED_RULES:
        body = (RULES_DIR / rule.filename).read_text(encoding="utf-8")
        note = f"由 skills-scaffolding/scripts/install.py 写入：改源文件 engines/rules/{rule.filename} 后重装，不要直接改这里"
        updated = upsert_block(text, rule.codex_tag, body, note=note)
        if updated != text:
            results.append((FIX, f"全局 AGENTS.md 写入{rule.label}"))
            text = updated
    if text != original and apply:
        _write_user_file(agents, text)
    return results or [(OK, f"全局 AGENTS.md 共享规则已就位（{len(SHARED_RULES)} 份）")]


def agents_override(m: Machine) -> list[Result]:
    override = m.codex_home / "AGENTS.override.md"
    if override.is_file() and override.read_text(encoding="utf-8").strip():
        return [(ACTION, f"{override} 非空，会遮蔽全局 AGENTS.md（导致记忆规则与共享规则不生效）；请合并内容后移除或清空该文件")]
    return []
