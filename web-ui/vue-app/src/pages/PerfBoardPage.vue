<script setup lang="ts">
/** 压测大屏页（对齐 v1 showPerfDashboard）：?run=<runId> → timeseries 全量八图
 * （TTFT/端到端/TPOT/ITL/RPS/吞吐/并发阶梯/错误统计）+ 统计结果表（overall 与
 * 档级 chips 过滤）。运行中 5s 轮询部分时序（partial）动态刷新曲线，终态自动
 * 切换为收口全量产物（timeseries.json）。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { mockPerfRun, mockPerfTimeseries } from "../data/mock";
import type { PerfTimeseries, RunRecord, RunSummary } from "../types";
import { baseAxis, baseTooltip, clockAxis, getChartTheme } from "../utils/chart";
import { fmtNum } from "../utils/format";
import EChart from "../components/EChart.vue";

const route = useRoute();
const router = useRouter();
const runIdParam = computed(() => String(route.query.run || ""));
const ts = ref<PerfTimeseries | null>(null);
/** 当前 ts 归属的 run 键：保留旧图仅限同一 run（换 run 必须清图防串图）；
 * 同 run 轮询瞬断（运行中读库撞写锁）不清图，下一轮 5s 轮询自动恢复 */
const tsRunKey = ref("");
const run = ref<RunRecord | null>(null);
const loading = ref(true);
const loadError = ref("");
const dashSel = ref("all");

const runningNow = computed(() =>
  ["running", "stopping", "pending"].includes(run.value?.status || ts.value?.status || ""));

async function load(): Promise<void> {
  await ensureLive();
  if (!runIdParam.value) {
    loadError.value = "缺少 ?run=<runId> 参数（从任务详情「压测大屏 ↗」进入）";
    return;
  }
  try {
    if (live.value) {
      const [nts, r] = await Promise.all([
        P.getRunTimeseries(runIdParam.value).catch(() => null),
        P.getRun(runIdParam.value).catch(() => null),
      ]);
      if (tsRunKey.value !== runIdParam.value || nts) ts.value = nts;
      tsRunKey.value = runIdParam.value;
      run.value = r;
    } else {
      const rid = Number(runIdParam.value) || 6200;
      ts.value = mockPerfTimeseries(rid);
      run.value = mockPerfRun(rid);
    }
  } catch (err) {
    // live 分支逐调用已降级 null，走到这里多为 mock 数据异常；已有曲线时瞬断
    // 不清屏（partial 轮询期间任何一次抖动都不该闪错误卡）
    if (!ts.value) {
      loadError.value = `加载压测时序失败：${(err as Error).message}`;
    }
  } finally {
    loading.value = false;
  }
  scheduleRefresh();
}

let refreshTimer: ReturnType<typeof setTimeout> | null = null;
/** 运行中 5s 轮询动态刷新（load 末尾续挂，终态自然停轮） */
function scheduleRefresh(): void {
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = null;
  const st = run.value?.status || ts.value?.status;
  if (st !== "running" && st !== "stopping" && st !== "pending") return;
  refreshTimer = setTimeout(() => void load(), 5000);
}

onMounted(load);
// hash query 变化（6200 → 真实 runId）时组件被复用，onMounted 不重跑——显式 watch
watch(runIdParam, () => {
  tsRunKey.value = "";
  void load();
});
onBeforeUnmount(() => {
  if (refreshTimer) clearTimeout(refreshTimer);
});

const summaries = computed<RunSummary[]>(() => run.value?.summaries?.length ? run.value.summaries : ts.value?.summaries || []);
const dashLabels = computed(() => [...new Set((ts.value?.summaries || []).map((s) => s.dataset).filter(Boolean))] as string[]);
const dashRows = computed(() =>
  summaries.value.filter((s) => dashSel.value === "all" || !s.dataset || s.dataset === dashSel.value),
);
const pts = computed(() => ts.value?.combined || []);

/** 折线图（key + 可选 p95 虚线）：后端 combined 点键为 ttft_avg/latency_avg/
 * tpot_avg/itl_avg（rps/tok_s/users 同名），此处统一映射 */
const AVG_KEY: Record<string, string> = { ttft: "ttft_avg", latency: "latency_avg", tpot: "tpot_avg", itl: "itl_avg" };
function lineOpt(key: string, colorIdx = 0): Record<string, unknown> | null {
  if (!pts.value.length) return null;
  void getChartTheme;
  const t = getChartTheme();
  const color = t.palette[colorIdx % t.palette.length];
  const avgKey = AVG_KEY[key] || key;
  const hasP95 = pts.value.some((p) => p[`${key}_p95`] != null);
  const series: Record<string, unknown>[] = [
    { name: "avg", type: "line", symbol: "none", lineStyle: { width: 2, color }, data: pts.value.map((p) => p[avgKey] ?? null) },
  ];
  if (hasP95) {
    series.push({ name: "p95", type: "line", symbol: "none", lineStyle: { width: 1.4, type: "dashed", color }, data: pts.value.map((p) => p[`${key}_p95`] ?? null) });
  }
  return {
    animation: false,
    grid: { left: 6, right: 12, top: 20, bottom: 4, containLabel: true },
    legend: { top: 0, right: 6, textStyle: { color: t.axis, fontSize: 11 } },
    tooltip: { trigger: "axis", ...baseTooltip(t) },
    xAxis: { type: "category", data: clockAxis(pts.value), ...baseAxis(t), axisLabel: { color: t.axis } },
    yAxis: { type: "value", ...baseAxis(t), axisLabel: { color: t.axis } },
    series,
  };
}

