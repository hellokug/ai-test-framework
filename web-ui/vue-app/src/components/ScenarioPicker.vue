<script setup lang="ts">
/** 场景→用例两级选择器（移植 v1 renderFtPick 语义）：
 * 勾场景 = 选中其全部用例；展开可散选单条；搜索为 FilterSearchBox 共享模板（点击选
 * 场景/维度/说明/用例 条件）+ 勾选/移除命中；预设 chips 按维度重算（全量/冒烟/API/工具调用）。
 * 空壳场景（jsonl 形态 0 用例，引擎不可跑）
 * 恒不选中且禁勾（title 提示）；手写 test_*.py 场景（script 形态、caseMap 空）仍恒为选中（v1 同款）。
 * 选中集以 "场景.用例" 全 id 表达；对外 v-model:selection = { scenes, cases }——
 * scenes = 状态≠none 的场景（all+part），cases = part 场景内的裸用例 id（tools.cases 口径）。 */
import { computed, reactive, ref, watch } from "vue";
import type { Scenario } from "../types";
import FilterSearchBox from "./FilterSearchBox.vue";
import { hit } from "../utils/search";
import type { FilterField } from "../utils/search";
import { isEmptyShell } from "../utils/scenarios";
import EmptyState from "./EmptyState.vue";

export interface PickerSelection {
  scenes: string[];
  cases: string[];
}

const props = defineProps<{
  scenarios: Scenario[];
  caseMap: Record<string, [string, string?][]>;
  /** 初始选中集（"场景.用例" 全 id）；定向执行等场景用来圈选单一脚本行 */
  initialSel?: string[] | null;
}>();
const emit = defineEmits<{ select: [s: PickerSelection] }>();

type PresetKey = "full" | "smoke" | "api" | "agent" | "none";

const sel = reactive(new Set<string>());
const expanded = reactive(new Set<string>());
const kw = ref("");

function allCaseIds(sc: string): string[] {
  return (props.caseMap[sc] || []).map((x) => `${sc}.${x[0]}`);
}

function sceneState(sc: string): "all" | "part" | "none" {
  const ids = allCaseIds(sc);
  const n = ids.filter((id) => sel.has(id)).length;
  return n === 0 ? "none" : n === ids.length ? "all" : "part";
}

/** 空壳场景 = jsonl 形态且派生用例为 0（引擎不可跑）：恒不选中并禁勾；
 * 手写 test_*.py 场景（script 形态、caseMap 空）仍恒为 all（v1 同款，纳入全量跑）。 */
const shells = computed(() => new Set(props.scenarios.filter(isEmptyShell).map((s) => s.id)));

function effState(sc: string): "all" | "part" | "none" {
  if (shells.value.has(sc)) return "none";
  const ids = allCaseIds(sc);
  return ids.length === 0 ? "all" : sceneState(sc);
}

function resetSelToAll(): void {
  sel.clear();
  for (const s of props.scenarios) for (const id of allCaseIds(s.id)) sel.add(id);
}

/** 预设（对齐 v1 fapiRebuildFtPresets：live 场景按维度/顺序推导） */
const presets = computed(() => {
  const dimScenes = (k: string) =>
    props.scenarios
      .filter((s) => `${s.dimension || ""} ${s.display_name}`.toLowerCase().includes(k))
      .map((s) => s.id);
  const full = props.scenarios.filter((s) => !shells.value.has(s.id)).map((s) => s.id);
  return {
    full,
    smoke: full.slice(0, 4),
    api: dimScenes("api"),
    agent: [...new Set([...dimScenes("agent"), ...dimScenes("工具")])],
    none: [] as string[],
  };
});

function applyPreset(key: PresetKey): void {
  sel.clear();
  for (const sc of presets.value[key]) for (const id of allCaseIds(sc)) sel.add(id);
}

function presetOn(key: PresetKey): boolean {
  const ids = presets.value[key].flatMap((sc) => allCaseIds(sc));
  return ids.length === sel.size && ids.every((id) => sel.has(id));
}

const PRESET_DEFS: { key: PresetKey; label: string }[] = [
  { key: "full", label: "ft-full 全量" },
  { key: "smoke", label: "冒烟" },
  { key: "api", label: "API 契约" },
  { key: "agent", label: "工具调用" },
  { key: "none", label: "清空" },
];

