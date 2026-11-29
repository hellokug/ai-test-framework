// @vitest-environment jsdom
/** DsPicker（数据集选择器）挂载测试：标签 chips 点选过滤列表（此前迁移
 * FilterSearchBox 时 hitTag 条件丢失、chips 成死 UI 的回归）+ chips 与搜索框
 * 标签条件同状态（token 回显）+ 菜单含 标签 项 + token contains 过滤 + kw
 * 兜底命中标签字段 + 全部标签清空恢复。 */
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
  it("标签 chip 点选过滤列表；全部标签清空恢复", async () => {
    const w = mount(DsPicker, { props: { items: ITEMS } });
    expect(w.findAll(".ds-row").length).toBe(3);
    await w.findAll(".chip").filter((c) => c.text() === "Math")[0].trigger("click");
    expect(w.findAll(".ds-row").length).toBe(1);
    expect(w.find(".ds-row").text()).toContain("aime24");
    await w.findAll(".chip")[0].trigger("click"); // 全部标签
    expect(w.findAll(".ds-row").length).toBe(3);
  });

  it("标签条件与搜索框 token 同状态：chip 点选后 token 挂上并回显值", async () => {
    const w = mount(DsPicker, { props: { items: ITEMS } });
    await w.findAll(".chip").filter((c) => c.text() === "Math")[0].trigger("click");
    expect(w.find(".ftoken .k").text()).toBe("标签");
    expect((w.find(".ftoken input").element as HTMLInputElement).value).toBe("Math");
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

  it("kw 关键词兜底命中标签字段", async () => {
    const w = mount(DsPicker, { props: { items: ITEMS } });
    await w.find(".fsrch input").setValue("agent");
    expect(w.findAll(".ds-row").length).toBe(1);
    expect(w.find(".ds-row").text()).toContain("acebench");
  });
});
