<script setup lang="ts">
/** 性能任务详情（对齐 v1 showPerfTask）：运行态 4 迷你卡（已运行/时长口径/SLA 判据/
 * 梯度）+ 标签页布局——结果统计（统计矩阵 + 档级明细 + SLA 爬坡结论 + 阈值判定）、
 * 详情（指标图单列全宽逐行下排 timeseries.combined）、请求留痕（每请求打码留痕
 * 查询，RequestTracePanel 自包含取数不进轮询）、日志（work_dir 全产物 scope=all
 * + 关键行抽取，仅激活时拉取并按 run 缓存）、执行记录（任务定义快照 + 全部轮次明细，
 * 点行切轮——selRunId 覆盖默认取最新）。运行中 5s 自轮询只打当前 tab。统计矩阵合并
 * 原「整体统计条」（端到端时延 + 吞吐与负载）与「overall 精简表」（值/阈值/结果）：
 * 一列一指标、行固定 值/阈值/结果，列默认全显、右上 ⚙ 显隐（tableCols 持久化）；
 * 详情图首位为并发梯度阶梯。 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { mockPerfRun, mockPerfTask, mockPerfTimeseries } from "../data/mock";
import { toast } from "../stores/toast";
import { tableCols, type ColDef } from "../stores/tableCols";
import { useColModel } from "../composables/useColModel";
import type { HistoryRound, PerfLoadInfo, PerfTimeseries, RunLogs, RunRecord, RunSummary, Task } from "../types";
import { baseAxis, baseTooltip, clockAxis, getChartTheme, type ChartTheme } from "../utils/chart";
import { fmtNum, roundDur, shortTime } from "../utils/format";
import { codeLegend, codeValue, failDetailRows, normCodeKey, respCodeKeys } from "../utils/respCodes";
import StatusLamp from "../components/StatusLamp.vue";
import EChart from "../components/EChart.vue";
import PerfFormDrawer from "../components/PerfFormDrawer.vue";
import PerfArchiveDrawer from "../components/PerfArchiveDrawer.vue";
import DetailTabs from "../components/DetailTabs.vue";
import RunLogsPanel from "../components/RunLogsPanel.vue";
import RequestTracePanel from "../components/RequestTracePanel.vue";
import ColSettings from "../components/ColSettings.vue";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
import EmptyState from "../components/EmptyState.vue";

type TabKey = "stats" | "detail" | "trace" | "logs" | "record";
const TABS: { key: TabKey; label: string }[] = [
  { key: "stats", label: "结果统计" },
  { key: "detail", label: "详情" },
  { key: "trace", label: "请求留痕" },
  { key: "logs", label: "日志" },
  { key: "record", label: "执行记录" },
];

const route = useRoute();
const router = useRouter();
const taskId = computed(() => String(route.params.id || ""));

const task = ref<Task | null>(null);
const run = ref<RunRecord | null>(null);
const ts = ref<PerfTimeseries | null>(null);
const runLogs = ref<RunLogs | null>(null);
const activeTab = ref<TabKey>("stats");
/** 执行记录点行切轮：null = 跟随最新一轮（result.run_id / history 末位） */
const selRunId = ref<number | null>(null);
/** 日志按 run 缓存：切 tab/来回切轮免重拉，5s 轮询 force=true 穿透且只打日志 tab */
const logsCache = new Map<number | string, RunLogs | null>();
const loading = ref(true);
const loadError = ref("");
const drawer = ref<{ mode: "edit" | "copy" } | null>(null);
/** 版本归档抽屉：当前轮次 runId + spec.version 预填（来源锁死） */
const archiveOpen = ref(false);

/** 各 tab 说明文案（DetailTabs 尾部 hint） */
const tabHint = computed(
  () =>
    ({
      stats: "统计矩阵（一列一指标 · ⚙ 列显隐） + 档级明细（逐档阈值/达标） + SLA 爬坡结论 + 阈值判定",
      detail: "指标时序图单列全宽逐行下排（timeseries.combined）",
      trace: "每请求留痕（message 打码 *** · 结构保留）：request_id / resp_id 定位，档位与失败筛选",
      logs: "work_dir 全产物：执行日志（关键行）· 运行状态（报告路径在日志首行）",
      record: "任务定义快照 + 全部轮次明细（点行切轮）",
    })[activeTab.value],
);

const MODE_LABEL: Record<string, string> = { baseline: "基准", ramp: "并发爬坡", probe: "SLA 摸高", soak: "长稳" };
const modeLabel = computed(() => {
  const p = (task.value?.spec?.perf || {}) as Record<string, unknown>;
  return MODE_LABEL[p.probe ? "probe" : p.ramp || (p.rate && typeof p.rate === "object") ? "ramp" : p.soak ? "soak" : "baseline"] || "—";
});
const running = computed(() => ["running", "stopping", "pending"].includes(task.value?.status || ""));
const runId = computed(() => {
  if (selRunId.value != null) return selRunId.value;
  return (
    task.value?.result?.run_id ||
    (task.value?.history || []).filter((h) => h.run_id).at(-1)?.run_id ||
    null
  );
});
const rounds = computed(() => task.value?.history || []);
// 运行中 /runs/{id} 的 summaries 恒为 []（终态才入库），空数组是 truthy 会
// 短路掉 timeseries 的 partial 行（含 count 加权 overall——运行中实时分位数据源）
const summaries = computed<RunSummary[]>(() =>
  (run.value?.summaries?.length ? run.value.summaries : ts.value?.summaries) || []);
const overall = computed(() => summaries.value.find((s) => !s.dataset) || null);
const byMetric = (k: string) => summaries.value.find((s) => !s.dataset && s.metric === k);
const stopInfo = computed(() => run.value?.details?.perf ? (run.value.details.perf as Record<string, unknown>)._stop : ts.value?.stop);
const slaInfo = computed(() =>
  run.value?.details?.perf ? (run.value.details.perf as Record<string, unknown>).sla : ts.value?.sla,
);
/** 实际负载档案（collect 落 run.details.perf.load / timeseries.load）：档位标签与
 * 最大并发取自实际产出（档位目录名 parallel_N），配置被静默忽略/截断时如实反映
 * 实际执行的负载形状 */
const runLoad = computed((): PerfLoadInfo | null => {
  const fromRun = (run.value?.details?.perf as Record<string, unknown> | undefined)?.load;
  const direct = (fromRun as PerfLoadInfo | undefined) ?? ts.value?.load;
  if (direct) return direct;
  // 老运行兜底（collect 旧版产出无 load）：从时序 series 档位推导实际执行的负载形状
  const series = ts.value?.series || [];
  if (!series.length) return null;
  const users = series.map((s) => s.users ?? -1);
  const maxUsers = Math.max(...users);
  const levels = [...series]
    .sort((a, b) => (a.users ?? 0) - (b.users ?? 0))
    .map((s) => s.label || "—");
  return { axis: maxUsers >= 0 ? "parallel" : "rate", levels,
           max_concurrency: maxUsers >= 0 ? maxUsers : null };
});
/** 低代码阈值规则组整组结论（result.perf.threshold_verdict，collect 收口判定：
 * and/or/! 组合，缺指标 = unset 宁缺毋错）；spec 规则文本旁证配置原样 */
