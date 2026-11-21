<script setup lang="ts">
/** 性能任务详情（对齐 v1 showPerfTask）：运行态 4 迷你卡（已运行/时长口径/SLA 判据/
 * 梯度）+ 终态结果概览（QPS/TTFT p95/错误率/耗时）+ 停止截断与 SLA 爬坡结论卡 +
 * TTFT/RPS 双图（timeseries.combined）+ 统计结果表（overall 与档级）+ 报告产物。
 * 运行中 5s 自轮询。 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { mockPerfRun, mockPerfTask, mockPerfTimeseries } from "../data/mock";
import { toast } from "../stores/toast";
import type { PerfTimeseries, RunRecord, RunSummary, Task } from "../types";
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
        const [r, tsv] = await Promise.all([
          P.getRun(runId.value).catch(() => null),
          P.getRunTimeseries(runId.value).catch(() => null),
        ]);
        run.value = r;
        ts.value = tsv;
      } else {
        run.value = mockPerfRun(runId.value);
        ts.value = mockPerfTimeseries(runId.value);
      }
    } else {
      run.value = null;
      ts.value = null;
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
const errRateBad = computed(() => Number(byMetric("error_rate")?.value) > 0);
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

      <section class="card">
        <div class="card-head">
          <h3>{{ running ? "执行状态" : "结果概览" }}</h3>
          <span class="sub">{{ running ? "压测为子进程整跑（逐秒数据 collect 时落盘）· 本卡 5s 轮询" : "overall 行 · 与 CLI 汇总同源" }}</span>
          <span class="tag mono">{{ task.spec?.engine }} · {{ modeLabel }}</span>
        </div>
        <div v-if="running" class="mini-stats">
          <div class="mstat"><b>{{ roundDur(task) ?? "—" }}</b><span>已运行</span></div>
          <div class="mstat"><b>{{ ((task.spec?.perf || {}) as Record<string, unknown>).duration != null ? `${String(((task.spec!.perf!) as Record<string, unknown>).duration)}s 预算` : ((task.spec?.perf || {}) as Record<string, unknown>).level_duration != null ? `${String(((task.spec!.perf!) as Record<string, unknown>).level_duration)}s/档` : "时长未设" }}</b><span>时长口径</span></div>
          <div class="mstat ac"><b>{{ slaPairs }}</b><span>SLA 判据</span></div>
          <div class="mstat"><b>{{ gradText }}</b><span>并发 / QPS 梯度</span></div>
        </div>
        <div v-else class="mini-stats">
          <div class="mstat"><b>{{ byMetric("qps")?.value ?? overall?.count ?? "—" }}</b><span>{{ byMetric("qps") ? "QPS" : "总请求数" }}</span></div>
          <div class="mstat"><b>{{ byMetric("ttft_p95_ms")?.value ?? byMetric("ttft_ms")?.value ?? "—" }}</b><span>TTFT p95/avg（ms）</span></div>
          <div class="mstat" :class="errRateBad ? 'bad' : 'ok'"><b>{{ byMetric("error_rate")?.value ?? 0 }}</b><span>错误率</span></div>
          <div class="mstat"><b>{{ roundDur(task) ?? "—" }}</b><span>总耗时</span></div>
        </div>
      </section>

      <div v-if="pts.length" class="grid2" style="margin-bottom: 14px">
        <section v-for="def in CHART_DEFS" :key="def.id" class="card" style="margin-bottom: 0">
          <div class="card-head">
            <h3>{{ def.title }}</h3>
            <span class="sub">{{ def.sub(bucketSeconds) }}</span>
          </div>
          <div style="padding: 10px 12px">
            <EChart v-if="chartBundle[def.id]" :option="chartBundle[def.id]!" height="200px" />
            <div v-else class="empty">暂无数据（引擎未产出该指标）</div>
          </div>
        </section>
      </div>
      <section v-else-if="!running" class="card">
        <div class="empty">暂无时序产物（旧版运行或引擎未落 timeseries.json）</div>
      </section>

      <div class="grid2" style="align-items: start">
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>统计结果表</h3><span class="sub">overall 与档级（perf:c&lt;并发&gt; / locust:u&lt;档&gt;）</span></div>
          <table>
            <thead><tr><th>档级</th><th>指标</th><th>值</th><th>阈值</th><th>N</th><th>结果</th></tr></thead>
            <tbody>
              <tr v-if="!summaries.length"><td colspan="6" class="empty">暂无指标摘要</td></tr>
              <tr v-for="(s, i) in summaries" :key="i" :style="{ fontWeight: s.dataset ? 400 : 650 }">
                <td class="mono">{{ s.dataset || "overall" }}</td>
                <td class="mono dim">{{ s.metric }}</td>
                <td class="num mono">{{ s.value ?? "—" }}</td>
                <td class="num dim">{{ s.threshold ?? "—" }}</td>
                <td class="num">{{ s.count ?? "—" }}</td>
                <td>
                  <span v-if="s.passed == null" class="faint">—</span>
                  <span v-else class="lamp" :class="s.passed ? 'ok' : 'bad'"><i></i>{{ s.passed ? "达标" : "未达标" }}</span>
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
    </template>
  </div>
  <PerfFormDrawer v-if="drawer && task" mode="edit" :task="task" @close="drawer = null" @saved="fetchDetail" />
</template>
