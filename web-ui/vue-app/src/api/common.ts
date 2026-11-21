/** 公共资源 · 版本/密钥/模型注册端点（对齐 v1 common2 各页 + api32.js）。
 * rubric 资产在 api/accuracy.ts（域归属精度）；版本创建表单/任务抽屉共用。 */
import { api } from "./client";
import type { CommonModel, DbModel, Paged, SecretEntry, VersionEntry } from "../types";

/* ---------------- 版本注册表（全局，与模型无关） ---------------- */

export const listVersions = () => api.get<Paged<VersionEntry>>("/versions");
export const createVersion = (version: string, description?: string) =>
  api.post<VersionEntry>("/versions", { version, description });
export const deleteVersion = (versionId: string) =>
  api.del<unknown>(`/versions/${encodeURIComponent(versionId)}`);

/* ---------------- 密钥库（掩码表 + 录入即归档） ---------------- */

export const listSecrets = () => api.get<Paged<SecretEntry>>("/secrets");
export const putSecret = (name: string, value: string) =>
  api.put<unknown>(`/secrets/${encodeURIComponent(name)}`, { value });
export const deleteSecret = (name: string) =>
  api.del<unknown>(`/secrets/${encodeURIComponent(name)}`);

/* ---------------- 模型注册（DB openai_compatible 网关别名） ---------------- */

export const listCommonModels = () => api.get<Paged<CommonModel>>("/common/models");
export const listDbModels = () => api.get<Paged<DbModel>>("/models");
export const createModel = (body: {
  name: string;
  type?: string;
  base_url?: string;
  model?: string;
  api_key_env?: string;
}) => api.post<DbModel & { key_archived?: string }>("/models", body);
export const updateModel = (modelId: string, body: Partial<{ name: string; base_url: string; model: string; api_key_env: string }>) =>
  api.put<DbModel>(`/models/${encodeURIComponent(modelId)}`, body);
export const deleteModel = (name: string) =>
  api.del<unknown>(`/models/${encodeURIComponent(name)}`);
