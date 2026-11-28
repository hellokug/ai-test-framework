<script setup lang="ts">
/** 精度任务详情（对齐 v1 showAccTask + accRenderCalDetail）：
 * - 评测任务：执行历史前置右上 + 标签页布局——结果统计（4 统计卡 + 指标汇总表）、
 *   详情（失败样本三段分色 + 逐样本明细 wrong_only）、日志
 *   （work_dir 全产物 scope=all，仅激活时拉取并按 run 缓存）、执行记录（任务
 *   定义快照 + 全部轮次明细，点行切轮）；运行中 5s 自刷新只打当前 tab；
 * - judge_calibration 任务：κ/一致率 CI95/漏放率/误杀率 4 卡 + 混淆矩阵 +
 *   不一致行 + 配置快照（保持专有布局，不套标签页）。 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import { mockAccRun, mockAccSamples, mockAccTask } from "../data/mock";
import { taskAction } from "../composables/useTaskActions";
import { toast } from "../stores/toast";
import type {
  AccSample,
  CalibrationReport,
  HistoryRound,
  RunLiveStats,
  RunLogs,
  RunRecord,
  Task,
} from "../types";
import { fullTime, roundDur, roundSpan, shortTime } from "../utils/format";
import StatusLamp from "../components/StatusLamp.vue";
import AccFormDrawer from "../components/AccFormDrawer.vue";
import AccCalDrawer from "../components/AccCalDrawer.vue";
import DetailTabs from "../components/DetailTabs.vue";
import RunLogsPanel from "../components/RunLogsPanel.vue";
import SubsetStatsCard from "../components/SubsetStatsCard.vue";

type TabKey = "stats" | "detail" | "logs" | "record";
const TABS: { key: TabKey; label: string }[] = [
  { key: "stats", label: "结果统计" },
  { key: "detail", label: "详情" },
  { key: "logs", label: "日志" },
  { key: "record", label: "执行记录" },
];

const route = useRoute();
const router = useRouter();

const taskId = computed(() => String(route.params.id || ""));
const task = ref<Task | null>(null);
const run = ref<RunRecord | null>(null);
const samples = ref<AccSample[]>([]);
const samplesWrongOnly = ref(false);
const samplesErr = ref<number | null>(null);
const runLogs = ref<RunLogs | null>(null);
const roundSel = ref(1);
const activeTab = ref<TabKey>("stats");
/** 样本（按 run+wrong_only 口径）与日志（按 run）缓存：切 tab/来回切轮免重拉，
 * 5s 轮询 force=true 穿透且只打当前 tab */
const samplesCache = new Map<string, AccSample[]>();
const logsCache = new Map<number | string, RunLogs | null>();
const errDoneRuns = new Set<number | string>();
/** 运行中实时统计（GET /runs/{id}/stats partial 数据；终态 404 → null 自动回落 DB） */
const stats = ref<RunLiveStats | null>(null);
const loading = ref(true);
const loadError = ref("");
const drawer = ref<{ mode: "edit" | "copy" } | null>(null);
const calDrawer = ref<{ mode: "edit" | "copy" } | null>(null);

const rounds = computed(() => task.value?.history || []);
const isCal = computed(
  () => task.value?.spec?.task_type === "judge_calibration" || task.value?.spec?.engine === "judge_calibration",
);
const calReport = computed<CalibrationReport | null>(() => task.value?.result?.calibration_report ?? null);

/** 各 tab 说明文案（DetailTabs 尾部 hint） */
const tabHint = computed(
  () =>
    ({
      stats: "总分/样本统计 + 指标汇总表（报告路径在日志首行）",
      detail: "失败样本与逐样本三段留痕（输入/标准答案/输出），可只看答错",
      logs: "work_dir 全产物：执行日志 · junit · 样本留痕 · 运行状态",
      record: "任务定义快照 + 全部轮次明细（点行切轮）",
    })[activeTab.value],
);