const thresholdVerdict = computed(() =>
  run.value?.details?.perf
    ? ((run.value.details.perf as Record<string, unknown>).threshold_verdict as
        | { verdict: "pass" | "fail" | "unset"; rules?: Array<{ metric: string; op: string; value: number; observed: number | null; cond: boolean | null; not?: boolean }> }
        | undefined)
    : undefined,
);
const thresholdRulesText = computed(() => {
  const mt = task.value?.spec?.tools?.metric_thresholds;
  if (!Array.isArray(mt)) return "";
  return mt
    .map((r, i) => `${i > 0 ? (mt[i - 1].join === "or" ? " OR " : " AND ") : ""}${r.not ? "!" : ""}${r.metric} ${r.op} ${r.value}`)
    .join("");
});
const runError = computed(() => task.value?.error || (run.value?.status === "error" ? run.value.error : "") || "");

/** 当前 ts 归属的 run 键：保留旧图仅限同一 run（切轮换 run 必须清图防串图）；
 * 同 run 轮询瞬断（运行中读库撞写锁 404/5xx）不清图，下一轮 5s 轮询自动恢复 */
const tsRunKey = ref<string>("");

async function fetchDetail(): Promise<void> {
  await ensureLive();
  loading.value = !task.value;
  loadError.value = "";
  try {
    let t: Task | null;
    if (live.value) {
      try {
        t = await P.getTask(taskId.value);
      } catch (err) {
        if (/^404/.test((err as Error).message)) {
          toast(`任务 ${taskId.value} 不存在（可能已被删除），已回到任务列表`, true);
          void router.push("/perf/runs");
          return;
        }
        throw err;
      }
    } else {
      t = mockPerfTask(taskId.value) ?? null;
      if (!t) {
        toast("任务不在 mock 演示集，已回到任务列表", true);
        void router.push("/perf/runs");
        return;
      }
    }
    task.value = t;
    if (runId.value != null) {
      if (live.value) {
        const [r, tsv] = await Promise.all([
          P.getRun(runId.value).catch(() => null),
          P.getRunTimeseries(runId.value).catch(() => null),
        ]);
        run.value = r;
        const ridKey = String(runId.value);
        if (tsRunKey.value !== ridKey || tsv) ts.value = tsv;
        tsRunKey.value = ridKey;
        await loadTabData(true); // 轮询/切轮后强制最新（带 run_id 缓存穿透）
      } else {
        run.value = mockPerfRun(runId.value);
        ts.value = mockPerfTimeseries(runId.value);
        runLogs.value = null;
      }
    } else {
      run.value = null;
      ts.value = null;
      runLogs.value = null;
    }
  } catch (err) {
    loadError.value = (err as Error).message;
  } finally {
    loading.value = false;
  }
}

/** 按当前激活 tab 拉数据：日志只在「日志」tab 激活时请求——运行中 5s 轮询不背全量 */
async function loadTabData(force: boolean): Promise<void> {
  if (activeTab.value !== "logs") return;
  const rid = runId.value;
  if (rid == null) {
    runLogs.value = null;
    return;
  }
  const hit = logsCache.get(rid);
  if (!force && hit !== undefined) {
    runLogs.value = hit;
    return;
  }
  if (!live.value) {
    runLogs.value = null;
    return;
  }
  // RISK: 404（旧 run 无 work_dir / 旧后端无 logs 路由）静默降级 null；scope=all
  // 全产物单文件尾部 ≤200KB×文件数——靠「仅日志 tab 激活才拉」控量
  const data = await P.getRunLogs(rid, true).catch(() => null);
  // null（运行中起跑前段 404 / 瞬断）不缓存——5s 轮询下一轮重试，别把
  // 「暂时没有」永久缓存成「没有」
  if (data) logsCache.set(rid, data);
  runLogs.value = data;
}

/** 执行记录点行切轮：selRunId 覆盖 runId 计算值后整页重取 */
function selectRound(r: HistoryRound): void {
  if (!r.run_id) {
    toast("该轮无 run 记录（fail-fast），无运行数据可看", true);
    return;
  }
  selRunId.value = r.run_id;
  void fetchDetail();
}

/** 轮次明细表状态标记（succeeded/failed 其余按进行中处理） */
function roundMark(r: HistoryRound): string {
  return r.status === "succeeded" ? "✓ " : r.status === "failed" ? "✕ " : "… ";
}

/** 轮次明细表错误列截断（完整内容走 title 悬浮） */
const shortErr = (e?: string): string => (!e ? "—" : e.length > 60 ? `${e.slice(0, 60)}…` : e);

async function stopTask(mode: "graceful" | "force"): Promise<void> {
  const what =
    mode === "force"
      ? "强制停止？（在途请求直接取消，未返回的请求不计入统计）"
      : "立即停止？（停止派发新请求，等待在途请求全部返回后收口）";
  if (!confirm(what)) return;
  try {
    await P.stopTask(taskId.value, mode);
    toast(mode === "force" ? "强制停止指令已下发" : "停止指令已下发");
    await fetchDetail();
  } catch (err) {
    toast(`停止失败：${(err as Error).message}`, true);
  }
}

let refreshTimer: ReturnType<typeof setTimeout> | null = null;
function scheduleRefresh(): void {
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = null;
  const st = task.value?.status;
  if (st !== "running" && st !== "stopping" && st !== "pending") return;
  refreshTimer = setTimeout(async () => {
    if (route.params.id !== taskId.value) return;
    await fetchDetail();
    scheduleRefresh();
  }, 5000);
}
watch(taskId, async () => {
  task.value = null;
  run.value = null;
  ts.value = null;
  tsRunKey.value = "";
  runLogs.value = null;
  selRunId.value = null;
  logsCache.clear();
  await fetchDetail();
  scheduleRefresh();
}, { immediate: true });
// 切 tab 触发对应数据懒拉（DetailTabs v-model 只改值；优先吃 run_id 缓存）
watch(activeTab, () => {
  if (live.value) void loadTabData(false);
});
watch(() => task.value?.status, () => scheduleRefresh());
onBeforeUnmount(() => {
  if (refreshTimer) clearTimeout(refreshTimer);
});

