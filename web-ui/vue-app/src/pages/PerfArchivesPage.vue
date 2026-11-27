<script setup lang="ts">
/** 版本归档页（perf）：归档列表（版本 chips 过滤 + 勾选 ≥2 对比）+ 对比区
 * （基线可切换 · KPI 计数 · 指标并集矩阵（scope chips overall/档级）· 参数
 * 并排表）。live 走 /perf/archives 五端点；mock 分支本地推导（mockPerfCompare
 * 与后端 compute_compare 同口径）。 */
import { computed, onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { mockPerfArchives, mockPerfCompare } from "../data/mockPerfArchives";
import { toast } from "../stores/toast";
import { shortTime } from "../utils/format";
import type { PerfArchive, PerfCompareResult } from "../types";
import PerfArchiveDrawer from "../components/PerfArchiveDrawer.vue";

const items = ref<PerfArchive[]>([]);
const loading = ref(true);
const verFilter = ref("");
/** 勾选参与对比的归档 id（数组保序 = 对比列序） */
const checked = ref<string[]>([]);
const compare = ref<PerfCompareResult | null>(null);
const compareLoading = ref(false);
const scopeFilter = ref("overall");
const drawer = ref<{ editArchive?: PerfArchive | null;
                     prefill?: { run_id?: number | string | null;
                                task_id?: string | null; task_name?: string | null;
                                version?: string | null } | null } | null>(null);

const PCT_KEYS = new Set(["success_rate", "error_rate", "cache_hit_rate"]);

async function load(): Promise<void> {
  if (live.value) {
    const data = await P.listPerfArchives();
    items.value = data.items;
  } else {
    const data = mockPerfArchives();
    items.value = data.items;
  }
  checked.value = [];
  compare.value = null;
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`归档加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

const versions = computed(() => {
  const seen: string[] = [];
  for (const it of items.value) if (!seen.includes(it.version)) seen.push(it.version);
  return seen;
});
const counts = computed(() => {
  const c: Record<string, number> = {};
  for (const it of items.value) c[it.version] = (c[it.version] || 0) + 1;
  return c;
});
const filtered = computed(() =>
  items.value.filter((v) => !verFilter.value || v.version === verFilter.value));

function toggleCheck(id: string): void {
  const i = checked.value.indexOf(id);
  if (i >= 0) checked.value.splice(i, 1);
  else checked.value.push(id);
}

function paramSummary(a: PerfArchive): string {
  const entries = Object.entries(a.params || {});
  if (!entries.length) return "—";
  return entries.map(([k, v]) => `${k}=${v}`).join(" · ");
}

async function runCompare(): Promise<void> {
  if (checked.value.length < 2) return;
  compareLoading.value = true;
  try {
    compare.value = live.value
      ? await P.comparePerfArchives(checked.value)
      : mockPerfCompare(checked.value);
    scopeFilter.value = "overall";
  } catch (err) {
    toast(`对比失败：${(err as Error).message}`, true);
  } finally {
    compareLoading.value = false;
  }
}

async function switchBaseline(id: string): Promise<void> {
  if (!compare.value || id === compare.value.baseline) return;
  compareLoading.value = true;
  try {
    compare.value = live.value
      ? await P.comparePerfArchives(checked.value, id)
      : mockPerfCompare(checked.value, id);
  } catch (err) {
    toast(`切换基线失败：${(err as Error).message}`, true);
  } finally {
    compareLoading.value = false;
  }
}

/** 对比区 scope chips：overall + 出现过的档级（保持矩阵行序） */
const scopes = computed(() => {
  const out: string[] = ["overall"];
  for (const r of compare.value?.rows || []) {
    if (r.scope !== "overall" && !out.includes(r.scope)) out.push(r.scope);
  }
  return out;
});
const cmpRows = computed(() =>
  (compare.value?.rows || []).filter((r) => r.scope === scopeFilter.value));

/** 对比列拆两组：基线列（仅值）+ 各对比档（值 | Δ | 判定 三列一组） */
const baseCol = computed(() => {
  const c = compare.value;
  return c ? c.archives.find((a) => a.id === c.baseline) ?? null : null;
});
const cmpCols = computed(() => {
  const c = compare.value;
  return c ? c.archives.filter((a) => a.id !== c.baseline) : [];
});

/** 参数对比：key 并集（基线序优先），行 × 归档列 */
const paramKeys = computed(() => {
  const c = compare.value;
  if (!c) return [];
  const keys: string[] = [];
  for (const a of c.archives) {
    for (const k of Object.keys(a.params || {})) {
      if (!keys.includes(k)) keys.push(k);
    }
  }
  return keys;
});

function fmtNum(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 100) return String(Math.round(v));
  return String(Math.round(v * 100) / 100);
}
function fmtVal(key: string, v: number | null | undefined): string {
  if (v == null) return "—";
  if (PCT_KEYS.has(key)) return `${(v * 100).toFixed(1)}%`;
  return fmtNum(v);
}
function fmtDelta(key: string, d: number | null | undefined): string {
  if (d == null) return "—";
  const sign = d > 0 ? "+" : "";
  if (PCT_KEYS.has(key)) return `${sign}${(d * 100).toFixed(1)}pp`;
  return `${sign}${fmtNum(d)}`;
}
function verdictClass(v: string): string {
  if (v === "改善") return "ok";
  if (v === "劣化") return "bad";
  return "dim";
}

async function delArchive(a: PerfArchive): Promise<void> {
  if (!confirm(`删除归档 ${a.version}（run #${String(a.run_id).slice(0, 8)}）？不可恢复`)) return;
  try {
    await P.deletePerfArchive(a.id);
    toast("归档已删除");
    await load();
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
  }
}

function colLabel(a: PerfArchive): string {
  return `${a.version} · #${a.id.slice(0, 6)}`;
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>版本归档</h1>
        <div class="crumb">手动归档压测结果（快照 + 人工参数）· 勾选 ≥2 条做版本对比 · 分析只读归档表</div>
      </div>
      <div class="phead-r">
        <button class="btn primary" @click="drawer = { prefill: null }">归档结果</button>
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
      </div>
    </header>

    <section class="card">
      <div class="toolbar">
        <span class="pginfo">版本</span>
        <span class="chip" :class="{ on: !verFilter }" style="cursor: pointer" @click="verFilter = ''">
          全部 <span class="n">{{ items.length }}</span>
        </span>
        <span v-for="v in versions" :key="v" class="chip" :class="{ on: verFilter === v }"
              style="cursor: pointer" @click="verFilter = v">
          {{ v }} <span class="n">{{ counts[v] || 0 }}</span>
        </span>
        <span style="flex: 1"></span>
        <button class="btn" :disabled="checked.length < 2 || compareLoading" @click="runCompare">
          对比 {{ checked.length >= 2 ? `${checked.length} 条` : "（勾选 ≥2 条）" }}
        </button>
      </div>
      <table>
        <thead>
          <tr>
            <th style="width: 34px"></th>
            <th>版本</th><th>模型</th><th>任务</th><th>来源 run</th><th>引擎</th>
            <th>人工参数</th><th>备注</th><th>归档时间</th><th style="text-align: right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!filtered.length">
            <td colspan="10" class="empty">{{ loading ? "加载中…" : "暂无归档 —— 从任务详情页或右上「归档结果」发起" }}</td>
          </tr>
          <tr v-for="a in filtered" :key="a.id">
            <td><input type="checkbox" :checked="checked.includes(a.id)" @change="toggleCheck(a.id)" /></td>
            <td class="mono">{{ a.version }}</td>
            <td class="dim">{{ a.model || "—" }}</td>
            <td class="dim">{{ a.task_name || "—" }}</td>
            <td class="dim mono">#{{ String(a.run_id).slice(0, 8) }}</td>
            <td class="dim">{{ a.engine || "—" }}</td>
            <td class="dim mono" style="font-size: 11px; white-space: normal">{{ paramSummary(a) }}</td>
            <td class="dim" style="white-space: normal">{{ a.notes || "—" }}</td>
            <td class="dim">{{ shortTime(a.created_at) || "—" }}</td>
            <td style="text-align: right; white-space: nowrap">
              <button class="btn sm" @click="drawer = { editArchive: a }">编辑参数</button>
              <button class="btn sm" style="margin-left: 6px" @click="delArchive(a)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">{{ live ? "真实后端" : "mock 演示" }} · 共 {{ filtered.length }} 条归档 · 勾选 {{ checked.length }} 条</div>
    </section>

    <template v-if="compare">
      <section class="card">
        <div class="card-head">
          <h3>对比结果</h3>
          <span class="sub">判定相对基线归档 · 时延族越低越好，吞吐/成功率越高越好 · Δ = 该档值 − 基线值</span>
        </div>
        <div class="toolbar" style="margin-bottom: 10px">
          <span class="pginfo">基线</span>
          <span v-for="a in compare.archives" :key="a.id" class="chip"
                :class="{ on: a.id === compare!.baseline }" style="cursor: pointer"
                :title="paramSummary(a)" @click="switchBaseline(a.id)">
            {{ colLabel(a) }}<template v-if="a.id === compare!.baseline">（基线）</template>
          </span>
        </div>
        <div class="mini-stats" style="grid-template-columns: repeat(auto-fit, minmax(150px, 1fr))">
          <div v-for="a in compare.archives.filter((x) => x.id !== compare!.baseline)" :key="a.id"
               class="mstat" :class="(compare!.kpi[a.id]?.劣化 || 0) > 0 ? 'bad' : 'ac'">
            <b>{{ compare!.kpi[a.id]?.改善 ?? 0 }}/{{ compare!.kpi[a.id]?.劣化 ?? 0 }}</b>
            <span>{{ colLabel(a) }} 改善/劣化（持平 {{ compare!.kpi[a.id]?.持平 ?? 0 }} · 新增 {{ compare!.kpi[a.id]?.新增 ?? 0 }} · 缺失 {{ compare!.kpi[a.id]?.缺失 ?? 0 }}）</span>
          </div>
        </div>
        <div class="toolbar" style="margin: 12px 0 10px">
          <span class="pginfo">范围</span>
          <span v-for="s in scopes" :key="s" class="chip" :class="{ on: scopeFilter === s }"
                style="cursor: pointer" @click="scopeFilter = s">
            {{ s === "overall" ? "overall" : s.replace("perf:", "档 ") }}
          </span>
        </div>
        <div class="tbl-wrap">
          <table class="cmp-table">
            <thead>
              <tr>
                <th class="rowlab" :style="{ width: '150px' }">指标</th>
                <th v-if="baseCol" class="dim">{{ colLabel(baseCol) }}（基线）</th>
                <template v-for="c in cmpCols" :key="c.id">
                  <th>{{ colLabel(c) }}</th>
                  <th class="dim" style="width: 90px">Δ</th>
                  <th class="dim" style="width: 72px">判定</th>
                </template>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!cmpRows.length || !baseCol">
                <td :colspan="1 + (baseCol ? 1 : 0) + cmpCols.length * 3" class="empty">该范围无指标行</td>
              </tr>
              <tr v-for="r in cmpRows" :key="`${r.scope}|${r.key}`">
                <td class="rowlab mono">
                  {{ r.key }}
                  <span class="faint" :title="r.lower_is_better ? '越低越好' : '越高越好'">{{ r.lower_is_better ? "↓" : "↑" }}</span>
                </td>
                <td v-if="baseCol" class="num mono">{{ fmtVal(r.key, r.values[baseCol.id]) }}</td>
                <template v-for="c in cmpCols" :key="c.id">
                  <td class="num mono">{{ fmtVal(r.key, r.values[c.id]) }}</td>
                  <td class="num mono dim">{{ fmtDelta(r.key, r.delta[c.id]) }}</td>
                  <td>
                    <span v-if="!r.verdict[c.id]" class="faint">—</span>
                    <span v-else class="lamp" :class="verdictClass(r.verdict[c.id])"><i></i>{{ r.verdict[c.id] }}</span>
                  </td>
                </template>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="footnote">指标并集：某对比档缺该指标记「缺失」，基线缺该指标记「新增」· 时延族 ↓ 越低越好</div>
      </section>

      <section class="card">
        <div class="card-head">
          <h3>参数对比</h3>
          <span class="sub">归档时人工填写的部署 / 输入参数（键并集 × 归档列）</span>
        </div>
        <table>
          <thead>
            <tr>
              <th style="width: 150px">参数</th>
              <th v-for="a in compare.archives" :key="a.id">{{ colLabel(a) }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!paramKeys.length"><td :colspan="compare.archives.length + 1" class="empty">参与对比的归档均无人工参数</td></tr>
            <tr v-for="k in paramKeys" :key="k">
              <td class="rowlab mono">{{ k }}</td>
              <td v-for="a in compare.archives" :key="a.id" class="mono">{{ a.params?.[k] ?? "—" }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </div>
  <PerfArchiveDrawer v-if="drawer" :prefill="drawer.prefill" :edit-archive="drawer.editArchive"
                     @close="drawer = null" @saved="load" />
</template>

<style scoped>
.cmp-table th:first-child,
.cmp-table td.rowlab {
  position: sticky;
  left: 0;
  background: var(--bg1);
  text-align: left;
  z-index: 1;
}
.cmp-table .num { text-align: right; }
</style>
