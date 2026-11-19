/** 功能域端点（调用面对齐 v1 api32.js；类型见 types.ts） */
import { api } from "./client";
import type {
  CaseRecord,
  CommonModel,
  DbModel,
  ModelSource,
  Paged,
  RunRecord,
  Scenario,
  ScriptMeta,
  SecretEntry,
  Task,
  TaskResult,
  TaskSpec,
  VersionEntry,
} from "../types";

export const listTasks = () => api.get<Paged<Task>>("/functional/tasks");
export const getTask = (id: string) => api.get<Task>(`/functional/tasks/${id}`);
export const createTask = (body: { name?: string; spec: TaskSpec }) =>
  api.post<Task>("/functional/tasks", body);
export const patchTask = (id: string, body: { name?: string; spec: TaskSpec }) =>
  api.patch<Task>(`/functional/tasks/${id}`, body);
export const deleteTask = (id: string) => api.del<unknown>(`/functional/tasks/${id}`);
export const runTask = (id: string) => api.post<Task>(`/functional/tasks/${id}/run`);
export const stopTask = (id: string) => api.post<Task>(`/functional/tasks/${id}/stop`);
export const retryTask = (id: string) => api.post<Task>(`/functional/tasks/${id}/retry`);
export const duplicateTask = (id: string) => api.post<Task>(`/functional/tasks/${id}/duplicate`);
export const getTaskResult = (id: string) =>
  api.get<{ result?: TaskResult }>(`/functional/tasks/${id}/result`);

export const getRun = (id: number | string) => api.get<RunRecord>(`/runs/${id}`);
export const getRunCases = (id: number | string) =>
  api.get<{ items: CaseRecord[] }>(`/runs/${id}/cases`);

export const listScenarios = () => api.get<Paged<Scenario>>("/functional/scenarios");
export const listScripts = () => api.get<Paged<ScriptMeta>>("/functional/scripts");

export const listVersions = () => api.get<Paged<VersionEntry>>("/versions");
export const createVersion = (version: string) =>
  api.post<VersionEntry>("/versions", { version });

export const listCommonModels = () => api.get<Paged<CommonModel>>("/common/models");
export const listDbModels = () => api.get<Paged<DbModel>>("/models");
export const listSecrets = () => api.get<Paged<SecretEntry>>("/secrets");

/** 版本结果库计数（统计卡「版本结果」；失败显示 —，对齐 v1 fail-soft） */
export async function countVersionResults(): Promise<number | null> {
  try {
    return (await api.get<Paged<unknown>>("/functional/version-results")).count ?? null;
  } catch {
    return null;
  }
}

/** 目标模型下拉数据源（对齐 v1 wireModels）：预制（common.yaml profile）+ 注册（DB 网关别名） */
export async function loadModelSources(): Promise<ModelSource[]> {
  const [common, db] = await Promise.all([
    listCommonModels().catch(() => ({ count: 0, items: [] as CommonModel[] })),
    listDbModels().catch(() => ({ count: 0, items: [] as DbModel[] })),
  ]);
  return [
    ...common.items.map((m) => ({
      key: `common:${m.name}`,
      label: `${m.name}${m.model ? ` · ${m.model}` : ""}（预制）`,
      target: { profile: m.name },
    })),
    ...db.items.map((m) => ({
      key: `db:${m.id}`,
      label: `${m.name}${m.model ? ` · ${m.model}` : ""}（注册）`,
      target: {
        type: "openai_compatible",
        base_url: m.base_url || "",
        model: m.model || "",
        ...(m.api_key_env ? { api_key_env: m.api_key_env } : {}),
      },
    })),
  ];
}
