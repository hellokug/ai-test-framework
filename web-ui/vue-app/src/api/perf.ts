/** 性能域端点（调用面对齐 v1 api-perf.js）：tasks 家族走 domain 工厂（stop 带
 * mode 双档）；时序 GET /runs/{id}/timeseries；负载生成 /perf/datasets。 */
import { api } from "./client";
import { domainTasks } from "./domain";
import type { Paged, PerfDataset, PerfGenBody, PerfTimeseries, RunLogs, RunRecord, TaskSpec } from "../types";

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