async function fetchDetail(keepRound?: number): Promise<void> {
  await ensureLive();
  loading.value = !task.value;
  loadError.value = "";
  try {
    let t: Task | null;
    let resultBackup: { result?: Task["result"] } | null = null;
    if (live.value) {
      try {
        t = await A.getTask(taskId.value);
      } catch (err) {
        if (/^404/.test((err as Error).message)) {
          toast(`任务 ${taskId.value} 不存在（可能已被删除），已回到任务列表`, true);
          void router.push("/accuracy/runs");
          return;
        }
        throw err;
      }
      try {
        resultBackup = await A.getTaskResult(t.id);
      } catch {
        /* 409 非终态 */
      }
    } else {
      t = mockAccTask(taskId.value) ?? null;
      if (!t) {
        toast(`任务 ${taskId.value} 不在 mock 演示集，已回到任务列表`, true);
        void router.push("/accuracy/runs");
        return;
      }
    }
    task.value = t;
    // 校准任务：result 快照即全部（无 run 行）
    if (isCal.value) {
      if (resultBackup?.result) {
        task.value = { ...t, result: { ...t.result, ...resultBackup.result } };
      }
      return;
    }
    const rs = t.history || [];
    const want = keepRound ?? rs.length;
    roundSel.value = Math.min(Math.max(want, 1), Math.max(rs.length, 1));
    const sel = rs.length ? rs[Math.min(Math.max(want, 1), rs.length) - 1] : null;
    const runId =
      sel?.run_id || (rs.length ? null : (t.result?.run_id ?? resultBackup?.result?.run_id ?? null));
    if (runId != null) {
      if (live.value) {
        run.value = await A.getRun(runId).catch(() => null);
        await refreshStats(); // 运行中实时统计（partial；终态 404 → null 降级）
      } else {
        run.value = mockAccRun(runId);
      }
      await loadTabData(true); // 轮询/切轮后强制最新（带缓存穿透）
    } else {
      run.value = null;
      samples.value = [];
      runLogs.value = null;
    }
  } catch (err) {
    loadError.value = (err as Error).message;
  } finally {
    loading.value = false;
  }
}

/** 按当前激活 tab 拉数据：样本只在「详情」、日志只在「日志」tab 激活时请求。 */
async function loadTabData(force: boolean): Promise<void> {
  const rid = run.value?.id ?? null;
  if (rid == null) {
    samples.value = [];
    runLogs.value = null;
    return;
  }
  if (activeTab.value === "detail") {
    await loadSamples(rid, force);
  } else if (activeTab.value === "logs") {
    await loadLogs(rid, force);
  }
}

async function loadSamples(runId: number, force = false): Promise<void> {
  const wrongOnly = samplesWrongOnly.value;
  const ck = `${runId}:${wrongOnly ? 1 : 0}`;
  const hit = samplesCache.get(ck);
  if (!force && hit !== undefined) {
    samples.value = hit;
    return;
  }
  try {
    const data = live.value
      ? await A.getRunSamples(runId, { limit: 200, wrongOnly })
      : { items: mockAccSamples(runId).filter((s) => !wrongOnly || s.passed === false) };
    const items = data.items || [];
    samplesCache.set(ck, items);
    samples.value = items;
    // 执行失败样本数：全量口径，每 run 只补拉一次（wrong_only 视图也补出该数）
    if (live.value && !errDoneRuns.has(runId)) {
      errDoneRuns.add(runId);
      try {
        const full = wrongOnly ? await A.getRunSamples(runId, { limit: 200 }) : { items };
        samplesErr.value = (full.items || []).filter((s) => s.status && s.status !== "success").length;
      } catch {
        samplesErr.value = 0;
      }
    }
  } catch {
    samples.value = [];
  }
}

/** 日志 tab：scope=all 全产物分型（单文件尾部 ≤200KB×文件数）——仅本 tab 激活
 * 才拉，5s 轮询不背全量；404（旧 run 无 work_dir）降级 null */
async function loadLogs(runId: number, force = false): Promise<void> {
  if (!live.value) {
    runLogs.value = null;
    return;
  }
  const hit = logsCache.get(runId);
  if (!force && hit !== undefined) {
    runLogs.value = hit;
    return;
  }
  const data = await A.getRunLogs(runId, true).catch(() => null);
  logsCache.set(runId, data);
  runLogs.value = data;
}

/** 运行中实时统计：partial 汇总+进度+执行失败样本数（仅运行态有数据；终态/
 * 无增量产物 404 → null 降级，展示自动回落 DB 权威）。每拍 fetchDetail 都拉。 */
async function refreshStats(): Promise<void> {
  const rid = run.value?.id ?? null;
  if (rid == null || !live.value) {
    stats.value = null;
    return;
  }
  const st = task.value?.status;
  if (st !== "running" && st !== "stopping" && st !== "pending") {
    stats.value = null;
    return;
  }
  stats.value = await A.getRunStats(rid).catch(() => null); // 404 → null 降级
}

function selectRound(n: number): void {
  roundSel.value = n;
  void fetchDetail(n);
}

/** 执行历史下拉切换（原生 select change） */
function onRoundChange(e: Event): void {
  selectRound(Number((e.target as HTMLSelectElement).value));
}

/** 触发方式文案（下拉选项与轮次明细表共用；resume = 断点续推轮） */
function trigLabel(r: HistoryRound): string {
  return r.trigger === "retry" ? "重试"
    : r.trigger === "resume" ? "续推"
    : r.trigger === "scheduled" ? "定时" : "运行";
}

