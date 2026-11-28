<script setup lang="ts">
/** 抽屉壳共享模板（owner 2026-11-28 确认提取，与 FilterSearchBox 同批）：scrim + drawer +
 * d-head（标题/副标/关闭钮）全应用统一形态，只管壳；d-body / d-foot 两个内容 div 由调用点
 * 写在默认插槽里（结构与类名不变，观感样式已单源在 base.css）。挂载即渲染，不带内部 v-if
 * ——父级沿用原 v-if 控制挂载（关即卸载、表单状态随挂载重建，语义不变）。要改抽屉观感
 * （宽度/头布局/Esc 关闭/Teleport）只改这里，全应用抽屉一起变。 */
defineProps<{
  /** 抽屉标题（d-head h2 文本；混排富标题走 #title 插槽，此时可省略本 prop） */
  title?: string;
  /** d-head 副标（crumb 行；富文本用 #crumb 插槽），缺省不渲染该行 */
  crumb?: string;
  /** 宽度档："lg" / "xl" → drawer-lg / drawer-xl，缺省标准宽 */
  size?: "lg" | "xl";
}>();
const emit = defineEmits<{ close: [] }>();
</script>

<template>
  <div class="scrim" @click="emit('close')"></div>
  <aside class="drawer" :class="size ? `drawer-${size}` : undefined">
    <div class="d-head">
      <div class="row">
        <h2><slot name="title">{{ title }}</slot></h2>
        <div class="op" @click="emit('close')">✕</div>
      </div>
      <div v-if="crumb || $slots.crumb" class="crumb"><slot name="crumb">{{ crumb }}</slot></div>
    </div>
    <slot />
  </aside>
</template>
