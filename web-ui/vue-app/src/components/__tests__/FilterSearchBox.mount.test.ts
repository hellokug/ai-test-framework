// @vitest-environment jsdom
/** FilterSearchBox（搜索框共享模板）挂载测试：点击搜索框弹筛选项菜单、选中生成
 * token 且菜单收起、token 输值回写 vals、× 移除并清值、组件外点击/Esc 收起菜单、
 * 非空 vals 预填自动挂 token、fields=[] 纯壳不弹菜单、回车 emit enter。 */
import { nextTick } from "vue";
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import FilterSearchBox from "../FilterSearchBox.vue";

const FIELDS = [
  { key: "name", label: "名称" },
  { key: "id", label: "ID" },
];

describe("FilterSearchBox 挂载", () => {
  it("点击搜索框弹筛选项菜单；选中生成 token 且菜单收起", async () => {
    const w = mount(FilterSearchBox, { props: { fields: FIELDS } });
    expect(w.find(".fsrch-menu").exists()).toBe(false);
    await w.find(".fsrch").trigger("click");
    expect(w.findAll(".fsrch-menu-item").map((i) => i.text().trim())).toEqual(["名称", "ID"]);
    await w.findAll(".fsrch-menu-item")[0].trigger("click");
    expect(w.find(".fsrch-menu").exists()).toBe(false);
    expect(w.find(".ftoken .k").text()).toBe("名称");
  });

  it("token 输值回写 vals（整体记录更新），× 移除并清值", async () => {
    const w = mount(FilterSearchBox, { props: { fields: FIELDS } });
    await w.find(".fsrch").trigger("click");
    await w.findAll(".fsrch-menu-item")[1].trigger("click"); // ID token
    await w.find(".ftoken input").setValue("abc");
    expect(w.emitted("update:vals")?.at(-1)).toEqual([{ id: "abc" }]);
    await w.find(".ftoken .x").trigger("click");
    expect(w.emitted("update:vals")?.at(-1)).toEqual([{ id: "" }]);
    expect(w.find(".ftoken").exists()).toBe(false);
  });

  it("组件外点击与 Esc 收起菜单；已添加字段不重复进菜单", async () => {
    const w = mount(FilterSearchBox, { props: { fields: FIELDS } });
    await w.find(".fsrch").trigger("click");
    await w.findAll(".fsrch-menu-item")[0].trigger("click");
    await w.find(".fsrch").trigger("click");
    expect(w.findAll(".fsrch-menu-item").map((i) => i.text().trim())).toEqual(["ID"]);
    document.body.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await nextTick(); // v-if 收起是异步刷帧，断言前先等 Vue 更新
    expect(w.find(".fsrch-menu").exists()).toBe(false);
    await w.find(".fsrch").trigger("click");
    await w.find(".fsrch input").trigger("keydown", { key: "Escape" });
    await nextTick();
    expect(w.find(".fsrch-menu").exists()).toBe(false);
  });

  it("kw 输入回写 kw；回车 emit enter", async () => {
    const w = mount(FilterSearchBox, { props: { fields: FIELDS } });
    await w.find(".fsrch input").setValue("perf");
    expect(w.emitted("update:kw")?.[0]).toEqual(["perf"]);
    await w.find(".fsrch input").trigger("keydown", { key: "Enter" });
    expect(w.emitted("enter")?.length).toBe(1);
  });

  it("非空 vals 预填自动挂 token；fields=[] 纯壳不弹菜单", async () => {
    const w = mount(FilterSearchBox, {
      props: { fields: FIELDS, vals: { id: "x1" } },
    });
    expect(w.find(".ftoken .k").text()).toBe("ID");
    expect((w.find(".ftoken input").element as HTMLInputElement).value).toBe("x1");

    const bare = mount(FilterSearchBox, { props: { fields: [], kwPh: "搜索…" } });
    await bare.find(".fsrch").trigger("click");
    expect(bare.find(".fsrch-menu").exists()).toBe(false);
  });
});
