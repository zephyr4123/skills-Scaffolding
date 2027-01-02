---
name: skill-routing-frontend
description: 网页 UI、动效与手势交互任务对应的 skill（以 impeccable 为主导，四个动效 skill 分工明确）
metadata:
  node_type: memory
  type: reference
---

下列场景**主动**调用对应 skill，无需等待用户点名。四个动效 skill 仅适用于 Web，原生界面使用 `swiftui-design-principles`。

- **界面设计、评审与打磨的默认入口**：`impeccable`（24 个子命令与四模式分流，覆盖构建、审计、评审、精修、动效、live 浏览器迭代、`DESIGN.md` 与原生屏幕，内置 Rust 检测内核与反"AI 感"硬标准；Codex 下用 `$impeccable` 调用）
- **落地页与营销站，避免 AI 默认审美**：`frontend-design`
- **动效按任务分工**：
  - 编写过程中参考：`emil-design-eng`
  - 界面缺少动效、需判断何处应添加：`find-animation-opportunities`（只读，输出 5~7 条清单，并列出"已考虑但否决"的项）
  - 对已有动效整体盘点并排定改进顺序：`improve-animations`（只读审计，产出带精确数值的计划文件，交由他人实施）
  - 对单个 diff 做准入审查：`review-animations`（十条硬性标准，给出 Block/Approve；**须用户点名才启动**）
  - 直接实施修改：不使用以上四个 skill，改用 `impeccable animate`
- **手指驱动的交互**（拖拽、滑动关闭、bottom sheet、中途抓取反向）：`apple-design`（速度交接、动量落点、橡皮筋阻尼）
  - 组件手感参考 `emil-design-eng`，手势物理参考 `apple-design`
  - 二者均为叠加约束，不作为主导
- **能描述效果但不知道术语**：`animation-vocabulary`（术语反查，只给名称，不编写代码）
- **须用户点名才启动**（frontmatter 带 `disable-model-invocation`）：
  - `prototype`：为同一组件制作 3~5 个方向确有差异的可用版本供对比，选定的版本才写入代码（**会自动删除原型目录，不得在有未提交改动的工作区运行**）
  - `pick-ui-library`：19 条"任务 → 选用库"的指定对照表，**仅适用于 React Web**；存量项目以 package.json 与既定设计系统为准
- **自动生成整站**：`design-loop` ⚙️CC（接力式循环，逐页生成）

**原则**：设计类任务以 `impeccable` 为主导，`frontend-design` 等审美类 skill 作为叠加约束，不同时启用多个主导 skill。

相关：[[skill-library]] [[mcp-tools]]
