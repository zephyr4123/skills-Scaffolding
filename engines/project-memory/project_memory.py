#!/usr/bin/env python3
"""SessionStart hook：把当前项目的 .memory/MEMORY.md 索引注入会话上下文。

供没有可指向项目目录的原生记忆的引擎使用（Codex、Antigravity）；Claude Code 用自带的自动记忆，不走这里。
SessionStart hook 是这些引擎把某个文件内容确定性放进上下文的通道。
读写规则由各引擎的全局指令提供，这里只负责「本项目记忆在哪、索引是什么」。

核心逻辑（定位项目根、生成上下文）与引擎无关；各引擎只在 hook 的输入输出协议上不同，
由调用方用 --engine 显式指定，见 PROTOCOLS。

须兼容 Python 3.9：hook 由引擎进程按自己的 PATH 调用 python3，可能是系统自带的旧版本
（如从 Dock 启动、未继承 shell PATH 的 App），而不是运行 install.py 的那个解释器。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MEMORY_DIRNAME = ".memory"
INDEX_FILENAME = "MEMORY.md"
# 与 Claude Code 一致：索引只注入前 200 行，逼索引保持精简
MAX_INDEX_LINES = 200


def find_project_root(cwd: Path, home: Path) -> Path:
    """从 cwd 向上找最近的含 .memory/ 或 .git 的目录，找不到就用 cwd。

    向上查找止于 home（不含 home）：否则 ~/.memory 会变成所有无 git 目录
    共享的一份记忆，破坏项目隔离。
    """
    for d in (cwd, *cwd.parents):
        if d == home and d != cwd:
            break
        if (d / MEMORY_DIRNAME).is_dir() or (d / ".git").exists():
            return d
    return cwd


def build_context(root: Path) -> str:
    mem_dir = root / MEMORY_DIRNAME
    index = mem_dir / INDEX_FILENAME
    lines = [
        "# 项目记忆",
        f"记忆目录：{mem_dir}/（读写规则见全局指令中的「项目记忆」一节）",
        "",
    ]
    if not index.is_file():
        lines.append("（本项目还没有记忆。需要写入时创建该目录和 MEMORY.md。）")
        return "\n".join(lines)

    index_lines = index.read_text(encoding="utf-8").splitlines()
    lines.append("## MEMORY.md")
    lines.extend(index_lines[:MAX_INDEX_LINES])
    if len(index_lines) > MAX_INDEX_LINES:
        lines.append(
            f"…（MEMORY.md 共 {len(index_lines)} 行，只注入了前 {MAX_INDEX_LINES} 行；"
            "请把索引精简到 200 行以内）"
        )
    return "\n".join(lines)


# ---------- 各引擎的 hook 协议 ----------

@dataclass(frozen=True)
class Protocol:
    session_cwd: Callable[[dict], str | None]  # 从 stdin 载荷取会话目录；取不到返回 None
    render: Callable[[str], dict]              # 上下文 → stdout 载荷
    empty: str                                 # 不注入时写到 stdout 的内容


def _codex_cwd(payload: dict) -> str | None:
    # Codex 以会话目录作为 hook 进程的工作目录，载荷缺 cwd 时退回进程目录
    return payload.get("cwd") or os.getcwd()


def _antigravity_cwd(payload: dict) -> str | None:
    # Antigravity 以 hooks.json 所在目录作为 hook 进程的工作目录，进程目录不是会话目录，不能作为退路
    workspaces = payload.get("workspacePaths") or [None]
    return payload.get("cwd") or workspaces[0]


PROTOCOLS = {
    "codex": Protocol(
        session_cwd=_codex_cwd,
        render=lambda ctx: {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx}},
        empty="",
    ),
    "antigravity": Protocol(
        session_cwd=_antigravity_cwd,
        # 输出按 protojson 严格解析，多一个键整段作废
        render=lambda ctx: {"injectSteps": [{"systemMessage": {"systemMessage": ctx}}]},
        empty="{}",
    ),
}


def main(argv: list[str], stdin, stdout, stderr, home: Path) -> int:
    parser = argparse.ArgumentParser(description="注入项目记忆索引")
    parser.add_argument("--engine", choices=PROTOCOLS, required=True)
    protocol = PROTOCOLS[parser.parse_args(argv).engine]

    try:
        payload = json.load(stdin)
    except json.JSONDecodeError:
        payload = {}
    cwd = protocol.session_cwd(payload if isinstance(payload, dict) else {})

    # 失败放行：记忆注入不了不该阻断会话，但要留下能定位的信息
    if not cwd:
        print("[project-memory] 载荷里没有会话目录，未注入", file=stderr)
        stdout.write(protocol.empty)
        return 0
    try:
        context = build_context(find_project_root(Path(cwd).resolve(), home.resolve()))
    except OSError as e:
        print(f"[project-memory] 注入失败 cwd={cwd} error={e!r}", file=stderr)
        stdout.write(protocol.empty)
        return 0

    print(json.dumps(protocol.render(context), ensure_ascii=False), file=stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin, sys.stdout, sys.stderr, Path.home()))
