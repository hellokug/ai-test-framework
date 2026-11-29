// @vitest-environment jsdom
/** AccFormDrawer 挂载测试（自定义六卡 × 参数银行）：generation_config 序列化
 * （stop→stop_seqs 映射、seed/thinking 域专属、高级 JSON 同键覆盖）与 edit 态
 * 回填（stop_seqs→stop、非银行 gc 长尾收进 advJson 保留）。api 层全打桩，
 * edit 态提交走 patchTask 捕获 spec 断言契约。 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";

const { liveStub, mockA, mockF } = vi.hoisted(() => ({
  liveStub: { value: true },
  mockA: {
    listScripts: vi.fn(async () => ({ count: 0, items: [] })),
    listBenchmarks: vi.fn(async () => ({ count: 1, items: [{ name: "ceval" }] })),
    listRubrics: vi.fn(async () => ({ count: 0, items: [] })),
    getScript: vi.fn(async () => ({ spec: {} })),
    createRubric: vi.fn(async () => ({ id: "r1", name: "x", content: "", fingerprint: "f" })),
    createTask: vi.fn(async () => ({ id: "acc-new-001", status: "pending" })),
    patchTask: vi.fn(async () => ({ id: "t-87654321", status: "pending" })),
    duplicateTask: vi.fn(async () => ({ id: "acc-copy-001", status: "pending" })),
    runTask: vi.fn(async () => ({ id: "x", status: "running" })),
  },
  mockF: {
    loadModelSources: vi.fn(async () => [
      { key: "common:deepseek-chat", label: "deepseek-chat（预制）", target: { profile: "deepseek-chat" } },
    ]),
    listSecrets: vi.fn(async () => ({ count: 0, items: [] })),
    listVersions: vi.fn(async () => ({ count: 1, items: [{ version: "v1.3.0" }] })),
    createVersion: vi.fn(async () => ({ version: "v2" })),
  },
}));

vi.mock("../../api/client", () => ({ live: liveStub, ensureLive: vi.fn(async () => true) }));
vi.mock("../../api/accuracy", () => mockA);
vi.mock("../../api/functional", () => mockF);
vi.mock("../../stores/toast", () => ({ toast: vi.fn() }));

import AccFormDrawer from "../AccFormDrawer.vue";
import type { Task } from "../../types";

function mkTask(): Task {
  return {
    id: "t-87654321",
    name: "评测",
    status: "succeeded",
    spec: {
      module: "accuracy",
      engine: "evalscope",
      version: "v1.3.0",
      target: { profile: "deepseek-chat" },
      tools: {
        datasets: ["ceval"],
        extra_args: {
          generation_config: {
            temperature: 0.1,
            stop_seqs: ["END", "STOP"],
            num_beams: 4,
            logit_bias: { x: 1 },   // 非银行键：编辑应保留（收进 advJson）
          },
        },
      },
    },
  } as Task;
}

async function newDrawer(props: Record<string, unknown> = {}) {
  const w = mount(AccFormDrawer, { props: { mode: "new", task: null, ...props } });
  await flushPromises(); // onMounted 的 ensureLive + 六路并行取数
  return w;
}

beforeEach(() => {
  vi.clearAllMocks();
  liveStub.value = true;
});

describe("AccFormDrawer 参数银行接入（自定义卡④）", () => {
  it("扩展参数卡存在：面板 28 项 + 域专属 seed/thinking 行 + 高级 JSON", async () => {
    const w = await newDrawer();
    const heads = w.findAll(".sec-head b").map((h) => h.text());
    expect(heads).toContain("扩展参数");
    expect(w.find(".genparams .hint").text()).toContain("共 28 个常用参数");
    const labels = w.findAll(".p-label").map((l) => l.text());
    expect(labels.some((t) => t.includes("生成 seed"))).toBe(true);
    expect(labels.some((t) => t.includes("thinking"))).toBe(true);
    expect(w.findAll("textarea").length).toBeGreaterThanOrEqual(1); // 高级 JSON
  });

  it("edit 态回填：stop_seqs→stop、num_beams 进面板；非银行 gc 长尾收进高级 JSON", async () => {
    const w = await newDrawer({ mode: "edit", task: mkTask() });
    const inputValue = (label: string) => {
      const row = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith(label))!;
      return (row.find("input").element as HTMLInputElement).value;
    };
    expect(inputValue("stop")).toBe("END, STOP");
    // num_beams 在第 2 页（默认 10/页）→ 翻页后断言
    await w.findAll(".gp-pager .pg").find((p) => p.text().includes("下一页"))!.trigger("click");
    expect(inputValue("num_beams")).toBe("4");
    const adv = w.findAll("textarea")[0];
    expect(JSON.parse((adv.element as HTMLTextAreaElement).value).generation_config).toEqual({
      logit_bias: { x: 1 },
    });
  });

  it("edit 态提交：面板 → generation_config（stop→stop_seqs 数组），高级 JSON 长尾合并保留", async () => {
    const w = await newDrawer({ mode: "edit", task: mkTask() });
    const stopRow = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith("stop"))!;
    await stopRow.find("input").setValue("END");
    await w.findAll("button").find((b) => b.text() === "保存")!.trigger("click");
    await flushPromises();
    expect(mockA.patchTask).toHaveBeenCalledTimes(1);
    const [, body] = mockA.patchTask.mock.calls[0] as unknown as [string, { spec: Record<string, any> }];
    const gc = body.spec.tools.extra_args.generation_config;
    expect(gc).toEqual({
      temperature: 0.1,
      stop_seqs: ["END"],      // 逗号拆数组 + evalscope 原生键名
      num_beams: 4,
      logit_bias: { x: 1 },    // 高级 JSON 长尾不丢
    });
    expect(gc.seed).toBeUndefined();      // 域专属 seed 未填不产键
    expect(gc.reasoning_effort).toBeUndefined();
  });
});
