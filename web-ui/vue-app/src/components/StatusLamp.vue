<script setup lang="ts">
import type { TaskStatus } from "../types";
import { statusLabel } from "../data/mock";

const props = defineProps<{ status: TaskStatus }>();
const CLASS: Record<TaskStatus, string> = {
  running: "run",
  passed: "ok",
  failed: "bad",
  queued: "warn",
  stopped: "idle",
};
</script>

<template>
  <span class="lamp" :class="CLASS[props.status]"><i></i>{{ statusLabel(props.status) }}</span>
</template>
