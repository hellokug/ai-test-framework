<script setup lang="ts">
/** 判官校准抽屉（对齐 v1 accCalDrawer + accCalCollect）：校准数据集（/datasets?type=accuracy）
 * + 抽样条数 + 判官（预制/自定义端点）+ rubric 资产选择与预览 → POST /accuracy/tasks
 * （engine=judge_calibration）+ run。edit 态原 spec 打底、未识别键保留。 */
import { computed, onMounted, reactive, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import { mockRubrics } from "../data/mock";
import { toast } from "../stores/toast";
import type { ModelSource, Rubric, Task, TaskSpec } from "../types";

const props = defineProps<{
  /** 编辑/复制态：原任务（spec.engine=judge_calibration）；null = 新建 */
  task?: Task | null;
  mode?: "new" | "edit" | "copy";
}>();
const emit = defineEmits<{ close: []; saved: [] }>();

const datasets = ref<{ name: string; notes?: string }[]>([]);
const rubrics = ref<Rubric[]>([]);
const modelSources = ref<ModelSource[]>([]);
const busy = ref(false);

const form = reactive({
  name: "",
  dataset: "",
  limit: "",
  judgeKey: "",
  judgeUrl: "",
  judgeModel: "",
  rubricId: "",
});

const isEdit = computed(() => props.mode === "edit" || props.mode === "copy");
const selRubric = computed(() => rubrics.value.find((r) => r.id === form.rubricId) || null);

onMounted(async () => {
  await ensureLive();
  if (live.value) {
    const [ds, rb, ms] = await Promise.all([
      A.listAccuracyDatasets().catch(() => ({ count: 0, items: [] as { name: string; notes?: string }[] })),
      A.listRubrics().catch(() => ({ count: 0, items: [] as Rubric[] })),
      import("../api/functional").then((F) => F.loadModelSources()).catch(() => [] as ModelSource[]),
    ]);
    datasets.value = ds.items;
    rubrics.value = rb.items;
    modelSources.value = ms;
  } else {
    datasets.value = [{ name: "judge_calib_100", notes: "人工标注 100 行（mock）" }];
    rubrics.value = mockRubrics().items;
    modelSources.value = [
      { key: "common:deepseek-chat", label: "deepseek-chat（预制）", target: { profile: "deepseek-chat" } },
    ];
  }
  if (props.task) {
    const spec = props.task.spec || {};
    form.name = props.mode === "copy" ? `${props.task.name || "校准"} · 副本` : props.task.name || "";
    form.dataset = String(spec.dataset || "");
    form.limit = spec.limit !== undefined ? String(spec.limit) : "";
    const judge = spec.judge || {};
    if (judge.profile) {
      form.judgeKey = `profile:${judge.profile}`;
    } else if (judge.base_url) {
      form.judgeKey = "__custom__";
      form.judgeUrl = judge.base_url || "";
      form.judgeModel = judge.model || "";
    }
    const rb = rubrics.value.find((r) => r.content === spec.rubric_text);
    form.rubricId = rb?.id || String(spec.rubric_id || "");
  }
});

function collect(): { spec: TaskSpec; name: string } {
  if (!form.dataset) throw new Error("请选择校准数据集（accuracy 类型，行含 human_score 人工标注列）");
  let judge: Record<string, unknown>;
  if (form.judgeKey === "__custom__") {
    if (!form.judgeUrl.trim() || !form.judgeModel.trim()) {
      throw new Error("自定义判官需填 访问 url 与 模型名");
    }
    judge = { base_url: form.judgeUrl.trim(), model: form.judgeModel.trim() };
  } else if (form.judgeKey.startsWith("profile:")) {
    judge = { profile: form.judgeKey.slice("profile:".length) };
  } else {
    throw new Error("请选择判官（预制或自定义端点）");
  }
  const rub = selRubric.value;
  if (!rub) throw new Error("请选择评分标准（rubric 资产）——校准对象 = 判官 + 这版标准");
  const spec: TaskSpec = {
    ...(isEdit.value ? JSON.parse(JSON.stringify(props.task?.spec || {})) : {}),
    module: "accuracy",
    engine: "judge_calibration",
    task_type: "judge_calibration",
    dataset: form.dataset,
    judge,
    rubric_id: rub.id,
    rubric_text: rub.content,
  };
  if (form.limit.trim()) {
    const n = Number(form.limit.trim());
    if (!Number.isInteger(n) || n < 1) throw new Error("抽样条数须为正整数");
    spec.limit = n;
  } else {
    delete spec.limit;
  }
  if (!form.name.trim()) {
    // 自动名带分时刻后缀：任务名同域唯一，校准重复发起不撞名
    const ts = new Date();
    const p2 = (v: number) => String(v).padStart(2, "0");
    const stamp = `${p2(ts.getMonth() + 1)}${p2(ts.getDate())}-${p2(ts.getHours())}${p2(ts.getMinutes())}`;
    return { spec, name: `判官校准·${rub.name}·${form.dataset}·${stamp}` };
  }
  return { spec, name: form.name.trim() };
}

async function submit(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    const { spec, name } = collect();
    busy.value = true;
    if (isEdit.value && props.task) {
      if (props.mode === "copy") {
        // RISK: 网络 duplicate + PATCH——副本真建后才写表单改动
        const nt = await A.duplicateTask(props.task.id);
        await A.patchTask(nt.id, { name, spec });
        await A.runTask(nt.id);
        toast(`校准副本已发起：${nt.id.slice(0, 8)}`);
      } else {
        await A.patchTask(props.task.id, { name, spec });
        await A.runTask(props.task.id);
        toast(`校准配置已保存并重跑：${props.task.id.slice(0, 8)}`);
      }
    } else {
      // RISK: 网络 POST + run——逐行调用判官产生真实模型调用费用
      const task = await A.createTask({ name, spec });
      await A.runTask(task.id);
      toast(`校准任务已发起：${task.id.slice(0, 8)}（运行中，详情页看校准卡）`);
    }
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`发起失败：${(err as Error).message}`, true);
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
        <div class="row">
          <h2>{{ isEdit ? (mode === "copy" ? "复制校准任务（草稿）" : "编辑判官校准") : "判官校准" }}</h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">校准对象 = 判官 + 这版 rubric · κ ≥0.6 才建议出正式精度报告</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>校准配置</b></div>
          <div class="p-row">
            <span class="p-label">校准数据集<i class="req">*</i></span>
            <select v-model="form.dataset" class="in" style="max-width: 380px">
              <option value="">— 选择校准数据集 —</option>
              <option v-for="d in datasets" :key="d.name" :value="d.name">
                {{ d.name }}{{ d.notes ? ` · ${String(d.notes).slice(0, 40)}` : "" }}
              </option>
            </select>
          </div>
          <div class="p-row">
            <span class="p-label">抽样条数</span>
            <input v-model="form.limit" class="in" placeholder="留空 = 全量" style="max-width: 200px" />
          </div>
          <div class="p-row">
            <span class="p-label">判官<i class="req">*</i></span>
            <select v-model="form.judgeKey" class="in" style="max-width: 380px">
              <option value="">— 选择判官 —</option>
              <option v-for="m in modelSources" :key="`profile:${m.target.profile || m.key}`" :value="`profile:${m.target.profile || ''}`">
                {{ m.label }}
              </option>
              <option value="__custom__">自定义（手填端点）</option>
            </select>
          </div>
          <div v-if="form.judgeKey === '__custom__'" class="subpane">
            <div class="p-row">
              <span class="p-label">访问 url</span>
              <input v-model="form.judgeUrl" class="in" placeholder="如 http://10.1.2.3:8000/v1" style="max-width: 380px" />
            </div>
            <div class="p-row">
              <span class="p-label">模型名</span>
              <input v-model="form.judgeModel" class="in" placeholder="请求体 model 字段" style="max-width: 300px" />
            </div>
          </div>
          <div class="p-row">
            <span class="p-label">评分标准<i class="req">*</i></span>
            <select v-model="form.rubricId" class="in" style="max-width: 380px">
              <option value="">— 选择评分标准 —</option>
              <option v-for="r in rubrics" :key="r.id" :value="r.id">{{ r.name }} · {{ r.fingerprint }}</option>
            </select>
          </div>
          <div v-if="selRubric" class="p-row">
            <span class="p-label">rubric 预览</span>
            <pre class="dump" style="max-height: 180px; overflow: auto; flex: 1">{{ selRubric.content }}</pre>
          </div>
          <div class="p-row">
            <span class="p-label">任务名称</span>
            <input v-model="form.name" class="in" placeholder="留空自动生成（判官校准·rubric·数据集·时刻）" style="max-width: 380px" />
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">创建并执行</button>
      </div>
    </aside>
  </div>
</template>