const kwLower = computed(() => kw.value.trim().toLowerCase());
/** 搜索框筛选项：场景（id+名称）/ 维度 / 说明（场景说明+用例说明）/ 用例（全 id） */
const FIELDS: FilterField[] = [
  { key: "scene", label: "场景", ph: "场景 id / 名称包含…" },
  { key: "dim", label: "维度", ph: "维度包含，如 api" },
  { key: "desc", label: "说明", ph: "说明包含…" },
  { key: "case", label: "用例", ph: "用例 id 包含…" },
];
const vals = ref<Record<string, string>>({});

/** 场景级条件（token 之间全 AND）；说明字段横跨两级：场景说明或任一用例说明命中即过 */
function sceneCondHit(s: Scenario): boolean {
  const descs = (props.caseMap[s.id] || []).map((x) => x[1] || "");
  return (
    hit(vals.value.scene, s.id, s.display_name) &&
    hit(vals.value.dim, s.dimension) &&
    hit(vals.value.desc, s.description, ...descs)
  );
}
/** 用例级条件（与场景级条件取 AND：场景不达标时其用例也不可见） */
function caseCondHit(s: Scenario, x: [string, string?]): boolean {
  return hit(vals.value.case, `${s.id}.${x[0]}`) && hit(vals.value.desc, x[1], s.description);
}
/** 通用关键词：场景任一字段或任一用例行命中即整场景可见（原 kw 语义） */
function kwSceneHit(s: Scenario): boolean {
  return (
    hit(kw.value, s.id, s.display_name, s.description, s.dimension) ||
    (props.caseMap[s.id] || []).some((x) => hit(kw.value, `${s.id}.${x[0]}`, x[1]))
  );
}
function sceneHit(s: Scenario): boolean {
  return kwSceneHit(s) && sceneCondHit(s);
}
function caseHit(s: Scenario, x: [string, string?]): boolean {
  return hit(kw.value, `${s.id}.${x[0]}`, x[1]) && caseCondHit(s, x);
}

const visibleScenes = computed(() =>
  props.scenarios.filter((s) => sceneHit(s) || (props.caseMap[s.id] || []).some((x) => caseHit(s, x))),
);
/** 有关键词或任一条件 token 激活即视为搜索中（展开命中场景 + 计数） */
const searching = computed(() => !!kwLower.value || Object.values(vals.value).some(Boolean));
function isOpen(sc: string): boolean {
  return searching.value || expanded.has(sc);
}

function toggleScene(sc: string): void {
  if (shells.value.has(sc)) return; // 空壳场景禁勾（引擎不可跑）
  const ids = allCaseIds(sc);
  if (!ids.length) return; // 手写场景（script 形态）恒选中（v1 同款）
  if (effState(sc) === "all") ids.forEach((id) => sel.delete(id));
  else ids.forEach((id) => sel.add(id));
}
function toggleCase(cid: string): void {
  if (sel.has(cid)) sel.delete(cid);
  else sel.add(cid);
}
function toggleExpand(sc: string): void {
  if (expanded.has(sc)) expanded.delete(sc);
  else expanded.add(sc);
}
function selectFiltered(): void {
  for (const s of visibleScenes.value)
    for (const x of props.caseMap[s.id] || [])
      if (caseHit(s, x)) sel.add(`${s.id}.${x[0]}`);
}
function clearFiltered(): void {
  for (const s of visibleScenes.value)
    for (const x of props.caseMap[s.id] || [])
      if (caseHit(s, x)) sel.delete(`${s.id}.${x[0]}`);
}

/** 对外选择摘要 + 计数（对齐 v1 统计行：全选场景 / 散选用例 / 合计） */
const selection = computed<PickerSelection>(() => {
  const scenes = props.scenarios.filter((s) => effState(s.id) !== "none").map((s) => s.id);
  const partScenes = new Set(
    props.scenarios.filter((s) => effState(s.id) === "part").map((s) => s.id),
  );
  const cases = [...sel].filter((id) => partScenes.has(id.split(".")[0])).map((id) => id.split(".").slice(1).join("."));
  return { scenes, cases };
});
const fullCount = computed(() => props.scenarios.filter((s) => effState(s.id) === "all").length);
const partCount = computed(() => selection.value.cases.length);

