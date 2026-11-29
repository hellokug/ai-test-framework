<script setup lang="ts">
/** 版本结果库页（对齐 v1 functional2 vresults 页 + api32 wireResults）：
 * 版本 chips 过滤 + 归档表（版本/模型/来源 run/规模/总体通过率/维度明细/归档时间）
 * +「大屏」跳转质量大屏（带 model/target 查询参数）。 */
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockVersionResults } from "../data/mock";
import { setNavCount } from "../stores/counts";
import { toast } from "../stores/toast";
import { shortTime } from "../utils/format";
import type { VersionResult } from "../types";
import ScoreBar from "../components/ScoreBar.vue";
import PageHead from "../components/PageHead.vue";
import EmptyState from "../components/EmptyState.vue";
import CardPanel from "../components/CardPanel.vue";

const router = useRouter();
const items = ref<VersionResult[]>([]);
const loading = ref(true);
const verFilter = ref("");

async function load(): Promise<void> {
  if (live.value) {
    const data = await F.listVersionResults();
    items.value = data.items;
    setNavCount("functional:vresults", data.count);
  } else {
    const data = mockVersionResults();
    items.value = data.items;
    setNavCount("functional:vresults", data.count);
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`版本结果加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

const versions = computed(() => {
  const seen: string[] = [];
  for (const it of items.value) if (!seen.includes(it.version)) seen.push(it.version);
  return seen;
});
const counts = computed(() => {
  const c: Record<string, number> = {};
  for (const it of items.value) c[it.version] = (c[it.version] || 0) + 1;
  return c;
});
const filtered = computed(() =>
  items.value.filter((v) => !verFilter.value || v.version === verFilter.value),
);

function openBoard(v: VersionResult): void {
  void router.push({ path: "/functional/board", query: { model: v.model, target: v.version } });
}
function dimsOf(v: VersionResult): string {
  return (
    Object.entries(v.details?.dimensions || {})
      .map(([k, x]) => `${k} ${x === null ? "—" : `${(x * 100).toFixed(1)}%`}`)
      .join(" · ") || "—"
  );
}
</script>

<template>
  <div class="wrap">
    <PageHead title="版本结果库" crumb="功能任务 spec 带 version 执行后自动归档 · 分析口径只读本库">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn" @click="router.push('/functional/board')">质量大屏 →</button></template>
    </PageHead>
    <CardPanel>
      <div class="toolbar">
        <span class="pginfo">版本</span>
        <span class="chip" :class="{ on: !verFilter }" style="cursor: pointer" @click="verFilter = ''">
          全部 <span class="n">{{ items.length }}</span>
        </span>
        <span
          v-for="v in versions"
          :key="v"
          class="chip"
          :class="{ on: verFilter === v }"
          style="cursor: pointer"
          @click="verFilter = v"
        >
          {{ v }} <span class="n">{{ counts[v] || 0 }}</span>
        </span>
      </div>
      <table>
        <thead>
          <tr>
            <th>版本</th><th>模型</th><th>来源 run</th><th>规模</th><th>总体通过率</th>
            <th>维度明细</th><th>归档时间</th><th style="text-align: right">操作</th>
          </tr>
        </thead>
        <tbody>
 <EmptyState v-if="!filtered.length" colspan="8">{{ loading ? "加载中…" : "后端暂无归档 —— 功能任务 spec 带 version 执行后自动归档" }}</EmptyState>
          <tr v-for="v in filtered" :key="`${v.model}/${v.version}`">
            <td class="mono">{{ v.version }}</td>
            <td class="dim">{{ v.model }}</td>
            <td class="dim">{{ v.details?.run_name || "—" }}</td>
            <td class="dim">{{ Object.keys(v.details?.dimensions || {}).length }} 维度 · {{ v.details?.cases ?? "?" }} 例</td>
            <td><ScoreBar :rate="v.details?.overall ?? null" /></td>
            <td class="dim mono" style="font-size: 11px; white-space: normal">{{ dimsOf(v) }}</td>
            <td class="dim">{{ shortTime(v.updated_at) || "—" }}</td>
            <td style="text-align: right">
              <button class="btn sm" @click="openBoard(v)">大屏</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">{{ live ? "真实后端" : "mock 演示" }} · 共 {{ filtered.length }} 条归档 · 分析口径只读本库</div>
        </CardPanel>
  </div>
</template>
