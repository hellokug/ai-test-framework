<script setup lang="ts">
/** 精度详情页「子集结果统计」卡：多子集基准（bfcl_v4/ceval 等）的子集级得分表。
 * 数据源 run.details.subsets（evalscope collect 从报告 metrics[].categories[]
 * .subsets[] 提取，仅多子集基准非空）。聚合子集（基准官方口径加权合成的综合分，
 * 如 bfcl_v4 的 agentic/overall）排单项之后、加粗带「综合」徽标；子集概念说明
 * 直接写在卡内脚注（给不熟悉子集概念的人看）。 */
import { computed } from "vue";
import type { SubsetStat } from "../types";
import CardPanel from "./CardPanel.vue";

const props = defineProps<{ subsets: Record<string, SubsetStat[]> | undefined }>();

/** 展平行：按数据集展平，单项子集在前（保持报告原始顺序）、聚合子集垫后 */
const rows = computed(() => {
  const out: (SubsetStat & { dataset: string })[] = [];
  for (const [ds, list] of Object.entries(props.subsets || {})) {
    const raw = list.filter((s) => !s.aggregate);
    const agg = list.filter((s) => s.aggregate);
    for (const s of [...raw, ...agg]) out.push({ ...s, dataset: ds });
  }
  return out;
});
const multiMetric = computed(() => new Set(rows.value.map((r) => r.metric)).size > 1);
</script>

<template>
  <CardPanel title="子集结果统计">
    <template #extra><span class="sub">多子集基准按能力/题型拆分的分组得分 · 数据源 run.details.subsets</span></template>
    <table>
      <thead>
        <tr><th>子集</th><th v-if="multiMetric">指标</th><th>样本数</th><th>得分</th></tr>
      </thead>
      <tbody>
        <tr
          v-for="r in rows"
          :key="r.dataset + r.metric + r.name"
          :style="{ fontWeight: r.aggregate ? 650 : 400 }"
        >
          <td class="mono">
            {{ r.name }}
            <span v-if="r.aggregate" class="agg-badge">综合</span>
          </td>
          <td v-if="multiMetric" class="dim">{{ r.metric }}</td>
          <td class="num">{{ r.num || "—" }}</td>
          <td class="num mono">{{ r.score }}</td>
        </tr>
      </tbody>
    </table>
    <div class="ss-note">
      <b>什么是「子集」？</b>
      多子集基准把整个评测集按能力或题型拆成若干组，每组独立计分（如 bfcl_v4 按
      simple / live / multi_turn / memory / web_search 等能力线拆分，ceval 按 52
      个学科拆分）；总分是这些子集按基准官方口径加权合成的结果。标「综合」的行不是
      独立样本组，而是基准自身把相关子集加权合成的综合分（如 bfcl_v4 的
      agentic / overall），用于对照官方榜单口径。
    </div>
    </CardPanel>
</template>

<style scoped>
.agg-badge {
  display: inline-block;
  margin-left: 6px;
  padding: 1px 7px;
  font-size: 11px;
  font-weight: 600;
  color: var(--ac);
  border: 1px solid color-mix(in srgb, var(--ac) 45%, transparent);
  border-radius: 999px;
  vertical-align: 1px;
}
.ss-note {
  padding: 10px 14px 14px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--tx2);
}
.ss-note b { color: var(--tx); margin-right: 6px; }
</style>