/* ---------------- 指标图区（绝对时间轴 + 八图：TTFT/RPS/端到端时延/吞吐/TPOT/ITL/缓存命中率/响应码） ---------------- */
type Pt = NonNullable<PerfTimeseries["combined"]>[number];
type ChartOption = Record<string, unknown>;

interface MetricDef {
  id: string;
  title: string;
  sub: (bucket: number) => string;
  avgKey?: string;
  p95Key?: string;
  p99Key?: string;
  maxKey?: string;
  colorIdx?: number;
  avgName?: string;
  pct?: boolean;
  /** 阶梯线（并发梯度图）：step="end" + 轻面积填充 */
  step?: boolean;
}

const CHART_DEFS: MetricDef[] = [
  { id: "users", title: "并发数（梯度变化）",
    sub: () => "桶内并发阶梯 · 并发爬坡（ramp）呈台阶、固定并发呈平线",
    avgKey: "users", step: true, colorIdx: 1, avgName: "并发" },
  { id: "ttft", title: "TTFT（ms）",
    sub: (b) => `${b}s 桶 · avg/p95/p99/max · 逐档对比见「结果统计」档级明细`,
    avgKey: "ttft_avg", p95Key: "ttft_p95", p99Key: "ttft_p99", maxKey: "ttft_max", colorIdx: 1 },
  { id: "rps", title: "RPS（请求/秒）",
    sub: (b) => `${b}s 桶 · 桶内完成请求数 / 桶时长`,
    avgKey: "rps", colorIdx: 2 },
  { id: "latency", title: "端到端时延（ms）",
    sub: (b) => `${b}s 桶 · avg/p95/p99/max`,
    avgKey: "latency_avg", p95Key: "latency_p95", p99Key: "latency_p99", maxKey: "latency_max", colorIdx: 4 },
  { id: "tok_s", title: "输出吞吐（tokens/s）",
    sub: (b) => `${b}s 桶 · completion_tokens 之和 / 桶时长`,
    avgKey: "tok_s", colorIdx: 5 },
  { id: "tpot", title: "TPOT（ms）",
    sub: () => "avg/p95/p99/max · <1ms 读缓冲批量到达（观测失真）时缺测",
    avgKey: "tpot_avg", p95Key: "tpot_p95", p99Key: "tpot_p99", maxKey: "tpot_max", colorIdx: 0 },
  { id: "itl", title: "ITL（ms）",
    sub: () => "avg/p95/p99/max · <1ms 读缓冲批量到达（观测失真）时缺测",
    avgKey: "itl_avg", p95Key: "itl_p95", p99Key: "itl_p99", maxKey: "itl_max", colorIdx: 3 },
  { id: "cache_hit", title: "缓存命中率（%）",
    sub: () => "桶内 cached / 总 prompt tokens（引擎 timeline 无缓存字段时缺测）",
    avgKey: "cache_hit", colorIdx: 2, avgName: "命中率", pct: true },
  { id: "resp", title: "响应码统计",
    sub: () => "桶内完成请求按响应码计数（引擎取不到码的失败计 0，归类见总览统计失败详情表）" },
];

const bucketSeconds = computed(() => ts.value?.bucket_seconds ?? 5);
const pts = computed(() => ts.value?.combined || []);

/** 折线图通用构造：avg 实线（+ p95 虚线可选）；点键取 _avg 后缀（live 产物）
 * → 短键（mock）兜底；全缺测返回 null → 卡片显示暂无数据 */
function lineOpt(def: MetricDef, t: ChartTheme): ChartOption | null {
  const data = pts.value;
  const avgKey = def.avgKey;
  if (!data.length || !avgKey) return null;
  const pick = (p: Pt, k: string): number | null =>
    (p[k] as number | null | undefined) ?? null;
  const avg = data.map((p) => pick(p, avgKey) ?? pick(p, def.id) ?? null);
  if (!avg.some((v) => v != null)) return null;
  const p95Key = def.p95Key;
  const p99Key = def.p99Key;
  const maxKey = def.maxKey;
  const color = t.palette[(def.colorIdx ?? 0) % t.palette.length];
  const series: ChartOption[] = [
    { name: def.avgName ?? "avg", type: "line", symbol: "none", connectNulls: true,
      ...(def.step ? { step: "end", areaStyle: { opacity: 0.1, color } } : {}),
      lineStyle: { width: 2, color }, data: avg },
  ];
  if (p95Key && data.some((p) => pick(p, p95Key) != null)) {
    series.push({ name: "p95", type: "line", symbol: "none", connectNulls: true,
      lineStyle: { width: 1.4, type: "dashed", color },
      data: data.map((p) => pick(p, p95Key)) });
  }
  if (p99Key && data.some((p) => pick(p, p99Key) != null)) {
    series.push({ name: "p99", type: "line", symbol: "none", connectNulls: true,
      lineStyle: { width: 1.1, type: "dashed", opacity: 0.8, color },
      data: data.map((p) => pick(p, p99Key)) });
  }
  if (maxKey && data.some((p) => pick(p, maxKey) != null)) {
    series.push({ name: "max", type: "line", symbol: "none", connectNulls: true,
      lineStyle: { width: 1, type: "dotted", opacity: 0.7, color },
      data: data.map((p) => pick(p, maxKey)) });
  }
  return {
    animation: false,
    grid: { left: 6, right: 12, top: 22, bottom: 4, containLabel: true },
    legend: { top: 0, right: 6, textStyle: { color: t.axis, fontSize: 11 } },
    tooltip: { trigger: "axis", ...baseTooltip(t) },
    xAxis: { type: "category", data: clockAxis(data), ...baseAxis(t),
      axisLabel: { color: t.axis } },
    yAxis: { type: "value", ...baseAxis(t),
      axisLabel: def.pct ? { color: t.axis, formatter: "{value}%" } : { color: t.axis } },
    series,
  };
}

/** 响应码堆叠柱图：点内 resp_codes（{码: 数}），数值码升序、无码失败 "0" 沉底
 * （旧产物 "error" 键读侧归一，utils/respCodes）；200 绿、无码失败橙红、其余
 * 错误码黄 */
function respOpt(t: ChartTheme): ChartOption | null {
  const data = pts.value;
  if (!data.length) return null;
  const keys = respCodeKeys(data);
  if (!keys.length) return null;
  const series: ChartOption[] = keys.map((c) => ({
    name: codeLegend(c),
    type: "bar",
    stack: "resp",
    barMaxWidth: 26,
    itemStyle: { color: c === "200" ? t.palette[2]
      : c === "0" ? t.palette[7] : t.palette[3] },
    data: data.map((p) => codeValue(p.resp_codes, c)),
  }));
  return {
    animation: false,
    grid: { left: 6, right: 12, top: 22, bottom: 4, containLabel: true },
    legend: { top: 0, right: 6, textStyle: { color: t.axis, fontSize: 11 } },
    tooltip: { trigger: "axis", ...baseTooltip(t) },
    xAxis: { type: "category", data: clockAxis(data), ...baseAxis(t),
      axisLabel: { color: t.axis } },
    yAxis: { type: "value", minInterval: 1, ...baseAxis(t),
      axisLabel: { color: t.axis } },
    series,
  };
}

