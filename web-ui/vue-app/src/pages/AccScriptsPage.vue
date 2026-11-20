<script setup lang="ts">
/** 精度脚本库页（对齐 v1 accuracy2 scripts 页）：清单瘦身表（数据集 + 条数）+
 * 场景筛选 + 发起评测（spec 整体复用）/查看 spec/删除 + 保存脚本抽屉
 * （scenario + id + name + spec JSON，POST 经 resolve_suite 真实校验）。 */
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import { mockAccScripts, mockScenarios } from "../data/mock";
import { setNavCount } from "../stores/counts";
import { toast } from "../stores/toast";
import type { AccScriptDetail, AccScriptMeta, Scenario, TaskSpec } from "../types";
import { shortTime } from "../utils/format";
import AccFormDrawer from "../components/AccFormDrawer.vue";

const route = useRoute();
const scripts = ref<AccScriptMeta[]>([]);
const scenarios = ref<Scenario[]>([]);
const loading = ref(true);
const fScen = ref(String(route.query.scenario || ""));

const runDrawer = ref<string | null>(null);
const viewScript = ref<AccScriptDetail | null>(null);
const saveOpen = ref(false);
const saveForm = ref({ scenario: "", id: "", name: "", specJson: "" });
const busy = ref(false);

async function load(): Promise<void> {
  if (live.value) {
    const [ss, sc] = await Promise.all([
      A.listScripts().catch(() => ({ count: 0, items: [] as AccScriptMeta[] })),
      A.listScenarios().catch(() => ({ count: 0, items: [] as Scenario[] })),
    ]);
    scripts.value = ss.items;
    scenarios.value = sc.items;
    setNavCount("accuracy:scripts", ss.count);
  } else {
    scripts.value = mockAccScripts().items;
    scenarios.value = mockScenarios().items;
    setNavCount("accuracy:scripts", scripts.value.length);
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

const filtered = computed(() => scripts.value.filter((s) => !fScen.value || s.scenario === fScen.value));

function needLive(): boolean {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return false;
  }
  return true;
}

async function view(s: AccScriptMeta): Promise<void> {
  if (!needLive()) return;
  try {
    viewScript.value = await A.getScript(s.id);
  } catch (err) {
    toast(`脚本详情加载失败：${(err as Error).message}`, true);
  }
}

async function delScript(s: AccScriptMeta): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除脚本 ${s.id}？（场景目录下 spec 文件一并移除）`)) return;
  try {
    // RISK: 网络删除——脚本 spec 文件移除，不可恢复
    await A.deleteScript(s.id);
    toast(`已删除脚本 ${s.id}`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}

async function saveScript(): Promise<void> {
  if (!needLive()) return;
  const f = saveForm.value;
  if (!f.scenario) {
    toast("请先选择归属场景（脚本须归属场景）", true);
    return;
  }
  if (!/^[a-z][a-z0-9_-]{1,63}$/.test(f.id.trim())) {
    toast("脚本 id 不合法：小写字母开头，字母/数字/-/_，2-64 位", true);
    return;
  }
  let spec: TaskSpec;
  try {
    spec = JSON.parse(f.specJson);
  } catch (e) {
    toast(`spec 不是合法 JSON：${(e as Error).message}`, true);
    return;
  }
  busy.value = true;
  try {
    // RISK: 网络 POST——spec 经 resolve_suite 真实校验后落资产文件
    await A.createScript({ scenario_id: f.scenario, id: f.id.trim(), name: f.name.trim() || f.id.trim(), description: "", spec });
    toast(`已保存脚本 ${f.id.trim()} → 场景 ${f.scenario}`);
    saveOpen.value = false;
    saveForm.value = { scenario: "", id: "", name: "", specJson: "" };
    await load();
  } catch (err) {
    toast(`保存失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>脚本库</h1>
        <div class="crumb">精度脚本 = suite 配置沉淀（spec 整体复用；运行参数不沉淀）· 保存经 resolve_suite 真实校验</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn primary" @click="needLive() && (saveOpen = true)">＋ 保存脚本</button>
      </div>
    </header>
    <section class="card">
      <div class="toolbar">
        <select v-model="fScen" class="in" style="width: auto; min-width: 170px">
          <option value="">全部场景</option>
          <option v-for="sc in scenarios" :key="sc.id" :value="sc.id">{{ sc.id }} · {{ sc.display_name }}</option>
        </select>
        <span class="gap"></span>
        <span class="pginfo">{{ live ? `真实后端 · ${filtered.length} 个脚本` : `mock 演示 · ${filtered.length} 个脚本` }}</span>
      </div>
      <table>
        <thead>
          <tr><th>脚本</th><th>场景</th><th>数据集</th><th>条数</th><th>最近更新</th><th style="text-align: right">操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="!filtered.length">
            <td colspan="6" class="empty">{{ loading ? "加载中…" : "暂无脚本 —— 新建评测六卡「保存为脚本」或右上「＋ 保存脚本」沉淀" }}</td>
          </tr>
          <tr v-for="s in filtered" :key="s.id">
            <td>
              <div class="tname"><b>{{ s.name || s.id }}</b><span class="sub">{{ s.id }}</span></div>
            </td>
            <td class="dim">{{ s.scenario_name || s.scenario }}</td>
            <td class="mono dim">{{ (s.datasets || []).join(" / ") || "—" }}</td>
            <td class="num mono">{{ s.sample_count ?? "—" }}</td>
            <td class="dim">{{ shortTime(s.updated_at) || "—" }}</td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt">
                <button class="btn sm primary" title="spec 整体复用发起评测" @click="needLive() && (runDrawer = s.id)">发起评测</button>
                <button class="btn sm" @click="view(s)">查看</button>
                <button class="btn sm danger" @click="delScript(s)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ filtered.length }} 个脚本（domain=accuracy）</div>
    </section>
  </div>

  <AccFormDrawer v-if="runDrawer" mode="new" :task="null" :preset-script-id="runDrawer" @close="runDrawer = null" />

  <div v-if="viewScript">
    <div class="scrim" @click="viewScript = null"></div>
    <aside class="drawer drawer-lg">
      <div class="d-head">
        <div class="row"><h2>脚本 · {{ viewScript.name || viewScript.id }}</h2><div class="op" @click="viewScript = null">✕</div></div>
        <div class="crumb">{{ viewScript.id }} · 场景 {{ viewScript.scenario }} · spec = suite raw</div>
      </div>
      <div class="d-body">
        <div class="d-sec">
          <h3>spec（JSON）</h3>
          <pre class="dump" style="max-height: 60vh; overflow: auto">{{ JSON.stringify(viewScript.spec ?? {}, null, 2) }}</pre>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" @click="viewScript = null">关闭</button>
        <button
          class="btn primary"
          @click="runDrawer = viewScript!.id; viewScript = null"
        >发起评测 →</button>
      </div>
    </aside>
  </div>

  <div v-if="saveOpen">
    <div class="scrim" @click="saveOpen = false"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row"><h2>保存脚本</h2><div class="op" @click="saveOpen = false">✕</div></div>
        <div class="crumb">suite 配置沉淀为资产 · 场景必选 · spec 经 resolve_suite 真实校验</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="p-row">
            <span class="p-label">归属场景<i class="req">*</i></span>
            <select v-model="saveForm.scenario" class="in" style="max-width: 380px">
              <option value="">请选择场景…</option>
              <option v-for="sc in scenarios" :key="sc.id" :value="sc.id">{{ sc.id }} · {{ sc.display_name }}</option>
            </select>
          </div>
          <div class="p-row">
            <span class="p-label">脚本 id<i class="req">*</i></span>
            <input v-model="saveForm.id" class="in mono" placeholder="小写字母开头，字母/数字/-/_（全平台唯一）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">脚本名称</span>
            <input v-model="saveForm.name" class="in" placeholder="中文名称（缺省 = id）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">spec JSON<i class="req">*</i></span>
            <textarea v-model="saveForm.specJson" class="in" rows="12" spellcheck="false" placeholder='{"module":"accuracy","engine":"evalscope","target":{...},"tools":{"datasets":["ceval"],"limit_per_subset":5}}' />
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="saveOpen = false">取消</button>
        <button class="btn primary" :disabled="busy" @click="saveScript">保存（真实校验）</button>
      </div>
    </aside>
  </div>
</template>
