"""Claude Code 适配：第三方插件、MCP（user scope）。

记忆用 Claude Code 自带的自动记忆，保持开启；项目层由 init_project.py 把自动记忆目录指向 .memory。
"""

import json
import os
import shutil

from adapters.plugin_cli import PluginCli, install_plugins, text_market_parser, text_plugin_parser
from common import FAIL, FIX, OK, REPO, SKIP, Machine, Result, run_cli

LABEL = "Claude Code"
PLUGIN_CLI = PluginCli(
    engine="claude-code",
    command="claude",
    install_verb="install",
    list_args=lambda _market: ["plugin", "list"],
    market_list_args=("plugin", "marketplace", "list"),
    parse_plugin=text_plugin_parser(r"^\s*❯\s+{id}\s*$"),
    parse_market=text_market_parser(r"^\s*❯\s+{name}\s*$"),
)


def install(m: Machine, apply: bool) -> list[Result]:
    return install_plugins(PLUGIN_CLI, apply) + mcp(m, apply)


def uninstall(m: Machine) -> list[Result]:
    # 插件与 MCP 属于用户可能另作他用的全局配置，卸载不动
    return []


def mcp(m: Machine, apply: bool) -> list[Result]:
    registry = json.loads((REPO / "mcp" / "registry.json").read_text(encoding="utf-8"))
    claude_json = m.home / ".claude.json"
    existing = json.loads(claude_json.read_text(encoding="utf-8")).get("mcpServers", {}) if claude_json.exists() else {}
    results: list[Result] = []
    for server in registry.get("servers", []):
        name = server["name"]
        if "claude-code" not in server.get("engines", []):
            continue
        if name in existing:
            results.append((OK, f"MCP {name} 已配置"))
            continue
        missing = [k for k in server.get("env_required", []) if not os.environ.get(k)]
        if missing:
            # 凭据 fail-closed：缺任何一把钥匙就不注入，绝不写入空凭据
            results.append((SKIP, f"MCP {name} 缺凭据 {' / '.join(missing)}，键就位后重跑"))
            continue
        if not apply:
            results.append((FIX, f"注入 MCP {name}"))
            continue
        if not shutil.which("claude"):
            # 只凭 ~/.claude 目录探测到 Claude Code 时，命令可能不在 PATH 上
            results.append((SKIP, f"找不到 claude 命令，MCP {name} 未注入"))
            continue
        config = json.loads(json.dumps(server["config"]).replace("${HOME}", str(m.home)))
        if server.get("env_required"):
            config.setdefault("env", {}).update({k: os.environ[k] for k in server["env_required"]})
        proc = run_cli(["claude", "mcp", "add-json", name, json.dumps(config, ensure_ascii=False), "--scope", "user"])
        results.append((FIX, f"注入 MCP {name}") if proc.returncode == 0 else
                       (FAIL, f"MCP {name} 注入失败：{proc.stderr.strip()[:200]}"))
    return results