const chartBundle = computed<Record<string, ChartOption | null>>(() => {
  if (!pts.value.length) return {};
  const t = getChartTheme();   // 主题桥接：此处引用即收集依赖，主题切换 → bundle 重建重绘
  const bundle: Record<string, ChartOption | null> = {};
  for (const def of CHART_DEFS) {
    bundle[def.id] = def.id === "resp" ? respOpt(t) : lineOpt(def, t);
  }
  return bundle;
});

const gradText = computed(() => {
  const p = (task.value?.spec?.perf || {}) as Record<string, unknown>;
  const carrier = (p.ramp || p.probe || (p.rate && typeof p.rate === "object" ? p.rate : {}) || {}) as Record<string, unknown>;
  if (carrier.from !== undefined) return `${carrier.from}→${carrier.to} 步 ${carrier.step}`;
  const par = (p.baseline as Record<string, unknown>)?.parallel ?? (p.soak as Record<string, unknown>)?.parallel;
  return par !== undefined ? `固定 ${par}` : "—";
});
/** SLA 规则列表 → 单行文本：行间按上一行 join 显示 OR/AND（旧运行无 join →
 * AND，与历史隐含 AND 口径一致），与阈值规则组文案同风格 */
function slaRulesText(rules: { metric: string; op: string; value: number; join?: string }[]): string {
  return rules
    .map((r, i) => `${i > 0 ? (rules[i - 1].join === "or" ? " OR " : " AND ") : ""}${r.metric}${r.op === ">=" ? "≥" : "＜"}${r.value}`)
    .join("");
}
const slaPairs = computed(() => {
  const p = (task.value?.spec?.perf || {}) as Record<string, unknown>;
  const sla =
    ((p.probe as Record<string, unknown>)?.sla as unknown) ||
    ((p.ramp as Record<string, unknown>)?.sla as unknown) ||
    (((p.rate && typeof p.rate === "object" ? p.rate : {}) as Record<string, unknown>).sla as unknown) ||
    {};
  // RISK: 双形状兼容靠 Array.isArray 判别——形状由后端 resolve_sla 归一化保证，混入半结构数据会渲染 [object Object]
  if (Array.isArray(sla)) {
    return sla.length ? slaRulesText(sla as { metric: string; op: string; value: number; join?: string }[]) : "无 SLA";
  }
  const e = Object.entries((sla || {}) as Record<string, unknown>)[0];
  return e ? `${e[0]} ≤ ${e[1]}` : "无 SLA";
});
/** 时长口径（运行态迷你卡 + 执行记录任务信息共用） */
const durText = computed(() => {
  const p = (task.value?.spec?.perf || {}) as Record<string, unknown>;
  if (p.duration != null) return `${String(p.duration)}s 预算`;
  if (p.level_duration != null) return `${String(p.level_duration)}s/档`;
  return "时长未设";
});
const slaInfoTyped = computed(() => (slaInfo.value ? (slaInfo.value as NonNullable<PerfTimeseries["sla"]>) : null));
const stopInfoTyped = computed(() => (stopInfo.value ? (stopInfo.value as NonNullable<PerfTimeseries["stop"]>) : null));
/** SLA 判据回显（新运行 = 规则列表 [{metric, op, value, join?}]；旧运行 = {指标: 阈值} dict） */
const slaCriteriaText = computed(() => {
  const m = slaInfoTyped.value?.metrics;
  if (!m) return "—";
  if (Array.isArray(m)) {
    return slaRulesText(m) || "—";
  }
  return Object.entries(m as Record<string, number>).map(([k, v]) => `${k}≤${v}`).join(" · ") || "—";
});

/* ---------------- 统计矩阵（结果统计 tab：一列一指标，右上 ⚙ 列显隐） ---------------- */

/** 合并统计矩阵 = 原「整体统计条」（端到端时延 + 吞吐与负载大数）∪「overall 精简表」：
 * 一列一指标，行固定 值/阈值/结果；列默认全显（当前全部指标都在），⚙ 弹层可隐藏
 * 不常用项（tableCols 持久化 localStorage，「恢复默认」复位）。列序按 吞吐负载 →
 * 时延族（avg/p95/p99/max，端到端另有 p50）→ 最大并发 分组；比率列（成功率/
 * 缓存命中率）展示口径为百分数；max_concurrency 不在 summaries（取
 * run.details.perf.load 实际产出，见 runLoad）。 */
const STATS_TABLE_ID = "perf-detail-stats";
const STAT_COLS: ColDef[] = [
  { key: "qps", label: "RPS（请求/s）", w: 116 },
  { key: "output_tps", label: "TPS（tokens/s）", w: 120 },
  { key: "avg_input_tokens", label: "平均输入长度", w: 108 },
  { key: "avg_output_tokens", label: "平均输出长度", w: 108 },
  { key: "success_rate", label: "成功率", w: 88 },
  { key: "cache_hit_rate", label: "缓存命中率", w: 108 },
  { key: "ttft_ms", label: "TTFT avg（ms）", w: 120 },
  { key: "ttft_p95_ms", label: "TTFT p95（ms）", w: 116 },
  { key: "ttft_p99_ms", label: "TTFT p99（ms）", w: 116 },
  { key: "ttft_max_ms", label: "TTFT max（ms）", w: 118 },
  { key: "tpot_ms", label: "TPOT avg（ms）", w: 116 },
  { key: "tpot_p99_ms", label: "TPOT p99（ms）", w: 112 },
  { key: "tpot_max_ms", label: "TPOT max（ms）", w: 114 },
  { key: "itl_ms", label: "ITL avg（ms）", w: 112 },
  { key: "itl_p99_ms", label: "ITL p99（ms）", w: 112 },
  { key: "itl_max_ms", label: "ITL max（ms）", w: 112 },
  { key: "latency_avg_ms", label: "端到端 avg（ms）", w: 124 },
  { key: "latency_p50_ms", label: "端到端 p50（ms）", w: 120 },
  { key: "latency_p95_ms", label: "端到端 p95（ms）", w: 120 },
  { key: "latency_p99_ms", label: "端到端 p99（ms）", w: 120 },
  { key: "latency_max_ms", label: "端到端 max（ms）", w: 120 },
  { key: "max_concurrency", label: "最大并发", w: 92 },
];
const { visibleCols, colW, startResize } = useColModel(STATS_TABLE_ID, STAT_COLS, "统计结果");
/** 表最小宽 = 角列 + 可见列宽和：table-layout:fixed 下列宽不被内容压缩，
 * 放不下时 .tbl-wrap 横向滚动（行标签列 sticky 左固定） */
