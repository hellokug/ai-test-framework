<script setup lang="ts">
/** 数据集管理页（对齐 v1 common2 datasets 三段式）：
 * ① 目录：本机行 ⊕ evalscope 基准全集行（本机已有/近似徽标），5 维筛选 + 计数 + 分页 +
 *    ⚙ 列设置（tableCols 列模型：显隐弹层 + 表头拖宽，「维度」独立列） +
 *    详情抽屉 + 下载（<a href> 直链）+ 删除登记；基准列举失败横幅+重试（不拿 mock 冒充）；
 * ② 导入四来源抽屉（上传/开源基准 HF 搜索/远程直链/功能 jsonl）；
 * ③ 全局设置：datasets_dir/cache_dir/hf_endpoint/remote_url + 连通性探测双徽标 + env_locked 提示。 */
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as D from "../api/datasets";
import { DS_CAP_LABELS, mockDatasets, mockDatasetSettings, mockOnlineDatasets } from "../data/mock";
import { clampPage, pageSlice, totalPages } from "../composables/usePager";
import { toast } from "../stores/toast";
import { tableCols, type ColDef } from "../stores/tableCols";
import type { BenchmarkEntry, DatasetEntry } from "../types";
import DsImportDrawer from "../components/DsImportDrawer.vue";
import ColSettings from "../components/ColSettings.vue";
import FilterSearchBox from "../components/FilterSearchBox.vue";
import { hit } from "../utils/search";
import type { FilterField } from "../utils/search";
import DrawerShell from "../components/DrawerShell.vue";
import PageHead from "../components/PageHead.vue";
import EmptyState from "../components/EmptyState.vue";
import CardPanel from "../components/CardPanel.vue";

interface BenchRow extends BenchmarkEntry {
  kind: "bench";
  local?: string;
  local_like?: string;
}
interface LocalRow extends DatasetEntry {
  kind: "local";
}

/* ---------------- 列模型：⚙ 列显隐弹层 + 表头右缘拖拽列宽（对齐 TaskTable） ---------------- */

const TABLE_ID = "datasets";
/** required = ⚙ 弹层不可关；noResize = 不出拖拽手柄（操作列随按钮定宽）；
 * 「维度」列 = 能力维度（本机 capabilities / 基准 capabilities ⊕ tags）。 */
const DS_COLS: ColDef[] = [
  { key: "type", label: "类型", required: true, w: 90 },
  { key: "name", label: "名称", required: true, w: 240 },
  { key: "caps", label: "维度", w: 150 },
  { key: "source", label: "来源", w: 170 },
  { key: "stats", label: "规模 / 概要", w: 170 },
  { key: "path", label: "path · dataset_id", w: 200 },
  { key: "acts", label: "操作", required: true, w: 150, noResize: true, r: true },
];
tableCols.register(TABLE_ID, DS_COLS, "数据集目录");
onBeforeUnmount(() => tableCols.unregister(TABLE_ID));

const visibleCols = computed(() => DS_COLS.filter((c) => tableCols.isOn(TABLE_ID, c.key)));
function show(key: string): boolean {
  return tableCols.isOn(TABLE_ID, key);
}
function colW(key: string): string {
  return `${tableCols.widthOf(TABLE_ID, key)}px`;
}

