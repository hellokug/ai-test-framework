<script setup lang="ts">
/** 性能任务列表（对齐 v1 perf2 tasks 页 + api-perf wirePerfTasks）：
 * 列模型化对齐功能域任务列表——TasksFilterBar（状态/模型/搜索 + 执行人高级条件；
 * v2 表单起 perf spec 支持 version 标注，ver 筛选条件仍未暴露=属功能域主场景）
 * + ⚙ 列显隐/拖宽表格（PerfTaskTable）+ 图标化操作列；5s 签名去抖轮询、
 * 停止双档（立即=排空收口计入统计 / 强停=在途取消不计入）/重试/编辑/复制/删除（终态）。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { mockPerfTasks } from "../data/mock";
import { taskAction } from "../composables/useTaskActions";
import { clampPage, pageSlice, totalPages } from "../composables/usePager";
import { setNavCount } from "../stores/counts";
import { searchKw } from "../stores/search";
import { toast } from "../stores/toast";
import type { Task, TaskStatus } from "../types";
import TasksFilterBar from "../components/TasksFilterBar.vue";
import ColSettings from "../components/ColSettings.vue";
import PerfTaskTable from "../components/PerfTaskTable.vue";
import PaginationBar from "../components/PaginationBar.vue";
import PerfFormDrawer from "../components/PerfFormDrawer.vue";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";

const router = useRouter();
const tasks = ref<Task[]>([]);
const loading = ref(true);
const status = ref<"all" | TaskStatus>("all");
const owner = ref(""); // 高级条件 token：执行人包含匹配，空串 = 未启用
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

function targetLabel(t: Task): string {
  return t.spec?.target?.profile || t.spec?.target?.model || "—";
}

const counts = computed<Record<string, number>>(() => ({
  all: tasks.value.length,
  succeeded: tasks.value.filter((t) => t.status === "succeeded").length,
  failed: tasks.value.filter((t) => t.status === "failed").length,
  running: tasks.value.filter((t) => t.status === "running").length,
}));
const models = computed(() => [...new Set(tasks.value.map(targetLabel).filter((m) => m !== "—"))]);
const filtered = computed(() => {
  const k = kw.value.trim().toLowerCase();
  const ov = owner.value.trim().toLowerCase();
  return tasks.value.filter(
    (t) =>
      (status.value === "all" || t.status === status.value) &&
      (ov === "" || String((t as { owner?: string }).owner ?? "—").toLowerCase().includes(ov)) &&
      (model.value === "all" || targetLabel(t) === model.value) &&
      (!k || `${t.name || ""} ${t.id} ${targetLabel(t)}`.toLowerCase().includes(k)),
  );
});
const filterSig = computed(() => `${status.value}|${owner.value}|${model.value}|${kw.value}`);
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

async function load(): Promise<void> {
  if (live.value) {
    const data = await P.listTasks();
    tasks.value = data.items;
    setNavCount("perf:runs", data.count);
  } else {
    tasks.value = mockPerfTasks().items;
    setNavCount("perf:runs", tasks.value.length);
  }
}

let pollTimer: ReturnType<typeof setInterval> | null = null;
onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`任务列表加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
  let lastSig = "";
  pollTimer = setInterval(async () => {
    if (!live.value || document.visibilityState !== "visible") return;
    try {
      const data = await P.listTasks();
      const sig = data.items.map((t) => `${t.id}:${t.status}`).join("|");
      if (sig === lastSig) return;
      lastSig = sig;
      tasks.value = data.items;
      setNavCount("perf:runs", data.count);
    } catch {
      /* 静默 */
    }
  }, 5000);
});
onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer);
});

async function stopTask(t: Task, mode: "graceful" | "force"): Promise<void> {
  const what =
    mode === "force"
      ? "强制停止该压测任务？（在途请求直接取消，未返回的请求不计入统计）"
      : "立即停止该压测任务？（停止派发新请求，等待在途请求全部返回后收口）";
  if (!confirm(what)) return;
  try {
    // RISK: 网络 stop——graceful 排空收口 / force 在途取消（统计口径不同）
    await P.stopTask(t.id, mode);
    toast(mode === "force" ? "强制停止指令已下发" : "停止指令已下发（排空在途中，终态经轮询刷新）");
    await load();
  } catch (err) {
    toast(`停止失败：${(err as Error).message}`, true);
  }
}

async function onAction(
  action: "run" | "stop" | "stop-force" | "retry" | "delete" | "edit" | "copy",
  t: Task,
): Promise<void> {
  if (action === "stop" || action === "stop-force") {
    await stopTask(t, action === "stop-force" ? "force" : "graceful");
    return;
  }
  if (action === "edit" || action === "copy") {
    if (!live.value) {
      toast("该操作需 live 模式（后端启动后）可用", true);
      return;
    }
    // 仅编辑拦运行中（副本 = 开分支变体，任意状态可复制；后端 taskkit.duplicate 同口径）
    if (action === "edit" && ["running", "stopping"].includes(t.status)) {
      toast(`运行中/停止中不可编辑（当前 ${t.status}）`, true);
      return;
    }
    drawer.value = { mode: action, task: t };
    return;
  }
  const ok = await taskAction(action, t, { api: P });
  if (ok || action === "delete") await load();
}

function openDetail(t: Task): void {
  void router.push(`/perf/tasks/${t.id}`);
}
</script>

<template>
  <div class="wrap">
    <PageHead title="任务列表" crumb="压测客户端委托引擎（evalscope-perf / locust）· TTFT/TPOT/ITL/吞吐分档 · 终态出时序图">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn primary" @click="drawer = { mode: 'new', task: null }">＋ 新建压测</button></template>
    </PageHead>
    <CardPanel>
      <TasksFilterBar
        v-model:status="status"
        v-model:owner="owner"
        v-model:model="model"
        v-model:kw="kw"
        :counts="counts"
        :models="models"
        :conds="['owner']"
      >
        <ColSettings />
      </TasksFilterBar>
      <PerfTaskTable :tasks="pageItems" @open="openDetail" @action="onAction" />
      <PaginationBar v-model:page="pageNum" v-model:page-size="pageSize" :total="filtered.length" />
      <div class="footnote">停止双档：立即=排空收口计入统计 / 强停=在途取消不计入</div>
        </CardPanel>
  </div>
  <PerfFormDrawer v-if="drawer" :mode="drawer.mode" :task="drawer.task" @close="drawer = null" @saved="load" />
</template>
