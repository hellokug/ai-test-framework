/** 响应码桶键归一与排序（perf/locust 两引擎统一口径）：无码失败桶旧产物落盘
 * 键为 "error"、新口径统一 "0"，读侧归一后展示；无码失败的文本级归类分布走
 * PerfTimeseries.err_types（0 · timeout × 2 式 chips）。抽自 PerfTaskDetailPage
 * respOpt（2026-11-29），改口径两处（页面/本文件）同步。 */

export type RespCodes = Record<string, number>;

/** 桶键归一：旧产物 "error" → "0"（无码失败），其余原样 */
export function normCodeKey(c: string): string {
  return c === "error" ? "0" : c;
}

/** 点内取码计数：c === "0" 时合并旧 "error" 键（同一桶的旧落盘形状） */
export function codeValue(codes: RespCodes | undefined, c: string): number {
  if (c === "0") return (codes?.["0"] ?? 0) + (codes?.["error"] ?? 0);
  return codes?.[c] ?? 0;
}

/** 全部点收集归一键并排序：数值码升序、无码失败 "0" 沉底（图例最后一根；
 * 归一后 Number("0")=0 会排最前，沉底分支必须保留） */
export function respCodeKeys(
  points: ReadonlyArray<{ resp_codes?: RespCodes }>,
): string[] {
  const set = new Set<string>();
  for (const p of points ?? []) {
    for (const c of Object.keys(p.resp_codes || {})) set.add(normCodeKey(c));
  }
  return [...set].sort((a, b) => {
    const za = a === "0", zb = b === "0";
    if (za !== zb) return za ? 1 : -1;
    return Number(a) - Number(b);
  });
}

/** 图例名（legend/tooltip 共用） */
export function codeLegend(c: string): string {
  return c === "200" ? "200 成功" : c === "0" ? "0（无码失败）" : c;
}

export interface FailDetailRow {
  code: string;
  count: number;
  kind: string;
}

/** 失败详情表行（总览统计卡表单）：无码失败（0）按 err_types 归类一行一类
 * （条数降序在前），HTTP 码失败一行一码（码升序在后，归类即码本身）。
 * 旧产物无 err_types 时 0 桶无明细行 → 返回空数组（表不渲染，chips 兜底）。 */
export function failDetailRows(
  bad: RespCodes | undefined,
  errTypes: Record<string, number> | null | undefined,
): FailDetailRow[] {
  const rows: FailDetailRow[] = [];
  for (const [k, n] of Object.entries(errTypes ?? {})) {
    if (n) rows.push({ code: "0", count: n, kind: k });
  }
  rows.sort((a, b) => b.count - a.count);
  const coded = Object.entries(bad ?? {})
    .filter(([c, n]) => c !== "0" && n)
    .sort((a, b) => Number(a[0]) - Number(b[0]));
  for (const [c, n] of coded) rows.push({ code: c, count: n, kind: `HTTP ${c}` });
  return rows;
}
