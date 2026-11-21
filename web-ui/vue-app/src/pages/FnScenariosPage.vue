<script setup lang="ts">
/** 评估场景页（对齐 v1 functional2 scenarios 页 + api32 wireScenarios）：
 * 场景卡网格（维度标签/用例数/覆盖/形态）、新建抽屉（共享维度标签库）、
 * 删除（有脚本 409 → force 级联二次确认）、场景内脚本管理抽屉。 */
import { onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockDimTags, mockScenarios } from "../data/mock";
import { setNavCount } from "../stores/counts";
import { toast } from "../stores/toast";
import type { Scenario, ScriptMeta } from "../types";
import ScenarioFormDrawer from "../components/ScenarioFormDrawer.vue";
import ScriptFormDrawer from "../components/ScriptFormDrawer.vue";
import ScriptImportDrawer from "../components/ScriptImportDrawer.vue";
import TaskFormDrawer from "../components/TaskFormDrawer.vue";

const scenarios = ref<Scenario[]>([]);
const dimTags = ref<string[]>([]);
const loading = ref(true);

const showNew = ref(false);
const scriptDrawer = ref<{ presetScenario: string } | null>(null);
const scriptEdit = ref<string | null>(null);
const importDrawer = ref<{ presetScenario: string } | null>(null);
const taskDrawer = ref<{} | null>(null);
const mgr = ref<{ scenario: string; scripts: ScriptMeta[] } | null>(null);

async function load(): Promise<void> {
  if (live.value) {
    const data = await F.listScenarios();
    scenarios.value = data.items;
    setNavCount("functional:scenarios", data.count);
  } else {
    const data = mockScenarios();
    scenarios.value = data.items;
    setNavCount("functional:scenarios", data.count);
  }
}

async function loadTags(): Promise<void> {
  if (live.value) {
    try {
      dimTags.value = (await F.listDimTags()).items.map((t) => t.name);
    } catch {
      dimTags.value = mockDimTags().items.map((t) => t.name);
    }
  } else {
    dimTags.value = mockDimTags().items.map((t) => t.name);
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await Promise.all([load(), loadTags()]);
  } catch (err) {
    toast(`场景清单加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

function needLive(): boolean {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return false;
  }
  return true;
}

async function createScenario(body: { id: string; display_name: string; dimension: string; description: string }): Promise<void> {
  if (!needLive()) throw new Error("mock 模式不可创建");
  // RISK: 网络 POST——磁盘建场景目录（目录即注册表），重名 409
  await F.createScenario(body);
  if (body.dimension && !dimTags.value.includes(body.dimension)) {
    // 自定义标签顺手登记进共享标签库（fail-soft，不阻断场景创建）
    void F.createDimTag(body.dimension).catch(() => null);
    dimTags.value = [...dimTags.value, body.dimension];
  }
  toast(`场景 ${body.id} 已创建（目录即注册表），卡片「＋ 脚本」可开始沉淀用例`);
  await load();
}

async function delScenario(s: Scenario): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除场景 ${s.id}？（整目录：脚本登记+行文件+派生 cases.jsonl；历史任务与版本归档持快照不受影响）`)) return;
  try {
    // RISK: 网络删除场景目录——force 二次确认后级联删除全部脚本与用例，不可恢复
    await F.deleteScenario(s.id);
  } catch (err) {
    const msg = (err as Error).message;
    // 409 = 场景下仍有脚本/用例：二次确认后级联删除（force）
    if (!/仍有.*用例/.test(msg) || !confirm(`${msg}\n\n级联删除将连同全部脚本与用例一并移除，不可恢复。确定？`)) {
      toast(`已取消删除 ${s.id}`, true);
      return;
    }
    try {
      await F.deleteScenario(s.id, true);
    } catch (err2) {
      toast(`删除失败：${(err2 as Error).message}`, true);
      return;
    }
  }
  toast(`已删除场景 ${s.id}`);
  await load();
}

async function openMgr(scenarioId: string): Promise<void> {
  if (!needLive()) return;
  try {
    const data = await F.listScripts(scenarioId);
    mgr.value = { scenario: scenarioId, scripts: data.items };
  } catch (err) {
    toast(`脚本清单加载失败：${(err as Error).message}`, true);
  }
}

