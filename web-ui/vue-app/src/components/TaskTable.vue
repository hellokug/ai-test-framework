<script setup lang="ts">
/** 任务表（功能域任务列表）：列模型驱动——列显隐由右上角 ⚙ 弹层配置、宽度由
 * 表头右缘拖拽调整（fixed 布局 + th 宽度绑定，prefs 持久化 localStorage）；
 * 操作列按状态渲染：主操作（运行/停止/重跑）保留文本按钮，次操作
 * （编辑/重试/复制/删除）改图标 + title 悬停说明，不再撑爆表格边界。 */
import { computed, onBeforeUnmount } from "vue";
import { isTerminal, type Task } from "../types";
import { shortTime } from "../utils/format";
import { tableCols, type ColDef } from "../stores/tableCols";
import StatusLamp from "./StatusLamp.vue";
import ScoreBar from "./ScoreBar.vue";

defineProps<{ tasks: Task[] }>();
defineEmits<{
  open: [t: Task];
  action: [action: "run" | "stop" | "retry" | "delete" | "edit" | "copy", t: Task];
}>();

const TABLE_ID = "fn-tasks";
/** 列模型：required = ⚙ 弹层不可关；noResize = 不出拖拽手柄（操作列随按钮定宽） */
const COLS: ColDef[] = [
  { key: "name", label: "运行", required: true, w: 250 },
  { key: "target", label: "目标模型", w: 140 },
  { key: "owner", label: "执行人", w: 80 },
  { key: "status", label: "任务状态", required: true, w: 120 },
  { key: "eval", label: "评估结果", required: true, w: 160 },
  { key: "cases", label: "用例", w: 70 },
  { key: "time", label: "开始时间", w: 120 },
  { key: "acts", label: "操作", required: true, w: 210, noResize: true, r: true },
];
tableCols.register(TABLE_ID, COLS, "任务列表");
onBeforeUnmount(() => tableCols.unregister(TABLE_ID));

const visibleCols = computed(() => COLS.filter((c) => tableCols.isOn(TABLE_ID, c.key)));
function show(key: string): boolean {
  return tableCols.isOn(TABLE_ID, key);
}
function colW(key: string): string {
  return `${tableCols.widthOf(TABLE_ID, key)}px`;
}

/** th 右缘拖拽改宽：mousemove 实时写 store（fixed 布局即时生效），mouseup 落盘 */
function startResize(ev: MouseEvent, key: string): void {
  const th = (ev.currentTarget as HTMLElement).closest("th");
  if (!th) return;
  ev.preventDefault();
  ev.stopPropagation();
  const startX = ev.clientX;
  const startW = th.offsetWidth;
  document.body.classList.add("col-resizing");
  const onMove = (e: MouseEvent): void => {
    tableCols.setWidth(TABLE_ID, key, startW + e.clientX - startX);
  };
  const onUp = (): void => {
    document.body.classList.remove("col-resizing");
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    tableCols.persist();
  };
  // RISK: 全局监听依赖 mouseup 收尾（切窗口失焦时不触发则监听残留，下次拖拽前 body 仍带 col-resizing）
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

/** 操作列按状态渲染（对齐 v1 renderRuns：终态集合 = 后端 TASK_TERMINAL；
 * stopping 过渡态无操作，仅复制/报告） */
function targetLabel(t: Task): string {
  return t.spec?.target?.profile || t.spec?.target?.model || "—";
}
function subLine(t: Task): string {
  let s = `#${t.id.slice(0, 8)} · ${t.spec?.version || "未标注版本"}`;
  if (t.retry_of) s += ` · 重试 #${t.retry_count ?? 1} ← ${t.retry_of.slice(0, 8)}`;
  return s;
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
          <td v-if="show('target')" class="mono dim">{{ targetLabel(t) }}</td>
          <td v-if="show('owner')" class="dim">—</td>
          <td v-if="show('status')"><StatusLamp :status="t.status" /></td>
          <td v-if="show('eval')">
            <div class="evalcell">
              <ScoreBar :rate="t.result?.pass_rate ?? null" />
              <span v-if="t.result?.pass_rate !== undefined" class="sub">{{
                `${t.result.passed_cases ?? "—"}/${t.result.evaluated_cases ?? t.result.total_cases ?? "—"} 例`
              }}</span>
            </div>
          </td>
          <td v-if="show('cases')" class="num mono">{{ t.result ? String(t.result.total_cases ?? "—") : "—" }}</td>
          <td v-if="show('time')" class="dim">{{ shortTime(t.created_at) || "—" }}</td>
          <td v-if="show('acts')" style="text-align: right; white-space: nowrap">
            <div class="acts-txt" @click.stop>
              <button
                v-if="t.status === 'pending' || isTerminal(t.status)"
                class="btn sm"
                :title="t.status === 'pending' ? '发起运行' : '重跑一轮（同一任务，追加执行历史）'"
                @click="$emit('action', 'run', t)"
              >
                {{ t.status === "pending" ? "运行" : "重跑" }}
              </button>
              <button
                v-if="t.status === 'running'"
                class="btn sm"
                title="协作式停止"
                @click="$emit('action', 'stop', t)"
              >
                停止
              </button>
              <button
                class="act"
                title="改配置（非运行中可改）：模型/版本/场景/用例过滤/超时"
                @click="$emit('action', 'edit', t)"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
              </button>
              <button
                v-if="isTerminal(t.status)"
                class="act"
                title="同配置立即再跑一轮（同一任务，追加执行历史）"
                @click="$emit('action', 'retry', t)"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>
              </button>
              <button
                class="act"
                title="复制为独立分支变体（同 spec 新任务，保存才创建，取消不复制）"
                @click="$emit('action', 'copy', t)"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
              </button>
              <button
                v-if="isTerminal(t.status)"
                class="act danger"
                title="删除终态任务（执行历史与结果快照一并移除，不可恢复）"
                @click="$emit('action', 'delete', t)"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
