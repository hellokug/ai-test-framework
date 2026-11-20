<script setup lang="ts">
/** 精度任务详情（对齐 v1 showAccTask + accRenderCalDetail）：
 * - 评测任务：4 统计卡（总分/样本数/执行失败样本懒回填/耗时）+ 执行历史轮次 chips
 *   （复制该轮 spec）+ 指标汇总表（metric×数据集，overall 行）+ 失败样本三段分色
 *   （输入蓝·标准答案绿·输出琥珀）+ 逐样本明细（wrong_only）+ 报告产物卡；
 * - judge_calibration 任务：κ/一致率 CI95/漏放率/误杀率 4 卡 + 混淆矩阵 + 不一致行 +
 *   配置快照；运行中 5s 自刷新。 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import { mockAccRun, mockAccSamples, mockAccTask } from "../data/mock";
import { taskAction } from "../composables/useTaskActions";
import { toast } from "../stores/toast";
import type { AccSample, CalibrationReport, HistoryRound, RunRecord, Task } from "../types";
import { fullTime, roundDur, roundSpan, shortTime } from "../utils/format";
import StatusLamp from "../components/StatusLamp.vue";
import AccFormDrawer from "../components/AccFormDrawer.vue";
import AccCalDrawer from "../components/AccCalDrawer.vue";

const route = useRoute();
const router = useRouter();

const taskId = computed(() => String(route.params.id || ""));
const task = ref<Task | null>(null);
const run = ref<RunRecord | null>(null);
const samples = ref<AccSample[]>([]);
const samplesWrongOnly = ref(false);
const samplesErr = ref<number | null>(null);
const roundSel = ref(1);
const loading = ref(true);
const loadError = ref("");
const drawer = ref<{ mode: "edit" | "copy" } | null>(null);
const calDrawer = ref<{ mode: "edit" | "copy" } | null>(null);

const rounds = computed(() => task.value?.history || []);
const isCal = computed(
  () => task.value?.spec?.task_type === "judge_calibration" || task.value?.spec?.engine === "judge_calibration",
);
const calReport = computed<CalibrationReport | null>(() => task.value?.result?.calibration_report ?? null);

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
      } else {
        run.value = mockAccRun(runId);
      }
      void loadSamples(runId);
    } else {
      run.value = null;
    }
  } catch (err) {
    loadError.value = (err as Error).message;
  } finally {
    loading.value = false;
  }
}

async function loadSamples(runId: number): Promise<void> {
  try {
    const data = live.value
      ? await A.getRunSamples(runId, { limit: 200, wrongOnly: samplesWrongOnly.value })
      : { items: mockAccSamples(runId).filter((s) => !samplesWrongOnly.value || s.passed === false) };
    samples.value = data.items || [];
    // 执行失败样本数：全量拉一次（wrong_only 只含答错）
    if (samplesErr.value === null && live.value) {
      try {
        const all = await A.getRunSamples(runId, { limit: 200 });
        samplesErr.value = (all.items || []).filter((s) => s.status && s.status !== "success").length;
      } catch {
        samplesErr.value = 0;
      }
    }
  } catch {
    samples.value = [];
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

/** 下拉选项文案（chips 时代的触发方式/状态/得分平铺进选项） */
function roundLabel(r: HistoryRound, i: number): string {
  const trig = r.trigger === "retry" ? "重试" : r.trigger === "scheduled" ? "定时" : "运行";
  const mark = r.status === "succeeded" ? "✓" : r.status === "failed" ? "✕" : "…";
  const rate = r.pass_rate != null ? ` ${(r.pass_rate * 100).toFixed(1)}%` : "";
  return `#${i + 1} ${trig}${mark}${rate} · ${fullTime(r.started_at)}`;
}
function toggleWrong(): void {
  samplesWrongOnly.value = !samplesWrongOnly.value;
  const runId = run.value?.id;
  if (runId != null) void loadSamples(runId);
}

/* ---------------- 派生视图（评测任务） ---------------- */

const summaries = computed(() => run.value?.summaries || []);
const overall = computed(() => summaries.value.find((s) => !s.dataset) ?? null);
const failures = computed(() => run.value?.details?.failures || []);
const reports = computed(() => run.value?.details?.reports || {});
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

function copyRoundSpec(): void {
  const sel = rounds.value[roundSel.value - 1];
  if (!sel?.spec) return;
  void navigator.clipboard
    .writeText(JSON.stringify(sel.spec, null, 2))
    .then(() => toast("已复制该轮 spec"))
    .catch(() => toast("复制失败（剪贴板权限）", true));
}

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

