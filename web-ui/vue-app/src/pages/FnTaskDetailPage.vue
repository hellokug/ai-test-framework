<script setup lang="ts">
/** 功能域任务详情（对齐 v1 showLiveTask 的基础版）：任务头 + 状态操作、
 * 执行历史轮次 chips（run_id 严格取所选轮，fail-fast 轮不回退）、场景汇总
 * （run.summaries pytest: 行）、用例结果表（/runs/{id}/cases，关键词过滤）、
 * 运行中 5s 自刷新。失败用例请求留痕（头体/断言行/脱敏）按 roadmap P2 对齐。 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockCases, mockRun, mockTask } from "../data/mock";
import { taskAction } from "../composables/useTaskActions";
import { toast } from "../stores/toast";
import { isTerminal, type CaseRecord, type HistoryRound, type RunLogs, type RunRecord, type Task } from "../types";
import { pct, roundDur, roundSpan, shortId } from "../utils/format";
import StatusLamp from "../components/StatusLamp.vue";
import ScoreBar from "../components/ScoreBar.vue";
import CaseDetailBlock from "../components/CaseDetailBlock.vue";
import TaskFormDrawer from "../components/TaskFormDrawer.vue";
import ScriptFormDrawer from "../components/ScriptFormDrawer.vue";

const route = useRoute();
const router = useRouter();

const taskId = computed(() => String(route.params.id || ""));
const task = ref<Task | null>(null);
const run = ref<RunRecord | null>(null);
const cases = ref<CaseRecord[]>([]);
const runLogs = ref<RunLogs | null>(null);
const roundSel = ref<number>(1); // 1-based 轮次，从「执行历史」chips 切换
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
        const [r, c, l] = await Promise.all([
          F.getRun(runId).catch(() => null),
          F.getRunCases(runId).catch(() => ({ items: [] as CaseRecord[] })),
          F.getRunLogs(runId).catch(() => null), // 404（旧 run 无 work_dir）→ null 降级
        ]);
        run.value = r;
        cases.value = c.items || [];
        runLogs.value = l;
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

function roundTitle(r: HistoryRound): string {
  const dur = roundDur(r);
  const mark = r.status === "failed"
    ? "✗ "
    : r.status === "running"
      ? "⏳ "
      : r.status === "cancelled"
        ? "■ "
        : "";
  return `${mark}${r.trigger || ""} · run ${r.run_id ?? "—"} · ${roundSpan(r.started_at, r.finished_at)}${dur ? ` · ${dur}` : ""}`;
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
            <template v-if="progressPct !== null"> · 进度 {{ progressPct }}%</template>
          </div>
        </div>
        <div class="phead-r">
          <button
            v-if="task.status === 'pending' || isTerminal(task.status)"
            class="btn"
            @click="onAction('run')"
          >
            {{ task.status === "pending" ? "▶ 运行" : "↻ 重跑" }}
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

      <section v-if="roundError" class="card">
        <div class="card-head"><h3>该轮错误</h3><span class="sub">引擎/环境层失败原因（当轮历史 → 任务级 → run 级）</span></div>
        <div style="padding: 10px 14px 14px">
          <pre class="dump">{{ roundError }}</pre>
        </div>
      </section>

      <section v-if="rounds.length" class="card rounds">
        <div class="rounds-bar">
          <span class="pginfo">执行历史（{{ rounds.length }} 轮）</span>
          <select class="in rnd-sel" :value="roundSel" aria-label="选择执行轮次" @change="onRoundChange">
            <option v-for="(r, i) in rounds" :key="i" :value="i + 1">{{ `#${i + 1} · ${roundTitle(r)}` }}</option>
          </select>
        </div>
        <div v-if="curNote" class="pginfo" style="margin-top: 8px">⚙ {{ curNote }}（运行中 · 页面 5s 自动刷新）</div>
      </section>

      <section v-if="run" class="card">
        <div class="card-head">
          <h3>执行日志</h3>
          <span class="sub">work_dir/logs/*.log（场景 subprocess stdout/stderr，四域通用）</span>
        </div>
        <div style="padding: 10px 14px 14px">
          <template v-if="runLogs?.items?.length">
            <details v-for="f in runLogs.items" :key="f.name" style="margin-bottom: 6px">
              <summary class="mono">{{ f.name }} · {{ fmtSize(f.size) }}</summary>
              <pre class="dump mono">{{ f.content }}</pre>
            </details>
          </template>
          <div v-else class="empty">该轮无场景日志存档——通常 fail-fast 在场景启动前（原因见上方「该轮错误」）；旧版本运行无日志存档同理</div>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <h3>场景汇总</h3>
          <span class="sub">每场景一行 pass_rate · junit-xml 留档 work_dir</span>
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

      <section class="card">
        <div class="card-head">
          <h3>用例结果（原始输入输出）<span class="faint">（{{ cases.length }}）</span></h3>
          <input v-model="caseKw" class="in" placeholder="按 case id / 错误摘要过滤…" style="width: 240px" />
        </div>
        <div style="padding: 10px 14px 14px">
          <div v-if="!filteredCases.length" class="empty">
            {{ cases.length ? "无匹配用例" : "该轮无用例级记录（旧版本运行）—— 场景级结果见上方汇总表" }}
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
