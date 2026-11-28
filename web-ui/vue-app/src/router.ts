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
import PerfTasksPage from "./pages/PerfTasksPage.vue";
import PerfTaskDetailPage from "./pages/PerfTaskDetailPage.vue";
import PerfScriptsPage from "./pages/PerfScriptsPage.vue";
import PerfDatasetsPage from "./pages/PerfDatasetsPage.vue";
import PerfArchivesPage from "./pages/PerfArchivesPage.vue";
import RelObsPage from "./pages/RelObsPage.vue";
import RelRunsPage from "./pages/RelRunsPage.vue";
import RelTaskDetailPage from "./pages/RelTaskDetailPage.vue";
import RelScenariosPage from "./pages/RelScenariosPage.vue";
import PlaceholderPage from "./pages/PlaceholderPage.vue";
import StyleGalleryPage from "./pages/StyleGalleryPage.vue";
import { COMMON_PAGES, DOMAINS } from "./nav-config";

const placeholder = (label: string): Partial<RouteRecordRaw> & { component: typeof PlaceholderPage } => ({
  component: PlaceholderPage,
  props: { label },
});

/** 已实装路由（占位生成时排除）——P5 后五域全量实装，占位集清空 */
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
  "/perf/runs",
  "/perf/scripts",
  "/perf/datasets",
  "/perf/archives",
  "/reliability/obs",
  "/reliability/runs",
  "/reliability/scenarios",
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
    {
      path: "/perf/runs",
      component: PerfTasksPage,
      meta: { domain: "perf", label: "任务列表" },
    },
    {
      path: "/perf/tasks/:id",
      component: PerfTaskDetailPage,
      meta: { domain: "perf", label: "任务详情" },
    },
    {
      path: "/perf/scripts",
      component: PerfScriptsPage,
      meta: { domain: "perf", label: "脚本库" },
    },
    {
      path: "/perf/datasets",
      component: PerfDatasetsPage,
      meta: { domain: "perf", label: "性能数据集" },
    },
    {
      path: "/perf/archives",
      component: PerfArchivesPage,
      meta: { domain: "perf", label: "版本归档" },
    },
    {
      path: "/reliability/obs",
      component: RelObsPage,
      meta: { domain: "reliability", label: "故障观测" },
    },
    {
      path: "/reliability/runs",
      component: RelRunsPage,
      meta: { domain: "reliability", label: "任务列表" },
    },
    {
      path: "/reliability/tasks/:id",
      component: RelTaskDetailPage,
      meta: { domain: "reliability", label: "实验详情" },
    },
    {
      path: "/reliability/scenarios",
      component: RelScenariosPage,
      meta: { domain: "reliability", label: "故障场景库" },
    },
    {
      path: "/style/templates",
      component: StyleGalleryPage,
      meta: { domain: "functional", label: "样式模板" },
    },
    ...placeholderRoutes,
    { path: "/:pathMatch(.*)*", redirect: "/functional/runs" },
  ],
});
