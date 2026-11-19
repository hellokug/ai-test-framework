<script setup lang="ts">
import { live } from "../api/client";
</script>

<template>
  <div v-if="live !== null" class="livebadge" :class="live ? 'ok' : 'mock'">
    {{ live ? "LIVE · 已对接真实后端" : "MOCK · 假数据（后端未启动）" }}
  </div>
</template>
