---
name: zephyr-ios-verify-loop
description: Use when 在 iOS 项目里改完代码要自己拿到证据再交付，或需要在 iOS 模拟器上构建、视觉与无障碍双通道驱动、改前改后对比、多语言/深色/大字号/权限/定位/异常态验证时——教一套通用的开发-验证闭环：先查工具链并锁定目标（反「我本地验不了」）→ 按层取证（编译隔离 / 可控服务与状态注入 / 模拟器双通道交互、会话微助手、单回合打包、视觉对比、环境矩阵、运行时旁路观测 / 手势探针 / 接口正负边界样本 / 只读数据对账 / CI 门禁）→ 按规格报证据；用户要求审查时，另有双轨审查法。含从长期真实交互轨迹蒸馏的 AXe / simctl / iOS 26-27 避坑与恢复规程。不适用于非 iOS 项目或纯文档改动。
engines: [claude-code, codex, antigravity]
---

# zephyr-ios-verify-loop：iOS 开发-验证闭环（自己取证，别把验证甩给人）

> **心法一**：UI 上的每一次点击，都要能在底层状态（日志 / 持久化 / 数据库）里对上账。
> **心法二**：界面长什么样看截图，程序真干了什么看底层状态；只看一面都会漏。
> **铁律**：说「我本地验不了 X」之前，必须先花一条命令核实。绝大多数「验不了」是没查，不是真没有。

对 Claude Code、Antigravity、Codex 三引擎通用，全程纯本机 CLI（`xcodebuild`、`xcrun simctl`、`axe`、`sips`、`plutil`、`python3`）与模型自带读图能力，不依赖任何 MCP。同目录 `references/` 附可直接复用的微助手脚本与进阶配方。

## Step 0 · 工具链体检与目标锁定

动手前先核实本机能力，查完确实没有再报缺口并说明缺什么：

| 要验的东西 | 核查方式 |
|---|---|
| iOS 编译与驱动 | `which xcodebuild axe && xcodebuild -version && axe --version` |
| 后端 / 引擎本地化 | `docker info` + 项目自有运维 CLI 的构建/运行子命令 |
| 密钥 / 凭据位置 | 查项目约定密钥目录、keychain 或凭据 CLI（别只在 repo 搜 `.env`） |
| 只读查库与单测 | 项目运维 CLI 只读 `db` 子命令；检查 `.venv`、`Makefile`、`*Tests.swift` |

含管道的核查命令单独执行（避免表格转义导致复制跑空）：

```bash
xcrun simctl list devices available | grep -iE "iphone|ipad|== "   # 可用模拟器与系统版本
grep -rnE "API_KEY|secrets" ops scripts 2>/dev/null | head -20     # 查运维脚本里的凭据注入路径
```

### 三条目标锁定原则

1. **所有命令显式传 `<UDID>`，不用 `booted`**。多台模拟器并存时，`booted` 极易串机或错装包。
2. **`xcodebuild` 用 `-destination "id=<UDID>"`，不用 `name=`**。Xcode 升级后按机型名会自动漂移到最新运行时，导致编译与运行目标错配。
3. **固定 `-derivedDataPath` 且同机重活串行**。构建产物收进可控目录（会话临时目录或 `_build/`），`.app` 路径确定、分支隔离；构建、单测与模拟器点击共享 CPU 与 HID 通道，同一台模拟器上**绝不并行**跑单测和 UI 交互。

## Step 1 · 按层取证（从便宜到贵，低层能暴露的别拖到高层）

```text
层 1 编译与单测 ──→ 层 2 可控服务与状态注入 ──→ 层 3 模拟器端到端闭环（视觉 + AX + 旁路观测）
                                                       │
                                                       ▼
层 6 CI / 部署门禁 ←── 层 5 只读数据对账 ←── 层 4 接口正/负/边界样本 ←── 层 3' 手势探针
```

不必每次走满六层，但改动触及哪一层，就必须拿到那一层的直接证据。

### 层 1 · 编译与单测层

把完整日志重定向到文件，只向终端吐错误与结果：

