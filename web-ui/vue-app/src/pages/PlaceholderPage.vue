<script setup lang="ts">
defineProps<{ label: string }>();
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>{{ label }}</h1>
        <div class="crumb">对齐中 · 本页在 v1 静态稿已有实现，按 roadmap 分阶段迁入 Vue 版</div>
      </div>
    </header>
    <section class="card ph-card">
      <div class="ph-mark">⧗</div>
      <b>{{ label }} · 待对齐</b>
      <p>
        该页功能以 v1 静态稿为准（<span class="mono">web-ui/mockups/v1</span>），
        对齐路线见 <span class="mono">docs/roadmap.md · 前端主航道决策</span>。
      </p>
    </section>
  </div>
</template>
