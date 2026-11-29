<script setup lang="ts">
/** 脚本库页（对齐 v1 functional2 scripts 页 + api32 wireScripts）：
 * 场景/类型/来源/关键词筛选 + 脚本表（行数/来源/最近更新）+ 定向执行（tools.cases
 * 精确定向该脚本 → 任务抽屉预填）/编辑（ScriptFormDrawer）/删除 + 从数据集导入。 */
import { computed, onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockScenarios, mockScripts } from "../data/mock";
import { setNavCount } from "../stores/counts";
import { toast } from "../stores/toast";
import { shortTime } from "../utils/format";
import type { Scenario, ScriptMeta } from "../types";
import ScriptFormDrawer from "../components/ScriptFormDrawer.vue";
import ScriptImportDrawer from "../components/ScriptImportDrawer.vue";
import TaskFormDrawer from "../components/TaskFormDrawer.vue";
import FilterSearchBox from "../components/FilterSearchBox.vue";
import { hit } from "../utils/search";
import type { FilterField } from "../utils/search";
import PageHead from "../components/PageHead.vue";
import EmptyState from "../components/EmptyState.vue";
import CardPanel from "../components/CardPanel.vue";

const scripts = ref<ScriptMeta[]>([]);
const scenarios = ref<Scenario[]>([]);
const loading = ref(true);

const fScen = ref("");
const fType = ref("");
const fSrc = ref("");
const fKw = ref("");
const fVals = ref<Record<string, string>>({});
/** 搜索框筛选项：脚本名 / ID / 场景 */
const FIELDS: FilterField[] = [
  { key: "name", label: "脚本名", ph: "脚本名包含…" },
  { key: "id", label: "ID", ph: "ID 包含…" },
  { key: "scenario", label: "场景", ph: "场景包含…" },
];

const scriptEdit = ref<string | null>(null);
const showNew = ref(false);
const importDrawer = ref(false);
/** 定向执行：新建任务抽屉 + 预填（该脚本场景 + 行 id 全集） */
const runDrawer = ref<{ scenario: string; cases: string[] } | null>(null);

