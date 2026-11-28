<script setup lang="ts">
/** 表单分区共享模板（owner 2026-11-28 确认提取，与 FilterSearchBox 同批）：form-sec +
 * sec-head（序号圆标/标题/说明）全应用统一形态。num/title/sub 全可选：都不给时渲染
 * 无头分区（纯 form-sec 容器）。标题/说明含插值混排时用 #title / #sub 插槽替换。
 * 要改分区观感（间距/头部版式）只改这里。 */
defineProps<{
  /** 分区序号（sec-num 圆标）；0 是合法序号，仅 undefined 时不渲染 */
  num?: string | number;
  /** 分区标题（b；富内容用 #title 插槽） */
  title?: string;
  /** 分区说明（sec-head small；富内容用 #sub 插槽） */
  sub?: string;
}>();
</script>

<template>
  <section class="form-sec">
    <div v-if="num !== undefined || title || sub || $slots.title || $slots.sub" class="sec-head">
      <span v-if="num !== undefined" class="sec-num">{{ num }}</span>
      <b v-if="title || $slots.title"><slot name="title">{{ title }}</slot></b>
      <small v-if="sub || $slots.sub"><slot name="sub">{{ sub }}</slot></small>
    </div>
    <slot />
  </section>
</template>
