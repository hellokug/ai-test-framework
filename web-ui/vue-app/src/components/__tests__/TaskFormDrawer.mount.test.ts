// @vitest-environment jsdom
/** TaskFormDrawer 挂载测试（功能三态抽屉 × 参数银行）：new 态面板值 →
 * spec.tools.extra_args.gen_params 序列化；edit 态 gen_params 回填 + 非 bank
 * 长尾键保留。api 层全打桩；场景选择经 ScenarioPicker @select 直发绕开内部交互。 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";

const { liveStub, mockF } = vi.hoisted(() => ({
  liveStub: { value: true },
  mockF: {
    listScenarios: vi.fn(async () => ({
      count: 1,
      items: [{ id: "s1", display_name: "场景一" }],
    })),
    listScripts: vi.fn(async () => ({ count: 0, items: [] })),
    listVersions: vi.fn(async () => ({ count: 1, items: [{ version: "v1.3.0" }] })),
    loadModelSources: vi.fn(async () => [
      { key: "common:q", label: "qwen（预制）", target: { profile: "q" } },
    ]),
    listSecrets: vi.fn(async () => ({ count: 0, items: [] })),
    createTask: vi.fn(async () => ({ id: "fn-new-001", status: "pending" })),
    runTask: vi.fn(async () => ({ id: "fn-new-001", status: "running" })),
    patchTask: vi.fn(async () => ({ id: "t-12345678", status: "pending" })),
    duplicateTask: vi.fn(async () => ({ id: "fn-copy-001", status: "pending" })),
    createVersion: vi.fn(async () => ({ version: "v2" })),
  },
}));

vi.mock("../../api/client", () => ({ live: liveStub, ensureLive: vi.fn(async () => true) }));
vi.mock("../../api/functional", () => mockF);
vi.mock("../../stores/toast", () => ({ toast: vi.fn() }));

import TaskFormDrawer from "../TaskFormDrawer.vue";
import type { Task } from "../../types";

function mkTask(): Task {
  return {
    id: "t-12345678",
    name: "冒烟",
    status: "succeeded",
    spec: {
      module: "functional",
      engine: "pytest",
      version: "v1.3.0",
      target: { profile: "q" },
      tools: {
        tests_dir: "data/functional/scenarios",
        datasets: ["s1"],
        extra_args: { gen_params: { temperature: 0.2, foo_custom: "keep" } },
      },
    },
  } as Task;
}

async function newDrawer(props: Record<string, unknown> = {}) {
  const w = mount(TaskFormDrawer, { props: { mode: "new", task: null, ...props } });
  await flushPromises(); // onMounted 的 ensureLive + 资产并行取数
  return w;
}

beforeEach(() => {
  vi.clearAllMocks();
  liveStub.value = true;
});

describe("TaskFormDrawer 参数银行接入", () => {
  it("扩展参数分区存在：面板 28 项 + meta 计数", async () => {
    const w = await newDrawer();
    const heads = w.findAll(".sec-head b").map((h) => h.text());
    expect(heads).toContain("扩展参数");
    expect(w.find(".genparams .hint").text()).toContain("共 28 个常用参数");
  });

  it("new 态：填 temperature → createTask spec.tools.extra_args.gen_params", async () => {
    const w = await newDrawer();
    w.findComponent({ name: "ScenarioPicker" }).vm.$emit("select", { scenes: ["s1"], cases: [] });
    const row = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith("temperature"))!;
    await row.find("input").setValue("0.5");
    await w.findAll("input")
      .find((i) => (i.element as HTMLInputElement).placeholder.includes("ft-regression"))!
      .setValue("冒烟");
    await w.findAll("button").find((b) => b.text() === "创建并运行")!.trigger("click");
    await flushPromises();
    expect(mockF.createTask).toHaveBeenCalledTimes(1);
    const [body] = mockF.createTask.mock.calls[0] as unknown as [{ name?: string; spec: Record<string, any> }];
    expect(body.spec.tools.extra_args.gen_params).toEqual({ temperature: 0.5 });
  });

  it("edit 态：gen_params 回填面板，保存 = 非 bank 长尾保留 + 面板值整组重建", async () => {
    const w = await newDrawer({ mode: "edit", task: mkTask() });
    const row = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith("temperature"))!;
    expect((row.find("input").element as HTMLInputElement).value).toBe("0.2"); // 原 gen_params 回填
    await row.find("input").setValue("0.8");
    await w.findAll("button").find((b) => b.text() === "保存")!.trigger("click");
    await flushPromises();
    expect(mockF.patchTask).toHaveBeenCalledTimes(1);
    const [, body] = mockF.patchTask.mock.calls[0] as unknown as [string, { spec: Record<string, any> }];
    expect(body.spec.tools.extra_args.gen_params).toEqual({ foo_custom: "keep", temperature: 0.8 });
  });
});
