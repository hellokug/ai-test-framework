/** 性能域端点（调用面对齐 v1 api-perf.js）：tasks 家族走 domain 工厂（stop 带
 * mode 双档）；时序 GET /runs/{id}/timeseries；负载生成 /perf/datasets。 */
import { api } from "./client";
import { domainTasks } from "./domain";
import type { Paged, PerfDataset, PerfGenBody, PerfScript, PerfScriptBody, PerfTimeseries, RunLogs, RunRecord, TaskSpec } from "../types";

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
