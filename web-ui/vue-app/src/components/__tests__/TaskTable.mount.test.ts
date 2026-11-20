// @vitest-environment jsdom
/** TaskTable 挂载测试：列模型注册（⚙ 弹层数据面）/列显隐/表头拖拽改宽、
 * 操作列按状态渲染（文本主操作 + 图标次操作）与 action 事件。 */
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

  it("终态任务：重跑文本按钮 + 编辑/重试/复制/删除图标按钮，action 事件带任务", async () => {
    const t = mkTask({ status: "failed" });
    const w = mount(TaskTable, { props: { tasks: [t] } });
    expect(w.findAll(".acts-txt .btn").map((b) => b.text())).toEqual(["重跑"]);
    const icons = w.findAll(".acts-txt .act");
    expect(icons).toHaveLength(4);
    expect(icons.map((b) => b.attributes("title"))).toEqual([
      "改配置（非运行中可改）：模型/版本/场景/用例过滤/超时",
      "同配置立即再跑一轮（同一任务，追加执行历史）",
      "复制为独立分支变体（同 spec 新任务，保存才创建，取消不复制）",
      "删除终态任务（执行历史与结果快照一并移除，不可恢复）",
    ]);
    await icons[0].trigger("click");
    const emits = w.emitted("action") as Array<[string, Task]>;
    expect(emits[emits.length - 1]).toEqual(["edit", t]);
    await icons[3].trigger("click");
    const emits2 = w.emitted("action") as Array<[string, Task]>;
    expect(emits2[emits2.length - 1]).toEqual(["delete", t]);
  });

  it("运行中任务只有停止文本按钮 + 编辑/复制图标", () => {
    const w = mount(TaskTable, { props: { tasks: [mkTask({ status: "running" })] } });
    expect(w.findAll(".acts-txt .btn").map((b) => b.text())).toEqual(["停止"]);
    expect(w.findAll(".acts-txt .act")).toHaveLength(2);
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
