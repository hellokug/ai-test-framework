<script setup lang="ts">
import type { TaskStatus } from "../types";

const status = defineModel<"all" | TaskStatus>("status", { default: "all" });
const owner = defineModel<string>("owner", { default: "all" });
const model = defineModel<string>("model", { default: "all" });
const kw = defineModel<string>("kw", { default: "" });

defineProps<{
  counts: Record<string, number>;
  owners: string[];
  models: string[];
}>();

/** chips 语义对齐 v1 runsFilter：全部/已完成/执行异常/进行中（其余状态归「全部」） */
const chips: { key: "all" | TaskStatus; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "succeeded", label: "已完成" },
  { key: "failed", label: "执行异常" },
  { key: "running", label: "进行中" },
];
</script>

<template>
  <div class="toolbar filterbar">
    <span
      v-for="c in chips"
      :key="c.key"
      class="chip"
      :class="{ on: status === c.key }"
      @click="status = c.key"
    >
      {{ c.label }} <small v-if="counts[c.key] !== undefined" class="n">{{ counts[c.key] }}</small>
    </span>
    <span class="gap"></span>
    <label class="fitem">
      执行人
      <select v-model="owner" class="in">
        <option value="all">全部执行人</option>
        <option v-for="o in owners" :key="o" :value="o">{{ o }}</option>
      </select>
    </label>
    <select v-model="model" class="in" title="目标模型筛选">
      <option value="all">全部目标模型</option>
      <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
    </select>
    <input v-model="kw" class="in" placeholder="按名称 / ID / 模型…" />
  </div>
</template>
