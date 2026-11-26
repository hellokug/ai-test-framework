/** 压测指标清单 + 低代码阈值规则行模型（PerfFormDrawer 阈值判定/压力 SLA
 * 指标下拉共享）。指标家族对齐后端两适配器 list_tasks（error_rate 仍产出，
 * 候选位换成 success_rate——2026-11-26 owner 要求展示口径只出成功率）；方向表
 * 对齐 perf_common.LOWER_IS_BETTER（成功率越高越好，不入此集）。 */

export interface PerfMetricOption {
  k: string;
  label: string;
}

/** 阈值判定/SLA 可选指标（datalist 建议 + 自由手填兜底） */
export const PERF_METRICS: PerfMetricOption[] = [
  { k: "ttft_ms", label: "TTFT avg（ms）" },
  { k: "ttft_p50_ms", label: "TTFT p50（ms）" },
  { k: "ttft_p90_ms", label: "TTFT p90（ms）" },
  { k: "ttft_p95_ms", label: "TTFT p95（ms）" },
  { k: "ttft_p99_ms", label: "TTFT p99（ms）" },
  { k: "ttft_max_ms", label: "TTFT max（ms）" },
  { k: "latency_avg_ms", label: "端到端 avg（ms）" },
  { k: "latency_p50_ms", label: "端到端 p50（ms）" },
  { k: "latency_p90_ms", label: "端到端 p90（ms）" },
  { k: "latency_p95_ms", label: "端到端 p95（ms）" },
  { k: "latency_p99_ms", label: "端到端 p99（ms）" },
  { k: "latency_max_ms", label: "端到端 max（ms）" },
  { k: "tpot_ms", label: "TPOT avg（ms）" },
  { k: "tpot_p50_ms", label: "TPOT p50（ms）" },
  { k: "tpot_p90_ms", label: "TPOT p90（ms）" },
  { k: "tpot_p95_ms", label: "TPOT p95（ms）" },
  { k: "tpot_p99_ms", label: "TPOT p99（ms）" },
  { k: "tpot_max_ms", label: "TPOT max（ms）" },
  { k: "itl_ms", label: "ITL avg（ms）" },
  { k: "itl_p50_ms", label: "ITL p50（ms）" },
  { k: "itl_p90_ms", label: "ITL p90（ms）" },
  { k: "itl_p95_ms", label: "ITL p95（ms）" },
  { k: "itl_p99_ms", label: "ITL p99（ms）" },
  { k: "itl_max_ms", label: "ITL max（ms）" },
  { k: "qps", label: "QPS（请求/秒）" },
  { k: "output_tps", label: "输出吞吐（token/秒）" },
  { k: "avg_input_tokens", label: "平均输入 tokens" },
  { k: "avg_output_tokens", label: "平均输出 tokens" },
  { k: "success_rate", label: "成功率（0~1）" },
  { k: "cache_hit_rate", label: "缓存命中率（0~1）" },
];

/** 低代码阈值规则行（tools.metric_thresholds 列表形状的前端行模型）：
 * join = 本行与下一行的连接符（编译时末行不写）；not 即「!」取反该行条件；
 * value 是输入框字符串，collectSpec 时转数字 */
export interface PerfThresholdRuleRow {
  metric: string;
  op: ">=" | "<";
  value: string;
  not: boolean;
  join: "and" | "or";
}

export const emptyRuleRow = (): PerfThresholdRuleRow => ({
  metric: "",
  op: "<",
  value: "",
  not: false,
  join: "and",
});

/** 行间连接符下拉选项（阈值/SLA 规则行共用；值与后端 RULE_JOINS 词汇一致） */
export const JOIN_OPTS = [
  { value: "and", label: "AND" },
  { value: "or", label: "OR" },
];

/** 后端 perf_common.LOWER_IS_BETTER 的前端副本——旧 dict 数值阈值回填时推断
 * op 用（越低越好 → <，其余 ≥）。两端漂移会把旧任务回填方向反：改任一侧
 * 搜另一侧同步（rg "LOWER_IS_BETTER" aite/ web-ui/vue-app/src） */
export const LOWER_IS_BETTER = new Set<string>([
  "ttft_ms",
  "latency_avg_ms",
  "itl_ms",
  "tpot_ms",
  ...["ttft", "latency", "tpot", "itl"].flatMap((b) =>
    ["p50", "p90", "p95", "p99", "max"].map((t) => `${b}_${t}_ms`),
  ),
  "error_rate",
]);

/** SLA 熔断规则行（ramp.sla / rate.sla 列表形状的行模型，与阈值判定行同构但
 * 无 not：join = 本行与下一行的连接符（缺省 and），行间 and/or 左结合——
 * 组合规才继续升档） */
export interface PerfSlaRow {
  metric: string;
  op: ">=" | "<";
  value: string;
  join: "and" | "or";
}

export const emptySlaRow = (): PerfSlaRow => ({
  metric: "",
  op: "<",
  value: "",
  join: "and",
});