```bash
xcodebuild -workspace <App>.xcworkspace -scheme <Scheme> \
  -configuration Debug -destination "id=$UDID" -derivedDataPath "$DD" \
  CODE_SIGNING_ALLOWED=NO COMPILER_INDEX_STORE_ENABLE=NO \
  build > "$TMP/build.log" 2>&1
grep -E "error:|BUILD SUCCEEDED|BUILD FAILED" "$TMP/build.log" | sort -u | head -30
```

离线复用 SPM 缓存可追加 `-clonedSourcePackagesDirPath "$SPM_DIR" -disableAutomaticPackageResolution`。**边界**：`BUILD SUCCEEDED` 只证明语法与类型对，对状态机竞态、SwiftUI 事务丢弃、布局溢出、运行时 `unrecognized selector` 完全无感，绝不拿它当验证完成。

### 层 2 · 依赖服务与可控状态注入

- **本地同镜像起服务**：无 stage 或不该碰生产时，用同 Dockerfile 本地起容器、挂只读数据并从密钥文件注入变量，测完 `docker rm -f`。若项目要求模拟器连高仿真 stage，则按项目约定验证。Prompt / 策略类改动必打真实请求（配层 4 样本矩阵）。
- **难确定性触发的客户端态（超时 / 失败 / 付费墙 / A-B 分组）**，按侵入度从低到高选，**绝不把测试硬编码留进 git**：
  1. 本地 mock HTTP 服务（`127.0.0.1` 按需返回故障或指定分组）；
  2. 仅编译期临时开关：备份源文件 → 注入 `UserDefaults` 开关 → 编验证包 → **立刻还原并用 `git diff --quiet` 核验干净** → 启动传 `-E2EFlag YES`（配方见 `references/simulator-recipes.md`）；
  3. 零源码改动 `SIMCTL_CHILD_DYLD_INSERT_LIBRARIES` 探针（见 3.6）。

### 层 3 · 模拟器端到端交互闭环（六大通用概念）

#### 3.1 双通道原则：AX 管坐标与轮询，截图管状态真相

- **坐标唯一真相源 = `axe describe-ui` 的 AX frame 中心点** `(x + width/2, y + height/2)`，不凭肉眼从截图估普通按钮坐标。
- **画面状态唯一真相源 = 截图**。`fullScreenCover`、sheet、系统弹层转场后 AX 树常滞后或停留在底层页；页面切没切过去、排版对不对，以截图裁决。
- **AX 缺失时的唯一合法像素换算**：系统评分弹窗、无标签相册网格不在 AX 树里。必须现场量 `simctl io "$UDID" screenshot` 裸帧宽度（`sips -g pixelWidth`）除以 `describe-ui` 根节点逻辑宽度拿精确倍率（随设备与 Display Zoom 变化，绝不写死），再把裸帧像素坐标除回 AX point；别用带标题栏偏移的桌面窗口截图。
- **区分「读树失败」与「元素消失」**：转场瞬间 `describe-ui` 偶发吐半截 JSON。解析失败时，判「在」返回假（防盲点），判「不在 / 已离开」也必须返回假（防误判跳转完成），重试 3 次再定性。

#### 3.2 会话微助手 + 单回合打包

不要每步手敲一百字长命令，也不要把「点一下」「等一下」「查 AX」「截图」拆成四轮往返。开局从同目录 **`references/sim-lib.sh`** 直接 `source`（或拷到会话临时目录 `$S/lib.sh` 追加当前 App 的业务宏），它提供一套兼容 `bash` / `zsh` 的六动词底座：

- `ui [N]`：压平 AX 树为 `类型 (cx,cy) 'label' val=... id=...`，用 `python3 -I` 隔离当前目录，内置 AXe 会话超时退避与半截 JSON 三次重试（失败返退出码 2）。
- `taptext <正则> [tap|phys|touch]`：按实时 AX 树取中心点击，找不到返非 0，**宁慢勿盲**。
- `waitfor <正则> [秒]`：轮询锚点出现，替代拍脑袋长 `sleep`。
- `shot <名> [最大边]`：**原图留档与固定预览分离**——全分辨率裸帧存 `$S/<名>.png`，同时 `sips -Z ${2:-800}` 覆盖写固定路径 `$S/s.png`。每轮只读小体积 `s.png`（省上下文且快），需要核对像素或拼对比图时直接取原图。
- `claunch [参数...]`：以 `SIMCTL_CHILD_NSUnbufferedIO=YES` + `simctl launch --terminate-running-process --stdout=... --stderr=...` 启动，避免 `--console-pty` 在独立回合命令结束时转发信号杀掉 App，同时防 4KB 块缓冲拖延尾部日志。
- `mark` / `new [正则]`：落盘行号实现**跨回合**增量日志过滤（覆盖 stdout 与 stderr），动作后只看这一步新打出的埋点与日志。

