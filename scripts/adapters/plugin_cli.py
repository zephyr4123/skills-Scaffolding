"""第三方插件安装流程：按 install.manifest 的 plugin 行，经引擎自带的插件命令安装。

Claude Code 与 Codex 的插件命令同构（查已装 / 查市场 / 加市场 / 装插件），
差异只在命令参数与输出解析，由各自的适配器以 PluginCli 描述。
"""

import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable

from common import FAIL, FIX, OK, REPO, SKIP, Result, run_cli

QUERY_TIMEOUT = 15
INSTALL_TIMEOUT = 300


@dataclass(frozen=True)
class PluginCli:
    engine: str                              # install.manifest 第 4 列使用的引擎名
    command: str                             # 引擎命令
    install_verb: str                        # 安装插件的子命令
    list_args: Callable[[str], list[str]]    # 接收市场名，返回查插件列表的子命令参数
    market_list_args: tuple[str, ...]        # 查已知市场列表的子命令参数
    parse_plugin: Callable[[str, str], str]  # (stdout, plugin_id) -> "enabled" | "disabled" | "absent"
    parse_market: Callable[[str, str], bool]


def text_plugin_parser(installed_line: str) -> Callable[[str, str], str]:
    def parse(listing: str, plugin_id: str) -> str:
        matched = re.search(installed_line.format(id=re.escape(plugin_id)), listing, re.M)
        return "enabled" if matched else "absent"
    return parse


def text_market_parser(market_line: str) -> Callable[[str, str], bool]:
    def parse(listing: str, name: str) -> bool:
        return bool(re.search(market_line.format(name=re.escape(name)), listing, re.M))
    return parse


def manifest_plugins(engine: str) -> list[tuple[str, str]]:
    plugins = []
    for line in (REPO / "install.manifest").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "plugin":
            engines = parts[3].split(",") if len(parts) > 3 else ["claude-code", "codex"]
            if engine in engines:
                plugins.append((parts[1], parts[2]))
    return plugins


def _run(cmd: list[str], timeout: int) -> tuple[subprocess.CompletedProcess | None, str | None]:
    try:
        return run_cli(cmd, timeout=timeout), None
    except subprocess.TimeoutExpired:
        return None, f"命令超时（>{timeout}s）：{' '.join(cmd)}"
    except OSError as e:
        return None, f"无法执行 {' '.join(cmd)}：{e}"


def _last_line(proc: subprocess.CompletedProcess) -> str:
    text = (proc.stderr or proc.stdout).strip()
    return text.splitlines()[-1][:200] if text else f"退出码 {proc.returncode}"


def _query_plugin(cli: PluginCli, plugin_id: str, market: str) -> tuple[str | None, str | None]:
    proc, err = _run([cli.command, *cli.list_args(market)], QUERY_TIMEOUT)
    if err:
        return None, err
    if proc.returncode != 0:
        return None, _last_line(proc)
    try:
        return cli.parse_plugin(proc.stdout, plugin_id), None
    except (ValueError, KeyError, TypeError) as e:
        return None, f"输出解析失败：{e}"


def _query_market(cli: PluginCli, market: str) -> tuple[bool | None, str | None]:
    proc, err = _run([cli.command, *cli.market_list_args], QUERY_TIMEOUT)
    if err:
        return None, err
    if proc.returncode != 0:
        return None, _last_line(proc)
    try:
        return cli.parse_market(proc.stdout, market), None
    except (ValueError, KeyError, TypeError) as e:
        return None, f"输出解析失败：{e}"


def install_plugins(cli: PluginCli, apply: bool) -> list[Result]:
    wanted = manifest_plugins(cli.engine)
    if not wanted:
        return []
    if not shutil.which(cli.command):
        return [(SKIP, f"找不到 {cli.command} 命令，第三方插件未处理")]
    results: list[Result] = []
    for source, plugin_id in wanted:
        market = plugin_id.split("@", 1)[1]
        status, err = _query_plugin(cli, plugin_id, market)
        if err:
            results.append((FAIL, f"插件 {plugin_id} 状态查询失败：{err}"))
            continue
        if status == "enabled":
            results.append((OK, f"插件 {plugin_id} 已安装"))
            continue
        if status == "disabled":
            results.append((SKIP, f"插件 {plugin_id} 已安装但已禁用，尊重当前设置"))
            continue
        if not apply:
            results.append((FIX, f"安装插件 {plugin_id}"))
            continue
        known, err = _query_market(cli, market)
        if err:
            results.append((FAIL, f"市场 {market} 查询失败：{err}"))
            continue
        if not known:
            if source == "-":
                # 来源写 - 表示引擎内建的市场；Claude 的内建市场只在交互式界面首次启动时才落地
                results.append((FAIL, f"内建市场 {market} 还没落地：先在终端起一次交互式 {cli.command} 再重跑"))
                continue
            proc, err = _run([cli.command, "plugin", "marketplace", "add", source], INSTALL_TIMEOUT)
            if err:
                results.append((FAIL, f"添加市场 {market} 失败：{err}"))
                continue
            if proc.returncode != 0:
                results.append((FAIL, f"添加市场 {market} 失败：{_last_line(proc)}"))
                continue
        proc, err = _run([cli.command, "plugin", cli.install_verb, plugin_id], INSTALL_TIMEOUT)
        if err:
            results.append((FAIL, f"插件 {plugin_id} 安装失败：{err}"))
            continue
        if proc.returncode != 0:
            results.append((FAIL, f"插件 {plugin_id} 安装失败：{_last_line(proc)}"))
            continue
        # 不信退出码：claude plugin marketplace add 失败时也返回 0，装完重新查一遍才算数
        after, err = _query_plugin(cli, plugin_id, market)
        if after in ("enabled", "disabled"):
            results.append((FIX, f"安装插件 {plugin_id}"))
        elif err:
            results.append((FAIL, f"插件 {plugin_id} 安装后校验失败：{err}"))
        else:
            results.append((FAIL, f"插件 {plugin_id} 安装失败，手动步骤见 catalog/ 下对应档案"))
    return results
