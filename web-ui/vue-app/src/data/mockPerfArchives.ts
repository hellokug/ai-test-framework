/** 版本归档 mock（确定性，零随机）：形状与 /perf/archives 契约一致。
 * 独立文件避开 data/mock.ts 的并行租约；对比推导复用 utils/perfMetrics 的
 * LOWER_IS_BETTER 方向副本（与后端 perf_common 单一来源同步维护）。 */
import type { PerfArchive, PerfCompareResult } from "../types";
import { LOWER_IS_BETTER } from "../utils/perfMetrics";

function mkArchive(p: {
  id: string;
  version: string;
  batch: string;
  deploy: string;
  overall: Record<string, number | null>;
  levels: Record<string, Record<string, number | null>>;
  created: string;
}): PerfArchive {
  return {
    id: p.id,
    run_id: 6200 + Number(p.id.replace(/\D/g, "") || 0),
    task_id: `perf-task-${p.id.slice(-1)}`,
    task_name: `压测-${p.version}`,
    engine: "evalscope-perf",
    version: p.version,
    model: "deepseek-chat",
    params: { batch_size: p.batch, 部署形态: p.deploy, GPU: "A100×8" },
    notes: "",
    details: { overall: p.overall, levels: p.levels },
    created_at: p.created,
    updated_at: p.created,
  };
}

const BASE_C8 = {
  qps: 4.2,
  output_tps: 760.5,
  avg_output_tokens: 512,
  success_rate: 0.995,
  ttft_ms: 780,
  ttft_p95_ms: 1150,
  tpot_ms: 42,
  latency_p99_ms: 4100,
};

/** mock 演示：v2.0 基线档 / v2.1 换 batch_size / v2.1 加开 c16 档（缺失/新增样例） */
export function mockPerfArchives(): { items: PerfArchive[]; count: number } {
  const items = [
    mkArchive({
      id: "a-v20", version: "v2.0", batch: "4", deploy: "vLLM (tp=2)",
      overall: BASE_C8,
      levels: { "perf:c8": { ...BASE_C8 } },
      created: "2026-11-25T10:00:00",
    }),
    mkArchive({
      id: "a-v21", version: "v2.1", batch: "8", deploy: "vLLM (tp=2)",
      overall: {
        qps: 4.9, output_tps: 830, avg_output_tokens: 512,
        success_rate: 0.991, ttft_ms: 690, ttft_p95_ms: 1020,
        tpot_ms: 39, latency_p99_ms: 3900,
      },
      levels: {
        "perf:c8": {
          qps: 4.9, output_tps: 830, avg_output_tokens: 512,
          success_rate: 0.991, ttft_ms: 690, ttft_p95_ms: 1020,
          tpot_ms: 39, latency_p99_ms: 3900,
        },
        "perf:c16": {
          qps: 9.1, output_tps: 1540, avg_output_tokens: 512,
          success_rate: 0.988, ttft_ms: 950, ttft_p95_ms: 1600,
          tpot_ms: 47, latency_p99_ms: 5200,
        },
      },
      created: "2026-11-26T15:00:00",
    }),
    mkArchive({
      id: "a-v21b4", version: "v2.1", batch: "4", deploy: "SGLang (dp=2)",
      overall: {
        qps: 4.6, output_tps: 800, avg_output_tokens: 512,
        success_rate: 0.993, ttft_ms: 720, ttft_p95_ms: 1080,
        tpot_ms: 40, latency_p99_ms: 4050,
      },
      levels: { "perf:c8": { qps: 4.6, output_tps: 800, success_rate: 0.993,
                             ttft_ms: 720, tpot_ms: 40 } },
      created: "2026-11-26T18:30:00",
    }),
  ];
  return { items, count: items.length };
}

/** mock 对比推导：与后端 compute_compare 同口径（键并集基线序优先 +
 * LOWER_IS_BETTER 方向判定），仅服务 mock 演示分支。 */
export function mockPerfCompare(ids: string[], baseline?: string): PerfCompareResult {
  const { items } = mockPerfArchives();
  const rows = ids.map((id) => items.find((a) => a.id === id)).filter((a): a is PerfArchive => !!a);
  if (rows.length < 2) throw new Error("对比至少需要 2 条归档");
  const base = baseline && ids.includes(baseline) ? baseline : ids[0];
  const baseRow = rows.find((a) => a.id === base)!;
  const overallKeys: string[] = Object.keys(baseRow.details.overall || {});
  const levelKeys: string[] = Object.keys(baseRow.details.levels || {}).flatMap((lv) =>
    Object.keys(baseRow.details.levels[lv] || {}).map((k) => `${lv}|${k}`));
  for (const a of rows) {
    for (const k of Object.keys(a.details.overall || {})) {
      if (!overallKeys.includes(k)) overallKeys.push(k);
    }
    for (const lv of Object.keys(a.details.levels || {})) {
      for (const k of Object.keys(a.details.levels[lv] || {})) {
        const pair = `${lv}|${k}`;
        if (!levelKeys.includes(pair)) levelKeys.push(pair);
      }
    }
  }
  const matrix = [...overallKeys, ...levelKeys].map((compound) => {
    const [scope, key] = compound.includes("|")
      ? (compound.split("|") as [string, string])
      : ["overall", compound];
    const lower = LOWER_IS_BETTER.has(key);
    const values: Record<string, number | null> = {};
    for (const a of rows) {
      const src = scope === "overall" ? a.details.overall : a.details.levels[scope];
      const v = src?.[key];
      if (v != null) values[a.id] = v;
    }
    const bv = values[base];
    const delta: Record<string, number | null> = {};
    const verdict: Record<string, string> = {};
    for (const a of rows) {
      if (a.id === base) continue;
      const v = values[a.id];
      if (bv == null) { delta[a.id] = null; verdict[a.id] = "新增"; continue; }
      if (v == null) { delta[a.id] = null; verdict[a.id] = "缺失"; continue; }
      const d = Math.round((v - bv) * 1e6) / 1e6;
      delta[a.id] = d;
      verdict[a.id] = d === 0 ? "持平" : (d < 0) === lower ? "改善" : "劣化";
    }
    return { key, scope, lower_is_better: lower, values, delta, verdict };
  });
  const kpi: PerfCompareResult["kpi"] = {};
  for (const a of rows) {
    if (a.id === base) continue;
    const vs = matrix.map((r) => r.verdict[a.id]);
    kpi[a.id] = {
      改善: vs.filter((v) => v === "改善").length,
      劣化: vs.filter((v) => v === "劣化").length,
      持平: vs.filter((v) => v === "持平").length,
      新增: vs.filter((v) => v === "新增").length,
      缺失: vs.filter((v) => v === "缺失").length,
    };
  }
  return { baseline: base, archives: rows, rows: matrix, kpi };
}
