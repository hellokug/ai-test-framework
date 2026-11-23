<script setup lang="ts">
/** 功能域任务详情：任务头（执行历史前置到右上角，轮次切换更显眼）+ 标签页
 * 布局——汇总（统计卡+场景汇总）、用例结果（关键词过滤）、日志（work_dir
 * 全产物分型 scope=all：执行日志/junit/用例原始留痕/运行状态，仅激活时拉取
 * 并按 run_id 缓存）、任务记录（任务定义快照 + 全部轮次明细，点行切轮）。
 * 该轮错误横幅与运行中进度 note 常驻标签栏上方。运行中 5s 自刷新只拉当前
 * tab 的数据；失败用例请求留痕（头体/断言行/脱敏）按 roadmap P2 对齐。 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockCases, mockRun, mockTask } from "../data/mock";
import { taskAction } from "../composables/useTaskActions";
import { toast } from "../stores/toast";
import {
  isTerminal,
  type CaseRecord,
  type HistoryRound,
  type RunLogFile,
  type RunLogs,
  type RunRecord,
  type Task,
} from "../types";
import { pct, roundDur, roundSpan, shortId } from "../utils/format";
import StatusLamp from "../components/StatusLamp.vue";
import ScoreBar from "../components/ScoreBar.vue";
import CaseDetailBlock from "../components/CaseDetailBlock.vue";
import TaskFormDrawer from "../components/TaskFormDrawer.vue";
import ScriptFormDrawer from "../components/ScriptFormDrawer.vue";

type TabKey = "summary" | "cases" | "logs" | "record";
const TABS: { key: TabKey; label: string }[] = [
  { key: "summary", label: "汇总" },
  { key: "cases", label: "用例结果" },
  { key: "logs", label: "日志" },
  { key: "record", label: "任务记录" },
];

const route = useRoute();
const router = useRouter();

const taskId = computed(() => String(route.params.id || ""));
const task = ref<Task | null>(null);
const run = ref<RunRecord | null>(null);
const cases = ref<CaseRecord[]>([]);
const runLogs = ref<RunLogs | null>(null);
const roundSel = ref<number>(1); // 1-based 轮次，从「执行历史」chips 切换
const activeTab = ref<TabKey>("summary");
/** cases/logs 按 run_id 缓存：切 tab 免重拉，5s 轮询只打当前 tab（force 时穿透） */
const casesCache = new Map<number | string, CaseRecord[]>();
const logsCache = new Map<number | string, RunLogs | null>();
const loading = ref(true);
const loadError = ref("");
const caseKw = ref("");
const drawer = ref<{ mode: "edit" | "copy"; task: Task } | null>(null);
/** 用例「编辑」直达：定位包含该行的脚本并打开编辑（高亮目标行） */
const caseEditDrawer = ref<{ scriptId: string; rowId: string } | null>(null);

const rounds = computed(() => task.value?.history || []);
const selRound = computed(() => rounds.value[Math.max(roundSel.value - 1, 0)] || null);
/** 该轮错误（横幅数据源）：当轮 history.error → 任务级 error → run.error（status=error 时）。
 * fail-fast 轮（spec 校验炸、场景没跑起来）error 在 history 条目上，这里兜住展示。 */
const roundError = computed(
  () =>
    selRound.value?.error ||
    task.value?.error ||
    (run.value?.status === "error" ? (run.value?.error ?? "") : "") ||
    "",
);
/** 运行中当前动作：场景级进度帧落 run.details.progress.note（如「场景 s2_json 执行中」） */
const curNote = computed(() => {
  const st = task.value?.status;
  if (st !== "running" && st !== "stopping") return "";
  return run.value?.details?.progress?.note || "";
});
/** 日志文件大小展示 */
const fmtSize = (n: number): string =>
  n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;

/** 日志 tab 分节：group → 中文标题（未知子目录名兜底），按固定序排 */
const GROUP_LABELS: Record<string, string> = {
  logs: "场景执行日志（subprocess stdout/stderr）",
  junit: "junit 报告（评估留档）",
  results: "用例原始留痕（jsonl）",
  root: "运行状态/根目录产物",
};
const logsGroups = computed<{ key: string; label: string; files: RunLogFile[] }[]>(() => {
  const byKey = new Map<string, RunLogFile[]>();
  for (const f of runLogs.value?.items || []) {
    const g = f.group || "logs";
    const bucket = byKey.get(g);
    if (bucket) bucket.push(f);
    else byKey.set(g, [f]);
  }
  const order = ["logs", "junit", "results", "root"];
  return [...byKey.entries()]
    .sort((a, b) => {
      const ia = order.indexOf(a[0]);
      const ib = order.indexOf(b[0]);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a[0].localeCompare(b[0]);
    })
    .map(([key, files]) => ({ key, label: GROUP_LABELS[key] || `${key}/ 产物`, files }));
});

