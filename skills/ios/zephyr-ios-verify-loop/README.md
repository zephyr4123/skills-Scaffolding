# zephyr-ios-verify-loop

iOS 开发-验证闭环：**自己拿到证据再交付，别把验证甩给人。**

从长期真实 iOS 项目交付与数百轮模拟器实测轨迹中蒸馏出来的通用方法论，对 Claude Code、Antigravity、Codex 三引擎通用，全程纯命令行（`xcodebuild` / `xcrun simctl` / `axe` / `sips` / `plutil` / `python3`）+ 模型自带读图能力，不依赖任何 MCP。

## 心法

> **UI 上的每一次点击，都要能在底层状态（日志 / 持久化 / 数据库）里对上账。**
> **界面长什么样看截图，程序真干了什么看底层状态；只看一面都会漏。**

## 覆盖什么

| 步骤 | 内容 |
|---|---|
| Step 0 · 体检与锁目标 | 工具链核查清单（反「我本地验不了」）、显式 UDID、`-destination id=<UDID>`、固定 `-derivedDataPath`、重活串行 |
| Step 1 · 按层取证 | 编译隔离 → 可控后端与临时状态注入 → 模拟器端到端闭环 → 手势探针 → 接口正/负/边界样本 → 只读 SQL 对账 → CI 门禁 |
| 模拟器通用交互模型 | 双通道原则（AX 管坐标，截图管状态）、会话微助手 `lib.sh` + 单回合打包 + 原图/固定预览分离、点击三级升级与 `drag`/`pbcopy` 规程、PIL 拼图与 APFS 基线 A/B 对比、`simctl` 环境矩阵、运行时旁路观测（`--stdout`/`--stderr` 增量日志、容器 `plistlib`、`log show`、零改动 dylib 探针） |
| Step 2 · 审查双轨 | 仅在用户要求时启动：对抗审查 workflow + 清单直审；agent finding 逐条核实 |
| Step 3 · 报证据 | `文件:行号` + commit 规范、视觉与状态并报、未验项如实说明、推翻留痕 |
| `references/` | `sim-lib.sh`（兼容 bash/zsh 的会话微助手底座）与 `simulator-recipes.md`（PIL 拼图/放大、APFS 基线 A/B、临时开关、零改动 dylib 探针、手势探针配方） |

## 适用 / 不适用

- 适用：iOS（SwiftUI / UIKit）项目改动自验、模拟器交互调试、改前改后视觉对比、多语言/深色/大字号/权限/定位/异常态验证、端到端取证
- 不适用：非 iOS 项目；纯文档改动