async function onAction(action: "run" | "stop" | "retry" | "delete" | "edit" | "copy"): Promise<void> {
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
          </div>
        </div>
        <div class="phead-r">
          <button v-if="task.status === 'pending' || ['succeeded','failed','cancelled','stale'].includes(task.status)" class="btn" @click="onAction('run')">
            {{ task.status === "pending" ? "▶ 运行" : "↻ 重跑" }}
          </button>
          <button v-if="task.status === 'pending' || ['succeeded','failed','cancelled','stale'].includes(task.status)" class="btn" @click="onAction('edit')">编辑</button>
          <button v-if="['running', 'stopping'].includes(task.status)" class="btn" @click="onAction('stop')">■ 停止</button>
          <button v-if="['succeeded','failed','cancelled','stale'].includes(task.status)" class="btn" @click="onAction('retry')">重试</button>
          <button class="btn" @click="onAction('copy')">复制</button>
          <button v-if="['pending','succeeded','failed','cancelled','stale'].includes(task.status)" class="btn danger" @click="onAction('delete')">删除</button>
          <button class="btn" @click="fetchDetail(roundSel)">刷新</button>
          <button class="btn" @click="router.push('/accuracy/runs')">← 任务列表</button>
        </div>
      </header>

      <!-- ============ 校准任务：κ 统计 + 混淆矩阵 ============ -->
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

      <!-- ============ 评测任务：指标汇总 / 失败样本 / 逐样本 / 报告 ============ -->
      <template v-else>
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
            <div class="val num">{{ run?.total_cases ?? task.result?.total_cases ?? "—" }}</div>
            <div class="foot"><span>逐样本明细见下方</span></div>
          </div>
          <div class="stat s-bad">
            <div class="lab">执行失败样本</div>
            <div class="val num">{{ samplesErr ?? "—" }}</div>
            <div class="foot"><span>模型调用异常 / 未出分</span></div>
          </div>
          <div class="stat s-warn">
            <div class="lab">耗时</div>
            <div class="val sm">{{ roundDur(rounds[roundSel - 1] || task) ?? "—" }}</div>
            <div class="foot"><span>{{ roundSpan(rounds[roundSel - 1]?.started_at || task.started_at, rounds[roundSel - 1]?.finished_at || task.finished_at) }}</span></div>
          </div>
        </section>

        <section v-if="rounds.length" class="card rounds">
          <div class="rounds-bar">
            <span class="pginfo">执行历史（{{ rounds.length }} 轮）</span>
            <select class="in rnd-sel" :value="roundSel" aria-label="选择执行轮次" @change="onRoundChange">
              <option v-for="(r, i) in rounds" :key="i" :value="i + 1">{{ roundLabel(r, i) }}</option>
            </select>
            <span style="flex: 1"></span>
            <button v-if="rounds[roundSel - 1]?.spec" class="btn sm" @click="copyRoundSpec">复制该轮 spec</button>
          </div>
        </section>

        <section v-if="runErr" class="card" style="border-color: color-mix(in srgb, var(--bad) 40%, transparent)">
          <div class="card-head"><h3 style="color: var(--bad)">执行错误</h3></div>
          <pre class="dump" style="margin: 12px">{{ runErr }}</pre>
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

        <section class="card">
          <div class="card-head">
            <h3>失败样本（{{ failures.length }}）</h3>
            <span class="sub">完整可追溯 · 详情落盘 failures.jsonl（work_dir）</span>
          </div>
          <div style="padding: 10px 14px 14px">
            <div v-if="!failures.length" class="empty">无失败样本记录</div>
            <details v-for="(f, i) in failures" :key="i" class="exp-card bad">
              <summary>✕ {{ f.case_id || f.case || f.id || f.sample_id || `#${i + 1}` }}</summary>
              <div v-if="f.reason || f.error || f.why || f.detail" class="kv" style="margin-top: 8px">
                <span class="k">原因</span><span class="v"><pre>{{ String(f.reason || f.error || f.why || f.detail) }}</pre></span>
              </div>
              <div v-for="(v, k) in ({ 输入: triFields(f).input, 标准答案: triFields(f).gold, 模型输出: triFields(f).out }) as Record<string, string>" :key="k">
                <div v-if="v" class="tri" :class="k === '输入' ? 'in' : k === '标准答案' ? 'gold' : 'out'">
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
                {{ s.extracted_prediction ? ` · 答 ${s.extracted_prediction}` : "" }}{{ s.target ? ` · 标 ${s.target}` : "" }}
              </summary>
              <div v-for="(v, k) in ({ 输入: triFields(s as Record<string, unknown>).input, 标准答案: triFields(s as Record<string, unknown>).gold, 模型输出: triFields(s as Record<string, unknown>).out }) as Record<string, string>" :key="k">
                <div v-if="v" class="tri" :class="k === '输入' ? 'in' : k === '标准答案' ? 'gold' : 'out'">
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

        <section class="card">
          <div class="card-head"><h3>报告产物</h3><span class="sub">落盘 work_dir（路径可服务器直取）</span></div>
          <div class="kv" style="padding: 12px 16px">
            <template v-for="(v, k) in reports" :key="k">
              <span class="k">{{ k }}</span><span class="v mono">{{ v }}</span>
            </template>
            <span v-if="!Object.keys(reports).length" class="k">—</span>
            <span v-if="!Object.keys(reports).length" class="v faint">暂无报告产物</span>
            <template v-if="run?.details?.work_dir">
              <span class="k">work_dir</span><span class="v mono">{{ run.details.work_dir }}</span>
            </template>
          </div>
        </section>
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
