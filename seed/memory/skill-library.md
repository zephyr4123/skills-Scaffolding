---
name: skill-library
description: 个人 skill 库的安装位置、⚙️CC 标记的含义与缺失 skill 的补装方法
metadata:
  node_type: memory
  type: reference
---

本机安装了 skills-scaffolding 个人 skill 库。skill 位于机器层、全局共用，不进入项目目录。

- **安装位置**：
  - Claude Code 读取 `~/.claude/skills`，Codex 与 Antigravity 共同读取 `~/.agents/skills`；其中的条目均为指向脚手架仓库 `skills/` 的符号链接
  - 脚手架仓库默认位于 `~/coding/personal/skills-scaffolding`；不在该位置时，可通过 `readlink ~/.claude/skills/zephyr-scaffold-init` 反查（上溯三级即仓库根目录）
- **⚙️CC 标记**：仅能在 Claude Code 上运行（依赖其专有能力或写死了 `.claude/` 路径），Codex 与 Antigravity 上不得调用。权威判据为 skill frontmatter 中的 `engines:` 字段
- **插件类 skill**（`swiftui-pro`、`ios-swift-skills`）：依赖对应的第三方插件已安装
- **补装**：在仓库根目录运行 `python3 scripts/install.py --check` 查看缺口，再运行 `python3 scripts/install.py` 补齐（可重复执行）
- **详细说明**：全部 skill 的说明见仓库 `README.md`

相关：[[skill-routing-frontend]] [[skill-routing-ios]] [[skill-routing-general]] [[mcp-tools]]