const usersOpt = computed(() => {
  if (!pts.value.length) return null;
  void getChartTheme;
  const t = getChartTheme();
  return {
    animation: false,
    grid: { left: 6, right: 12, top: 12, bottom: 4, containLabel: true },
    tooltip: { trigger: "axis", ...baseTooltip(t) },
    xAxis: { type: "category", data: clockAxis(pts.value), ...baseAxis(t), splitLine: { show: false }, axisLabel: { color: t.axis } },
    yAxis: { type: "value", ...baseAxis(t), axisLabel: { color: t.axis } },
    series: [
      {
        type: "line",
        step: "end",
        symbol: "none",
        lineStyle: { width: 2.2, color: t.palette[1] },
        areaStyle: { opacity: 0.1, color: t.palette[2] },
        data: pts.value.map((p) => p.users ?? null),
      },
    ],
  };
});

const errorsOpt = computed(() => {
  const errs = ts.value?.errors || [];
  if (!errs.length) return null;
  void getChartTheme;
  const t = getChartTheme();
  return {
    animation: false,
    grid: { left: 6, right: 48, top: 16, bottom: 4, containLabel: true },
    tooltip: { ...baseTooltip(t) },
    xAxis: { type: "value", ...baseAxis(t), axisLabel: { color: t.axis } },
    yAxis: { type: "category", data: errs.map((e) => e.key), ...baseAxis(t), axisLabel: { color: t.axis }, splitLine: { show: false } },
    series: [
      {
        type: "bar",
        barWidth: 16,
        itemStyle: { color: "#fb7185", borderRadius: 4 },
        data: errs.map((e) => e.count),
        label: { show: true, position: "right", color: t.axis, fontSize: 11 },
      },
    ],
  };
});
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>压测大屏</h1>
        <div class="crumb" v-if="ts">run {{ runIdParam }} · engine={{ ts.engine || "—" }} · {{ ts.bucket_seconds }}s 桶 · {{ (ts.combined || []).length }} 点<template v-if="ts.partial"> · 运行中实时</template> · {{ ts.status }}</div>
        <div class="crumb" v-else>run {{ runIdParam || "—" }}</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn" @click="router.back()">← 返回</button>
      </div>
    </header>

    <section v-if="loadError" class="card"><div class="empty">{{ loadError }}</div></section>
    <section v-else-if="loading" class="card"><div class="empty">加载时序数据…</div></section>
    <template v-else-if="ts">
      <section class="card">
        <div class="card-head">
          <h3>统计结果表</h3>
          <div class="chips-edit">
            <span class="chip" :class="{ on: dashSel === 'all' }" style="cursor: pointer" @click="dashSel = 'all'">overall</span>
            <span v-for="l in dashLabels" :key="l" class="chip" :class="{ on: dashSel === l }" style="cursor: pointer" @click="dashSel = l">{{ l }}</span>
          </div>
        </div>
        <table>
          <thead><tr><th>档级</th><th>指标</th><th>值</th><th>阈值</th><th>N</th><th>结果</th></tr></thead>
          <tbody>
            <tr v-for="(s, i) in dashRows" :key="i" :style="{ fontWeight: s.dataset ? 400 : 650 }">
              <td class="mono">{{ s.dataset || "overall" }}</td>
              <td class="mono dim">{{ s.metric }}</td>
              <td class="num mono">{{ fmtNum(s.value) ?? "—" }}</td>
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

      <div class="grid2" style="margin-bottom: 14px">
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>TTFT（首 token 时延 ms）</h3></div>
          <div style="padding: 10px 12px"><EChart :option="lineOpt('ttft', 1)" height="200px" /></div>
        </section>
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>端到端延迟（ms）</h3></div>
          <div style="padding: 10px 12px"><EChart :option="lineOpt('latency', 3)" height="200px" /></div>
        </section>
      </div>
      <div class="grid2" style="margin-bottom: 14px">
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>TPOT（每输出 token 时延 ms）</h3></div>
          <div style="padding: 10px 12px"><EChart :option="lineOpt('tpot', 4)" height="200px" /></div>
        </section>
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>ITL（token 间隔 ms）</h3></div>
          <div style="padding: 10px 12px"><EChart :option="lineOpt('itl', 0)" height="200px" /></div>
        </section>
      </div>
      <div class="grid2" style="grid-template-columns: repeat(3, 1fr); margin-bottom: 14px">
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>RPS（请求/秒）</h3></div>
          <div style="padding: 10px 12px"><EChart :option="lineOpt('rps', 2)" height="200px" /></div>
        </section>
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>吞吐（tok/s）</h3></div>
          <div style="padding: 10px 12px"><EChart :option="lineOpt('tok_s', 6)" height="200px" /></div>
        </section>
        <section class="card" style="margin-bottom: 0">
          <div class="card-head"><h3>并发阶梯</h3></div>
          <div style="padding: 10px 12px"><EChart :option="usersOpt" height="200px" /></div>
        </section>
      </div>
      <section v-if="errorsOpt" class="card" style="margin-bottom: 0">
        <div class="card-head"><h3>错误统计</h3><span class="sub">错误键 × 次数（evalscope 引擎仅计数，文本级分布见 locust）</span></div>
        <div style="padding: 10px 12px"><EChart :option="errorsOpt" height="180px" /></div>
      </section>
    </template>
    <section v-else-if="runningNow" class="card"><div class="empty">压测运行中——首个请求完成后曲线实时生成（本页 5s 自动刷新）</div></section>
    <section v-else class="card"><div class="empty">该 run 无压测时序（非压测 run，或收口产物未落盘）</div></section>
  </div>
</template>