**单回合黄金节奏**（动作与观测打包，把往返压到最低）：

```text
回合 A（Shell）：source "$S/lib.sh"; mark; taptext 'Submit' && waitfor 'Done' 10; ui 30; new 'event_'; shot step-02
回合 B（读图） ：固定只读 $S/s.png，结合刚打印的 AX 与新增日志决定下一步
```

多步确定性流程不需中间动态判断时，可用 `axe batch --udid "$UDID" --wait-timeout 5 --ax-cache perStep --step ...` 合并在单次 HID 会话里执行，结束后单独截图核实。

#### 3.3 点击、滚动、输入与通道异常规程

**点击三级升级（默认无效立刻切级，别原地死点）**：

| 级别 | 方式 | 适用与踩坑说明 |
|---|---|---|
| 1 级 | `axe tap -x <x> -y <y>`（或 `--id`/`--label`） | 常规 UIKit 控件；带 emoji 的 `--label` 精确匹配易失败，失败回退坐标 |
| 2 级 | `axe tap -x <x> -y <y> --tap-style physical` | `UISwitch` / `Toggle` 与部分 SwiftUI 按钮；零时长 physical 长跑可能失灵 |
| 3 级 | `axe touch -x <x> -y <y> --down --up --delay 0.1` | iOS 26 系统 tab bar、`ScrollView` 内 SwiftUI 按钮常漏接零时长点击；长按 `contextMenu` 设 `--delay 1.0` |

**滚动与坐标几何**：
- **精确翻屏用 `drag`，快滚用 `swipe`**：`axe swipe` 惯性大易飞过 500–600pt 越过目标；逐屏巡检改用 `axe drag --duration 1.0 --steps 40`（`sim-lib.sh` 中的 `drag_scroll`），稳滚半屏多并保留重叠。滑块直接用 `axe slider --id/--label <目标> --value <0-100>`。
- **滚到底与可见区**：相邻两屏「剔除底栏与滚动条后的屏内文字集合」不变即到底；屏外元素须滚入导航栏与底栏之间的可见区再重读 AX 取实时坐标。
- **同行卡片排序与 RTL 镜像**：横滑卡片 `y` 常差零点几 pt，按位置排序前先对 `y` 按 8pt 取整再按 `x` 排；RTL 语言下 AX 坐标本身已镜像，只有兜底固定坐标需按 `screenWidth - x` 翻转。

**文本输入与焦点**：
- **先验焦点再打字**：点完输入框须轮询 `describe-ui` 见 `UIKeyboardLayoutStar`（键盘起）再 `axe type`，打完再读 `AXValue` 核实；起不了焦点按 `physical → touch --delay 0.1 → 冷启自动聚焦（仅该 App 自带时）` 逐级退。
- **非 ASCII / 中文 / 小数走剪贴板**：`axe type` 仅支持美式 HID 字符，中文系统数字键盘打 `.` 会变 `。` 并卡死。改走 `printf '%s' "文本" | xcrun simctl pbcopy "$UDID"` + `axe key-combo --modifiers 227 --key 25 --udid "$UDID"`（Cmd+V，对应 `sim-lib.sh` 的 `paste_text`；全选 Cmd+A 为 `--key 4`）。退格走 HID 键码 `42`（误用 macOS 虚拟键码 `51` 会打出分号）。

**通道恢复与哨兵**：
- **AXe 会话超时**：iOS 27 偶发 `Timed out creating the simulator remote automation session`，按 `3/10/30s` 退避重试。
- **触摸全局失灵**：连底栏都点不动时（常在同机跑完单测或残留卡死 `axe` 进程后），先查自启后台进程，仍无响应就 `simctl shutdown` → `boot` → `bootstatus -b`。
- **循环哨兵与抓帧**：循环脚本必须记页面指纹（可见节点与坐标），两轮不变即判卡死退出；每步前校验目标真在，先清随机弹出的系统评分/权限弹窗；抓 1 秒级异步过渡按 1–1.5s 间隔轮询截图 + AX 摘 label 后按内容命名帧。

