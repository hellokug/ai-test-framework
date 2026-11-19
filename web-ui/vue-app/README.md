# aite · Vue 3 前端（主线，P1）

Vue 3 + Vite + TypeScript 前端工程。**2026-11-19 owner 确认前端主航道切到这里**：
布局与功能面向 v1 静态稿（`web-ui/mockups/v1`）对齐，此后基于本工程迭代；v1 冻结
只修不增、作对齐参照与回退。对齐路线（见 `docs/roadmap.md` 前端主航道决策）：
P1 应用壳+功能域任务列表全功能（已交付）→ P2 详情全量留痕+功能域其余页 → P3 精度域
→ P4 公共资源域 → P5 perf+reliability。

## 命令

```bash
cd web-ui/vue-app
npm install        # 首次
npm run dev        # 开发（HMR，默认 5173；/api 走 vite proxy → AITE_API 或 127.0.0.1:8300）
npm run build      # 类型检查（vue-tsc）+ 构建到 dist/
npm test           # vitest 单测（分页语义对照 v1 render_check、api client 错误形状/探活回退）
```

## 结构

```
src/
  main.ts / router.ts / nav-config.ts   入口、hash 路由、五域页面导航配置（未对齐页占位）
  App.vue / components/AppShell.vue     壳 = TopNav（分组/搜索/主题）+ SideNav（域切换/计数）
  api/client.ts        接缝：FAPI 同款错误形状 + ensureLive() boot 探活门（取数前必须 await）+ LIVE/MOCK 徽标态
  api/functional.ts    功能域端点（tasks CRUD/run/stop/retry/duplicate、scenarios、versions、模型源）
  pages/               FnTasksPage（列表全功能）FnTaskDetailPage（详情基础版）PlaceholderPage
  components/          TaskTable(8列) TasksFilterBar PaginationBar(四能力) TaskFormDrawer(new/edit/copy)
                       ScenarioPicker(场景→用例两级) StatStrip StatusLamp ScoreBar Toaster LiveBadge …
  composables/         usePager（live2 分页语义纯函数）useTaskActions（操作+confirm）
  stores/              theme / toast / search / counts
  data/mock.ts         确定性 mock（与后端契约同形状，探活失败回退）
  styles/themes.css    一套主题 = 一组 CSS 变量（ember/violet/paper，localStorage 持久化）
  styles/base.css      组件层样式（只消费变量）
```

## 关键口径（踩过的坑）

- **boot 探活竞态**：页面/抽屉取数前必须 `await ensureLive()`（client.ts），否则探活未返回时
  会误走 mock 分支——LIVE 徽标亮着、表格却是假数据。
- **ScenarioPicker 单向事件**：选择器只向外发 `select` 事件；不要再加 modelValue 反向 watch
  重置选中集——emit→reset→emit 死循环会把主线程打满（新建抽屉一开页面假死，IAB 实测踩）。
- 零用例场景（无脚本行）恒为选中态、点击不切换——v1 renderFtPick 同款语义。
- 后端时间统一 UTC aware ISO，经 `utils/format.ts` 解析后按本地时区渲染。

## 部署

`npm run build` 产物 `dist/` 纯静态（不入库）：挂 `aite serve` 的 `/ui/`（`aite/web/app.py`
检测到 dist 自动挂载，改前端后需重跑 build + 重启 aite serve）；IAB/预览走
`web-ui/mockups/serve.py`（其 `/vue/` 同样映射 dist）。dev 模式 `npm run dev` +
vite proxy 直连同源 `/api`。
