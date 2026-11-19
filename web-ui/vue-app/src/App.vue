<script setup lang="ts">
import "./stores/theme"; // 主题初始化副作用：data-theme + localStorage
import AppShell from "./components/AppShell.vue";
</script>

<template>
  <AppShell />
</template>
