// @vitest-environment jsdom
/** PerfTaskTable 挂载测试：列模型注册（⚙ 弹层数据面）/列显隐、七图标常驻 + 按需置灰
 * （启动仅 pending / 停止强停仅 running|stopping / 重试删除仅终态 / 编辑非运行中 /
 * 复制恒可用——已启动任务也可复制，owner 2026-11-26 拍板）、action 事件。 */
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

  it("运行中：七图标常驻，仅 停止/强停/复制 可点（运行中可复制）", async () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({ status: "running" })] } });
    expect(w.findAll(".acts-txt button")).toHaveLength(7);
    expect(disabledTitles(w)).toEqual(["启动", "重试", "编辑", "删除"]);
    await actBtn(w, "复制").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["copy"]);
  });

  it("停止中：置灰口径同运行中（过渡态）", () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({ status: "stopping" })] } });
    expect(disabledTitles(w)).toEqual(["启动", "重试", "编辑", "删除"]);
  });

  it("排队中：启动/编辑/复制可点；停止/强停/重试/删除置灰", async () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({ status: "pending" })] } });
    expect(disabledTitles(w)).toEqual(["停止", "强停", "重试", "删除"]);
    await actBtn(w, "启动").trigger("click");
    await actBtn(w, "复制").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["run", "copy"]);
  });

  it("运行中点停止/强停：action 事件 stop / stop-force", async () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({ status: "running" })] } });
    await actBtn(w, "停止").trigger("click");
    await actBtn(w, "强停").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["stop", "stop-force"]);
  });

  it("终态任务：重试/编辑/复制/删除可点；启动/停止/强停置灰", async () => {
    const w = mount(PerfTaskTable, { props: { tasks: [mkTask({ status: "failed" })] } });
    expect(disabledTitles(w)).toEqual(["启动", "停止", "强停"]);
    await actBtn(w, "重试").trigger("click");
    await actBtn(w, "删除").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["retry", "delete"]);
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
