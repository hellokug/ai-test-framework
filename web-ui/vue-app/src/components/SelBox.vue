<script setup lang="ts">
/**
 * SelBox —— 应用风格下拉（替代规则行原生 select）：
 * 收起态与 .in 输入件同观感（复用 .in 类），展开态为 Teleport-to-body 的主题面板
 * （抽屉 transform 动画是 fixed 包含块，面板留在抽屉内会被按抽屉坐标偏移——
 * 同 ColSettings 2026-11-21 坑）。展开弹层因此可完全主题化，原生 select 弹层
 * 是 OS 渲染 CSS 管不到。v-model: string；options: {value, label}[]。
 */
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

defineOptions({ name: "SelBox" });
const props = defineProps<{
  modelValue: string;
  options: { value: string; label: string }[];
  width?: string;
  title?: string;
}>();
const emit = defineEmits<{ (e: "update:modelValue", v: string): void }>();

const open = ref(false);
const root = ref<HTMLElement | null>(null);
const panelStyle = ref<Record<string, string>>({});

const current = computed(() => props.options.find((o) => o.value === props.modelValue));

function place() {
  const el = root.value;
  if (!el) return;
  const r = el.getBoundingClientRect();
  panelStyle.value = {
    left: `${Math.round(r.left)}px`,
    top: `${Math.round(r.bottom + 4)}px`,
    minWidth: `${Math.round(r.width)}px`,
  };
}

function toggle() {
  if (!open.value) place();
  open.value = !open.value;
}

function pick(v: string) {
  emit("update:modelValue", v);
  open.value = false;
}

function onDocMousedown(e: MouseEvent) {
  const t = e.target as Node | null;
  if (!t) return;
  if (root.value?.contains(t)) return;
  if (t instanceof Element && t.closest(".selbox-panel")) return;
  open.value = false;
}

function onKey(e: KeyboardEvent) {
  if (e.key === "Escape") open.value = false;
}

// 面板开着时跟随滚动重定位（capture 才能收到抽屉内层容器的滚动）——fixed 面板不随文档滚
function onScroll() {
  if (open.value) place();
}

onMounted(() => {
  document.addEventListener("mousedown", onDocMousedown);
  document.addEventListener("keydown", onKey);
  document.addEventListener("scroll", onScroll, true);
});
onBeforeUnmount(() => {
  document.removeEventListener("mousedown", onDocMousedown);
  document.removeEventListener("keydown", onKey);
  document.removeEventListener("scroll", onScroll, true);
});
</script>

<template>
  <span ref="root" class="selbox" :style="{ width: width || '132px' }">
    <button type="button" class="in selbox-trigger" :title="title" @click="toggle">
      <span class="selbox-label">{{ current?.label || "—" }}</span>
      <i class="selbox-chev" aria-hidden="true"></i>
    </button>
    <Teleport to="body">
      <div v-if="open" class="selbox-panel" :style="panelStyle" role="listbox">
        <button
          v-for="o in options"
          :key="o.value"
          type="button"
          role="option"
          class="selbox-opt"
          :class="{ on: o.value === modelValue }"
          :aria-selected="o.value === modelValue"
          @click="pick(o.value)"
        >{{ o.label }}</button>
      </div>
    </Teleport>
  </span>
</template>

<style scoped>
.selbox { display: inline-block; position: relative; height: 30px; vertical-align: middle; }
.selbox-trigger {
  width: 100%; display: inline-flex; align-items: center; justify-content: space-between;
  gap: 8px; cursor: pointer; text-align: left; padding-right: 9px;
}
.selbox-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* 主题化小箭头：clip-path 三角，颜色跟 CSS 变量（data-URI SVG 做不到随主题变色） */
.selbox-chev {
  width: 9px; height: 6px; flex: none;
  background: var(--tx3);
  clip-path: polygon(0 0, 100% 0, 50% 100%);
}
.selbox-panel {
  position: fixed; z-index: 95; padding: 4px; border-radius: 8px;
  border: 1px solid var(--line2); background: var(--bg0);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45);
  display: flex; flex-direction: column; gap: 2px;
}
.selbox-opt {
  border: 0; background: transparent; color: var(--tx2); cursor: pointer;
  font: 500 12px var(--disp); text-align: left; padding: 6px 9px; border-radius: 6px;
  white-space: nowrap;
}
.selbox-opt:hover { background: var(--hov); color: var(--tx); }
.selbox-opt.on {
  color: color-mix(in srgb, var(--ac) 75%, var(--tx));
  background: color-mix(in srgb, var(--ac) 10%, transparent);
}
</style>