async function fetchDetail(keepRound?: number): Promise<void> {
  await ensureLive(); // boot 探活就绪再取数（首次直链进入时探活可能未返回）
  loading.value = !task.value;
  loadError.value = "";
  try {
    let t: Task | null;
    let resultBackup: { result?: Task["result"] } | null = null;
    if (live.value) {
      try {
        t = await F.getTask(taskId.value);
      } catch (err) {
        if (/^404/.test((err as Error).message)) {
          toast(`任务 ${taskId.value} 不存在（可能已被删除），已回到任务列表`, true);
          void router.push("/functional/runs");
          return;
        }
        throw err;
      }
      try {
        resultBackup = await F.getTaskResult(t.id);
      } catch {
        /* 409 非终态 */
      }
    } else {
      t = mockTask(taskId.value) ?? null;
      if (!t) {
        toast(`任务 ${taskId.value} 不在 mock 演示集，已回到任务列表`, true);
        void router.push("/functional/runs");
        return;
      }
    }
    task.value = t;
    // 轮次选择：默认看最新一轮；run_id 严格取所选轮自己的（旧数据无 history 沿用 result 快照）
    const rs = t.history || [];
    const want = keepRound ?? rs.length;
    roundSel.value = Math.min(Math.max(want, 1), Math.max(rs.length, 1));
    const sel = rs.length ? rs[Math.min(Math.max(want, 1), rs.length) - 1] : null;
    const runId = sel?.run_id || (rs.length ? null : (t.result?.run_id ?? resultBackup?.result?.run_id ?? null));
    if (runId != null) {
      if (live.value) {
        run.value = await F.getRun(runId).catch(() => null);
        await loadTabData(true); // 轮询/切轮后强制最新（带 run_id 缓存穿透）
      } else {
        run.value = mockRun(runId);
        cases.value = mockCases(runId);
        runLogs.value = null;
      }
    } else {
      run.value = null;
      cases.value = [];
      runLogs.value = null;
    }
  } catch (err) {
    loadError.value = (err as Error).message;
  } finally {
    loading.value = false;
  }
}

/** 按当前激活 tab 拉数据：用例结果/日志只在对应 tab 激活时请求——运行中 5s
 * 轮询不背全量产物（scope=all 单文件尾部可达 200KB×文件数）。 */
async function loadTabData(force: boolean): Promise<void> {
  const rid = run.value?.id ?? null;
  if (rid == null) {
    cases.value = [];
    runLogs.value = null;
    return;
  }
  if (activeTab.value === "cases") {
    const hit = casesCache.get(rid);
    if (!force && hit !== undefined) {
      cases.value = hit;
      return;
    }
    const c = await F.getRunCases(rid).catch(() => ({ items: [] as CaseRecord[] }));
    casesCache.set(rid, c.items || []);
    cases.value = c.items || [];
  } else if (activeTab.value === "logs") {
    const hit = logsCache.get(rid);
    if (!force && hit !== undefined) {
      runLogs.value = hit;
      return;
    }
    // RISK: scope=all 全产物单文件尾部 ≤200KB×文件数——靠「仅日志 tab 激活才拉」控量，
    // 若以后把日志拉取挪回无条件路径，运行中 5s 轮询会背全量载荷
    const l = await F.getRunLogs(rid, true).catch(() => null); // 404（旧 run 无 work_dir）→ null 降级
    logsCache.set(rid, l);
    runLogs.value = l;
  }
}

function switchTab(tab: TabKey): void {
  if (activeTab.value === tab) return;
  activeTab.value = tab;
  if (live.value) void loadTabData(false); // 切 tab 优先吃缓存
}

function selectRound(n: number): void {
  roundSel.value = n;
  void fetchDetail(n);
}

/** 执行历史下拉切换（原生 select change） */
function onRoundChange(e: Event): void {
  selectRound(Number((e.target as HTMLSelectElement).value));
}

/* ---------------- 派生视图 ---------------- */

