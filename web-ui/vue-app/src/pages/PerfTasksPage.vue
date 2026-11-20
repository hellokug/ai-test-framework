<script setup lang="ts">
/** 性能任务列表（对齐 v1 perf2 tasks 页 + api-perf wirePerfTasks）：
 * 状态/模型/关键词筛选、5s 签名去抖轮询、run/停止（双档：立即=排空收口计入统计 /
 * 强停=在途取消不计入）/重试/编辑/删除（终态）。 */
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
import { isTerminal, type Task, type TaskStatus } from "../types";
import { shortTime } from "../utils/format";
import StatusLamp from "../components/StatusLamp.vue";
import PaginationBar from "../components/PaginationBar.vue";
import PerfFormDrawer from "../components/PerfFormDrawer.vue";

const router = useRouter();
const tasks = ref<Task[]>([]);
const loading = ref(true);
const status = ref<"all" | TaskStatus>("all");
const model = ref("all");
const kw = computed({
  get: () => searchKw.value,
  set: (v: string) => {
    searchKw.value = v;
  },
});
const pageNum = ref(1);
const pageSize = ref(15);
const drawer = ref<{ mode: "new" | "edit"; task: Task | null } | null>(null);

const MODE_LABEL: Record<string, string> = { baseline: "基准", ramp: "爬坡", probe: "摸高", soak: "长稳" };
function modeLabel(t: Task): string {
  const p = (t.spec?.perf || {}) as Record<string, unknown>;
  return MODE_LABEL[p.probe ? "probe" : p.ramp || (p.rate && typeof p.rate === "object") ? "ramp" : p.soak ? "soak" : "baseline"] || "—";
}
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
  return tasks.value.filter(
    (t) =>
      (status.value === "all" || t.status === status.value) &&
      (model.value === "all" || targetLabel(t) === model.value) &&
      (!k || `${t.name || ""} ${t.id} ${targetLabel(t)}`.toLowerCase().includes(k)),
  );
});
watch([status, model, kw], () => {
  pageNum.value = 1;
});
const pageItems = computed(() => {
  const pages = totalPages(filtered.value.length, pageSize.value);
  return pageSlice(filtered.value, clampPage(pageNum.value, pages), pageSize.value);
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

async function onAction(action: "run" | "retry" | "delete" | "edit", t: Task): Promise<void> {
  if (action === "edit") {
    if (!live.value) {
      toast("该操作需 live 模式（后端启动后）可用", true);
      return;
    }
    if (["running", "stopping"].includes(t.status)) {
      toast(`运行中/停止中不可编辑（当前 ${t.status}）`, true);
      return;
    }
    drawer.value = { mode: "edit", task: t };
    return;
  }
  const ok = await taskAction(action, t, { api: P });
  if (ok || action === "delete") await load();
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>任务列表</h1>
        <div class="crumb">压测客户端委托引擎（evalscope-perf / locust）· TTFT/TPOT/ITL/吞吐分档 · 终态出时序图</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn primary" @click="drawer = { mode: 'new', task: null }">＋ 新建压测</button>
      </div>
    </header>
    <section class="card">
      <div class="toolbar">
        <span class="chip" :class="{ on: status === 'all' }" style="cursor: pointer" @click="status = 'all'">全部 <span class="n">{{ counts.all }}</span></span>
        <span class="chip" :class="{ on: status === 'succeeded' }" style="cursor: pointer" @click="status = 'succeeded'">已完成 <span class="n">{{ counts.succeeded }}</span></span>
        <span class="chip" :class="{ on: status === 'failed' }" style="cursor: pointer" @click="status = 'failed'">执行异常 <span class="n">{{ counts.failed }}</span></span>
        <span class="chip" :class="{ on: status === 'running' }" style="cursor: pointer" @click="status = 'running'">进行中 <span class="n">{{ counts.running }}</span></span>
        <select v-model="model" class="in" style="width: auto; min-width: 140px">
          <option value="all">全部模型</option>
          <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
        </select>
        <input v-model="kw" class="in" placeholder="任务名 / id…" style="width: 200px" />
      </div>
      <table>
        <thead>
          <tr><th>任务</th><th>引擎/模式</th><th>目标模型</th><th>状态</th><th>开始时间</th><th style="text-align: right">操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="!pageItems.length"><td colspan="6" class="empty">{{ loading ? "加载中…" : "当前筛选无匹配任务" }}</td></tr>
          <tr v-for="t in pageItems" :key="t.id" class="clickable" @click="router.push(`/perf/tasks/${t.id}`)">
            <td>
              <div class="tname"><b>{{ t.name || "(未命名)" }}</b><span class="sub">#{{ t.id.slice(0, 8) }} · run {{ t.result?.run_id ?? "—" }}</span></div>
            </td>
            <td class="dim mono">{{ t.spec?.engine || "—" }} · {{ modeLabel(t) }}</td>
            <td class="mono dim">{{ targetLabel(t) }}</td>
            <td><StatusLamp :status="t.status" /></td>
            <td class="dim">{{ shortTime(t.started_at || t.created_at) || "—" }}</td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt" @click.stop>
                <template v-if="t.status === 'running' || t.status === 'stopping'">
                  <button class="btn sm danger" @click="stopTask(t, 'graceful')">停止</button>
                  <button class="btn sm danger" @click="stopTask(t, 'force')">强停</button>
                </template>
                <template v-else>
                  <button v-if="t.status === 'pending'" class="btn sm primary" @click="onAction('run', t)">运行</button>
                  <button v-else class="btn sm" title="同配置立即再跑一轮" @click="onAction('retry', t)">重试</button>
                  <button class="btn sm" @click="onAction('edit', t)">编辑</button>
                  <button v-if="isTerminal(t.status)" class="btn sm danger" @click="onAction('delete', t)">删除</button>
                </template>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <PaginationBar v-model:page="pageNum" v-model:page-size="pageSize" :total="filtered.length" />
      <div class="footnote">共 {{ filtered.length }} 条（domain=perf）· 停止双档：立即=排空收口计入统计 / 强停=在途取消不计入</div>
    </section>
  </div>
  <PerfFormDrawer v-if="drawer" :mode="drawer.mode" :task="drawer.task" @close="drawer = null" @saved="load" />
</template>
