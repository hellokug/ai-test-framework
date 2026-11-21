# vue-app 前端 Resources

## Knowledge（本项目内——最高信任源就是代码本身）

- `web-ui/vue-app/src/api/client.ts` — 全站唯一 fetch 出入口 + live/mock 双模接缝：
  `req` 错误形状 L19-34、api 五动词 L36-42、probeLive L45-53、ensureLive 探活门
  L60-66。用法：一切「请求/错误/双模」语义争议以它为准。
- `web-ui/vue-app/src/api/domain.ts` — 四域任务端点工厂 L15-32：tasks CRUD +
  run/stop/retry/duplicate/result 十个端点写一次，四域各解构一份
  （`functional.ts:26-37` 为实物）。用法：新增域任务端点先想工厂。
- `web-ui/vue-app/src/router.ts` — 全量路由表 L93-246；hash 模式 L94；未实装页
  占位路由由 nav-config 生成（L70-91）。用法：URL 与页面组件对应关系以此为准。
- `web-ui/vue-app/src/nav-config.ts` — 五域导航数据：DOMAINS L39-86、
  COMMON_PAGES L89-97、TOP_GROUPS L19-37。用法：侧栏/顶栏/占位路由都由它生成。
- `web-ui/vue-app/src/types.ts` — 前端领域模型：TaskStatus 七态状态机 L5-12、
  终态集合 L15-20、中文标签 L26-34、TaskSpec L45-68。用法：任务字段语义以此为准。
- `web-ui/vue-app/src/components/AppShell.vue` — 布局壳：TopNav L9 + SideNav L11
  + `<router-view>` L13 + Toaster L17。用法：全局布局改动从这里入手。
- `AGENTS.md`「Vue 前端任务列表链路」触点段 — 已踩坑速查：ensureLive 探活门、
  ScenarioPicker 单向 select 事件、图表 getChartTheme() 主题桥、后端形状差异
  三条（AVG_KEY / quality board 三参 / hash query watch）、改按钮文案先搜
  `__tests__` 文本断言。用法：改前端前过一遍已知坑。
- `web-ui/HANDOVER.md` — 前端交接账本（改动记录按日期追加在末尾）。

## Knowledge（框架外部）

- [Vue 3 官方中文文档 · 指南](https://cn.vuejs.org/guide/introduction.html) —
  框架语义唯一权威：script setup、ref/computed/watch、组件 props/emit。
  用法：课程讲到框架概念时的一手出处，读码卡壳时先查它。
- [Vue Router 中文文档](https://router.vuejs.org/zh/) — hash 模式、动态路由段
  （`/tasks/:id`）、导航守卫。用法：读 router.ts 遇到不认识的 API 时查。

## Wisdom (Communities)

- 暂无外部社区需求：框架语义问题直接查上方官方文档，或回到会话问 AI 老师；
  本仓库内部问题对照代码。owner 未表达加入外部社区的意愿，不主动推荐。

## Gaps

- 暂无。若后续想系统学 Vue 响应式原理（dep/effect 机制），属框架深水区，
  到时候再补资源；当前 mission 只需要「读得懂」层面的框架语义。
