"""install.py、各引擎适配器与 init_project.py 共用的小工具：本机布局与引擎探测、frontmatter 读写、内容指纹、受管区块、文件写入。"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO / "skills"
SEED_DIR = REPO / "seed"
# 跨引擎共享的项目记忆组件（SessionStart hook 与读写规则），Codex 与 Antigravity 使用
MEMORY_DIR = REPO / "engines" / "project-memory"
# 跨引擎共享的常驻规则（纯 Markdown 正文，由各引擎适配器按需包装），Codex 与 Antigravity 使用
RULES_DIR = REPO / "engines" / "rules"


@dataclass(frozen=True)
class SharedRule:
    """跨引擎共享常驻规则的元数据（Codex 写入全局 AGENTS.md 受管区块，Antigravity 装配进插件 rules/）。"""

    filename: str
    codex_tag: str
    label: str
    description: str
    trigger: str = "always_on"


SHARED_RULES = (
    SharedRule(
        filename="reporting.md",
        codex_tag="skills-scaffolding:codex-reporting-rules",
        label="表达风格规则",
        description="表达风格：为读者而写、先结论后依据、短句留白、终端表格控宽与等宽对齐、口吻平实、形式服从内容",
    ),
    SharedRule(
        filename="html-aesthetics.md",
        codex_tag="skills-scaffolding:codex-html-aesthetics-rules",
        label="HTML 视觉底线规则",
        description="HTML 与页面视觉底线：语义色板、中文字体栈与微排版、居中版心与细线层次、防坏版与暗色适配",
    ),
)
ENGINES = ("claude-code", "codex", "antigravity")
# skill 根（相对家目录）→ 读取它的引擎。~/.agents/skills 由 Codex 与 Antigravity 共同读取，
# 链进去的 skill 对两者同时可见，所以 SKILL.md 的 engines 须对同一根的引擎一并声明或一并不声明
SKILL_ROOTS = {".claude/skills": ("claude-code",), ".agents/skills": ("codex", "antigravity")}
# 写进种子记忆 metadata.origin 的值，用来认出「这条是脚手架放进来的」
ORIGIN = "skills-scaffolding"

# 每一步的结果等级：已就位 / 需要改（--check）或已改 / 跳过 / 失败 / 需要用户手动完成
OK, FIX, SKIP, FAIL, ACTION = "ok", "fix", "skip", "fail", "action"
Result = tuple[str, str]


def print_results(results: list[Result], apply: bool) -> None:
    mark = {OK: "✓", FIX: "已" if apply else "缺", SKIP: "-", FAIL: "✗", ACTION: "⚠️"}
    for level, msg in results:
        print(f"  {mark[level]} {msg}")

_FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def split_frontmatter(text: str) -> tuple[dict, str]:
    """解析记忆文件用到的 frontmatter 子集：顶层 `key: value`，外加一层缩进的嵌套 map（如 metadata）。

    不引入 PyYAML：记忆文件的格式由 Claude Code 决定，只用到这个子集。
    """
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    fields: dict = {}
    nested: dict | None = None
    for line in m.group(1).splitlines():
        if line.startswith("  ") and nested is not None:
            key, _, value = line.strip().partition(":")
            nested[key.strip()] = value.strip()
            continue
        key, _, value = line.partition(":")
        if value.strip():
            fields[key.strip()] = value.strip()
            nested = None
        else:
            nested = fields[key.strip()] = {}
    return fields, text[m.end():]


def render_frontmatter(fields: dict, body: str) -> str:
    lines = ["---"]
    for key, value in fields.items():
        if isinstance(value, dict):
            lines.append(f"{key}:")
            lines.extend(f"  {k}: {v}" for k, v in value.items())
        else:
            lines.append(f"{key}: {value}")
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def fingerprint(fields: dict, body: str) -> str:
    """记忆内容的指纹，用来判断「项目有没有改过这条」。

    只看 name、description、type 和正文：metadata 里工具自己维护的字段
    （Claude 的 modified / originSessionId、我们的 scaffold_sha）变了不算改内容。
    """
    meta = fields.get("metadata") if isinstance(fields.get("metadata"), dict) else {}
    key = [fields.get("name", ""), fields.get("description", ""), meta.get("type", ""), body.strip()]
    return text_sha(json.dumps(key, ensure_ascii=False))


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# ---------- 受管区块：开始标记行 + 内容 + 结束标记行；标记写成宿主文件的注释 ----------

MARKDOWN = ("<!-- ", " -->")  # <!-- tag sha=... --> 内容 <!-- /tag -->
SHELL = ("# ", "")            # # tag  内容  # /tag


def _block_re(tag: str, style: tuple[str, str]) -> re.Pattern:
    t = re.escape(tag)
    o, c = (re.escape(s) for s in style)
    return re.compile(rf"{o}{t}(?P<attrs> [^\n]*?)?{c}\n(?P<inner>.*?)\n{o}/{t}{c}", re.S)


def read_block(text: str, tag: str, style: tuple[str, str] = MARKDOWN) -> tuple[str, str | None] | None:
    """返回 (区块内容, 写入时记录的 sha)；没有该区块返回 None。"""
    m = _block_re(tag, style).search(text)
    if not m:
        return None
    sha = re.search(r"\bsha=([0-9a-f]+)", m.group("attrs") or "")
    return m.group("inner"), sha.group(1) if sha else None


def upsert_block(text: str, tag: str, inner: str, sha: str | None = None, note: str = "",
                 style: tuple[str, str] = MARKDOWN) -> str:
    """区块已存在就原位替换（前后的用户内容不动），否则追加到末尾。"""
    o, c = style
    attrs = "".join(f" {a}" for a in (f"sha={sha}" if sha else "", note) if a)
    block = f"{o}{tag}{attrs}{c}\n{inner.strip()}\n{o}/{tag}{c}"
    if _block_re(tag, style).search(text):
        return _block_re(tag, style).sub(lambda _: block, text, count=1)
    base = text.rstrip("\n")
    return (base + "\n\n" if base else "") + block + "\n"


def remove_block(text: str, tag: str, style: tuple[str, str] = MARKDOWN) -> str:
    stripped = re.sub(r"\n*" + _block_re(tag, style).pattern, "", text, flags=re.S).strip("\n")
    return stripped + "\n" if stripped else ""


# ---------- 其他 ----------

def write_if_changed(path: Path, text: str) -> bool:
    if path.exists() and not path.is_symlink() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return True


def skill_engines(skill_dir: Path) -> set[str]:
    """读 SKILL.md frontmatter 的 `engines: [...]`；没写视为全部引擎都支持。"""
    fm = _FRONTMATTER_RE.match((skill_dir / "SKILL.md").read_text(encoding="utf-8"))
    m = re.search(r"^engines:\s*\[(.*?)\]\s*$", fm.group(1) if fm else "", re.M)
    if not m:
        return set(ENGINES)
    return {v.strip() for v in m.group(1).split(",") if v.strip()}


def repo_skills() -> dict[str, Path]:
    return {p.parent.name: p.parent for p in sorted(SKILLS_DIR.glob("*/*/SKILL.md"))}


@dataclass(frozen=True)
class Machine:
    """本机环境：家目录、各引擎配置与 shell 配置的位置；测试时整体换成临时目录。"""

    home: Path
    codex_home_override: Path | None = None
    shell: str = ""               # 登录 shell 的名字（$SHELL 的末段），如 zsh
    zdotdir: Path | None = None   # zsh 配置目录（$ZDOTDIR），未设置时为家目录

    @classmethod
    def from_env(cls) -> "Machine":
        env = os.environ
        return cls(
            Path.home(),
            Path(env["CODEX_HOME"]) if env.get("CODEX_HOME") else None,
            shell=Path(env.get("SHELL", "")).name,
            zdotdir=Path(env["ZDOTDIR"]) if env.get("ZDOTDIR") else None,
        )

    @property
    def shell_rc(self) -> Path | None:
        """交互式 shell 的配置文件。目前只支持 zsh（macOS 默认 shell），其他 shell 返回 None。"""
        return (self.zdotdir or self.home) / ".zshrc" if self.shell == "zsh" else None

    @property
    def claude_home(self) -> Path:
        return self.home / ".claude"

    @property
    def codex_home(self) -> Path:
        return self.codex_home_override or self.home / ".codex"

    @property
    def antigravity_home(self) -> Path:
        """Antigravity 的全局定制根（App、IDE 与 agy CLI 共用）。"""
        return self.home / ".gemini" / "config"


def detect_engines(m: Machine) -> list[str]:
    """命令在 PATH 上，或配置目录已存在，都算这台机器有该引擎。"""
    found = []
    if shutil.which("claude") or m.claude_home.is_dir():
        found.append("claude-code")
    if shutil.which("codex") or m.codex_home.is_dir():
        found.append("codex")
    if shutil.which("agy") or m.antigravity_home.is_dir():
        found.append("antigravity")
    return found


def run_cli(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def find_project_root(start: Path) -> Path:
    """与记忆 hook 用同一个函数定位项目根：装在哪，hook 就去哪找，两边不可能对不上。"""
    spec = importlib.util.spec_from_file_location("project_memory", MEMORY_DIR / "project_memory.py")
    hook = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = hook  # 先登记再执行：dataclass 解析字符串注解时要经 sys.modules 找回本模块
    spec.loader.exec_module(hook)
    return hook.find_project_root(start.resolve(), Path.home().resolve())