/** 下拉选项文案（chips 时代的触发方式/状态/得分平铺进选项） */
function roundLabel(r: HistoryRound, i: number): string {
  const trig = trigLabel(r);
  const mark = r.status === "succeeded" ? "✓" : r.status === "failed" ? "✕" : "…";
  const rate = r.pass_rate != null ? ` ${(r.pass_rate * 100).toFixed(1)}%` : "";
  return `#${i + 1} ${trig}${mark}${rate} · ${fullTime(r.started_at)}`;
}

/** 轮次明细表状态标记（与 roundLabel 同口径） */
function roundMark(r: HistoryRound): string {
  return r.status === "succeeded" ? "✓ " : r.status === "failed" ? "✕ " : "… ";
}

/** 轮次明细表错误列截断（完整内容走 title 悬浮） */
const shortErr = (e?: string): string => (!e ? "—" : e.length > 60 ? `${e.slice(0, 60)}…` : e);

function toggleWrong(): void {
  samplesWrongOnly.value = !samplesWrongOnly.value;
  const runId = run.value?.id;
  if (runId != null) void loadSamples(runId);
}

/** 复制指定轮的 spec（执行记录表行内按钮） */
function copyRoundSpec(r: HistoryRound): void {
  if (!r?.spec) return;
  void navigator.clipboard
    .writeText(JSON.stringify(r.spec, null, 2))
    .then(() => toast("已复制该轮 spec"))
    .catch(() => toast("复制失败（剪贴板权限）", true));
}

/* ---------------- 派生视图（评测任务） ---------------- */

/** 运行中实时数据（stats 仅运行态有值；终态 404 → null，展示自动回落 DB 权威） */
const liveStats = computed(() => {
  const st = task.value?.status;
  return st === "running" || st === "stopping" || st === "pending" ? stats.value : null;
});
/** 运行进度（含预热拍）：stats 优先；stats 尚未起（旧后端/首拍）降级 DB 心跳
 * run.details.progress（{type,phase,done,total}，与 stats.progress 同形多 type 键）。
 * agentic 基准（bfcl_v4 等）首样本落盘前主进度恒 0/N，phase/warmup 是唯一真实进度。 */
const liveProg = computed<RunLiveStats["progress"] | null>(() => {
  const st = task.value?.status;
  if (st !== "running" && st !== "stopping" && st !== "pending") return null;
  const db = run.value?.details?.progress as RunLiveStats["progress"] | undefined;
  return liveStats.value?.progress ?? db ?? null;
});
const progPct = computed<number | null>(() => {
  const p = liveProg.value;
  return p?.total ? Math.round((p.done / p.total) * 1000) / 10 : null;
});
/** 指标摘要视图：终态 DB 权威在前，运行中 partial 行接替（threshold/passed=
 * None 等收口判定行；空数组 truthy，按 length 判——运行中 /runs/{id} 恒 []） */
const summaries = computed(() => {
  const db = run.value?.summaries || [];
  if (db.length) return db;
  return liveStats.value?.summaries || [];
});
const overall = computed(() => summaries.value.find((s) => !s.dataset) ?? null);
const failures = computed(() => run.value?.details?.failures || []);
/** 子集级统计（bfcl_v4 等多子集基准；collect 落 run.details.subsets，旧运行无此键不显示） */
const subsetStats = computed(() => run.value?.details?.subsets);
const dsLabel = computed(() => {
  const ds = task.value?.spec?.tools?.datasets;
  return (Array.isArray(ds) ? ds.join(" · ") : String(ds || task.value?.spec?.dataset || "")) || "—";
});
const runErr = computed(
  () => (task.value?.error || (run.value?.status === "error" ? run.value.error : "")) || "",
);
const dispStatus = computed(() =>
  task.value?.status === "succeeded" && runErr.value ? "failed" : task.value?.status,
);
/** 任务定义快照的目标行（model · profile 合并一格） */
const targetLabel = computed(() => {
  const t = task.value?.spec?.target;
  if (!t) return "—";
  return [t.model as string | undefined, t.profile as string | undefined].filter(Boolean).join(" · ") || "—";
});

/* ---------------- 三段分色块字段抽取（v1 accTriBlocks 口径） ---------------- */

function triFields(s: Record<string, unknown>): { input: string; gold: string; out: string } {
  const input = String(s.question ?? s.input ?? s.prompt ?? s.user_input ?? "").trim();
  const golds = [s.target, s.correct_answer, s.expected, s.answer].filter(
    (v) => v != null && String(v).trim() !== "",
  );
  const outs = [
    s.extracted_prediction ? `提取答案：${String(s.extracted_prediction)}` : "",
    s.prediction || s.output || s.response || s.generated || s.actual || "",
  ].filter(Boolean);
  return { input, gold: [...new Set(golds.map(String))].join("\n"), out: outs.join("\n") };
}

