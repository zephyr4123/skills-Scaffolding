"""install.py 与各引擎适配器单测：全部跑在临时家目录上，验证可重复执行、保留用户已有配置、能撤销。"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import common  # noqa: E402
import install  # noqa: E402
from adapters import antigravity, claude_code, codex, plugin_cli  # noqa: E402

USER_HOOKS = {
    "hooks": {
        "PostToolUse": [{"matcher": "", "hooks": [{"type": "command", "command": "python3 /x/collect.py"}]}],
        "SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": "bash /x/update.sh"}]}],
    }
}
USER_TOML = """model = "gpt-6-astra"
model_reasoning_effort = "low"
model_context_window = 272000

[features]
js_repl = false
memories = true

[mcp_servers.node_repl]
command = "node"
"""
LEGACY_RULES = "<!-- codex-memory:begin 旧的研究版 -->\n## 项目记忆\n旧规则\n<!-- codex-memory:end -->\n"


def changed(results):
    return [msg for level, msg in results if level == common.FIX]


class MachineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.m = common.Machine(home=Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()


class LinkSkillsTest(MachineCase):
    CLAUDE = (".claude/skills", ("claude-code",))
    AGENTS = (".agents/skills", ("codex", "antigravity"))

    def link(self, root_spec, apply=True):
        rel, readers = root_spec
        return install.link_skills(self.m.home / rel, readers, apply=apply)

    def expected(self, readers):
        return {n for n, d in common.repo_skills().items() if common.skill_engines(d) & set(readers)}

    def test_links_only_skills_for_the_root_readers(self):
        self.link(self.AGENTS)
        linked = {p.name for p in (self.m.home / ".agents/skills").iterdir() if p.is_symlink()}
        self.assertEqual(linked, self.expected(self.AGENTS[1]))
        self.assertLess(len(linked), len(common.repo_skills()))  # 确有 Claude 专属 skill 被过滤

    def test_shared_root_is_processed_once_for_either_engine(self):
        for engines in (["codex"], ["antigravity"], ["codex", "antigravity"]):
            roots = install.skill_roots(self.m, engines)
            self.assertEqual(roots, {self.m.home / ".agents/skills": ("codex", "antigravity")}, engines)

    def test_check_mode_changes_nothing(self):
        self.assertTrue(changed(self.link(self.CLAUDE, apply=False)))
        self.assertFalse((self.m.home / ".claude/skills").exists())

    def test_real_dir_and_foreign_links_are_left_alone(self):
        root = self.m.home / ".claude/skills"
        name = sorted(self.expected(self.CLAUDE[1]))[0]
        (root / name).mkdir(parents=True)
        (root / "someone-else").symlink_to(self.m.home)
        self.link(self.CLAUDE)
        self.assertFalse((root / name).is_symlink())
        self.assertEqual(os.readlink(root / "someone-else"), str(self.m.home))

    def test_links_to_removed_skills_are_cleaned(self):
        root = self.m.home / ".claude/skills"
        root.mkdir(parents=True)
        (root / "zephyr-coding-standards").symlink_to(common.SKILLS_DIR / "general" / "zephyr-coding-standards")
        self.link(self.CLAUDE)
        self.assertFalse((root / "zephyr-coding-standards").is_symlink())

    def test_second_run_is_noop(self):
        self.link(self.CLAUDE)
        self.assertEqual(changed(self.link(self.CLAUDE)), [])


class CodexConfigTest(MachineCase):
    def config(self):
        return (self.m.codex_home / "config.toml").read_text(encoding="utf-8")

    def test_sets_context_window_auto_compact_doc_limit_and_disables_memories_keeping_the_rest(self):
        self.m.codex_home.mkdir()
        (self.m.codex_home / "config.toml").write_text(
            "model_auto_compact_token_limit = 900000\n" + USER_TOML, encoding="utf-8"
        )
        codex.config(self.m, apply=True)
        text = self.config()
        parsed = tomllib.loads(text)
        self.assertEqual(parsed["model_context_window"], 1000000)
        self.assertEqual(parsed["model_auto_compact_token_limit"], 400000)
        self.assertEqual(parsed["project_doc_max_bytes"], 65536)
        self.assertIs(parsed["features"]["memories"], False)
        self.assertIs(parsed["features"]["js_repl"], False)
        self.assertEqual(parsed["mcp_servers"]["node_repl"]["command"], "node")
        self.assertNotIn("272000", text)
        self.assertNotIn("900000", text)

    def test_preserves_user_custom_project_doc_max_bytes_including_quoted_key(self):
        self.m.codex_home.mkdir()
        (self.m.codex_home / "config.toml").write_text(
            '"project_doc_max_bytes" = 131072\n' + USER_TOML, encoding="utf-8"
        )
        res = codex.config(self.m, apply=True)
        self.assertEqual([level for level, _ in res], [common.FIX])
        parsed = tomllib.loads(self.config())
        self.assertEqual(parsed["project_doc_max_bytes"], 131072)
        self.assertEqual(parsed["model_auto_compact_token_limit"], 400000)

    def test_handles_multiline_strings_eof_table_dotted_and_inline_features(self):
        self.m.codex_home.mkdir()
        cfg = self.m.codex_home / "config.toml"

        # 多行字符串含 [Sample] 且文件末尾 [features] 无换行：不能写进字符串，也不能拼成语法错
        cfg.write_text('developer_instructions = """\n[Sample]\nOriginal\n"""\n\n[features]', encoding="utf-8")
        res = codex.config(self.m, apply=True)
        self.assertEqual([level for level, _ in res], [common.FIX])
        parsed = tomllib.loads(self.config())
        self.assertEqual(parsed["developer_instructions"], "[Sample]\nOriginal\n")
        self.assertEqual(parsed["model_auto_compact_token_limit"], 400000)
        self.assertIs(parsed["features"]["memories"], False)

        # 点分键与内联表已关闭 memories 时，不重复写 [features]
        for snippet in ("features.memories = false\n", "features = { memories = false }\n"):
            cfg.write_text(
                "model_context_window = 1000000\nmodel_auto_compact_token_limit = 400000\n"
                "project_doc_max_bytes = 65536\n" + snippet,
                encoding="utf-8",
            )
            res = codex.config(self.m, apply=True)
            self.assertEqual([level for level, _ in res], [common.OK], snippet)

        # 无法安全自动修改的内联表：拒绝写入并保留原文件
        uneditable = "features = { memories = true }\n"
        cfg.write_text(uneditable, encoding="utf-8")
        res = codex.config(self.m, apply=True)
        self.assertEqual([level for level, _ in res], [common.FAIL])
        self.assertEqual(self.config(), uneditable)

    def test_missing_keys_and_tables_are_added(self):
        self.m.codex_home.mkdir()
        (self.m.codex_home / "config.toml").write_text('model = "x"\n\n[tui]\ntheme = "dark"\n', encoding="utf-8")
        codex.config(self.m, apply=True)
        parsed = tomllib.loads(self.config())
        self.assertEqual(parsed["model_context_window"], 1000000)
        self.assertEqual(parsed["model_auto_compact_token_limit"], 400000)
        self.assertEqual(parsed["project_doc_max_bytes"], 65536)
        self.assertIs(parsed["features"]["memories"], False)
        self.assertEqual(parsed["tui"]["theme"], "dark")

    def test_second_run_is_noop(self):
        codex.config(self.m, apply=True)
        self.assertEqual(changed(codex.config(self.m, apply=True)), [])


class CodexMemoryTest(MachineCase):
    def trusted_hook_item(self, *, enabled=True, trust_status="trusted"):
        script = self.m.codex_home / "hooks" / codex.HOOK_FILENAME
        return [{
            "eventName": "sessionStart",
            "handlerType": "command",
            "sourcePath": str((self.m.codex_home / "hooks.json").resolve()),
            "command": codex._hook_entry(script)["hooks"][0]["command"],
            "enabled": enabled,
            "trustStatus": trust_status,
        }]

    def seed_user_files(self):
        self.m.codex_home.mkdir()
        (self.m.codex_home / "hooks.json").write_text(json.dumps(USER_HOOKS, indent=2), encoding="utf-8")
        (self.m.codex_home / "AGENTS.md").write_text("# 全局备忘\n\n回复用中文。\n\n" + LEGACY_RULES, encoding="utf-8")

    def hooks(self):
        return json.loads((self.m.codex_home / "hooks.json").read_text(encoding="utf-8"))["hooks"]

    def agents(self):
        return (self.m.codex_home / "AGENTS.md").read_text(encoding="utf-8")

    def run_memory(self, apply=True, *, codex_bin="/usr/local/bin/codex", listed=None, list_error=None):
        with mock.patch("adapters.codex.shutil.which", return_value=codex_bin):
            if list_error is not None:
                with mock.patch("adapters.codex._list_codex_hooks", side_effect=RuntimeError(list_error)):
                    return codex.memory(self.m, apply=apply)
            items = self.trusted_hook_item() if listed is None else listed
            with mock.patch("adapters.codex._list_codex_hooks", return_value=items):
                return codex.memory(self.m, apply=apply)

    def test_installs_hook_script_entry_and_rules(self):
        self.seed_user_files()
        self.run_memory(apply=True)
        script = self.m.codex_home / "hooks" / codex.HOOK_FILENAME
        self.assertTrue(script.is_file())
        hooks = self.hooks()
        self.assertEqual(hooks["PostToolUse"], USER_HOOKS["hooks"]["PostToolUse"])
        # 用户原有组保持第 0 位：Codex 的 hook 信任记录按位置索引
        self.assertEqual(hooks["SessionStart"][0], USER_HOOKS["hooks"]["SessionStart"][0])
        ours = [h for g in hooks["SessionStart"] for h in g["hooks"] if codex._is_our_handler(h, script)]
        self.assertEqual(len(ours), 1)
        self.assertIn(str(script), ours[0]["command"])
        self.assertTrue(ours[0]["command"].endswith("--engine codex"))

    def test_hook_change_asks_user_to_trust_again(self):
        self.seed_user_files()
        first = self.run_memory(apply=True)
        self.assertIn(common.ACTION, [level for level, _ in first])
        self.assertNotIn(common.ACTION, [level for level, _ in self.run_memory(apply=True)])
        # 只读体检在 hook 尚未写入时不报需手动信任：此时应报缺口而非信任提示
        fresh = common.Machine(self.m.home / "x")
        self.assertNotIn(common.ACTION, [level for level, _ in codex.memory(fresh, apply=False)])
        text = self.agents()
        self.assertTrue(text.startswith("# 全局备忘\n\n回复用中文。\n"))
        self.assertIn("## 项目记忆\n", text)
        self.assertNotIn("codex-memory:begin", text)  # 研究版遗留区块被清掉

    def test_reinstall_updates_in_place_without_shifting_later_user_hooks(self):
        self.seed_user_files()
        self.run_memory(apply=True)
        later = {"matcher": "startup", "hooks": [{"type": "command", "command": "python3 /x/another_project_memory.py"}]}
        data = json.loads((self.m.codex_home / "hooks.json").read_text(encoding="utf-8"))
        # 模拟旧版定义且用户在我们后面又新增了一组（故意使用含 project_memory.py 子串的名字）
        data["hooks"]["SessionStart"][1]["hooks"][0]["timeout"] = 3
        data["hooks"]["SessionStart"].append(later)
        (self.m.codex_home / "hooks.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

        self.run_memory(apply=True)
        groups = self.hooks()["SessionStart"]
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups[0], USER_HOOKS["hooks"]["SessionStart"][0])
        self.assertEqual(groups[1]["hooks"][0]["timeout"], 5)  # 原位更新，下标保持 1
        self.assertEqual(groups[2], later)                     # 后续用户组原位不动且未被误删

    def test_handler_identity_ignores_user_commands_referencing_script_or_bad_tilde(self):
        script = self.m.codex_home / "hooks" / codex.HOOK_FILENAME
        self.assertFalse(codex._is_our_handler({"type": "command", "command": f"echo {script}"}, script))
        self.assertFalse(codex._is_our_handler({"type": "command", "command": f"stat {script} --engine codex"}, script))
        self.assertFalse(codex._is_our_handler({"type": "command", "command": f"python3 -c 'print({str(script)!r})' --engine codex"}, script))
        self.assertFalse(codex._is_our_handler({"type": "command", "command": "python3 ~nonexistent_user_xyz_99/x.py --engine codex"}, script))
        self.assertTrue(codex._is_our_handler(codex._hook_entry(script)["hooks"][0], script))

    def test_list_codex_hooks_drains_large_stderr_and_handles_early_stdout_eof(self):
        # 模拟子进程先往 stderr 吐 100 KB 日志再响应 JSON-RPC，验证不会管道死锁
        flood_script = (
            "import json, sys\n"
            "sys.stderr.write('x' * 100000); sys.stderr.flush()\n"
            "for line in sys.stdin:\n"
            "    m = json.loads(line)\n"
            "    if m.get('id') == 1:\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {}}), flush=True)\n"
            "    elif m.get('id') == 2:\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'id': 2, 'result': {'data': [{'hooks': [{'eventName': 'sessionStart'}]}]}}), flush=True)\n"
            "        break\n"
        )
        real_popen = subprocess.Popen
        with mock.patch("adapters.codex.subprocess.Popen",
                        side_effect=lambda _cmd, **kw: real_popen([sys.executable, "-c", flood_script], **kw)):
            hooks = codex._list_codex_hooks(self.m)
        self.assertEqual(hooks, [{"eventName": "sessionStart"}])

        # 模拟 stdout 提前关闭但子进程仍持着 stderr 存活：必须立刻报错退出，不得阻塞
        eof_script = "import os, sys, time; sys.stderr.write('boom\\n'); sys.stderr.flush(); os.close(1); time.sleep(5)"
        t0 = time.monotonic()
        with mock.patch("adapters.codex.subprocess.Popen",
                        side_effect=lambda _cmd, **kw: real_popen([sys.executable, "-c", eof_script], **kw)):
            with self.assertRaises(RuntimeError) as ctx:
                codex._list_codex_hooks(self.m)
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertIn("boom", str(ctx.exception))

    def test_uninstall_preserves_symlinks_and_foreign_script(self):
        self.m.codex_home.mkdir()
        dotfiles = self.m.home / "dotfiles"
        dotfiles.mkdir()
        target = dotfiles / "AGENTS.md"
        target.write_text("# 个人规则\n", encoding="utf-8")
        agents = self.m.codex_home / "AGENTS.md"
        agents.symlink_to(target)
        foreign = self.m.codex_home / "hooks" / codex.HOOK_FILENAME
        foreign.parent.mkdir(parents=True)
        foreign.write_text("# 用户自己的脚本\n", encoding="utf-8")

        res = codex.uninstall(self.m)
        self.assertTrue(agents.is_symlink())
        self.assertEqual(target.read_text(encoding="utf-8"), "# 个人规则\n")
        self.assertTrue(foreign.exists())
        self.assertIn(common.SKIP, [level for level, _ in res])

        # 写入并卸载受管区块后，软链仍保持完好
        codex.shared_rules(self.m, apply=True)
        self.assertTrue(agents.is_symlink())
        codex.uninstall(self.m)
        self.assertTrue(agents.is_symlink())
        self.assertEqual(target.read_text(encoding="utf-8"), "# 个人规则\n")

    def test_trust_verification_catches_untrusted_modified_disabled_missing_and_error(self):
        self.seed_user_files()
        self.run_memory(apply=True)
        for label, listed in (
            ("untrusted", self.trusted_hook_item(trust_status="untrusted")),
            ("modified", self.trusted_hook_item(trust_status="modified")),
            ("disabled", self.trusted_hook_item(enabled=False, trust_status="trusted")),
            ("missing", []),
        ):
            res = self.run_memory(apply=False, listed=listed)
            self.assertEqual([level for level, _ in res], [common.ACTION], label)
        err = self.run_memory(apply=False, list_error="timeout")
        self.assertEqual([level for level, _ in err], [common.FAIL])
        no_bin = self.run_memory(apply=False, codex_bin=None)
        self.assertEqual([level for level, _ in no_bin], [common.OK, common.SKIP])

    def test_second_run_is_noop(self):
        self.seed_user_files()
        self.run_memory(apply=True)
        res = self.run_memory(apply=True)
        self.assertEqual([level for level, _ in res], [common.OK])

    def test_uninstall_restores_user_files_and_warns_if_later_hooks_shift(self):
        self.seed_user_files()
        self.run_memory(apply=True)
        codex.shared_rules(self.m, apply=True)
        res = codex.uninstall(self.m)
        self.assertNotIn(common.ACTION, [level for level, _ in res])
        self.assertEqual(self.hooks(), USER_HOOKS["hooks"])
        self.assertEqual(self.agents(), "# 全局备忘\n\n回复用中文。\n")
        self.assertFalse((self.m.codex_home / "hooks" / codex.HOOK_FILENAME).exists())

        # 当用户后面还有 hook 时，卸载导致后续组前移，必须提示重新确认信任
        self.run_memory(apply=True)
        later = {"matcher": "startup", "hooks": [{"type": "command", "command": "bash /x/later.sh"}]}
        data = json.loads((self.m.codex_home / "hooks.json").read_text(encoding="utf-8"))
        data["hooks"]["SessionStart"].append(later)
        (self.m.codex_home / "hooks.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        res = codex.uninstall(self.m)
        self.assertIn(common.ACTION, [level for level, _ in res])
        self.assertEqual(self.hooks()["SessionStart"][-1], later)


class CodexSharedRulesAndOverrideTest(MachineCase):
    def test_shared_rules_match_antigravity_bodies_without_yaml_frontmatter(self):
        self.m.codex_home.mkdir()
        (self.m.codex_home / "AGENTS.md").write_text("# 全局备忘\n\n回复用中文。\n", encoding="utf-8")
        codex.shared_rules(self.m, apply=True)
        antigravity.plugin(self.m, apply=True)

        agents_text = (self.m.codex_home / "AGENTS.md").read_text(encoding="utf-8")
        for rule in common.SHARED_RULES:
            block = common.read_block(agents_text, rule.codex_tag)
            self.assertIsNotNone(block, rule.filename)
            codex_body, _ = block
            self.assertNotIn("trigger: always_on", codex_body)

            agy_text = (antigravity.plugin_dir(self.m) / "rules" / rule.filename).read_text(encoding="utf-8")
            agy_fields, agy_body = common.split_frontmatter(agy_text)
            self.assertEqual(agy_fields.get("trigger"), rule.trigger, rule.filename)
            self.assertEqual(codex_body.strip(), agy_body.strip(), rule.filename)

        # 重复安装无改动；卸载只移除共享规则区块，保留用户原有内容
        self.assertEqual(changed(codex.shared_rules(self.m, apply=True)), [])
        codex.uninstall(self.m)
        self.assertEqual((self.m.codex_home / "AGENTS.md").read_text(encoding="utf-8"), "# 全局备忘\n\n回复用中文。\n")

    def test_non_empty_agents_override_warns(self):
        self.m.codex_home.mkdir()
        self.assertEqual(codex.agents_override(self.m), [])
        override = self.m.codex_home / "AGENTS.override.md"
        override.write_text("   \n", encoding="utf-8")
        self.assertEqual(codex.agents_override(self.m), [])
        override.write_text("# 覆盖规则\n", encoding="utf-8")
        res = codex.agents_override(self.m)
        self.assertEqual([level for level, _ in res], [common.ACTION])


class AntigravityPluginTest(MachineCase):
    def plugin(self):
        return antigravity.plugin_dir(self.m)

    def test_assembles_plugin_from_shared_sources(self):
        antigravity.install(self.m, apply=True)
        root = self.plugin()
        self.assertEqual(json.loads((root / "plugin.json").read_text(encoding="utf-8"))["name"], "skills-scaffolding")
        self.assertEqual((root / "rules" / "AGENTS.md").read_text(encoding="utf-8"),
                         (common.MEMORY_DIR / "memory-rules.md").read_text(encoding="utf-8"))
        for rule in common.SHARED_RULES:
            fields, body = common.split_frontmatter((root / "rules" / rule.filename).read_text(encoding="utf-8"))
            self.assertEqual(fields.get("trigger"), rule.trigger, rule.filename)
            self.assertEqual(body.strip(), (common.RULES_DIR / rule.filename).read_text(encoding="utf-8").strip(), rule.filename)
        self.assertEqual((root / "project_memory.py").read_text(encoding="utf-8"),
                         (common.MEMORY_DIR / "project_memory.py").read_text(encoding="utf-8"))
        # hook 以插件目录为工作目录，用相对路径调用插件内的脚本，并显式声明 Antigravity 协议
        handler = json.loads((root / "hooks.json").read_text(encoding="utf-8"))["skills-scaffolding-memory"]["SessionStart"][0]
        self.assertEqual(handler["command"], "python3 -I project_memory.py --engine antigravity")

    def test_users_own_hooks_and_rules_are_untouched(self):
        config = self.m.antigravity_home
        (config / "rules").mkdir(parents=True)
        (config / "rules" / "mine.md").write_text("我的规则\n", encoding="utf-8")
        (config / "hooks.json").write_text('{"mine": {}}\n', encoding="utf-8")
        antigravity.install(self.m, apply=True)
        antigravity.uninstall(self.m)
        self.assertEqual((config / "rules" / "mine.md").read_text(encoding="utf-8"), "我的规则\n")
        self.assertEqual((config / "hooks.json").read_text(encoding="utf-8"), '{"mine": {}}\n')

    def test_check_mode_changes_nothing(self):
        self.assertTrue(changed(antigravity.plugin(self.m, apply=False)))
        self.assertFalse(self.plugin().exists())

    def test_second_run_is_noop_and_drift_is_repaired(self):
        antigravity.plugin(self.m, apply=True)
        self.assertEqual(changed(antigravity.plugin(self.m, apply=True)), [])
        (self.plugin() / "rules" / "AGENTS.md").write_text("被改过\n", encoding="utf-8")
        stale = self.plugin() / "rules" / "retired.md"
        stale.write_text("过期规则\n", encoding="utf-8")
        self.assertEqual(
            changed(antigravity.plugin(self.m, apply=False)),
            ["插件 skills-scaffolding：写入 rules/AGENTS.md", "插件 skills-scaffolding：移除过期 rules/retired.md"],
        )
        self.assertTrue(stale.exists())
        self.assertEqual(
            changed(antigravity.plugin(self.m, apply=True)),
            ["插件 skills-scaffolding：写入 rules/AGENTS.md", "插件 skills-scaffolding：移除过期 rules/retired.md"],
        )
        self.assertFalse(stale.exists())

    def test_foreign_directory_with_same_name_is_not_taken_over(self):
        self.plugin().mkdir(parents=True)
        (self.plugin() / "plugin.json").write_text('{"name": "someone-else"}', encoding="utf-8")
        results = antigravity.plugin(self.m, apply=True)
        self.assertEqual([level for level, _ in results], [common.SKIP])
        self.assertEqual(antigravity.uninstall(self.m), [])
        self.assertTrue((self.plugin() / "plugin.json").exists())

    def test_uninstall_removes_the_whole_plugin(self):
        antigravity.install(self.m, apply=True)
        antigravity.uninstall(self.m)
        self.assertFalse(self.plugin().exists())

    def test_uninstall_of_symlinked_plugin_keeps_its_target(self):
        antigravity.install(self.m, apply=True)
        target = self.m.home / "dev-plugin"
        self.plugin().rename(target)
        self.plugin().symlink_to(target)
        antigravity.uninstall(self.m)
        self.assertFalse(self.plugin().is_symlink())
        self.assertTrue((target / "plugin.json").exists())


class AntigravityAutoCompactTest(unittest.TestCase):
    """agy 自动压缩阈值：写进 zsh 配置文件的受管区块。"""

    USER_RC = "# 用户自己的配置\nexport PATH=\"$HOME/bin:$PATH\"\n"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.m = common.Machine(home=self.home, shell="zsh")
        self.rc = self.home / ".zshrc"

    def tearDown(self):
        self._tmp.cleanup()

    def levels(self, results):
        return [level for level, _ in results]

    def test_writes_block_and_keeps_user_content(self):
        self.rc.write_text(self.USER_RC, encoding="utf-8")
        first = antigravity.auto_compact(self.m, apply=True)
        self.assertEqual(self.levels(first), [common.FIX, common.ACTION])
        text = self.rc.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(self.USER_RC))
        self.assertIn("export AGY_CLI_AUTO_COMPACT_OVERRIDE=400K\n", text)
        # 再跑一次无改动，也不再提示 source
        self.assertEqual(self.levels(antigravity.auto_compact(self.m, apply=True)), [common.OK])

    @unittest.skipUnless(shutil.which("zsh"), "本机没有 zsh")
    def test_block_is_valid_zsh(self):
        antigravity.auto_compact(self.m, apply=True)
        proc = subprocess.run(["zsh", "-f", "-c", f"source {self.rc}; print -r -- $AGY_CLI_AUTO_COMPACT_OVERRIDE"],
                              capture_output=True, text=True, env={"PATH": os.environ["PATH"]}, timeout=30)
        self.assertEqual(proc.stdout.strip(), "400K", proc.stderr)

    def test_check_mode_changes_nothing(self):
        self.assertEqual(self.levels(antigravity.auto_compact(self.m, apply=False)), [common.FIX])
        self.assertFalse(self.rc.exists())

    def test_users_own_setting_is_respected(self):
        own = self.USER_RC + "export AGY_CLI_AUTO_COMPACT_OVERRIDE=80%\n"
        self.rc.write_text(own, encoding="utf-8")
        self.assertEqual(self.levels(antigravity.auto_compact(self.m, apply=True)), [common.SKIP])
        self.assertEqual(self.rc.read_text(encoding="utf-8"), own)

    def test_other_shells_get_a_manual_step_instead(self):
        m = common.Machine(home=self.home, shell="bash")
        results = antigravity.auto_compact(m, apply=True)
        self.assertEqual(self.levels(results), [common.ACTION])
        self.assertIn("export AGY_CLI_AUTO_COMPACT_OVERRIDE=400K", results[0][1])
        self.assertEqual(list(self.home.iterdir()), [])

    def test_zdotdir_is_respected(self):
        zdotdir = self.home / "zsh"
        zdotdir.mkdir()
        antigravity.auto_compact(common.Machine(home=self.home, shell="zsh", zdotdir=zdotdir), apply=True)
        self.assertTrue((zdotdir / ".zshrc").exists())
        self.assertFalse(self.rc.exists())

    def test_symlinked_rc_is_written_through(self):
        target = self.home / "dotfiles" / "zshrc"
        target.parent.mkdir()
        target.write_text(self.USER_RC, encoding="utf-8")
        self.rc.symlink_to(target)
        antigravity.auto_compact(self.m, apply=True)
        self.assertTrue(self.rc.is_symlink())
        self.assertIn("AGY_CLI_AUTO_COMPACT_OVERRIDE=400K", target.read_text(encoding="utf-8"))

    def test_uninstall_removes_only_the_block(self):
        self.rc.write_text(self.USER_RC, encoding="utf-8")
        antigravity.install(self.m, apply=True)
        antigravity.uninstall(self.m)
        self.assertEqual(self.rc.read_text(encoding="utf-8"), self.USER_RC)
        self.assertEqual(antigravity.uninstall(self.m), [])


class MainTest(unittest.TestCase):
    """编排层：在临时家目录上跑 install.main，本机只「装着」Codex 与 Antigravity。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        (self.home / ".codex").mkdir()
        (self.home / ".gemini" / "config").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def run_main(self, *argv):
        env = {k: v for k, v in os.environ.items() if k not in ("CODEX_HOME", "ZDOTDIR")}
        env["SHELL"] = "/bin/zsh"
        with mock.patch("pathlib.Path.home", return_value=self.home), \
                mock.patch("shutil.which", return_value=None), \
                mock.patch.dict(os.environ, env, clear=True), redirect_stdout(io.StringIO()) as out:
            code = install.main(list(argv))
        return code, out.getvalue()

    def shared_links(self):
        root = self.home / ".agents" / "skills"
        return {p.name for p in root.iterdir() if p.is_symlink()} if root.is_dir() else set()

    def test_uninstalling_one_engine_keeps_the_shared_skill_root(self):
        self.run_main()
        self.assertTrue(self.shared_links())
        self.assertIn("AGY_CLI_AUTO_COMPACT_OVERRIDE=400K", (self.home / ".zshrc").read_text(encoding="utf-8"))
        code, out = self.run_main("--uninstall", "--engine", "antigravity")
        self.assertEqual(code, 0)
        self.assertTrue(self.shared_links(), "Codex 仍在读 ~/.agents/skills，链接不能被撤")
        self.assertIn("仍被 Codex 读取", out)
        self.assertFalse(antigravity.plugin_dir(common.Machine(self.home)).exists())
        self.assertNotIn("AGY_CLI_AUTO_COMPACT_OVERRIDE", (self.home / ".zshrc").read_text(encoding="utf-8"))
        self.run_main("--uninstall")
        self.assertEqual(self.shared_links(), set())

    def test_manual_actions_are_listed_at_the_end(self):
        _, out = self.run_main("--engine", "codex")
        self.assertIn("还需要你手动完成：打开 codex 输入 /hooks", out.splitlines()[-2])
        _, out = self.run_main("--engine", "codex")
        self.assertNotIn("还需要你手动完成", out)

    def test_check_fails_when_manual_action_is_pending(self):
        self.run_main("--engine", "codex")
        (self.home / ".codex" / "AGENTS.override.md").write_text("# 覆盖\n", encoding="utf-8")
        code, out = self.run_main("--check", "--engine", "codex")
        self.assertEqual(code, 1)
        self.assertIn("需手动处理", out)

    def test_requested_engine_that_is_not_installed(self):
        code, out = self.run_main("--engine", "claude-code")
        self.assertEqual(code, 1)
        self.assertIn("本机没检测到 Claude Code", out)