#### 3.4 视觉对比与防误判工程

- **多屏拼图一次看全貌**：多步链路、多语言或改前改后对比，用 `PIL` 把 2–6 张图拼成横向对比板一次读完。
- **缩略图有疑点必回全分辨率原图放大**：`sips -Z` 降采样会引入轻微模糊或淡痕，怀疑画质/残影/锯齿问题时，必须从原图 `crop` 放大 2–3 倍复核，别把缩放伪影当 App 缺陷。
- **APFS 零拷贝基线 A/B 对照**：改 UI 或渲染前用 `cp -Rc` 克隆基线编出 `old.app`，改完编 `new.app`，`simctl install` 秒切跑同一段脚本并排拼图。（以上脚本均见 `references/simulator-recipes.md`。）

#### 3.5 模拟器环境矩阵（不改代码测全状态）

| 验证维度 | `xcrun simctl` 用法 | 关键注意 |
|---|---|---|
| 首启序列 | `uninstall` → `install` → `launch` | 覆盖 `install` 不清沙箱；Keychain 删包后可能残留，测全新账号须 `erase` 或新机 |
| 语言与地区 | `launch "$UDID" "$BID" -AppleLanguages "(de)" -AppleLocale de_DE` | 系统级切换可用 `spawn ... defaults write -g` 后重启模拟器 |
| 深浅色 / 字号 | `ui "$UDID" appearance dark\|light`；`content_size extra-extra-large` | 测完恢复默认，避免污染后续截图 |
| 模拟定位 | `location "$UDID" set <lat>,<lon>` / `clear` | 坐标未变时部分系统版本会等满 10s 超时才返回缓存定位 |
| 隐私权限 | `privacy "$UDID" grant\|revoke\|reset <service> "$BID"` | 支持 `location`、`photos`、`camera`、`all` 等 |
| 相册灌图 | `addmedia "$UDID" img1.jpg img2.png` | 测选图、裁剪、上传链路前先灌标准横竖比样本 |
| 干净状态栏 | `status_bar "$UDID" override --time 9:41 --dataNetwork wifi --wifiBars 3 --batteryState charged --batteryLevel 100` | 出图对比去时间电量抖动，测完 `clear` |
| 深链与推送 | `openurl "$UDID" "<url>"`；`push "$UDID" "$BID" payload.apns` | 验证冷/热启动路由与通知跳转 |
| 窄屏 / iPad | `create <名> <设备类型> <运行时>` | 布局改动建议补测 375pt 窄屏或 iPad；专用机独立命名，别碰其他项目的模拟器 |

#### 3.6 运行时旁路观测

- **实时控制台增量对账**：`claunch`（`--stdout` / `--stderr` + `SIMCTL_CHILD_NSUnbufferedIO=YES`）配 `mark`/`new`，每步点击后立刻核对新发出的埋点与日志；**不要在独立回合命令行里后台挂 `--console-pty`**（命令退出回收子进程会把终端信号转发给 App 导致闪退回桌面，仅在守护进程/常驻终端里使用）。
- **沙箱持久化直读**：用 `simctl get_app_container "$UDID" "$BID" data` 找到 `Library/Preferences/$BID.plist`，用 Python `plistlib.load`（`sim-lib.sh` 的 `prefs`）通吃 `Date` / `Data` 等类型（`plutil -convert json` 遇到 `Date`/`Data` 会直接报错），也可直接查 `Caches` / `Documents` / SQLite。⚠️ **绝不用 `simctl spawn "$UDID" defaults read "$BID"`**（读的是模拟器全局域而非 App 沙箱域，恒空/0 易误判）。
- **系统日志与崩溃复核**：`simctl spawn "$UDID" log show --last 5m --style compact --predicate 'process == "<App>"'` 查运行时异常或 `unrecognized selector`，并查 `~/Library/Logs/DiagnosticReports` 有无新增崩盘记录。
- **零改动网络/事件探针**：`CFNetwork` 日志脱敏或需精确审计接口/事件时，按 `references/simulator-recipes.md` 编几十行 simulator-only `.dylib`，通过 `SIMCTL_CHILD_DYLD_INSERT_LIBRARIES` 注入，零源码改动。
- **分享导出取回**：`simctl pbsync` 不带图像剪贴板；走「保存到文件」后直捞 `Containers/Shared/AppGroup/<id>/File Provider Storage/`。

