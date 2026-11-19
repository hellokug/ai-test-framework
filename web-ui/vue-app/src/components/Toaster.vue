<script setup lang="ts">
import { useToasts } from "../stores/toast";

const toasts = useToasts();
</script>

<template>
  <div class="toasts">
    <div v-for="t in toasts" :key="t.id" class="toast" :class="{ bad: t.bad }">{{ t.msg }}</div>
  </div>
</template>
