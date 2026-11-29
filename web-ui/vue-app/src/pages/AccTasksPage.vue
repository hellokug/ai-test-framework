<script setup lang="ts">
/** 精度任务列表（对齐 v1 accuracy2 runs 页 + api-acc3 wireAccTasks）：
 * 列模型化对齐功能域任务列表——TasksFilterBar（状态/模型/搜索 + 执行人/被测版本
 * 高级条件 token）+ ⚙ 列显隐/拖宽表格（AccTaskTable）+ 图标化操作列；
 * live 5s 签名去抖轮询、分页、任务操作（run/stop/retry/delete/edit/copy）、
 * 总分异步兜底（逐任务 GET /runs/{id} overall 行）。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import { mockAccRun, mockAccTasks } from "../data/mock";
import { taskAction } from "../composables/useTaskActions";
import { clampPage, pageSlice, totalPages } from "../composables/usePager";
import { setNavCount } from "../stores/counts";
import { searchKw } from "../stores/search";
import { toast } from "../stores/toast";
import { STATUS_LABEL, type Task, type TaskStatus } from "../types";
import TasksFilterBar from "../components/TasksFilterBar.vue";
import ColSettings from "../components/ColSettings.vue";
import AccTaskTable from "../components/AccTaskTable.vue";
import PaginationBar from "../components/PaginationBar.vue";
import AccFormDrawer from "../components/AccFormDrawer.vue";
import AccCalDrawer from "../components/AccCalDrawer.vue";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";

const router = useRouter();

const tasks = ref<Task[]>([]);
const stats = ref<{ total: number; running: number; scenarios: number | null; scripts: number | null } | null>(null);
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
/** 校准任务编辑/复制与新建共用 AccCalDrawer */
const calDrawer = ref<{ task: Task | null; mode: "new" | "edit" | "copy" } | null>(null);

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
  const vv = ver.value.trim().toLowerCase();
  return tasks.value.filter(
    (t) =>
      (status.value === "all" || t.status === status.value) &&
      (ov === "" || String((t as { owner?: string }).owner ?? "—").toLowerCase().includes(ov)) &&
      (model.value === "all" || targetLabel(t) === model.value) &&
      (vv === "" || String(t.spec?.version || "").toLowerCase().includes(vv)) &&
      (!k || `${t.name || ""} ${t.id} ${targetLabel(t)} ${dsLabel(t)}`.toLowerCase().includes(k)),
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

/* ---------------- 数据加载 / 轮询 / 总分兜底 ---------------- */

function tasksSignature(items: Task[]): string {
  return items.map((t) => `${t.id}:${t.status}`).join("|");
}
let lastSig = "";

/** 列表分数兜底：result 无总分时逐任务 GET /runs/{id} 取 overall 行（对齐 v1） */
async function fillScoreFallback(items: Task[]): Promise<void> {
  for (const t of items) {
    if (isCal(t)) continue;
    if (t.result?.pass_rate !== undefined || !t.result?.run_id) continue;
    try {
      const run = live.value ? await A.getRun(t.result.run_id) : (mockAccRun(t.result.run_id) ?? null);
      const ov = (run?.summaries || []).find((s) => !s.dataset && s.value != null) || null;
      if (!ov) continue;
      tasks.value = tasks.value.map((x) =>
        x.id === t.id ? { ...x, result: { ...x.result!, pass_rate: Number(ov.value) } } : x,
      );
    } catch {
      /* 静默：下一轮轮询重试 */
    }
  }
}

async function refreshStats(count: number, running: number): Promise<void> {
  setNavCount("accuracy:runs", count);
  if (!live.value) {
    stats.value = { total: count, running, scenarios: null, scripts: null };
    return;
  }
  const [sc, ss] = await Promise.all([
    A.listScenarios().catch(() => null),
    A.listScripts().catch(() => null),
  ]);
  stats.value = { total: count, running, scenarios: sc?.count ?? null, scripts: ss?.count ?? null };
  if (sc) setNavCount("accuracy:scenarios", sc.count);
  if (ss) setNavCount("accuracy:scripts", ss.count);
}

async function load(): Promise<void> {
  if (live.value) {
    const data = await A.listTasks();
    tasks.value = data.items;
    setNavCount("accuracy:runs", data.count);
    void refreshStats(data.count, data.items.filter((t) => t.status === "running").length);
    void fillScoreFallback(data.items);
  } else {
    const data = mockAccTasks();
    tasks.value = data.items;
    void refreshStats(data.count, data.items.filter((t) => t.status === "running").length);
    void fillScoreFallback(data.items);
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
  pollTimer = setInterval(async () => {
    if (!live.value || document.visibilityState !== "visible") return;
    try {
      const data = await A.listTasks();
      const sig = tasksSignature(data.items);
      if (sig === lastSig) return;
      lastSig = sig;
      tasks.value = data.items;
      setNavCount("accuracy:runs", data.count);
      void refreshStats(data.count, data.items.filter((t) => t.status === "running").length);
      void fillScoreFallback(data.items);
    } catch {
      /* 静默：下一轮再试 */
    }
  }, 5000);
});

onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer);
});

