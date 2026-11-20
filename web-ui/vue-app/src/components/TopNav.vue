<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { THEMES, theme } from "../stores/theme";
import { searchKw } from "../stores/search";
import { TOP_GROUPS } from "../nav-config";
import { tableCols } from "../stores/tableCols";

const route = useRoute();
const SWATCH: Record<string, string> = { ember: "#ff5c1f", violet: "#8b7cf6", paper: "#f6f4ef" };

/** 右上角 ⚙ 列设置弹层：列定义由表格组件 setup 时注册进 stores/tableCols，
 * 弹层只做显隐开关与恢复默认（列宽在表头右缘拖拽调整）。点弹层外任意处关闭。 */
const colpop = ref(false);
const tables = computed(() => tableCols.tables());

function onDocClick(): void {
  colpop.value = false;
}
// RISK: 全局 document 监听成对增删（onBeforeUnmount 移除），弹层外点击统一关闭
onMounted(() => document.addEventListener("click", onDocClick));
onBeforeUnmount(() => document.removeEventListener("click", onDocClick));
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
      <div class="colgear" @click.stop>
        <button
          class="op"
          title="表格列设置：勾选显隐（必选列不可关）· 列宽在表头右缘拖拽"
          aria-label="表格列设置"
          @click="colpop = !colpop"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="15" height="15"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
        </button>
        <div v-if="colpop" class="colpop">
          <template v-if="tables.length">
            <div v-for="tb in tables" :key="tb.id" class="colpop-table">
              <div class="colpop-head">
                <span>{{ tb.label }}</span>
                <span class="faint" style="font-weight: 400; letter-spacing: 0.02em">列显隐</span>
              </div>
              <label v-for="c in tb.defs" :key="c.key" class="colpop-row">
                <input
                  type="checkbox"
                  :checked="tableCols.isOn(tb.id, c.key)"
                  :disabled="!!c.required"
                  @change="tableCols.toggle(tb.id, c.key)"
                />
                <span>{{ c.label }}</span>
                <span v-if="c.required" class="reqtag">必选</span>
              </label>
              <div class="colpop-foot">
                <button class="btn sm" @click="tableCols.reset(tb.id)">恢复默认</button>
              </div>
            </div>
          </template>
          <div v-else class="none">当前页面没有可配置列的表格</div>
        </div>
      </div>
      <div class="search">
        🔍<input v-model="searchKw" placeholder="全局搜索：任务 / ID / 模型…" />
      </div>
      <div class="avatar" title="zhimeng · 管理员">Z</div>
    </div>
  </nav>
</template>
