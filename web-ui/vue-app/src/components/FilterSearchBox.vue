<script setup lang="ts">
/** 搜索框共享模板（全应用搜索框统一形态；owner 2026-11-28 确认）：点击搜索框弹
 * 筛选项菜单，选中生成 token 输值；kw 作通用关键词全字段兜底。fields=[] 时退化为
 * 纯搜索壳（无菜单，服务端单关键词查询用）。配套过滤工具 utils/search.ts（hit()，
 * 条件空串=未启用放行）。新建搜索框一律用本组件，禁止手写裸 input。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { FilterField } from "../utils/search";

const props = defineProps<{
  /** 菜单可选筛选项；空数组 = 纯搜索壳（无菜单） */
  fields?: FilterField[];
  /** 限定暴露的字段 key（域不支持的字段别暴露成死条件）；缺省全量 */
  conds?: string[];
  /** 通用关键词 placeholder */
  kwPh?: string;
}>();

const kw = defineModel<string>("kw", { default: "" });
/** 字段条件值表：key → value；空串 = 未启用 */
const vals = defineModel<Record<string, string>>("vals", { default: () => ({}) });
const emit = defineEmits<{ enter: [] }>();

const enabledFields = computed(() =>
  (props.fields || []).filter((f) => !props.conds || props.conds.includes(f.key)));
const remainFields = computed(() => enabledFields.value.filter((f) => !added.value.has(f.key)));

const advOpen = ref(false);
/** 已添加（token 可见）字段集合；与值是否为空解耦（token 挂上即可反复改值） */
const added = ref<Set<string>>(new Set());

/** 非空 vals → added 同步（程序化预填时 token 自动挂上；只加不删，删 token 走 removeField） */
function syncAdded(): void {
  for (const [k, v] of Object.entries(vals.value)) {
    if (v) added.value = new Set(added.value).add(k);
  }
}
watch(vals, syncAdded, { immediate: true, deep: true });

function addField(key: string): void {
  added.value = new Set(added.value).add(key);
  advOpen.value = false;
}
/** 删 token：从 added 摘除并清值（vals[key] 空串 = 条件未启用，页面 hit() 放行） */
function removeField(key: string): void {
  const next = new Set(added.value);
  next.delete(key);
  added.value = next;
  vals.value = { ...vals.value, [key]: "" };
}
/** token 输值：整体替换 vals 记录触发 update:vals（顺手保证 token 挂着） */
function setVal(key: string, v: string): void {
  added.value = new Set(added.value).add(key);
  vals.value = { ...vals.value, [key]: v };
}

/** fields 为空的纯壳不弹菜单 */
function openMenu(): void {
  if (enabledFields.value.length) advOpen.value = true;
}

function onDocClick(): void {
  advOpen.value = false;
}
// RISK: 全局 document 监听成对增删（click 收菜单）；壳 @click.stop 开菜单（阻止冒泡
// 到 document，否则刚开的菜单被同一击关闭），菜单项 @click.stop 选中后收起（阻止
// 冒泡回搜索框又被重新打开）。Esc 收起挂在输入框自身（@keydown.esc，聚焦输入时生效）。
onMounted(() => document.addEventListener("click", onDocClick));
onBeforeUnmount(() => document.removeEventListener("click", onDocClick));
</script>

<template>
  <div class="fsrch" title="点击选筛选项；输入关键字搜索" @click.stop="openMenu">
    <span class="fsrch-ico">🔍</span>
    <input v-model="kw" :placeholder="kwPh || '搜索…'" @keydown.enter="emit('enter')" @keydown.esc="advOpen = false" />
    <div v-if="advOpen" class="fsrch-menu">
      <button
        v-for="f in remainFields"
        :key="f.key"
        class="fsrch-menu-item"
        @click.stop="addField(f.key)"
      >
        {{ f.label }}
      </button>
      <div v-if="!remainFields.length" class="fsrch-none">条件都已添加</div>
    </div>
  </div>
  <template v-for="f in enabledFields" :key="f.key">
    <div v-if="added.has(f.key)" class="ftoken">
      <span class="k">{{ f.label }}</span>
      <input
        :value="vals[f.key] ?? ''"
        :placeholder="f.ph || `按${f.label}…`"
        @input="setVal(f.key, ($event.target as HTMLInputElement).value)"
        @keydown.enter="emit('enter')"
        @keydown.esc="advOpen = false"
      />
      <span class="x" title="移除该条件" @click="removeField(f.key)">×</span>
    </div>
  </template>
</template>
