<script setup lang="ts">
import type { Task } from "../types";
import { fmtDuration } from "../data/mock";
import StatusLamp from "./StatusLamp.vue";
import ScoreBar from "./ScoreBar.vue";

defineProps<{ tasks: Task[] }>();
defineEmits<{ open: [t: Task] }>();
</script>

<template>
  <table>
    <thead>
      <tr>
        <th style="width: 96px">状态</th>
        <th>任务</th>
        <th>套件</th>
        <th>目标模型</th>
        <th>PASS RATE</th>
        <th class="r">耗时</th>
        <th>最近运行</th>
        <th style="width: 96px"></th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="t in tasks" :key="t.id">
        <td><StatusLamp :status="t.status" /></td>
        <td>
          <div class="tname">
            <b>{{ t.name }}<span class="tag">{{ t.tag }}</span></b>
            <div v-if="t.status === 'running' && t.progress !== undefined" class="prog">
              <i :style="{ width: t.progress + '%' }"></i>
            </div>
            <span v-else-if="t.note" class="sub">{{ t.note }}</span>
          </div>
        </td>
        <td class="mono dim">{{ t.suite }}</td>
        <td class="mono dim">{{ t.model }}</td>
        <td><ScoreBar :rate="t.passRate" /></td>
        <td class="r mono dim">{{ fmtDuration(t.durationSec) }}</td>
        <td class="mono dim">{{ t.lastRunAt }}</td>
        <td>
          <div class="acts">
            <div v-if="t.status === 'running'" class="act" title="停止">
              <svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>
            </div>
            <div v-else class="act" title="运行">
              <svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>
            </div>
            <div class="act" title="详情" @click="$emit('open', t)">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6"/><path d="M10 14 21 3"/></svg>
            </div>
            <div class="act danger" title="删除">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
            </div>
          </div>
        </td>
      </tr>
    </tbody>
  </table>
</template>
