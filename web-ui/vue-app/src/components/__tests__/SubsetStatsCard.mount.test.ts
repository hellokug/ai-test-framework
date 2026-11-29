// @vitest-environment jsdom
/** SubsetStatsCard 挂载测试：编号列 + 逐子集说明列（BFCL v4 映射命中/未知回落/
 * 聚合综合说明）、单项在前聚合垫后带「综合」徽标、单/多指标列切换、空数据
 * 不渲染行、脚注含子集概念说明。 */
import { describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import SubsetStatsCard from "../SubsetStatsCard.vue";
import type { SubsetStat } from "../../types";

const BFCL: Record<string, SubsetStat[]> = {
  bfcl_v4: [
    { metric: "accuracy", name: "simple_python", score: 0.9, num: 4, aggregate: false },
    { metric: "accuracy", name: "multi_turn_base", score: 0.7, num: 6, aggregate: false },
    { metric: "accuracy", name: "agentic", score: 0.75, num: 0, aggregate: true },
  ],
};

const cellsOf = (w: ReturnType<typeof mount>, tr: number): string[] =>
  w.findAll("tbody tr")[tr].findAll("td").map((c) => c.text());

describe("SubsetStatsCard 挂载", () => {
  it("编号 + 说明列：映射命中、聚合垫后带综合徽标、脚注含概念说明", () => {
    const w = mount(SubsetStatsCard, { props: { subsets: BFCL } });
    expect(w.findAll("thead th").map((c) => c.text())).toEqual([
      "编号", "子集", "样本数", "得分", "说明",
    ]);
    expect(w.findAll("tbody tr")).toHaveLength(3);
    expect(cellsOf(w, 0)).toEqual(["1", "simple_python", "4", "0.9", "Python 单函数调用"]);
    const last = cellsOf(w, 2);
    expect(last[1]).toContain("agentic");
    expect(last[1]).toContain("综合");
    expect(last[4]).toContain("综合：搜索+记忆");
    expect(w.findAll(".agg-badge")).toHaveLength(1);
    expect(w.find(".ss-note").text()).toContain("什么是「子集」");
  });

  it("未知子集说明回落：聚合=综合分、单项=能力组", () => {
    const odd: Record<string, SubsetStat[]> = {
      ds: [
        { metric: "acc", name: "mystery", score: 0.5, num: 1, aggregate: false },
        { metric: "acc", name: "BLEND", score: 0.6, num: 2, aggregate: true },
      ],
    };
    const w = mount(SubsetStatsCard, { props: { subsets: odd } });
    const texts = w.findAll("tbody tr td").map((c) => c.text());
    expect(texts).toContain("单项能力组");
    expect(texts).toContain("基准官方合成的综合分");
  });

  it("多指标渲染指标列（6 列），空数据不渲染行", () => {
    const multi: Record<string, SubsetStat[]> = {
      ds: [
        { metric: "acc", name: "s1", score: 0.5, num: 1, aggregate: false },
        { metric: "f1", name: "s1", score: 0.6, num: 1, aggregate: false },
      ],
    };
    const w = mount(SubsetStatsCard, { props: { subsets: multi } });
    expect(w.findAll("thead th").map((c) => c.text())).toEqual([
      "编号", "子集", "指标", "样本数", "得分", "说明",
    ]);
    expect(w.findAll("tbody tr")).toHaveLength(2);
    const none = mount(SubsetStatsCard, { props: { subsets: undefined } });
    expect(none.findAll("tbody tr")).toHaveLength(0);
  });
});
