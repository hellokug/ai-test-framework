<script setup lang="ts">
/** 页头共享模板（owner 2026-11-28 确认提取，与 FilterSearchBox 同批）：phead（左标题 +
 * crumb 副标、右 phead-r 操作区）全应用统一形态。要改页头观感只改这里，30 个页面一起变。
 * 标题/副标可被富内容替换（#title 放状态灯/标签、#crumb 放含 <b> 的富文本），右侧走 #right。 */
defineProps<{
  /** 页标题（h1 文本；富标题用 #title 插槽替换） */
  title?: string;
  /** 页副标（crumb 行；富文本用 #crumb 插槽替换），缺省不渲染该行 */
  crumb?: string;
  /** 加在 h1 上的类（如详情页 "dh"：h1 内含状态灯时 flex 对齐） */
  h1Class?: string;
}>();
</script>

<template>
  <header class="phead">
    <div>
      <h1 :class="h1Class"><slot name="title">{{ title }}</slot></h1>
      <div v-if="crumb || $slots.crumb" class="crumb"><slot name="crumb">{{ crumb }}</slot></div>
    </div>
    <div v-if="$slots.right" class="phead-r"><slot name="right" /></div>
  </header>
</template>
