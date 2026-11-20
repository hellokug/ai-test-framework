/** hash 路由（对齐 v1 `#/...` 习惯）：P2 实装功能域全部页面 + 详情；
 * 其余域页面占位（组件从导航配置生成，逐阶段替换）。 */
import { createRouter, createWebHashHistory, type RouteRecordRaw } from "vue-router";
import FnTasksPage from "./pages/FnTasksPage.vue";
import FnTaskDetailPage from "./pages/FnTaskDetailPage.vue";
import FnScenariosPage from "./pages/FnScenariosPage.vue";
import FnScriptsPage from "./pages/FnScriptsPage.vue";
import FnToolsPage from "./pages/FnToolsPage.vue";
import FnVResultsPage from "./pages/FnVResultsPage.vue";
import FnBoardPage from "./pages/FnBoardPage.vue";
import AccTasksPage from "./pages/AccTasksPage.vue";
import AccTaskDetailPage from "./pages/AccTaskDetailPage.vue";
import AccScenariosPage from "./pages/AccScenariosPage.vue";
import AccScriptsPage from "./pages/AccScriptsPage.vue";
import AccTrendsPage from "./pages/AccTrendsPage.vue";
import AccManualPage from "./pages/AccManualPage.vue";
import DatasetsPage from "./pages/DatasetsPage.vue";
import ModelsPage from "./pages/ModelsPage.vue";
import RubricsPage from "./pages/RubricsPage.vue";
import VersionsPage from "./pages/VersionsPage.vue";
import SecretsPage from "./pages/SecretsPage.vue";
import AgentsPage from "./pages/AgentsPage.vue";
import BgTasksPage from "./pages/BgTasksPage.vue";
import PlaceholderPage from "./pages/PlaceholderPage.vue";
import { COMMON_PAGES, DOMAINS } from "./nav-config";

const placeholder = (label: string): Partial<RouteRecordRaw> & { component: typeof PlaceholderPage } => ({
  component: PlaceholderPage,
  props: { label },
});

/** 已实装路由（占位生成时排除） */
const IMPLEMENTED = new Set([
  "/functional/runs",
  "/functional/scenarios",
  "/functional/scripts",
  "/functional/tools",
  "/functional/vresults",
  "/functional/board",
  "/accuracy/runs",
  "/accuracy/scenarios",
  "/accuracy/scripts",
  "/accuracy/trends",
  "/accuracy/manual",
  "/common/datasets",
  "/common/models",
  "/common/rubrics",
  "/common/versions",
  "/common/secrets",
  "/common/agents",
  "/common/tasks",
]);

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
    {
      path: "/functional/scenarios",
      component: FnScenariosPage,
      meta: { domain: "functional", label: "评估场景" },
    },
    {
      path: "/functional/scripts",
      component: FnScriptsPage,
      meta: { domain: "functional", label: "脚本库" },
    },
    {
      path: "/functional/tools",
      component: FnToolsPage,
      meta: { domain: "functional", label: "工具库" },
    },
    {
      path: "/functional/vresults",
      component: FnVResultsPage,
      meta: { domain: "functional", label: "版本结果库" },
    },
    {
      path: "/functional/board",
      component: FnBoardPage,
      meta: { domain: "functional", label: "质量大屏" },
    },
    {
      path: "/accuracy/runs",
      component: AccTasksPage,
      meta: { domain: "accuracy", label: "任务列表" },
    },
    {
      path: "/accuracy/tasks/:id",
      component: AccTaskDetailPage,
      meta: { domain: "accuracy", label: "任务详情" },
    },
    {
      path: "/accuracy/scenarios",
      component: AccScenariosPage,
      meta: { domain: "accuracy", label: "评估场景" },
    },
    {
      path: "/accuracy/scripts",
      component: AccScriptsPage,
      meta: { domain: "accuracy", label: "脚本库" },
    },
    {
      path: "/accuracy/trends",
      component: AccTrendsPage,
      meta: { domain: "accuracy", label: "趋势对比" },
    },
    {
      path: "/accuracy/manual",
      component: AccManualPage,
      meta: { domain: "accuracy", label: "人工评测" },
    },
    {
      path: "/common/datasets",
      component: DatasetsPage,
      meta: { domain: "common", label: "数据集目录" },
    },
    {
      path: "/common/models",
      component: ModelsPage,
      meta: { domain: "common", label: "模型管理" },
    },
    {
      path: "/common/rubrics",
      component: RubricsPage,
      meta: { domain: "common", label: "Rubric 管理" },
    },
    {
      path: "/common/versions",
      component: VersionsPage,
      meta: { domain: "common", label: "版本管理" },
    },
    {
      path: "/common/secrets",
      component: SecretsPage,
      meta: { domain: "common", label: "密钥管理" },
    },
    {
      path: "/common/agents",
      component: AgentsPage,
      meta: { domain: "common", label: "执行机" },
    },
    {
      path: "/common/tasks",
      component: BgTasksPage,
      meta: { domain: "common", label: "后台任务" },
    },
    ...placeholderRoutes,
    { path: "/:pathMatch(.*)*", redirect: "/functional/runs" },
  ],
});
