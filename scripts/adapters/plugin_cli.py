"""第三方插件安装流程：按 install.manifest 的 plugin 行，经引擎自带的插件命令安装。

Claude Code 与 Codex 的插件命令同构（plugin list / marketplace list / marketplace add / 安装），
差异只在命令名、安装子命令与列表格式，由各自的适配器以 PluginCli 描述。
"""

import re
import shutil
from dataclasses import dataclass

from common import FAIL, FIX, OK, REPO, SKIP, Result, run_cli


@dataclass(frozen=True)
class PluginCli:
    engine: str            # install.manifest 第 4 列使用的引擎名
    command: str           # 引擎命令
    install_verb: str      # 安装插件的子命令
    installed_line: str    # 插件列表中「已安装」行的正则，{id} 处填插件 id
    market_line: str       # 市场列表中「已知市场」行的正则，{name} 处填市场名

    def installed(self, listing: str, plugin_id: str) -> bool:
        return bool(re.search(self.installed_line.format(id=re.escape(plugin_id)), listing, re.M))

    def market_known(self, listing: str, name: str) -> bool:
        return bool(re.search(self.market_line.format(name=re.escape(name)), listing, re.M))


def manifest_plugins(engine: str) -> list[tuple[str, str]]:
    plugins = []
    for line in (REPO / "install.manifest").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "plugin":
            engines = parts[3].split(",") if len(parts) > 3 else ["claude-code", "codex"]
            if engine in engines:
                plugins.append((parts[1], parts[2]))
    return plugins


def install_plugins(cli: PluginCli, apply: bool) -> list[Result]:
    wanted = manifest_plugins(cli.engine)
    if not wanted:
        return []
    if not shutil.which(cli.command):
        return [(SKIP, f"找不到 {cli.command} 命令，第三方插件未处理")]
    results: list[Result] = []
    for source, plugin_id in wanted:
        if cli.installed(run_cli([cli.command, "plugin", "list"]).stdout, plugin_id):
            results.append((OK, f"插件 {plugin_id} 已安装"))
            continue
        if not apply:
            results.append((FIX, f"安装插件 {plugin_id}"))
            continue
        market = plugin_id.split("@", 1)[1]
        if not cli.market_known(run_cli([cli.command, "plugin", "marketplace", "list"]).stdout, market):
            if source == "-":
                # 来源写 - 表示引擎内建的市场；Claude 的内建市场只在交互式界面首次启动时才落地
                results.append((FAIL, f"内建市场 {market} 还没落地：先在终端起一次交互式 {cli.command} 再重跑"))
                continue
            run_cli([cli.command, "plugin", "marketplace", "add", source])
        run_cli([cli.command, "plugin", cli.install_verb, plugin_id])
        # 不信退出码：claude plugin marketplace add 失败时也返回 0，装完重新查一遍才算数
        if cli.installed(run_cli([cli.command, "plugin", "list"]).stdout, plugin_id):
            results.append((FIX, f"安装插件 {plugin_id}"))
        else:
            results.append((FAIL, f"插件 {plugin_id} 安装失败，手动步骤见 catalog/ 下对应档案"))
    return results
