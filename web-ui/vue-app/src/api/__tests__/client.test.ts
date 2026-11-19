/** api client 单测：错误信息形状（`${status} ${detail}`）与 boot 探活 live/mock 回退。 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, live, probeLive } from "../client";

function stubFetch(
  impl: () => Promise<{ ok: boolean; status: number; statusText?: string; json: () => Promise<unknown> }>,
): void {
  vi.stubGlobal("fetch", vi.fn(impl));
}

afterEach(() => {
  vi.unstubAllGlobals();
  live.value = null;
});

describe("req 错误形状", () => {
  it("非 2xx：detail 存在时 `${status} ${json(detail)}`", async () => {
    stubFetch(async () => ({
      ok: false,
      status: 409,
      json: async () => ({ detail: "任务正在运行中" }),
    }));
    await expect(api.get("/functional/tasks/x")).rejects.toThrow('409 "任务正在运行中"');
  });

  it("非 2xx 且 body 非 JSON：回退 statusText", async () => {
    stubFetch(async () => ({
      ok: false,
      status: 502,
      statusText: "Bad Gateway",
      json: async () => {
        throw new Error("not json");
      },
    }));
    await expect(api.get("/x")).rejects.toThrow("502 Bad Gateway");
  });
});

describe("probeLive（boot 探活 → live/mock 回退）", () => {
  it("探活端点可达 → live=true", async () => {
    stubFetch(async () => ({ ok: true, status: 200, json: async () => ({ count: 0, items: [] }) }));
    await expect(probeLive()).resolves.toBe(true);
    expect(live.value).toBe(true);
  });

  it("后端不可达（网络错误）→ live=false，页面走 mock 回退", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new TypeError("backend unreachable");
    }));
    await expect(probeLive()).resolves.toBe(false);
    expect(live.value).toBe(false);
  });
});

describe("ApiError", () => {
  it("携带 status 供 404/409 分支判断", () => {
    const e = new ApiError(404, "404 not found");
    expect(e.status).toBe(404);
    expect(e.message).toBe("404 not found");
  });
});
