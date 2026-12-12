---
name: skill-routing-ios
description: SwiftUI 视图、iOS 验证闭环与 iOS 全流程任务对应的 skill
metadata:
  node_type: memory
  type: reference
---

下列场景**主动**调用对应 skill，无需等待用户点名。

- **编写或修改 SwiftUI 视图与小组件**：`swiftui-design-principles`（原生设计规范）；代码审查配合 `swiftui-pro` 插件（九份参考清单）
- **修改完成后自行取得证据再交付**：`zephyr-ios-verify-loop`
  - 先检查工具链，不以"本地无法验证"为由跳过
  - 按层取证：编译 / 本地同镜像服务 / 模拟器点击驱动 AXe / 手势探针 / 接口正反边界样本 / 只读 SQL 对账
  - 按规格报告证据；双轨审查仅在用户要求时进行；含 20 余条实测问题
- **iOS 全流程**（需 `ios-swift-skills` 插件，上游目前无法安装）：
  - 模拟器调试：`ios-debugger-agent`
  - 性能：`swiftui-performance-audit` / `native-app-profiling`
  - 并发：`swift-concurrency-expert`
  - 视图与 UI：`swiftui-view-refactor` / `swiftui-ui-patterns` / `swiftui-liquid-glass`
  - 发布：`release-app-store-changelog` / `release-macos-spm-packaging`
  - 修复 issue：`github-issue-fix-flow`

相关：[[skill-library]]