async function load(): Promise<void> {
  if (live.value) {
    const [sc, ss] = await Promise.all([
      F.listScripts().catch(() => ({ count: 0, items: [] as ScriptMeta[] })),
      F.listScenarios().catch(() => ({ count: 0, items: [] as Scenario[] })),
    ]);
    scripts.value = sc.items;
    scenarios.value = ss.items;
    setNavCount("functional:scripts", sc.count);
  } else {
    scripts.value = mockScripts().items;
    scenarios.value = mockScenarios().items;
    setNavCount("functional:scripts", scripts.value.length);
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

const types = computed(() => [
  ...new Set(scripts.value.map((s) => (s.row_types && s.row_types.length ? s.row_types.join("·") : s.case_type || "—"))),
]);
const srcs = computed(() => [...new Set(scripts.value.map((s) => s.source || "manual"))]);

function typeOf(s: ScriptMeta): string {
  return (s.row_types && s.row_types.length ? s.row_types.join("·") : s.case_type) || "—";
}
function srcOf(s: ScriptMeta): string {
  return s.source === "import" ? "数据集导入" : "手工创建";
}

const filtered = computed(() => {
  return scripts.value.filter(
    (s) =>
      (!fScen.value || s.scenario === fScen.value) &&
      (!fType.value || typeOf(s) === fType.value) &&
      (!fSrc.value || (s.source || "manual") === fSrc.value) &&
      hit(fVals.value.name, s.name) &&
      hit(fVals.value.id, s.id) &&
      hit(fVals.value.scenario, s.scenario) &&
      hit(fKw.value, s.name, s.id, s.scenario),
  );
});

function needLive(): boolean {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return false;
  }
  return true;
}

async function delScript(s: ScriptMeta): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除脚本 ${s.id}?（登记 + 行文件 + 重派生 cases.jsonl）`)) return;
  try {
    // RISK: 网络删除——脚本文件与派生 cases.jsonl 一并移除
    await F.deleteScript(s.id);
    toast(`已删除脚本 ${s.id}`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}

function targetedRun(s: ScriptMeta): void {
  if (!needLive()) return;
  runDrawer.value = { scenario: s.scenario, cases: (s.row_index || []).map((r) => r[0]) };
}
</script>

<template>
  <div class="wrap">
    <PageHead title="脚本库" crumb="1 脚本 = 1 jsonl 文件 · N 行 = 变体 · 保存时过 harness.Case 真实校验">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn" @click="needLive() && (importDrawer = true)">从数据集导入</button>
        <button class="btn primary" @click="needLive() && (showNew = true)">＋ 新建脚本</button></template>
    </PageHead>
    <CardPanel>
      <div class="toolbar">
        <select v-model="fScen" class="in" style="width: auto; min-width: 150px">
          <option value="">全部场景</option>
          <option v-for="sc in [...new Set(scripts.map((s) => s.scenario))]" :key="sc" :value="sc">{{ sc }}</option>
        </select>
        <select v-model="fType" class="in" style="width: auto">
          <option value="">全部类型</option>
          <option v-for="t in types" :key="t" :value="t">{{ t }}</option>
        </select>
        <select v-model="fSrc" class="in" style="width: auto">
          <option value="">全部来源</option>
          <option v-for="s in srcs" :key="s" :value="s">{{ s === "import" ? "数据集导入" : "手工创建" }}</option>
        </select>
        <FilterSearchBox v-model:kw="fKw" v-model:vals="fVals" :fields="FIELDS" kw-ph="按脚本名 / id / 场景过滤…" />
        <span class="gap"></span>
        <span class="pginfo">{{ live ? `真实后端 · 命中 ${filtered.length} 个脚本` : `mock 演示 · ${filtered.length} 个脚本` }}</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>脚本</th><th>场景</th><th>类型</th><th>行数</th><th>来源</th><th>最近更新</th>
            <th style="text-align: right">操作</th>
          </tr>
        </thead>
        <tbody>
 <EmptyState v-if="!filtered.length" colspan="7">{{ loading ? "加载中…" : "当前筛选无匹配脚本 —— 调整场景/类型/来源或关键词" }}</EmptyState>
          <tr v-for="s in filtered" :key="s.id">
            <td>
              <div class="tname"><b>{{ s.name || s.id }}</b><span class="sub">{{ s.id }}{{ s.external_ref ? ` · 外部 ${s.external_ref}` : "" }}</span></div>
            </td>
            <td class="mono dim">{{ s.scenario }}</td>
            <td><span class="tag">{{ typeOf(s) }}</span></td>
            <td class="num mono">{{ s.row_count ?? "—" }}</td>
            <td class="dim">{{ srcOf(s) }}</td>
            <td class="dim">{{ shortTime(s.updated_at) || "—" }}</td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt">
                <button class="btn sm primary" title="创建任务并按 tools.cases 精确定向该脚本" @click="targetedRun(s)">定向执行</button>
                <button class="btn sm" @click="needLive() && (scriptEdit = s.id)">编辑</button>
                <button class="btn sm danger" @click="delScript(s)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ filtered.length }} 个脚本（domain=functional）· 执行口径：任务选场景（全选/散选）或行内定向执行</div>
        </CardPanel>
  </div>

  <ScriptFormDrawer v-if="showNew" @close="showNew = false" @saved="load" />
  <ScriptFormDrawer v-if="scriptEdit" :edit-script-id="scriptEdit" @close="scriptEdit = null" @saved="load" />
  <ScriptImportDrawer v-if="importDrawer" :scenarios="scenarios" @close="importDrawer = false" @saved="load" />
  <TaskFormDrawer
    v-if="runDrawer"
    mode="new"
    :task="null"
    :prefill="{ scenario: runDrawer.scenario, cases: runDrawer.cases }"
    @close="runDrawer = null"
  />
</template>
