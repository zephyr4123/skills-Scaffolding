---
name: skill-routing-ios
description: SwiftUI 视图、iOS 验证闭环与 iOS 全流程任务对应的 skill
metadata:
  node_type: memory
  type: reference
---

下列场景**主动**调用对应 skill，无需等待用户点名。

- **编写或修改 SwiftUI 视图与小组件**：`swiftui-design-principles`（原生设计规范）；代码审查配合 `swiftui-pro` 插件（九份参考清单）
- **修改完成后自行取得证据再交付，或在 iOS 模拟器上交互验证、视觉对比与环境巡检**：`zephyr-ios-verify-loop`
  - 先检查工具链并锁定显式 UDID 与 DerivedData，不以"本地无法验证"为由跳过
  - 模拟器双通道闭环（AX 管坐标、截图管状态）、会话微助手 `lib.sh` 单回合打包与原图/固定预览分离、点击升级与 `simctl` 环境矩阵、PIL A/B 对比及运行时旁路观测
  - 跨层取证（编译 / 本地服务与状态注入 / 模拟器与手势探针 / 接口正负边界样本 / 只读 SQL 对账）与规格化报证据；双轨审查仅在用户要求时进行
- **iOS 全流程**（需 `ios-swift-skills` 插件，上游目前无法安装）：
  - 模拟器调试：`ios-debugger-agent`
  - 性能：`swiftui-performance-audit` / `native-app-profiling`
  - 并发：`swift-concurrency-expert`
  - 视图与 UI：`swiftui-view-refactor` / `swiftui-ui-patterns` / `swiftui-liquid-glass`
  - 发布：`release-app-store-changelog` / `release-macos-spm-packaging`
  - 修复 issue：`github-issue-fix-flow`

相关：[[skill-library]]
