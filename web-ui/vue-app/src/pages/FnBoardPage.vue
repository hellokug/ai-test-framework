<script setup lang="ts">
/** 质量大屏页（对齐 v1 functional2 board 页 + api32 renderBoard）：
 * 模型 chips + 目标/基线版本选择 → KPI 4 卡（总体通过率 Δpp/劣化/优化/维度数）
 * + 维度×版本矩阵（Δ + 判定徽章）+ 3 图（维度趋势线/多版本雷达/总体柱）+
 * 劣化检测结论卡。live 走 /functional/quality/board（三参必填），mock 本地推导。 */
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockVersionResults } from "../data/mock";
import { toast } from "../stores/toast";
import { baseAxis, baseTooltip, getChartTheme } from "../utils/chart";
import type { QualityBoard, VersionResult } from "../types";
import EChart from "../components/EChart.vue";
import ScoreBar from "../components/ScoreBar.vue";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
import EmptyState from "../components/EmptyState.vue";

const route = useRoute();

const items = ref<VersionResult[]>([]);
const board = ref<QualityBoard | null>(null);
const loading = ref(true);
const model = ref("");
const target = ref("");
const baseline = ref("");

async function loadItems(): Promise<void> {
  if (live.value) {
    items.value = (await F.listVersionResults()).items;
  } else {
    items.value = mockVersionResults().items;
  }
}

const models = computed(() => {
  const seen: string[] = [];
  for (const it of items.value) if (!seen.includes(it.model)) seen.push(it.model);
  return seen;
});
/** 版本轴按归档时间正序（趋势图 x 轴同口径） */
const versions = computed(() => {
  const seen: string[] = [];
  for (const it of [...items.value].sort((a, b) => ((a.updated_at || "") < (b.updated_at || "") ? -1 : 1))) {
    if (!seen.includes(it.version)) seen.push(it.version);
  }
  return seen;
});
const modelItems = computed(() => items.value.filter((i) => i.model === model.value));

/** mock 口径：本地推导 board（与后端 vresults.board 同形） */
function deriveBoard(m: string, t: string, b: string): QualityBoard {
  const tv = items.value.find((i) => i.model === m && i.version === t);
  const bv = items.value.find((i) => i.model === m && i.version === b);
  const dimNames = [
    ...new Set([...Object.keys(tv?.details?.dimensions || {}), ...Object.keys(bv?.details?.dimensions || {})]),
  ];
  const dimensions = dimNames.map((d) => {
    const tb = tv?.details?.dimensions?.[d] ?? null;
    const bb = bv?.details?.dimensions?.[d] ?? null;
    const delta = tb !== null && bb !== null ? tb - bb : null;
    return {
      scenario: d,
      baseline: bb,
      target: tb,
      delta,
      verdict: delta === null ? "—" : delta < 0 ? "劣化" : "达标",
    };
  });
  const to = tv?.details?.overall ?? null;
  const bo = bv?.details?.overall ?? null;
  return {
    kpi: {
      target_overall: to,
      delta: to !== null && bo !== null ? to - bo : null,
      degraded: dimensions.filter((d) => d.verdict === "劣化").length,
      improved: dimensions.filter((d) => d.delta !== null && d.delta > 0).length,
      dimensions: dimensions.length,
      added: dimensions.filter((d) => d.baseline === null && d.target !== null).length,
      missing: dimensions.filter((d) => d.target === null && d.baseline !== null).length,
    },
    dimensions,
  };
}