### 层 3' · 手势探针 —— 截图看不出的交互缺陷

视觉一模一样不代表交互没死（如限宽容器套在 `ScrollView` 外面造成两侧手势死区）。涉及布局容器、嵌套滚动或浮层遮罩时，须在页面中心与左右边缘发 `axe drag` 探针，对比动作前后锚点 AX 坐标位移（`y0` vs `y1`，脚本见 `references/simulator-recipes.md`）。**截图相同 ≠ 通过。**

### 层 4 · 接口与 Prompt 层 —— 正 / 负 / 边界三批样本

LLM prompt、过滤规则、校验逻辑改动必须打真实请求，三批齐测：

| 批次 | 验什么 | 判据 |
|---|---|---|
| 负样本 | 该拦的拦住了 | 全部命中拦截预期 |
| 正样本 | 不该拦的没误伤 | 全部正常返回 |
| 边界样本 | 最易被误伤的具体边缘 case | 逐个点名验，防过度收紧误杀合法输入 |

### 层 5 · 数据层 —— UI 动作 → 只读 SQL 对账

关键写路径在 UI 操作后立刻查库对账（提交落库字段、状态流转收敛、删除类多表计数归零）。只读 db 工具四条护栏：只读前缀白名单 / 拒多语句 / 凭据内存取用不落盘不回显 / 生产库独立确认旗标（如 `--confirm-prod`）。

### 层 6 · CI / 部署门禁

CI 没绿连 dry-run 都不碰；危险动作显式确认、prod 由负责人亲手跑。**按 job 级状态判**（pipeline 顶层常因手动部署 job 显示 `manual`）；解析日志前去 ANSI 色码；平台 API 单次 timeout 要容错重试；背景长任务一律用绝对路径（防前序 `cd` 污染 cwd 报 exit 127）。

## Step 2 · 审查双轨（仅在用户要求审查时做）

用户没要求就跳过本步，直接到 Step 3 报证据；有未验到的竞态或转场风险，在汇报里点明由用户定夺。

| 轨 | 管什么 | 怎么跑 | 收敛判据 |
|---|---|---|---|
| 对抗审查 workflow | 跨层契约 / 状态机 / 转场竞态 / DB 竞态 | 多视角并行找茬 → 逐条对抗验证杀误报 | 按项目约定或连续一轮零新发现 |
| 清单直审（如 `swiftui-pro`） | View 层规范与反模式 | 按清单直审，不起重型 workflow | 清单走完 |

**铁律：agent 的 finding 是待验证假设，不是事实**（实测误报率三到四成），逐条回源码或模拟器复核后再采信。

## Step 3 · 报证据（什么算合格）

**标准引用格式 = `文件:行号` + `commit hash`**，绝不用「应该没问题 / 已验证」结案。交付按需覆盖：编译无 error 与单测计数、模拟器关键帧或 A-B 拼图板 + 日志/plist 断言、三批样本矩阵、只读 SQL 断言、commit / CI job 号。

- **否定式证据必须报**：模拟器测不到的项（真机相机/打印机、本机共享网络断网等）不硬凑，点名「未验项 + 原因 + 替代兜底」。
- **推翻要留痕**：以「⚠️ 更正：撤回……」写清错因、反证与判据修正，保留旧记录不静默覆盖。

## 附 · 全 App 逐屏巡检（按需使用）

做系统性全量 UI / 多语言审计时再启用（日常改动直接在模拟器走用户链路）：先读代码穷举「页面 × 状态 × 到达路径」并补齐弹窗/键盘/空态/错态 → 按清单驱动截图 → 按链路组织成对比板或本地 HTML 报告，未触发的态如实标注。

## 十条硬性规则

