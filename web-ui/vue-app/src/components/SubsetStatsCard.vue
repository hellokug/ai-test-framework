<script setup lang="ts">
/** 精度详情页「子集结果统计」卡：多子集基准（bfcl_v4/ceval 等）的子集级得分表。
 * 数据源 run.details.subsets（evalscope collect 从报告 metrics[].categories[]
 * .subsets[] 提取，仅多子集基准非空）。列：编号 | 子集 | (指标) | 样本数 | 得分 |
 * 说明（逐子集中文说明，BFCL v4 全集映射 + 未知名回落；卡内脚注 = 子集概念说明）。
 * 聚合子集（基准官方口径加权合成的综合分，如 bfcl_v4 的 AGENTIC/OVERALL）
 * 排单项之后、加粗带「综合」徽标。 */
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
/** 子集中文说明（BFCL v4 全集；键 = evalscope 报告实名，聚合子集全大写）。
 * 其他基准的子集在此补映射；未知名走 desc 回落。 */
const SUBSET_DESC: Record<string, string> = {
  simple_python: "Python 单函数调用",
  simple_java: "Java 单函数调用",
  simple_javascript: "JavaScript 单函数调用",
  multiple: "多候选选对函数调用",
  parallel: "一条指令并行多调用",
  parallel_multiple: "多候选并行调用",
  irrelevance: "无关样本，应拒绝调用",
  live_relevance: "真实场景相关性响应",
  live_irrelevance: "真实无关样本应拒绝",
  live_simple: "真实场景简单调用",
  live_multiple: "真实场景多候选选对",
  live_parallel: "真实场景并行多调用",
  live_parallel_multiple: "真实场景多候选并行",
  multi_turn_base: "多轮对话基础",
  multi_turn_miss_func: "多轮：目标函数缺失",
  multi_turn_miss_param: "多轮：函数参数不全",
  multi_turn_long_context: "多轮长上下文",
  memory_kv: "代理记忆：键值存取",
  memory_vector: "代理记忆：向量检索",
  memory_rec_sum: "代理记忆：会话摘要",
  web_search_base: "联网搜索基础",
  web_search_no_snippet: "联网搜索：无摘要线索",
};
const AGG_DESC: Record<string, string> = {
  AGENTIC: "综合：搜索+记忆（权重 40%）",
  MULTI_TURN: "综合：多轮四子集（权重 30%）",
  NON_LIVE: "综合：离线调用（权重 10%）",
  LIVE: "综合：真实调用（权重 10%）",
  HALLUCINATION: "综合：幻觉抵抗（权重 10%）",
  OVERALL: "官方总分（五类加权）",
};
/** 说明列取值：已知子集用映射（聚合名统一转大写查——报告实名大写、
 * 防版本差异），未知名回落（聚合=综合分，单项=能力组） */
const desc = (r: SubsetStat): string =>
  (r.aggregate ? AGG_DESC[r.name.toUpperCase()] : SUBSET_DESC[r.name])
  ?? (r.aggregate ? "基准官方合成的综合分" : "单项能力组");
</script>

<template>
  <CardPanel title="子集结果统计">
    <template #extra><span class="sub">多子集基准按能力/题型拆分的分组得分 · 数据源 run.details.subsets</span></template>
    <table>
      <thead>
        <tr><th>编号</th><th>子集</th><th v-if="multiMetric">指标</th><th>样本数</th><th>得分</th><th>说明</th></tr>
      </thead>
      <tbody>
        <tr
          v-for="(r, i) in rows"
          :key="r.dataset + r.metric + r.name"
          :style="{ fontWeight: r.aggregate ? 650 : 400 }"
        >
          <td class="num dim">{{ i + 1 }}</td>
          <td class="mono">
            {{ r.name }}
            <span v-if="r.aggregate" class="agg-badge">综合</span>
          </td>
          <td v-if="multiMetric" class="dim">{{ r.metric }}</td>
          <td class="num">{{ r.num || "—" }}</td>
          <td class="num mono">{{ r.score }}</td>
          <td class="dim">{{ desc(r) }}</td>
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
