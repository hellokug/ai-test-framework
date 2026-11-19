/** 分页纯函数单测：语义对照 v1 render_check.cjs 分页断言组
 * （uiPageSlice 首页/第 2 页切片、越界收拢、「全部」一页铺完；
 * uiPagerHtml 首末直达/跳页/档位/当前页唯一高亮/多页省略号）。 */
import { describe, expect, it } from "vitest";
import { clampPage, pageMarks, pageSlice, totalPages } from "../usePager";

describe("totalPages / pageSlice", () => {
  const rows = Array.from({ length: 40 }, (_, i) => i);

  it("40 行 15 条/页 → 3 页；第 2 页切片为 15..29", () => {
    expect(totalPages(40, 15)).toBe(3);
    expect(pageSlice(rows, 2, 15)).toEqual(rows.slice(15, 30));
  });

  it("越界页码由 clampPage 收拢回合法页（对齐跳页输入越界行为）", () => {
    expect(clampPage(99, 3)).toBe(3);
    expect(clampPage(0, 3)).toBe(1);
    expect(clampPage(-5, 3)).toBe(1);
    expect(clampPage(2, 3)).toBe(2);
  });

  it("size=0「全部」→ 一页铺完（0 行也保持 1 页）", () => {
    expect(totalPages(40, 0)).toBe(1);
    expect(totalPages(0, 0)).toBe(1);
    expect(pageSlice(rows, 1, 0)).toEqual(rows);
  });

  it("档位边界：刚好整除与余 1 行", () => {
    expect(totalPages(30, 15)).toBe(2);
    expect(totalPages(31, 15)).toBe(3);
    expect(totalPages(1, 15)).toBe(1);
  });
});

describe("pageMarks（页码标记 + 省略号）", () => {
  it("≤9 页全铺", () => {
    expect(pageMarks(1, 9)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(pageMarks(3, 5)).toEqual([1, 2, 3, 4, 5]);
  });

  it("20 页当前 10 → 首末 + 当前窗口 + 两侧省略号", () => {
    expect(pageMarks(10, 20)).toEqual([1, 2, "…", 9, 10, 11, "…", 19, 20]);
  });

  it("20 页当前 1/2 → 起始窗口无前省略号", () => {
    expect(pageMarks(1, 20)).toEqual([1, 2, "…", 19, 20]);
    expect(pageMarks(2, 20)).toEqual([1, 2, 3, "…", 19, 20]);
  });

  it("当前页唯一高亮：标记序列无重复且包含当前页", () => {
    for (const cur of [1, 5, 10, 15, 20]) {
      const marks = pageMarks(cur, 20).filter((m): m is number => m !== "…");
      expect(new Set(marks).size).toBe(marks.length);
      expect(marks).toContain(cur);
    }
  });
});