/* summary 只留首行前 40 字：SWE 的 答/标 是整段 patch，内联进 summary 会撑爆标题行 */
function brief(v: unknown): string {
  const first = String(v ?? "").trim().split("\n").find(Boolean) ?? "";
  return first.length > 40 ? `${first.slice(0, 40)}…` : first;
}

/* ---------------- 运行中自刷新 ---------------- */

let refreshTimer: ReturnType<typeof setTimeout> | null = null;
function scheduleRefresh(): void {
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = null;
  const st = task.value?.status;
  if (st !== "running" && st !== "stopping" && st !== "pending") return;
  refreshTimer = setTimeout(async () => {
    if (route.params.id !== taskId.value) return;
    await fetchDetail(roundSel.value);
    scheduleRefresh();
  }, 5000);
}

watch(
  taskId,
  async () => {
    task.value = null;
    run.value = null;
    samples.value = [];
    samplesErr.value = null;
    runLogs.value = null;
    samplesCache.clear();
    logsCache.clear();
    errDoneRuns.clear();
    stats.value = null;   // 防上一任务的 partial 残留进新任务的首拍
    await fetchDetail();
    scheduleRefresh();
  },
  { immediate: true },
);
// 切 tab 触发对应数据懒拉（DetailTabs v-model 只改值；优先吃缓存）
watch(activeTab, () => {
  if (live.value) void loadTabData(false);
});
watch(
  () => task.value?.status,
  () => scheduleRefresh(),
);
onBeforeUnmount(() => {
  if (refreshTimer) clearTimeout(refreshTimer);
});

async function onAction(action: "run" | "stop" | "resume" | "retry" | "delete" | "edit" | "copy"): Promise<void> {
  const t = task.value;
  if (!t) return;
  if (action === "edit" || action === "copy") {
    if (!live.value) {
      toast("该操作需 live 模式（后端启动后）可用", true);
      return;
    }
    if (action === "edit" && ["running", "stopping"].includes(t.status)) {
      toast(`运行中/停止中的任务不可编辑（当前 ${t.status}）`, true);
      return;
    }
    if (isCal.value) {
      calDrawer.value = { mode: action };
      return;
    }
    drawer.value = { mode: action };
    return;
  }
  const ok = await taskAction(action, t, {
    api: A,
    onDeleted: () => {
      void router.push("/accuracy/runs");
    },
  });
  if (ok) await fetchDetail(roundSel.value);
}

/* 校准视图派生 */
const cm = computed(() => calReport.value?.confusion_matrix?.["行=人工分,列=判官分"] || {});
const cmLevels = computed(() => Object.keys(cm.value));
const disRows = computed(() => calReport.value?.disagree_rows || []);
</script>

