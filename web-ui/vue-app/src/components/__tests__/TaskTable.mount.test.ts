// @vitest-environment jsdom
/** TaskTable 挂载测试：列模型注册（⚙ 弹层数据面）/列显隐/表头拖拽改宽、
 * 操作列六图标常驻 + 按需置灰（对齐 PerfTaskTable 口径：启动仅 pending /
 * 停止仅 running|stopping / 重试删除仅终态 / 编辑非运行中 / 复制恒可用；
 * 无强停——owner 2026-11-28 功能/精度不出强制停止）、action 事件。 */
import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import TaskTable from "../TaskTable.vue";
import { tableCols } from "../../stores/tableCols";
import type { Task } from "../../types";

const T_ID = "fn-tasks";

function mkTask(over: Partial<Task>): Task {
  return {
    id: "t-12345678",
    name: "冒烟任务",
    status: "succeeded",
    created_at: "2026-11-20T10:00:00Z",
    spec: { version: "v1.0", target: { profile: "gpt-x" } },
    result: { run_id: 3, total_cases: 12, evaluated_cases: 12, passed_cases: 10, pass_rate: 10 / 12 },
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

describe("TaskTable 挂载", () => {
  it("默认渲染全部 8 列，并把列模型注册进 store（⚙ 弹层数据面）", () => {
    const w = mount(TaskTable, { props: { tasks: [mkTask({})] } });
    expect(w.findAll("thead th")).toHaveLength(8);
    const tb = tableCols.tables().find((t) => t.id === T_ID);
    expect(tb?.label).toBe("任务列表");
    expect(tb?.defs.map((c) => c.key)).toEqual([
      "name", "target", "owner", "status", "eval", "cases", "time", "acts",
    ]);
  });

  it("store 关列后重挂载该列消失；必选列 toggle 无效", () => {
    tableCols.toggle(T_ID, "owner"); // 可选列 → 关
    tableCols.toggle(T_ID, "status"); // 必选列 → 忽略
    const w = mount(TaskTable, { props: { tasks: [mkTask({})] } });
    const heads = w.findAll("thead th").map((h) => h.text());
    expect(heads).not.toContain("执行人");
    expect(heads).toContain("任务状态");
    expect(heads).toHaveLength(7);
    expect(w.findAll("tbody tr")[0].findAll("td")).toHaveLength(7);
  });

  it("终态任务：六图标常驻，仅 启动/停止 置灰；重试/删除事件带任务", async () => {
    const t = mkTask({ status: "failed" });
    const w = mount(TaskTable, { props: { tasks: [t] } });
    expect(w.findAll(".acts-txt button")).toHaveLength(6);
    expect(disabledTitles(w)).toEqual(["启动", "停止"]);
    await actBtn(w, "重试").trigger("click");
    await actBtn(w, "删除").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["retry", "delete"]);
  });

  it("运行中：仅 停止/复制 可点（已启动可复制，owner 2026-11-26 口径）", async () => {
    const w = mount(TaskTable, { props: { tasks: [mkTask({ status: "running" })] } });
    expect(disabledTitles(w)).toEqual(["启动", "重试", "编辑", "删除"]);
    await actBtn(w, "停止").trigger("click");
    await actBtn(w, "复制").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["stop", "copy"]);
  });

  it("停止中置灰口径同运行中（过渡态）；排队中仅 停止/重试/删除 置灰", async () => {
    const stopping = mount(TaskTable, { props: { tasks: [mkTask({ status: "stopping" })] } });
    expect(disabledTitles(stopping)).toEqual(["启动", "重试", "编辑", "删除"]);
    const w = mount(TaskTable, { props: { tasks: [mkTask({ status: "pending" })] } });
    expect(disabledTitles(w)).toEqual(["停止", "重试", "删除"]);
    await actBtn(w, "启动").trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits.map((e) => e[0])).toEqual(["run"]);
  });

  it("th 拖拽：mousemove 写 store 宽度，mouseup 落盘 localStorage", async () => {
    const w = mount(TaskTable, { props: { tasks: [] } });
    const handle = w.findAll(".rz-handle")[0]; // 第一列（运行）的手柄
    expect(handle.exists()).toBe(true);
    await handle.trigger("mousedown", { clientX: 20 });
    window.dispatchEvent(new MouseEvent("mousemove", { clientX: 100 }));
    window.dispatchEvent(new MouseEvent("mouseup"));
    expect(tableCols.widthOf(T_ID, "name")).toBe(80); // jsdom offsetWidth=0：0 + 100 - 20
    const stored = JSON.parse(localStorage.getItem("aite.vue.tableCols.v1") ?? "{}");
    expect(stored[T_ID].widths.name).toBe(80);
  });
});
