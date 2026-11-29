<script setup lang="ts">
/** 性能脚本库页（v1 perf2 scripts 落库版）：1 脚本 = 1 份压测编排 spec 快照
 * （/perf/scripts 五端点）。行内：发起压测（任务抽屉 new + 脚本 spec 预填）/
 * 复制（脚本抽屉 copy + 「· 副本」名）/ 编辑（edit）/ 删除（confirm 硬删）。 */
import { computed, onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import { setNavCount } from "../stores/counts";
import { toast } from "../stores/toast";
import { shortTime } from "../utils/format";
import type { PerfScript } from "../types";
import PerfFormDrawer from "../components/PerfFormDrawer.vue";
import FilterSearchBox from "../components/FilterSearchBox.vue";
import { hit } from "../utils/search";
import type { FilterField } from "../utils/search";
import PageHead from "../components/PageHead.vue";
import EmptyState from "../components/EmptyState.vue";
import CardPanel from "../components/CardPanel.vue";

type PerfSec = Record<string, unknown>;

const scripts = ref<PerfScript[]>([]);
const loading = ref(true);

const fEngine = ref("");
const fMode = ref("");
const fKw = ref("");
const fVals = ref<Record<string, string>>({});
/** 搜索框筛选项：脚本名 / ID */
const FIELDS: FilterField[] = [
  { key: "name", label: "脚本名", ph: "脚本名包含…" },
  { key: "id", label: "ID", ph: "ID 包含…" },
];

/** 抽屉描述：target=script 新建/复制/编辑快照；target=task（mode=new + task=脚本）
 * 发起压测（抽屉 prefill 按 spec 打底） */
const drawer = ref<{ mode: "new" | "edit" | "copy"; target: "task" | "script"; task: PerfScript | null } | null>(null);

const MODE_LABEL: Record<string, string> = { baseline: "基准", ramp: "爬坡", probe: "摸高", soak: "长稳" };

async function load(): Promise<void> {
  if (live.value) {
    const ss = await P.listPerfScripts().catch(() => ({ count: 0, items: [] as PerfScript[] }));
    scripts.value = ss.items;
    setNavCount("perf:scripts", ss.count);
  } else {
    scripts.value = []; // 演示数据已删（owner 2026-11-27）：脚本库只出真数据
    setNavCount("perf:scripts", 0);
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`脚本清单加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

const filtered = computed(() => {
  return scripts.value.filter((s) => {
    const perf = perfOf(s);
    return (
      (!fEngine.value || s.spec?.engine === fEngine.value) &&
      (!fMode.value || perf.mode === fMode.value) &&
      hit(fVals.value.name, s.name) &&
      hit(fVals.value.id, s.id) &&
      hit(fKw.value, s.name, s.id)
    );
  });
});

function needLive(): boolean {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return false;
  }
  return true;
}

function perfOf(s: PerfScript): PerfSec {
  return (s.spec?.perf || {}) as PerfSec;
}

function engineModeOf(s: PerfScript): string {
  const mode = String(perfOf(s).mode || "");
  return `${s.spec?.engine || "—"} · ${MODE_LABEL[mode] || mode || "—"}`;
}

function loadOf(s: PerfScript): string {
  const p = perfOf(s);
  if (p.dataset) return String(p.dataset);
  const syn = p.synthetic as { count?: number } | undefined;
  if (syn) return `固定输出 ${syn.count ?? "?"} 条`;
  return "—";
}

function gradOf(s: PerfScript): string {
  const p = perfOf(s);
  const mode = String(p.mode || "");
  const dur = p.duration !== undefined ? ` · ${p.duration}s` : "";
  if (mode === "baseline") {
    const b = p.baseline as { parallel?: number } | undefined;
    if (b) return `固定 ${b.parallel} 并发${dur}`;
    return p.rate !== undefined ? `QPS ${String(p.rate)}${dur}` : "—";
  }
  if (mode === "ramp") {
    const g = (p.ramp || p.rate) as { from?: number; to?: number; step?: number; sla?: unknown[] } | undefined;
    if (!g || typeof g !== "object") return "—";
    const axis = p.ramp ? "并发" : "QPS";
    return `${axis} ${g.from}→${g.to} 步 ${g.step}${Array.isArray(g.sla) && g.sla.length ? " · SLA" : ""}${p.level_duration !== undefined ? ` · 每档 ${p.level_duration}s` : ""}`;
  }
  if (mode === "probe") {
    const pr = p.probe as { max_parallel?: number; sla?: Record<string, number> } | undefined;
    if (!pr) return "—";
    const entry = pr.sla ? Object.entries(pr.sla)[0] : undefined;
    return `摸高 →${pr.max_parallel ?? "?"}${entry ? ` · ${entry[0]} ≤ ${entry[1]}` : ""}`;
  }
  if (mode === "soak") {
    const sk = p.soak as { parallel?: number } | undefined;
    return `长稳 ${sk?.parallel ?? "?"} 并发 · ${p.duration ?? "?"}s`;
  }
  return "—";
}

function runScript(s: PerfScript): void {
  if (!needLive()) return;
  drawer.value = { mode: "new", target: "task", task: s };
}

function copyScript(s: PerfScript): void {
  drawer.value = { mode: "copy", target: "script", task: s };
}

function editScript(s: PerfScript): void {
  drawer.value = { mode: "edit", target: "script", task: s };
}

async function delScript(s: PerfScript): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除脚本「${s.name}」？（编排 spec 快照硬删，不影响已建任务）`)) return;
  try {
    // RISK: 网络删除——脚本快照不可恢复；已创建任务持有各自 spec 副本不受影响
    await P.deletePerfScript(s.id);
    toast(`已删除脚本「${s.name}」`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}
</script>

<template>
  <div class="wrap">
    <PageHead title="脚本库" crumb="1 脚本 = 1 份压测编排 spec 快照 · 保存过引擎校验 · 发起压测 / 复制 / 编辑 / 删除">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn primary" @click="needLive() && (drawer = { mode: 'new', target: 'script', task: null })">＋ 新建脚本</button></template>
    </PageHead>
    <CardPanel>
      <div class="toolbar">
        <select v-model="fEngine" class="in" style="width: auto; min-width: 150px">
          <option value="">全部引擎</option>
          <option value="evalscope-perf">evalscope-perf</option>
          <option value="locust">locust</option>
        </select>
        <select v-model="fMode" class="in" style="width: auto">
          <option value="">全部模式</option>
          <option v-for="(label, key) in MODE_LABEL" :key="key" :value="key">{{ label }}</option>
        </select>
        <FilterSearchBox v-model:kw="fKw" v-model:vals="fVals" :fields="FIELDS" kw-ph="按脚本名 / id 过滤…" />
        <span class="gap"></span>
        <span class="pginfo">{{ live ? `真实后端 · 命中 ${filtered.length} 个脚本` : "mock 演示 · 脚本库需 live 模式（后端启动后可用）" }}</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>脚本</th><th>引擎/模式</th><th>负载</th><th>梯度</th><th>最近更新</th>
            <th style="text-align: right">操作</th>
          </tr>
        </thead>
        <tbody>
 <EmptyState v-if="!filtered.length" colspan="6">{{ loading ? "加载中…" : live ? "还没有脚本 —— 点「＋ 新建脚本」把常用编排沉淀为快照" : "脚本库需 live 模式（后端启动后可用）" }}</EmptyState>
          <tr v-for="s in filtered" :key="s.id">
            <td>
              <div class="tname"><b>{{ s.name }}</b><span class="sub mono">{{ s.id.slice(0, 8) }}</span></div>
            </td>
            <td class="mono dim">{{ engineModeOf(s) }}</td>
            <td class="dim">{{ loadOf(s) }}</td>
            <td class="mono dim">{{ gradOf(s) }}</td>
            <td class="dim">{{ shortTime(s.updated_at) || "—" }}</td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt">
                <button class="btn sm primary" title="按脚本 spec 创建任务并运行" @click="runScript(s)">发起压测</button>
                <button class="btn sm" @click="copyScript(s)">复制</button>
                <button class="btn sm" @click="editScript(s)">编辑</button>
                <button class="btn sm danger" @click="delScript(s)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ filtered.length }} 个脚本（domain=perf · scripts）· 复制/编辑只动快照，发起压测走任务链路（任务持有独立 spec 副本）</div>
        </CardPanel>
  </div>

  <PerfFormDrawer
    v-if="drawer"
    :mode="drawer.mode"
    :target="drawer.target"
    :task="drawer.target === 'script' ? drawer.task : null"
    :prefill="drawer.target === 'task' ? drawer.task : null"
    @close="drawer = null"
    @saved="load"
  />
</template>
