<script setup lang="ts">
/** Rubric 管理页（对齐 v1 common2 rubrics 页）：资产表（打分语义/指纹/预览）+
 * 新建/编辑抽屉 + 删除。录入一次按 id 引用，任务整文落 spec（快照自包含）。 */
import { onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import { mockRubrics } from "../data/mock";
import { toast } from "../stores/toast";
import type { Rubric } from "../types";
import { shortTime } from "../utils/format";

const rubrics = ref<Rubric[]>([]);
const loading = ref(true);
const drawer = ref<{ edit: Rubric | null } | null>(null);
const form = ref({ name: "", content: "", scoreType: "" });
const busy = ref(false);

async function load(): Promise<void> {
  if (live.value) {
    rubrics.value = (await A.listRubrics()).items;
  } else {
    rubrics.value = mockRubrics().items;
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`rubric 清单加载失败：${(err as Error).message}`, true);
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

function openDrawer(edit: Rubric | null): void {
  form.value = { name: edit?.name || "", content: edit?.content || "", scoreType: edit?.score_type || "" };
  drawer.value = { edit };
}

async function submit(): Promise<void> {
  const f = form.value;
  if (!f.name.trim() || !f.content.trim()) {
    toast("名称与评分标准文本均必填", true);
    return;
  }
  busy.value = true;
  try {
    // RISK: 网络 POST/PATCH——写共享 rubric 资产仓（指纹随内容现算，改一字旧任务校准结论即失效）
    if (drawer.value?.edit) {
      await A.patchRubric(drawer.value.edit.id, { name: f.name.trim(), content: f.content.trim(), score_type: f.scoreType.trim() });
      toast(`已更新「${f.name.trim()}」`);
    } else {
      const item = await A.createRubric({ name: f.name.trim(), content: f.content.trim(), score_type: f.scoreType.trim() });
      toast(`已沉淀「${item.name}」（指纹 ${item.fingerprint}），校准抽屉可直接选用`);
    }
    drawer.value = null;
    await load();
  } catch (err) {
    toast(`保存失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}

async function del(r: Rubric): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除 rubric「${r.name}」？已落任务 spec 的快照不受影响`)) return;
  try {
    // RISK: 网络删除——资产仓条目移除
    await A.deleteRubric(r.id);
    toast(`已删除「${r.name}」`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>Rubric 管理</h1>
        <div class="crumb">判官评分标准资产仓 · 录入一次按 id 引用 · 改一字旧任务校准结论即失效（指纹随内容现算）</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn primary" @click="needLive() && openDrawer(null)">＋ 新建评分标准</button>
      </div>
    </header>
    <section class="card">
      <table>
        <thead>
          <tr><th>名称</th><th>打分语义</th><th>指纹</th><th>更新时间</th><th>内容预览</th><th style="text-align: right">操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="!rubrics.length"><td colspan="6" class="empty">{{ loading ? "加载中…" : "暂无评分标准 —— 新建评测抽屉「沉淀为 rubric 资产」或此处直接创建" }}</td></tr>
          <tr v-for="r in rubrics" :key="r.id">
            <td><b>{{ r.name }}</b><div class="tname"><span class="sub mono">{{ r.id }}</span></div></td>
            <td><span class="tag">{{ r.score_type || "—" }}</span></td>
            <td class="mono dim">{{ r.fingerprint || "—" }}</td>
            <td class="dim">{{ shortTime(r.updated_at) || "—" }}</td>
            <td class="dim" style="max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap" :title="r.content">{{ r.content.slice(0, 60) }}…</td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt">
                <button class="btn sm" @click="openDrawer(r)">编辑</button>
                <button class="btn sm danger" @click="del(r)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ rubrics.length }} 条 · 占位符约定 {question}/{pred}/{gold}</div>
    </section>
  </div>

  <div v-if="drawer">
    <div class="scrim" @click="drawer = null"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row"><h2>{{ drawer.edit ? `编辑 · ${drawer.edit.name}` : "新建评分标准" }}</h2><div class="op" @click="drawer = null">✕</div></div>
        <div class="crumb">判官用户提示词 · 含 {question}/{pred}/{gold} 占位符</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="p-row">
            <span class="p-label">名称<i class="req">*</i></span>
            <input v-model="form.name" class="in" placeholder="唯一，如「严格二分制-客服域」" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">打分语义</span>
            <input v-model="form.scoreType" class="in" placeholder="binary / graded-5…（仅展示用）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">评分标准<i class="req">*</i></span>
            <textarea v-model="form.content" class="in" rows="12" spellcheck="false" placeholder="你是判官。对照标准答案对预测逐条评分：&#10;{question}&#10;预测：{pred}&#10;标准：{gold}&#10;只输出 0 或 1。" />
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="drawer = null">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">{{ drawer.edit ? "保存修改" : "创建" }}</button>
      </div>
    </aside>
  </div>
</template>
