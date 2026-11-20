<script setup lang="ts">
/** ECharts 包装：option 深度监听重绘（notMerge）、ResizeObserver 自适应、卸载 dispose。
 * 主题联动由消费方负责——option 用 utils/chart 的 getChartTheme() 取色，
 * 并在 computed 里引用（主题切换 → option 重建 → 本组件重绘）。 */
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as echarts from "echarts";

const props = defineProps<{ option: Record<string, unknown> | null; height?: string }>();

const el = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;
let ro: ResizeObserver | null = null;

onMounted(() => {
  if (!el.value) return;
  chart = echarts.init(el.value);
  if (props.option) chart.setOption(props.option, { notMerge: true });
  ro = new ResizeObserver(() => chart?.resize());
  ro.observe(el.value);
});

watch(
  () => props.option,
  (opt) => {
    if (chart && opt) chart.setOption(opt, { notMerge: true });
  },
  { deep: true },
);

onBeforeUnmount(() => {
  ro?.disconnect();
  chart?.dispose();
  chart = null;
});
</script>

<template>
  <div ref="el" :style="{ height: height ?? '260px', width: '100%' }"></div>
</template>
