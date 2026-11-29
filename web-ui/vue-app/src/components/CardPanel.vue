<script setup lang="ts">
/** 卡片共享模板（owner 2026-11-29 确认提取，样式模板轮二）：section.card +
 * card-head（h3 标题 + 头部附加区）统一形态——title 纯文本，头部附加内容
 * （span.sub 说明、按钮等）走 #extra 插槽；不带 title/extra 时渲染无头卡片
 * （纯 card 容器）。style/class 单根自动落到 section.card 根。
 * 要改卡片观感（圆角/内边距/头部版式）只改这里。 */
defineProps<{
  /** 卡片标题（card-head h3；富标题用 #title 插槽替换），缺省无头部 */
  title?: string;
}>();
</script>

<template>
  <section class="card">
    <div v-if="title || $slots.title || $slots.extra" class="card-head">
      <h3><slot name="title">{{ title }}</slot></h3>
      <slot name="extra" />
    </div>
    <slot />
  </section>
</template>
