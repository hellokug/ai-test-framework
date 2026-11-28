// @vitest-environment jsdom
/** 样式模板三件套挂载测试：DrawerShell（壳结构 / scrim+✕ close 语义 / 默认插槽落位 /
 * crumb 缺省不渲染）、FormSection（num/title/sub、序号 0、无头分区）、PageHead
 * （title/crumb/#right、#title+#crumb 富插槽、h1Class）。 */
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import DrawerShell from "../DrawerShell.vue";
import FormSection from "../FormSection.vue";
import PageHead from "../PageHead.vue";

describe("DrawerShell 挂载", () => {
  it("壳结构 + scrim/✕ 都 emit close + 默认插槽落位", async () => {
    const w = mount(DrawerShell, {
      props: { title: "导入数据集", crumb: "四来源", size: "lg" },
      slots: {
        default:
          '<div class="d-body"><p class="probe-body">BODY</p></div><div class="d-foot"><button class="btn">保存</button></div>',
      },
    });
    expect(w.find("aside.drawer.drawer-lg").exists()).toBe(true);
    expect(w.find(".d-head h2").text()).toBe("导入数据集");
    expect(w.find(".d-head .crumb").text()).toBe("四来源");
    expect(w.find(".d-body .probe-body").exists()).toBe(true);
    expect(w.find(".d-foot .btn").text()).toBe("保存");
    await w.find(".scrim").trigger("click");
    await w.find(".d-head .op").trigger("click");
    expect(w.emitted("close")?.length).toBe(2);
  });

  it("crumb 缺省不渲染；size 缺省无宽度类", () => {
    const w = mount(DrawerShell, {
      props: { title: "T" },
      slots: { default: '<div class="d-body"></div>' },
    });
    expect(w.find(".d-head .crumb").exists()).toBe(false);
    expect(w.find("aside.drawer.drawer-lg").exists()).toBe(false);
    expect(w.find(".d-body").exists()).toBe(true);
  });
});

describe("FormSection 挂载", () => {
  it("num/title/sub 渲染；序号 0 合法；无头分区不渲染 sec-head", () => {
    const w = mount(FormSection, {
      props: { num: 0, title: "压力", sub: "并发与墙钟上限" },
      slots: { default: '<div class="probe-row">ROW</div>' },
    });
    expect(w.find(".sec-num").text()).toBe("0");
    expect(w.find(".sec-head b").text()).toBe("压力");
    expect(w.find(".sec-head small").text()).toBe("并发与墙钟上限");
    expect(w.find(".probe-row").exists()).toBe(true);
    const h = mount(FormSection, { slots: { default: '<p class="probe-x">x</p>' } });
    expect(h.find(".sec-head").exists()).toBe(false);
    expect(h.find(".probe-x").exists()).toBe(true);
  });
});

describe("PageHead 挂载", () => {
  it("title/crumb/#right；缺省不渲染 crumb 与 phead-r", () => {
    const w = mount(PageHead, {
      props: { title: "任务列表", crumb: "engine=pytest" },
      slots: { right: '<button class="btn">刷新</button>' },
    });
    expect(w.find("h1").text()).toBe("任务列表");
    expect(w.find(".crumb").text()).toBe("engine=pytest");
    expect(w.find(".phead-r .btn").text()).toBe("刷新");
    const p = mount(PageHead, { props: { title: "加载中…" } });
    expect(p.find(".crumb").exists()).toBe(false);
    expect(p.find(".phead-r").exists()).toBe(false);
  });

  it("#title/#crumb 富插槽 + h1Class 落 h1", () => {
    const w = mount(PageHead, {
      props: { h1Class: "dh" },
      slots: {
        title: '任务A <span class="lamp ok"><i></i>成功</span>',
        crumb: "#ab12 · engine=<b>pytest</b>",
      },
    });
    expect(w.find("h1.dh").exists()).toBe(true);
    expect(w.find("h1 .lamp.ok").exists()).toBe(true);
    expect(w.find(".crumb b").text()).toBe("pytest");
  });
});
