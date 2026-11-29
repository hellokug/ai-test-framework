<script setup lang="ts">
/** 性能数据集页（对齐 v1 perf2 datasets 页）：生成物表（场景/来源/版本 seed/stats/
 * 产物/生成时间 + 克隆配置）+ 生成器抽屉（校验干跑/生成落盘）+「新建压测」入口。 */
import { onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { mockPerfDatasets } from "../data/mock";
import { setNavCount } from "../stores/counts";
import { toast } from "../stores/toast";
import type { PerfDataset } from "../types";
import { shortTime } from "../utils/format";
import PerfGenDrawer from "../components/PerfGenDrawer.vue";
import PerfFormDrawer from "../components/PerfFormDrawer.vue";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
import EmptyState from "../components/EmptyState.vue";

const items = ref<PerfDataset[]>([]);
const loading = ref(true);
const genOpen = ref(false);
const taskDrawer = ref<{} | null>(null);

async function load(): Promise<void> {
  if (live.value) {
    const data = await P.listPerfDatasets();
    items.value = data.items;
    setNavCount("perf:datasets", data.count);
  } else {
    items.value = mockPerfDatasets().items;
    setNavCount("perf:datasets", items.value.length);
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`生成物清单加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

function sceneName(file: string): string {
  return file.replace(/-\d{8}-\d{6}\.jsonl$/i, "");
}
function statsText(d: PerfDataset): string {
  const st = d.stats;
  if (!st) return "—";
  const buckets = Object.entries(st.buckets || {}).map(([k, v]) => `${k}×${v}`).join("/");
  return `${st.count ?? "?"} 条 · 桶 ${buckets || "—"} · 共享 ${st.shared_ratio ?? 0}${st.output_tokens ? ` · 输出 ${st.output_tokens}` : ""}`;
}
</script>

<template>
  <div class="wrap">
    <PageHead title="性能数据集" crumb="长度分布 + 前缀共享率 + 到达间隔的负载特征 · 同 seed 逐字节可复现 · 两引擎共用">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn" @click="live ? (taskDrawer = {}) : toast('该操作需 live 模式（后端启动后）可用', true)">＋ 新建压测</button>
        <button class="btn primary" @click="live ? (genOpen = true) : toast('该操作需 live 模式（后端启动后）可用', true)">生成场景数据集</button></template>
    </PageHead>
    <CardPanel>
      <table>
        <thead><tr><th>场景</th><th>来源</th><th>版本</th><th>stats</th><th>产物</th><th>生成时间</th><th style="text-align: right">操作</th></tr></thead>
        <tbody>
 <EmptyState v-if="!items.length" colspan="7">{{ loading ? "加载中…" : "还没有生成物 —— 点右上角「生成场景数据集」" }}</EmptyState>
          <tr v-for="d in items" :key="d.file">
            <td><b class="mono">{{ sceneName(d.file) }}</b></td>
            <td><span class="tag">generated</span></td>
            <td class="mono dim">seed{{ d.stats?.seed ?? "?" }}</td>
            <td class="dim" style="white-space: normal">{{ statsText(d) }}</td>
            <td class="mono faint" style="font-size: 11px">{{ d.path || d.file }}</td>
            <td class="dim">{{ shortTime(d.created_at) || "—" }}</td>
            <td style="text-align: right"><span class="faint" style="font-size: 11px">克隆配置见生成器（v1 同口径）</span></td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ items.length }} 个生成物（domain=perf · datasets）</div>
        </CardPanel>
  </div>
  <PerfGenDrawer v-if="genOpen" @close="genOpen = false" @saved="load" />
  <PerfFormDrawer v-if="taskDrawer" mode="new" :task="null" @close="taskDrawer = null" />
</template>
