<script setup lang="ts">
/** 精度任务列表（对齐 v1 accuracy2 runs 页 + api-acc3 wireAccTasks）：
 * live 5s 签名去抖轮询、状态/模型/关键词筛选、分页、任务操作（run/stop/retry/
 * delete/edit/copy）、总分异步兜底（逐任务 GET /runs/{id} overall 行）。 */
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
import { STATUS_LABEL, isTerminal, type Task, type TaskStatus } from "../types";
import { shortTime } from "../utils/format";
import StatusLamp from "../components/StatusLamp.vue";
import ScoreBar from "../components/ScoreBar.vue";
import PaginationBar from "../components/PaginationBar.vue";
import AccFormDrawer from "../components/AccFormDrawer.vue";
import AccCalDrawer from "../components/AccCalDrawer.vue";

const router = useRouter();

const tasks = ref<Task[]>([]);
const stats = ref<{ total: number; running: number; scenarios: number | null; scripts: number | null } | null>(null);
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
  return tasks.value.filter(
    (t) =>
      (status.value === "all" || t.status === status.value) &&
      (model.value === "all" || targetLabel(t) === model.value) &&
      (!k || `${t.name || ""} ${t.id} ${targetLabel(t)} ${dsLabel(t)}`.toLowerCase().includes(k)),
  );
});
const filterSig = computed(() => `${status.value}|${model.value}|${kw.value}`);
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

async function onAction(action: "run" | "stop" | "retry" | "delete" | "edit" | "copy", t: Task): Promise<void> {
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
    <header class="phead">
      <div>
        <h1>任务列表</h1>
        <div class="crumb">engine=<b>evalscope</b> · suite raw spec · 结果按被测版本进趋势对比</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="reload">↻ 刷新</button>
        <button class="btn" @click="live && (calDrawer = { task: null, mode: 'new' })">判官校准</button>
        <button class="btn primary" @click="drawer = { mode: 'new', task: null }">＋ 新建评测</button>
      </div>
    </header>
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
    <section class="card">
      <div class="toolbar">
        <span class="chip" :class="{ on: status === 'all' }" style="cursor: pointer" @click="status = 'all'">
          全部 <span class="n">{{ counts.all }}</span>
        </span>
        <span class="chip" :class="{ on: status === 'succeeded' }" style="cursor: pointer" @click="status = 'succeeded'">
          已完成 <span class="n">{{ counts.succeeded }}</span>
        </span>
        <span class="chip" :class="{ on: status === 'failed' }" style="cursor: pointer" @click="status = 'failed'">
          执行异常 <span class="n">{{ counts.failed }}</span>
        </span>
        <span class="chip" :class="{ on: status === 'running' }" style="cursor: pointer" @click="status = 'running'">
          进行中 <span class="n">{{ counts.running }}</span>
        </span>
        <select v-model="model" class="in" style="width: auto; min-width: 140px">
          <option value="all">全部模型</option>
          <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
        </select>
        <input v-model="kw" class="in" placeholder="任务名 / id / 数据集…" style="width: 220px" />
      </div>
      <table>
        <thead>
          <tr>
            <th>任务</th><th>引擎/数据集</th><th>目标模型</th><th>任务状态</th><th>总分</th><th>样本</th><th>开始时间</th>
            <th style="text-align: right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!pageItems.length">
            <td colspan="8" class="empty">{{ loading ? "加载中…" : "当前筛选无匹配任务" }}</td>
          </tr>
          <tr v-for="t in pageItems" :key="t.id" class="clickable" @click="openDetail(t)">
            <td>
              <div class="tname">
                <b>{{ t.name || "(未命名)" }}<span v-if="isCal(t)" class="tag" style="margin-left: 6px">判官校准</span></b>
                <span class="sub">#{{ t.id.slice(0, 8) }} · {{ t.spec?.version || "未标注版本" }}</span>
              </div>
            </td>
            <td class="dim mono">{{ isCal(t) ? "judge_calibration" : `evalscope · ${dsLabel(t)}` }}</td>
            <td class="mono dim">{{ targetLabel(t) }}</td>
            <td><StatusLamp :status="t.status" /></td>
            <td>
              <ScoreBar v-if="!isCal(t)" :rate="t.result?.pass_rate ?? null" />
              <span v-else class="faint">校准卡</span>
            </td>
            <td class="num mono">{{ t.result?.total_cases ?? "—" }}</td>
            <td class="dim">{{ shortTime(t.started_at || t.created_at) || "—" }}</td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt" @click.stop>
                <button v-if="t.status === 'pending' || isTerminal(t.status)" class="btn sm" @click="onAction('run', t)">
                  {{ t.status === "pending" ? "运行" : "重跑" }}
                </button>
                <button v-if="t.status === 'pending' || isTerminal(t.status)" class="btn sm" @click="onAction('edit', t)">编辑</button>
                <button v-if="t.status === 'running'" class="btn sm" @click="onAction('stop', t)">停止</button>
                <button v-if="isTerminal(t.status)" class="btn sm" @click="onAction('retry', t)">重试</button>
                <button class="btn sm" @click="onAction('copy', t)">复制</button>
                <button v-if="isTerminal(t.status)" class="btn sm danger" @click="onAction('delete', t)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <PaginationBar v-model:page="pageNum" v-model:page-size="pageSize" :total="filtered.length" />
      <div class="footnote">共 {{ filtered.length }} 条记录（domain=accuracy）· 状态口径 {{ STATUS_LABEL.succeeded }}</div>
    </section>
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
