// @vitest-environment jsdom
/** RunLogsPanel 挂载测试：多产物文件名 tab 切换（tab 序按组、切 tab 页码重置）、
 * 全文展开（无 details 折叠）、按行分页（行数档位 + 「行」单位 + 翻页切片）、
 * keylines 关键行块（命中/无命中提示）、单文件不出 tab 栏、空产物空态。 */
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import type { RunLogFile } from "../../types";
import RunLogsPanel from "../RunLogsPanel.vue";

const line = (i: number): string => `line-${String(i).padStart(3, "0")}`;
const manyLines = (n: number): string => Array.from({ length: n }, (_, i) => line(i + 1)).join("\n");

const f = (name: string, path: string, content: string, group = "logs"): RunLogFile => ({
  name,
  path,
  size: content.length,
  content,
  group,
});

const mountPanel = (items: RunLogFile[], keylines = false) =>
  mount(RunLogsPanel, {
    props: { logs: { run_id: "r1", status: "succeeded", work_dir: "/w", items }, keylines },
  });

describe("RunLogsPanel 挂载", () => {
  it("多文件渲染文件名 tab（tab 序按组 logs→junit），全文展开无 details", () => {
    const w = mountPanel([
      f("TEST-runs.xml", "junit/TEST-runs.xml", "<x/>", "junit"),
      f("perf.log", "logs/perf.log", "row-a\nrow-b"),
    ]);
    expect(w.findAll(".ltab").map((t) => t.text().trim())).toEqual(["perf.log", "TEST-runs.xml"]);
    expect(w.find("details").exists()).toBe(false);
    expect(w.find("pre.dump").text()).toBe("row-a\nrow-b");
    expect(w.text()).toContain("logs/perf.log");
  });

  it("分页：520 行文件出 pager 与行数档位，翻页切到第 2 页", async () => {
    const w = mountPanel([f("big.log", "logs/big.log", manyLines(520))]);
    expect(w.text()).toContain("共 520 行");
    expect(w.findAll(".pgsel option").map((o) => o.text().trim())).toEqual([
      "200 行/页",
      "500 行/页",
      "1000 行/页",
      "全部",
    ]);
    expect(w.find("pre.dump").text()).toContain("line-001");
    const next = w.findAll(".pg").find((n) => n.text().includes("下一页"));
    expect(next).toBeTruthy();
    await next!.trigger("click");
    expect(w.text()).toContain("第 2 / 2 页");
    expect(w.find("pre.dump").text()).toContain("line-501");
    expect(w.find("pre.dump").text()).not.toContain("line-001");
  });

  it("点 tab 切换内容并把页码重置回第 1 页", async () => {
    const w = mountPanel([f("big.log", "logs/big.log", manyLines(520)), f("x.log", "logs/x.log", "x1\nx2")]);
    const next = w.findAll(".pg").find((n) => n.text().includes("下一页"));
    await next!.trigger("click"); // 第 1 份文件翻到第 2 页
    await w.findAll(".ltab")[1]!.trigger("click");
    expect(w.find("pre.dump").text()).toBe("x1\nx2");
    await w.findAll(".ltab")[0]!.trigger("click"); // 切回后应回到第 1 页而非第 2 页
    expect(w.find("pre.dump").text()).toContain("line-001");
    expect(w.find("pre.dump").text()).not.toContain("line-501");
  });

  it("keylines=true 输出关键行块 + 全文两块；无命中显示提示", () => {
    const w = mountPanel([f("perf.log", "logs/perf.log", "plain line\n[aite-perf] 爬坡启动\nanother")], true);
    const blocks = w.findAll("pre.dump");
    expect(blocks).toHaveLength(2);
    expect(blocks[0]!.text()).toContain("[aite-perf] 爬坡启动");
    expect(blocks[0]!.text()).not.toContain("plain line");
    expect(blocks[1]!.text()).toContain("plain line");
    const w2 = mountPanel([f("quiet.log", "logs/quiet.log", "nothing special here")], true);
    expect(w2.text()).toContain("未提取到关键行——下方全文可直接查看");
  });

  it("单文件不渲染 tab 栏；空产物渲染空态文案", () => {
    const single = mountPanel([f("only.log", "logs/only.log", "solo")]);
    expect(single.find(".logtabs").exists()).toBe(false);
    expect(single.find("pre.dump").text()).toBe("solo");
    const empty = mountPanel([]);
    expect(empty.text()).toContain("该轮无任何产物存档");
  });
});