const statMinWidth = computed(
  () => `${88 + visibleCols.value.reduce((s, c) => s + tableCols.widthOf(STATS_TABLE_ID, c.key), 0)}px`,
);
/** 成功率行取数：优先新 run 的 success_rate 行；老运行无该行时由 error_rate
 * 反推（成功率 = 1 − 错误率；error_rate 行带的阈值与判定原样继承——旧规则
 * 语义是错误率侧的，结论不换算）。展示口径为百分数（99.5%） */
function rateRow(): { value: number; threshold: number | null; passed: boolean | null } | null {
  const row = byMetric("success_rate");
  if (row) return { value: row.value ?? 0, threshold: row.threshold ?? null, passed: row.passed ?? null };
  const er = byMetric("error_rate");
  if (!er || er.value == null) return null;
  return {
    value: 1 - er.value,
    threshold: er.threshold != null ? 1 - er.threshold : null,
    passed: er.passed ?? null,
  };
}
/** 百分数格式（成功率列值/阈值行专用）：0.995 → 99.5% */
function fmtRatePct(v: number | null | undefined): string {
  return v == null ? "—" : `${(v * 100).toFixed(1)}%`;
}
/** 值行取数：max_concurrency 走 runLoad，成功率走 rateRow（百分数），其余取 overall 行 summaries */
function statCell(k: string): string | number {
  if (k === "max_concurrency") return runLoad.value?.max_concurrency ?? "—";
  if (k === "success_rate") return fmtRatePct(rateRow()?.value);
  if (k === "cache_hit_rate") return fmtRatePct(byMetric(k)?.value);
  return fmtNum(byMetric(k)?.value) ?? "—";
}
/** 阈值行取数：成功率列按百分数换算显示，其余列原样 */
function thresholdCell(k: string): string | number {
  if (k === "success_rate") {
    const t = rateRow()?.threshold;
    return t == null ? "—" : `${(t * 100).toFixed(1)}%`;
  }
  if (k === "cache_hit_rate") return fmtRatePct(byMetric(k)?.threshold);
  return byMetric(k)?.threshold ?? "—";
}
/** 结果行取数：成功率列走 rateRow（老运行继承 error_rate 行判定，不换算），
 * 其余列原样 */
function passedOf(k: string): boolean | null {
  if (k === "success_rate") return rateRow()?.passed ?? null;
  return byMetric(k)?.passed ?? null;
}

/* ---------------- 档级明细（原压测大屏档级表并入本页：逐档阈值/达标长表） ---------------- */

/** 逐档级行（summaries 中 dataset 非空的行，原序）：ramp/probe 多档任务的逐档
 * 阈值与判定；overall（dataset 空）行走上方统计矩阵。span = 该行档级格纵向合并数
 * （同档级连续行合并；档级不连续时各自成格，退化不遮挡数据） */
// RISK: rowspan 合并依赖同档级行在 summaries 里连续（两引擎均按档分组产出）；
// 若未来产物打破连续性，档级列退化为逐行重复格——多一格文本，不遮挡数据
const levelRows = computed(() => {
  const rows = summaries.value.filter((s) => !!s.dataset);
  const out: { s: RunSummary; span: number }[] = [];
  for (let i = 0; i < rows.length; i++) {
    const s = rows[i];
    if (!s) continue;
    const first = i === 0 || rows[i - 1]?.dataset !== s.dataset;
    let span = 0;
    if (first) {
      span = 1;
      while (rows[i + span]?.dataset === s.dataset) span += 1;
    }
    out.push({ s, span });
  }
  return out;
});

/* ---------------- 总览统计（详情 tab 曲线区顶部：请求计数 + 响应码分布 + 分位矩阵） ---------------- */

/** 请求计数：总数优先 overall.count（档级求和权威口径），运行中无 overall 行时
 * 由时序点 resp_codes 求和兜底；成功数优先逐点 resp_ok 聚合（两引擎时序点均
 * 产出），缺测由 成功率×总数 反推；失败数 = 总 − 成功 */
const reqTotals = computed(() => {
  let count = overall.value?.count ?? null;
  const rate = rateRow()?.value ?? null;
  if (count == null) {
    let sum = 0;
    for (const p of pts.value) {
      for (const n of Object.values(p.resp_codes || {})) sum += n ?? 0;
    }
    count = sum > 0 ? sum : null;
  }
  let ok: number | null = null;
  for (const p of pts.value) {
    if (p.resp_ok != null) ok = (ok ?? 0) + p.resp_ok;
  }
  // RISK: ok 缺测时由 成功率×总数 四舍五入反推，与真实成功数可能差 ±1；
  // running 中 overall 未产出时计数取时序点聚合，收口后与 summaries 一致
  if (ok == null && count != null && rate != null) ok = Math.round(count * rate);
  const fail = count != null && ok != null ? count - ok : null;
  return { count, ok, fail, rate };
});

/** 响应码分布聚合：combined 逐点 resp_codes 求和——"200" 记成功侧（两引擎
 * 成功请求统一记 200），其余码与无码失败（旧 "error"/新 "0"，键归一）记失败
 * 侧；时序点全无响应码（极旧产物）返回 null → 卡片对应区显示缺测 */
const codeStats = computed(() => {
  const ok: Record<string, number> = {};
  const bad: Record<string, number> = {};
  let seen = false;
  for (const p of pts.value) {
    for (const [c, n] of Object.entries(p.resp_codes || {})) {
      if (!n) continue;
      seen = true;
      const k = normCodeKey(c);
      const dst = k === "200" ? ok : bad;
      dst[k] = (dst[k] ?? 0) + n;
    }
  }
  return seen ? { ok, bad } : null;
});

/** 错误归类（err_types，根级）：无码失败（0 桶）按正则归类的分布，other =
 * 码未落库（evalscope 1.12.0 失败行不写码列）+ 未识别文本；缺键/空 → 不渲染 */
const errTypes = computed(() => ts.value?.err_types ?? null);

/** 失败详情表（错误码|条数|归类）：0 桶归类行 + HTTP 码行，utils/respCodes
 * 组装；旧产物无 err_types 时 0 桶无明细 → 表不渲染（chips 兜底） */
const failRows = computed(() =>
  failDetailRows(codeStats.value?.bad, errTypes.value));

/** 总览分位矩阵：指标族 × overall 行键（avg/p50/p90/p95/p99/max，两引擎同
 * 键名，缺档显示 —，取数与 STAT_COLS 同口径） */
