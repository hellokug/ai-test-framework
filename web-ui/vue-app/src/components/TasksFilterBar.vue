<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import type { TaskStatus } from "../types";

/** 表格工具栏（常用筛选左置 + 搜索框点击选条件）：
 * 最左是常用筛选（状态带计数 / 目标模型）下拉，搜索框紧跟其后——点击搜索框直接弹出
 * 高级条件菜单（执行人/被测版本，选中生成 token 输 value），无需独立「＋条件」按钮；
 * 右上角 slot 放表格级操作（如 ColSettings ⚙）。 */
const status = defineModel<"all" | TaskStatus>("status", { default: "all" });
const model = defineModel<string>("model", { default: "all" });
const kw = defineModel<string>("kw", { default: "" });
/** 高级条件 token：空串 = 该条件未生效 */
const owner = defineModel<string>("owner", { default: "" });
const ver = defineModel<string>("ver", { default: "" });

const props = defineProps<{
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

/** 非常用筛选条件注册表（搜索框点击弹出的菜单；key 对应 defineModel 字段名） */
const ADV_CONDS: Array<{ key: "owner" | "ver"; label: string; ph: string }> = [
  { key: "owner", label: "执行人", ph: "执行人包含…" },
  { key: "ver", label: "被测版本", ph: "版本包含，如 v1.3" },
];

const advOpen = ref(false);
/** 已添加的条件（token 可见即可反复编辑 value；与 value 是否为空解耦） */
const added = ref<Set<"owner" | "ver">>(new Set());
/** 菜单候选 = conds 限定域支持的条件 − 已添加的 */
const enabledConds = computed(() => ADV_CONDS.filter((c) => !props.conds || props.conds.includes(c.key)));
const remainConds = computed(() => enabledConds.value.filter((c) => !added.value.has(c.key)));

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
// RISK: 全局 document 监听成对增删，组件外点击统一收起条件菜单；
// 搜索框自身 @click.stop 开菜单（阻止冒泡到 document，否则刚开的菜单被同一击关闭），
// 菜单项 @click.stop 选中后收起（阻止冒泡回搜索框又被重新打开）。
onMounted(() => document.addEventListener("click", onDocClick));
onBeforeUnmount(() => document.removeEventListener("click", onDocClick));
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
    <div class="fsrch" title="点击选筛选条件；输入关键字搜索" @click.stop="advOpen = true">
      <span class="fsrch-ico">🔍</span>
      <input v-model="kw" placeholder="搜索：名称 / ID / 模型…" />
      <div v-if="advOpen" class="fsrch-menu">
        <button
          v-for="c in remainConds"
          :key="c.key"
          class="fsrch-menu-item"
          @click.stop="addCond(c.key)"
        >
          {{ c.label }}
        </button>
        <div v-if="!remainConds.length" class="fsrch-none">条件都已添加</div>
      </div>
    </div>
    <template v-for="c in enabledConds" :key="c.key">
      <div v-if="added.has(c.key)" class="ftoken">
        <span class="k">{{ c.label }}</span>
        <input v-if="c.key === 'owner'" v-model="owner" :placeholder="c.ph" />
        <input v-else v-model="ver" :placeholder="c.ph" />
        <span class="x" title="移除该条件" @click="removeCond(c.key)">×</span>
      </div>
    </template>
    <span class="gap"></span>
    <slot></slot>
  </div>
</template>
