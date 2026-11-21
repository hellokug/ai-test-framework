<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { tableCols } from "../stores/tableCols";

/** 表格列设置（⚙）：放在表格工具栏右上角——哪个页面注册了列定义（TaskTable
 * setup 时 register）哪个页面才渲染本组件。弹层 Teleport 到 body + fixed 定位
 * 贴按钮下缘：.card 的入场动画 fill-mode:both 会永久持有 transform，使卡片成为
 * fixed 的包含块，弹层留在卡片内会被按卡片坐标偏移/裁剪。 */
const tables = computed(() => tableCols.tables());
const open = ref(false);
const btnEl = ref<HTMLButtonElement | null>(null);
const popStyle = ref<{ top: string; left: string }>({ top: "0px", left: "0px" });

function toggle(): void {
  open.value = !open.value;
  if (!open.value || !btnEl.value) return;
  const r = btnEl.value.getBoundingClientRect();
  popStyle.value = {
    top: `${Math.round(r.bottom + 8)}px`,
    left: `${Math.max(8, Math.round(r.right - 248))}px`,
  };
}

function onDocClick(): void {
  open.value = false;
}
// RISK: 全局 document 监听成对增删，弹层外点击统一关闭
onMounted(() => document.addEventListener("click", onDocClick));
onBeforeUnmount(() => document.removeEventListener("click", onDocClick));
</script>

<template>
  <div v-if="tables.length" class="colgear" @click.stop>
    <button
      ref="btnEl"
      class="op"
      title="表格列设置：勾选显隐（必选列不可关）· 列宽在表头右缘拖拽"
      aria-label="表格列设置"
      @click="toggle"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="15" height="15"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
    </button>
    <Teleport to="body">
      <div v-if="open" class="colpop" :style="popStyle" @click.stop>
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
      </div>
    </Teleport>
  </div>
</template>
