<script setup lang="ts">
/** 从数据集导入脚本抽屉（对齐 v1 importScriptDrawer）：平台数据集 / 粘贴 jsonl
 * 二选一 → POST /functional/scripts/import；overwritten 提示整体重写语义。 */
import { ref } from "vue";
import * as F from "../api/functional";
import { toast } from "../stores/toast";
import type { Scenario } from "../types";

const props = defineProps<{ scenarios: Scenario[]; presetScenario?: string }>();
const emit = defineEmits<{ close: []; saved: [] }>();

const form = ref({
  name: "",
  scriptId: "",
  scenarioId: props.presetScenario || "",
  caseType: "基础",
  useDs: true,
  dataset: "",
  jsonl: "",
});
const busy = ref(false);

async function submit(): Promise<void> {
  const f = form.value;
  if (!f.scenarioId) {
    toast("请先选择目标评估场景", true);
    return;
  }
  if (!f.scriptId.trim()) {
    toast("请填写脚本 id（英文编号，= jsonl 文件名）", true);
    return;
  }
  if (!f.name.trim()) {
    toast("请填写脚本名称（中文名称）", true);
    return;
  }
  if (f.useDs ? !f.dataset : !f.jsonl.trim()) {
    toast(f.useDs ? "请选择平台数据集" : "请粘贴 jsonl 文本（每行一个 JSON 对象）", true);
    return;
  }
  busy.value = true;
  try {
    // RISK: 网络 POST 导入——目标场景目录下物化脚本文件；同名脚本被整体重写
    const row = await F.importScript({
      scenario_id: f.scenarioId,
      script_id: f.scriptId.trim(),
      name: f.name.trim(),
      case_type: f.caseType,
      ...(f.useDs ? { dataset: f.dataset } : { jsonl: f.jsonl }),
    });
    toast(
      row.overwritten
        ? `已覆盖脚本 ${row.id}（${row.row_count} 行，原内容整体重写）`
        : `已导入脚本 ${row.id}（${row.row_count} 行）`,
    );
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`导入失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div>
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row"><h2>从数据集导入脚本</h2><div class="op" @click="$emit('close')">✕</div></div>
        <div class="crumb">平台数据集 / 粘贴 jsonl 二选一 · 保存时逐行过 harness.Case 真实校验</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>归属与标识</b></div>
          <div class="p-row">
            <span class="p-label">目标场景<i class="req">*</i></span>
            <select v-model="form.scenarioId" class="in" style="max-width: 380px" :disabled="!!presetScenario">
              <option value="">请选择评估场景…</option>
              <option v-for="s in scenarios" :key="s.id" :value="s.id">{{ s.id }} · {{ s.display_name }}</option>
            </select>
          </div>
          <div class="p-row">
            <span class="p-label">脚本名称<i class="req">*</i></span>
            <input v-model="form.name" class="in" placeholder="脚本中文名称（测试意图）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">脚本 id<i class="req">*</i></span>
            <input v-model="form.scriptId" class="in mono" placeholder="英文编号（= jsonl 文件名，全平台唯一）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">类型标签</span>
            <select v-model="form.caseType" class="in" style="max-width: 200px">
              <option>基础</option><option>边界</option><option>异常</option><option>兼容</option><option>迁移</option>
            </select>
          </div>
        </div>
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">2</span><b>数据来源</b><small>二选一</small></div>
          <div class="chips-edit" style="margin-bottom: 10px">
            <span class="chip" :class="{ on: form.useDs }" style="cursor: pointer" @click="form.useDs = true">平台数据集</span>
            <span class="chip" :class="{ on: !form.useDs }" style="cursor: pointer" @click="form.useDs = false">粘贴 jsonl</span>
          </div>
          <div v-if="form.useDs" class="p-row">
            <span class="p-label">数据集<i class="req">*</i></span>
            <input v-model="form.dataset" class="in mono" placeholder="平台数据集名（如 my_cases；P4 数据集目录页可点选）" style="max-width: 380px" />
          </div>
          <div v-else class="p-row">
            <span class="p-label">jsonl 文本<i class="req">*</i></span>
            <textarea v-model="form.jsonl" class="in" rows="10" spellcheck="false" placeholder='{"id": "case_1", "desc": "…", "messages": […], "expect": {…}}' />
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">导入（真实校验）</button>
      </div>
    </aside>
  </div>
</template>
