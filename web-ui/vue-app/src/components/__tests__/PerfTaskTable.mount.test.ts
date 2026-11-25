// @vitest-environment jsdom
/** PerfTaskTable 挂载测试：列模型注册（⚙ 弹层数据面）/列显隐、停止双档文本按钮
 * （running/stopping）与次操作图标化、action 事件（stop/stop-force/retry/copy/delete）。 */
import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import PerfTaskTable from "../PerfTaskTable.vue";
import { tableCols } from "../../stores/tableCols";
import type { Task } from "../../types";

const T_ID = "perf-tasks";

function mkTask(over: Partial<Task>): Task {
  return {
    id: "t-12345678",
    name: "冒烟压测",
    status: "succeeded",
    created_at: "2026-11-20T10:00:00Z",
    spec: {
      module: "perf",
      engine: "evalscope-perf",
      target: { profile: "gpt-x" },
      perf: { baseline: { parallel: 8 } },
    },
    result: { run_id: 6200, total_cases: 200 },
    ...over,
  };
}

beforeEach(() => {
  localStorage.clear();
  tableCols.reset(T_ID);
});

describe("PerfTaskTable 挂载", () => {
  it("默认渲染全部 7 列，并把列模型注册进 store（⚙ 弹层数据面）", () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({})] } });
    expect(w.findAll("thead th")).toHaveLength(7);
    const tb = tableCols.tables().find((t) => t.id === T_ID);
    expect(tb?.label).toBe("任务列表");
    expect(tb?.defs.map((c) => c.key)).toEqual([
      "name", "engine", "target", "owner", "status", "time", "acts",
    ]);
  });

  it("store 关列后该列消失；必选列 toggle 无效", () => {
    tableCols.toggle(T_ID, "engine"); // 可选列 → 关
    tableCols.toggle(T_ID, "status"); // 必选列 → 忽略
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({})] } });
    const heads = w.findAll("thead th").map((h) => h.text());
    expect(heads).not.toContain("引擎/模式");
    expect(heads).toContain("任务状态");
    expect(w.findAll("thead th")).toHaveLength(6);
    expect(w.findAll("tbody tr")[0].findAll("td")).toHaveLength(6);
  });

  it("运行中：停止/强停双档文本按钮，无图标次操作", () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({ status: "running" })] } });
    expect(w.findAll(".acts-txt .btn").map((b) => b.text())).toEqual(["停止", "强停"]);
    expect(w.findAll(".acts-txt .act")).toHaveLength(0);
  });

  it("停止中：同运行中出双档停止按钮（过渡态）", () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({ status: "stopping" })] } });
    expect(w.findAll(".acts-txt .btn").map((b) => b.text())).toEqual(["停止", "强停"]);
  });

  it("排队中：运行文本按钮 + 编辑/复制图标；action 事件为 run/copy", async () => {
    const t = mkTask({ status: "pending" });
    const w = mount(PerfTaskTable, { props: { tasks: [t] } });
    expect(w.findAll(".acts-txt .btn").map((b) => b.text())).toEqual(["运行"]);
    expect(w.findAll(".acts-txt .act")).toHaveLength(2); // 编辑 + 复制
    await w.find(".acts-txt .btn").trigger("click");
    await w.findAll(".acts-txt .act")[1].trigger("click"); // 复制图标
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["run", "copy"]);
  });

  it("运行中点强停：action 事件为 stop-force；停止为 stop", async () => {
    const t = mkTask({ status: "running" });
    const w = mount(PerfTaskTable, { props: { tasks: [t] } });
    const btns = w.findAll(".acts-txt .btn");
    await btns[0].trigger("click");
    await btns[1].trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["stop", "stop-force"]);
  });

  it("终态任务：无文本按钮，重试/编辑/复制/删除图标齐全", async () => {
    const t = mkTask({ status: "failed" });
    const w = mount(PerfTaskTable, { props: { tasks: [t] } });
    expect(w.findAll(".acts-txt .btn")).toHaveLength(0);
    const icons = w.findAll(".acts-txt .act");
    expect(icons).toHaveLength(4);
    await icons[0].trigger("click");
    await icons[2].trigger("click"); // 复制
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["retry", "copy"]);
  });

  it("th 拖拽：mousemove 写 store 宽度，mouseup 落盘 localStorage", async () => {
    const w = mount(PerfTaskTable, { props: { tasks: [] } });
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
