---
name: skill-name
description: Use when <触发场景> - <这个 skill 让模型做什么、达到什么效果>
# 适用引擎（必填，CI 会校验）。各引擎都能跑就都写；Codex 与 Antigravity 共用 ~/.agents/skills，须一并声明或一并不写；
# 内容依赖某引擎专有能力、或硬编码了 .claude/ 之类路径的，只写那一个 —— 诚实收窄优于假装通用。
engines: [claude-code, codex, antigravity]
---

# Skill 标题

一两句话说明这个 skill 的核心目的。

## 什么时候用

- 场景一
- 场景二
- 不适用：<明确说清什么情况不要用它>

## 怎么做

1. 第一步
2. 第二步
3. 第三步

## 红线

- 绝不 <禁止事项>
- 必须 <硬性要求>
