<script setup lang="ts">
/** 表单行共享模板（owner 2026-11-29 确认提取，样式模板轮二）：p-row + p-label +
 * 控件 全应用统一形态——label 透传纯文本，必填星标用 req，问号提示用 q（title 即
 * 提示文案）；富标签（含 small 插值混排）走 #label 插槽，控件区走默认插槽。
 * style/class 单根自动落到 .p-row 根（如 PerfArchiveDrawer 的 gap/flex-wrap 覆写）。
 * 要改表单行观感（标签宽/间距/星标样式）只改这里。 */
defineProps<{
  /** 行标签（p-label 文本；富标签用 #label 插槽替换），缺省不渲染标签 */
  label?: string;
  /** 必填星标（p-label 内 <i class="req">*</i>） */
  req?: boolean;
  /** 问号提示（p-label 内 <i class="q" title="…">?</i>，值为提示文案） */
  q?: string;
}>();
</script>

<template>
  <div class="p-row">
    <span v-if="label || $slots.label" class="p-label">
      <slot name="label">{{ label }}<i v-if="req" class="req">*</i><i v-if="q" class="q" :title="q">?</i></slot>
    </span>
    <slot />
  </div>
</template>
