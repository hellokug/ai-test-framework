/** API 客户端：语义对齐 v1 FAPI——base /api/v1、错误信息 `${status} ${detail}`。
 * boot 探活（GET /functional/scenarios）决定 live/mock 双模；探活结果挂响应式
 * live，徽标由 LiveBadge 呈现，mock 回退由各页消费。 */
import { ref } from "vue";

const BASE = "/api/v1";

/** null = 探活中；true = live（真数据读写）；false = mock（假数据演示） */
export const live = ref<boolean | null>(null);

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const resp = await fetch(BASE + path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const data: unknown = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const detail =
      (data as { detail?: unknown }).detail !== undefined
        ? JSON.stringify((data as { detail?: unknown }).detail)
        : resp.statusText;
    throw new ApiError(resp.status, `${resp.status} ${detail}`);
  }
  return data as T;
}

export const api = {
  get: <T>(p: string) => req<T>("GET", p),
  post: <T>(p: string, b?: unknown) => req<T>("POST", p, b ?? {}),
  patch: <T>(p: string, b?: unknown) => req<T>("PATCH", p, b),
  put: <T>(p: string, b?: unknown) => req<T>("PUT", p, b),
  del: <T>(p: string) => req<T>("DELETE", p),
};

/** boot 探活：后端可达即 live（同 v1 fapiBoot 的 GET /functional/scenarios 口径） */
export async function probeLive(): Promise<boolean> {
  try {
    await api.get("/functional/scenarios");
    live.value = true;
  } catch {
    live.value = false;
  }
  return live.value;
}

let probing: Promise<boolean> | null = null;

/** 探活就绪门：main.ts 已提前发起探活，这里复用同一次 Promise；
 * 页面/抽屉加载数据前必须 await 它，否则探活未返回时会误走 mock 分支
 * （boot 竞态：LIVE 徽标亮着、表格却是假数据——IAB 实测踩过）。 */
export function ensureLive(): Promise<boolean> {
  if (live.value !== null) return Promise.resolve(live.value);
  probing ??= probeLive().finally(() => {
    probing = null;
  });
  return probing;
}
