/** 导航结构（页面清单对齐 v1 五域静态稿；未实现页由路由渲染占位组件） */

export interface NavPage {
  id: string;
  label: string;
  to: string;
  /** 侧栏真实计数徽章的 key（`${domain}:${pageId}`，stores/counts） */
  countKey?: string;
}

export interface NavDomain {
  key: "functional" | "accuracy" | "perf" | "reliability";
  label: string;
  entry: string;
  pages: NavPage[];
}

/** 顶栏分组（对齐 v1 TOP_NAV：任务管理聚合四域，其余走公共资源域） */
export const TOP_GROUPS: { label: string; to: string; match: (path: string) => boolean }[] = [
  {
    label: "任务管理",
    to: "/functional/runs",
    match: (p) =>
      ["/functional/", "/accuracy/", "/perf/", "/reliability/"].some((x) => p.startsWith(x)) &&
      !(p.startsWith("/common/tasks")),
  },
  { label: "数据集管理", to: "/common/datasets", match: (p) => p.startsWith("/common/datasets") },
  {
    label: "模型管理",
    to: "/common/models",
    match: (p) =>
      ["/common/models", "/common/versions", "/common/secrets", "/common/rubrics"].some((x) =>
        p.startsWith(x),
      ),
  },
  { label: "执行机管理", to: "/common/agents", match: (p) => p.startsWith("/common/agents") },
];

export const DOMAINS: NavDomain[] = [
  {
    key: "functional",
    label: "功能域",
    entry: "/functional/runs",
    pages: [
      { id: "runs", label: "任务列表", to: "/functional/runs", countKey: "functional:runs" },
      { id: "scenarios", label: "评估场景", to: "/functional/scenarios", countKey: "functional:scenarios" },
      { id: "scripts", label: "脚本库", to: "/functional/scripts", countKey: "functional:scripts" },
      { id: "tools", label: "工具库", to: "/functional/tools" },
      { id: "vresults", label: "版本结果库", to: "/functional/vresults" },
      { id: "board", label: "质量大屏", to: "/functional/board" },
    ],
  },
  {
    key: "accuracy",
    label: "精度域",
    entry: "/accuracy/runs",
    pages: [
      { id: "runs", label: "任务列表", to: "/accuracy/runs", countKey: "accuracy:runs" },
      { id: "scenarios", label: "评估场景", to: "/accuracy/scenarios", countKey: "accuracy:scenarios" },
      { id: "scripts", label: "脚本库", to: "/accuracy/scripts", countKey: "accuracy:scripts" },
      { id: "trends", label: "趋势对比", to: "/accuracy/trends" },
      { id: "manual", label: "人工评测", to: "/accuracy/manual" },
    ],
  },
  {
    key: "perf",
    label: "性能域",
    entry: "/perf/runs",
    pages: [
      { id: "runs", label: "任务列表", to: "/perf/runs", countKey: "perf:runs" },
      { id: "scripts", label: "脚本库", to: "/perf/scripts", countKey: "perf:scripts" },
      { id: "datasets", label: "性能数据集", to: "/perf/datasets" },
      { id: "archives", label: "版本归档", to: "/perf/archives" },
    ],
  },
  {
    key: "reliability",
    label: "可靠性域",
    entry: "/reliability/obs",
    pages: [
      { id: "obs", label: "故障观测", to: "/reliability/obs" },
      { id: "runs", label: "任务列表", to: "/reliability/runs", countKey: "reliability:runs" },
      { id: "scenarios", label: "故障场景库", to: "/reliability/scenarios" },
    ],
  },
];

/** 公共资源域（v1 common2）：P1 侧栏平铺全量页（v1 的分组/单页通栏逻辑后续对齐时再收） */
export const COMMON_PAGES: NavPage[] = [
  { id: "datasets", label: "数据集目录", to: "/common/datasets" },
  { id: "models", label: "模型管理", to: "/common/models" },
  { id: "rubrics", label: "Rubric 管理", to: "/common/rubrics" },
  { id: "versions", label: "版本管理", to: "/common/versions" },
  { id: "secrets", label: "密钥管理", to: "/common/secrets" },
  { id: "agents", label: "执行机", to: "/common/agents" },
  { id: "tasks", label: "后台任务", to: "/common/tasks" },
];
