#!/usr/bin/env python3
"""机器层安装：每台机器跑一次，按探测到的引擎各装各的。可重复执行，只补缺。

  skill        按 skill 根链接：~/.claude/skills 供 Claude Code；~/.agents/skills 供 Codex 与 Antigravity 共用
  各引擎适配   scripts/adapters/ 下一个引擎一个模块，互不引用：
    Claude Code  第三方插件、MCP（user scope）；自带的自动记忆保持开启，不动
    Codex        第三方插件、上下文窗口 100 万、自动压缩 400K、项目文档上限 64 KiB、关原生 memories、项目记忆 SessionStart hook、全局 AGENTS.md 记忆读写与表达风格规则
    Antigravity  自有插件 ~/.gemini/config/plugins/skills-scaffolding（记忆读写规则 + 表达风格规则 + 项目记忆 SessionStart hook）与自动压缩阈值

用法：
  python3 scripts/install.py                       安装 / 补缺（本机探测到的全部引擎）
  python3 scripts/install.py --engine antigravity  只处理指定引擎（可重复）
  python3 scripts/install.py --check               只读体检：列出缺口，有缺口退出码 1
  python3 scripts/install.py --uninstall           撤掉本脚本装的 skill 链接与各引擎组件
"""

import argparse
import json
import os
import sys
from pathlib import Path

from adapters import antigravity, claude_code, codex
from common import (
    ACTION, FAIL, FIX, OK, SKILL_ROOTS, SKILLS_DIR, SKIP, Machine, Result, detect_engines, print_results,
    repo_skills, skill_engines,
)

# 引擎名 → 适配器；与 common.ENGINES 一一对应（测试校验）
ADAPTERS = {"claude-code": claude_code, "codex": codex, "antigravity": antigravity}


# ---------- skill 链接（按根，不按引擎）----------

def skill_roots(m: Machine, engines: list[str]) -> dict[Path, tuple[str, ...]]:
    """本次要处理的 skill 根 → 读取它的全部引擎；同一个根只处理一次。"""
    return {m.home / rel: readers for rel, readers in SKILL_ROOTS.items() if set(readers) & set(engines)}


def _points_into(link: Path, base: Path) -> bool:
    target = Path(os.readlink(link))
    if not target.is_absolute():
        target = link.parent / target
    return os.path.normpath(target).startswith(os.path.normpath(base) + os.sep)


def link_skills(root: Path, readers: tuple[str, ...], apply: bool) -> list[Result]:
    wanted = {n: d for n, d in repo_skills().items() if skill_engines(d) & set(readers)}
    results: list[Result] = []
    for name, src in wanted.items():
        dest = root / name
        if dest.is_symlink() and os.readlink(dest) == str(src):
            continue
        if dest.exists() and not dest.is_symlink():
            results.append((SKIP, f"{name}：本机已有同名真实目录，不接管"))
            continue
        results.append((FIX, f"链接 skill {name}"))
        if apply:
            root.mkdir(parents=True, exist_ok=True)
            if dest.is_symlink():
                dest.unlink()
            dest.symlink_to(src)
    # 仓库里删掉或改成别的引擎专属的 skill，留在 skill 根里的链接要清掉，否则模型会看到失效的 skill
    if root.is_dir():
        for p in sorted(root.iterdir()):
            if p.is_symlink() and p.name not in wanted and _points_into(p, SKILLS_DIR):
                results.append((FIX, f"移除已不适用的 skill 链接 {p.name}"))
                if apply:
                    p.unlink()
    if not any(level == FIX for level, _ in results):
        results.append((OK, f"{len(wanted)} 个 skill 已链接进 {root}"))
    return results


def unlink_skills(root: Path) -> list[Result]:
    results = []
    if root.is_dir():
        for p in sorted(root.iterdir()):
            if p.is_symlink() and _points_into(p, SKILLS_DIR):
                p.unlink()
                results.append((FIX, f"移除 skill 链接 {p.name}"))
    return results


# ---------- 入口 ----------

def skill_steps(m: Machine, engines: list[str], detected: list[str], uninstall: bool, apply: bool):
    """逐个 skill 根产出 (标题, 结果)。共用根只有在本机读它的引擎全部被卸载时才撤链接。"""
    for root, readers in skill_roots(m, engines).items():
        title = "skill（" + "、".join(ADAPTERS[e].LABEL for e in readers) + "）"
        if not uninstall:
            yield title, link_skills(root, readers, apply)
            continue
        remaining = [e for e in readers if e in detected and e not in engines]
        if remaining:
            labels = "、".join(ADAPTERS[e].LABEL for e in remaining)
            yield title, [(SKIP, f"{root} 仍被 {labels} 读取，保留其中的 skill 链接")]
        else:
            yield title, unlink_skills(root)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="skills-scaffolding 机器层安装")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只读体检，有缺口退出码 1")
    mode.add_argument("--uninstall", action="store_true", help="撤掉 skill 链接与各引擎组件")
    parser.add_argument("--engine", action="append", choices=list(ADAPTERS), help="只处理指定引擎，可重复；默认本机探测到的全部")
    args = parser.parse_args(argv)

    m = Machine.from_env()
    detected = detect_engines(m)
    for engine in sorted(set(args.engine or []) - set(detected)):
        print(f"本机没检测到 {ADAPTERS[engine].LABEL}，跳过。")
    engines = [e for e in detected if not args.engine or e in args.engine]
    if not engines:
        print("没有可处理的引擎：装好 Claude Code、Codex 或 Antigravity 中的至少一个后重跑。")
        return 1

    apply = not args.check
    all_results: list[Result] = []

    def report(title: str, results: list[Result]) -> None:
        # 逐段即时输出：装插件可能要几分钟，不等全部跑完才显示
        print(f"== {title} ==")
        print_results(results, apply)
        all_results.extend(results)

    try:
        for title, results in skill_steps(m, engines, detected, args.uninstall, apply):
            report(title, results)
        for engine in engines:
            adapter = ADAPTERS[engine]
            report(adapter.LABEL, adapter.uninstall(m) if args.uninstall else adapter.install(m, apply))
    except json.JSONDecodeError as e:
        print(f"✗ 某个 JSON 配置文件格式不对，已停止，未写入半截内容：{e}", file=sys.stderr)
        return 1

    gaps = [msg for level, msg in all_results if level == FIX]
    failed = [msg for level, msg in all_results if level == FAIL]
    actions = [msg for level, msg in all_results if level == ACTION]
    print()
    if args.check:
        parts = [
            f"{n} 处{label}"
            for n, label in ((len(gaps), "缺口"), (len(failed), "失败"), (len(actions), "需手动处理"))
            if n
        ]
        print(f"体检结果：{'、'.join(parts)}" if parts else "体检通过，环境完整。")
        return 1 if parts else 0
    for msg in actions:
        print(f"⚠️ 还需要你手动完成：{msg}")
    if gaps or failed:
        print(f"完成：{len(gaps)} 处改动、{len(failed)} 处失败。")
    elif actions:
        print("无需修改文件，完成以上手动步骤后即生效。")
    else:
        print("已是最新，无改动。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
