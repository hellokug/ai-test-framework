<script setup lang="ts">
/**
 * ComboBox —— 手填 + 主题候补面板的组合框（替代指标类 datalist input）：
 * 原生 datalist 弹层是 OS 渲染无法主题化，本组件用 Teleport-to-body 的圆角面板
 * （同 SelBox 的定位与滚动跟随方案），条目两行显示 value（mono）+ label；
 * 输入按包含匹配过滤，留空显示全量，自由手填始终允许（emit 原文）。
 * v-model: string；options: {value, label}[]。
 */
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

defineOptions({ name: "ComboBox" });
const props = defineProps<{
  modelValue: string;
  options: { value: string; label: string }[];
  placeholder?: string;
  title?: string;
  width?: string;
}>();
const emit = defineEmits<{ (e: "update:modelValue", v: string): void }>();

const open = ref(false);
const root = ref<HTMLElement | null>(null);
const panelStyle = ref<Record<string, string>>({});

const query = computed(() => props.modelValue.trim().toLowerCase());
const filtered = computed(() => {
  if (!query.value) return props.options;
  return props.options.filter(
    (o) => o.value.toLowerCase().includes(query.value) || o.label.toLowerCase().includes(query.value),
  );
});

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

function openPanel() {
  place();
  open.value = true;
}

function onInput(e: Event) {
  emit("update:modelValue", (e.target as HTMLInputElement).value);
  if (!open.value) openPanel();
}

function pick(v: string) {
  emit("update:modelValue", v);
  open.value = false;
}

function onDocMousedown(e: MouseEvent) {
  const t = e.target as Node | null;
  if (!t) return;
  if (root.value?.contains(t)) return;
  if (t instanceof Element && t.closest(".combo-panel")) return;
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
  <span ref="root" class="combobox" :style="width ? { width } : undefined">
    <input
      class="in mono combo-input"
      :value="modelValue"
      :placeholder="placeholder"
      :title="title"
      autocomplete="off"
      @input="onInput"
      @focus="openPanel"
    />
    <Teleport to="body">
      <div v-if="open" class="combo-panel" :style="panelStyle" role="listbox">
        <button
          v-for="o in filtered"
          :key="o.value"
          type="button"
          class="combo-opt"
          :class="{ on: o.value === modelValue }"
          :aria-selected="o.value === modelValue"
          @click="pick(o.value)"
        >
          <span class="combo-k">{{ o.value }}</span>
          <span class="combo-label">{{ o.label }}</span>
        </button>
        <div v-if="!filtered.length" class="combo-empty">无匹配 · 可直接手填自定义键</div>
      </div>
    </Teleport>
  </span>
</template>

<style scoped>
.combobox { display: inline-block; position: relative; }
.combo-input { width: 100%; }
.combo-panel {
  position: fixed; z-index: 95; padding: 4px; border-radius: 8px;
  border: 1px solid var(--line2); background: var(--bg0);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45);
  display: flex; flex-direction: column; gap: 2px;
  max-height: 260px; overflow-y: auto;
}
.combo-opt {
  border: 0; background: transparent; cursor: pointer;
  display: flex; flex-direction: column; gap: 1px; text-align: left;
  padding: 6px 9px; border-radius: 6px; white-space: nowrap;
}
.combo-opt:hover { background: var(--hov); }
.combo-opt.on { background: color-mix(in srgb, var(--ac) 10%, transparent); }
.combo-k { font: 500 12px var(--mono); color: var(--tx); }
.combo-opt.on .combo-k { color: color-mix(in srgb, var(--ac) 75%, var(--tx)); }
.combo-label { font: 400 10.5px var(--disp); color: var(--tx3); }
.combo-empty { padding: 8px 9px; font: 400 11px var(--disp); color: var(--tx3); }
</style>
