/** 通用分页纯函数（语义逐条对齐 v1 assets/live2.js uiPageSlice/uiPagerHtml）：
 * 四项能力——每页条数档位（15/30/50/全部，0=全部一页铺完）、页码（≤9 全铺，
 * >9 首末+当前窗口+省略号）、« » 首末直达、输入页码跳页（越界自动收拢回合法页）。 */

export type PageMark = number | "…";

export function totalPages(total: number, size: number): number {
  const s = size > 0 ? size : total || 1;
  return Math.max(1, Math.ceil(total / s));
}

export function clampPage(num: number, pages: number): number {
  return Math.min(Math.max(1, num), pages);
}

export function pageSlice<T>(rows: T[], num: number, size: number): T[] {
  const s = size > 0 ? size : rows.length || 1;
  return rows.slice((num - 1) * s, num * s);
}

/** 页码标记序列：与 v1 uiPagerHtml 完全同算法——
 * ≤9 全铺；>9 取 [1,2,n-1,n,n+1,pages-1,pages] 去重排序，间隔 >1 补省略号 */
export function pageMarks(cur: number, pages: number): PageMark[] {
  if (pages <= 9) return Array.from({ length: pages }, (_, i) => i + 1);
  const want = [...new Set([1, 2, cur - 1, cur, cur + 1, pages - 1, pages])]
    .filter((p) => p >= 1 && p <= pages)
    .sort((a, b) => a - b);
  const marks: PageMark[] = [];
  want.forEach((p, i) => {
    if (i && p - want[i - 1] > 1) marks.push("…");
    marks.push(p);
  });
  return marks;
}
