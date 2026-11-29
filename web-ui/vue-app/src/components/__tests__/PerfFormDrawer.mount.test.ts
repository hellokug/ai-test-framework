// @vitest-environment jsdom
/** PerfFormDrawer 挂载测试（v2 表单五分区）：版本行、数据集分区两类 chips、
 * 扩展参数行式+custom_json、阈值低代码行回填/编译（op/join/not）与 spec 落形
 * （version/custom_json/metric_thresholds 列表形状）。api 层全打桩，
 * 捕获 patchTask spec 断言契约；copy 三态断言 duplicate→PATCH 真建链路。 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";

const { liveStub, mockPerf, mockF } = vi.hoisted(() => ({
  liveStub: { value: true },
  mockPerf: {
    listPerfDatasets: vi.fn(async () => ({
      count: 1,
      items: [{ file: "ds_a.jsonl", name: "场景A", path: "", created_at: "", stats: { count: 200, shared_ratio: 0.3 } }],
    })),
    createTask: vi.fn(async () => ({ id: "task-new-001", status: "pending" })),
    runTask: vi.fn(async () => ({ id: "task-new-001", status: "running" })),
    patchTask: vi.fn(async () => ({ id: "t-12345678", status: "pending" })),
    duplicateTask: vi.fn(async () => ({ id: "task-copy-001", status: "pending" })),
    createPerfScript: vi.fn(async (body: { name: string }) => ({
      id: "ps-new-001", name: body.name, spec: {}, created_at: "", updated_at: "",
    })),
    patchPerfScript: vi.fn(async () => ({ id: "ps-12345678", name: "x", spec: {}, created_at: "", updated_at: "" })),
    deletePerfScript: vi.fn(async () => ({ deleted: true, id: "ps-12345678" })),
  },
  mockF: {
    loadModelSources: vi.fn(async () => [
      { key: "common:deepseek-chat", label: "deepseek-chat（预制）", target: { profile: "deepseek-chat" } },
    ]),
    listVersions: vi.fn(async () => ({ count: 1, items: [{ version: "v1.3.0" }] })),
    createVersion: vi.fn(async () => ({ version: "v2.0.0" })),
  },
}));

vi.mock("../../api/client", () => ({
  live: liveStub,
  ensureLive: vi.fn(async () => true),
}));
vi.mock("../../api/perf", () => mockPerf);
vi.mock("../../api/functional", () => mockF);
vi.mock("../../stores/toast", () => ({ toast: vi.fn() }));

import PerfFormDrawer from "../PerfFormDrawer.vue";
import type { Task } from "../../types";

function mkTask(specOver: Record<string, unknown> = {}): Task {
  return {
    id: "t-12345678",
    name: "冒烟压测",
    status: "succeeded",
    spec: {
      module: "perf",
      engine: "evalscope-perf",
      version: "v1.3.0",
      target: { profile: "deepseek-chat" },
      perf: { baseline: { parallel: 8 }, dataset: "场景A", custom_json: { ignore_eos: true } },
      tools: {
        metric_thresholds: [
          { metric: "ttft_p95_ms", op: "<", value: 800, join: "and" },
          { metric: "qps", op: ">=", value: 5, not: true },
        ],
      },
      ...specOver,
    },
  } as Task;
}

async function newDrawer(props: Record<string, unknown> = {}) {
  const w = mount(PerfFormDrawer, { props: { mode: "new", task: null, ...props } });
  await flushPromises(); // onMounted 的 ensureLive + 三路并行取数
  return w;
}

beforeEach(() => {
  vi.clearAllMocks();
  liveStub.value = true;
});

describe("PerfFormDrawer 挂载（v2 五分区）", () => {
  it("分区标题齐全：引擎与模式/基础/数据集/扩展参数/压力/阈值判定", async () => {
    const w = await newDrawer();
    const heads = w.findAll(".sec-head b").map((h) => h.text());
    expect(heads).toEqual(["引擎与模式", "基础", "数据集", "扩展参数", expect.stringContaining("压力"), "阈值判定"]);
  });

  it("基础分区含版本行（下拉带全局版本 + ＋ 新版本按钮）", async () => {
    const w = await newDrawer();
    const labels = w.findAll(".p-label").map((l) => l.text());
    expect(labels.some((t) => t.startsWith("版本"))).toBe(true);
    const verSel = w.findAll("select").find((s) => s.findAll("option").some((o) => o.text() === "v1.3.0"));
    expect(verSel).toBeTruthy();
    expect(w.findAll("button").some((b) => b.text() === "＋ 新版本")).toBe(true);
  });

  it("数据集分区两类 chips（个人数据集/固定输出），dataset 下拉来自 /perf/datasets", async () => {
    const w = await newDrawer();
    const chips = w.findAll(".chips-edit .chip").map((c) => c.text());
    expect(chips).toContain("个人数据集");
    expect(chips).toContain("固定输出");
    const dsSel = w.findAll("select").find((s) => s.findAll("option").some((o) => o.text().includes("场景A")));
    expect(dsSel).toBeTruthy();
  });

  it("扩展参数行式布局：参数银行面板（分页）+ 域专属行 + custom_json 输入", async () => {
    const w = await newDrawer();
    const labels = w.findAll(".p-label").map((l) => l.text());
    for (const key of ["temperature", "top_p", "seed", "custom_json"]) {
      expect(labels.some((t) => t.startsWith(key))).toBe(true);
    }
    expect(w.findAll(".p-label .q").length).toBeGreaterThanOrEqual(10); // ? 徽标成批存在
    expect(w.findAll("textarea").length).toBeGreaterThanOrEqual(1); // custom_json 兜底
    // 参数银行：max_tokens 本域排除（数据/负载卡专属入口），27 项分页（10/页）
    expect(labels.some((t) => t.startsWith("max_tokens"))).toBe(false);
    expect(w.find(".genparams .hint").text()).toContain("共 27 个常用参数");
    expect(w.find(".gp-pager").text()).toContain("共 27 个");
  });

  it("参数银行序列化：显式键原样进 perf，其余键并入 custom_json（手写同键优先）", async () => {
    const w = await newDrawer({ mode: "edit", task: mkTask() });
    const setRow = async (label: string, value: string) => {
      const row = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith(label));
      await row!.find("input").setValue(value);
    };
    await setRow("temperature", "0.5");   // 显式映射键 → perf.temperature
    await w.findAll(".gp-pager .pg").find((p) => p.text().includes("下一页"))!.trigger("click");
    await setRow("presence_penalty", "0.3");   // 非显式键 → custom_json 兜底通道
    await w.findAll("textarea")[0].setValue('{"ignore_eos": true, "presence_penalty": 0.9}');
    await w.findAll("button").find((b) => b.text() === "保存配置")!.trigger("click");
    await flushPromises();
    expect(mockPerf.patchTask).toHaveBeenCalledTimes(1);
    const [, body] = mockPerf.patchTask.mock.calls[0] as unknown as [string, { spec: Record<string, any> }];
    expect(body.spec.perf.temperature).toBe(0.5);
    expect(body.spec.perf.custom_json).toEqual({ ignore_eos: true, presence_penalty: 0.9 }); // 手写 JSON 同键优先
  });

  it("edit 态 custom_json 银行键抽回面板字段，非银行键留在 textarea", async () => {
    const w = await newDrawer({
      mode: "edit",
      task: mkTask({
        perf: {
          baseline: { parallel: 8 },
          dataset: "场景A",
          custom_json: { ignore_eos: true, min_p: 0.2, echo: true },
        },
      }),
    });
    const inputValue = (label: string) => {
      const row = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith(label))!;
      return (row.find("input").element as HTMLInputElement).value;
    };
    expect(inputValue("min_p")).toBe("0.2");
    const echoRow = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith("echo"))!;
    expect((echoRow.find("select").element as HTMLSelectElement).value).toBe("true");
    expect((w.findAll("textarea")[0].element as HTMLTextAreaElement).value).toBe('{"ignore_eos":true}');
  });

  it("阈值判定：edit 态列表形状回填（指标/op/not 还原）", async () => {
    const w = await newDrawer({ mode: "edit", task: mkTask() });
    const metricCombos = w.findAllComponents({ name: "ComboBox" });
    expect(metricCombos.length).toBe(2); // 两行规则指标（baseline 模式无 SLA 输入）
    expect(metricCombos[0].props("modelValue")).toBe("ttft_p95_ms");
    expect(metricCombos[1].props("modelValue")).toBe("qps");
    const ops = w.findAllComponents({ name: "SelBox" }).map((c) => c.props("modelValue"));
    expect(ops).toContain("<");
    expect(w.findAll(".chip").some((c) => c.text() === "!" && c.classes().includes("on"))).toBe(true); // 第二行 not
  });

  it("阈值行回填再编译进 spec：列表形状 + version + custom_json 原样保真", async () => {
    const w = await newDrawer({
      mode: "edit",
      task: mkTask({
        version: "v9.9",
        tools: { metric_thresholds: [{ metric: "error_rate", op: "<", value: 0.02 }] },
      }),
    });
    await w.findAllComponents({ name: "ComboBox" })[0].find("input").setValue("ttft_p95_ms");
    await w.findAll("button").find((b) => b.text() === "保存配置")!.trigger("click");
    await flushPromises();
    expect(mockPerf.patchTask).toHaveBeenCalledTimes(1);
    const [, body] = mockPerf.patchTask.mock.calls[0] as unknown as [string, { spec: Record<string, any> }];
    const spec = body.spec;
    expect(spec.version).toBe("v9.9");
    expect(spec.perf.custom_json).toEqual({ ignore_eos: true });
    expect(spec.perf.mode).toBe("baseline"); // 模式自描述（后端 mode 分派依赖）
    expect(spec.tools.metric_thresholds).toEqual([{ metric: "ttft_p95_ms", op: "<", value: 0.02 }]);
  });

  it("阈值行成对校验：只填指标不填阈值 → 不发起请求", async () => {
    const w = await newDrawer({
      mode: "edit",
      task: mkTask({ tools: { metric_thresholds: [{ metric: "ttft_p95_ms", op: "<", value: 800 }] } }),
    });
    const row = w.findAll(".p-row").find((r) => r.find(".combobox").exists());
    const valInput = row!.findAll("input").find((i) => !i.classes().includes("mono"));
    await valInput!.setValue("");
    await w.findAll("button").find((b) => b.text() === "保存配置")!.trigger("click");
    await flushPromises();
    expect(mockPerf.patchTask).not.toHaveBeenCalled();
  });

  it("爬坡 SLA 规则行：列表形状回填 + 编译进 spec.perf.ramp.sla（多行 AND）", async () => {
    const w = await newDrawer({
      mode: "edit",
      task: mkTask({
        perf: {
          dataset: "场景A",
          ramp: {
            from: 1, to: 9, step: 4,
            sla: [
              { metric: "ttft_ms", op: "<", value: 3000 },
              { metric: "qps", op: ">=", value: 5 },
            ],
          },
        },
      }),
    });
    const metricCombos = w.findAllComponents({ name: "ComboBox" });
    // DOM 顺序：压力分区 SLA 两行在前，阈值判定两行在后
    expect(metricCombos.length).toBe(4);
    expect(metricCombos[0].props("modelValue")).toBe("ttft_ms");
    expect(metricCombos[1].props("modelValue")).toBe("qps");
    await w.findAll("button").find((b) => b.text() === "保存配置")!.trigger("click");
    await flushPromises();
    expect(mockPerf.patchTask).toHaveBeenCalledTimes(1);
    const [, body] = mockPerf.patchTask.mock.calls[0] as unknown as [string, { spec: Record<string, any> }];
    expect(body.spec.perf.ramp.sla).toEqual([
      { metric: "ttft_ms", op: "<", value: 3000, join: "and" }, // 回填归一 and + 非末行编译写入
      { metric: "qps", op: ">=", value: 5 },
    ]);
    expect(body.spec.perf.mode).toBe("ramp"); // 模式自描述（后端 mode 分派依赖）
  });

  it("SLA 行首连接符 SelBox 切 OR → 编译进 spec（与阈值行 join 同构）", async () => {
    const w = await newDrawer({
      mode: "edit",
      task: mkTask({
        tools: {},   // 清空阈值规则组，压缩 SelBox 锚点数量
        perf: {
          dataset: "场景A",
          ramp: {
            from: 1, to: 9, step: 4,
            sla: [
              { metric: "ttft_ms", op: "<", value: 3000 },
              { metric: "qps", op: ">=", value: 5 },
            ],
          },
        },
      }),
    });
    const selBoxes = w.findAllComponents({ name: "SelBox" });
    // DOM 顺序：SLA 行1 op、SLA 行2 行首 join、SLA 行2 op、阈值空行 op
    expect(selBoxes.length).toBe(4);
    expect(selBoxes[1].props("modelValue")).toBe("and"); // 行首连接符缺省 AND
    selBoxes[1].vm.$emit("update:modelValue", "or");
    await flushPromises();
    await w.findAll("button").find((b) => b.text() === "保存配置")!.trigger("click");
    await flushPromises();
    const [, body] = mockPerf.patchTask.mock.calls[0] as unknown as [string, { spec: Record<string, any> }];
    expect(body.spec.perf.ramp.sla).toEqual([
      { metric: "ttft_ms", op: "<", value: 3000, join: "or" },
      { metric: "qps", op: ">=", value: 5 },
    ]);
  });

  it("爬坡 SLA 旧 dict 回填：方向表副本推断 op 转规则行", async () => {
    const w = await newDrawer({
      mode: "edit",
      task: mkTask({
        perf: { ramp: { from: 1, to: 4, step: 3, sla: { ttft_ms: 3000, qps: 5 } } },
      }),
    });
    const metricCombos = w.findAllComponents({ name: "ComboBox" });
    expect(metricCombos.length).toBe(4); // ramp 模式：SLA 两行 + 阈值两行
    expect(metricCombos[0].props("modelValue")).toBe("ttft_ms");
    expect(metricCombos[1].props("modelValue")).toBe("qps");
    const ops = w.findAllComponents({ name: "SelBox" }).map((c) => c.props("modelValue"));
    expect(ops).toContain("<");   // ttft_ms → LOWER_IS_BETTER → ＜
    expect(ops).toContain(">=");  // qps → ≥
  });

  it("copy 态：名字自动「· 副本」，提交走 duplicateTask→patchTask（不走 createTask）", async () => {
    const w = await newDrawer({ mode: "copy", task: mkTask() });
    const nameInput = w.findAll("input").find((i) => (i.element as HTMLInputElement).value.includes("· 副本"));
    expect(nameInput).toBeTruthy(); // 名字预填「冒烟压测 · 副本」
    await w.findAll("button").find((b) => b.text() === "创建副本")!.trigger("click");
    await flushPromises();
    expect(mockPerf.duplicateTask).toHaveBeenCalledTimes(1);
    expect(mockPerf.duplicateTask).toHaveBeenCalledWith("t-12345678");
    expect(mockPerf.patchTask).toHaveBeenCalledTimes(1);
    const [id, body] = mockPerf.patchTask.mock.calls[0] as unknown as [string, { name?: string }];
    expect(id).toBe("task-copy-001"); // PATCH 打在副本上
    expect(body.name).toBe("冒烟压测 · 副本");
    expect(mockPerf.createTask).not.toHaveBeenCalled();
    expect(mockPerf.runTask).not.toHaveBeenCalled(); // 「创建副本」不触发运行
  });

  it("copy 态「创建并运行」：runTask 打在副本 id 上", async () => {
    const w = await newDrawer({ mode: "copy", task: mkTask() });
    await w.findAll("button").find((b) => b.text() === "创建并运行")!.trigger("click");
    await flushPromises();
    expect(mockPerf.runTask).toHaveBeenCalledTimes(1);
    expect(mockPerf.runTask).toHaveBeenCalledWith("task-copy-001");
  });
});

describe("PerfFormDrawer 脚本库（target=script）", () => {
  /** 脚本库条目（{id,name,spec} 形如 Task，fillSpec 只读这两个键） */
  const mkScript = () =>
    ({ id: "ps-12345678-abcd", name: "网关冒烟", created_at: "", updated_at: "", spec: mkTask().spec }) as unknown as Task;

  it("标题/名称标签换脚本口径；无运行按钮，只有「保存脚本」", async () => {
    const w = await newDrawer({ target: "script" });
    expect(w.find("h2").text()).toBe("新建脚本");
    expect(w.findAll(".p-label").some((l) => l.text() === "脚本名称")).toBe(true);
    const texts = w.findAll(".d-foot button").map((b) => b.text());
    expect(texts).toEqual(["取消", "保存脚本"]);
  });

  it("edit 态提交落 patchPerfScript（不走 patchTask）", async () => {
    const w = await newDrawer({ mode: "edit", target: "script", task: mkScript() });
    expect(w.find("h2").text()).toContain("编辑脚本");
    await w.findAll("button").find((b) => b.text() === "保存脚本")!.trigger("click");
    await flushPromises();
    expect(mockPerf.patchPerfScript).toHaveBeenCalledTimes(1);
    const [sid] = mockPerf.patchPerfScript.mock.calls[0] as unknown as [string];
    expect(sid).toBe("ps-12345678-abcd");
    expect(mockPerf.patchTask).not.toHaveBeenCalled();
  });

  it("copy 态：名字「· 副本」预填 + 提交落 createPerfScript（不走 duplicateTask）", async () => {
    const w = await newDrawer({ mode: "copy", target: "script", task: mkScript() });
    const nameInput = w.findAll("input").find((i) => (i.element as HTMLInputElement).value.includes("· 副本"));
    expect(nameInput).toBeTruthy();
    await w.findAll("button").find((b) => b.text() === "保存副本")!.trigger("click");
    await flushPromises();
    expect(mockPerf.createPerfScript).toHaveBeenCalledTimes(1);
    expect((mockPerf.createPerfScript.mock.calls[0][0] as { name: string }).name).toBe("网关冒烟 · 副本");
    expect(mockPerf.duplicateTask).not.toHaveBeenCalled();
    expect(mockPerf.runTask).not.toHaveBeenCalled();
  });

  it("脚本名留空 → 必填前置拦截，不发请求", async () => {
    const w = await newDrawer({ target: "script" });
    await w.findAll("button").find((b) => b.text() === "保存脚本")!.trigger("click");
    await flushPromises();
    expect(mockPerf.createPerfScript).not.toHaveBeenCalled();
  });

  it("发起压测预填（prefill）：new 态按脚本 spec 打底，任务名以脚本名打底", async () => {
    const w = await newDrawer({ mode: "new", task: null, prefill: mkScript() });
    const nameInput = w.findAll("input").find((i) => (i.element as HTMLInputElement).value === "网关冒烟");
    expect(nameInput).toBeTruthy(); // fillSpec 从 t.name 回填
    await w.findAll("button").find((b) => b.text() === "启动压测")!.trigger("click");
    await flushPromises();
    expect(mockPerf.createTask).toHaveBeenCalledTimes(1);
    const [body] = mockPerf.createTask.mock.calls[0] as unknown as [{ name?: string; spec: Record<string, any> }];
    expect(body.name).toBe("网关冒烟");
    expect(body.spec.perf.baseline).toEqual({ parallel: 8 }); // spec 整包来自脚本快照
  });
});
