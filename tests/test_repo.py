"""仓库完整性门禁：CI 上跑，机器能查的规矩不留给人查。"""

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import common  # noqa: E402
import install  # noqa: E402

MEMORY_TYPES = {"user", "feedback", "project", "reference"}
# 重构时删掉的东西：任何地方再提到它们，就是过期文档
RETIRED = [
    "zephyr-coding-standards", "zephyr-quality-discipline", "superpowers",
    "scaffold/", "GUIDE.md", "HABITS.md", "build-agents-md", "build-codex-manifest",
    "preflight.sh", "install.sh", ".codex-plugin", "zephyr-workflow-orchestration",
    "engines/codex", "CODEX_DIR", "engines/antigravity/reporting.md",
]


class SkillsTest(unittest.TestCase):
    def test_every_skill_declares_valid_engines(self):
        for name, skill in common.repo_skills().items():
            text = (skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertRegex(text, r"(?m)^engines:\s*\[.+\]\s*$", f"{name} 缺 engines 字段")
            self.assertLessEqual(common.skill_engines(skill), set(common.ENGINES), f"{name} 的 engines 有未知取值")

    def test_engines_sharing_a_skill_root_are_declared_together(self):
        # 链进共用根的 skill 对读该根的所有引擎都可见，只声明其中一部分的写法无法兑现
        for name, skill in common.repo_skills().items():
            declared = common.skill_engines(skill)
            for root, readers in common.SKILL_ROOTS.items():
                shared = declared & set(readers)
                self.assertIn(shared, (set(), set(readers)), f"{name}：{root} 由 {readers} 共同读取，须一并声明")


class AdapterBoundaryTest(unittest.TestCase):
    """引擎适配器的边界由测试强制：一个引擎一个模块，引擎模块之间互不引用。"""

    SHARED = {"adapters.plugin_cli"}  # Claude Code 与 Codex 共用的插件安装流程，不是引擎模块

    def test_every_engine_has_exactly_one_adapter(self):
        self.assertEqual(set(install.ADAPTERS), set(common.ENGINES))
        for engine, adapter in install.ADAPTERS.items():
            self.assertTrue(adapter.LABEL and callable(adapter.install) and callable(adapter.uninstall), engine)

    def test_engine_adapters_do_not_import_each_other(self):
        for adapter in install.ADAPTERS.values():
            path = Path(adapter.__file__)
            imported = set()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module == "adapters":
                    imported |= {f"adapters.{a.name}" for a in node.names}
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module)
                elif isinstance(node, ast.Import):
                    imported |= {a.name for a in node.names}
            own = {m for m in imported if m.startswith("adapters")}
            self.assertLessEqual(own, self.SHARED, f"{path.name} 引用了其他适配器模块：{own - self.SHARED}")


class SeedTest(unittest.TestCase):
    seed_mem = common.SEED_DIR / "memory"

    def test_seed_memories_have_claude_format(self):
        files = [p for p in self.seed_mem.glob("*.md") if p.name != "MEMORY.md"]
        self.assertTrue(files)
        for p in files:
            fields, body = common.split_frontmatter(p.read_text(encoding="utf-8"))
            self.assertEqual(fields.get("name"), p.stem, p.name)
            self.assertTrue(fields.get("description"), p.name)
            self.assertIn(fields.get("metadata", {}).get("type"), MEMORY_TYPES, p.name)
            self.assertTrue(body.strip(), p.name)

    def test_index_and_files_match_one_to_one(self):
        index = (self.seed_mem / "MEMORY.md").read_text(encoding="utf-8")
        linked = set(re.findall(r"\(([^)]+\.md)\)", index))
        files = {p.name for p in self.seed_mem.glob("*.md") if p.name != "MEMORY.md"}
        self.assertEqual(linked, files)

    def test_seeds_carry_no_local_paths(self):
        # 种子会随各项目提交，其中不少是公开仓库；工具自己的目录（~/.claude 等）除外
        for p in [*self.seed_mem.glob("*.md"), common.SEED_DIR / "redlines.md"]:
            self.assertEqual(re.findall(r"/Users/\S+|/home/\S+|~/(?!\.)\S+", p.read_text(encoding="utf-8")), [], p.name)

    def test_redlines_fit_the_entry_file_budget(self):
        # Claude 官方建议入口文件 200 行以内，太长遵守度下降
        lines = (common.SEED_DIR / "redlines.md").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 200)

    def test_shared_rules_are_plain_markdown(self):
        # 跨引擎共享规则只存纯正文，各引擎的元数据头（如 Antigravity 的 trigger）由适配器按需包装
        reporting = common.RULES_DIR / "reporting.md"
        self.assertTrue(reporting.is_file())
        fields, body = common.split_frontmatter(reporting.read_text(encoding="utf-8"))
        self.assertEqual(fields, {})
        self.assertTrue(body.strip().startswith("## 表达风格"))


class NoStaleReferencesTest(unittest.TestCase):
    def test_retired_names_are_gone(self):
        hits = []
        for p in common.REPO.rglob("*"):
            rel = p.relative_to(common.REPO)
            if not p.is_file() or rel.parts[0] in (".git", "tests") or p.suffix in (".pyc", ".png", ".svg"):
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            hits += [f"{rel}: {word}" for word in RETIRED if word in text]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
