<script setup lang="ts">
defineProps<{ theme: string; themes: string[] }>();
defineEmits<{ "update:theme": [t: string] }>();

const tabs = [
  { name: "功能测试", k: "FN", active: true },
  { name: "精度", k: "ACC", active: false },
  { name: "性能", k: "PRF", active: false },
  { name: "可靠性", k: "RLB", active: false },
  { name: "数据集", k: "DS", active: false },
  { name: "模型", k: "MDL", active: false },
];
const SWATCH: Record<string, string> = { ember: "#ff5c1f", violet: "#8b7cf6", paper: "#f6f4ef" };
</script>

<template>
  <nav class="topnav">
    <div class="brand">
      <div class="brand-mark"><svg viewBox="0 0 24 24" fill="none"><path d="M13 2 4.5 13.5H11L9.5 22 19 10h-6.5L13 2Z" fill="#fff"/></svg></div>
      <b>aite</b><span class="ver">VUE·DEMO</span>
    </div>
    <div class="mtabs">
      <div v-for="t in tabs" :key="t.k" class="mtab" :class="{ active: t.active }">
        {{ t.name }}<span class="k">{{ t.k }}</span>
      </div>
    </div>
    <div class="macts">
      <div class="tsw" title="切换主题（演示：换主题零组件改动）">
        <div
          v-for="t in themes"
          :key="t"
          class="tsw-btn"
          :class="{ on: t === theme }"
          :style="{ '--sw': SWATCH[t] ?? '#888' }"
          @click="$emit('update:theme', t)"
        ></div>
      </div>
      <div class="search">🔍<input placeholder="搜索任务 / 模型 / run id" /></div>
    </div>
  </nav>
</template>
