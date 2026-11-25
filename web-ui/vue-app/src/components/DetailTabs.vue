<script setup lang="ts">
/** 任务详情页通用标签栏：一行 pill tab（激活高亮）+ 当前 tab 说明文字。
 * 三域详情页共用；v-model 绑激活 key，切 tab 的取数逻辑留在各页（各自缓存）。 */
defineProps<{ tabs: { key: string; label: string }[]; hint?: string }>();
const model = defineModel<string>({ required: true });
</script>

<template>
  <nav class="dtabs">
    <button
      v-for="t in tabs"
      :key="t.key"
      class="dtab"
      :class="{ on: model === t.key }"
      @click="model = t.key"
    >
      {{ t.label }}
    </button>
    <span v-if="hint" class="dtabs-sub">{{ hint }}</span>
  </nav>
</template>

<style scoped>
.dtabs { display: flex; align-items: center; gap: 8px; margin: 2px 0 14px; }
.dtab {
  font-family: inherit; font-size: 13px; font-weight: 500; cursor: pointer; color: var(--tx2);
  background: transparent; border: 1px solid var(--line); border-radius: 999px;
  padding: 6px 22px;
}
.dtab:hover { color: var(--tx); }
.dtab.on {
  color: var(--ac);
  border-color: color-mix(in srgb, var(--ac) 45%, transparent);
  background: color-mix(in srgb, var(--ac) 12%, transparent);
}
.dtabs-sub { font-size: 11.5px; color: var(--tx3); margin-left: 2px; }
</style>
