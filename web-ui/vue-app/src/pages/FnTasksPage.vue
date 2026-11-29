<script setup lang="ts">
/** 功能域任务列表（对齐 v1 functional2 runs 页 + api32 wireTasks/startLivePolling）：
 * live 5s 轮询（页面存活期间 + id:status 签名变化才更新）、状态/模型下拉 + 搜索框
 * 高级条件（执行人/被测版本 token，签名变化回第 1 页）、分页四能力、任务操作
 * （运行/停止/重试/删除/编辑/复制）、旧任务 pass_rate 经 /runs/{id} summaries 兜底。
 * mock 模式回退演示数据。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockStats, mockTasks } from "../data/mock";
import { taskAction } from "../composables/useTaskActions";
import { clampPage, pageSlice, totalPages } from "../composables/usePager";
import { setNavCount } from "../stores/counts";
import { searchKw } from "../stores/search";
import { toast } from "../stores/toast";
import type { DomainStats, Task, TaskStatus } from "../types";
import StatStrip from "../components/StatStrip.vue";
import TasksFilterBar from "../components/TasksFilterBar.vue";
import ColSettings from "../components/ColSettings.vue";
import TaskTable from "../components/TaskTable.vue";
import PaginationBar from "../components/PaginationBar.vue";
import TaskFormDrawer from "../components/TaskFormDrawer.vue";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";

const router = useRouter();

const tasks = ref<Task[]>([]);
const stats = ref<DomainStats | null>(null);
const loading = ref(true);

const status = ref<"all" | TaskStatus>("all");
const owner = ref(""); // 高级条件 token：执行人包含匹配，空串 = 未启用
const ver = ref(""); // 高级条件 token：被测版本包含匹配
const model = ref("all");
const kw = computed({
  get: () => searchKw.value,
  set: (v: string) => {
    searchKw.value = v;
  },
});

const pageNum = ref(1);
const pageSize = ref(15);

const drawer = ref<{ mode: "new" | "edit" | "copy"; task: Task | null } | null>(null);

/* ---------------- 筛选与分页（签名变化回第 1 页，对齐 v1 RUNS_LAST_F） ---------------- */

const counts = computed<Record<string, number>>(() => ({
  all: tasks.value.length,
  succeeded: tasks.value.filter((t) => t.status === "succeeded").length,
  failed: tasks.value.filter((t) => t.status === "failed").length,
  running: tasks.value.filter((t) => t.status === "running").length,
}));

function targetLabel(t: Task): string {
  return t.spec?.target?.profile || t.spec?.target?.model || "—";
}
const models = computed(() => [...new Set(tasks.value.map(targetLabel).filter((m) => m !== "—"))]);

const filtered = computed(() => {
  const k = kw.value.trim().toLowerCase();
  const ov = owner.value.trim().toLowerCase();
  const vv = ver.value.trim().toLowerCase();
  return tasks.value.filter(
    (t) =>
      (status.value === "all" || t.status === status.value) &&
      (ov === "" || String((t as { owner?: string }).owner ?? "—").toLowerCase().includes(ov)) &&
      (model.value === "all" || targetLabel(t) === model.value) &&
      (vv === "" || String(t.spec?.version || "").toLowerCase().includes(vv)) &&
      (!k || `${t.name || ""} ${t.id} ${targetLabel(t)}`.toLowerCase().includes(k)),
  );
});
const filterSig = computed(() => `${status.value}|${owner.value}|${model.value}|${ver.value}|${kw.value}`);
watch(filterSig, () => {
  pageNum.value = 1;
});

const pageItems = computed(() => {
  const pages = totalPages(filtered.value.length, pageSize.value);
  return pageSlice(filtered.value, clampPage(pageNum.value, pages), pageSize.value);
});
watch(() => [filtered.value.length, pageSize.value], () => {
  const pages = totalPages(filtered.value.length, pageSize.value);
  pageNum.value = clampPage(pageNum.value, pages);
});

/* ---------------- 数据加载 / 轮询 / pass_rate 兜底 ---------------- */

function tasksSignature(items: Task[]): string {
  return items.map((t) => `${t.id}:${t.status}`).join("|");
}
let lastSig = "";

