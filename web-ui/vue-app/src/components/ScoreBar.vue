<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{ rate: number | null }>();
const tier = computed(() =>
  props.rate === null ? "hi" : props.rate >= 0.9 ? "hi" : props.rate >= 0.75 ? "mid" : "lo",
);
const pct = computed(() => (props.rate === null ? 0 : Math.round(props.rate * 100)));
const text = computed(() =>
  props.rate === null ? "—" : `${(props.rate * 100).toFixed(1).replace(/\.0$/, "")}%`,
);
</script>

<template>
  <div class="score" :class="tier">
    <div class="bar"><i :style="{ width: pct + '%' }"></i></div>
    <b class="num">{{ text }}</b>
  </div>
</template>
