<script setup lang="ts">
/** 精度趋势对比页（对齐 v1 accuracy2 trends 页 + wireAccTrends）：
 * GET /accuracy/tasks → 终态成功 + 有 version 任务逐个取最新成功轮 run 指标摘要 →
 * aggregateTrends 按（数据集×模型×版本）聚合（基线 = 该模型最早实测分）→
 * 对比模式（h 横向单模型 / v 纵向多模型）+ 数据集下拉 + 模型 chips + 折线图
 * （≥基线绿/<基线红+▼劣化标签+基线虚线）+ 版本质量判定表 + 劣化检测卡。 */
import { computed, onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import { mockAccRun, mockTrends } from "../data/mock";
import { toast } from "../stores/toast";
import type { Task, TrendDataset } from "../types";
import { aggregateTrends, pickTrendRunId, trendCandidates } from "../utils/accTrends";
import { baseAxis, baseTooltip, getChartTheme } from "../utils/chart";
import EChart from "../components/EChart.vue";
import PageHead from "../components/PageHead.vue";
import EmptyState from "../components/EmptyState.vue";
import CardPanel from "../components/CardPanel.vue";

const loading = ref(true);
const trends = ref<Record<string, TrendDataset> | null>(null);
const mode = ref<"h" | "v">("h");
const dsSel = ref("");
const modelsSel = ref<Set<string>>(new Set());

const dss = computed(() => Object.keys(trends.value || {}));
const cur = computed<TrendDataset | null>(() => (trends.value || {})[dsSel.value] || null);
const models = computed(() => Object.keys(cur.value?.models || {}));
const actModels = computed(() => models.value.filter((m) => modelsSel.value.has(m)));

function ensureSel(): void {
  if (!dss.value.includes(dsSel.value)) dsSel.value = dss.value[0] || "";
  if (!cur.value) return;
  if (!models.value.some((m) => modelsSel.value.has(m))) {
    modelsSel.value = new Set([models.value[0]]);
  }
  if (mode.value === "h" && modelsSel.value.size > 1) {
    modelsSel.value = new Set([...modelsSel.value].slice(0, 1));
  }
}

function toggleModel(m: string): void {
  const next = new Set(modelsSel.value);
  if (mode.value === "h") {
    modelsSel.value = new Set([m]);
  } else if (next.has(m) && next.size > 1) {
    next.delete(m);
    modelsSel.value = next;
  } else {
    next.add(m);
    modelsSel.value = next;
  }
}

/** 判定表行：模型 × 版本（最新版本行加粗，v1 verdictTbl 口径） */
const verdictRows = computed(() => {
  if (!cur.value) return [] as { m: string; ver: string; v: number; base: number; last: boolean }[];
  const rows: { m: string; ver: string; v: number; base: number; last: boolean }[] = [];
  for (const m of actModels.value) {
    const mm = cur.value.models[m];
    cur.value.axis.forEach((ver, k) => {
      const v = mm.scores[k];
      if (v != null) rows.push({ m, ver, v, base: mm.base, last: k === cur.value!.axis.length - 1 });
    });
  }
  return rows;
});
const degraded = computed(() => verdictRows.value.filter((r) => r.v < r.base));

/* ---------------- 折线图（≥基线绿 / <基线红 + 劣化标签 + 基线虚线） ---------------- */

const chartOption = computed(() => {
  void getChartTheme;
  const t = getChartTheme();
  const ds = cur.value;
  if (!ds || !actModels.value.length) return null;
  const css = getComputedStyle(document.documentElement);
  const okC = css.getPropertyValue("--ok").trim() || "#4ade80";
  const badC = css.getPropertyValue("--bad").trim() || "#fb7185";
  const vals = actModels.value.flatMap((m) => {
    const mm = ds.models[m];
    return [...mm.scores.filter((x) => x != null), mm.base];
  });
  const lo = Number((Math.floor(Math.min(...vals) * 50) / 50 - 0.01).toFixed(2));
  const hi = Number((Math.ceil(Math.max(...vals) * 50) / 50 + 0.02).toFixed(2));
  const series = actModels.value.map((m, i) => {
    const mm = ds.models[m];
    const col = t.palette[i % t.palette.length];
    return {
      name: m,
      type: "line",
      smooth: false,
      symbol: "circle",
      symbolSize: 11,
      data: mm.scores.map((v) =>
        v == null
          ? null
          : {
              value: v,
              itemStyle: { color: v < mm.base ? badC : okC, borderColor: col, borderWidth: 2 },
              label: {
                show: v < mm.base,
                position: "bottom",
                distance: 8,
                color: badC,
                fontSize: 11,
                fontWeight: 600,
                formatter: `▼ 劣化 ${((mm.base - v) * 100).toFixed(1)}pp`,
              },
            },
      ),
      lineStyle: { width: 2.4, color: col },
      itemStyle: { color: col },
      markLine: {
        silent: true,
        symbol: "none",
        lineStyle: { type: "dashed", color: col, opacity: 0.55, width: 1.4 },
        label: {
          show: i === 0,
          position: "insideEndTop",
          color: t.axis,
          fontSize: 11,
          formatter: `基线 ${mm.base.toFixed(2)}`,
        },
        data: [{ yAxis: mm.base }],
      },
    };
  });
  return {
    grid: { left: 8, right: 20, top: 30, bottom: 26, containLabel: true },
    tooltip: {
      trigger: "axis",
      ...baseTooltip(t),
      valueFormatter: (v: number | null) => (v === null || v === undefined ? "—" : Number(v).toFixed(3)),
    },
    legend: { top: 0, textStyle: { color: t.axis, fontSize: 12 } },
    xAxis: { type: "category", data: ds.axis, ...baseAxis(t), splitLine: { show: false }, axisLabel: { color: t.axis, fontWeight: 600 } },
    yAxis: { type: "value", min: lo, max: hi, ...baseAxis(t), axisLabel: { color: t.axis } },
    series,
  };
});

async function loadTrends(): Promise<void> {
  if (live.value) {
    const data = await A.listTasks();
    const cand: Task[] = trendCandidates(data.items);
    const inputs: { task: Task; run: NonNullable<ReturnType<typeof mockAccRun>> }[] = [];
    for (const t of cand) {
      const runId = pickTrendRunId(t);
      if (!runId) continue;
      try {
        const run = await A.getRun(runId);
        inputs.push({ task: t, run });
      } catch {
        /* run 行暂不可见：该任务本轮静默缺席，下次刷新自愈 */
      }
    }
    const agg = aggregateTrends(inputs);
    if (Object.keys(agg).length) {
      trends.value = agg;
      toast("趋势页已接管真实数据（按数据集 × 模型 × 版本聚合）");
    } else {
      trends.value = null;
      toast("暂无可聚合的真数据（需 succeeded + 带版本任务），保持演示数据");
    }
  } else {
    trends.value = mockTrends();
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await loadTrends();
  } catch (err) {
    toast(`趋势数据加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
  ensureSel();
});
</script>

<template>
  <div class="wrap">
    <PageHead title="趋势对比（版本质量）" crumb="终态成功 + 带版本任务聚合 · 基线 = 该模型同数据集最早实测分 · 劣化建议阻断发布">
      <template #right><button class="btn" :disabled="loading" @click="loadTrends">↻ 刷新</button></template>
    </PageHead>

    <CardPanel v-if="!cur">
      <EmptyState>{{ loading ? "加载中…" : (live ? "暂无可聚合的真数据 —— 任务跑成功且 spec 带版本后在此聚合" : "暂无演示数据") }}</EmptyState>
        </CardPanel>
    <template v-else>
      <CardPanel>
        <div class="toolbar">
          <span
            class="chip"
            :class="{ on: mode === 'h' }"
            style="cursor: pointer"
            title="横向：同模型跨版本单选"
            @click="mode = 'h'; ensureSel()"
          >横向（单模型跨版本）</span>
          <span
            class="chip"
            :class="{ on: mode === 'v' }"
            style="cursor: pointer"
            title="纵向：跨模型多选"
            @click="mode = 'v'; ensureSel()"
          >纵向（多模型对比）</span>
          <select v-model="dsSel" class="in" style="width: auto; min-width: 220px" @change="ensureSel">
            <option v-for="d in dss" :key="d" :value="d">{{ d }}（指标 {{ trends![d].metric }}）</option>
          </select>
          <span class="gap"></span>
          <span class="pginfo">版本 {{ cur.axis.join(" → ") }} · 虚线 = 基线</span>
        </div>
        <div class="toolbar" style="border-top: none">
          <span class="pginfo">模型</span>
          <span
            v-for="m in models"
            :key="m"
            class="chip"
            :class="{ on: modelsSel.has(m) }"
            style="cursor: pointer"
            @click="toggleModel(m)"
          >{{ m }}</span>
        </div>
            </CardPanel>

      <CardPanel>
        <template #title>{{ mode === "h" ? `横向 · ${actModels[0] || "—"} × ${dsSel}` : `纵向 · ${actModels.length} 个模型 × ${dsSel}` }}</template>
        <template #extra><span class="sub">指标 {{ cur.metric }} · ≥基线绿 / &lt;基线红 + ▼劣化标签</span></template>   <div style="padding: 12px 14px">
          <EChart v-if="chartOption" :option="chartOption" height="300px" />
        </div>
            </CardPanel>

      <CardPanel title="版本质量判定表">
        <template #extra><span class="sub">分数 vs 基线 Δpp · 最新版本行加粗</span></template>   <table>
          <thead><tr><th>模型</th><th>版本</th><th>分数</th><th>基线</th><th>Δ</th><th>判定</th></tr></thead>
          <tbody>
 <EmptyState v-if="!verdictRows.length" colspan="6">该数据集暂无成功评测</EmptyState>
            <tr v-for="(r, i) in verdictRows" :key="i" :style="{ fontWeight: r.last ? 650 : 400 }">
              <td class="mono" style="font-size: 12px">{{ r.m }}</td>
              <td class="mono">{{ r.ver }}</td>
              <td class="num mono">{{ r.v.toFixed(3) }}</td>
              <td class="num mono dim">{{ r.base.toFixed(2) }}</td>
              <td class="num mono" :style="{ color: r.v >= r.base ? 'var(--ok)' : 'var(--bad)' }">
                {{ `${((r.v - r.base) * 100).toFixed(1)}pp` }}
              </td>
              <td><span class="lamp" :class="r.v >= r.base ? 'ok' : 'bad'"><i></i>{{ r.v >= r.base ? "达标" : "劣化" }}</span></td>
            </tr>
          </tbody>
        </table>
            </CardPanel>

      <CardPanel title="劣化检测">
        <template #extra><span class="sub">分数 &lt; 基线 → 建议阻断发布并回溯变更</span></template>   <div style="padding: 14px; display: flex; flex-direction: column; gap: 8px">
          <template v-if="degraded.length">
            <div v-for="(r, i) in degraded" :key="i" class="verdict-card bad">
              <div class="mono" style="font-size: 12.5px; color: var(--bad)">✕ {{ r.m }} · {{ r.ver }}</div>
              <div class="dim" style="font-size: 12.5px; margin-top: 4px">
                分数 {{ r.v.toFixed(3) }} &lt; 基线 {{ r.base.toFixed(2) }}（▼ {{ ((r.base - r.v) * 100).toFixed(1) }}pp）—— 建议阻断发布，回溯该版本变更
              </div>
            </div>
          </template>
          <div v-else class="verdict-card ok">✓ 当前筛选范围内无劣化 —— 全部版本 ≥ 基线</div>
        </div>
            </CardPanel>
    </template>
  </div>
</template>
