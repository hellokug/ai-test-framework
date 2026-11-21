# Mission: 读懂 web-ui/vue-app 前端代码

## Why
owner 是 aite 平台的管理者：vue-app 前端由 AI 会话按 v1 静态稿对齐实装（P1~P5，
2026-11-20 起为主线、v1 静态稿冻结）。owner 的目标不是亲手写前端，而是能独立
读代码：知道每个目录的职责、顺着一条交互找到代码落点，从而能验收前端改动、
判断改动影响面，不再依赖逐次让 AI 解释。

## Success looks like
- 拿到一个页面现象（如「分页档位」「行内按钮」），能自己定位 page → component → api 的链路落点
- 能说清一个前端改动会波及哪些层：api/client / domain 工厂 / pages / components / stores
- 能独立读懂一个 SFC 的 script setup 骨架（import 面 → ref 状态 → computed → watch → 模板事件）

## Constraints
- 中文授课；代码示例一律真实文件 + 行号，禁止虚构
- 每课只讲一个知识点；课后附可立即执行的读码/验证命令作反馈闭环
- 练习以「读码定位」为主，不改 web-ui/vue-app（并行会话可能正在认领该目录）

## Out of scope
- Vue 框架从零系统教学（响应式原理、虚拟 DOM）——按需点到，服务「读码」目标
- 后端 aite/ 各域引擎；静态稿 mockups/v1 是另一条前端线，不混学

---
*推断稿（2026-11-21 首课）：owner 未逐条确认，随时可修正。*
