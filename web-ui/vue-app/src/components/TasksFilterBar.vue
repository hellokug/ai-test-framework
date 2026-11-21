<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import type { TaskStatus } from "../types";

/** 表格工具栏（搜索左置 + 常用下拉 + 高级条件）：
 * 左上角搜索框，搜索框尾部「＋条件」选非常用筛选条件、生成 token 输 value；
 * 常用筛选（状态带计数 / 目标模型）做成下拉紧跟其后；右上角 slot 放表格级操作
 * （如 ColSettings ⚙）。 */
const status = defineModel<"all" | TaskStatus>("status", { default: "all" });
const model = defineModel<string>("model", { default: "all" });
const kw = defineModel<string>("kw", { default: "" });
/** 高级条件 token：空串 = 该条件未生效 */
const owner = defineModel<string>("owner", { default: "" });
const ver = defineModel<string>("ver", { default: "" });

defineProps<{
  counts: Record<string, number>;
  models: string[];
}>();

/** 状态下拉语义对齐原 chips：全部/已完成/执行异常/进行中（其余状态归「全部」） */
const statusOpts: { key: "all" | TaskStatus; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "succeeded", label: "已完成" },
  { key: "failed", label: "执行异常" },
  { key: "running", label: "进行中" },
];

/** 非常用筛选条件注册表（「＋条件」菜单；key 对应上方 defineModel 字段名） */
const ADV_CONDS: Array<{ key: "owner" | "ver"; label: string; ph: string }> = [
  { key: "owner", label: "执行人", ph: "执行人包含…" },
  { key: "ver", label: "被测版本", ph: "版本包含，如 v1.3" },
];

const advOpen = ref(false);
/** 已添加的条件（token 可见即可反复编辑 value；与 value 是否为空解耦） */
const added = ref<Set<"owner" | "ver">>(new Set());
const remainConds = computed(() => ADV_CONDS.filter((c) => !added.value.has(c.key)));

function addCond(key: "owner" | "ver"): void {
  added.value = new Set(added.value).add(key);
  advOpen.value = false;
}
function removeCond(key: "owner" | "ver"): void {
  const next = new Set(added.value);
  next.delete(key);
  added.value = next;
  if (key === "owner") owner.value = "";
  else ver.value = "";
}

function onDocClick(): void {
  advOpen.value = false;
}
// RISK: 全局 document 监听成对增删，搜索框外点击统一收起条件菜单
onMounted(() => document.addEventListener("click", onDocClick));
onBeforeUnmount(() => document.removeEventListener("click", onDocClick));
</script>

<template>
  <div class="toolbar filterbar">
    <div class="fsrch" @click.stop>
      <span class="fsrch-ico">🔍</span>
      <input v-model="kw" placeholder="搜索：名称 / ID / 模型…" />
      <button class="fsrch-add" title="添加筛选条件（选条件 → 输入值）" @click="advOpen = !advOpen">
        ＋条件
      </button>
      <div v-if="advOpen" class="fsrch-menu">
        <button
          v-for="c in remainConds"
          :key="c.key"
          class="fsrch-menu-item"
          @click="addCond(c.key)"
        >
          {{ c.label }}
        </button>
        <div v-if="!remainConds.length" class="fsrch-none">条件都已添加</div>
      </div>
    </div>
    <template v-for="c in ADV_CONDS" :key="c.key">
      <div v-if="added.has(c.key)" class="ftoken">
        <span class="k">{{ c.label }}</span>
        <input v-if="c.key === 'owner'" v-model="owner" :placeholder="c.ph" />
        <input v-else v-model="ver" :placeholder="c.ph" />
        <span class="x" title="移除该条件" @click="removeCond(c.key)">×</span>
      </div>
    </template>
    <select v-model="status" class="in" title="状态筛选">
      <option v-for="s in statusOpts" :key="s.key" :value="s.key">
        {{ s.label }}{{ counts[s.key] !== undefined ? `（${counts[s.key]}）` : "" }}
      </option>
    </select>
    <select v-model="model" class="in" title="目标模型筛选" style="width: auto; min-width: 132px">
      <option value="all">全部模型</option>
      <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
    </select>
    <span class="gap"></span>
    <slot></slot>
  </div>
</template>
