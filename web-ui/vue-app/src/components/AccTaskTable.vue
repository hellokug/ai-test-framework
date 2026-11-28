<script setup lang="ts">
/** 任务表（精度域任务列表）：列模型驱动，对齐性能域 PerfTaskTable——列显隐由
 * 右上角 ⚙ 弹层配置、宽度由表头右缘拖拽调整（显隐/拖宽逻辑在 useColModel）；
 * 操作列七图标（启动/停止/断点续推/重试/编辑/复制/删除）任意状态常驻 +
 * :disabled 按需置灰，复制恒可用；无强停（owner 2026-11-28：功能/精度不出
 * 强制停止）。断点续推仅评测任务有（judge_calibration 无 run_state 断点，
 * 该行不出续推钮）。判官校准任务：引擎列 judge_calibration、总分列「校准卡」。 */
import { isTerminal, type Task } from "../types";
import { shortTime } from "../utils/format";
import type { ColDef } from "../stores/tableCols";
import { useColModel } from "../composables/useColModel";
import StatusLamp from "./StatusLamp.vue";
import ScoreBar from "./ScoreBar.vue";

defineProps<{ tasks: Task[] }>();
defineEmits<{
  open: [t: Task];
  action: [action: "run" | "stop" | "resume" | "retry" | "delete" | "edit" | "copy", t: Task];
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
  { key: "acts", label: "操作", required: true, w: 240, noResize: true, r: true },
];
const { visibleCols, show, colW, startResize } = useColModel(TABLE_ID, COLS, "任务列表");

/** 断点续推可用口径：仅真正中断过的终态（failed/cancelled/stale）——succeeded
 * 无断点可续（重跑走重试），pending 还没跑过首轮，运行中/停止中不可并发发起。 */
const RESUMABLE = ["failed", "cancelled", "stale"];

/** 操作列置灰口径（对齐后端 taskkit，同 PerfTaskTable）：启动仅 pending；
 * 停止仅 running|stopping；重试/删除仅终态（stale 属终态可重试）；编辑非
 * 运行中/停止中；复制恒可用——已启动（运行中/停止中）也可复制。 */
// RISK: 置灰口径与后端 taskkit 状态约束手工对齐，改任一侧（如 run 放开非 pending）需同步
function actDisabled(
  action: "run" | "stop" | "resume" | "retry" | "delete" | "edit" | "copy",
  t: Task,
): boolean {
  const busy = t.status === "running" || t.status === "stopping";
  return (
    (action === "run" && t.status !== "pending") ||
    (action === "stop" && !busy) ||
    ((action === "retry" || action === "delete") && !isTerminal(t.status)) ||
    (action === "resume" && !RESUMABLE.includes(t.status)) ||
    (action === "edit" && busy)
  );
}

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
              <button class="act" title="启动（排队中可启动）" :disabled="actDisabled('run', t)" @click="$emit('action', 'run', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polygon points="5 3 19 12 5 21 5 3"/></svg>
              </button>
              <button class="act" title="停止（排空在途请求后收口）" :disabled="actDisabled('stop', t)" @click="$emit('action', 'stop', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="5" y="5" width="14" height="14" rx="2"/></svg>
              </button>
              <button v-if="!isCal(t)" class="act" title="断点续推（失败/停止后从上次输出目录续跑，只补缺失样本）" :disabled="actDisabled('resume', t)" @click="$emit('action', 'resume', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polygon points="5 4 15 12 5 20 5 4"/><line x1="19" y1="5" x2="19" y2="19"/></svg>
              </button>
              <button class="act" title="重试（终态任务同配置再跑一轮）" :disabled="actDisabled('retry', t)" @click="$emit('action', 'retry', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>
              </button>
              <button class="act" title="编辑（运行中/停止中不可编辑）" :disabled="actDisabled('edit', t)" @click="$emit('action', 'edit', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
              </button>
              <button class="act" title="复制（任意状态可用，已启动也可复制）" :disabled="actDisabled('copy', t)" @click="$emit('action', 'copy', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
              </button>
              <button class="act danger" title="删除（终态可删）" :disabled="actDisabled('delete', t)" @click="$emit('action', 'delete', t)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