/** th 右缘拖拽改宽：mousemove 实时写 store（fixed 布局即时生效），mouseup 落盘 */
function startResize(ev: MouseEvent, key: string): void {
  const th = (ev.currentTarget as HTMLElement).closest("th");
  if (!th) return;
  ev.preventDefault();
  ev.stopPropagation();
  const startX = ev.clientX;
  const startW = th.offsetWidth;
  document.body.classList.add("col-resizing");
  const onMove = (e: MouseEvent): void => {
    tableCols.setWidth(TABLE_ID, key, startW + e.clientX - startX);
  };
  const onUp = (): void => {
    document.body.classList.remove("col-resizing");
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    tableCols.persist();
  };
  // RISK: 全局监听依赖 mouseup 收尾（切窗口失焦时不触发则监听残留，下次拖拽前 body 仍带 col-resizing）
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

const localRows = ref<LocalRow[]>([]);
const benchRows = ref<BenchRow[]>([]);
const benchError = ref("");
const loading = ref(true);

const filters = ref<{ type: string; kind: string; state: string; cap: string; q: string }>({
  type: "",
  kind: "",
  state: "",
  cap: "",
  q: "",
});
const qVals = ref<Record<string, string>>({});
/** 搜索框筛选项：字段按行类型各自取值（本机行无 dataset_id/tags、基准行无 notes/path） */
const FIELDS: FilterField[] = [
  { key: "name", label: "名称", ph: "名称包含…" },
  { key: "id", label: "ID", ph: "dataset_id 包含…" },
  { key: "path", label: "路径", ph: "path 包含…" },
  { key: "notes", label: "说明", ph: "notes / 来源包含…" },
  { key: "tags", label: "标签", ph: "标签包含…" },
];
/** 逐行各筛选项的取值域（基准行 path 取本机已有路径 local，未下载则条件不命中） */
function qHay(r: LocalRow | BenchRow): Record<string, unknown[]> {
  return r.kind === "bench"
    ? {
        name: [r.name, r.pretty_name],
        id: [r.dataset_id],
        path: [r.local],
        notes: [r.pretty_name],
        tags: [r.tags],
      }
    : {
        name: [r.name],
        id: [r.type, r.name],
        path: [r.path],
        notes: [r.notes, r.source],
        tags: [r.capabilities],
      };
}
const pageNum = ref(1);
const pageSize = ref(15);

const detail = ref<{ kind: "local"; row: LocalRow } | { kind: "bench"; row: BenchRow } | null>(null);
const importDrawer = ref<{ preset?: { hfId?: string; name?: string; capabilities?: string[] } } | null>(null);

/* ---------------- 设置段 ---------------- */

const settings = ref<{ settings: Record<string, string>; env_locked: Record<string, boolean> } | null>(null);
const probe = ref<{ hf?: { ok: boolean; latency_ms?: number; error?: string; status?: number }; remote?: { ok: boolean; configured?: boolean; latency_ms?: number; error?: string } } | null>(null);
const probing = ref(false);

async function loadSettings(): Promise<void> {
  if (!live.value) {
    settings.value = mockDatasetSettings();
    return;
  }
  try {
    settings.value = await D.getDatasetSettings();
  } catch {
    settings.value = null;
  }
}

async function saveSettings(): Promise<void> {
  if (!live.value || !settings.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  const s = settings.value.settings;
  const patch: Record<string, string> = { hf_endpoint: s.hf_endpoint || "", remote_url: s.remote_url || "" };
  if (s.datasets_dir) patch.datasets_dir = s.datasets_dir;
  if (s.cache_dir) patch.cache_dir = s.cache_dir;
  try {
    // RISK: 网络 PUT——写 ./data/dataset_settings.json，上传/导入/下载即时走新路径
    await D.saveDatasetSettings(patch);
    toast("数据集设置已保存（上传/导入/下载即时走新路径）");
    await loadSettings();
  } catch (err) {
    toast(`保存失败：${(err as Error).message}`, true);
  }
}

async function doProbe(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  probing.value = true;
  probe.value = null;
  try {
    probe.value = await D.probeOnlineStatus();
  } catch (err) {
    toast(`探测失败：${(err as Error).message}`, true);
  } finally {
    probing.value = false;
  }
}

/* ---------------- 目录段 ---------------- */

async function loadBench(): Promise<void> {
  if (!live.value) {
    benchRows.value = mockOnlineDatasets().items.map((b) => ({ ...b, kind: "bench" as const }));
    benchError.value = "";
    return;
  }
  try {
    const online = await D.listOnlineDatasets();
    benchRows.value = (online.items || []).map((b) => ({ ...b, kind: "bench" as const }));
    benchError.value = "";
  } catch (err) {
    // 首载失败：mock 演示行不能冒充真数据，宁缺勿假（对齐 v1）
    benchRows.value = [];
    benchError.value = (err as Error).message;
  }
}

async function load(): Promise<void> {
  if (live.value) {
    const data = await D.listDatasets();
    localRows.value = (data.items || []).map((r) => ({ ...r, kind: "local" as const }));
  } else {
    localRows.value = mockDatasets().items.map((r) => ({ ...r, kind: "local" as const }));
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    // 三路并行 + 超时兜底：目录扫描/基准全集冷启动可能很慢（阻塞型后端），
    // 单路挂起不能拖死整页（设置卡与刷新按钮保持可用）
    const timed = <T,>(p: Promise<T>, ms = 20000): Promise<T> =>
      Promise.race([
        p,
        new Promise<T>((_, rej) => setTimeout(() => rej(new Error(`超时（>${ms / 1000}s，后端目录扫描阻塞？）`)), ms)),
      ]);
    await Promise.allSettled([timed(load()), loadBench(), timed(loadSettings())]);
  } catch (err) {
    toast(`数据集目录加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

const typeOptions = computed(() => [...new Set(localRows.value.map((r) => String(r.type || "")))].filter(Boolean));

/** 目录全部行：本机在前，基准全集在后按名排（v1 dsAllRows） */
const allRows = computed(() => [
  ...localRows.value,
  ...benchRows.value.slice().sort((a, b) => String(a.name).localeCompare(String(b.name))),
]);

function storageOf(r: LocalRow | BenchRow): string {
  return r.kind === "bench" ? (r.local ? "local" : "online") : "local";
}
function ownOf(r: LocalRow | BenchRow): string {
  return r.ownership || (r.kind === "bench" ? "open" : "self");
}

const filtered = computed(() => {
  const f = filters.value;
  return allRows.value.filter((r) => {
    if (f.type && String(r.type || "accuracy") !== f.type) return false;
    if (f.kind && (r.kind === "bench" ? f.kind !== "bench" : f.kind !== ownOf(r))) return false;
    if (f.state && storageOf(r) !== f.state) return false;
    if (f.cap && !(r.capabilities || []).includes(f.cap)) return false;
    const caps = (r.capabilities || []).map((k) => DS_CAP_LABELS[k] || k);
    const hay = qHay(r);
    for (const [k, v] of Object.entries(qVals.value)) {
      if (!hit(v, ...(hay[k] ?? []))) return false;
    }
    if (r.kind === "bench") {
      const tags = (r.tags || []).join(" ");
      return hit(f.q, r.name, r.pretty_name, r.dataset_id, tags, ...caps);
    }
    return hit(f.q, r.name, r.notes, r.path, r.source, ...caps);
  });
});
const countText = computed(() => {
  const local = localRows.value;
  const opened = local.filter((r) => ownOf(r) === "open").length;
  return `共 ${filtered.value.length} 行 · 本机 ${local.length}（自建 ${local.length - opened} · 开源 ${opened}）· 基准 ${benchRows.value.length}（本机已有 ${benchRows.value.filter((b) => b.local).length}）`;
});
const pageItems = computed(() => {
  const pages = totalPages(filtered.value.length, pageSize.value);
  return pageSlice(filtered.value, clampPage(pageNum.value, pages), pageSize.value);
});

function refOf(r: LocalRow): string {
  return `${r.type}:${r.name}`;
}
function capChips(r: LocalRow | BenchRow): string {
  return (r.capabilities || []).map((c) => DS_CAP_LABELS[c] || c).join(" · ");
}
/** 维度列文本：capabilities 优先，基准行无 capabilities 时回退前 3 个 tags（对齐原名称副行） */
function capsText(r: LocalRow | BenchRow): string {
  const caps = capChips(r);
  if (caps) return caps;
  return r.kind === "bench" ? (r.tags || []).slice(0, 3).join(" ") : "";
}
function statsText(r: LocalRow | BenchRow): string {
  if (r.kind === "bench") {
    return `${(r.metrics || []).join(", ") || "—"} · subsets ${r.subset_count ?? (r.subsets || []).length}${r.few_shot_num ? ` · few-shot ${r.few_shot_num}` : ""}`;
  }
  return r.stats?.count !== undefined ? `${r.stats.count} 条` : "—";
}

async function delDataset(r: LocalRow): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  if (!confirm(`删除数据集登记 ${refOf(r)}?（文件保留）`)) return;
  try {
    // RISK: 网络删除——仅删 catalog 登记，数据文件保留
    await D.deleteDataset(refOf(r));
    toast("已删除登记（数据文件保留）");
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  detail.value = null;
  await load();
}

function benchImport(b: { name: string; dataset_id?: string; capabilities?: string[] }): void {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  importDrawer.value = {
    preset: { hfId: b.dataset_id || b.name, name: b.name, capabilities: b.capabilities || [] },
  };
}

async function reloadAll(): Promise<void> {
  await Promise.all([load(), loadBench()]);
}
</script>

<template>
  <div class="wrap">
    <PageHead title="数据集目录" crumb="本机登记 ⊕ evalscope 基准全集 · 导入即离线可用 · 版本/seed 为复现凭证">
      <template #right><button class="btn" :disabled="loading" @click="reloadAll">↻ 刷新</button>
        <button class="btn primary" @click="live ? (importDrawer = {}) : toast('该操作需 live 模式（后端启动后）可用', true)">＋ 导入数据集</button></template>
    </PageHead>

    <!-- ① 目录 -->
    <CardPanel>
      <div class="toolbar">
        <select v-model="filters.type" class="in" style="width: auto">
          <option value="">全部类型</option>
          <option v-for="t in [...new Set([...typeOptions, 'accuracy', 'functional', 'perf'])]" :key="t" :value="t">{{ t }}</option>
        </select>
        <select v-model="filters.kind" class="in" style="width: auto">
          <option value="">全部来源</option>
          <option value="self">自建</option>
          <option value="open">开源</option>
          <option value="bench">evalscope 基准</option>
        </select>
        <select v-model="filters.state" class="in" style="width: auto">
          <option value="">全部位置</option>
          <option value="local">本机</option>
          <option value="online">在线</option>
        </select>
        <select v-model="filters.cap" class="in" style="width: auto">
          <option value="">全部维度</option>
          <option v-for="(label, cap) in DS_CAP_LABELS" :key="cap" :value="cap">{{ label }}</option>
        </select>
        <FilterSearchBox v-model:kw="filters.q" v-model:vals="qVals" :fields="FIELDS" kw-ph="名称 / notes / path / dataset_id…" />
        <span class="gap"></span>
        <span class="pginfo">{{ countText }}</span>
        <ColSettings />
      </div>
      <div v-if="benchError" style="margin: 10px 14px 0; padding: 8px 12px; border: 1px solid color-mix(in srgb, var(--bad) 35%, transparent); border-radius: 8px; font-size: 12.5px; color: var(--bad)">
        evalscope 基准全集列举失败（目录暂缺开源基准行）：{{ benchError }}
        <button class="btn sm" type="button" style="margin-left: 8px" @click="loadBench">重试</button>
      </div>
      <div class="tbl-wrap">
      <table class="fixcols">
        <thead>
          <tr>
            <th
              v-for="c in visibleCols"
              :key="c.key"
              :class="{ rz: !c.noResize, r: c.r }"
              :style="{ width: colW(c.key) }"
            >
              {{ c.label }}
              <span
                v-if="!c.noResize"
                class="rz-handle"
                aria-hidden="true"
                @mousedown="startResize($event, c.key)"
              ></span>
            </th>
          </tr>
        </thead>
        <tbody>
 <EmptyState v-if="!pageItems.length" :colspan="visibleCols.length">{{ loading ? "加载中…" : "没有符合筛选条件的数据集 —— 调整筛选，或从「导入」区新增" }}</EmptyState>
          <template v-for="r in pageItems" :key="r.kind === 'bench' ? `b:${r.name}` : `l:${refOf(r)}`">
            <tr v-if="r.kind === 'local'">
              <td v-if="show('type')"><span class="tag">{{ r.type }}</span></td>
              <td v-if="show('name')">
                <div class="tname">
                  <b class="mono">{{ r.name }}</b>
                  <span class="sub">{{ r.notes || "&nbsp;" }}</span>
                </div>
              </td>
              <td v-if="show('caps')" class="dim" style="white-space: normal; word-break: break-word">{{ capsText(r) || "—" }}</td>
              <td v-if="show('source')">
                <span class="tag">{{ ownOf(r) === "open" ? "开源" : "自建" }}</span>
                <span class="dim" style="margin-left: 6px">{{ r.source || "—" }}</span>
                <span v-if="r.registered === false" class="tag" title="本机已有，尚未登记 catalog" style="margin-left: 4px">未登记</span>
              </td>
              <td v-if="show('stats')" class="dim" style="white-space: normal; word-break: break-word">{{ statsText(r) }}</td>
              <td v-if="show('path')" class="mono faint" style="font-size: 11px">{{ r.path || "—" }}</td>
              <td v-if="show('acts')" style="text-align: right; white-space: nowrap">
                <div class="acts-txt">
                  <button class="btn sm" @click="detail = { kind: 'local', row: r }">详情</button>
                  <a v-if="live" class="btn sm" :href="D.datasetDownloadUrl(refOf(r))" title="下载数据集文件">下载</a>
                  <button v-if="r.registered !== false" class="btn sm danger" @click="delDataset(r)">删除</button>
                </div>
              </td>
            </tr>
            <tr v-else>
              <td v-if="show('type')"><span class="tag">accuracy</span></td>
              <td v-if="show('name')">
                <div class="tname">
                  <b class="mono">{{ r.name }}</b>
                  <span class="sub">{{ r.pretty_name && r.pretty_name !== r.name ? r.pretty_name : "&nbsp;" }}</span>
                </div>
              </td>
              <td v-if="show('caps')" class="dim" style="white-space: normal; word-break: break-word">{{ capsText(r) || "—" }}</td>
              <td v-if="show('source')">
                <span class="tag">evalscope</span>
                <span v-if="r.local" class="lamp ok" style="margin-left: 6px"><i></i>已有 · {{ r.local }}</span>
                <span v-else-if="r.local_like" class="lamp idle" style="margin-left: 6px"><i></i>近似 · {{ r.local_like }}</span>
                <span v-else class="faint" style="margin-left: 6px">未下载</span>
              </td>
              <td v-if="show('stats')" class="dim" style="white-space: normal; word-break: break-word">{{ statsText(r) }}</td>
              <td v-if="show('path')" class="mono faint" style="font-size: 11px">{{ r.dataset_id || "—" }}</td>
              <td v-if="show('acts')" style="text-align: right; white-space: nowrap">
                <div class="acts-txt">
                  <button class="btn sm" @click="detail = { kind: 'bench', row: r }">详情</button>
                  <button class="btn sm primary" @click="benchImport(r)">导入</button>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
      </div>
      <div class="pager">
        <span class="pginfo">第 {{ clampPage(pageNum, totalPages(filtered.length, pageSize)) }} / {{ totalPages(filtered.length, pageSize) || 1 }} 页</span>
        <button class="pg" :class="{ off: pageNum <= 1 }" @click="pageNum = clampPage(pageNum - 1, totalPages(filtered.length, pageSize))">‹</button>
        <button v-for="p in totalPages(filtered.length, pageSize)" :key="p" v-show="totalPages(filtered.length, pageSize) <= 8 || p === 1 || p === totalPages(filtered.length, pageSize) || Math.abs(p - pageNum) <= 2" class="pg" :class="{ on: pageNum === p }" @click="pageNum = p">{{ p }}</button>
        <button class="pg" :class="{ off: pageNum >= totalPages(filtered.length, pageSize) }" @click="pageNum = clampPage(pageNum + 1, totalPages(filtered.length, pageSize))">›</button>
        <span class="gap"></span>
        <select v-model.number="pageSize" class="in pgsel">
          <option :value="15">15 / 页</option><option :value="30">30 / 页</option><option :value="50">50 / 页</option>
        </select>
      </div>
        </CardPanel>

    <!-- ③ 全局设置 -->
    <CardPanel title="全局设置">
      <template #extra><span class="sub">路径与在线源 · env &gt; 设置文件（./data/dataset_settings.json）&gt; config 默认</span></template> <div v-if="settings" style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px 14px; padding: 14px">
        <div class="ns-field">
          <label>datasets_dir <span v-if="settings.env_locked.datasets_dir" class="tag">被 AITE_DATASETS_DIR 覆盖</span></label>
          <input v-model="settings.settings.datasets_dir" class="in mono" />
        </div>
        <div class="ns-field">
          <label>cache_dir <span v-if="settings.env_locked.cache_dir" class="tag">被 HF_HOME 覆盖</span></label>
          <input v-model="settings.settings.cache_dir" class="in mono" />
        </div>
        <div class="ns-field">
          <label>hf_endpoint <span v-if="settings.env_locked.hf_endpoint" class="tag">被 HF_ENDPOINT 覆盖</span></label>
          <input v-model="settings.settings.hf_endpoint" class="in mono" placeholder="https://hf-mirror.com" />
        </div>
        <div class="ns-field">
          <label>remote_url <span v-if="settings.env_locked.remote_url" class="tag">被 AITE_DATASET_REMOTE_URL 覆盖</span></label>
          <input v-model="settings.settings.remote_url" class="in mono" placeholder="远程直链源（可空）" />
        </div>
      </div>
      <EmptyState v-else>设置加载失败（后端未启动？）</EmptyState>
      <div class="toolbar" style="border-top: 1px solid var(--line); border-bottom: none">
        <button class="btn" :disabled="probing" @click="doProbe">探测连通性</button>
        <template v-if="probe?.hf">
          <span class="lamp" :class="probe.hf.ok ? 'ok' : 'bad'"><i></i>HF 镜像 {{ probe.hf.ok ? `通 · ${probe.hf.latency_ms}ms` : `不通（${probe.hf.error || probe.hf.status}）` }}</span>
        </template>
        <template v-if="probe?.remote">
          <span class="lamp" :class="!probe.remote.configured ? 'idle' : probe.remote.ok ? 'ok' : 'bad'">
            <i></i>远程源 {{ !probe.remote.configured ? "未配置" : probe.remote.ok ? `通 · ${probe.remote.latency_ms}ms` : `不通（${probe.remote.error}）` }}
          </span>
        </template>
        <span class="gap"></span>
        <button class="btn primary" @click="saveSettings">保存设置</button>
      </div>
        </CardPanel>
  </div>

  <!-- 详情抽屉 -->
  <DrawerShell v-if="detail" :title='detail.kind === "bench" ? `evalscope 基准 · ${detail.row.name}` : `数据集详情 · ${detail.row.type}/${detail.row.name}`' :crumb='detail.kind === "bench" ? "基准信息与导入参数（未下载可导入后离线用）" : "来源 / 统计 / notes / 复现凭证"' @close="detail = null">
      <div class="d-body">
        <div class="kv">
          <template v-if="detail.kind === 'local'">
            <span class="k">名称</span><span class="v mono">{{ detail.row.name }}</span>
            <span class="k">登记 id</span><span class="v mono faint">{{ detail.row.id || "—" }}</span>
            <span class="k">来源</span><span class="v">{{ detail.row.ownership === "open" ? "开源" : "自建" }} · {{ detail.row.source || "—" }}</span>
            <span class="k">能力维度</span><span class="v">{{ capChips(detail.row) || "—" }}</span>
            <span class="k">version</span><span class="v mono">{{ detail.row.version || "—" }}</span>
            <span class="k">规模</span><span class="v">{{ statsText(detail.row) }}</span>
            <span class="k">文件路径</span><span class="v mono">{{ detail.row.path || "—" }}</span>
            <span class="k">notes</span><span class="v">{{ detail.row.notes || "—" }}</span>
          </template>
          <template v-else>
            <span class="k">基准名</span><span class="v mono">{{ detail.row.name }}</span>
            <span class="k">pretty_name</span><span class="v">{{ detail.row.pretty_name || "—" }}</span>
            <span class="k">dataset_id</span><span class="v mono">{{ detail.row.dataset_id || "—" }}</span>
            <span class="k">标签</span><span class="v">{{ (detail.row.tags || []).join(" ") || "—" }}</span>
            <span class="k">指标</span><span class="v mono">{{ (detail.row.metrics || []).join(", ") || "—" }}</span>
            <span class="k">subsets</span>
            <span class="v">
              {{ detail.row.subset_count ?? (detail.row.subsets || []).length }} 个<template v-if="detail.row.subsets?.length">：{{ detail.row.subsets.slice(0, 6).join("、") }}{{ (detail.row.subsets || []).length > 6 ? " …" : "" }}</template>
            </span>
            <span class="k">few-shot</span><span class="v">{{ detail.row.few_shot_num || 0 }}</span>
            <span class="k">本机状态</span>
            <span class="v">
              <template v-if="detail.row.local">✓ 本机已有（{{ detail.row.local }}）</template>
              <template v-else-if="detail.row.local_like">近似 · {{ detail.row.local_like }}</template>
              <template v-else>未下载（导入后完全离线可用）</template>
            </span>
          </template>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" @click="detail = null">关闭</button>
        <template v-if="detail.kind === 'local' && live">
          <a class="btn" :href="D.datasetDownloadUrl(refOf(detail.row))">下载文件</a>
          <button class="btn danger" @click="delDataset(detail.row)">删除登记</button>
        </template>
        <button v-if="detail.kind === 'bench'" class="btn primary" @click="benchImport(detail.row); detail = null">导入此基准</button>
      </div>
  </DrawerShell>

  <DsImportDrawer
    v-if="importDrawer"
    :preset="importDrawer.preset || null"
    @close="importDrawer = null"
    @saved="load()"
  />
</template>
