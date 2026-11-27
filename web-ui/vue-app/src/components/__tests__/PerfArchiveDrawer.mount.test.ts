// @vitest-environment jsdom
/** PerfArchiveDrawer 挂载测试：create 态（任务→轮次联选 + 版本行 + 参数 KV 行
 * 编译去空键/查重 + createPerfArchive 契约捕获）与 edit 态（PATCH 只动
 * params/notes/version，不触发 create）。api 层全打桩，负路径不发请求。 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";

const { liveStub, mockPerf, mockCommon, toastMock } = vi.hoisted(() => ({
  liveStub: { value: true },
  toastMock: vi.fn(),
  mockPerf: {
    listTasks: vi.fn(async () => ({
      count: 2,
      items: [
        {
          id: "task-a", name: "压测A", status: "succeeded",
          spec: { module: "perf", version: "v2.0" },
          result: { run_id: 6201 },
          history: [{ run_id: 6190, n: 1, status: "succeeded", finished_at: "2026-11-26T10:00:00" }],
        },
        { id: "task-b", name: "压测B", status: "pending", spec: {}, result: null, history: [] },
      ],
    })),
    createPerfArchive: vi.fn(async (_body: Record<string, unknown>) => ({ id: "a-new-001" })),
    updatePerfArchive: vi.fn(async (_id: string, _body?: Record<string, unknown>) => ({ id: "a-12345678" })),
  },
  mockCommon: {
    listVersions: vi.fn(async () => ({ count: 1, items: [{ version: "v2.0" }] })),
    createVersion: vi.fn(async () => ({ version: "v3.0" })),
  },
}));

vi.mock("../../api/client", () => ({
  live: liveStub,
  ensureLive: vi.fn(async () => true),
}));
vi.mock("../../api/perf", () => mockPerf);
vi.mock("../../api/common", () => mockCommon);
vi.mock("../../stores/toast", () => ({ toast: toastMock }));

import PerfArchiveDrawer from "../PerfArchiveDrawer.vue";
import type { PerfArchive } from "../../types";

function mkArchive(over: Partial<PerfArchive> = {}): PerfArchive {
  return {
    id: "a-12345678", run_id: 6201, task_id: "task-a", task_name: "压测A",
    engine: "evalscope-perf", version: "v2.0", model: "deepseek-chat",
    params: { batch_size: "4", 部署形态: "vLLM (tp=2)" }, notes: "初档",
    details: { overall: { qps: 4.2 }, levels: {} },
    created_at: "2026-11-26T18:00:00", updated_at: "2026-11-26T18:00:00",
    ...over,
  };
}

async function newDrawer(props: Record<string, unknown> = {}) {
  const w = mount(PerfArchiveDrawer, { props });
  await flushPromises(); // onMounted 的 ensureLive + 版本/任务取数
  return w;
}

function findSelect(w: ReturnType<typeof mount>, match: (label: string) => boolean) {
  return w.findAll("select").find((s) => s.findAll("option").some((o) => match(o.text())));
}

beforeEach(() => {
  vi.clearAllMocks();
  liveStub.value = true;
});

describe("PerfArchiveDrawer 挂载（create 态）", () => {
  it("分区齐全：来源 run/被测版本/人工参数/备注；任务下拉滤掉非终态", async () => {
    const w = await newDrawer({ prefill: null, editArchive: null });
    const heads = w.findAll(".sec-head b").map((h) => h.text());
    expect(heads).toEqual(["来源 run", "被测版本", "人工参数", "备注"]);
    const taskSel = findSelect(w, (t) => t.includes("压测A"));
    expect(taskSel).toBeTruthy();
    expect(taskSel!.findAll("option").some((o) => o.text().includes("压测B"))).toBe(false);
    expect(w.findAll("button").some((b) => b.text() === "＋ 新版本")).toBe(true);
  });

  it("选任务后轮次下拉出 history 轮 + 最新 run；缺版本提交不发请求", async () => {
    const w = await newDrawer({ prefill: null, editArchive: null });
    const taskSel = findSelect(w, (t) => t.includes("压测A"))!;
    await taskSel.setValue("task-a");
    await flushPromises();
    const roundSel = findSelect(w, (t) => t.includes("轮"));
    expect(roundSel).toBeTruthy();
    const opts = roundSel!.findAll("option").map((o) => o.element.value);
    expect(opts).toContain("6190");
    expect(opts).toContain("6201");
    await w.findAll("button").find((b) => b.text() === "归档")!.trigger("click");
    await flushPromises();
    expect(mockPerf.createPerfArchive).not.toHaveBeenCalled();
    expect(toastMock).toHaveBeenCalledWith(expect.stringContaining("版本"), true);
  });

  it("完整提交：参数行编译去空键 → createPerfArchive 契约 + emit saved", async () => {
    const w = await newDrawer({ prefill: null, editArchive: null });
    const taskSel = findSelect(w, (t) => t.includes("压测A"))!;
    await taskSel.setValue("task-a");
    const roundSel = findSelect(w, (t) => t.includes("轮"))!;
    await roundSel.setValue("6201");
    const verSel = findSelect(w, (t) => t === "v2.0")!;
    await verSel.setValue("v2.0");
    const keyInput = w.findAll("input").find((i) => i.attributes("placeholder")?.includes("参数名"))!;
    await keyInput.setValue("batch_size");
    const valInput = w.findAll("input").find((i) => i.attributes("placeholder")?.includes("值（如"))!;
    await valInput.setValue("8");
    await w.findAll("button").find((b) => b.text() === "归档")!.trigger("click");
    await flushPromises();
    expect(mockPerf.createPerfArchive).toHaveBeenCalledTimes(1);
    expect(mockPerf.createPerfArchive.mock.calls[0][0]).toEqual({
      run_id: "6201", version: "v2.0", params: { batch_size: "8" },
      notes: "", task_id: "task-a", task_name: "压测A",
    });
    expect(w.emitted("saved")).toBeTruthy();
    expect(w.emitted("close")).toBeTruthy();
  });

  it("prefill 态来源锁死（无任务下拉）+ 版本预填", async () => {
    const w = await newDrawer({
      prefill: { run_id: 6201, task_id: "task-a", task_name: "压测A", version: "v2.0" },
      editArchive: null,
    });
    expect(findSelect(w, (t) => t.includes("压测A"))).toBeFalsy();
    expect(w.text()).toContain("run #6201");
    const verSel = findSelect(w, (t) => t === "v2.0")!;
    expect((verSel.element as HTMLSelectElement).value).toBe("v2.0");
  });
});

describe("PerfArchiveDrawer 挂载（edit 态）", () => {
  it("参数行回填 + 提交走 PATCH 不走 create", async () => {
    const w = await newDrawer({ prefill: null, editArchive: mkArchive() });
    const keyInput = w.findAll("input").find((i) => i.attributes("placeholder")?.includes("参数名"))!;
    expect((keyInput.element as HTMLInputElement).value).toBe("batch_size");
    await w.findAll("button").find((b) => b.text() === "保存参数")!.trigger("click");
    await flushPromises();
    expect(mockPerf.updatePerfArchive).toHaveBeenCalledTimes(1);
    expect(mockPerf.updatePerfArchive.mock.calls[0]).toEqual([
      "a-12345678",
      { params: { batch_size: "4", 部署形态: "vLLM (tp=2)" }, notes: "初档", version: "v2.0" },
    ]);
    expect(mockPerf.createPerfArchive).not.toHaveBeenCalled();
    expect(w.emitted("saved")).toBeTruthy();
  });

  it("参数键重复提交被拒（toast 报错、不发请求）", async () => {
    const w = await newDrawer({ prefill: null, editArchive: mkArchive({ params: {} }) });
    const addBtn = w.findAll("button").find((b) => b.text() === "＋ 添加参数行")!;
    await addBtn.trigger("click");
    const keyInputs = w.findAll("input").filter((i) => i.attributes("placeholder")?.includes("参数名"));
    await keyInputs[0].setValue("batch_size");
    await keyInputs[1].setValue("batch_size");
    await w.findAll("button").find((b) => b.text() === "保存参数")!.trigger("click");
    await flushPromises();
    expect(mockPerf.updatePerfArchive).not.toHaveBeenCalled();
    expect(toastMock).toHaveBeenCalledWith(expect.stringContaining("重复"), true);
  });
});
