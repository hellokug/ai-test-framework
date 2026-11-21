// @vitest-environment jsdom
/** AccTaskTable 挂载测试：列模型注册（⚙ 弹层数据面）/列显隐、判官校准任务特殊
 * 渲染（引擎列 judge_calibration + 总分列「校准卡」）、操作列按状态
 * （文本主操作 + 图标次操作）与 action 事件。 */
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

  it("判官校准任务：引擎列显示 judge_calibration、总分列显示「校准卡」", () => {
    const cal = mkTask({ spec: { engine: "judge_calibration" } });
    const w = mount(AccTaskTable, { props: { tasks: [cal] } });
    const row = w.findAll("tbody tr")[0].text();
    expect(row).toContain("judge_calibration");
    expect(row).toContain("校准卡");
    expect(row).toContain("判官校准");
  });

  it("终态任务：无文本主操作，编辑/重试/复制/删除图标齐全，action 事件带任务", async () => {
    const t = mkTask({ status: "failed" });
    const w = mount(AccTaskTable, { props: { tasks: [t] } });
    expect(w.findAll(".acts-txt .btn")).toHaveLength(0);
    const icons = w.findAll(".acts-txt .act");
    expect(icons).toHaveLength(4);
    await icons[0].trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits[emits.length - 1]).toEqual(["edit", t]);
    await icons[3].trigger("click");
    const emits2 = w.emitted("action") as Array<[string, Task]>;
    expect(emits2[emits2.length - 1]).toEqual(["delete", t]);
  });

  it("运行中：只有停止文本按钮 + 复制图标（编辑/重试/删除不可用）", () => {
    const w = mount(AccTaskTable, { props: { tasks: [mkTask({ status: "running" })] } });
    expect(w.findAll(".acts-txt .btn").map((b) => b.text())).toEqual(["停止"]);
    expect(w.findAll(".acts-txt .act")).toHaveLength(1);
  });

  it("排队中：运行文本按钮 + 编辑/复制图标", () => {
    const w = mount(AccTaskTable, { props: { tasks: [mkTask({ status: "pending" })] } });
    expect(w.findAll(".acts-txt .btn").map((b) => b.text())).toEqual(["运行"]);
    expect(w.findAll(".acts-txt .act")).toHaveLength(2);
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
