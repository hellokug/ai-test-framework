// @vitest-environment jsdom
/** DsPicker（数据集选择器）挂载测试：标签筛选统一走搜索框（chips 行已按 owner
 * 2026-11-29 决策移除，钉住不回添）——菜单含 标签 项、token contains 过滤、
 * × 移除恢复全量、kw 兜底命中标签字段。 */
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import DsPicker from "../DsPicker.vue";
import type { BenchmarkEntry } from "../../types";

const ITEMS: BenchmarkEntry[] = [
  { name: "aime24", pretty_name: "AIME-2024", metrics: ["accuracy"], tags: ["Math", "Reasoning"] },
  { name: "a_okvqa", pretty_name: "A-OKVQA", metrics: ["accuracy"], tags: ["Knowledge", "MCQ"] },
  { name: "acebench", pretty_name: "ACEBench", metrics: ["accuracy"], tags: ["Agent"] },
];

describe("DsPicker 挂载", () => {
  it("标签 chips 行已移除，列表默认全量", () => {
    const w = mount(DsPicker, { props: { items: ITEMS } });
    expect(w.findAll(".chip").length).toBe(0);
    expect(w.findAll(".ds-row").length).toBe(3);
  });

  it("搜索菜单含 标签 项；token 输值按 contains 过滤", async () => {
    const w = mount(DsPicker, { props: { items: ITEMS } });
    await w.find(".fsrch").trigger("click");
    const labels = w.findAll(".fsrch-menu-item").map((i) => i.text().trim());
    expect(labels).toContain("标签");
    await w.findAll(".fsrch-menu-item").filter((i) => i.text().trim() === "标签")[0].trigger("click");
    await w.find(".ftoken input").setValue("know");
    expect(w.findAll(".ds-row").length).toBe(1);
    expect(w.find(".ds-row").text()).toContain("a_okvqa");
  });

  it("token × 移除清值后列表恢复全量", async () => {
    const w = mount(DsPicker, { props: { items: ITEMS } });
    await w.find(".fsrch").trigger("click");
    await w.findAll(".fsrch-menu-item").filter((i) => i.text().trim() === "标签")[0].trigger("click");
    await w.find(".ftoken input").setValue("math");
    expect(w.findAll(".ds-row").length).toBe(1);
    await w.find(".ftoken .x").trigger("click");
    expect(w.findAll(".ds-row").length).toBe(3);
  });

  it("kw 关键词兜底命中标签字段", async () => {
    const w = mount(DsPicker, { props: { items: ITEMS } });
    await w.find(".fsrch input").setValue("agent");
    expect(w.findAll(".ds-row").length).toBe(1);
    expect(w.find(".ds-row").text()).toContain("acebench");
  });
});