const summaries = computed(() =>
  (run.value?.summaries || []).filter((x) => (x.dataset || "").startsWith("pytest:")),
);
const overall = computed(
  () => (run.value?.summaries || []).find((x) => x.metric === "pass_rate" && !x.dataset) ?? null,
);
const totalCases = computed(
  () =>
    (run.value?.total_cases || 0) ||
    summaries.value.reduce((a, x) => a + (x.count || 0), 0) ||
    (task.value?.result?.total_cases ?? 0),
);
const errorCases = computed(() => run.value?.error_cases ?? task.value?.result?.error_cases ?? 0);
const passedCases = computed(() => cases.value.filter((x) => (x.metrics || []).some((m) => m.passed === true)).length);
const failedCases = computed(() => cases.value.filter((x) => (x.metrics || []).some((m) => m.passed === false)).length);
const progressPct = computed(() => {
  const p = run.value?.details?.progress;
  return p && p.total ? Math.round(((p.done || 0) / p.total) * 100) : null;
});
const filteredCases = computed(() => {
  const k = caseKw.value.trim().toLowerCase();
  if (!k) return cases.value;
  return cases.value.filter((x) =>
    `${x.id ?? ""} ${x.external_key ?? ""} ${x.error ?? ""}`.toLowerCase().includes(k),
  );
});
function caseVerdict(x: CaseRecord): "passed" | "failed" | "unknown" {
  if ((x.metrics || []).some((m) => m.passed === true)) return "passed";
  if ((x.metrics || []).some((m) => m.passed === false)) return "failed";
  return "unknown";
}
const failedList = computed(() => filteredCases.value.filter((x) => caseVerdict(x) === "failed"));
const passedList = computed(() => filteredCases.value.filter((x) => caseVerdict(x) === "passed"));
function caseKey(x: CaseRecord): string {
  return x.external_key || x.id || JSON.stringify(x).length + Math.random().toString(36).slice(2, 6);
}

/** 任务记录 tab：定义快照要展示的目标行（model · profile 合并一格） */
const targetLabel = computed(() => {
  const t = task.value?.spec?.target;
  if (!t) return "—";
  return [t.model as string | undefined, t.profile as string | undefined].filter(Boolean).join(" · ") || "—";
});

function roundMark(r: HistoryRound): string {
  return r.status === "failed" ? "✗ " : r.status === "running" ? "⏳ " : r.status === "cancelled" ? "■ " : "";
}

function roundTitle(r: HistoryRound): string {
  const dur = roundDur(r);
  return `${roundMark(r)}${r.trigger || ""} · run ${r.run_id ?? "—"} · ${roundSpan(r.started_at, r.finished_at)}${dur ? ` · ${dur}` : ""}`;
}

/** 轮次明细表错误列截断（完整内容走 title 悬浮） */
const shortErr = (e?: string): string => (!e ? "—" : e.length > 60 ? `${e.slice(0, 60)}…` : e);

/** 用例「编辑」直达脚本行（对齐 v1 editCaseRow）：场景内逐脚本找行 → 打开编辑抽屉 */
async function openCaseEdit(rowId: string, dataset: string): Promise<void> {
  if (!rowId) {
    toast("该用例缺少行 id，无法定位脚本行", true);
    return;
  }
  if (!dataset) {
    toast("该用例记录缺场景信息（旧版本运行），无法定位脚本行", true);
    return;
  }
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  const scen = String(dataset).replace(/^pytest:/, "");
  try {
    const list = await F.listScripts(scen);
    for (const s of list.items) {
      const detail = await F.getScript(s.id);
      if ((detail.rows || []).some((r) => String(r.id) === String(rowId))) {
        caseEditDrawer.value = { scriptId: s.id, rowId };
        return;
      }
    }
    toast(`行 ${rowId} 不在场景「${scen}」任何脚本中（可能已删除或改 id）`, true);
  } catch (err) {
    toast(`定位脚本失败：${(err as Error).message}`, true);
  }
}

/* ---------------- 运行中自刷新（5s，仅页面存活期间） ---------------- */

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
    cases.value = [];
    await fetchDetail();
    scheduleRefresh();
  },
  { immediate: true },
);
watch(
  () => task.value?.status,
  () => scheduleRefresh(),
);
onBeforeUnmount(() => {
  if (refreshTimer) clearTimeout(refreshTimer);
});

/* ---------------- 操作 ---------------- */