async function refreshBoard(): Promise<void> {
  if (!model.value || !target.value || !baseline.value) return;
  loading.value = true;
  try {
    if (live.value) {
      board.value = await F.getQualityBoard(model.value, target.value, baseline.value);
    } else {
      board.value = deriveBoard(model.value, target.value, baseline.value);
    }
  } catch (err) {
    board.value = null;
    toast(`质量大屏加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
}

watch([model, target, baseline], () => void refreshBoard());

onMounted(async () => {
  await ensureLive();
  await loadItems();
  if (!models.value.length || !versions.value.length) {
    loading.value = false;
    return;
  }
  model.value = String(route.query.model || "") || models.value[0];
  target.value = String(route.query.target || "") || versions.value[versions.value.length - 1];
  baseline.value = versions.value[Math.max(versions.value.indexOf(target.value) - 1, 0)] || versions.value[0];
});

const degraded = computed(() => (board.value?.dimensions || []).filter((d) => d.verdict === "劣化"));

/* ---------------- 三图（主题联动：computed 引用 theme → 切换重绘） ---------------- */

const vers = computed(() =>
  [...modelItems.value].sort((a, b) => ((a.updated_at || "") < (b.updated_at || "") ? -1 : 1)),
);
const dims = computed(() => [...new Set(vers.value.flatMap((v) => Object.keys(v.details?.dimensions || {})))]);

const trendOption = computed(() => {
  void getChartTheme;
  const t = getChartTheme();
  return {
    grid: { left: 6, right: 14, top: 28, bottom: 4, containLabel: true },
    tooltip: { trigger: "axis", ...baseTooltip(t), valueFormatter: (v: number) => `${v}%` },
    legend: { top: 0, textStyle: { color: t.axis, fontSize: 11 } },
    xAxis: { type: "category", data: vers.value.map((v) => v.version), ...baseAxis(t), splitLine: { show: false }, axisLabel: { color: t.axis, fontWeight: 600 } },
    yAxis: { type: "value", min: 0, max: 100, ...baseAxis(t), axisLabel: { color: t.axis, formatter: "{value}%" } },
    series: dims.value.slice(0, 6).map((d, i) => ({
      name: d,
      type: "line",
      symbol: "circle",
      symbolSize: 7,
      lineStyle: { width: 2.2 },
      itemStyle: { color: t.palette[i % t.palette.length] },
      data: vers.value.map((v) => (v.details?.dimensions?.[d] ?? 0) * 100),
    })),
  };
});

const radarOption = computed(() => {
  const t = getChartTheme();
  return {
    tooltip: { ...baseTooltip(t) },
    legend: { top: 0, textStyle: { color: t.axis, fontSize: 11 } },
    radar: {
      indicator: dims.value.map((d) => ({ name: d, max: 100 })),
      axisName: { color: t.axis, fontSize: 11 },
      splitLine: { lineStyle: { color: t.line, opacity: 0.5 } },
      splitArea: { show: false },
      axisLine: { lineStyle: { color: t.line } },
    },
    series: [
      {
        type: "radar",
        symbolSize: 5,
        data: vers.value.map((v, i) => ({
          name: v.version,
          value: dims.value.map((d) => (v.details?.dimensions?.[d] ?? 0) * 100),
          lineStyle: { color: t.palette[i % t.palette.length], width: 2 },
          itemStyle: { color: t.palette[i % t.palette.length] },
          areaStyle: { opacity: 0.08 },
        })),
      },
    ],
  };
});

const barOption = computed(() => {
  const t = getChartTheme();
  return {
    grid: { left: 6, right: 14, top: 28, bottom: 4, containLabel: true },
    tooltip: { trigger: "axis", ...baseTooltip(t), valueFormatter: (v: number) => `${v}%` },
    xAxis: { type: "category", data: vers.value.map((v) => v.version), ...baseAxis(t), splitLine: { show: false }, axisLabel: { color: t.axis } },
    yAxis: { type: "value", min: 0, max: 100, ...baseAxis(t), axisLabel: { color: t.axis, formatter: "{value}%" } },
    series: [
      {
        name: "总体通过率",
        type: "bar",
        barWidth: 26,
        itemStyle: { color: t.palette[0], borderRadius: [3, 3, 0, 0] },
        data: vers.value.map((v) => (v.details?.overall ?? 0) * 100),
      },
    ],
  };
});

function pp(v: number | null | null): string {
  return v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`;
}
function pd(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return `${v >= 0 ? "▲ +" : "▼ "}${(v * 100).toFixed(1)}pp`;
}
</script>

<template>
  <div class="wrap">
    <PageHead title="质量大屏" crumb="版本对比视角：目标版本 vs 基线版本 · 劣化检测建议阻断发布">
      <template #right><button class="btn" :disabled="loading" @click="refreshBoard">↻ 刷新</button>
        <button class="btn" @click="$router.push('/functional/vresults')">版本结果库 →</button></template>
    </PageHead>

    <CardPanel v-if="!models.length || !versions.length">
      <EmptyState>后端暂无归档 —— 功能任务 spec 带 version 执行后自动归档</EmptyState>
        </CardPanel>
    <template v-else>
      <CardPanel>
        <div class="toolbar">
          <span class="pginfo">模型</span>
          <span
            v-for="m in models"
            :key="m"
            class="chip"
            :class="{ on: model === m }"
            style="cursor: pointer"
            @click="model = m"
          >{{ m }}</span>
          <span class="gap"></span>
          <span class="fitem">目标版本
            <select v-model="target" class="in" style="width: auto">
              <option v-for="v in versions" :key="v" :value="v">{{ v }}</option>
            </select>
          </span>
          <span class="fitem">基线版本
            <select v-model="baseline" class="in" style="width: auto">
              <option v-for="v in versions" :key="v" :value="v">{{ v }}</option>
            </select>
          </span>
        </div>
            </CardPanel>

      <section v-if="board" class="stats">
        <div class="stat s-ok">
          <div class="lab">总体通过率</div>
          <div class="val num">{{ pp(board.kpi.target_overall) }}</div>
          <div class="foot"><span :style="{ color: (board.kpi.delta ?? 0) >= 0 ? 'var(--ok)' : 'var(--bad)' }">{{ pd(board.kpi.delta) }} vs {{ baseline }}</span></div>
        </div>
        <div class="stat s-bad">
          <div class="lab">劣化维度</div>
          <div class="val num">{{ board.kpi.degraded }}</div>
          <div class="foot"><span>▼ 较基线下降</span></div>
        </div>
        <div class="stat s-ac">
          <div class="lab">优化维度</div>
          <div class="val num">{{ board.kpi.improved }}</div>
          <div class="foot"><span>▲ 较基线提升</span></div>
        </div>
        <div class="stat s-run">
          <div class="lab">评估维度 / 子用例</div>
          <div class="val num">{{ board.kpi.dimensions }} / {{ board.dimensions[0]?.cases ?? "?" }}</div>
          <div class="foot"><span>新增 {{ board.kpi.added ?? 0 }} · 缺失 {{ board.kpi.missing ?? 0 }}</span></div>
        </div>
      </section>

      <CardPanel v-if="board" title="维度 × 版本矩阵">
        <template #extra><span class="sub">{{ baseline }}（基线）→ {{ target }}（目标）</span></template>   <table>
          <thead>
            <tr><th>评估维度（场景）</th><th>{{ baseline }}（基线）</th><th>{{ target }}</th><th>较基线 Δ</th><th>判定</th></tr>
          </thead>
          <tbody>
            <tr v-for="d in board.dimensions" :key="d.scenario">
              <td class="mono" style="font-size: 12px">{{ d.scenario }}</td>
              <td><ScoreBar v-if="d.baseline !== null" :rate="d.baseline" /><span v-else class="faint">—</span></td>
              <td><ScoreBar v-if="d.target !== null" :rate="d.target" /><span v-else class="faint">—</span></td>
              <td class="num mono" :style="{ color: d.verdict === '劣化' ? 'var(--bad)' : d.verdict === '达标' ? 'var(--ok)' : 'var(--tx3)' }">
                {{ d.delta === null ? "—" : pd(d.delta) }}
              </td>
              <td>
                <span class="lamp" :class="d.verdict === '劣化' ? 'bad' : d.verdict === '达标' ? 'ok' : 'idle'"><i></i>{{ d.verdict }}</span>
              </td>
            </tr>
          </tbody>
        </table>
            </CardPanel>

      <CardPanel v-if="board" title="劣化检测汇报">
        <template #extra><span class="sub">劣化维度建议阻断发布并回溯变更</span></template>   <div style="padding: 14px; display: flex; flex-direction: column; gap: 8px">
          <template v-if="degraded.length">
            <div v-for="d in degraded" :key="d.scenario" class="verdict-card bad">
              <div class="mono" style="font-size: 12.5px; color: var(--bad)">
                ✕ {{ d.scenario }}（▼ {{ (Math.abs(d.delta ?? 0) * 100).toFixed(1) }}pp）
              </div>
              <div class="dim" style="font-size: 12.5px; margin-top: 4px">
                {{ pp(d.baseline) }} → {{ pp(d.target) }} —— 建议阻断发布并回溯变更
              </div>
            </div>
          </template>
          <div v-else class="verdict-card ok">✓ 无劣化维度</div>
          <div class="dim" style="font-size: 12.5px">
            总体 {{ pp(board.kpi.target_overall) }}（{{ pd(board.kpi.delta) }} vs {{ baseline }}）
            · 劣化 {{ board.kpi.degraded }} · 优化 {{ board.kpi.improved }}
            · 新增 {{ board.kpi.added ?? 0 }} · 缺失 {{ board.kpi.missing ?? 0 }}
          </div>
        </div>
            </CardPanel>

      <CardPanel style="margin-bottom: 0">
        <div class="board-charts">
          <div class="chart-card full"><h4>维度趋势（各维度跨版本）</h4><EChart :option="trendOption" height="240px" /></div>
          <div class="chart-card"><h4>多版本雷达（维度覆盖）</h4><EChart :option="radarOption" height="260px" /></div>
          <div class="chart-card"><h4>各版本总体通过率</h4><EChart :option="barOption" height="260px" /></div>
        </div>
            </CardPanel>
    </template>
  </div>
</template>
