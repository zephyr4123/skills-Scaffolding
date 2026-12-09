---
name: mcp-tools
description: 浏览器自动化、图标、免版权配图与网页设计 prompt 对应的 MCP（仅 Claude Code 可用）
metadata:
  node_type: memory
  type: reference
---

以下 MCP 仅注入 Claude Code 的 user scope，Codex 与 Antigravity 会话中不可用。工具缺失时，在脚手架仓库运行 `python3 scripts/install.py --check` 对账。

- **浏览器自动化与 UI 闭环取证**：`playwright`（导航、点击、快照、截图、网络观测）；仅在需要用户真实 Chrome 登录态时改用 claude-in-chrome
- **图标检索**：`iconify`（跨图标集语义检索并获取 SVG）
  - 不由模型手绘 SVG 图标
  - 同一项目尽量只使用一个图标集
- **免版权配图**：`stock-images`（Pexels / Unsplash / Pixabay 三个来源），用于需要真实摄影素材的场景；工具缺失表明凭据未配置
- **网页设计 prompt**：`motionsites`，用于落地页起稿时确定方向
  - 免费额度仅 3 条，须节约使用
  - 结果中的升级提示须如实转告用户

相关：[[skill-routing-frontend]]
