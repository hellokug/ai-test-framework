<script setup lang="ts">
import { isTerminal, type Task } from "../types";
import { shortTime } from "../utils/format";
import StatusLamp from "./StatusLamp.vue";
import ScoreBar from "./ScoreBar.vue";

defineProps<{ tasks: Task[] }>();
defineEmits<{
  open: [t: Task];
  action: [action: "run" | "stop" | "retry" | "delete" | "edit" | "copy", t: Task];
}>();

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
  <table>
    <thead>
      <tr>
        <th>运行</th>
        <th>目标模型</th>
        <th>执行人</th>
        <th>任务状态</th>
        <th>评估结果</th>
        <th>用例</th>
        <th>开始时间</th>
        <th style="text-align: right">操作</th>
      </tr>
    </thead>
    <tbody>
      <tr v-if="!tasks.length">
        <td colspan="8" class="empty">当前筛选无匹配任务 —— 调整状态 / 执行人或关键词</td>
      </tr>
      <tr v-for="t in tasks" :key="t.id" class="clickable" @click="$emit('open', t)">
        <td>
          <div class="tname">
            <b>{{ t.name || "(未命名)" }}</b>
            <span class="sub">{{ subLine(t) }}</span>
          </div>
        </td>
        <td class="mono dim">{{ targetLabel(t) }}</td>
        <td class="dim">—</td>
        <td><StatusLamp :status="t.status" /></td>
        <td>
          <div class="evalcell">
            <ScoreBar :rate="t.result?.pass_rate ?? null" />
            <span v-if="t.result?.pass_rate !== undefined" class="sub">{{
              `${t.result.passed_cases ?? "—"}/${t.result.evaluated_cases ?? t.result.total_cases ?? "—"} 例`
            }}</span>
          </div>
        </td>
        <td class="num mono">{{ t.result ? String(t.result.total_cases ?? "—") : "—" }}</td>
        <td class="dim">{{ shortTime(t.created_at) || "—" }}</td>
        <td style="text-align: right; white-space: nowrap">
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
              v-if="t.status === 'pending' || isTerminal(t.status)"
              class="btn sm"
              title="改配置（非运行中可改）：模型/版本/场景/用例过滤/超时"
              @click="$emit('action', 'edit', t)"
            >
              编辑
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
              v-if="isTerminal(t.status)"
              class="btn sm"
              title="同配置立即再跑一轮（同一任务，追加执行历史）"
              @click="$emit('action', 'retry', t)"
            >
              重试
            </button>
            <button
              class="btn sm"
              title="复制为独立分支变体（同 spec 新任务，保存才创建，取消不复制）"
              @click="$emit('action', 'copy', t)"
            >
              复制
            </button>
            <button
              v-if="isTerminal(t.status)"
              class="btn sm danger"
              title="删除终态任务（执行历史与结果快照一并移除，不可恢复）"
              @click="$emit('action', 'delete', t)"
            >
              删除
            </button>
          </div>
        </td>
      </tr>
    </tbody>
  </table>
</template>
