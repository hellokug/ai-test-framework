<script setup lang="ts">
/** 任务表（性能域任务列表）：列模型驱动，对齐功能域 TaskTable——列显隐由右上角 ⚙
 * 弹层配置、宽度由表头右缘拖拽调整（显隐/拖宽逻辑在 useColModel）；停止双档
 * （立即=排空收口 / 强停=在途取消）是主操作保留文本按钮，其余次操作图标化。 */
import { isTerminal, type Task } from "../types";
import { shortTime } from "../utils/format";
import type { ColDef } from "../stores/tableCols";
import { useColModel } from "../composables/useColModel";
import StatusLamp from "./StatusLamp.vue";

defineProps<{ tasks: Task[] }>();
defineEmits<{
  open: [t: Task];
  action: [action: "run" | "stop" | "stop-force" | "retry" | "delete" | "edit" | "copy", t: Task];
}>();

const TABLE_ID = "perf-tasks";
/** 列模型：required = ⚙ 弹层不可关；noResize = 不出拖拽手柄（操作列随按钮定宽） */
const COLS: ColDef[] = [
  { key: "name", label: "运行", required: true, w: 250 },
  { key: "engine", label: "引擎/模式", w: 160 },
  { key: "target", label: "目标模型", w: 140 },
  { key: "owner", label: "执行人", w: 80 },
  { key: "status", label: "任务状态", required: true, w: 120 },
  { key: "time", label: "开始时间", w: 120 },
  { key: "acts", label: "操作", required: true, w: 240, noResize: true, r: true },
];
const { visibleCols, show, colW, startResize } = useColModel(TABLE_ID, COLS, "任务列表");

function targetLabel(t: Task): string {
  return t.spec?.target?.profile || t.spec?.target?.model || "—";
}
const MODE_LABEL: Record<string, string> = { baseline: "基准", ramp: "爬坡", probe: "摸高", soak: "长稳" };
function modeLabel(t: Task): string {
  const p = (t.spec?.perf || {}) as Record<string, unknown>;
  return MODE_LABEL[p.probe ? "probe" : p.ramp || (p.rate && typeof p.rate === "object") ? "ramp" : p.soak ? "soak" : "baseline"] || "—";
}
function subLine(t: Task): string {
  return `#${t.id.slice(0, 8)} · run ${t.result?.run_id ?? "—"}`;
}
</script>

<template>
  <div class="tbl-wrap">
    <table class="fixcols">
      <thead>
        <tr>
          <th
            v-for="c in visibleCols"
            :key="c.key"
            :class="{ rz: !c.noResize, r: c.r }"
            :style="{ width: colW(c.key) }"
          >
            {{ c.label }}
            <span
              v-if="!c.noResize"
              class="rz-handle"
              aria-hidden="true"
              @mousedown="startResize($event, c.key)"
            ></span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-if="!tasks.length">
          <td :colspan="visibleCols.length" class="empty">当前筛选无匹配任务 —— 调整状态 / 执行人或关键词</td>
        </tr>
        <tr v-for="t in tasks" :key="t.id" class="clickable" @click="$emit('open', t)">
          <td v-if="show('name')">
            <div class="tname">
              <b>{{ t.name || "(未命名)" }}</b>
              <span class="sub">{{ subLine(t) }}</span>
            </div>
          </td>
          <td v-if="show('engine')" class="dim mono">{{ t.spec?.engine || "—" }} · {{ modeLabel(t) }}</td>
          <td v-if="show('target')" class="mono dim">{{ targetLabel(t) }}</td>
          <td v-if="show('owner')" class="dim">—</td>
          <td v-if="show('status')"><StatusLamp :status="t.status" /></td>
          <td v-if="show('time')" class="dim">{{ shortTime(t.started_at || t.created_at) || "—" }}</td>
          <td v-if="show('acts')" style="text-align: right; white-space: nowrap">
            <div class="acts-txt" @click.stop>
              <template v-if="t.status === 'running' || t.status === 'stopping'">
                <button class="btn sm danger" @click="$emit('action', 'stop', t)">停止</button>
                <button class="btn sm danger" @click="$emit('action', 'stop-force', t)">强停</button>
              </template>
              <template v-else>
                <button v-if="t.status === 'pending'" class="btn sm primary" @click="$emit('action', 'run', t)">运行</button>
                <button v-else class="act" @click="$emit('action', 'retry', t)">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>
                </button>
                <button class="act" @click="$emit('action', 'edit', t)">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
                </button>
                <button class="act" @click="$emit('action', 'copy', t)">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
                </button>
                <button v-if="isTerminal(t.status)" class="act danger" @click="$emit('action', 'delete', t)">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
                </button>
              </template>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