async function onAction(action: "run" | "stop" | "resume" | "retry" | "delete" | "edit" | "copy", t: Task): Promise<void> {
  if (action === "edit" || action === "copy") {
    if (!live.value) {
      toast("该操作需 live 模式（后端启动后）可用", true);
      return;
    }
    if (action === "edit" && ["running", "stopping"].includes(t.status)) {
      toast(`运行中/停止中的任务不可编辑（当前 ${t.status}）`, true);
      return;
    }
    if (isCal(t)) {
      calDrawer.value = { task: t, mode: action };
      return;
    }
    drawer.value = { mode: action, task: t };
    return;
  }
  const ok = await taskAction(action, t, { api: A });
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
  void router.push(`/accuracy/tasks/${t.id}`);
}
</script>

<template>
  <div class="wrap">
    <PageHead title="任务列表">
      <template #crumb>engine=<b>evalscope</b> · suite raw spec · 结果按被测版本进趋势对比</template>
      <template #right><button class="btn" :disabled="loading" @click="reload">↻ 刷新</button>
        <button class="btn" @click="live && (calDrawer = { task: null, mode: 'new' })">判官校准</button>
        <button class="btn primary" @click="drawer = { mode: 'new', task: null }">＋ 新建评测</button></template>
    </PageHead>
    <section v-if="stats" class="stats">
      <div class="stat s-run">
        <div class="lab">累计评测</div>
        <div class="val num">{{ stats.total }}</div>
        <div class="foot"><span>任务行计数（domain=accuracy）</span></div>
      </div>
      <div class="stat s-ok">
        <div class="lab">运行中</div>
        <div class="val num">{{ stats.running }}</div>
        <div class="foot"><span>5s 自动同步</span></div>
      </div>
      <div class="stat s-ac">
        <div class="lab">评估场景</div>
        <div class="val num">{{ stats.scenarios ?? "—" }}</div>
        <div class="foot"><span>场景目录扫描</span></div>
      </div>
      <div class="stat s-warn">
        <div class="lab">脚本资产</div>
        <div class="val num">{{ stats.scripts ?? "—" }}</div>
        <div class="foot"><span>沉淀的 suite 配置</span></div>
      </div>
    </section>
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
      <AccTaskTable :tasks="pageItems" @open="openDetail" @action="onAction" />
      <PaginationBar v-model:page="pageNum" v-model:page-size="pageSize" :total="filtered.length" />
      <div class="footnote">状态口径 {{ STATUS_LABEL.succeeded }}</div>
        </CardPanel>
  </div>
  <AccFormDrawer
    v-if="drawer"
    :mode="drawer.mode"
    :task="drawer.task"
    @close="drawer = null"
    @saved="reload"
  />
  <AccCalDrawer
    v-if="calDrawer"
    :task="calDrawer.task"
    :mode="calDrawer.mode"
    @close="calDrawer = null"
    @saved="reload"
  />
</template>
