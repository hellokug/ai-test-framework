/** hash 路由（对齐 v1 `#/...` 习惯）：P1 实装功能域任务列表 + 详情；
 * 其余五域页面全部占位（组件从导航配置生成，逐阶段替换）。 */
import { createRouter, createWebHashHistory, type RouteRecordRaw } from "vue-router";
import FnTasksPage from "./pages/FnTasksPage.vue";
import FnTaskDetailPage from "./pages/FnTaskDetailPage.vue";
import PlaceholderPage from "./pages/PlaceholderPage.vue";
import { COMMON_PAGES, DOMAINS } from "./nav-config";

const placeholder = (label: string): Partial<RouteRecordRaw> & { component: typeof PlaceholderPage } => ({
  component: PlaceholderPage,
  props: { label },
});

/** 已实装路由（占位生成时排除） */
const IMPLEMENTED = new Set(["/functional/runs"]);

const placeholderRoutes: RouteRecordRaw[] = [
  ...DOMAINS.flatMap((d) =>
    d.pages
      .filter((p) => !IMPLEMENTED.has(p.to))
      .map(
        (p) =>
          ({
            path: p.to,
            ...placeholder(`${d.label} · ${p.label}`),
            meta: { domain: d.key },
          }) as RouteRecordRaw,
      ),
  ),
  ...COMMON_PAGES.map(
    (p) =>
      ({
        path: p.to,
        ...placeholder(`公共资源 · ${p.label}`),
        meta: { domain: "common" },
      }) as RouteRecordRaw,
  ),
];

export default createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/", redirect: "/functional/runs" },
    { path: "/functional", redirect: "/functional/runs" },
    {
      path: "/functional/runs",
      component: FnTasksPage,
      meta: { domain: "functional", label: "任务列表" },
    },
    {
      path: "/functional/tasks/:id",
      component: FnTaskDetailPage,
      meta: { domain: "functional", label: "任务详情" },
    },
    ...placeholderRoutes,
    { path: "/:pathMatch(.*)*", redirect: "/functional/runs" },
  ],
});
