<script setup lang="ts">
import { computed } from "vue";
import type { TaskStatus } from "../types";
import FilterSearchBox from "./FilterSearchBox.vue";

/** 表格工具栏（常用筛选左置 + 搜索框点击选条件）：
 * 最左是常用筛选（状态带计数 / 目标模型）下拉，搜索框是 FilterSearchBox 共享模板
 * （点击弹条件菜单，执行人/被测版本 token 输值）；右上角 slot 放表格级操作（如 ColSettings ⚙）。 */
const status = defineModel<"all" | TaskStatus>("status", { default: "all" });
const model = defineModel<string>("model", { default: "all" });
const kw = defineModel<string>("kw", { default: "" });
/** 高级条件 token：空串 = 该条件未生效 */
const owner = defineModel<string>("owner", { default: "" });
const ver = defineModel<string>("ver", { default: "" });

defineProps<{
  counts: Record<string, number>;
  models: string[];
  /** 允许的高级条件（搜索框菜单项；域不支持的字段别暴露成死条件）；缺省全量 owner+ver */
  conds?: Array<"owner" | "ver">;
}>();

/** 状态下拉语义对齐原 chips：全部/已完成/执行异常/进行中（其余状态归「全部」） */
const statusOpts: { key: "all" | TaskStatus; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "succeeded", label: "已完成" },
  { key: "failed", label: "执行异常" },
  { key: "running", label: "进行中" },
];

/** 高级条件注册表（搜索框菜单项；key 对应 defineModel 字段名），透传给 FilterSearchBox */
const ADV_CONDS: Array<{ key: "owner" | "ver"; label: string; ph: string }> = [
  { key: "owner", label: "执行人", ph: "执行人包含…" },
  { key: "ver", label: "被测版本", ph: "版本包含，如 v1.3" },
];

/** vals ↔ owner/ver 双向包装（FilterSearchBox 的 vals 记录形状；空串 = 未生效） */
const vals = computed({
  get: () => ({ owner: owner.value, ver: ver.value }),
  set: (v) => {
    owner.value = v.owner ?? "";
    ver.value = v.ver ?? "";
  },
});
</script>

<template>
  <div class="toolbar filterbar">
    <select v-model="status" class="in" title="状态筛选">
      <option v-for="s in statusOpts" :key="s.key" :value="s.key">
        {{ s.label }}{{ counts[s.key] !== undefined ? `（${counts[s.key]}）` : "" }}
      </option>
    </select>
    <select v-model="model" class="in" title="目标模型筛选" style="width: auto; min-width: 132px">
      <option value="all">全部模型</option>
      <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
    </select>
    <FilterSearchBox v-model:kw="kw" v-model:vals="vals" :fields="ADV_CONDS" :conds="conds" />
    <span class="gap"></span>
    <slot></slot>
  </div>
</template>
