<script setup lang="ts">
/** 数据集选择器（对齐 v1 ds-picker）：evalscope 基准目录搜索（FilterSearchBox
 * 共享模板：点击选 基准名/指标 条件）+ 标签筛选 + 勾选清单（名称/指标/few-shot/
 * 子集数）。选中集 v-model:selected（基准名数组）。 */
import { computed, ref } from "vue";
import type { BenchmarkEntry } from "../types";
import FilterSearchBox from "./FilterSearchBox.vue";
import { hit } from "../utils/search";
import type { FilterField } from "../utils/search";
import EmptyState from "./EmptyState.vue";

const props = defineProps<{ items: BenchmarkEntry[] }>();
const selected = defineModel<string[]>({ default: () => [] });

const kw = ref("");
const vals = ref<Record<string, string>>({});
const tag = ref("");

/** 搜索框筛选项：基准名（name + pretty_name）/ 指标 */
const FIELDS: FilterField[] = [
  { key: "name", label: "基准名", ph: "基准名包含…" },
  { key: "metrics", label: "指标", ph: "指标包含，如 accuracy" },
];

const tags = computed(() => [...new Set(props.items.flatMap((b) => b.tags || []))].slice(0, 14));

const filtered = computed(() =>
  props.items.filter((b) => {
    const metrics = b.metrics || [];
    return (
      hit(vals.value.name, b.name, b.pretty_name) &&
      hit(vals.value.metrics, ...metrics) &&
      hit(kw.value, b.name, b.pretty_name, ...metrics)
    );
  }),
);

function toggle(name: string): void {
  selected.value = selected.value.includes(name)
    ? selected.value.filter((x) => x !== name)
    : [...selected.value, name];
}
</script>

<template>
  <div class="ds-pick">
    <div class="ds-pick-filters">
      <FilterSearchBox v-model:kw="kw" v-model:vals="vals" :fields="FIELDS" kw-ph="搜索基准名 / 指标 / 别名…" />
      <span
        class="chip"
        :class="{ on: !tag }"
        style="cursor: pointer"
        @click="tag = ''"
      >全部标签</span>
      <span
        v-for="t in tags"
        :key="t"
        class="chip"
        :class="{ on: tag === t }"
        style="cursor: pointer"
        @click="tag = t"
      >{{ t }}</span>
    </div>
    <div class="ds-pick-list">
      <EmptyState v-if="!items.length">基准目录为空（后端未装 evalscope 引擎或加载失败）</EmptyState>
      <div
        v-for="b in filtered"
        :key="b.name"
        class="ds-row"
        :class="{ on: selected.includes(b.name) }"
        @click="toggle(b.name)"
      >
        <span class="cb" :class="{ on: selected.includes(b.name) }">✓</span>
        <span class="ds-name">
          <b>{{ b.name }}</b> <span class="faint">{{ b.pretty_name }}</span>
        </span>
        <span class="ds-meta">
          {{ (b.metrics || []).join("/") }}{{ b.few_shot_num ? ` · few-shot ${b.few_shot_num}` : "" }}
          {{ b.subsets && b.subsets.length ? ` · ${b.subsets.length} 子集` : "" }}
        </span>
        <span class="ds-tags">
          <span v-for="t in (b.tags || []).slice(0, 3)" :key="t" class="tag">{{ t }}</span>
        </span>
      </div>
      <EmptyState v-if="items.length && !filtered.length">无匹配基准</EmptyState>
    </div>
    <div class="pginfo">
      已选 <b>{{ selected.length }}</b> 个数据集<span v-if="selected.length">：{{ selected.join("、") }}</span>
      <span class="faint">（tools.datasets，多选时每子集抽样作用于每个数据集）</span>
    </div>
  </div>
</template>

<style scoped>
/* FilterSearchBox 多根不透传 attrs：搜索壳撑满筛选行剩余宽度（原 input flex:1 同款） */
.ds-pick-filters :deep(.fsrch) { flex: 1; min-width: 240px; }
</style>
