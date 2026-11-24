<script setup lang="ts">
/** 性能任务详情（对齐 v1 showPerfTask）：运行态 4 迷你卡（已运行/时长口径/SLA 判据/
 * 梯度）+ 终态整体统计条（仅端到端时延 overall 行）+ 停止截断与 SLA 爬坡结论卡 +
 * 指标图单列全宽逐行下排（timeseries.combined）+ 统计/日志双标签页（统计=overall
 * 精简表+报告产物；日志=关键行抽取+全文折叠）。运行中 5s 自轮询。 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { mockPerfRun, mockPerfTask, mockPerfTimeseries } from "../data/mock";
import { toast } from "../stores/toast";
import type { PerfTimeseries, RunLogs, RunRecord, RunSummary, Task } from "../types";
import { baseAxis, baseTooltip, clockAxis, getChartTheme, type ChartTheme } from "../utils/chart";
import { roundDur, shortTime } from "../utils/format";
import StatusLamp from "../components/StatusLamp.vue";
import EChart from "../components/EChart.vue";
import PerfFormDrawer from "../components/PerfFormDrawer.vue";

const route = useRoute();
const router = useRouter();
const taskId = computed(() => String(route.params.id || ""));

const task = ref<Task | null>(null);
const run = ref<RunRecord | null>(null);
const ts = ref<PerfTimeseries | null>(null);
const runLogs = ref<RunLogs | null>(null);
const activeTab = ref<"stats" | "logs">("stats");
const loading = ref(true);
const loadError = ref("");
const drawer = ref<{} | null>(null);

const MODE_LABEL: Record<string, string> = { baseline: "基准", ramp: "并发爬坡", probe: "SLA 摸高", soak: "长稳" };
const modeLabel = computed(() => {
  const p = (task.value?.spec?.perf || {}) as Record<string, unknown>;
  return MODE_LABEL[p.probe ? "probe" : p.ramp || (p.rate && typeof p.rate === "object") ? "ramp" : p.soak ? "soak" : "baseline"] || "—";
});
const running = computed(() => ["running", "stopping", "pending"].includes(task.value?.status || ""));
const runId = computed(
  () =>
    task.value?.result?.run_id ||
    (task.value?.history || []).filter((h) => h.run_id).at(-1)?.run_id ||
    null,
);
const summaries = computed<RunSummary[]>(() => run.value?.summaries || ts.value?.summaries || []);
const overall = computed(() => summaries.value.find((s) => !s.dataset) || null);
const byMetric = (k: string) => summaries.value.find((s) => !s.dataset && s.metric === k);
const stopInfo = computed(() => run.value?.details?.perf ? (run.value.details.perf as Record<string, unknown>)._stop : ts.value?.stop);
const slaInfo = computed(() =>
  run.value?.details?.perf ? (run.value.details.perf as Record<string, unknown>).sla : ts.value?.sla,
);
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
const reports = computed(() => run.value?.details?.reports || {});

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
        const [r, tsv, lg] = await Promise.all([
          P.getRun(runId.value).catch(() => null),
          P.getRunTimeseries(runId.value).catch(() => null),
          // RISK: 404（旧 run 无 work_dir / 旧后端无 logs 路由）静默降级 null——日志 tab 显示「无日志存档」而非报错
          P.getRunLogs(runId.value).catch(() => null),
        ]);
        run.value = r;
        ts.value = tsv;
        runLogs.value = lg;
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
  await fetchDetail();
  scheduleRefresh();
}, { immediate: true });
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
  colorIdx?: number;
  avgName?: string;
  pct?: boolean;
}

const CHART_DEFS: MetricDef[] = [
  { id: "ttft", title: "TTFT（ms）",
    sub: (b) => `${b}s 桶 · avg/p95 · 完整档级对比进「压测大屏」`,
    avgKey: "ttft_avg", p95Key: "ttft_p95", colorIdx: 1 },
  { id: "rps", title: "RPS（请求/秒）",
    sub: (b) => `${b}s 桶 · 桶内完成请求数 / 桶时长`,
    avgKey: "rps", colorIdx: 2 },
  { id: "latency", title: "端到端时延（ms）",
    sub: (b) => `${b}s 桶 · avg/p95`,
    avgKey: "latency_avg", p95Key: "latency_p95", colorIdx: 4 },
  { id: "tok_s", title: "输出吞吐（tokens/s）",
    sub: (b) => `${b}s 桶 · completion_tokens 之和 / 桶时长`,
    avgKey: "tok_s", colorIdx: 5 },
  { id: "tpot", title: "TPOT（ms）",
    sub: () => "avg/p95 · <1ms 读缓冲批量到达（观测失真）时缺测",
    avgKey: "tpot_avg", p95Key: "tpot_p95", colorIdx: 0 },
  { id: "itl", title: "ITL（ms）",
    sub: () => "avg/p95 · <1ms 读缓冲批量到达（观测失真）时缺测",
    avgKey: "itl_avg", p95Key: "itl_p95", colorIdx: 3 },
  { id: "cache_hit", title: "缓存命中率（%）",
    sub: () => "桶内 cached / 总 prompt tokens（引擎 timeline 无缓存字段时缺测）",
    avgKey: "cache_hit", colorIdx: 2, avgName: "命中率", pct: true },
  { id: "resp", title: "响应码统计",
    sub: () => "桶内完成请求按响应码计数（引擎取不到码的失败计「失败」）" },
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
  const color = t.palette[(def.colorIdx ?? 0) % t.palette.length];
  const series: ChartOption[] = [
    { name: def.avgName ?? "avg", type: "line", symbol: "none",
      lineStyle: { width: 2, color }, data: avg },
  ];
  if (p95Key && data.some((p) => pick(p, p95Key) != null)) {
    series.push({ name: "p95", type: "line", symbol: "none",
      lineStyle: { width: 1.4, type: "dashed", color },
      data: data.map((p) => pick(p, p95Key)) });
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

/** 响应码堆叠柱图：点内 resp_codes（{码: 数}），数值码升序、"error" 最后；
 * 200 绿、失败橙红、其余错误码黄 */
