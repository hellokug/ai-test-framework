/** 性能域端点（调用面对齐 v1 api-perf.js）：tasks 家族走 domain 工厂（stop 带
 * mode 双档）；时序 GET /runs/{id}/timeseries；负载生成 /perf/datasets。 */
import { api } from "./client";
import { domainTasks } from "./domain";
import type { Paged, PerfArchive, PerfArchiveIn, PerfCompareResult, PerfDataset, PerfGenBody, PerfScript, PerfScriptBody, PerfTimeseries, RequestTracePage, RunLogs, RunRecord, TaskSpec } from "../types";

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
} = domainTasks("perf");

export const getRun = (id: number | string) => api.get<RunRecord>(`/runs/${id}`);
export const getRunTimeseries = (id: number | string) =>
  api.get<PerfTimeseries>(`/runs/${id}/timeseries`);
/** 四域通用执行日志；all=true 走 scope=all 收 work_dir 全产物分型。404（旧 run
 * 无 work_dir）由调用方 catch 降级为 null */
export const getRunLogs = (id: number | string, all = false) =>
  api.get<RunLogs>(`/runs/${id}/logs${all ? "?scope=all" : ""}`);
/** 压测每请求留痕（perf/locust 统一形状；message 内容后端已打码 ***）。
 * 404（非压测 run / 无 work_dir）由调用方 catch 降级为 null */
export const getRunRequests = (
  id: number | string,
  query: { level?: string; failed?: boolean; q?: string; offset?: number; limit?: number } = {},
) => {
  const qp = new URLSearchParams();
  if (query.level) qp.set("level", query.level);
  if (query.failed) qp.set("failed", "true");
  if (query.q) qp.set("q", query.q);
  if (query.offset) qp.set("offset", String(query.offset));
  if (query.limit) qp.set("limit", String(query.limit));
  const s = qp.toString();
  return api.get<RequestTracePage>(`/runs/${id}/requests${s ? `?${s}` : ""}`);
};

/* ---------------- 性能数据集（生成负载） ---------------- */

export const listPerfDatasets = () => api.get<Paged<PerfDataset>>("/perf/datasets");
/** 干跑校验：返回将被固化的 spec（不落盘），表单实时反馈 */
export const validatePerfDataset = (body: PerfGenBody) =>
  api.post<{ spec: TaskSpec }>("/perf/datasets/validate", body);
export const savePerfDataset = (body: PerfGenBody) =>
  api.post<PerfDataset>("/perf/datasets", body);

/* ---------------- 脚本库（编排 spec 快照） ---------------- */

export const listPerfScripts = () => api.get<Paged<PerfScript>>("/perf/scripts");
export const getPerfScript = (id: string) =>
  api.get<PerfScript>(`/perf/scripts/${encodeURIComponent(id)}`);
export const createPerfScript = (body: PerfScriptBody) =>
  api.post<PerfScript>("/perf/scripts", body);
export const patchPerfScript = (id: string, body: Partial<PerfScriptBody>) =>
  api.patch<PerfScript>(`/perf/scripts/${encodeURIComponent(id)}`, body);
export const deletePerfScript = (id: string) =>
  api.del<{ deleted: boolean; id: string }>(`/perf/scripts/${encodeURIComponent(id)}`);

/* ---------------- 版本归档 + 对比（手动归档，人工参数） ---------------- */

export const listPerfArchives = (version?: string) =>
  api.get<Paged<PerfArchive>>(`/perf/archives${version ? `?version=${encodeURIComponent(version)}` : ""}`);
/** 手动归档一档：run 结果快照 + 人工参数；同 run 重复归档 409 */
export const createPerfArchive = (body: PerfArchiveIn) =>
  api.post<PerfArchive>("/perf/archives", body);
/** 只补录/修订人工参数/备注/版本（结果快照不可改） */
export const updatePerfArchive = (
  id: string,
  body: { params?: Record<string, string>; notes?: string; version?: string },
) => api.patch<PerfArchive>(`/perf/archives/${encodeURIComponent(id)}`, body);
export const deletePerfArchive = (id: string) =>
  api.del<unknown>(`/perf/archives/${encodeURIComponent(id)}`);
/** ids 逗号分隔 ≥2 个（顺序即列序）；baseline 缺省取第一个 */
export const comparePerfArchives = (ids: (string | number)[], baseline?: string) => {
  const q = new URLSearchParams({ ids: ids.map(String).join(",") });
  if (baseline) q.set("baseline", baseline);
  return api.get<PerfCompareResult>(`/perf/archives/compare?${q.toString()}`);
};