async function fillPassRateFallback(items: Task[]): Promise<void> {
  // 旧任务 result 快照无 pass_rate → /runs/{id} summaries 兜底（评估层真值，对齐 v1）
  for (let i = 0; i < items.length; i++) {
    const t = items[i];
    if (t.result?.pass_rate !== undefined || !t.result?.run_id) continue;
    try {
      const run = await F.getRun(t.result.run_id);
      const rows = (run.summaries || []).filter((s) => (s.dataset || "").startsWith("pytest:"));
      if (!rows.length) continue;
      const total = rows.reduce((acc, r) => acc + (r.count || 0), 0);
      const rate = total
        ? rows.reduce((acc, r) => acc + (r.value || 0) * (r.count || 0), 0) / total
        : null;
      const passed = rows.reduce((acc, r) => acc + Math.round((r.value || 0) * (r.count || 0)), 0);
      tasks.value = tasks.value.map((x) =>
        x.id === t.id
          ? {
              ...x,
              result: {
                ...x.result!,
                evaluated_cases: total,
                passed_cases: passed,
                ...(rate !== null ? { pass_rate: rate } : {}),
              },
            }
          : x,
      );
    } catch {
      /* 静默：下一轮轮询重试 */
    }
  }
}

async function refreshStats(count: number, running: number): Promise<void> {
  setNavCount("functional:runs", count);
  if (!live.value) {
    stats.value = mockStats();
    return;
  }
  const [scen, vr] = await Promise.all([
    F.listScenarios().catch(() => null),
    F.countVersionResults(),
  ]);
  stats.value = {
    total: count,
    running,
    scenarios: scen?.count ?? 0,
    vresults: vr,
  };
  if (scen) setNavCount("functional:scenarios", scen.count);
}

async function load(): Promise<void> {
  if (live.value) {
    const data = await F.listTasks();
    tasks.value = data.items;
    setNavCount("functional:runs", data.count);
    void refreshStats(data.count, data.items.filter((t) => t.status === "running").length);
    void fillPassRateFallback(data.items);
  } else {
    const data = mockTasks();
    tasks.value = data.items;
    void refreshStats(data.count, data.items.filter((t) => t.status === "running").length);
  }
}

let pollTimer: ReturnType<typeof setInterval> | null = null;

onMounted(async () => {
  try {
    await ensureLive(); // boot 探活就绪再取数，避免误走 mock 分支
    await load();
  } catch (err) {
    toast(`任务列表加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
  pollTimer = setInterval(async () => {
    if (!live.value || document.visibilityState !== "visible") return;
    try {
      const data = await F.listTasks();
      const sig = tasksSignature(data.items);
      if (sig === lastSig) return;
      lastSig = sig;
      tasks.value = data.items;
      setNavCount("functional:runs", data.count);
      void refreshStats(data.count, data.items.filter((t) => t.status === "running").length);
      void fillPassRateFallback(data.items);
    } catch {
      /* 静默：下一轮再试 */
    }
  }, 5000);
});

onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer);
});

/* ---------------- 操作与抽屉 ---------------- */

async function onAction(
  action: "run" | "stop" | "retry" | "delete" | "edit" | "copy",
  t: Task,
): Promise<void> {
  if (action === "edit" || action === "copy") {
    if (!live.value) {
      toast("该操作需 live 模式（后端启动后）可用", true);
      return;
    }
    if (action === "edit" && ["running", "stopping"].includes(t.status)) {
      toast(`运行中/停止中的任务不可编辑（当前 ${t.status}），停止或跑完再改`, true);
      return;
    }
    drawer.value = { mode: action, task: t };
    return;
  }
  const ok = await taskAction(action, t);
  if (ok || action === "delete") await reload();
}

async function reload(): Promise<void> {
  try {
    await load();
  } catch {
    /* 已有数据，不推翻页面 */
  }
}

function openDetail(t: Task): void {
  void router.push(`/functional/tasks/${t.id}`);
}
</script>

<template>
  <div class="wrap">
    <PageHead title="任务列表">
      <template #crumb>engine=<b>pytest</b> · 场景级 pass_rate · 阈值 auto=<b>1.0</b> 零容忍</template>
      <template #right><button class="btn" :disabled="loading" @click="reload">↻ 刷新</button>
        <button class="btn primary" @click="drawer = { mode: 'new', task: null }">＋ 新建任务</button></template>
    </PageHead>
    <StatStrip v-if="stats" :stats="stats" />
    <CardPanel>
      <TasksFilterBar
        v-model:status="status"
        v-model:owner="owner"
        v-model:model="model"
        v-model:ver="ver"
        v-model:kw="kw"
        :counts="counts"
        :models="models"
      >
        <ColSettings />
      </TasksFilterBar>
      <TaskTable :tasks="pageItems" @open="openDetail" @action="onAction" />
      <PaginationBar v-model:page="pageNum" v-model:page-size="pageSize" :total="filtered.length" />
        </CardPanel>
  </div>
  <TaskFormDrawer
    v-if="drawer"
    :mode="drawer.mode"
    :task="drawer.task"
    @close="drawer = null"
    @saved="reload"
  />
</template>
