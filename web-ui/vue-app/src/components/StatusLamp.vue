<script setup lang="ts">
import { STATUS_LABEL, type TaskStatus } from "../types";

const props = defineProps<{ status: TaskStatus }>();
const CLASS: Record<TaskStatus, string> = {
  pending: "warn",
  running: "run",
  stopping: "warn",
  succeeded: "ok",
  failed: "bad",
  cancelled: "idle",
  stale: "idle",
};
</script>

<template>
  <span class="lamp" :class="CLASS[props.status]"><i></i>{{ STATUS_LABEL[props.status] }}</span>
</template>
