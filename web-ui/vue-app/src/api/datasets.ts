/** 公共资源 · 数据集端点（调用面对齐 v1 api32.js 数据集段；后端 aite/web/routers/datasets.py）。
 * ⚠️ 静态段（settings/online）必须先于 /datasets/{ref} 声明——这里全是前端调用点，
 * 顺序无关，但路径拼法保持一致。下载走 <a href> 直链（不走 fetch）。 */
import { api } from "./client";
import type {
  BenchmarkEntry,
  DatasetEntry,
  DatasetSettings,
  HfSearchItem,
  Paged,
} from "../types";

/** 统一目录：catalog ⊕ 本机扫描合并总览 */
export const listDatasets = (type?: string) =>
  api.get<Paged<DatasetEntry>>(`/datasets${type ? `?type=${encodeURIComponent(type)}` : ""}`);

export const getDataset = (ref: string) => api.get<DatasetEntry>(`/datasets/${encodeURIComponent(ref)}`);
export const deleteDataset = (ref: string) => api.del<unknown>(`/datasets/${encodeURIComponent(ref)}`);
export const datasetDownloadUrl = (ref: string) => `/api/v1/datasets/${encodeURIComponent(ref)}/download`;

/* ---------------- 设置（四键；env > 设置文件 > config 默认） ---------------- */

export const getDatasetSettings = () => api.get<DatasetSettings>("/datasets/settings");
export const saveDatasetSettings = (patch: Partial<Record<"datasets_dir" | "cache_dir" | "hf_endpoint" | "remote_url", string>>) =>
  api.put<DatasetSettings>("/datasets/settings", patch);

/** 在线源连通性探测：HF 镜像 + 远程直链源两徽标 */
export const probeOnlineStatus = () =>
  api.get<{
    hf: { ok: boolean; latency_ms?: number; error?: string; status?: number };
    remote: { ok: boolean; configured?: boolean; latency_ms?: number; error?: string };
  }>("/datasets/online/status");

/** evalscope 原生基准全集 + 本机可用标记（≠ /tools/benchmarks：这里带 local/local_like） */
export const listOnlineDatasets = () =>
  api.get<Paged<BenchmarkEntry & { local?: string; local_like?: string; subset_count?: number }> & { local_ready?: number }>(
    "/datasets/online/datasets",
  );

/* ---------------- 四来源导入 ---------------- */

/** 上传文件（文本读入 JSON body；.jsonl/.json/.csv） */
export const uploadDataset = (body: {
  type: string;
  name: string;
  filename: string;
  content: string;
  notes?: string;
  force?: boolean;
  capabilities?: string[];
  ownership?: string;
}) => api.post<DatasetEntry>("/datasets/upload", body);

export const hfImport = (body: {
  hf_id: string;
  name?: string;
  type?: string;
  split?: string;
  subset?: string;
  n?: number;
  seed?: number;
  fields?: string;
  notes?: string;
  capabilities?: string[];
  ownership?: string;
}) => api.post<DatasetEntry>("/datasets/hf/import", body);

export const remoteImport = (body: {
  type: string;
  name: string;
  url: string;
  notes?: string;
  force?: boolean;
  capabilities?: string[];
  ownership?: string;
}) => api.post<DatasetEntry>("/datasets/remote/import", body);

export const functionalImport = (body: {
  name: string;
  jsonl: string;
  notes?: string;
  force?: boolean;
}) => api.post<DatasetEntry>("/datasets/functional/import", body);

/* ---------------- HF 全库搜索 / 详情提示 ---------------- */

export const hfSearch = (q: string, limit = 20) =>
  api.get<Paged<HfSearchItem>>(`/datasets/hf/search?q=${encodeURIComponent(q)}&limit=${limit}`);
export const hfDetail = (hfId: string) =>
  api.get<HfSearchItem & { files?: string[]; splits?: string[]; fields_hint?: string }>(
    `/datasets/hf/detail?hf_id=${encodeURIComponent(hfId)}`,
  );
