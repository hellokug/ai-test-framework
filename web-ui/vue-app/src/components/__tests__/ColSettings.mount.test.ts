// @vitest-environment jsdom
/** ColSettings（表格工具栏 ⚙）挂载测试：无注册表格不渲染、弹层列清单
 * （必选列禁用勾选）、勾选走 store、恢复默认复位。弹层 Teleport 到 body，
 * 断言查 document.body 而非 wrapper。 */
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import ColSettings from "../ColSettings.vue";
import { tableCols } from "../../stores/tableCols";

const T_ID = "t-test";
const defs = [
  { key: "name", label: "运行", required: true, w: 200 },
  { key: "owner", label: "执行人", w: 80 },
];

beforeEach(() => {
  localStorage.clear();
  tableCols.reset(T_ID);
  document.body.innerHTML = ""; // 清掉上一个用例 Teleport 出去的弹层
});
afterEach(() => tableCols.unregister(T_ID));

describe("ColSettings 挂载", () => {
  it("无注册表格时不渲染 ⚙；注册后渲染", () => {
    const w1 = mount(ColSettings);
    expect(w1.find(".colgear").exists()).toBe(false);
    tableCols.register(T_ID, defs, "任务列表");
    const w = mount(ColSettings);
    expect(w.find(".colgear").exists()).toBe(true);
    expect(w.find("button[aria-label='表格列设置']").exists()).toBe(true);
  });

  it("点 ⚙ 弹出列清单（Teleport 到 body）：必选列禁用勾选并带标", async () => {
    tableCols.register(T_ID, defs, "任务列表");
    const w = mount(ColSettings);
    await w.find(".op").trigger("click");
    const rows = document.body.querySelectorAll(".colpop-row");
    expect(rows).toHaveLength(2);
    expect((rows[0].querySelector("input") as HTMLInputElement).disabled).toBe(true);
    expect((rows[1].querySelector("input") as HTMLInputElement).disabled).toBe(false);
    expect(rows[0].textContent).toContain("必选");
    expect(document.body.querySelector(".colpop-head")?.textContent).toContain("任务列表");
  });

  it("勾选可选列写入 store，「恢复默认」复位", async () => {
    tableCols.register(T_ID, defs, "任务列表");
    const w = mount(ColSettings);
    await w.find(".op").trigger("click");
    const ownerRow = Array.from(document.body.querySelectorAll(".colpop-row")).find((r) =>
      r.textContent?.includes("执行人"),
    ) as HTMLElement;
    (ownerRow.querySelector("input") as HTMLInputElement).click();
    expect(tableCols.isOn(T_ID, "owner")).toBe(false);
    expect(tableCols.isOn(T_ID, "name")).toBe(true);
    const resetBtn = document.body.querySelector(".colpop-foot .btn.sm") as HTMLButtonElement;
    resetBtn.click();
    expect(tableCols.isOn(T_ID, "owner")).toBe(true);
  });
});
