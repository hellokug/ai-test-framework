// @vitest-environment jsdom
/** AccTaskTable 挂载测试：列模型注册（⚙ 弹层数据面）/列显隐、判官校准任务特殊
 * 渲染（引擎列 judge_calibration + 总分列「校准卡」+ 操作列无续推钮）、操作列
 * 七图标常驻 + 按需置灰（对齐 PerfTaskTable 口径，无强停；断点续推仅
 * failed/cancelled/stale 可点——owner 2026-11-28）、action 事件。 */
import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import AccTaskTable from "../AccTaskTable.vue";
import { tableCols } from "../../stores/tableCols";
import type { Task } from "../../types";

const T_ID = "acc-tasks";

function mkTask(over: Partial<Task>): Task {
  return {
    id: "t-12345678",
    name: "冒烟评测",
    status: "succeeded",
    created_at: "2026-11-20T10:00:00Z",
    spec: {
      module: "accuracy",
      engine: "evalscope",
      version: "v1.0",
      target: { profile: "gpt-x" },
      tools: { datasets: ["ceval"] },
    },
    result: { run_id: 3, total_cases: 26, pass_rate: 0.8 },
    ...over,
  };
}

beforeEach(() => {
  localStorage.clear();
  tableCols.reset(T_ID);
});

type Wrap = ReturnType<typeof mount>;

/** 按 title 前缀取操作列按钮（置灰断言用 attributes("disabled") !== undefined） */
function actBtn(w: Wrap, prefix: string) {
  const btn = w
    .findAll(".acts-txt button")
    .find((b) => (b.attributes("title") ?? "").startsWith(prefix));
  if (!btn) throw new Error(`操作按钮「${prefix}」未渲染`);
  return btn;
}

/** 操作列里被置灰按钮的 title 前两字（DOM 顺序） */
function disabledTitles(w: Wrap): string[] {
  return w
    .findAll(".acts-txt button")
    .filter((b) => b.attributes("disabled") !== undefined)
    .map((b) => (b.attributes("title") ?? "").slice(0, 2));
}

describe("AccTaskTable 挂载", () => {
  it("默认渲染全部 9 列，并把列模型注册进 store（⚙ 弹层数据面）", () => {
    const w = mount(AccTaskTable, { props: { tasks: [mkTask({})] } });
    expect(w.findAll("thead th")).toHaveLength(9);
    const tb = tableCols.tables().find((t) => t.id === T_ID);
    expect(tb?.label).toBe("任务列表");
    expect(tb?.defs.map((c) => c.key)).toEqual([
      "name", "engine", "target", "owner", "status", "score", "samples", "time", "acts",
    ]);
  });

  it("store 关列后该列消失；必选列 toggle 无效", () => {
    tableCols.toggle(T_ID, "samples"); // 可选列 → 关
    tableCols.toggle(T_ID, "status"); // 必选列 → 忽略
    const w = mount(AccTaskTable, { props: { tasks: [mkTask({})] } });
    const heads = w.findAll("thead th").map((h) => h.text());
    expect(heads).not.toContain("样本");
    expect(heads).toContain("任务状态");
    expect(w.findAll("thead th")).toHaveLength(8);
    expect(w.findAll("tbody tr")[0].findAll("td")).toHaveLength(8);
  });

  it("判官校准任务：引擎列 judge_calibration、总分列「校准卡」、操作列无续推钮", () => {
    const cal = mkTask({ status: "failed", spec: { engine: "judge_calibration" } });
    const w = mount(AccTaskTable, { props: { tasks: [cal] } });
    const row = w.findAll("tbody tr")[0].text();
    expect(row).toContain("judge_calibration");
    expect(row).toContain("校准卡");
    expect(row).toContain("判官校准");
    expect(w.findAll(".acts-txt button")).toHaveLength(6);
    expect(disabledTitles(w)).toEqual(["启动", "停止"]);
  });

  it("终态失败：七图标常驻，仅 启动/停止 置灰；断点续推/重试事件带任务", async () => {
    const t = mkTask({ status: "failed" });
    const w = mount(AccTaskTable, { props: { tasks: [t] } });
    expect(w.findAll(".acts-txt button")).toHaveLength(7);
    expect(disabledTitles(w)).toEqual(["启动", "停止"]);
    await actBtn(w, "断点").trigger("click");
    await actBtn(w, "重试").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["resume", "retry"]);
  });

  it("已成功：断点续推置灰（无断点可续，重跑走重试）；运行中仅 停止/复制 可点", async () => {
    const ok = mount(AccTaskTable, { props: { tasks: [mkTask({ status: "succeeded" })] } });
    expect(disabledTitles(ok)).toEqual(["启动", "停止", "断点"]);
    const run = mount(AccTaskTable, { props: { tasks: [mkTask({ status: "running" })] } });
    expect(disabledTitles(run)).toEqual(["启动", "断点", "重试", "编辑", "删除"]);
    await actBtn(run, "停止").trigger("click");
    const emits = run.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["stop"]);
  });

  it("排队中：启动/编辑/复制 可点；停止/续推/重试/删除 置灰", async () => {
    const w = mount(AccTaskTable, { props: { tasks: [mkTask({ status: "pending" })] } });
    expect(disabledTitles(w)).toEqual(["停止", "断点", "重试", "删除"]);
    await actBtn(w, "启动").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["run"]);
  });

  it("th 拖拽：mousemove 写 store 宽度，mouseup 落盘 localStorage", async () => {
    const w = mount(AccTaskTable, { props: { tasks: [] } });
    const handle = w.findAll(".rz-handle")[0];
    expect(handle.exists()).toBe(true);
    await handle.trigger("mousedown", { clientX: 20 });
    window.dispatchEvent(new MouseEvent("mousemove", { clientX: 100 }));
    window.dispatchEvent(new MouseEvent("mouseup"));
    expect(tableCols.widthOf(T_ID, "name")).toBe(80); // jsdom offsetWidth=0：0 + 100 - 20
    const stored = JSON.parse(localStorage.getItem("aite.vue.tableCols.v1") ?? "{}");
    expect(stored[T_ID].widths.name).toBe(80);
  });
});
