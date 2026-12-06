---
name: zephyr-katex-pane
description: Use when 在 Rex 终端里讲解或撰写带 LaTeX 公式的 markdown（讲义、笔记、推导、习题解答），终端回复里的 $…$ 渲染不出来、用户看着发懵；或用户说「开个公式预览」「右边实时显示公式」「katex pane」时 —— 在当前分栏右侧开一个 KaTeX 实时预览：文件一改，右栏就显示刚改的那一段（连同所在小节标题），排版与 KaTeX 一致。本地渲染、不联网，start/stop/status 三个命令热插拔，不往项目里写任何文件。不适用：不在 Rex 终端里（没有 REX_BLOCK）、或用户已在 VS Code 等编辑器里开着预览。
engines: [claude-code, codex]
---

# zephyr-katex-pane：Rex 右栏里的 KaTeX 实时预览

终端只能显示一格一格的文字，`$\|A\|_1$`、矩阵、分式在回复里都是一串原始 LaTeX。本 skill 把「写进 markdown 文件的那一段」用 KaTeX 排好版、截成图，画在 Rex 右栏里（kitty 图形协议），人在左边听讲、右边看公式。

## 什么时候用

- 讲课、讲推导、写讲义：讲解本来就要写进某个 markdown 文件，开着预览，人就能边听边看排好版的公式
- 用户反映「公式看不懂 / 渲染不出来」，而他在 Rex 终端里
- 不适用：不在 Rex 终端（没有 `REX_BLOCK` 环境变量）；用户已在编辑器里开着 markdown 预览；只是偶尔一个简单公式（直接用 Unicode 写 ‖A‖₁ 更省事）

## 怎么做

命令都在本 skill 的 `scripts/katex-pane`（下面简写 `katex-pane`）。

1. **开**：`katex-pane start <markdown 文件>`
   - 在调用者所在分栏的**右边**开预览（默认占 45%，`--ratio 40` 可调）；首次使用会把依赖装进 `~/.cache/zephyr-katex-pane/`，之后只有锁文件变了才重装
   - 同一个文件已开着就复用；换文件会先关旧的，始终只有一个预览分栏
   - 启动时先显示该文件最近一次 commit 加进来的那一段，不在 git 里就显示最后一节
2. **用**：照常把讲解写进那个文件。每次保存，右栏换成刚改的那一段（向上下扩到空行，前面补上所在小节标题）；内容超过一屏会分页，点进右栏按 `j`/`k`（或空格、方向键）翻页，`q` 关闭
   - 回复里不必再贴大段 LaTeX，说「公式见右栏」即可；回复里仍要出现的公式改用 Unicode（‖A‖₁、ρ(A) ≤ ‖A‖）
3. **关**：`katex-pane stop`（关掉本会话里所有预览分栏，无头 Chrome 跟着退出）；`katex-pane status` 看开着哪些
4. **调**（先 `stop` 再带变量 `start`，变量会带进分栏）：
   - 字太小或太大：`KATEX_PANE_ZOOM=6`（每列多少 CSS 像素，越小字越大，默认 7）
   - 找不到浏览器：`KATEX_PANE_CHROME=<浏览器可执行文件>`（默认用本机 Google Chrome）
   - 排查：`KATEX_PANE_LOG=<日志文件>`，每次渲染一行 JSON：终端尺寸、页数、耗时、错误

## 前置条件

Rex 终端（支持 kitty 图形协议）· Node ≥ 18 与 npm · Google Chrome（或用 `KATEX_PANE_CHROME` 指定 Chromium 系浏览器）。

## 红线

- **分栏只开在右边**（左右分），不上下分；预览分栏不抢焦点
- **收尾用 `katex-pane stop`（或在右栏按 `q`）**，不要直接 kill 进程——正常关闭才会把无头 Chrome 和临时 HTML 一起清掉
- **不往项目目录写任何东西**：依赖只在 `~/.cache/zephyr-katex-pane/`（删掉即彻底卸载），临时 HTML 在系统临时目录、进程退出即删
- **不联网渲染**：KaTeX、字体、浏览器全在本机；不要为了预览把内容发到任何在线服务
