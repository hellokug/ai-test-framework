// @vitest-environment jsdom
/** GenParamsPanel 挂载测试：28 参数银行分页（默认 10/页、档位 10/20/30/50 无
 * 「全部」档）、excludeKeys 排除、bool select、v-model 回路与「已填」计数。
 * 参数定义/序列化纯函数另见 utils/genParams（此处只测面板交互）。 */
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";

import GenParamsPanel from "../GenParamsPanel.vue";
import { GEN_PARAM_BANK } from "../../utils/genParams";

const vals = (over: Record<string, string> = {}) => ({
  ...Object.fromEntries(GEN_PARAM_BANK.map((p) => [p.key, ""])),
  ...over,
});

describe("GenParamsPanel 挂载", () => {
  it("全银行 28 项：默认一页 10 行 + meta 计数 + 档位无「全部」+ 翻页", async () => {
    const w = mount(GenParamsPanel, { props: { modelValue: vals() } });
    expect(w.find(".hint").text()).toContain("共 28 个常用参数");
    expect(w.find(".hint").text()).toContain("已填 0");
    expect(w.findAll(".p-row").length).toBe(10);
    expect(w.findAll(".p-row")[0].find(".p-label").text()).toContain("max_new_tokens");
    const sizes = w.findAll(".pgsel option").map((o) => o.text());
    expect(sizes).toEqual(["10 个/页", "20 个/页", "30 个/页", "50 个/页"]); // 无「全部」档
    await w.findAll(".pg").find((p) => p.text().includes("下一页"))!.trigger("click");
    expect(w.findAll(".p-row")[0].find(".p-label").text()).toContain("repetition_penalty");
    await w.findAll(".pg").find((p) => p.text().includes("下一页"))!.trigger("click");
    expect(w.findAll(".p-row").length).toBe(8); // 28 = 10 + 10 + 8
  });

  it("v-model 回路：input/select 变更 emit 整值对象；已填计数随 props 更新", async () => {
    const w = mount(GenParamsPanel, { props: { modelValue: vals() } });
    const tempRow = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith("temperature"))!;
    await tempRow.find("input").setValue("0.5");
    const emitted = w.emitted("update:modelValue")!.at(-1)![0] as Record<string, string>;
    expect(emitted.temperature).toBe("0.5");
    expect(emitted.max_tokens).toBe(""); // 其余键原值保持
    const echoRow = w.findAll(".p-row").find((r) => r.find(".p-label").text().startsWith("echo"))!;
    const sel = echoRow.find("select");
    expect(sel.exists()).toBe(true); // bool 走 select
    expect(sel.findAll("option").map((o) => o.element.value)).toEqual(["", "true", "false"]);
    await sel.setValue("true");
    expect((w.emitted("update:modelValue")!.at(-1)![0] as Record<string, string>).echo).toBe("true");
    await w.setProps({ modelValue: vals({ temperature: "0.5", echo: "true" }) });
    expect(w.find(".hint").text()).toContain("已填 2");
  });

  it("excludeKeys：排除键不渲染且计数同步（perf 域排除 max_tokens → 27 项）", () => {
    const w = mount(GenParamsPanel, { props: { modelValue: vals(), excludeKeys: ["max_tokens"] } });
    const labels = w.findAll(".p-label").map((l) => l.text());
    expect(labels.some((t) => t.startsWith("max_tokens"))).toBe(false);
    expect(w.find(".hint").text()).toContain("共 27 个常用参数");
    expect(w.findAll(".p-row").length).toBe(10); // 第 1 页仍是 10 行
  });

  it("档位切 50/页：28 行单页铺完", async () => {
    const w = mount(GenParamsPanel, { props: { modelValue: vals() } });
    await w.find(".pgsel").setValue("50");
    expect(w.findAll(".p-row").length).toBe(28);
    expect(w.findAll(".pg").some((p) => p.text().includes("下一页"))).toBe(false); // 单页无翻页钮
  });
});
