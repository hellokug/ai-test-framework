// @vitest-environment jsdom
/** SubsetStatsCard 挂载测试：子集行渲染（单项在前/聚合垫后带「综合」徽标）、
 * 单指标不渲染指标列/多指标渲染、空数据不渲染表格行、卡内含子集说明脚注。 */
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

describe("SubsetStatsCard 挂载", () => {
  it("渲染子集行：单项在前、聚合垫后带综合徽标，脚注含子集说明", () => {
    const w = mount(SubsetStatsCard, { props: { subsets: BFCL } });
    const names = w.findAll("tbody td:first-child").map((c) => c.text());
    expect(names[0]).toContain("simple_python");
    expect(names[names.length - 1]).toContain("agentic");
    expect(names[names.length - 1]).toContain("综合");
    expect(w.findAll(".agg-badge")).toHaveLength(1);
    expect(w.find(".ss-note").text()).toContain("什么是「子集」");
  });

  it("单指标不渲染指标列，多指标渲染且行数齐全", () => {
    const single = mount(SubsetStatsCard, { props: { subsets: BFCL } });
    expect(single.findAll("thead th").map((c) => c.text())).toEqual(["子集", "样本数", "得分"]);
    const multi: Record<string, SubsetStat[]> = {
      ds: [
        { metric: "acc", name: "s1", score: 0.5, num: 1, aggregate: false },
        { metric: "f1", name: "s1", score: 0.6, num: 1, aggregate: false },
      ],
    };
    const w = mount(SubsetStatsCard, { props: { subsets: multi } });
    expect(w.findAll("thead th").map((c) => c.text())).toEqual(["子集", "指标", "样本数", "得分"]);
    expect(w.findAll("tbody tr")).toHaveLength(2);
  });

  it("空/缺数据：不渲染表格行", () => {
    const w = mount(SubsetStatsCard, { props: { subsets: undefined } });
    expect(w.findAll("tbody tr")).toHaveLength(0);
  });
});
