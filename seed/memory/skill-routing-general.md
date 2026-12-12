---
name: skill-routing-general
description: 密钥治理、多仓拓扑、云运维、Multica、长任务通知、公式预览、让 Antigravity 另出方案与去除 AI 写作痕迹对应的 skill
metadata:
  node_type: memory
  type: reference
---

下列场景**主动**调用对应 skill，无需等待用户点名。

- **整理或审计本机密钥、判断 token 能否删除、为新机器配置凭据**：`zephyr-secrets-hygiene`
  - 按"可读取范围"分层归位，登记册须可与命令对账，提供 `withkey` 按需加载器
  - 删除前须查明实际调用方，且只隔离、不直接删除
  - 纯方法论，不含脚本
- **"外层协作仓 + 多个独立业务代码仓"的拓扑**（确定多仓关联方式、初始化或接手 nested 项目、编写跨仓 git 运维 CLI）：`zephyr-nested-git`
  - 外层仓不含业务代码，仅存储指针 manifest
  - 约束固化在代码中：pull 仅允许 ff-only，push 禁止 force，fetch 失败不得吞没
- **配置云资源或由 agent 接管云账号运维**（对象存储、CDN、证书、DNS；线上 CDN 缓慢、握手失败、测速结果反复等问题的排查）：`zephyr-cloud-cli-ops`
  - 用户仅负责付费、开通与签发密钥，其余由 agent 通过 CLI 与 SDK 完成
  - 纯方法论
- **Multica 工作区操作**（向 agent 派发 issue、看板 / 轨迹 / 汇报、onboarding、出现 multica.ai URL）：`zephyr-multica-collab`
- **Multica 记忆读取**（完整读取 workspace 的 issue 网络、结论、轨迹与成本，只读）：`zephyr-multica-read`
- **外部长任务完成后主动通知**（CI、部署、远程队列等不会主动通知的任务；遵循"静默不等于正常"的哨兵纪律）：`zephyr-background-watch` ⚙️CC
- **在 Rex 终端中讲解数学、推导与含公式的习题**（用户反映公式无法渲染，或要求在右侧显示公式）：`zephyr-katex-pane`
  - 一课一份右栏讲稿：换课时用 `scripts/katex-pane show <<'NOTE' … NOTE` 整份替换；讲到下一点或临时插问时用 `add` 追加一节
  - 文字说明写在回复中
  - 结束时运行 `stop`，讲稿与缓存一并删除
- **让 Antigravity 对当前任务另出一份方案**（用户说"让 antigravity 也出个方案""丢给 agy 看看""看看 agy 的方案"）：`zephyr-agy-pane` ⚙️CC
  - 例外：仅由用户触发，不主动开启；须在 Rex 终端中
  - 传递用户原话，不夹带自己的方案、分析与倾向
- **去除 AI 写作痕迹**（编辑 AI 生成的文稿）：`humanizer` ⚙️CC（检测并改写 30 种 AI 写作特征）
- **为新项目安装红线与共享记忆**（用户说"安装 zephyr-scaffold-init 脚手架"）：`zephyr-scaffold-init`

相关：[[skill-library]]
