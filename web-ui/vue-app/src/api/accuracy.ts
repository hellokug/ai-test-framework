/** 精度域端点（调用面对齐 v1 api-acc3.js；spec 契约见 web-ui/TOOL-SUITE-PARAMS.md）。
 * tasks 家族走 domain 工厂；资产层：场景/脚本（suite raw spec）/rubric；
 * 数据源：evalscope 基准目录（/tools/benchmarks）、校准集（/datasets?type=accuracy）、
 * 逐样本明细（/runs/{id}/samples）。 */
import { api } from "./client";
import { domainTasks } from "./domain";
import type {
  AccSample,
  AccScriptDetail,
  AccScriptMeta,
  BenchmarkEntry,
  Paged,
  Rubric,
  RunLiveStats,
  RunLogs,
  RunRecord,
  Scenario,
  Task,
  TaskSpec,
} from "../types";

export const {
  listTasks,
  getTask,
  createTask,
  patchTask,
  deleteTask,
  runTask,
  stopTask,
  retryTask,
  duplicateTask,
  getTaskResult,
} = domainTasks("accuracy");

/** 断点续推（accuracy 专有端点，不在 domain 工厂——其余域无可续推断点）：
 * 终态任务从上次输出目录续跑，只补缺失样本（trigger=resume + resume=force）。 */
export const resumeTask = (id: string) =>
  api.post<Task>(`/accuracy/tasks/${id}/resume`);

export const getRun = (id: number | string) => api.get<RunRecord>(`/runs/${id}`);
/** 运行中实时统计（partial 汇总+进度+执行失败样本数）：仅运行态有数据，
 * 终态 404 → 由 /runs/{id} summaries 接替 */
export const getRunStats = (id: number | string) => api.get<RunLiveStats>(`/runs/${id}/stats`);
export const getRunSamples = (
  id: number | string,
  opts: { limit?: number; offset?: number; wrongOnly?: boolean } = {},
) => {
  const q = new URLSearchParams();
  if (opts.limit) q.set("limit", String(opts.limit));
  if (opts.offset) q.set("offset", String(opts.offset));
  if (opts.wrongOnly) q.set("wrong_only", "1");
  const qs = q.toString();
  return api.get<{ items: AccSample[]; count?: number }>(`/runs/${id}/samples${qs ? `?${qs}` : ""}`);
};
/** 四域通用执行日志（同 functional.getRunLogs）：all=true 收 work_dir 全产物分型 */
export const getRunLogs = (id: number | string, all = false) =>
  api.get<RunLogs>(`/runs/${id}/logs${all ? "?scope=all" : ""}`);

/* ---------------- 资产层：评估场景 / 脚本 ---------------- */

export const listScenarios = () => api.get<Paged<Scenario>>("/accuracy/scenarios");
export const createScenario = (body: {
  id: string;
  display_name?: string;
  dimension?: string;
  description?: string;
}) => api.post<Scenario>("/accuracy/scenarios", body);
export const deleteScenario = (id: string, force = false) =>
  api.del<unknown>(`/accuracy/scenarios/${encodeURIComponent(id)}${force ? "?force=true" : ""}`);

export const listScripts = (scenario?: string) =>
  api.get<Paged<AccScriptMeta>>(
    `/accuracy/scripts${scenario ? `?scenario=${encodeURIComponent(scenario)}` : ""}`,
  );
export const getScript = (id: string) =>
  api.get<AccScriptDetail>(`/accuracy/scripts/${encodeURIComponent(id)}`);
export const createScript = (body: {
  scenario_id: string;
  id: string;
  name?: string;
  description?: string;
  spec: TaskSpec;
}) => api.post<AccScriptDetail>("/accuracy/scripts", body);
export const patchScript = (
  id: string,
  body: { name?: string; description?: string; spec?: TaskSpec },
) => api.patch<AccScriptDetail>(`/accuracy/scripts/${encodeURIComponent(id)}`, body);
export const deleteScript = (id: string) =>
  api.del<unknown>(`/accuracy/scripts/${encodeURIComponent(id)}`);

/* ---------------- rubric 资产仓 ---------------- */

export const listRubrics = () => api.get<Paged<Rubric>>("/accuracy/rubrics");
export const createRubric = (body: { name: string; content: string; score_type?: string }) =>
  api.post<Rubric>("/accuracy/rubrics", body);
export const patchRubric = (id: string, body: { name?: string; content?: string; score_type?: string }) =>
  api.patch<Rubric>(`/accuracy/rubrics/${encodeURIComponent(id)}`, body);
export const deleteRubric = (id: string) =>
  api.del<unknown>(`/accuracy/rubrics/${encodeURIComponent(id)}`);

/* ---------------- 数据源 ---------------- */

/** evalscope 引擎基准目录（数据集选择器真目录；.venv 无 evalscope 时为空——页面给兜底提示） */
export const listBenchmarks = () =>
  api.get<Paged<BenchmarkEntry>>("/tools/benchmarks?engine=evalscope");

/** 校准集下拉（accuracy 类型平台数据集） */
export const listAccuracyDatasets = () =>
  api.get<Paged<{ name: string; notes?: string; [k: string]: unknown }>>("/datasets?type=accuracy");