async function onAction(action: "run" | "stop" | "retry" | "delete" | "edit" | "copy"): Promise<void> {
  const t = task.value;
  if (!t) return;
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
  const ok = await taskAction(action, t, {
    onDeleted: () => {
      void router.push("/functional/runs");
    },
  });
  if (ok) await fetchDetail(roundSel.value);
}
</script>

<template>
  <div class="wrap">
    <template v-if="loading && !task">
      <header class="phead"><div><h1>加载中…</h1><div class="crumb">task {{ taskId }}</div></div></header>
      <section class="card"><div class="empty">正在加载任务详情…</div></section>
    </template>
    <template v-else-if="loadError">
      <header class="phead">
        <div>
          <h1>{{ shortId(taskId) }} <span class="lamp bad"><i></i>加载失败</span></h1>
          <div class="crumb">任务详情加载失败</div>
        </div>
        <div class="phead-r"><button class="btn" @click="router.push('/functional/runs')">← 任务列表</button></div>
      </header>
      <section class="card"><div class="empty">加载失败：{{ loadError }}（后端未启动或网络异常？）</div></section>
    </template>
    <template v-else-if="task">
      <header class="phead">
        <div>
          <h1 class="dh">
            {{ task.name || "(未命名)" }} <StatusLamp :status="task.status" />
          </h1>
          <div class="crumb">
            #{{ shortId(task.id) }} · engine=pytest · {{ task.spec?.target?.profile || task.spec?.target?.model || "—" }}
            · 被测版本 {{ task.spec?.version || "未标注" }}
            <template v-if="rounds.length"> · 第 {{ roundSel }} / {{ rounds.length }} 轮</template>
            <template v-if="progressPct !== null"> · 进度 {{ progressPct }}%</template>
          </div>
        </div>
        <div class="phead-r">
          <label v-if="rounds.length" class="rnd-wrap">
            <span class="rnd-lab">执行历史</span>
            <select class="in rnd-sel" :value="roundSel" aria-label="选择执行轮次" @change="onRoundChange">
              <option v-for="(r, i) in rounds" :key="i" :value="i + 1">{{ `#${i + 1} · ${roundTitle(r)}` }}</option>
            </select>
          </label>
          <button v-if="task.status === 'pending'" class="btn" @click="onAction('run')">
            ▶ 运行
          </button>
          <button
            v-if="task.status === 'pending' || isTerminal(task.status)"
            class="btn"
            @click="onAction('edit')"
          >
            编辑
          </button>
          <button v-if="task.status === 'running'" class="btn" @click="onAction('stop')">■ 停止</button>
          <button v-if="isTerminal(task.status)" class="btn" @click="onAction('retry')">重试</button>
          <button class="btn" @click="onAction('copy')">复制</button>
          <button v-if="isTerminal(task.status)" class="btn danger" @click="onAction('delete')">删除</button>
          <button class="btn" @click="router.push('/functional/runs')">← 任务列表</button>
        </div>
      </header>

      <div v-if="curNote" class="pginfo live-note">⚙ {{ curNote }}（运行中 · 页面 5s 自动刷新）</div>

      <section v-if="roundError" class="card">
        <div class="card-head"><h3>该轮错误</h3><span class="sub">引擎/环境层失败原因（当轮历史 → 任务级 → run 级）</span></div>
        <div style="padding: 10px 14px 14px">
          <pre class="dump">{{ roundError }}</pre>
        </div>
      </section>

      <nav class="ftabs">
        <button
          v-for="t in TABS"
          :key="t.key"
          class="ftab"
          :class="{ on: activeTab === t.key }"
          @click="switchTab(t.key)"
        >
          {{ t.label }}
        </button>
        <span class="ftabs-sub">
          {{
            activeTab === "summary"
              ? "整体统计 + 场景级 pass_rate"
              : activeTab === "cases"
                ? "逐用例请求/响应/断言留痕，支持关键词过滤"
                : activeTab === "logs"
                  ? "work_dir 全产物：执行日志 · junit 报告 · 用例原始留痕 · 运行状态"
                  : "任务定义快照 + 全部轮次明细（点行切轮）"
          }}
        </span>
      </nav>

      <template v-if="activeTab === 'summary'">
        <section class="stats">
          <div class="stat s-ok">
            <div class="lab">总分 PASS RATE</div>
            <div class="val num">{{ pct(overall?.value ?? task.result?.pass_rate ?? null) }}</div>
            <div class="foot"><span>评估层口径（pytest 场景级）</span></div>
          </div>
          <div class="stat s-ac">
            <div class="lab">用例总数</div>
            <div class="val num">{{ totalCases }}</div>
            <div class="foot"><span>通过 {{ passedCases }} · 失败 {{ failedCases }}</span></div>
          </div>
          <div class="stat s-bad">
            <div class="lab">执行失败</div>
            <div class="val num">{{ errorCases }}</div>
            <div class="foot"><span>引擎/网络层错误（非断言失败）</span></div>
          </div>
          <div class="stat s-run">
            <div class="lab">最近轮起止</div>
            <div class="val sm">
              {{ roundSpan(rounds[roundSel - 1]?.started_at, rounds[roundSel - 1]?.finished_at) }}
            </div>
            <div class="foot"><span>耗时 {{ roundDur(rounds[roundSel - 1]) ?? "—" }}</span></div>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h3>场景汇总</h3>
            <span class="sub">每场景一行 pass_rate · junit-xml 留档 work_dir（全文见「日志」标签页）</span>
          </div>
          <table>
            <thead>
              <tr><th>场景</th><th>用例数</th><th style="text-align: right">PASS RATE</th></tr>
            </thead>
            <tbody>
              <tr v-if="!summaries.length"><td colspan="3" class="empty">该轮暂无场景级汇总（可能 fail-fast：整轮未产出）</td></tr>
              <tr v-for="s in summaries" :key="s.dataset">
                <td class="mono">{{ (s.dataset || "").replace(/^pytest:/, "") }}</td>
                <td class="num mono">{{ s.count ?? "—" }}</td>
                <td style="text-align: right"><ScoreBar :rate="s.value ?? null" /></td>
              </tr>
            </tbody>
          </table>
        </section>
      </template>

      <template v-else-if="activeTab === 'cases'">
        <section class="card">
          <div class="card-head">
            <h3>用例结果（原始输入输出）<span class="faint">（{{ cases.length }}）</span></h3>
            <input v-model="caseKw" class="in" placeholder="按 case id / 错误摘要过滤…" style="width: 240px" />
          </div>
          <div style="padding: 10px 14px 14px">
            <div v-if="!filteredCases.length" class="empty">
              {{ cases.length ? "无匹配用例" : "该轮无用例级记录（旧版本运行）—— 场景级结果见「汇总」标签页" }}
            </div>
            <template v-else>
              <div v-if="failedList.length" class="sec-title" style="margin-top: 0">失败用例（{{ failedList.length }}）</div>
              <CaseDetailBlock
                v-for="c in failedList"
                :key="`f-${caseKey(c)}`"
                :c="c"
                :failed="true"
                @edit-case="openCaseEdit"
              />
              <div v-if="passedList.length" class="sec-title">成功用例（{{ passedList.length }}）</div>
              <CaseDetailBlock
                v-for="c in passedList"
                :key="`p-${caseKey(c)}`"
                :c="c"
                :failed="false"
                @edit-case="openCaseEdit"
              />
            </template>
          </div>
          <div class="footnote">断言判定（期望 vs 实际）· 请求头/请求体（敏感值引擎打码）· 响应体 · 「编辑」直达脚本行</div>
        </section>
      </template>

      <template v-else-if="activeTab === 'logs'">
        <section class="card">
          <div class="card-head">
            <h3>执行日志与产物</h3>
            <span class="sub">work_dir 一层全产物（单文件超 200KB 留尾部并标注）· 运行中随页面 5s 刷新</span>
          </div>
          <div style="padding: 10px 14px 14px">
            <template v-if="logsGroups.length">
              <template v-for="g in logsGroups" :key="g.key">
                <div class="sec-title">{{ g.label }}（{{ g.files.length }}）</div>
                <details v-for="f in g.files" :key="f.path" style="margin-bottom: 6px">
                  <summary class="mono">{{ f.name }} · {{ fmtSize(f.size) }}</summary>
                  <pre class="dump mono">{{ f.content }}</pre>
                </details>
              </template>
            </template>
            <div v-else class="empty">该轮无任何产物存档——通常 fail-fast 在场景启动前（原因见上方「该轮错误」）；旧版本运行无产物同理</div>
          </div>
        </section>
      </template>

      <template v-else-if="activeTab === 'record'">
        <section class="card">
          <div class="card-head"><h3>任务信息</h3><span class="sub">任务定义快照（spec）与元数据</span></div>
          <table class="kv">
            <tbody>
              <tr><th>任务 ID</th><td class="mono">#{{ task.id }}</td></tr>
              <tr><th>创建时间</th><td class="mono">{{ task.created_at || "—" }}</td></tr>
              <tr><th>引擎</th><td class="mono">{{ task.spec?.engine || "pytest" }}</td></tr>
              <tr><th>目标</th><td class="mono">{{ targetLabel }}</td></tr>
              <tr><th>被测版本</th><td>{{ task.spec?.version || "未标注" }}</td></tr>
              <tr><th>场景清单</th><td class="mono">{{ (task.spec?.tools?.datasets || []).join("、") || "—" }}</td></tr>
              <tr v-if="(task.spec?.tools?.cases || []).length">
                <th>用例过滤</th><td class="mono">{{ (task.spec?.tools?.cases || []).join("、") }}</td>
              </tr>
              <tr><th>超时</th><td class="mono">{{ task.spec?.extra?.timeout ? `${task.spec.extra.timeout}s` : "默认" }}</td></tr>
              <tr v-if="task.retry_of">
                <th>重试来源</th><td class="mono">#{{ task.retry_of }}（第 {{ task.retry_count ?? "—" }} 次重试）</td>
              </tr>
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
                <th>#</th><th>触发</th><th>状态</th><th>起止</th><th>耗时</th>
                <th style="text-align: right">PASS RATE</th><th>run</th><th>错误</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!rounds.length"><td colspan="8" class="empty">尚无执行轮次（任务还没跑过）</td></tr>
              <tr
                v-for="(r, i) in rounds"
                :key="i"
                class="rnd-row"
                :class="{ cur: roundSel === i + 1 }"
                @click="selectRound(i + 1)"
              >
                <td class="mono">{{ i + 1 }}</td>
                <td>{{ r.trigger || "—" }}</td>
                <td>{{ roundMark(r) }}{{ r.status || "—" }}</td>
                <td class="mono">{{ roundSpan(r.started_at, r.finished_at) }}</td>
                <td class="mono">{{ roundDur(r) ?? "—" }}</td>
                <td class="num mono">{{ pct(r.pass_rate ?? null) }}</td>
                <td class="mono">{{ r.run_id ?? "—" }}</td>
                <td class="err-cell" :title="r.error || ''">{{ shortErr(r.error) }}</td>
              </tr>
            </tbody>
          </table>
        </section>
      </template>
    </template>
  </div>
  <TaskFormDrawer
    v-if="drawer && task"
    :mode="drawer.mode"
    :task="drawer.task"
    @close="drawer = null"
    @saved="fetchDetail(roundSel)"
  />
  <ScriptFormDrawer
    v-if="caseEditDrawer"
    :edit-script-id="caseEditDrawer.scriptId"
    :reveal-row-id="caseEditDrawer.rowId"
    @close="caseEditDrawer = null"
    @saved="fetchDetail(roundSel)"
  />
