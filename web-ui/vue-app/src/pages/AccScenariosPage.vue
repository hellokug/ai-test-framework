<script setup lang="ts">
/** 精度评估场景页（对齐 v1 accuracy2 scenarios 页）：场景卡网格 + 新建（共享
 * 维度标签库 GET /functional/dim-tags 跨域依赖）+ 删除（409→force）+
 * 「查看脚本」跳脚本库带筛选。 */
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import * as F from "../api/functional";
import { mockDimTags, mockScenarios } from "../data/mock";
import { setNavCount } from "../stores/counts";
import { toast } from "../stores/toast";
import type { Scenario } from "../types";
import ScenarioFormDrawer from "../components/ScenarioFormDrawer.vue";

const router = useRouter();
const scenarios = ref<Scenario[]>([]);
const dimTags = ref<string[]>([]);
const loading = ref(true);
const showNew = ref(false);

async function load(): Promise<void> {
  if (live.value) {
    const data = await A.listScenarios();
    scenarios.value = data.items;
    setNavCount("accuracy:scenarios", data.count);
  } else {
    const data = mockScenarios();
    scenarios.value = data.items;
    setNavCount("accuracy:scenarios", data.count);
  }
}

async function loadTags(): Promise<void> {
  try {
    if (live.value) {
      dimTags.value = (await F.listDimTags()).items.map((t) => t.name);
    } else {
      dimTags.value = mockDimTags().items.map((t) => t.name);
    }
  } catch {
    dimTags.value = [];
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
  await A.createScenario(body);
  if (body.dimension && !dimTags.value.includes(body.dimension)) {
    void F.createDimTag(body.dimension).catch(() => null);
    dimTags.value = [...dimTags.value, body.dimension];
  }
  toast(`场景 ${body.id} 已创建（目录即注册表），卡片「查看脚本」可开始沉淀脚本`);
  await load();
}

async function delScenario(s: Scenario): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除场景 ${s.id}？（整目录：脚本登记 + spec 文件；历史任务持快照不受影响）`)) return;
  try {
    // RISK: 网络删除——force 二次确认后级联删除场景全部脚本
    await A.deleteScenario(s.id);
  } catch (err) {
    const msg = (err as Error).message;
    if (!/仍有.*用例/.test(msg) || !confirm(`${msg}\n\n级联删除将连同全部脚本一并移除，不可恢复。确定？`)) {
      toast(`已取消删除 ${s.id}`, true);
      return;
    }
    try {
      await A.deleteScenario(s.id, true);
    } catch (err2) {
      toast(`删除失败：${(err2 as Error).message}`, true);
      return;
    }
  }
  toast(`已删除场景 ${s.id}`);
  await load();
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>评估场景</h1>
        <div class="crumb">精度场景 = 目录即注册表 · 每场景沉淀评测脚本（suite 配置）· 维度标签共享功能域</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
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
            <span class="tag">{{ s.cases ?? 0 }} 脚本</span>
          </div>
          <div class="ops">
            <button class="btn sm primary" @click="router.push({ path: '/accuracy/scripts', query: { scenario: s.id } })">查看脚本</button>
            <button class="btn sm" @click="delScenario(s)">删除</button>
          </div>
        </div>
      </div>
      <div class="footnote">共 {{ scenarios.length }} 个场景（domain=accuracy）</div>
    </section>
  </div>
  <ScenarioFormDrawer
    v-if="showNew"
    domain-label="精度域"
    :tags="dimTags"
    :create="createScenario"
    @close="showNew = false"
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
