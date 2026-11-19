# aite · Vue 3 前端（样板）

Vue 3 + Vite + TypeScript 实现的任务列表页，与 `web-ui/mockups/design-samples/task-list-v2.html`
纯 HTML 样板同观感。**不替代、不影响 v1 静态稿**（`web-ui/mockups/` 原样保留），
用于对比两条技术路线的维护成本后再定去向。

## 命令

```bash
cd web-ui/vue-app
npm install        # 首次
npm run dev        # 开发（HMR，默认 http://localhost:5173）
npm run build      # 类型检查（vue-tsc）+ 构建到 dist/
npm run preview    # 本地预览构建产物
```

## 目录

```
src/
  types.ts          领域模型（Task/TaskDetail/DomainStats…）
  api.ts            API 接缝层（当前 mock，换 fetch 只改这里）
  data/mock.ts      确定性 mock 数据
  styles/themes.css 主题系统：一套主题 = 一组 CSS 变量（内置 ember/violet/paper）
  styles/base.css   组件层样式（只消费变量，无硬编码颜色）
  components/       TopNav / StatStrip / FilterChips / TaskTable / PaginationBar /
                    TaskDrawer / StatusLamp / ScoreBar
  App.vue           页面编排（状态：主题、筛选、分页、选中任务）
```

## 维护成本答案（这版存在的意义）

- **改观感**：改 `themes.css` 的变量（全局生效）或 `base.css` 里对应组件的规则；组件逻辑不动。
- **换主题**：复制一段 `[data-theme="..."]` 改值 + `App.vue` 的 themes 数组加一项（TopNav
  色板 SWATCH 加个色），组件零改动。顶栏右侧三个圆点即主题切换演示。
- **接真实后端**：改 `api.ts` 三个函数为 fetch，`types.ts` 与后端契约对齐后全链路类型检查。
- **部署**：`npm run build` 产物 `dist/` 是纯静态文件，计划挂 `aite serve` 的 `/ui/`（待定）。

## 字体

Chakra Petch / IBM Plex Mono 走 jsdelivr fontsource（与 v1 页面 echarts 同 CDN，国内可达）；
断网回退系统字体，布局不受影响。