class PluginStatusTest(unittest.TestCase):
    CLAUDE_LIST = (
        "Installed plugins:\n\n  ❯ swiftui-pro@swiftui-agent-skill\n    Version: 1.0.0\n    Status: ✔ enabled\n"
    )
    CODEX_JSON = json.dumps({
        "installed": [
            {"pluginId": "swiftui-pro@swiftui-agent-skill", "installed": True, "enabled": True},
            {"pluginId": "disabled-one@demo", "installed": True, "enabled": False},
        ],
        "available": [
            {"pluginId": "superpowers@claude-plugins-official", "installed": False},
        ],
    })
    CODEX_MARKETS = json.dumps({
        "marketplaces": [{"name": "swiftui-agent-skill", "root": "/x"}]
    })

    def test_claude_installed(self):
        cli = claude_code.PLUGIN_CLI
        self.assertEqual(cli.parse_plugin(self.CLAUDE_LIST, "swiftui-pro@swiftui-agent-skill"), "enabled")
        self.assertEqual(cli.parse_plugin(self.CLAUDE_LIST, "swiftui@swiftui-agent-skill"), "absent")

    def test_codex_json_distinguishes_enabled_disabled_absent_and_invalid(self):
        cli = codex.PLUGIN_CLI
        self.assertEqual(cli.parse_plugin(self.CODEX_JSON, "swiftui-pro@swiftui-agent-skill"), "enabled")
        self.assertEqual(cli.parse_plugin(self.CODEX_JSON, "disabled-one@demo"), "disabled")
        self.assertEqual(cli.parse_plugin(self.CODEX_JSON, "superpowers@claude-plugins-official"), "absent")
        self.assertTrue(cli.parse_market(self.CODEX_MARKETS, "swiftui-agent-skill"))
        self.assertFalse(cli.parse_market(self.CODEX_MARKETS, "other"))
        with self.assertRaises(ValueError):
            cli.parse_plugin("not-json", "swiftui-pro@swiftui-agent-skill")

    def test_codex_queries_scoped_marketplace_and_handles_errors(self):
        cli = codex.PLUGIN_CLI
        calls = []

        def fake_run(cmd, timeout=300):
            calls.append((cmd, timeout))
            if cmd[:4] == ["codex", "plugin", "list", "--marketplace"]:
                return subprocess.CompletedProcess(cmd, 0, self.CODEX_JSON, "")
            raise AssertionError(f"unexpected cmd: {cmd}")

        with mock.patch("adapters.plugin_cli.shutil.which", return_value="/usr/local/bin/codex"), \
                mock.patch("adapters.plugin_cli.run_cli", side_effect=fake_run):
            res = plugin_cli.install_plugins(cli, apply=False)
        self.assertEqual([level for level, _ in res], [common.OK])
        self.assertEqual(calls[0][0], ["codex", "plugin", "list", "--marketplace", "swiftui-agent-skill", "--json"])
        self.assertEqual(calls[0][1], plugin_cli.QUERY_TIMEOUT)

        # 超时、非零退出码、损坏 JSON 都必须报 FAIL，绝不误判为未安装
        for side_effect in (
            subprocess.TimeoutExpired(["codex"], 15),
            subprocess.CompletedProcess(["codex"], 1, "", "network error"),
            subprocess.CompletedProcess(["codex"], 0, "not json", ""),
        ):
            with mock.patch("adapters.plugin_cli.shutil.which", return_value="/usr/local/bin/codex"), \
                    mock.patch("adapters.plugin_cli.run_cli", side_effect=[side_effect]):
                res = plugin_cli.install_plugins(cli, apply=False)
            self.assertEqual([level for level, _ in res], [common.FAIL])

        # 已安装但禁用：跳过，不覆盖用户设置
        disabled_json = json.dumps({
            "installed": [{"pluginId": "swiftui-pro@swiftui-agent-skill", "installed": True, "enabled": False}],
            "available": [],
        })
        with mock.patch("adapters.plugin_cli.shutil.which", return_value="/usr/local/bin/codex"), \
                mock.patch("adapters.plugin_cli.run_cli", return_value=subprocess.CompletedProcess(["codex"], 0, disabled_json, "")):
            res = plugin_cli.install_plugins(cli, apply=True)
        self.assertEqual([level for level, _ in res], [common.SKIP])

        # 添加市场返回非零退出码时立即停止并保留原始报错，不再盲目继续安装插件
        absent_json = json.dumps({"installed": [], "available": []})
        empty_markets = json.dumps({"marketplaces": []})
        seq = [
            subprocess.CompletedProcess(["codex"], 0, absent_json, ""),
            subprocess.CompletedProcess(["codex"], 0, empty_markets, ""),
            subprocess.CompletedProcess(["codex"], 3, "", "source unavailable"),
        ]
        seen_cmds = []

        def fake_fail_add(cmd, timeout=300):
            seen_cmds.append(cmd)
            return seq.pop(0)

        with mock.patch("adapters.plugin_cli.shutil.which", return_value="/usr/local/bin/codex"), \
                mock.patch("adapters.plugin_cli.run_cli", side_effect=fake_fail_add):
            res = plugin_cli.install_plugins(cli, apply=True)
        self.assertEqual([level for level, _ in res], [common.FAIL])
        self.assertIn("source unavailable", res[0][1])
        self.assertEqual(len(seen_cmds), 3)  # 未继续执行 plugin add


if __name__ == "__main__":
    unittest.main()
