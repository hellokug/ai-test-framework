// @vitest-environment jsdom
/** TasksFilterBar 挂载测试：常用下拉左置于搜索框、搜索框点击弹高级条件菜单
 * （选条件生成 token 且菜单即收起）、组件外点击收起、token 输值/移除回写 v-model。 */
import { nextTick } from "vue";
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import TasksFilterBar from "../TasksFilterBar.vue";

const baseProps = {
  counts: { all: 3, succeeded: 2, failed: 1, running: 0 },
  models: ["gpt-x", "glm-5"],
};

describe("TasksFilterBar 挂载", () => {
  it("常用筛选（状态/模型下拉）左置，搜索框在后，无「＋条件」按钮", () => {
    const w = mount(TasksFilterBar, { props: baseProps });
    const order = w.findAll(".filterbar > *").map((n) => n.classes()[0]);
    expect(order.slice(0, 3)).toEqual(["in", "in", "fsrch"]);
    expect(w.find(".fsrch-add").exists()).toBe(false);
  });

  it("点击搜索框弹条件菜单；选「执行人」生成 token 并收起", async () => {
    const w = mount(TasksFilterBar, { props: baseProps });
    expect(w.find(".fsrch-menu").exists()).toBe(false);
    await w.find(".fsrch").trigger("click");
    expect(w.find(".fsrch-menu").exists()).toBe(true);
    const items = w.findAll(".fsrch-menu-item");
    expect(items.map((i) => i.text().trim())).toEqual(["执行人", "被测版本"]);
    await items[0].trigger("click");
    expect(w.find(".fsrch-menu").exists()).toBe(false);
    expect(w.find(".ftoken .k").text()).toBe("执行人");
  });

  it("组件外点击收起菜单；token 输值回写 v-model，× 移除并清空", async () => {
    const w = mount(TasksFilterBar, { props: baseProps });
    await w.find(".fsrch").trigger("click");
    expect(w.find(".fsrch-menu").exists()).toBe(true);
    document.body.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await nextTick(); // v-if 收起是异步刷帧，断言前先等 Vue 更新
    expect(w.find(".fsrch-menu").exists()).toBe(false);

    await w.find(".fsrch").trigger("click");
    await w.findAll(".fsrch-menu-item")[1].trigger("click"); // 被测版本 token
    const inp = w.find(".ftoken input");
    await inp.setValue("v1.3");
    expect(w.emitted("update:ver")?.[0]).toEqual(["v1.3"]);
    await w.find(".ftoken .x").trigger("click");
    expect(w.emitted("update:ver")?.[1]).toEqual([""]);
    expect(w.find(".ftoken").exists()).toBe(false);
  });

  it("状态下拉与模型下拉仍回写 v-model", async () => {
    const w = mount(TasksFilterBar, { props: baseProps });
    const sels = w.findAll("select.in");
    await sels[0].setValue("failed");
    expect(w.emitted("update:status")?.[0]).toEqual(["failed"]);
    await sels[1].setValue("glm-5");
    expect(w.emitted("update:model")?.[0]).toEqual(["glm-5"]);
  });

  it("conds 限定高级条件菜单（域不支持的字段不暴露成死条件）", async () => {
    const w = mount(TasksFilterBar, { props: { ...baseProps, conds: ["owner"] } });
    await w.find(".fsrch").trigger("click");
    expect(w.findAll(".fsrch-menu-item").map((i) => i.text().trim())).toEqual(["执行人"]);
  });
});
