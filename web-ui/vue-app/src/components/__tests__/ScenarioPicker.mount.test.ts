// @vitest-environment jsdom
/** 组件挂载测试（@vue/test-utils，efficiency-log 2026-11-20 未结项落地）：
 * ScenarioPicker 双向回路——初始选中、initialSel 定向圈选、勾场景全选/散选。 */
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import ScenarioPicker, { type PickerSelection } from "../ScenarioPicker.vue";
import type { Scenario } from "../../types";

const scenarios: Scenario[] = [
  { id: "s1", display_name: "场景一", cases: 2, dimension: "工具" },
  { id: "s2", display_name: "场景二", cases: 1, dimension: "API" },
];
const caseMap: Record<string, [string, string?][]> = {
  s1: [
    ["c1", "说明1"],
    ["c2", "说明2"],
  ],
  s2: [["c3", "说明3"]],
};

function lastSelection(w: ReturnType<typeof mount>): PickerSelection {
  const emits = w.emitted("select") as PickerSelection[][];
  return emits[emits.length - 1][0];
}

describe("ScenarioPicker 挂载", () => {
  it("默认全选：scenes 含全部场景，cases 为空（全选语义不带 tools.cases）", () => {
    const w = mount(ScenarioPicker, { props: { scenarios, caseMap } });
    const sel = lastSelection(w);
    expect(sel.scenes).toEqual(["s1", "s2"]);
    expect(sel.cases).toEqual([]);
  });

  it("initialSel 定向圈选：只勾指定行，场景降为 part、cases 裸 id", () => {
    const w = mount(ScenarioPicker, {
      props: { scenarios, caseMap, initialSel: ["s1.c1"] },
    });
    const sel = lastSelection(w);
    expect(sel.scenes).toEqual(["s1"]);
    expect(sel.cases).toEqual(["c1"]);
  });

  it("取消勾选场景 = 全部子用例移除（点击场景行切换）", async () => {
    const w = mount(ScenarioPicker, { props: { scenarios, caseMap } });
    await w.findAll(".ds-row").filter((r) => r.text().includes("场景一"))[0].trigger("click");
    const sel = lastSelection(w);
    expect(sel.scenes).toEqual(["s2"]);
    // 散选一条 s1 用例后 scenes 回补 s1、cases 带 c2
    const subs = w.findAll(".ds-row.sub").filter((r) => r.text().includes("s1.c2"));
    await subs[0].trigger("click");
    const sel2 = lastSelection(w);
    expect(sel2.scenes).toEqual(["s1", "s2"]);
    expect(sel2.cases).toEqual(["c2"]);
  });

  it("空壳场景（jsonl 形态 0 用例）：不进选中集、禁勾、预设全量也跳过；手写场景（script 形态）恒选中", () => {
    const mixed: Scenario[] = [
      ...scenarios,
      { id: "shell", display_name: "空壳场景", cases: 0, forms: "jsonl" },
      { id: "hand", display_name: "手写场景", cases: 0, forms: "script" },
    ];
    const w = mount(ScenarioPicker, { props: { scenarios: mixed, caseMap } });
    const sel = lastSelection(w);
    expect(sel.scenes).toEqual(["s1", "s2", "hand"]); // shell 被排除，hand（test_*.py 可跑）保留
    const shellRow = w.findAll(".ds-row").filter((r) => r.text().includes("空壳场景"))[0];
    expect(shellRow.classes()).toContain("dim");
    expect(shellRow.text()).toContain("0 例·未录入");
    // 点空壳行不产生新的选中集变化
    const before = lastSelection(w);
    return shellRow.trigger("click").then(() => {
      expect(lastSelection(w)).toEqual(before);
    });
  });
});
