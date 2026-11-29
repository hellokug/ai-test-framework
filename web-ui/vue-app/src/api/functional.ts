/** 功能域端点（调用面对齐 v1 api32.js；类型见 types.ts）。
 * tasks 家族走 domain 工厂（四域同形契约），此处叠功能域专有资产端点。 */
import { api } from "./client";
import { domainTasks } from "./domain";
import type {
  CommonModel,
  DbModel,
  CaseRecord,
  DimTag,
  ModelSource,
  Paged,
  QualityBoard,
  RunRecord,
  RunLogs,
  RunLiveStats,
  Scenario,
  ScriptDetail,
  ScriptImportBody,
  ScriptMeta,
  ScriptSaveBody,
  ScriptSaveResult,
  SecretEntry,
  ToolEntry,
  VersionEntry,
  VersionResult,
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
} = domainTasks("functional");

export const getRun = (id: number | string) => api.get<RunRecord>(`/runs/${id}`);
export const getRunCases = (id: number | string) =>
  api.get<{ items: CaseRecord[] }>(`/runs/${id}/cases`);
/** 运行中实时统计（partial 汇总+进度+已完成用例）：仅运行态有数据，
 * 终态 404 → 由 /runs/{id} summaries 接替 */
export const getRunStats = (id: number | string) => api.get<RunLiveStats>(`/runs/${id}/stats`);
/** 四域通用执行日志（尾部截断）；fail-fast 轮 items 为空。
 * all=true 走 scope=all：work_dir 一层全产物分型（执行日志/junit/用例原始留痕/运行状态） */
export const getRunLogs = (id: number | string, all = false) =>
  api.get<RunLogs>(`/runs/${id}/logs${all ? "?scope=all" : ""}`);

/* ---------------- 资产层：评估场景 ---------------- */

export const listScenarios = () => api.get<Paged<Scenario>>("/functional/scenarios");
export const createScenario = (body: {
  id: string;
  display_name?: string;
  dimension?: string;
  description?: string;
}) => api.post<Scenario>("/functional/scenarios", body);
export const deleteScenario = (id: string, force = false) =>
  api.del<unknown>(`/functional/scenarios/${encodeURIComponent(id)}${force ? "?force=true" : ""}`);

/* ---------------- 资产层：脚本（数据行） ---------------- */

export const listScripts = (scenario?: string) =>
  api.get<Paged<ScriptMeta>>(
    `/functional/scripts${scenario ? `?scenario=${encodeURIComponent(scenario)}` : ""}`,
  );
export const getScript = (id: string) => api.get<ScriptDetail>(`/functional/scripts/${encodeURIComponent(id)}`);
export const createScript = (body: ScriptSaveBody) =>
  api.post<ScriptSaveResult>("/functional/scripts", body);
export const patchScript = (id: string, body: Partial<ScriptSaveBody>) =>
  api.patch<ScriptSaveResult>(`/functional/scripts/${encodeURIComponent(id)}`, body);
export const deleteScript = (id: string) =>
  api.del<unknown>(`/functional/scripts/${encodeURIComponent(id)}`);
export const importScript = (body: ScriptImportBody) =>
  api.post<ScriptSaveResult & { overwritten?: boolean }>("/functional/scripts/import", body);

/* ---------------- 工具库（OpenAI tools 条目） ---------------- */

export const listTools = () => api.get<Paged<ToolEntry>>("/functional/tools");
export const createTool = (schema: unknown) => api.post<unknown>("/functional/tools", schema);
export const updateTool = (name: string, schema: unknown) =>
  api.put<unknown>(`/functional/tools/${encodeURIComponent(name)}`, schema);
export const deleteTool = (name: string) =>
  api.del<unknown>(`/functional/tools/${encodeURIComponent(name)}`);

/* ---------------- 维度标签库（共享；精度域场景页也消费） ---------------- */

export const listDimTags = () => api.get<Paged<DimTag>>("/functional/dim-tags");
export const createDimTag = (name: string) => api.post<DimTag>("/functional/dim-tags", { name });

/* ---------------- 版本结果库 + 质量大屏 ---------------- */

export const listVersionResults = (model?: string) =>
  api.get<Paged<VersionResult>>(
    `/functional/version-results${model ? `?model=${encodeURIComponent(model)}` : ""}`,
  );
export const getQualityBoard = (model: string, target: string, baseline: string) =>
  api.get<QualityBoard>(
    `/functional/quality/board?model=${encodeURIComponent(model)}&target=${encodeURIComponent(target)}&baseline=${encodeURIComponent(baseline)}`,
  );

/* ---------------- 公共资源（任务抽屉/资产页共用） ---------------- */

export const listVersions = () => api.get<Paged<VersionEntry>>("/versions");
export const createVersion = (version: string) => api.post<VersionEntry>("/versions", { version });

export const listCommonModels = () => api.get<Paged<CommonModel>>("/common/models");
export const listDbModels = () => api.get<Paged<DbModel>>("/models");
export const listSecrets = () => api.get<Paged<SecretEntry>>("/secrets");

/** 版本结果库计数（统计卡「版本结果」；失败显示 —，对齐 v1 fail-soft） */
export async function countVersionResults(): Promise<number | null> {
  try {
    return (await listVersionResults()).count ?? null;
  } catch {
    return null;
  }
}

/** 目标模型下拉合并（纯函数，对齐 v1 wireModels 语义）：模型注册（POST /models）会把
 * 同名档案同步进 common.yaml，两来源各渲染一条重复项——同名只留预制一条
 * （Judge 等下游引用依赖预制条目的 profile，不能反向去重预制侧） */
export function mergeModelSources(common: CommonModel[], db: DbModel[]): ModelSource[] {
  const commonNames = new Set(common.map((m) => m.name));
  return [
    ...common.map((m) => ({
      key: `common:${m.name}`,
      label: `${m.name}${m.model ? ` · ${m.model}` : ""}（预制）`,
      target: { profile: m.name },
    })),
    ...db
      // RISK: 同名注册条目被静默隐藏（与预制同名的注册模型不再出现在下拉，属设计语义）
      .filter((m) => !commonNames.has(m.name))
      .map((m) => ({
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

/** 目标模型下拉数据源（对齐 v1 wireModels）：预制（common.yaml profile）+ 注册（DB 网关别名） */
export async function loadModelSources(): Promise<ModelSource[]> {
  const [common, db] = await Promise.all([
    listCommonModels().catch(() => ({ count: 0, items: [] as CommonModel[] })),
    listDbModels().catch(() => ({ count: 0, items: [] as DbModel[] })),
  ]);
  return mergeModelSources(common.items, db.items);
}