<template>
  <div class="wrap">
    <template v-if="loading && !task">
      <header class="phead"><div><h1>加载中…</h1><div class="crumb">task {{ taskId }}</div></div></header>
      <section class="card"><div class="empty">正在加载任务详情…</div></section>
    </template>
    <template v-else-if="loadError">
      <header class="phead">
        <div><h1>加载失败</h1><div class="crumb">task {{ taskId.slice(0, 8) }}</div></div>
        <div class="phead-r"><button class="btn" @click="router.push('/accuracy/runs')">← 任务列表</button></div>
      </header>
      <section class="card"><div class="empty">加载失败：{{ loadError }}（后端未启动或网络异常？）</div></section>
    </template>
    <template v-else-if="task">
      <header class="phead">
        <div>
          <h1 class="dh">
            {{ task.name || "(未命名)" }} <StatusLamp :status="(dispStatus as never)" />
            <span v-if="isCal" class="tag">判官校准</span>
          </h1>
          <div class="crumb">
            #{{ task.id.slice(0, 8) }} · 引擎 {{ isCal ? "judge_calibration" : (task.spec?.engine || run?.details?.tool || "自研") }}
            · 数据集 {{ isCal ? (task.spec?.dataset || "—") : dsLabel }}
            <template v-if="task.spec?.version"> · 版本 {{ task.spec.version }}</template>
            · 模型 {{ task.spec?.target?.profile || task.spec?.target?.model || (isCal ? (task.spec?.judge?.profile || task.spec?.judge?.model || "—") : "—") }}
            · {{ shortTime(task.started_at || task.created_at) || "未开始" }}
            <template v-if="rounds.length"> · 第 {{ roundSel }} / {{ rounds.length }} 轮</template>
            <template v-if="liveProg"> · {{ liveProg.phase || "运行中" }} {{ liveProg.done }}<template v-if="liveProg.total != null"> / {{ liveProg.total }}</template><template v-if="progPct !== null">（{{ progPct }}%）</template></template>
          </div>
        </div>
        <div class="phead-r">
          <label v-if="rounds.length" class="rnd-wrap">
            <span class="rnd-lab">执行历史</span>
            <select class="in rnd-sel" :value="roundSel" aria-label="选择执行轮次" @change="onRoundChange">
              <option v-for="(r, i) in rounds" :key="i" :value="i + 1">{{ roundLabel(r, i) }}</option>
            </select>
          </label>
          <button v-if="task.status === 'pending'" class="btn" @click="onAction('run')">
            ▶ 运行
          </button>
          <button v-if="task.status === 'pending' || ['succeeded','failed','cancelled','stale'].includes(task.status)" class="btn" @click="onAction('edit')">编辑</button>
          <button v-if="['running', 'stopping'].includes(task.status)" class="btn" @click="onAction('stop')">■ 停止</button>
          <button
            v-if="!isCal && ['failed', 'cancelled', 'stale'].includes(task.status)"
            class="btn"
            @click="onAction('resume')"
          >
            ⏩ 断点续推
          </button>
          <button v-if="['succeeded','failed','cancelled','stale'].includes(task.status)" class="btn" @click="onAction('retry')">重试</button>
          <button class="btn" @click="onAction('copy')">复制</button>
          <button v-if="['pending','succeeded','failed','cancelled','stale'].includes(task.status)" class="btn danger" @click="onAction('delete')">删除</button>
          <button class="btn" @click="fetchDetail(roundSel)">刷新</button>
          <button class="btn" @click="router.push('/accuracy/runs')">← 任务列表</button>
        </div>
      </header>

      <!-- ============ 校准任务：κ 统计 + 混淆矩阵（专有布局，不套标签页） ============ -->
      <template v-if="isCal">
        <section v-if="task.error" class="card" style="border-color: color-mix(in srgb, var(--bad) 40%, transparent)">
          <div class="card-head"><h3 style="color: var(--bad)">执行错误</h3></div>
          <pre class="dump" style="margin: 12px">{{ task.error }}</pre>
        </section>
        <template v-if="calReport?.metrics">
          <section class="stats">
            <div class="stat" :class="Number(calReport.metrics.kappa) < 0.6 ? 's-bad' : 's-ok'">
              <div class="lab">Cohen's κ</div>
              <div class="val num">{{ calReport.metrics.kappa }}</div>
              <div class="foot"><span>{{ Number(calReport.metrics.kappa) < 0.6 ? "▼" : "▲" }} {{ calReport.metrics.kappa_verdict }}</span></div>
            </div>
            <div class="stat s-ac">
              <div class="lab">一致率</div>
              <div class="val num">{{ (Number(calReport.metrics.agreement) * 100).toFixed(1) }}%</div>
              <div class="foot"><span>95%CI {{ calReport.metrics.agreement_ci95[0] }} ~ {{ calReport.metrics.agreement_ci95[1] }}</span></div>
            </div>
            <div class="stat" :class="Number(calReport.metrics['miss_rate_漏放']) > 0.05 ? 's-bad' : 's-warn'">
              <div class="lab">漏放率（人工0判1）</div>
              <div class="val num">{{ (Number(calReport.metrics['miss_rate_漏放']) * 100).toFixed(1) }}%</div>
              <div class="foot"><span>漏放 → 精度报告虚高</span></div>
            </div>
            <div class="stat" :class="Number(calReport.metrics['kill_rate_误杀']) > 0.1 ? 's-bad' : 's-warn'">
              <div class="lab">误杀率（人工1判0）</div>
              <div class="val num">{{ (Number(calReport.metrics['kill_rate_误杀']) * 100).toFixed(1) }}%</div>
              <div class="foot"><span>误杀 → 精度报告偏低</span></div>
            </div>
          </section>
          <section v-if="calReport.partial" class="card" style="padding: 10px 16px; background: color-mix(in srgb, var(--warn) 10%, transparent)">
            <span style="font-size: 12.5px">⚠ 部分报告（被停止）：有效 {{ calReport.metrics.n_valid }}/{{ calReport.metrics.n }} 行，仅作排查参考</span>
          </section>
          <section class="card">
            <div class="card-head">
              <h3>混淆矩阵（校准明细）</h3>
              <span class="sub">行 = 人工分 · 列 = 判官分；对角线 = 判对 · 样本 n={{ calReport.metrics.n }} · 有效 {{ calReport.metrics.n_valid }} · 解析失败 {{ calReport.metrics.parse_failures }}</span>
            </div>
            <table style="margin: 12px">
              <thead>
                <tr><th>人工 ↓ / 判官 →</th><th v-for="j in cmLevels" :key="j" class="num">{{ j }}</th></tr>
              </thead>
              <tbody>
                <tr v-for="h in cmLevels" :key="h">
                  <td class="mono">{{ h }}</td>
                  <td v-for="j in cmLevels" :key="j" class="num mono">{{ cm[h]?.[j] ?? 0 }}</td>
                </tr>
              </tbody>
            </table>
            <div class="footnote">κ ≥0.6 才建议出正式精度报告；漏放/误杀方向见上方统计——调 rubric 措辞或换判官后重新校准</div>
          </section>
          <section class="card">
            <div class="card-head"><h3>不一致行（{{ disRows.length }}）</h3><span class="sub">判官与人工标注不一致的样本，是 rubric 措辞改进的直接输入</span></div>
            <table>
              <thead><tr><th>#</th><th>题目</th><th>人工分</th><th>判官分</th><th>方向</th></tr></thead>
              <tbody>
                <tr v-if="!disRows.length"><td colspan="5" class="empty">全部一致 ✓</td></tr>
                <tr v-for="d in disRows" :key="d.i">
                  <td class="mono">{{ d.i }}</td>
                  <td class="dim">{{ d.question }}</td>
                  <td class="num mono">{{ d.human }}</td>
                  <td class="num mono">{{ d.judge }}</td>
                  <td><span class="lamp" :class="d.human === 0 || d.human === '0' ? 'bad' : 'idle'"><i></i>{{ d.human === 0 || d.human === "0" ? "漏放" : "误杀" }}</span></td>
                </tr>
              </tbody>
            </table>
          </section>
          <section class="card">
            <div class="card-head"><h3>任务配置快照</h3><span class="sub">校准结论只对这份配置（判官 + rubric 指纹）有效</span></div>
            <div class="kv" style="padding: 12px 16px">
              <span class="k">校准集</span><span class="v mono">{{ calReport.dataset || task.spec?.dataset || "—" }}</span>
              <span class="k">判官</span><span class="v mono">{{ calReport.judge || task.spec?.judge?.profile || task.spec?.judge?.model || "—" }}</span>
              <span class="k">rubric</span>
              <span class="v mono">id {{ task.spec?.rubric_id || "内联" }} · 指纹 {{ calReport.rubric_sha256_12 || "—" }}{{ task.spec?.limit ? ` · 抽样 ${task.spec.limit} 行` : " · 全量" }}</span>
            </div>
          </section>
        </template>
        <section v-else class="card">
          <div class="empty">
            {{ ["pending", "running", "stopping"].includes(task.status) ? "校准中…（逐行调判官，本页每 5 秒自动刷新）" : "暂无校准结果" }}
          </div>
        </section>
      </template>

      <!-- ============ 评测任务：四标签页 ============ -->
      <template v-else>
        <section v-if="runErr" class="card" style="border-color: color-mix(in srgb, var(--bad) 40%, transparent)">
          <div class="card-head"><h3 style="color: var(--bad)">执行错误</h3></div>
          <pre class="dump" style="margin: 12px">{{ runErr }}</pre>
        </section>

        <DetailTabs v-model="activeTab" :tabs="TABS" :hint="tabHint" />

        <template v-if="activeTab === 'stats'">
          <section class="stats">
            <div class="stat s-ok">
              <div class="lab">总分（overall）</div>
              <div class="val num">{{ overall?.value != null ? `${(Number(overall.value) * 100).toFixed(1)}%` : "—" }}</div>
              <div class="foot">
                <span v-if="overall?.passed != null" :style="{ color: overall.passed ? 'var(--ok)' : 'var(--bad)' }">
                  {{ overall.passed ? "▲ 达标" : "▼ 未达标" }}{{ overall.threshold != null ? `（阈值 ${overall.threshold}）` : "" }}
                </span>
                <span v-else>评估层口径（run 指标摘要）</span>
              </div>
            </div>
            <div class="stat s-ac">
              <div class="lab">样本数</div>
              <div class="val num">
                <template v-if="liveProg">{{ liveProg.done }}<template v-if="liveProg.total != null"> / {{ liveProg.total }}</template></template>
                <template v-else>{{ run?.total_cases ?? task.result?.total_cases ?? "—" }}</template>
              </div>
              <div class="foot">
                <span v-if="liveProg?.warmup">预热 · {{ liveProg.warmup.label }} {{ liveProg.warmup.done }}/{{ liveProg.warmup.total ?? "?" }}（主进度开动前的正常阶段）</span>
                <span v-else-if="liveProg">{{ liveProg.phase || "运行中实时" }} · 逐样本明细见「详情」标签页</span>
                <span v-else>逐样本明细见「详情」标签页</span>
              </div>
            </div>
            <div class="stat s-bad">
              <div class="lab">执行失败样本</div>
              <div class="val num">{{ liveStats?.error_samples ?? samplesErr ?? "—" }}</div>
              <div class="foot"><span>模型调用异常 / 未出分</span></div>
            </div>
            <div class="stat s-warn">
              <div class="lab">耗时</div>
              <div class="val sm">{{ roundDur(rounds[roundSel - 1] || task) ?? "—" }}</div>
              <div class="foot"><span>{{ roundSpan(rounds[roundSel - 1]?.started_at || task.started_at, rounds[roundSel - 1]?.finished_at || task.finished_at) }}</span></div>
            </div>
          </section>

          <section class="card">
            <div class="card-head">
              <h3>指标汇总</h3>
              <span class="sub">metric × 数据集/分组 · overall 行 = 全 dataset 按 N 加权 · 数据源 run 指标摘要（DB 权威）</span>
            </div>
            <table>
              <thead>
                <tr><th>指标</th><th>数据集 / 分组</th><th>值</th><th>阈值</th><th>N</th><th>结果</th></tr>
              </thead>
              <tbody>
                <tr v-if="!summaries.length"><td colspan="6" class="empty">暂无指标摘要（运行中或旧版本运行）</td></tr>
                <tr v-for="(s, i) in summaries" :key="i" :style="{ fontWeight: s.dataset ? 400 : 650 }">
                  <td class="mono">{{ s.metric }}</td>
                  <td :class="s.dataset ? 'dim' : ''">{{ s.dataset || "overall" }}{{ s.group ? ` · ${s.group}` : "" }}</td>
                  <td class="num mono">{{ s.value ?? "—" }}</td>
                  <td class="num dim">{{ s.threshold ?? "—" }}</td>
                  <td class="num">{{ s.count ?? "—" }}</td>
                  <td>
                    <span v-if="s.passed == null" class="faint">—</span>
                    <span v-else class="lamp" :class="s.passed ? 'ok' : 'bad'"><i></i>{{ s.passed ? "达标" : "未达标" }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </section>

          <SubsetStatsCard v-if="subsetStats" :subsets="subsetStats" />
        </template>

        <template v-else-if="activeTab === 'detail'">
          <section class="card">
            <div class="card-head">
              <h3>失败样本（{{ failures.length }}）</h3>
              <span class="sub">完整可追溯 · 详情落盘 failures.jsonl（全文见「日志」标签页）</span>
            </div>
            <div style="padding: 10px 14px 14px">
              <div v-if="!failures.length" class="empty">无失败样本记录</div>
              <details v-for="(f, i) in failures" :key="i" class="exp-card bad">
                <summary>✕ {{ f.case_id || f.case || f.id || f.sample_id || `#${i + 1}` }}</summary>
                <div v-if="f.reason || f.error || f.why || f.detail" class="kv" style="margin-top: 8px">
                  <span class="k">原因</span><span class="v"><pre>{{ String(f.reason || f.error || f.why || f.detail) }}</pre></span>
                </div>
                <div v-for="(v, k) in ({ 输入: triFields(f).input, 标准答案: triFields(f).gold, 模型输出: triFields(f).out }) as Record<string, string>" :key="k">
                  <div v-if="v" class="tri" :class="k === '输入' ? 'tri-in' : k === '标准答案' ? 'tri-gold' : 'tri-out'">
                    <div class="t">{{ k }}</div>
                    <pre>{{ v }}</pre>
                  </div>
                </div>
              </details>
            </div>
          </section>

          <section v-if="run?.id" class="card">
            <div class="card-head">
              <h3>逐样本明细（{{ samples.length }}）</h3>
              <label class="fitem" style="cursor: pointer"><input v-model="samplesWrongOnly" type="checkbox" @change="toggleWrong" /> 只看答错</label>
            </div>
            <div style="padding: 10px 14px 14px">
              <div v-if="!samples.length" class="empty">{{ samplesWrongOnly ? "无答错样本 ✓" : "暂无样本记录" }}</div>
              <details v-for="(s, i) in samples" :key="i" class="exp-card">
                <summary>
                  {{ s.passed === true ? "✓" : s.passed === false ? "✕" : "—" }}
                  {{ s.dataset || "—" }} #{{ s.index ?? s.sample_id ?? "?" }} · 得分 {{ s.score == null ? "—" : typeof s.score === "number" ? s.score.toFixed(2) : s.score }}
                  {{ s.extracted_prediction ? ` · 答 ${brief(s.extracted_prediction)}` : "" }}{{ s.target ? ` · 标 ${brief(s.target)}` : "" }}
                </summary>
                <div v-for="(v, k) in ({ 输入: triFields(s as Record<string, unknown>).input, 标准答案: triFields(s as Record<string, unknown>).gold, 模型输出: triFields(s as Record<string, unknown>).out }) as Record<string, string>" :key="k">
                  <div v-if="v" class="tri" :class="k === '输入' ? 'tri-in' : k === '标准答案' ? 'tri-gold' : 'tri-out'">
                    <div class="t">{{ k }}</div>
                    <pre>{{ v }}</pre>
                  </div>
                </div>
                <div v-if="s.explanation" class="kv" style="margin-top: 8px"><span class="k">判定说明</span><span class="v"><pre>{{ s.explanation }}</pre></span></div>
                <div v-if="s.judge_summary" class="kv"><span class="k">评委</span><span class="v"><pre>{{ JSON.stringify(s.judge_summary, null, 2) }}</pre></span></div>
                <div v-if="s.status && s.status !== 'success'" class="kv"><span class="k">评分状态</span><span class="v"><pre>{{ s.status }}</pre></span></div>
              </details>
            </div>
          </section>
        </template>

        <template v-else-if="activeTab === 'logs'">
          <section class="card">
            <div class="card-head">
              <h3>执行日志与产物</h3>
              <span class="sub">work_dir 一层全产物（单文件超 200KB 留尾部并标注）· 运行中随页面 5s 刷新</span>
            </div>
            <RunLogsPanel :logs="runLogs" :keylines="true" />
          </section>
        </template>

        <template v-else-if="activeTab === 'record'">
          <section class="card">
            <div class="card-head"><h3>任务信息</h3><span class="sub">任务定义快照（spec）与元数据</span></div>
            <table class="kv-t">
              <tbody>
                <tr><th>任务 ID</th><td class="mono">#{{ task.id }}</td></tr>
                <tr><th>创建时间</th><td class="mono">{{ task.created_at || "—" }}</td></tr>
                <tr><th>引擎</th><td class="mono">{{ task.spec?.engine || run?.details?.tool || "自研" }}</td></tr>
                <tr><th>目标</th><td class="mono">{{ targetLabel }}</td></tr>
                <tr><th>数据集</th><td class="mono">{{ dsLabel }}</td></tr>
                <tr v-if="task.spec?.version"><th>被测版本</th><td>{{ task.spec.version }}</td></tr>
                <tr v-if="task.spec?.limit"><th>抽样</th><td class="mono">前 {{ task.spec.limit }} 行</td></tr>
                <tr v-if="task.retry_of"><th>重试来源</th><td class="mono">#{{ task.retry_of }}</td></tr>
              </tbody>
            </table>
          </section>

          <section class="card">
            <div class="card-head">
              <h3>轮次明细</h3>
              <span class="sub">全部执行轮次 · 点击行切换到该轮（与右上「执行历史」联动）</span>
            </div>
            <table>
              <thead>
                <tr>
                  <th>#</th><th>触发</th><th>状态</th><th>开始</th><th>耗时</th>
                  <th style="text-align: right">得分</th><th>run</th><th>spec</th><th>错误</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="!rounds.length"><td colspan="9" class="empty">尚无执行轮次（任务还没跑过）</td></tr>
                <tr
                  v-for="(r, i) in rounds"
                  :key="i"
                  class="rnd-row"
                  :class="{ cur: roundSel === i + 1 }"
                  @click="selectRound(i + 1)"
                >
                  <td class="mono">{{ i + 1 }}</td>
                  <td>{{ trigLabel(r) }}</td>
                  <td>{{ roundMark(r) }}{{ r.status || "—" }}</td>
                  <td class="mono">{{ shortTime(r.started_at) || "—" }}</td>
                  <td class="mono">{{ roundDur(r) ?? "—" }}</td>
                  <td class="num mono">{{ r.pass_rate != null ? `${(r.pass_rate * 100).toFixed(1)}%` : "—" }}</td>
                  <td class="mono">{{ r.run_id ?? "—" }}</td>
                  <td>
                    <button v-if="r.spec" class="btn sm" @click.stop="copyRoundSpec(r)">复制</button>
                    <span v-else class="faint">—</span>
                  </td>
                  <td class="err-cell" :title="r.error || ''">{{ shortErr(r.error) }}</td>
                </tr>
              </tbody>
            </table>
          </section>
        </template>
      </template>
    </template>
  </div>
  <AccFormDrawer
    v-if="drawer && task"
    :mode="drawer.mode"
    :task="task"
    @close="drawer = null"
    @saved="fetchDetail(roundSel)"
  />
  <AccCalDrawer
    v-if="calDrawer && task"
    :task="task"
    :mode="calDrawer.mode"
    @close="calDrawer = null"
    @saved="fetchDetail(roundSel)"
  />
</template>

<style scoped>
.rnd-wrap { display: flex; align-items: center; gap: 6px; margin-right: 4px; }
.rnd-lab { font-size: 12.5px; color: var(--tx2); white-space: nowrap; }
.kv-t th { text-align: left; color: var(--tx2); font-weight: 500; width: 130px; white-space: nowrap; }
.rnd-row { cursor: pointer; }
.rnd-row:hover td { background: color-mix(in srgb, var(--ac) 6%, transparent); }
.rnd-row.cur td { background: color-mix(in srgb, var(--ac) 10%, transparent); }
.err-cell { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--bad); }
</style>