async function mgrDel(s: ScriptMeta): Promise<void> {
  if (!confirm(`删除脚本 ${s.id}?（登记 + 行文件 + 重派生 cases.jsonl）`)) return;
  try {
    // RISK: 网络删除——脚本文件与派生产物一并移除
    await F.deleteScript(s.id);
    toast(`已删除脚本 ${s.id}`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await openMgr(mgr.value!.scenario);
  await load();
}

function coverOf(s: Scenario): string {
  return (
    Object.entries(s.coverage || {})
      .map(([k, v]) => `${k} ${v}`)
      .join(" · ") || "—"
  );
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>评估场景</h1>
        <div class="crumb">场景 = 目录即注册表 · 每场景沉淀脚本（数据行）· 维度标签进质量大屏</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn" @click="importDrawer = { presetScenario: '' }">从数据集导入</button>
        <button class="btn primary" @click="showNew = true">＋ 新建评估场景</button>
      </div>
    </header>
    <section class="card">
      <div class="scene-grid">
        <div v-if="!scenarios.length" class="empty" style="grid-column: 1 / -1">
          {{ loading ? "加载中…" : "后端暂无场景 —— 点右上「＋ 新建评估场景」创建" }}
        </div>
        <div v-for="s in scenarios" :key="s.id" class="scene-card">
          <b>{{ s.display_name }}</b>
          <div class="rid mono">{{ s.id }}</div>
          <p>{{ s.description || "（无说明）" }}</p>
          <div class="meta">
            <span class="tag">{{ s.dimension || "未分类" }}</span>
            <span class="tag">{{ s.cases ?? 0 }} 例</span>
            <span class="tag">{{ coverOf(s) }}</span>
            <span v-if="s.levels && Object.keys(s.levels).length" class="tag">{{ Object.entries(s.levels).map(([k, v]) => `${k} ${v}`).join(" · ") }}</span>
            <span class="tag ac">{{ s.forms === "script" ? "复杂脚本 test_*.py" : "低代码数据行" }}</span>
          </div>
          <div class="ops">
            <button class="btn sm primary" @click="openMgr(s.id)">管理脚本</button>
            <button class="btn sm" @click="scriptDrawer = { presetScenario: s.id }">＋ 脚本</button>
            <button class="btn sm" @click="delScenario(s)">删除</button>
            <button class="btn sm" @click="needLive() && (taskDrawer = {})">过滤跑 →</button>
          </div>
        </div>
      </div>
      <div class="footnote">共 {{ scenarios.length }} 个场景（domain=functional）</div>
    </section>
  </div>

  <ScenarioFormDrawer
    v-if="showNew"
    domain-label="功能域"
    :tags="dimTags"
    :create="createScenario"
    @close="showNew = false"
    @saved="load"
  />
  <ScriptFormDrawer
    v-if="scriptDrawer"
    :preset-scenario="scriptDrawer.presetScenario"
    @close="scriptDrawer = null"
    @saved="load"
  />
  <ScriptImportDrawer
    v-if="importDrawer"
    :scenarios="scenarios"
    :preset-scenario="importDrawer.presetScenario || undefined"
    @close="importDrawer = null"
    @saved="load"
  />
  <TaskFormDrawer v-if="taskDrawer" mode="new" :task="null" @close="taskDrawer = null" />

  <div v-if="mgr">
    <div class="scrim" @click="mgr = null"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row"><h2>脚本管理 · {{ mgr.scenario }}</h2><div class="op" @click="mgr = null">✕</div></div>
        <div class="crumb">场景内全部脚本 · 编辑 / 删除 · 删除后重派生 cases.jsonl</div>
      </div>
      <div class="d-body">
        <table class="mini">
          <thead>
            <tr><th>脚本</th><th>行数</th><th>来源</th><th style="text-align: right">操作</th></tr>
          </thead>
          <tbody>
            <tr v-if="!mgr.scripts.length">
              <td colspan="4" class="empty">场景内暂无脚本 —— 「＋ 脚本」或「从数据集导入」</td>
            </tr>
            <tr v-for="s in mgr.scripts" :key="s.id">
              <td><b>{{ s.name }}</b> <div class="rid mono">{{ s.id }}</div></td>
              <td class="num mono">{{ s.row_count ?? "—" }}</td>
              <td class="dim">{{ s.source === "import" ? "数据集导入" : "手工创建" }}</td>
              <td style="text-align: right; white-space: nowrap">
                <button class="btn sm" @click="scriptEdit = s.id; mgr = null">编辑</button>
                <button class="btn sm" @click="mgrDel(s)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="d-foot">
        <button class="btn" @click="mgr = null">关闭</button>
        <button class="btn primary" @click="scriptDrawer = { presetScenario: mgr.scenario }; mgr = null">＋ 从 0 新建脚本</button>
      </div>
    </aside>
  </div>
  <ScriptFormDrawer
    v-if="scriptEdit"
    :edit-script-id="scriptEdit"
    @close="scriptEdit = null"
    @saved="load"
  />
</template>

<style scoped>
/* 场景页可读性（2026-11-21 owner 反馈：描述区文字小到看不清）：scoped 提字号，不改排布不改字体家族。
   base.css 在并行会话认领中（筛选栏重构），全局 .tag/.crumb/.footnote 的字号调整收敛在两域场景页。 */
.phead .crumb { font-size: 13px; }
.scene-card > b { font-size: 14.5px; }
.scene-card .rid { font-size: 11.5px; }
.scene-card p { font-size: 13px; line-height: 1.55; }
.scene-card .meta { gap: 6px; }
.scene-card .meta .tag { font-size: 11.5px; padding: 2px 6px; }
.footnote { font-size: 11.5px; }
</style>
