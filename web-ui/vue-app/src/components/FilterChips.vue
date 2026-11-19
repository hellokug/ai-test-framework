<script setup lang="ts">
import type { TaskStatus } from "../types";

type Filter = "all" | TaskStatus;
defineProps<{ modelValue: Filter; counts: Record<Filter, number> }>();
defineEmits<{ "update:modelValue": [f: Filter] }>();

const chips: { key: Filter; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "running", label: "运行中" },
  { key: "queued", label: "排队" },
  { key: "failed", label: "失败" },
  { key: "passed", label: "已通过" },
];
</script>

<template>
  <div class="toolbar">
    <div
      v-for="c in chips"
      :key="c.key"
      class="chip"
      :class="{ on: c.key === modelValue }"
      @click="$emit('update:modelValue', c.key)"
    >
      {{ c.label }} <span class="n">{{ counts[c.key] }}</span>
    </div>
    <div class="gap"></div>
    <div class="chip">我的任务</div>
  </div>
</template>
