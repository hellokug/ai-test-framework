/** 四域任务端点工厂（后端 domain_tasks 同形契约：functional/accuracy/perf/reliability
 * 的 tasks CRUD + run/stop/retry/duplicate/result 完全同构，差异只在路径前缀）。
 * 类型见 types.ts；调用面对齐 v1 各对接层。 */
import { api } from "./client";
import type { Paged, Task, TaskResult, TaskSpec } from "../types";

export type DomainKey = "functional" | "accuracy" | "perf" | "reliability";

/** 创建任务的执行方式（POST body.execute）：now = 创建即跑；manual = 仅创建 */
export interface TaskExecute {
  mode?: "now" | "scheduled" | "manual";
  at?: string;
}

export function domainTasks(domain: DomainKey) {
  const base = `/${domain}/tasks`;
  return {
    listTasks: () => api.get<Paged<Task>>(base),
    getTask: (id: string) => api.get<Task>(`${base}/${id}`),
    createTask: (body: { name?: string; spec: TaskSpec; execute?: TaskExecute }) =>
      api.post<Task>(base, body),
    patchTask: (id: string, body: { name?: string; spec: TaskSpec }) =>
      api.patch<Task>(`${base}/${id}`, body),
    deleteTask: (id: string) => api.del<unknown>(`${base}/${id}`),
    runTask: (id: string) => api.post<Task>(`${base}/${id}/run`),
    stopTask: (id: string, mode?: "graceful" | "force") =>
      api.post<Task>(`${base}/${id}/stop`, mode ? { mode } : undefined),
    retryTask: (id: string) => api.post<Task>(`${base}/${id}/retry`),
    duplicateTask: (id: string) => api.post<Task>(`${base}/${id}/duplicate`),
    getTaskResult: (id: string) => api.get<{ result?: TaskResult }>(`${base}/${id}/result`),
  };
}