watch(
  () => [props.scenarios, props.caseMap],
  () => {
    // 定向执行预填：只勾指定行；否则默认全选（v1 新用例默认全选语义）
    if (props.initialSel && props.initialSel.length) {
      sel.clear();
      for (const id of props.initialSel) sel.add(id);
    } else {
      resetSelToAll();
    }
  },
  { immediate: true, deep: false },
);
// 对外单向发射选中集；内容不变不重复发（曾因 modelValue 反向 watch 重置 sel
// 形成 emit→reset→emit 死循环，主线程被打满——新建抽屉一开页面就假死，IAB 实测踩）
let lastEmitted = "";
watch(
  selection,
  (s) => {
    const key = JSON.stringify(s);
    if (key === lastEmitted) return;
    lastEmitted = key;
    emit("select", s);
  },
  { immediate: true },
);
</script>

<template>
  <div class="picker">
    <div class="picker-bar">
      <span
        v-for="p in PRESET_DEFS"
        :key="p.key"
        class="chip"
        :class="{ on: presetOn(p.key) }"
        @click="applyPreset(p.key)"
      >
        {{ p.label }}
      </span>
    </div>
    <div class="picker-bar">
      <FilterSearchBox v-model:kw="kw" v-model:vals="vals" :fields="FIELDS" kw-ph="搜索场景 / 用例 id、说明…" />
      <button class="btn sm" type="button" @click="selectFiltered">勾选命中</button>
      <button class="btn sm" type="button" @click="clearFiltered">移除命中</button>
      <span v-if="searching" class="pginfo">命中 {{ visibleScenes.length }} 场景</span>
    </div>
    <div class="picklist">
      <template v-for="s in visibleScenes" :key="s.id">
        <div class="ds-row" :class="{ on: effState(s.id) !== 'none', part: effState(s.id) === 'part', dim: shells.has(s.id) }" @click="toggleScene(s.id)" :title="shells.has(s.id) ? '该场景还没录入用例（引擎不可跑）：先到评估场景页录入脚本' : undefined">
          <span class="caret" :class="{ open: isOpen(s.id) }" @click.stop="toggleExpand(s.id)">▶</span>
          <span class="cb" :class="effState(s.id)">{{ effState(s.id) === "part" ? "–" : "✓" }}</span>
          <span class="ds-name">
            {{ s.display_name }} <span class="mono faint">{{ s.id }}</span>
          </span>
          <span class="ds-meta">{{ s.description || "" }}</span>
          <span class="ds-tags">
            <span class="tag">{{ s.dimension || "未分类" }}</span>
            <span v-if="shells.has(s.id)" class="tag" style="color: var(--bad)">0 例·未录入</span>
            <span v-else class="tag">{{ (caseMap[s.id] || []).length || s.cases || 0 }} 例</span>
            <span v-if="effState(s.id) === 'part'" class="tag">已选 {{ allCaseIds(s.id).filter((id) => sel.has(id)).length }}/{{ (caseMap[s.id] || []).length }}</span>
          </span>
        </div>
        <div
          v-for="x in (caseMap[s.id] || []).filter((c) => caseHit(s, c))"
          :key="`${s.id}.${x[0]}`"
          v-show="isOpen(s.id)"
          class="ds-row sub"
          :class="{ on: sel.has(`${s.id}.${x[0]}`) }"
          @click="toggleCase(`${s.id}.${x[0]}`)"
        >
          <span class="cb" :class="{ on: sel.has(`${s.id}.${x[0]}`) }">✓</span>
          <span class="ds-name mono">{{ s.id }}.{{ x[0] }}</span>
          <span class="ds-meta">{{ x[1] || "" }}</span>
        </div>
      </template>
      <EmptyState v-if="!visibleScenes.length">无匹配场景 / 用例</EmptyState>
    </div>
    <div class="pginfo pickfoot">
      全选场景 <b>{{ fullCount }}</b> · 散选用例 <b>{{ partCount }}</b> 条 · 合计 <b>{{ sel.size }}</b> 例
      <span class="faint">（勾场景 = 选中其全部用例；散选自动作为 tools.cases 精确过滤参数）</span>
    </div>
  </div>
</template>
