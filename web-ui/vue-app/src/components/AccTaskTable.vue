<script setup lang="ts">
/** 任务表（精度域任务列表）：列模型驱动，对齐功能域 TaskTable——列显隐由右上角 ⚙
 * 弹层配置、宽度由表头右缘拖拽调整（显隐/拖宽逻辑在 useColModel）；操作列按状态
 * 渲染：主操作（运行/停止）保留文本按钮，次操作（编辑/重试/复制/删除）改图标。
 * 判官校准任务：引擎列显示 judge_calibration、总分列显示「校准卡」。 */
import { isTerminal, type Task } from "../types";
import { shortTime } from "../utils/format";
import type { ColDef } from "../stores/tableCols";
import { useColModel } from "../composables/useColModel";
import StatusLamp from "./StatusLamp.vue";
import ScoreBar from "./ScoreBar.vue";

defineProps<{ tasks: Task[] }>();
defineEmits<{
  open: [t: Task];
  action: [action: "run" | "stop" | "retry" | "delete" | "edit" | "copy", t: Task];
}>();

const TABLE_ID = "acc-tasks";
/** 列模型：required = ⚙ 弹层不可关；noResize = 不出拖拽手柄（操作列随按钮定宽） */
const COLS: ColDef[] = [
  { key: "name", label: "运行", required: true, w: 250 },
  { key: "engine", label: "引擎/数据集", w: 180 },
  { key: "target", label: "目标模型", w: 140 },
  { key: "owner", label: "执行人", w: 80 },
  { key: "status", label: "任务状态", required: true, w: 120 },
  { key: "score", label: "总分", required: true, w: 160 },
  { key: "samples", label: "样本", w: 70 },
  { key: "time", label: "开始时间", w: 120 },
  { key: "acts", label: "操作", required: true, w: 210, noResize: true, r: true },
];
const { visibleCols, show, colW, startResize } = useColModel(TABLE_ID, COLS, "任务列表");

function targetLabel(t: Task): string {
  return t.spec?.target?.profile || t.spec?.target?.model || "—";
}
function dsLabel(t: Task): string {
  const ds = t.spec?.tools?.datasets;
  return (Array.isArray(ds) ? ds.join("/") : String(ds || t.spec?.dataset || "—")) || "—";
}
function isCal(t: Task): boolean {
  return t.spec?.task_type === "judge_calibration" || t.spec?.engine === "judge_calibration";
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
              <b>{{ t.name || "(未命名)" }}<span v-if="isCal(t)" class="tag" style="margin-left: 6px">判官校准</span></b>
              <span class="sub">#{{ t.id.slice(0, 8) }} · {{ t.spec?.version || "未标注版本" }}</span>
            </div>
          </td>
          <td v-if="show('engine')" class="dim mono nw">{{ isCal(t) ? "judge_calibration" : `evalscope · ${dsLabel(t)}` }}</td>
          <td v-if="show('target')" class="mono dim nw">{{ targetLabel(t) }}</td>
          <td v-if="show('owner')" class="dim">—</td>
          <td v-if="show('status')"><StatusLamp :status="t.status" /></td>
          <td v-if="show('score')">
            <ScoreBar v-if="!isCal(t)" :rate="t.result?.pass_rate ?? null" />
            <span v-else class="faint">校准卡</span>
          </td>
          <td v-if="show('samples')" class="num mono">{{ t.result?.total_cases ?? "—" }}</td>
          <td v-if="show('time')" class="dim">{{ shortTime(t.started_at || t.created_at) || "—" }}</td>
          <td v-if="show('acts')" style="text-align: right; white-space: nowrap">
            <div class="acts-txt" @click.stop>
              <button v-if="t.status === 'pending'" class="btn sm" @click="$emit('action', 'run', t)">运行</button>
              <button v-if="t.status === 'running'" class="btn sm" @click="$emit('action', 'stop', t)">停止</button>
              <button v-if="t.status === 'pending' || isTerminal(t.status)" class="act" @click="$emit('action', 'edit', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
              </button>
              <button v-if="isTerminal(t.status)" class="act" @click="$emit('action', 'retry', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>
              </button>
              <button class="act" @click="$emit('action', 'copy', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
              </button>
              <button v-if="isTerminal(t.status)" class="act danger" @click="$emit('action', 'delete', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
