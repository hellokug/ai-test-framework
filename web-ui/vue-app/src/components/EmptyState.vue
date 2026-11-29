<script setup lang="ts">
/** 空态共享模板（owner 2026-11-29 确认提取，样式模板轮二）：colspan 给了 = 表格
 * 空数据行（tr > td.empty 跨全列），不给 = 卡片内空态块（div.empty）。文案走 text
 * 或默认插槽（含插值混排直接写插槽）。要改空态观感只改这里。 */
defineProps<{
  /** 传入则渲染表格空行 tr>td（跨该列数），缺省渲染 div 空态块 */
  colspan?: number | string;
  /** 空态文案（默认插槽可替换） */
  text?: string;
}>();
</script>

<template>
  <tr v-if="colspan"><td :colspan="colspan" class="empty"><slot>{{ text }}</slot></td></tr>
  <div v-else class="empty"><slot>{{ text }}</slot></div>
</template>
