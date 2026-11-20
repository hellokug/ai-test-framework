<script setup lang="ts">
/** 数据集选择器（对齐 v1 ds-picker）：evalscope 基准目录模糊搜索 + 标签筛选 +
 * 勾选清单（名称/指标/few-shot/子集数）。选中集 v-model:selected（基准名数组）。 */
import { computed, ref } from "vue";
import type { BenchmarkEntry } from "../types";

const props = defineProps<{ items: BenchmarkEntry[] }>();
const selected = defineModel<string[]>({ default: () => [] });

const kw = ref("");
const tag = ref("");

const tags = computed(() => [...new Set(props.items.flatMap((b) => b.tags || []))].slice(0, 14));

const kwLower = computed(() => kw.value.trim().toLowerCase());
const filtered = computed(() =>
  props.items.filter((b) => {
    const hitKw =
      !kwLower.value ||
      `${b.name} ${b.pretty_name || ""} ${(b.metrics || []).join(" ")}`.toLowerCase().includes(kwLower.value);
    const hitTag = !tag.value || (b.tags || []).includes(tag.value);
    return hitKw && hitTag;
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
      <input v-model="kw" class="in" style="flex: 1; min-width: 200px" placeholder="搜索基准名 / 指标 / 别名…" />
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
      <div v-if="!items.length" class="empty">基准目录为空（后端未装 evalscope 引擎或加载失败）</div>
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
      <div v-if="items.length && !filtered.length" class="empty">无匹配基准</div>
    </div>
    <div class="pginfo">
      已选 <b>{{ selected.length }}</b> 个数据集<span v-if="selected.length">：{{ selected.join("、") }}</span>
      <span class="faint">（tools.datasets，多选时每子集抽样作用于每个数据集）</span>
    </div>
  </div>
</template>
