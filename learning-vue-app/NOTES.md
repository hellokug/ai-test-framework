# Teaching Notes（learning-vue-app 工作区）

- 主题：读懂 web-ui/vue-app。与根目录工作区（断言 DSL，2026-11-12 建档）分立——
  RESOURCES 规矩：不同主题另立 mission，不混学。
- 中文授课；代码示例一律真实文件 + 行号，禁止虚构 API；每课一个知识点；
  课后反馈闭环用可执行的读码/验证命令（rg 定位、`npm run build`、`npm test`）。
- owner 视角：管理者/评审者，不是全职前端。重点是「目录职责 + 链路落点 +
  影响面」，框架原理点到为止。
- 布局适配：仓库根目录已被断言工作区占用（MISSION.md/lessons/ 等在根下），
  本工作区收敛到 `learning-vue-app/` 子目录，内部结构相同
  （MISSION/RESOURCES/NOTES/lessons/reference/assets/learning-records）。
  assets/course.css 与 quiz.js 从根工作区拷贝复用，两份是拷贝关系、改动需各自维护。
- 课程主线（按 mission 排的候选序列，随 owner 兴趣调整）：
  ①目录地图与数据流（0001）→ ②SFC 解剖：script setup 逐段精读 →
  ③四域任务 API 工厂与「新增域」演练 → ④抽屉与表单（props/emit 契约）→
  ⑤stores 模块单例与跨页状态 → ⑥live/mock 双模与探活门 → ⑦图表链路（EChart + 主题桥）。
- 2026-11-21 首课（0001 目录地图+关键结构）：MISSION 为推断稿待 owner 确认；
  learning-records/ 未建——等 owner 完成自测/练习有证据后再记。