1. **说「验不了」前必须先查** — 跑完 Step 0 再表态。
2. **显式锁 UDID 与 DerivedData** — 不用 `booted` 与机型 `name=`，同机重活串行。
3. **编译通过 ≠ 验过** — 交互、状态机、布局改动必上模拟器。
4. **双通道裁决** — 坐标只信 AX（缺失用裸帧现场算倍率），画面只信截图；半截 JSON 解析失败时「在」与「不在」均判假。
5. **微助手 + 单回合打包 + 原图/预览分离** — 动作、等待、AX、截图合进一回合，固定读 `s.png`；画质疑点回全分辨率原图放大。
6. **点击三级升级，精确滚用 `drag`，非 ASCII 走剪贴板** — `tap` → `physical` → `touch --delay 0.1`；先验 `UIKeyboardLayoutStar`；中文/小数走 `pbcopy` + Cmd+V。
7. **截图相同 ≠ 通过** — 布局/滚动/遮罩改动必补手势探针验坐标位移。
8. **界面与底层对账** — 配 `--stdout`/`--stderr`（带 `NSUnbufferedIO=YES`）增量日志、容器 `plistlib`、只读 SQL 或 dylib 探针，绝不用 `simctl spawn defaults read` 查 App 沙箱；测试开关绝不进提交。
9. **Prompt/规则必打正负边界三批样本；CI 没绿不碰部署** — 按 job 级判状态，prod 由负责人亲手跑。
10. **agent finding 逐条核实；证据带 `文件:行号` + commit，未验项点名报**。

## 常见问题排查表

| 症状 | 根因 | 解法 |
|---|---|---|
| 声称本地验不了但工具都在 | 跳过 Step 0 | 先跑工具链体检清单 |
| 包装错机或目标系统错配 | 用了 `booted` 或机型 `name=` | 全链路显式 `<UDID>` 与 `id=<UDID>` |
| `axe tap` 点不中 | 肉眼估坐标或窗口带边框截图 | 走 `describe-ui`；无 AX 时用裸帧现场算倍率 |
| SwiftUI 按钮 / iOS 26 底栏点不动 | 漏接零时长点击 | 升级 `--tap-style physical` 或 `axe touch --delay 0.1` |
| `axe swipe` 滚过头 | swipe 惯性大 | 改用 `axe drag --duration 1.0 --steps 40` |
| `axe type` 打空 / 中文或小数点失灵 | 未聚焦或美式 HID / 中文输入法限制 | 先等 `UIKeyboardLayoutStar`；中文/小数走 `pbcopy` + Cmd+V |
| 退格打出分号 | 误用 macOS 虚拟键码 51 | HID 退格键码为 42（`axe key 42`） |
| AXe 会话超时 / 转场半截 JSON | iOS 27 通道抖动或转场竞态 | 3/10/30s 退避；读树试 3 次且失败不判元素消失 |
| 整台模拟器收不到点击 | 刚跑完单测或残留 `axe` 占通道 | 清自启进程，必要时 `simctl shutdown` 后重启 |
| 转场后 AX 查无元素或旧页仍在 | AX 树滞后 | 以截图定状态，稳定后再读 AX |
| 预览图看见淡痕或模糊 | `sips -Z` 降采样伪影 | 回全分辨率原图 `crop` 放大 2–3 倍核实 |
| RTL 下固定坐标全点偏 | 界面左右镜像 | AX 坐标直接用；兜底固定坐标按 `screenWidth - x` 翻 |
| 循环脚本卡死在同一页 | emoji `--label` 匹配失败或弹窗挡路 | 回退坐标 tap + 页面指纹哨兵 + 每步前清弹窗 |
| 命令一结束 App 就闪退回桌面 | 后台挂了 `simctl launch --console-pty` 转发终端信号 | 改用 `--terminate-running-process --stdout=... --stderr=...` 配 `SIMCTL_CHILD_NSUnbufferedIO=YES` |
| 外部读 `UserDefaults` 恒空/0 或报 JSON 错 | `simctl defaults` 读了全局域，或 `plutil -convert json` 遇 `Date`/`Data` 失败 | 直读 `get_app_container ... data` 下 plist，用 Python `plistlib.load` 解析 |
| 首启弹窗复现不出 | 覆盖 `install` 不清沙箱 | `uninstall → install → launch`（Keychain 残留需 `erase`） |
| 模拟定位卡 10 秒才回调 | 坐标未变触发超时等待 | 换新坐标或先 `location clear` 再 `set` |
| CI 盯板空转或背景任务 exit 127 | 未去 ANSI 色码 / `cd` 污染 cwd | 解析前去色码、按 job 级判；背景任务一律绝对路径 |
