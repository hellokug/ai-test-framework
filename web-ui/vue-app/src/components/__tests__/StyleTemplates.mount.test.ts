// @vitest-environment jsdom
/** 样式模板挂载测试（轮一三件套 + 轮二四模板）：DrawerShell（壳结构 / scrim+✕ close
 * 语义 / 默认插槽落位 / crumb 缺省不渲染）、FormSection（num/title/sub、序号 0、无头
 * 分区）、PageHead（title/crumb/#right、#title+#crumb 富插槽、h1Class）、FormField
 * （label/req/q、#label 富标签、无标签不渲染 p-label）、CardPanel（title/#extra 头部、
 * 无头卡片）、EmptyState（colspan=表格空行 / 缺省 div 空态）、DataTable（th 按列模型、
 * td 顺序跟 visibleCols、tdClass、owner 缺省、acts 包裹 click.stop、行点击 open、
 * 空行跨全列、拖拽手柄按 noResize）。 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import DrawerShell from "../DrawerShell.vue";
import FormSection from "../FormSection.vue";
import PageHead from "../PageHead.vue";
import FormField from "../FormField.vue";
import CardPanel from "../CardPanel.vue";
import EmptyState from "../EmptyState.vue";
import DataTable from "../DataTable.vue";
import type { ColDef } from "../../stores/tableCols";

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

describe("FormField 挂载", () => {
  it("label/req/q + 控件默认插槽；#label 富标签；无标签不渲染 p-label", () => {
    const w = mount(FormField, {
      props: { label: "并发数", req: true, q: "固定并发基准" },
      slots: { default: '<input class="in probe-in" />' },
    });
    expect(w.find(".p-row .p-label").text()).toBe("并发数*?");
    expect(w.find(".p-label i.req").exists()).toBe(true);
    expect(w.find(".p-label i.q").attributes("title")).toBe("固定并发基准");
    expect(w.find("input.probe-in").exists()).toBe(true);
    const rich = mount(FormField, {
      slots: { label: '用例过滤 <small class="faint">每行一条</small>', default: '<span class="probe-x">x</span>' },
    });
    expect(rich.find(".p-label small.faint").exists()).toBe(true);
    const none = mount(FormField, { slots: { default: '<span class="probe-y">y</span>' } });
    expect(none.find(".p-label").exists()).toBe(false);
    expect(none.find(".probe-y").exists()).toBe(true);
  });

  it("问号圆标 .q 与扩展参数标签列宽定义在全局单源 base.css（不退回 scoped 漏生效）", () => {
    const css = readFileSync(resolve(__dirname, "../../styles/base.css"), "utf-8");
    expect(css).toMatch(/^\.q\s*\{[\s\S]*?border-radius:\s*50%[\s\S]*?font-style:\s*normal/m);
    expect(css).toMatch(/^\.q:hover\s*\{/m);
    expect(css).toContain(".genparams .p-label");
  });
});

describe("CardPanel 挂载", () => {
  it("title/#extra 头部 + 内容插槽；无 title/extra 渲染无头卡片", () => {
    const w = mount(CardPanel, {
      props: { title: "观测结果" },
      slots: { extra: '<span class="sub probe-sub">已完成</span>', default: '<p class="probe-body">B</p>' },
    });
    expect(w.find("section.card .card-head h3").text()).toBe("观测结果");
    expect(w.find(".card-head .probe-sub").exists()).toBe(true);
    expect(w.find(".probe-body").exists()).toBe(true);
    const headless = mount(CardPanel, { slots: { default: '<p class="probe-y">y</p>' } });
    expect(headless.find(".card-head").exists()).toBe(false);
    expect(headless.find("section.card .probe-y").exists()).toBe(true);
  });
});

describe("EmptyState 挂载", () => {
  it("colspan=表格空行 tr>td.empty；缺省=div 空态块；插槽与 text 双入口", () => {
    const w = mount(EmptyState, { props: { colspan: 8 }, slots: { default: "暂无数据" } });
    expect(w.find("tr td.empty").attributes("colspan")).toBe("8");
    expect(w.find("td.empty").text()).toBe("暂无数据");
    const d = mount(EmptyState, { props: { text: "正在加载…" } });
    expect(d.find("div.empty").text()).toBe("正在加载…");
    expect(d.find("tr").exists()).toBe(false);
  });
});

describe("DataTable 挂载", () => {
  const COLS: ColDef[] = [
    { key: "name", label: "名称", required: true, w: 120 },
    { key: "owner", label: "执行人", w: 80 },
    { key: "acts", label: "操作", required: true, w: 100, noResize: true, r: true },
  ];
  const rows = [
    { id: "a1", name: "任务A" },
    { id: "b2", name: "任务B" },
  ];

  it("th 按列模型；td 顺序跟 visibleCols；tdClass 落 td；owner 缺省「—」；行点击 emit open", async () => {
    const w = mount(DataTable, {
      props: {
        tableId: "test-shell",
        cols: COLS,
        tableLabel: "测试列表",
        rows,
        tdClass: { owner: "dim" },
      },
      slots: {
        name: '<b class="probe-name">{{ params.row.name }}</b>',
        acts: '<button class="act probe-act">编辑</button>',
      },
    });
    const heads = w.findAll("thead th").map((t) => t.text().trim());
    expect(heads).toEqual(["名称", "执行人", "操作"]);
    const tds = w.findAll("tbody tr")[0].findAll("td");
    expect(tds.length).toBe(3);
    expect(tds[0].find(".probe-name").text()).toBe("任务A");
    expect(tds[1].classes()).toContain("dim");
    expect(tds[1].text()).toBe("—");
    expect(tds[2].find(".acts-txt").exists()).toBe(true);
    await tds[2].find(".probe-act").trigger("click");
    expect(w.emitted("open")).toBeUndefined(); // acts 包裹 @click.stop，不触发行点击
    await tds[0].trigger("click");
    expect(w.emitted("open")?.length).toBe(1);
    expect((w.emitted("open")?.[0] as unknown[])[0]).toEqual(rows[0]);
  });

  it("空数据行跨全列；拖拽手柄按 noResize 出现；owner 无插槽走缺省", () => {
    const w = mount(DataTable, {
      props: { tableId: "test-shell-empty", cols: COLS, rows: [], emptyText: "无匹配" },
    });
    const empty = w.find("tbody td.empty");
    expect(empty.attributes("colspan")).toBe("3");
    expect(empty.text()).toBe("无匹配");
    expect(w.findAll(".rz-handle").length).toBe(2); // acts noResize 不出手柄
    expect(w.findAll("tbody tr").length).toBe(1);
  });
});