const PCT_ROWS: { label: string; keys: string[] }[] = [
  { label: "TTFT（ms）", keys: ["ttft_ms", "ttft_p50_ms", "ttft_p90_ms", "ttft_p95_ms", "ttft_p99_ms", "ttft_max_ms"] },
  { label: "TPOT（ms）", keys: ["tpot_ms", "tpot_p50_ms", "tpot_p90_ms", "tpot_p95_ms", "tpot_p99_ms", "tpot_max_ms"] },
  { label: "ITL（ms）", keys: ["itl_ms", "itl_p50_ms", "itl_p90_ms", "itl_p95_ms", "itl_p99_ms", "itl_max_ms"] },
  { label: "端到端时延（ms）", keys: ["latency_avg_ms", "latency_p50_ms", "latency_p90_ms", "latency_p95_ms", "latency_p99_ms", "latency_max_ms"] },
];
const PCT_HEADS = ["avg", "p50", "p90", "p95", "p99", "max"];
</script>

<template>
  <div class="wrap">
    <template v-if="loading && !task">
      <PageHead title="加载中…" />
      <CardPanel><EmptyState>正在加载任务详情…</EmptyState>      </CardPanel>
    </template>
    <template v-else-if="loadError">
      <PageHead title="加载失败">
        <template #right><button class="btn" @click="router.push('/perf/runs')">← 任务列表</button></template>
      </PageHead>
      <CardPanel><EmptyState>{{ loadError }}</EmptyState>      </CardPanel>
    </template>
    <template v-else-if="task">
      <PageHead h1-class="dh">
        <template #title>{{ task.name || "(未命名)" }} <StatusLamp :status="task.status" /></template>
        <template #crumb>#{{ task.id.slice(0, 8) }} · engine={{ task.spec?.engine || "—" }} · {{ modeLabel }}
            · {{ task.spec?.target?.profile || task.spec?.target?.model || "—" }}
            <template v-if="runId"> · run #{{ String(runId).slice(0, 8) }}</template>
            <template v-if="ts?.partial"> · 运行中实时曲线</template>
            · {{ shortTime(task.started_at) || "未开始" }}
            <template v-if="rounds.length"> · 第 {{ (rounds.findIndex((r) => String(r.run_id) === String(runId)) + 1) || rounds.length }} / {{ rounds.length }} 轮</template></template>
        <template #right><template v-if="running">
            <button class="btn danger" @click="stopTask('graceful')">立即停止</button>
            <button class="btn danger" @click="stopTask('force')">强制停止</button>
          </template>
          <button v-if="runId && !running" class="btn" @click="archiveOpen = true">归档</button>
          <button v-if="!running" class="btn" @click="drawer = { mode: 'edit' }">编辑</button>
          <button class="btn" @click="drawer = { mode: 'copy' }">复制</button>
          <button class="btn" @click="fetchDetail">刷新</button>
          <button class="btn" @click="router.push('/perf/runs')">← 任务列表</button></template>
      </PageHead>

      <CardPanel v-if="runError" style="border-color: color-mix(in srgb, var(--bad) 40%, transparent)">
        <template #title><span style="color: var(--bad)">执行错误</span></template>
        <template #extra><span class="sub">run 级失败（任务层 succeeded 仅表示子进程跑完）</span></template>   <pre class="dump" style="margin: 12px">{{ runError }}</pre>
            </CardPanel>

      <CardPanel v-if="stopInfoTyped" style="border-color: color-mix(in srgb, var(--warn) 45%, transparent)">
        <template #title><span :style="{ color: 'var(--warn)' }">{{ stopInfoTyped.graceful ? "立即停止已收口" : "强制停止截断" }}</span></template>
        <template #extra><span class="sub">{{ stopInfoTyped.graceful ? "已停止派发新请求，在途请求全部返回后正常收口（计入统计）" : "在途请求已取消——未返回的请求不计入以下统计" }}</span></template>   <pre v-if="stopInfoTyped.reason" class="dump" style="margin: 12px">{{ stopInfoTyped.reason }}</pre>
            </CardPanel>

      <DetailTabs v-model="activeTab" :tabs="TABS" :hint="tabHint" />

      <template v-if="activeTab === 'stats'">
        <CardPanel v-if="running" title="执行状态">
          <template #extra><span class="sub">压测运行中——曲线随请求完成实时刷新（「详情」标签页）· 本卡 5s 轮询</span>
            <span class="tag mono">{{ task.spec?.engine }} · {{ modeLabel }}</span></template>     <div class="mini-stats">
            <div class="mstat"><b>{{ roundDur(task) ?? "—" }}</b><span>已运行</span></div>
            <div class="mstat"><b>{{ durText }}</b><span>时长口径</span></div>
            <div class="mstat ac"><b>{{ slaPairs }}</b><span>SLA 判据</span></div>
            <div class="mstat"><b>{{ gradText }}</b><span>并发 / QPS 梯度</span></div>
          </div>
                </CardPanel>

        <CardPanel title="统计结果">
          <template #extra><span class="sub">overall 行 · 总请求 {{ overall?.count ?? "—" }}<template v-if="runLoad"> · 实际档位 {{ runLoad.levels.join("→") }} · 最大并发 {{ runLoad.max_concurrency ?? "—" }}</template> · 一列一指标，右上 ⚙ 可隐藏不常用列（默认全展示）</span>
            <ColSettings /></template>     <div class="tbl-wrap">
            <table class="fixcols stat-matrix" :style="{ minWidth: statMinWidth }">
              <thead>
                <tr>
                  <th class="corner" :style="{ width: '88px' }"></th>
                  <th v-for="c in visibleCols" :key="c.key" class="rz" :style="{ width: colW(c.key) }">
                    {{ c.label }}
                    <span class="rz-handle" aria-hidden="true" @mousedown="startResize($event, c.key)"></span>
                  </th>
                </tr>
              </thead>
              <tbody>
 <EmptyState v-if="!overall" :colspan="visibleCols.length + 1">暂无 overall 指标摘要（运行中需至少一个已完成请求）</EmptyState>
                <template v-else>
                  <tr>
                    <td class="rowlab">值</td>
                    <td v-for="c in visibleCols" :key="c.key" class="num mono">{{ statCell(c.key) }}</td>
                  </tr>
                  <tr>
                    <td class="rowlab">阈值</td>
                    <td v-for="c in visibleCols" :key="c.key" class="num dim">{{ thresholdCell(c.key) }}</td>
                  </tr>
                  <tr>
                    <td class="rowlab">结果</td>
                    <td v-for="c in visibleCols" :key="c.key">
                      <span v-if="passedOf(c.key) == null" class="faint">—</span>
                      <span v-else class="lamp" :class="passedOf(c.key) ? 'ok' : 'bad'"><i></i>{{ passedOf(c.key) ? "达标" : "未达标" }}</span>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
                </CardPanel>

        <CardPanel v-if="levelRows.length" title="档级明细">
          <template #extra><span class="sub">逐档指标阈值与达标（原压测大屏档级表并入；overall 汇总看上方统计矩阵）</span></template>     <table>
            <thead>
              <tr><th>档级</th><th>指标</th><th class="r">值</th><th class="r">阈值</th><th class="r">N</th><th>结果</th></tr>
            </thead>
            <tbody>
              <tr v-for="(r, i) in levelRows" :key="i">
                <td v-if="r.span" class="mono" :rowspan="r.span">{{ r.s.dataset }}</td>
                <td class="mono dim">{{ r.s.metric }}</td>
                <td class="num mono r">{{ fmtNum(r.s.value) ?? "—" }}</td>
                <td class="num r dim">{{ r.s.threshold ?? "—" }}</td>
                <td class="num r">{{ r.s.count ?? "—" }}</td>
                <td>
                  <span v-if="r.s.passed == null" class="faint">—</span>
                  <span v-else class="lamp" :class="r.s.passed ? 'ok' : 'bad'"><i></i>{{ r.s.passed ? "达标" : "未达标" }}</span>
                </td>
              </tr>
            </tbody>
          </table>
                </CardPanel>

        <CardPanel v-if="slaInfoTyped" title="SLA 爬坡结论">
          <template #extra><span class="sub">{{ slaInfoTyped.verdict === "violated" ? "已违反：首次违反档起熔断" : "全部档位合规" }}</span>
            <span class="tag mono">{{ slaCriteriaText }}</span></template>     <div class="mini-stats">
            <div class="mstat ac"><b>{{ slaInfoTyped.max_compliant ?? "—" }}{{ slaInfoTyped.axis === "rate" ? " req/s" : " 并发" }}</b><span>最大合规{{ slaInfoTyped.axis === "rate" ? "QPS" : "并发" }}</span></div>
            <div v-if="slaInfoTyped.violated_label" class="mstat bad"><b>{{ slaInfoTyped.violated_label }}</b><span>违反档（{{ slaInfoTyped.violated_metric }}）</span></div>
            <div class="mstat"><b>{{ (slaInfoTyped.levels_run || []).length }}/{{ (slaInfoTyped.values || []).length || "?" }}</b><span>已执行档位</span></div>
            <div class="mstat"><b>{{ (slaInfoTyped.values || []).join("→") || "—" }}</b><span>计划梯度</span></div>
          </div>
                </CardPanel>

        <CardPanel v-if="thresholdVerdict" title="阈值判定">
          <template #extra><span class="sub">{{ thresholdVerdict.verdict === "pass" ? "规则组满足（and / or / ! 组合判定，仅记录不熔断）" : thresholdVerdict.verdict === "fail" ? "规则组不通过" : "指标缺失，整组未判定" }}</span>
            <span class="tag mono">{{ thresholdRulesText || "—" }}</span></template>     <div v-if="(thresholdVerdict.rules || []).length" class="mini-stats" style="grid-template-columns: repeat(auto-fit, minmax(170px, 1fr))">
            <div v-for="(r, i) in thresholdVerdict.rules" :key="i" class="mstat" :class="r.cond == null ? '' : r.cond ? 'ac' : 'bad'">
              <b>{{ r.observed ?? "—" }}</b><span>{{ r.not ? "!" : "" }}{{ r.metric }} {{ r.op }} {{ r.value }}</span>
            </div>
          </div>
                </CardPanel>

      </template>

      <template v-else-if="activeTab === 'detail'">
        <template v-if="pts.length">
          <CardPanel style="margin-bottom: 14px" title="总览统计">
            <template #extra><span class="sub">全场汇总：请求计数 / 响应码分布 / 时延族分位（逐桶走势看下方曲线，逐档阈值/达标见「结果统计」档级明细）</span></template>       <div class="mini-stats">
              <div class="mstat"><b>{{ reqTotals.rate == null ? "—" : fmtRatePct(reqTotals.rate) }}</b><span>成功率</span></div>
              <div class="mstat"><b>{{ reqTotals.count ?? "—" }}</b><span>请求数量</span></div>
              <div class="mstat ac"><b>{{ reqTotals.ok ?? "—" }}</b><span>成功数量</span></div>
              <div class="mstat" :class="(reqTotals.fail ?? 0) > 0 ? 'bad' : 'ac'"><b>{{ reqTotals.fail ?? "—" }}</b><span>失败数量</span>
              </div>
            </div>
            <div class="ov-codes">
              <span class="ov-lab">成功码</span>
              <template v-if="codeStats && Object.keys(codeStats.ok).length">
                <span v-for="(n, c) in codeStats.ok" :key="`ok-${c}`" class="ov-chip ok mono">{{ c }} × {{ n }}</span>
              </template>
              <span v-else class="faint">—</span>
              <span class="ov-lab">失败码</span>
              <template v-if="codeStats && Object.keys(codeStats.bad).length">
                <span v-for="(n, c) in codeStats.bad" :key="`bad-${c}`" class="ov-chip bad mono">{{ normCodeKey(c) }} × {{ n }}</span>
              </template>
              <span v-else class="faint">无失败请求</span>
              <template v-if="errTypes && Object.keys(errTypes).length">
                <span class="ov-lab">错误归类</span>
                <span v-for="(n, k) in errTypes" :key="`et-${k}`" class="ov-chip bad mono" :title="`无码失败归类：${k}`">0 · {{ k }} × {{ n }}</span>
              </template>
            </div>
            <template v-if="failRows.length">
              <span class="ov-lab" style="display: block; margin: 2px 2px 6px">失败详情</span>
              <div class="tbl-wrap">
                <table class="ov-matrix">
                  <thead>
                    <tr>
                      <th>错误码</th>
                      <th>条数</th>
                      <th>归类</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="r in failRows" :key="`${r.code}-${r.kind}`">
                      <td class="mono">{{ r.code }}</td>
                      <td class="num mono">{{ r.count }}</td>
                      <td class="mono">{{ r.kind }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </template>
            <div class="tbl-wrap">
              <table class="ov-matrix">
                <thead>
                  <tr>
                    <th>指标</th>
                    <th v-for="th in PCT_HEADS" :key="th">{{ th }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in PCT_ROWS" :key="row.label">
                    <td class="rowlab">{{ row.label }}</td>
                    <td v-for="k in row.keys" :key="k" class="num mono">{{ fmtNum(byMetric(k)?.value) ?? "—" }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
                    </CardPanel>
          <CardPanel v-for="def in CHART_DEFS" :key="def.id" style="margin-bottom: 14px">
            <template #title>{{ def.title }}</template>
            <template #extra><span class="sub">{{ def.sub(bucketSeconds) }}</span></template>       <div style="padding: 10px 12px">
              <EChart v-if="chartBundle[def.id]" :option="chartBundle[def.id]!" height="220px" />
              <EmptyState v-else>暂无数据（引擎未产出该指标）</EmptyState>
            </div>
                    </CardPanel>
        </template>
        <CardPanel v-else>
          <EmptyState>{{ running ? "压测运行中——已完成请求的曲线实时生成中（首个请求完成后出图）" : "暂无时序产物（旧版运行或引擎未落 timeseries.json）" }}</EmptyState>
                </CardPanel>
      </template>

      <template v-else-if="activeTab === 'trace'">
        <RequestTracePanel :run-id="runId" :live="!!live" />
      </template>

      <template v-else-if="activeTab === 'logs'">
        <CardPanel title="执行日志与产物">
          <template #extra><span class="sub">work_dir 一层全产物（单文件超 200KB 留尾部并标注）· 运行中随页面 5s 刷新</span></template>     <RunLogsPanel :logs="runLogs" :keylines="true" />
                </CardPanel>
      </template>

      <template v-else-if="activeTab === 'record'">
        <CardPanel title="任务信息">
          <template #extra><span class="sub">任务定义快照（spec）与元数据</span></template>     <table class="kv-t">
            <tbody>
              <tr><th>任务 ID</th><td class="mono">#{{ task.id }}</td></tr>
              <tr><th>创建时间</th><td class="mono">{{ task.created_at || "—" }}</td></tr>
              <tr><th>引擎</th><td class="mono">{{ task.spec?.engine || "—" }}</td></tr>
              <tr><th>模式</th><td>{{ modeLabel }}</td></tr>
              <tr><th>目标</th><td class="mono">{{ task.spec?.target?.profile || task.spec?.target?.model || "—" }}</td></tr>
              <tr v-if="task.spec?.version"><th>被测版本</th><td>{{ task.spec.version }}</td></tr>
              <tr><th>时长口径</th><td class="mono">{{ durText }}</td></tr>
              <tr><th>SLA 判据</th><td class="mono">{{ slaPairs }}</td></tr>
              <tr><th>梯度</th><td class="mono">{{ gradText }}</td></tr>
              <tr v-if="thresholdRulesText"><th>阈值规则</th><td class="mono">{{ thresholdRulesText }}</td></tr>
              <tr v-if="task.retry_of"><th>重试来源</th><td class="mono">#{{ task.retry_of }}</td></tr>
            </tbody>
          </table>
                </CardPanel>

        <CardPanel title="轮次明细">
          <template #extra><span class="sub">全部执行轮次 · 点击行切换到该轮的统计数据与图表</span></template>     <table>
            <thead>
              <tr>
                <th>#</th><th>触发</th><th>状态</th><th>开始</th><th>耗时</th>
                <th class="r">得分</th><th>run</th><th>错误</th>
              </tr>
            </thead>
            <tbody>
 <EmptyState v-if="!rounds.length" colspan="8">尚无执行轮次（任务还没跑过）</EmptyState>
              <tr
                v-for="(r, i) in rounds"
                :key="i"
                class="rnd-row"
                :class="{ cur: String(r.run_id ?? '') === String(runId ?? '') }"
                @click="selectRound(r)"
              >
                <td class="mono">{{ i + 1 }}</td>
                <td>{{ r.trigger || "—" }}</td>
                <td>{{ roundMark(r) }}{{ r.status || "—" }}</td>
                <td class="mono">{{ shortTime(r.started_at) || "—" }}</td>
                <td class="mono">{{ roundDur(r) ?? "—" }}</td>
                <td class="num mono r">{{ r.pass_rate != null ? `${(r.pass_rate * 100).toFixed(1)}%` : "—" }}</td>
                <td class="mono">{{ r.run_id ?? "—" }}</td>
                <td class="err-cell" :title="r.error || ''">{{ shortErr(r.error) }}</td>
              </tr>
            </tbody>
          </table>
                </CardPanel>
      </template>
    </template>
  </div>
  <PerfFormDrawer v-if="drawer && task" :mode="drawer.mode" :task="task" @close="drawer = null" @saved="fetchDetail" />
  <PerfArchiveDrawer v-if="archiveOpen && task" :prefill="{ run_id: runId, task_id: task.id, task_name: task.name, version: task.spec?.version || null }" @close="archiveOpen = false" @saved="fetchDetail" />
</template>

<style scoped>
.rnd-wrap { display: flex; align-items: center; gap: 6px; margin-right: 4px; }
.rnd-lab { font-size: 12.5px; color: var(--tx2); white-space: nowrap; }
.kv-t th { text-align: left; color: var(--tx2); font-weight: 500; width: 130px; white-space: nowrap; }
.rnd-row { cursor: pointer; }
.rnd-row:hover td { background: color-mix(in srgb, var(--ac) 6%, transparent); }
.rnd-row.cur td { background: color-mix(in srgb, var(--ac) 10%, transparent); }
.err-cell { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--bad); }
/* 统计矩阵：fixed 布局列宽不被内容压缩（minWidth 兜底 → .tbl-wrap 横向滚动）；
 * 角列/行标签列 sticky 左固定，横滚时「值/阈值/结果」行头始终可见 */
.stat-matrix { table-layout: fixed; }
.stat-matrix th.corner { position: sticky; left: 0; z-index: 2; border-right: 1px solid var(--line); }
.stat-matrix td.rowlab {
  position: sticky; left: 0; z-index: 1; background: var(--panel);
  border-right: 1px solid var(--line); font-weight: 600; color: var(--tx2); white-space: nowrap;
}
/* 总览统计卡（详情 tab 顶部）：响应码 chips + 分位矩阵（复用全局 .mini-stats 大数条） */
.ov-codes { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 10px 2px 12px; }
.ov-lab { font-size: 12px; color: var(--tx2); }
.ov-chip { padding: 2px 10px; border-radius: 10px; font-size: 12px; border: 1px solid var(--line); }
.ov-chip.ok { color: var(--ac); border-color: color-mix(in srgb, var(--ac) 45%, transparent); background: color-mix(in srgb, var(--ac) 8%, transparent); }
.ov-chip.bad { color: var(--bad); border-color: color-mix(in srgb, var(--bad) 45%, transparent); background: color-mix(in srgb, var(--bad) 8%, transparent); }
.ov-matrix th { text-align: left; color: var(--tx2); font-weight: 500; white-space: nowrap; }
.ov-matrix td.rowlab { font-weight: 600; color: var(--tx2); white-space: nowrap; }
</style>