</template>

<style scoped>
/* 标签栏（对齐 PerfTaskDetailPage 的 ptabs 视觉） */
.ftabs { display: flex; align-items: center; gap: 8px; margin: 2px 0 14px; }
.ftab {
  font-family: inherit; font-size: 13px; font-weight: 500; cursor: pointer; color: var(--tx2);
  background: transparent; border: 1px solid var(--line); border-radius: 999px;
  padding: 6px 22px;
}
.ftab:hover { color: var(--tx); }
.ftab.on {
  color: var(--ac);
  border-color: color-mix(in srgb, var(--ac) 45%, transparent);
  background: color-mix(in srgb, var(--ac) 12%, transparent);
}
.ftabs-sub { font-size: 11.5px; color: var(--tx3); margin-left: 2px; }
.live-note { margin: 2px 0 10px; }
/* 任务头执行历史（前置显眼） */
.rnd-wrap { display: flex; align-items: center; gap: 6px; margin-right: 4px; }
.rnd-lab { font-size: 12.5px; color: var(--tx2); white-space: nowrap; }
/* 任务记录 tab */
.kv th { text-align: left; color: var(--tx2); font-weight: 500; width: 130px; white-space: nowrap; }
.rnd-row { cursor: pointer; }
.rnd-row:hover td { background: color-mix(in srgb, var(--ac) 6%, transparent); }
.rnd-row.cur td { background: color-mix(in srgb, var(--ac) 10%, transparent); }
.err-cell { max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--bad); }
</style>
