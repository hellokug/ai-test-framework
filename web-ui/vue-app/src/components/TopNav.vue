<script setup lang="ts">
import { useRoute } from "vue-router";
import { THEMES, theme } from "../stores/theme";
import { searchKw } from "../stores/search";
import { TOP_GROUPS } from "../nav-config";

const route = useRoute();
const SWATCH: Record<string, string> = { ember: "#ff5c1f", violet: "#8b7cf6", paper: "#f6f4ef" };
</script>

<template>
  <nav class="topnav">
    <div class="brand">
      <div class="brand-mark">
        <svg viewBox="0 0 24 24" fill="none"><path d="M13 2 4.5 13.5H11L9.5 22 19 10h-6.5L13 2Z" fill="#fff"/></svg>
      </div>
      <b>aite</b><span class="ver">VUE</span>
    </div>
    <div class="mtabs">
      <router-link
        v-for="g in TOP_GROUPS"
        :key="g.label"
        :to="g.to"
        class="mtab"
        :class="{ active: g.match(route.path) }"
      >
        {{ g.label }}
      </router-link>
    </div>
    <div class="macts">
      <div class="tsw" title="切换主题（一套主题 = 一组 CSS 变量）">
        <div
          v-for="t in THEMES"
          :key="t"
          class="tsw-btn"
          :class="{ on: t === theme }"
          :style="{ '--sw': SWATCH[t] ?? '#888' }"
          @click="theme = t"
        ></div>
      </div>
      <div class="search">
        🔍<input v-model="searchKw" placeholder="全局搜索：任务 / ID / 模型…" />
      </div>
      <div class="avatar" title="zhimeng · 管理员">Z</div>
    </div>
  </nav>
</template>
