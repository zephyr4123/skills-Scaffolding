# zephyr-katex-pane

> Rex 终端右栏里的一次性 KaTeX 讲稿：一课一份，讲到下一点就追加一节，换课才整份替换；关掉即全删。

## 问题陈述

在终端里跟 agent 学数学、推公式时，回复里满是 `$…$`。终端只显示字符，公式全是原始 LaTeX，读的人得在脑子里排版；另开编辑器预览又要两个窗口来回切。讲义倒是能渲染，但讲义是给以后复习的，又长、又不跟着"这一刻在讲什么"走。

## 解决方案

右栏显示一份**讲稿**——配合当前这一课讲解的公式、推导、例子。讲稿只有一份：同一课里追加一节，换课整份替换；它和它的渲染缓存、无头浏览器都归右栏进程所有，进程退出就全部删除，像一次垃圾回收。

```bash
scripts/katex-pane show <<'NOTE'     # 整份替换（没开右栏就先开）
$$\rho(A)\le\|A\|$$
NOTE
scripts/katex-pane add <<'NOTE'      # 追加一节，右栏停在新一节
$$\|A\|_2=\sqrt{\rho(A^HA)}$$
NOTE
scripts/katex-pane status            # 查
scripts/katex-pane stop              # 关，讲稿与缓存全删
node --test scripts/*.test.js       # 单测（不需要装依赖）
```

## 模块

依赖只朝一个方向：`katex-pane → workspace`；`pane → workspace / screen / typeset / shooter / text`；`typeset、screen → text`；`shooter → paging`。

| 文件 | 只管一件事 | 不知道 |
|---|---|---|
| `scripts/katex-pane` | 控制面：开、关、整份替换或追加讲稿、查状态；每条命令顺手回收残留 | 怎么渲染 |
| `scripts/workspace.js` | 生命周期：工作目录的建、删、读与整份替换讲稿、按主人进程回收（含残留浏览器） | Rex、终端、讲稿内容 |
| `scripts/pane.js` | 右栏进程：工作目录的唯一主人，盯讲稿、串起排版 → 截图 → 显示，任何退出路径都清理 | — |
| `scripts/typeset.js` | 讲稿 markdown → 一页 HTML（KaTeX + markdown-it） | 文件、浏览器 |
| `scripts/shooter.js` | 无头浏览器（chrome-headless-shell）：HTML → 按高度切好的 PNG，指定元素处强制换页 | 讲稿、终端 |
| `scripts/paging.js` | 纯计算：总高度、页高、分节位置 → 截图区间 | 一切外部 |
| `scripts/screen.js` | 终端：问尺寸、kitty 图形协议画图、读按键、复原 | 讲稿、浏览器 |
| `scripts/text.js` | 纯文本：公式保护、取标题、按显示宽度截断 | 一切外部 |

## 设计决策

| 决策 | 选择 | 原因 | 替代方案 |
|------|------|------|----------|
| 右栏显示什么 | 一份一次性讲稿，一课一份 | 讲稿配合当前这一课的讲解；不靠比对猜改了哪段，换课即清空，没有历史可积累 | 盯讲义显示刚改的那段（v1，见下） |
| 讲稿怎么长 | `add` 追加一节（分隔线隔开），右栏在分隔线处换页并停在最新一节 | 每轮只传新的一节，省额度；临时插问不会冲掉前面讲的 | 每轮 `show` 整份重写（试用后用户指出费额度、插问一来前面全没了） |
| 生命周期归谁 | 右栏进程是工作目录的唯一主人，`owner` 记进程号 | 一个目录 = 一次预览的全部痕迹，删目录即回收；判活只看进程，不依赖 Rex（Rex 不能跨会话列分栏） | 状态文件放在外面、或问 Rex 分栏在不在 |
| 用哪个浏览器 | Playwright 配套的 chrome-headless-shell，首次使用时下载到 `~/.cache/zephyr-katex-pane/browsers/`（约 200MB） | 2026-12-07 实测：借用本机 Google Chrome 时，macOS 把无头进程登记成"Google Chrome"这个 App（`lsappinfo` 可见），用户点 Dock 图标只会激活它，没有窗口，看起来打不开；headless shell 登记名是 `chrome-headless-shell`、没有 bundle id，和用户的 Chrome 互不相干 | 借用本机 Google Chrome（`channel: 'chrome'`，最初的做法） |
| 强杀后的浏览器 | 浏览器配置目录放进工作目录，回收时按 `--user-data-dir=<路径>` 结束残留进程 | 借用 Google Chrome 时实测主人进程被 `kill -9` 后留下 4 个进程；换成 headless shell 后实测会跟着退，但用 `KATEX_PANE_CHROME` 指定别的浏览器时仍可能残留，回收留作兜底 | 指望管道断开浏览器自退（借用 Google Chrome 时实测不成立） |
| 怎么在终端里显示公式 | 截图 + kitty 图形协议 | Rex 分栏只有终端、文件、隧道几种，没有网页分栏；图片是唯一能和 KaTeX 排版一致的办法 | 转 Unicode 文字（分式、矩阵只能拼字符）；开浏览器窗口（离开终端） |
| 依赖装在哪 | `~/.cache/zephyr-katex-pane/`，按锁文件 `npm ci`；无头浏览器在它下面的 `browsers/`，版本跟着锁定的 playwright-core 走 | skill 目录只放受版本管理的文件；仓库门禁会扫全仓文件，`node_modules` 放进来既慢又会误报 | 装进 skill 目录 |
| 分栏尺寸从哪来 | 终端对 `CSI 16 t` / `CSI 18 t` 的回答，每 2 秒再问一次 | 新分栏刚建好时 ioctl 给的还是 80×24 默认值；拖动分栏不一定收到 SIGWINCH | 只信 ioctl（实测首屏按 80 列排，图只占半屏） |

## 已放弃方案

- **v1：盯讲义、显示刚改的那一段**。依赖项目文件和 git 历史，要靠逐行比对猜改动范围（出过"末尾换行不同，整个后半截都当成改动"的 bug，首屏 33 页）；讲义又长又不跟着当下的讲解走。换成一次性讲稿后这部分逻辑整块删掉
- **原生文字渲染**：LaTeX 转 Unicode 字符画，能复制，但分式、矩阵、大括号很难看
- **`rex open` 打开本地网页**：渲染最准，但在独立浏览器窗口里，不能和对话并排
- **借用本机 Google Chrome 截图**：不用另下浏览器，但讲稿开着时用户的 Chrome 点了没反应（原因见上表"用哪个浏览器"）

## 已知限制

- 图片不能选中复制文字
- 只认 `$…$` 与 `$$…$$`，不认 `\(…\)`、`\[…\]`
- 依赖 Rex 的 kitty 图形协议支持；在不支持图形协议的终端里不显示