function respOpt(t: ChartTheme): ChartOption | null {
  const data = pts.value;
  if (!data.length) return null;
  const keys = [...new Set(data.flatMap((p) => Object.keys(p.resp_codes || {})))];
  if (!keys.length) return null;
  keys.sort((a, b) => {
    const ea = a === "error", eb = b === "error";
    if (ea !== eb) return ea ? 1 : -1;
    return Number(a) - Number(b);
  });
  const series: ChartOption[] = keys.map((c) => ({
    name: c === "200" ? "200 成功" : c === "error" ? "失败（未记录码）" : c,
    type: "bar",
    stack: "resp",
    barMaxWidth: 26,
    itemStyle: { color: c === "200" ? t.palette[2]
      : c === "error" ? t.palette[7] : t.palette[3] },
    data: data.map((p) => p.resp_codes?.[c] ?? 0),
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
const slaPairs = computed(() => {
  const p = (task.value?.spec?.perf || {}) as Record<string, unknown>;
  const slaObj =
    ((p.probe as Record<string, unknown>)?.sla as Record<string, unknown>) ||
    ((p.ramp as Record<string, unknown>)?.sla as Record<string, unknown>) ||
    (((p.rate && typeof p.rate === "object" ? p.rate : {}) as Record<string, unknown>).sla as Record<string, unknown>) ||
    {};
  const e = Object.entries(slaObj)[0];
  return e ? `${e[0]} ≤ ${e[1]}` : "无 SLA";
});
const slaInfoTyped = computed(() => (slaInfo.value ? (slaInfo.value as NonNullable<PerfTimeseries["sla"]>) : null));
const stopInfoTyped = computed(() => (stopInfo.value ? (stopInfo.value as NonNullable<PerfTimeseries["stop"]>) : null));

/* ---------------- 整体统计（仅端到端）与精简统计表（统计标签页） ---------------- */

/** 图示上方整体统计条：只展示端到端时延 overall 行（avg/p50/p95/p99/max），
 * 其余指标归「统计」标签页；上游 None 值不发行 → 显示 — */
const E2E_STATS = [
  { k: "latency_avg_ms", label: "端到端 avg（ms）" },
  { k: "latency_p50_ms", label: "端到端 p50（ms）" },
  { k: "latency_p95_ms", label: "端到端 p95（ms）" },
  { k: "latency_p99_ms", label: "端到端 p99（ms）" },
  { k: "latency_max_ms", label: "端到端 max（ms）" },
] as const;

/** 精简统计表：overall 行核心指标（端到端族已在整体统计条展示，不再重复；
 * 档级明细与全部分位进「压测大屏」） */
const OVERALL_ROWS = [
  { k: "qps", label: "QPS（请求/秒）" },
  { k: "error_rate", label: "错误率" },
  { k: "ttft_ms", label: "TTFT avg（ms）" },
  { k: "ttft_p95_ms", label: "TTFT p95（ms）" },
  { k: "tpot_ms", label: "TPOT avg（ms）" },
  { k: "itl_ms", label: "ITL avg（ms）" },
] as const;

/* ---------------- 日志标签页：关键行抽取 ---------------- */

/** 关键行判定：perf/locust.log = 引擎子进程输出 + [aite-perf] 过程标记，噪音大
 * （进度条/逐项明细表），按关键词抽档位/SLA/错误/停止/汇总行——宁缺毋滥。
 * 英文 stop 要求词尾接空白/标点（args dump 里 `"stop": null` 不算运行事件） */
const KEY_LOG_RE =
  /\[aite-perf\]|档位|档级|SLA|熔断|违反|合规|爬坡|错误|失败|异常|Traceback|ERROR|Error|WARN|警告|停止|终止|强停|[Ss]top(?:ping|ped)?[ .,;:!?]|STOP[ .,;:!?]|汇总|Summary|summary|结论|总时长|总耗时|QPS|qps/;

/** 剥 ANSI 转义序列（evalscope 日志颜色 \x1b[..m 与 tqdm 光标 \x1b[A）——
 * <pre> 里渲染为乱码方块 */
const ANSI_RE = /\x1b\[[0-9;]*[A-Za-z]/g;

/** 抽取单个日志文件的关键行：原序保留、尾部 300 行封顶（诊断看尾部足够） */
function extractKeyLines(content: string): string {
  const hits: string[] = [];
  for (const ln of content.replace(ANSI_RE, "").split(/\r\n|\r|\n/)) {
    if (ln && KEY_LOG_RE.test(ln)) hits.push(ln);
  }
  return hits.length > 300
    ? `（关键行共 ${hits.length} 条，仅保留尾部 300 行）\n${hits.slice(-300).join("\n")}`
    : hits.join("\n");
}

/** 每文件预抽取一次（关键行 + 全文同源、同样剥 ANSI），避免模板里重复扫全文 */
const logFiles = computed(() =>
  (runLogs.value?.items || []).map((f) => {
    // RISK: 运行中 5s 轮询会对全量日志（单文件 ≤200KB×文件数）重做正则剥离+逐行匹配，
    // 文件多/内容大时轮询开销上升——必要时改为仅日志 tab 激活时拉取/抽取
    const content = f.content.replace(ANSI_RE, "");
    return { ...f, content, key: extractKeyLines(content) };
  }),
);

/** 大数显示：非整数保留 1 位小数（40860.89399998309 → 40860.9），整数原样 */
const fmtNum = (v: number): string => (Number.isInteger(v) ? String(v) : v.toFixed(1));

/** 日志文件大小展示（对齐 FnTaskDetailPage） */
const fmtSize = (n: number): string =>
  n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
</script>

<template>
  <div class="wrap">
    <template v-if="loading && !task">
      <header class="phead"><div><h1>加载中…</h1></div></header>
      <section class="card"><div class="empty">正在加载任务详情…</div></section>
    </template>
    <template v-else-if="loadError">
      <header class="phead"><div><h1>加载失败</h1></div><div class="phead-r"><button class="btn" @click="router.push('/perf/runs')">← 任务列表</button></div></header>
      <section class="card"><div class="empty">{{ loadError }}</div></section>
    </template>
    <template v-else-if="task">
      <header class="phead">
        <div>
          <h1 class="dh">{{ task.name || "(未命名)" }} <StatusLamp :status="task.status" /></h1>
          <div class="crumb">
            #{{ task.id.slice(0, 8) }} · engine={{ task.spec?.engine || "—" }} · {{ modeLabel }}
            · {{ task.spec?.target?.profile || task.spec?.target?.model || "—" }}
            <template v-if="runId"> · run #{{ String(runId).slice(0, 8) }}</template>
            · {{ shortTime(task.started_at) || "未开始" }}
          </div>
        </div>
        <div class="phead-r">
          <button v-if="runId" class="btn" @click="router.push({ path: '/perf/board', query: { run: String(runId) } })">压测大屏 ↗</button>
          <template v-if="running">
            <button class="btn danger" @click="stopTask('graceful')">立即停止</button>
            <button class="btn danger" @click="stopTask('force')">强制停止</button>
          </template>
          <button v-if="!running" class="btn" @click="drawer = {}">编辑</button>
          <button class="btn" @click="fetchDetail">刷新</button>
          <button class="btn" @click="router.push('/perf/runs')">← 任务列表</button>
        </div>
      </header>

      <section v-if="runError" class="card" style="border-color: color-mix(in srgb, var(--bad) 40%, transparent)">
        <div class="card-head"><h3 style="color: var(--bad)">执行错误</h3><span class="sub">run 级失败（任务层 succeeded 仅表示子进程跑完）</span></div>
        <pre class="dump" style="margin: 12px">{{ runError }}</pre>
      </section>

      <section v-if="stopInfoTyped" class="card" style="border-color: color-mix(in srgb, var(--warn) 45%, transparent)">
        <div class="card-head">
          <h3 :style="{ color: 'var(--warn)' }">{{ stopInfoTyped.graceful ? "立即停止已收口" : "强制停止截断" }}</h3>
          <span class="sub">{{ stopInfoTyped.graceful ? "已停止派发新请求，在途请求全部返回后正常收口（计入统计）" : "在途请求已取消——未返回的请求不计入以下统计" }}</span>
        </div>
        <pre v-if="stopInfoTyped.reason" class="dump" style="margin: 12px">{{ stopInfoTyped.reason }}</pre>
      </section>

      <section v-if="slaInfoTyped" class="card">
        <div class="card-head">
          <h3>SLA 爬坡结论</h3>
          <span class="sub">{{ slaInfoTyped.verdict === "violated" ? "已违反：首次违反档起熔断" : "全部档位合规" }}</span>
          <span class="tag mono">{{ Object.entries(slaInfoTyped.metrics || {}).map(([k, v]) => `${k}≤${v}`).join(" · ") || "—" }}</span>
        </div>
        <div class="mini-stats">
          <div class="mstat ac"><b>{{ slaInfoTyped.max_compliant ?? "—" }}{{ slaInfoTyped.axis === "rate" ? " req/s" : " 并发" }}</b><span>最大合规{{ slaInfoTyped.axis === "rate" ? "QPS" : "并发" }}</span></div>
          <div v-if="slaInfoTyped.violated_label" class="mstat bad"><b>{{ slaInfoTyped.violated_label }}</b><span>违反档（{{ slaInfoTyped.violated_metric }}）</span></div>
          <div class="mstat"><b>{{ (slaInfoTyped.levels_run || []).length }}/{{ (slaInfoTyped.values || []).length || "?" }}</b><span>已执行档位</span></div>
          <div class="mstat"><b>{{ (slaInfoTyped.values || []).join("→") || "—" }}</b><span>计划梯度</span></div>
        </div>
      </section>

      <section v-if="thresholdVerdict" class="card">
        <div class="card-head">
          <h3>阈值判定</h3>
          <span class="sub">{{ thresholdVerdict.verdict === "pass" ? "规则组满足（and / or / ! 组合判定，仅记录不熔断）" : thresholdVerdict.verdict === "fail" ? "规则组不通过" : "指标缺失，整组未判定" }}</span>
          <span class="tag mono">{{ thresholdRulesText || "—" }}</span>
        </div>
        <div v-if="(thresholdVerdict.rules || []).length" class="mini-stats" style="grid-template-columns: repeat(auto-fit, minmax(170px, 1fr))">
          <div v-for="(r, i) in thresholdVerdict.rules" :key="i" class="mstat" :class="r.cond == null ? '' : r.cond ? 'ac' : 'bad'">
            <b>{{ r.observed ?? "—" }}</b><span>{{ r.not ? "!" : "" }}{{ r.metric }} {{ r.op }} {{ r.value }}</span>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <h3>{{ running ? "执行状态" : "整体统计（端到端）" }}</h3>
          <span class="sub">{{ running ? "压测为子进程整跑（逐秒数据 collect 时落盘）· 本卡 5s 轮询" : "overall 行 · 仅端到端时延，其余指标见下方「统计」标签页" }}</span>
          <span class="tag mono">{{ task.spec?.engine }} · {{ modeLabel }}</span>
        </div>
        <div v-if="running" class="mini-stats">
          <div class="mstat"><b>{{ roundDur(task) ?? "—" }}</b><span>已运行</span></div>
          <div class="mstat"><b>{{ ((task.spec?.perf || {}) as Record<string, unknown>).duration != null ? `${String(((task.spec!.perf!) as Record<string, unknown>).duration)}s 预算` : ((task.spec?.perf || {}) as Record<string, unknown>).level_duration != null ? `${String(((task.spec!.perf!) as Record<string, unknown>).level_duration)}s/档` : "时长未设" }}</b><span>时长口径</span></div>
          <div class="mstat ac"><b>{{ slaPairs }}</b><span>SLA 判据</span></div>
          <div class="mstat"><b>{{ gradText }}</b><span>并发 / QPS 梯度</span></div>
        </div>
        <div v-else class="mini-stats" style="grid-template-columns: repeat(5, 1fr)">
          <div v-for="st in E2E_STATS" :key="st.k" class="mstat">
            <b>{{ byMetric(st.k)?.value != null ? fmtNum(byMetric(st.k)!.value!) : "—" }}</b><span>{{ st.label }}</span>
          </div>
        </div>
      </section>

      <template v-if="pts.length">
        <section v-for="def in CHART_DEFS" :key="def.id" class="card" style="margin-bottom: 14px">
          <div class="card-head">
            <h3>{{ def.title }}</h3>
            <span class="sub">{{ def.sub(bucketSeconds) }}</span>
          </div>
          <div style="padding: 10px 12px">
            <EChart v-if="chartBundle[def.id]" :option="chartBundle[def.id]!" height="220px" />
            <div v-else class="empty">暂无数据（引擎未产出该指标）</div>
          </div>
        </section>
      </template>
      <section v-else-if="!running" class="card">
        <div class="empty">暂无时序产物（旧版运行或引擎未落 timeseries.json）</div>
      </section>

      <template v-if="runId">
        <div class="ptabs">
          <button class="ptab" :class="{ on: activeTab === 'stats' }" @click="activeTab = 'stats'">统计</button>
          <button class="ptab" :class="{ on: activeTab === 'logs' }" @click="activeTab = 'logs'">日志</button>
          <span class="ptabs-sub">{{ activeTab === "stats" ? "overall 行核心指标 · 档级明细进「压测大屏」" : "档位/SLA/错误/停止关键行 · 随页面刷新更新" }}</span>
        </div>

        <div v-if="activeTab === 'stats'" class="grid2" style="align-items: start; margin-bottom: 14px">
          <section class="card" style="margin-bottom: 0">
            <div class="card-head"><h3>统计结果表</h3><span class="sub">overall 行 · 总请求 {{ overall?.count ?? "—" }}</span></div>
            <table>
              <thead><tr><th>指标</th><th>值</th><th>阈值</th><th>结果</th></tr></thead>
              <tbody>
                <tr v-if="!summaries.length"><td colspan="4" class="empty">暂无指标摘要（运行结束 collect 后产出）</td></tr>
                <tr v-for="row in OVERALL_ROWS" :key="row.k">
                  <td>{{ row.label }}</td>
                  <td class="num mono">{{ byMetric(row.k)?.value ?? "—" }}</td>
                  <td class="num dim">{{ byMetric(row.k)?.threshold ?? "—" }}</td>
                  <td>
                    <span v-if="byMetric(row.k)?.passed == null" class="faint">—</span>
                    <span v-else class="lamp" :class="byMetric(row.k)!.passed ? 'ok' : 'bad'"><i></i>{{ byMetric(row.k)!.passed ? "达标" : "未达标" }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </section>
          <section class="card" style="margin-bottom: 0">
            <div class="card-head"><h3>报告产物</h3><span class="sub">落盘 work_dir（路径可服务器直取）</span></div>
            <div class="kv" style="padding: 12px 16px">
              <template v-for="(v, k) in reports" :key="k">
                <span class="k">{{ k }}</span><span class="v mono">{{ v }}</span>
              </template>
              <span v-if="!Object.keys(reports).length" class="k">—</span>
              <span v-if="!Object.keys(reports).length" class="v faint">暂无报告产物</span>
              <template v-if="run?.details?.work_dir">
                <span class="k">work_dir</span><span class="v mono">{{ run.details.work_dir }}</span>
                <span class="k">运行日志</span><span class="v mono">{{ run.details.work_dir }}/logs/{{ task.spec?.engine === "locust" ? "locust" : "perf" }}.log</span>
              </template>
            </div>
          </section>
        </div>

        <section v-else class="card" style="margin-bottom: 14px">
          <div class="card-head"><h3>执行日志</h3><span class="sub">work_dir/logs/*.log 关键行 · 展开看全文</span></div>
          <div style="padding: 10px 14px 14px">
            <template v-if="logFiles.length">
              <div v-for="f in logFiles" :key="f.name" style="margin-bottom: 10px">
                <div class="mono dim" style="font-size: 12px; margin-bottom: 4px">{{ f.name }} · {{ fmtSize(f.size) }}</div>
                <pre v-if="f.key" class="dump mono">{{ f.key }}</pre>
                <div v-else class="empty" style="padding: 8px">未提取到关键行——展开下方全文查看</div>
                <details style="margin-top: 6px">
                  <summary class="mono dim">完整日志全文</summary>
                  <pre class="dump mono">{{ f.content }}</pre>
                </details>
              </div>
            </template>
            <div v-else class="empty">该 run 无日志存档——旧版本运行或 work_dir 未落 logs/*.log</div>
          </div>
        </section>
      </template>
    </template>
  </div>
  <PerfFormDrawer v-if="drawer && task" mode="edit" :task="task" @close="drawer = null" @saved="fetchDetail" />
</template>

<style scoped>
.ptabs { display: flex; align-items: center; gap: 8px; margin: 2px 0 12px; }
.ptab {
  font-family: inherit; font-size: 12.5px; cursor: pointer; color: var(--tx2);
  background: transparent; border: 1px solid var(--line); border-radius: 999px;
  padding: 5px 18px;
}
.ptab:hover { color: var(--tx); }
.ptab.on {
  color: var(--ac);
  border-color: color-mix(in srgb, var(--ac) 45%, transparent);
  background: color-mix(in srgb, var(--ac) 12%, transparent);
}
.ptabs-sub { font-size: 11.5px; color: var(--tx3); margin-left: 2px; }
</style>
