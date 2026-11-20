<script setup lang="ts">
/** 精度评测创建/编辑/复制抽屉（对齐 v1 newRunModal + accTaskEditDrawer + aapiCollectCustomSpec）：
 * 双态=「从脚本发起」（脚本 spec 整体复用 + 名/模型/版本覆盖）｜「自定义六卡」——
 * ①基础（名/目标模型/Judge+rubric 资产沉淀/被测版本就地建）②数据集（ds-picker+
 * 每子集抽样+seed；总抽样=预留）③压力（并发/时长/resume）④扩展参数（generation_
 * config 常用键+thinking→reasoning_effort+高级 JSON dataset_args）⑤指标阈值（auto/
 * 自定义 ≥ 行）⑥执行方式（立即/定时/仅创建）。spec 键位严格对照 TOOL-SUITE-PARAMS.md；
 * edit/copy 态原 spec 打底、表单覆盖、未识别键保留。 */
import { computed, onMounted, reactive, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as A from "../api/accuracy";
import * as F from "../api/functional";
import { mockAccScripts, mockBenchmarks, mockRubrics } from "../data/mock";
import { toast } from "../stores/toast";
import type {
  AccScriptMeta,
  BenchmarkEntry,
  ModelSource,
  Rubric,
  SecretEntry,
  Task,
  TaskSpec,
  TargetSpec,
} from "../types";
import DsPicker from "./DsPicker.vue";

const props = defineProps<{
  mode: "new" | "edit" | "copy";
  task?: Task | null;
  /** 从脚本发起：预选脚本 id（new 态直接进脚本页签） */
  presetScriptId?: string | null;
}>();
const emit = defineEmits<{ close: []; saved: [] }>();

const ACC_ID_RE = /^[a-z][a-z0-9_-]{1,63}$/;
const LIMIT_CHIPS = ["全量", "5", "10", "20"];

const busy = ref(false);
const srcTab = ref<"script" | "custom">(props.presetScriptId ? "script" : "custom");
const scripts = ref<AccScriptMeta[]>([]);
const benchmarks = ref<BenchmarkEntry[]>([]);
const benchmarksError = ref("");
const modelSources = ref<ModelSource[]>([]);
const secrets = ref<SecretEntry[]>([]);
const versions = ref<string[]>([]);
const rubrics = ref<Rubric[]>([]);
const scriptDocs = ref<Record<string, TaskSpec>>({});

const form = reactive({
  name: "",
  modelKey: "",
  version: "",
  judgeKey: "",
  rubricText: "",
  rubricSel: "",
  datasets: [] as string[],
  limitChip: "全量",
  limitCustom: "",
  seed: "",
  batch: "",
  timeout: "",
  resume: "auto",
  maxTokens: "",
  temperature: "",
  topP: "",
  topK: "",
  genSeed: "",
  thinking: "",
  advJson: "",
  thMode: "不判定",
  thRows: [] as { metric: string; val: string }[],
  execMode: "now",
  schedAt: "",
  datasetsManual: "",
  // 从脚本态
  scriptId: props.presetScriptId || "",
  scriptName: "",
  scriptVer: "",
  scriptModelKey: "",
});
const custom = reactive({ baseUrl: "", modelName: "", keySel: "", keyEnv: "" });

const isEditState = computed(() => props.mode === "edit" || props.mode === "copy");

async function loadScriptDoc(sid: string): Promise<TaskSpec> {
  if (scriptDocs.value[sid]) return scriptDocs.value[sid];
  const doc = await A.getScript(sid);
  scriptDocs.value[sid] = doc.spec || {};
  return scriptDocs.value[sid];
}

function prefillTarget(target: TargetSpec | undefined, key: "modelKey" | "scriptModelKey"): void {
  const hit =
    modelSources.value.find((s) => target?.profile && s.target.profile === target.profile) ||
    modelSources.value.find(
      (s) =>
        target?.type === "openai_compatible" &&
        s.target.base_url === (target.base_url || "") &&
        s.target.model === (target.model || ""),
    );
  if (hit) {
    form[key] = hit.key;
  } else {
    form[key] = "__custom__";
    custom.baseUrl = target?.base_url || "";
    custom.modelName = target?.model || "";
    if (target?.api_key_env) {
      custom.keySel = "__env__";
      custom.keyEnv = target.api_key_env;
    }
  }
}

function buildTarget(key: "modelKey" | "scriptModelKey"): TargetSpec | null {
  if (form[key] === "__custom__") {
    const keyEnv = custom.keySel === "__env__" ? custom.keyEnv.trim() : custom.keySel;
    const target: TargetSpec = {
      type: "openai_compatible",
      base_url: custom.baseUrl.trim(),
      model: custom.modelName.trim(),
      ...(keyEnv ? { api_key_env: keyEnv } : {}),
    };
    if (!target.base_url || !target.model) {
      toast("自定义端点需填写 模型访问 url 与 模型名称", true);
      return null;
    }
    return target;
  }
  const src = modelSources.value.find((s) => s.key === form[key]);
  if (!src) {
    toast("目标模型已失效，请重新选择", true);
    return null;
  }
  return { ...src.target };
}

onMounted(async () => {
  await ensureLive();
  if (live.value) {
    const [sc, bm, ms, sec, vers, rb] = await Promise.all([
      A.listScripts().catch(() => ({ count: 0, items: [] as AccScriptMeta[] })),
      A.listBenchmarks().catch((e) => {
        benchmarksError.value = (e as Error).message;
        return { count: 0, items: [] as BenchmarkEntry[] };
      }),
      F.loadModelSources(),
      F.listSecrets().catch(() => ({ count: 0, items: [] as SecretEntry[] })),
      F.listVersions().catch(() => ({ count: 0, items: [] as { version: string }[] })),
      A.listRubrics().catch(() => ({ count: 0, items: [] as Rubric[] })),
    ]);
    scripts.value = sc.items;
    benchmarks.value = bm.items;
    modelSources.value = ms;
    secrets.value = sec.items;
    versions.value = vers.items.map((v) => v.version);
    rubrics.value = rb.items;
  } else {
    scripts.value = mockAccScripts().items;
    benchmarks.value = mockBenchmarks().items;
    modelSources.value = [
      { key: "common:deepseek-chat", label: "deepseek-chat（预制）", target: { profile: "deepseek-chat" } },
      { key: "common:qwen2.5:3b", label: "qwen2.5:3b（预制）", target: { profile: "qwen2.5:3b" } },
    ];
    secrets.value = [{ name: "OPENAI_API_KEY", mask: "sk-…3f2a" }];
    versions.value = ["v1.3.0-rc", "v1.2.0"];
    rubrics.value = mockRubrics().items;
  }
  if (isEditState.value && props.task) {
    const spec = props.task.spec || {};
    if (spec.task_type === "judge_calibration") {
      // 校准任务不进本抽屉（详情页会开 AccCalDrawer），防御性关闭
      emit("close");
      return;
    }
    form.name = props.mode === "copy" ? `${props.task.name || "任务"} · 副本` : props.task.name || "";
    form.version = spec.version || "";
    prefillTarget(spec.target, "modelKey");
    form.datasets = [...(spec.tools?.datasets || [])];
    form.limitCustom = spec.tools?.limit_per_subset !== undefined ? String(spec.tools.limit_per_subset) : "";
    if (!form.limitCustom) form.limitChip = "全量";
    const extra = (spec.tools?.extra_args || {}) as Record<string, unknown>;
    form.seed = extra.seed !== undefined ? String(extra.seed) : "";
    form.batch = extra.eval_batch_size !== undefined ? String(extra.eval_batch_size) : "";
    form.timeout = extra.timeout_s !== undefined ? String(extra.timeout_s) : "";
    form.resume = String(spec.tools?.resume || "auto");
    const gc = (extra.generation_config || {}) as Record<string, unknown>;
    form.maxTokens = gc.max_tokens !== undefined ? String(gc.max_tokens) : "";
    form.temperature = gc.temperature !== undefined ? String(gc.temperature) : "";
    form.topP = gc.top_p !== undefined ? String(gc.top_p) : "";
    form.topK = gc.top_k !== undefined ? String(gc.top_k) : "";
    form.genSeed = gc.seed !== undefined ? String(gc.seed) : "";
    form.thinking = gc.reasoning_effort !== undefined ? String(gc.reasoning_effort) : "";
    const judge = spec.tools?.judge as { profile?: string; prompt_template?: string } | undefined;
    if (judge?.profile) form.judgeKey = judge.profile;
    form.rubricText = judge?.prompt_template || "";
    const rb = rubrics.value.find((r) => r.content === judge?.prompt_template);
    form.rubricSel = rb?.id || "";
    const th = spec.tools?.metric_thresholds;
    if (th === "auto") form.thMode = "auto";
    else if (th && typeof th === "object") {
      form.thMode = "自定义";
      form.thRows = Object.entries(th).map(([metric, val]) => ({ metric, val: String(val) }));
    }
    // 高级 JSON：extra_args 中除已知键外的部分（dataset_args 等）
    const known = new Set(["seed", "eval_batch_size", "timeout_s", "generation_config"]);
    const adv: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(extra)) if (!known.has(k)) adv[k] = v;
    form.advJson = Object.keys(adv).length ? JSON.stringify(adv, null, 2) : "";
    if (form.datasets.length && !benchmarks.value.some((b) => form.datasets.includes(b.name))) {
      // 脚本/历史数据集不在基准目录（local 等）：补进行选中集展示
      benchmarks.value = [
        ...form.datasets.filter((d) => !benchmarks.value.some((b) => b.name === d)).map((name) => ({ name })),
        ...benchmarks.value,
      ];
    }
  } else {
    form.modelKey = modelSources.value[0]?.key ?? "__custom__";
    form.version = versions.value[0] ?? "";
    if (props.presetScriptId) {
      form.scriptId = props.presetScriptId;
      void syncScriptDefaults();
    }
  }
});

async function syncScriptDefaults(): Promise<void> {
  const sid = form.scriptId;
  if (!sid) {
    form.scriptName = "";
    return;
  }
  try {
    const spec = await loadScriptDoc(sid);
    form.scriptName = spec.run_name || sid;
    form.scriptVer = spec.version || form.scriptVer;
    prefillTarget(spec.target, "scriptModelKey");
  } catch {
    /* 详情加载失败不阻断：发起时再兜底 */
  }
}

async function createVersionInline(): Promise<void> {
  const version = (prompt("输入版本号（如 v1.3.0）：") || "").trim();
  if (!version) return;
  if (!live.value) {
    toast("创建版本需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    await F.createVersion(version);
    versions.value = [version, ...versions.value.filter((v) => v !== version)];
    form.version = version;
    toast(`版本已创建：${version}（「公共 · 版本管理」页可管理）`);
  } catch (err) {
    toast(`创建失败：${(err as Error).message}`, true);
  }
}

async function saveRubricAsset(): Promise<void> {
  const content = form.rubricText.trim();
  if (!content) {
    toast("文本域为空：先写评分标准再沉淀", true);
    return;
  }
  const name = (prompt("评分标准名称（唯一，如「严格二分制-客服域」）：") || "").trim();
  if (!name) return;
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    // RISK: 网络 POST——写共享 rubric 资产仓（重名 409）
    const item = await A.createRubric({ name, content });
    rubrics.value = [...rubrics.value, item];
    form.rubricSel = item.id;
    toast(`已沉淀「${item.name}」（指纹 ${item.fingerprint}），校准抽屉可直接选用`);
  } catch (err) {
    toast(`沉淀失败：${(err as Error).message}`, true);
  }
}

/* ---------------- 自定义六卡 → spec（严格对照 aapiCollectCustomSpec） ---------------- */

function collectCustomSpec(): { spec: TaskSpec; name: string } {
  const datasets = form.datasets;
  if (!datasets.length) throw new Error("请至少选择一个评测数据集");
  const target = buildTarget("modelKey");
  if (!target) throw new Error("目标模型配置不完整");
  const spec: TaskSpec = {
    ...(isEditState.value ? JSON.parse(JSON.stringify(props.task?.spec || {})) : {}),
    module: "accuracy",
    engine: "evalscope",
    target,
  };
  const name = form.name.trim();
  if (name) spec.run_name = name;
  else delete spec.run_name;
  if (form.version.trim()) spec.version = form.version.trim();
  else delete spec.version;
  const tools = JSON.parse(JSON.stringify(props.task?.spec?.tools || {})) as Record<string, unknown>;
  tools.datasets = datasets;
  delete tools.limit_per_subset;
  if (form.limitCustom.trim()) {
    const n = Number(form.limitCustom.trim());
    if (!Number.isInteger(n) || n < 1) throw new Error("每子集抽样条数须为正整数");
    tools.limit_per_subset = n;
  } else if (form.limitChip !== "全量") {
    tools.limit_per_subset = Number(form.limitChip);
  }
  delete tools.judge;
  if (form.judgeKey) {
    const judge: Record<string, unknown> = { profile: form.judgeKey };
    if (form.rubricText.trim()) judge.prompt_template = form.rubricText.trim();
    tools.judge = judge;
  }
  delete tools.resume;
  if (form.resume && form.resume !== "auto") tools.resume = form.resume;
  delete tools.metric_thresholds;
  if (form.thMode === "auto") {
    tools.metric_thresholds = "auto";
  } else if (form.thMode === "自定义") {
    const th: Record<string, number> = {};
    for (const row of form.thRows) {
      const metric = row.metric.trim();
      if (!metric && !row.val.trim()) continue;
      if (!metric || !row.val.trim()) throw new Error(`阈值行「${metric || "?"}」需填写指标名与阈值`);
      const val = Number(row.val);
      if (Number.isNaN(val)) throw new Error(`指标 ${metric} 阈值须为数字`);
      th[metric] = val;
    }
    if (Object.keys(th).length) tools.metric_thresholds = th;
  }
  // 压力 + 扩展参数 → extra_args（抽样 seed 也在 extra_args，契约 §2）
  const origExtra = ((props.task?.spec?.tools as Record<string, unknown> | undefined)?.extra_args || {}) as Record<string, unknown>;
  const extra: Record<string, unknown> = {};
  if (form.seed.trim()) {
    const n = Number(form.seed.trim());
    if (!Number.isInteger(n)) throw new Error("随机种子 seed 须为整数");
    extra.seed = n;
  }
  if (form.batch.trim()) extra.eval_batch_size = Number(form.batch.trim());
  if (form.timeout.trim()) extra.timeout_s = Number(form.timeout.trim());
  const gc: Record<string, unknown> = {};
  const num = (v: string, key: string) => {
    if (v.trim() !== "") gc[key] = Number(v.trim());
  };
  num(form.maxTokens, "max_tokens");
  num(form.temperature, "temperature");
  num(form.topP, "top_p");
  num(form.topK, "top_k");
  num(form.genSeed, "seed");
  if (form.thinking) gc.reasoning_effort = form.thinking; // thinking 控件 → evalscope 原生键
  const known = new Set(["seed", "eval_batch_size", "timeout_s", "generation_config"]);
  const advRaw = form.advJson.trim();
  if (advRaw) {
    let adv: Record<string, unknown>;
    try {
      adv = JSON.parse(advRaw);
    } catch (e) {
      throw new Error(`高级 JSON 不合法：${(e as Error).message}`);
    }
    if (adv.generation_config && typeof adv.generation_config === "object") Object.assign(gc, adv.generation_config);
    if (adv.dataset_args) extra.dataset_args = adv.dataset_args;
    for (const [k, v] of Object.entries(adv)) {
      if (k !== "generation_config" && k !== "dataset_args") extra[k] = v;
    }
  }
  // 未识别的 extra_args 长尾键保留（编辑态打底）
  for (const [k, v] of Object.entries(origExtra)) {
    if (!known.has(k) && extra[k] === undefined && !advHas(advRaw, k)) extra[k] = v;
  }
  if (Object.keys(gc).length) extra.generation_config = gc;
  delete tools.extra_args;
  if (Object.keys(extra).length) tools.extra_args = extra;
  spec.tools = tools as TaskSpec["tools"];
  return { spec, name };
}

function advHas(advRaw: string, key: string): boolean {
  if (!advRaw.trim()) return false;
  try {
    return key in (JSON.parse(advRaw) as Record<string, unknown>);
  } catch {
    return false;
  }
}

/* ---------------- 提交（两态共用执行方式语义） ---------------- */

async function submit(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    let spec: TaskSpec;
    let name: string;
    const fromScript = srcTab.value === "script" && !isEditState.value;
    if (!form.name.trim()) throw new Error("任务名称必填（同域内唯一，便于列表检索）");
    if (fromScript) {
      if (!form.scriptId) throw new Error("请选择评测脚本");
      spec = JSON.parse(JSON.stringify(await loadScriptDoc(form.scriptId))); // spec 整体复用（深拷贝防改缓存）
      name = form.name.trim();
      spec.run_name = name;
      if (form.scriptVer.trim()) spec.version = form.scriptVer.trim();
      const target = buildTarget("scriptModelKey");
      if (target) spec.target = target;
    } else {
      ({ spec, name } = collectCustomSpec());
    }
    const body: { name?: string; spec: TaskSpec; execute?: { mode: "now" | "scheduled" | "manual"; at?: string } } = {
      name: name || undefined,
      spec,
    };
    if (form.execMode === "scheduled") {
      if (!form.schedAt.trim()) throw new Error("定时执行需先选择执行时间");
      // RISK: datetime-local 无时区，后端按服务器本地时区解释（契约同 v1）
      body.execute = { mode: "scheduled", at: form.schedAt.trim() };
    }
    busy.value = true;
    if (isEditState.value && props.task) {
      if (props.mode === "copy") {
        // RISK: 网络 duplicate + PATCH——副本真建后才写表单改动
        const nt = await A.duplicateTask(props.task.id);
        await A.patchTask(nt.id, { name, spec });
        if (form.execMode === "now") await A.runTask(nt.id);
        toast(`已复制为「${name}」（${nt.id.slice(0, 8)}，pending）`);
      } else {
        await A.patchTask(props.task.id, { name, spec });
        if (form.execMode === "now") await A.runTask(props.task.id);
        toast(
          form.execMode === "now"
            ? `配置已保存，任务 ${props.task.id.slice(0, 8)} 已发起运行（本轮追加进执行历史）`
            : `配置已保存（${props.task.id.slice(0, 8)}，随时可运行，历史不受影响）`,
        );
      }
    } else {
      // RISK: 网络 POST 创建（+立即执行产生真实模型调用）
      const task = await A.createTask(body);
      if (form.execMode === "now") {
        await A.runTask(task.id);
        toast(`任务已发起：${task.id.slice(0, 8)}（运行中，任务列表可查）`);
      } else if (form.execMode === "scheduled") {
        const at = task.scheduled_at ? new Date(task.scheduled_at).toLocaleString() : "";
        toast(`任务已定时：${task.id.slice(0, 8)}，${at} 到点自动运行（到点前可编辑/删除）`);
      } else {
        toast(`任务已创建（仅创建）：${task.id.slice(0, 8)}，稍后在任务列表手动运行`);
      }
    }
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`发起失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}

/* ---------------- 保存为脚本（自定义面板沉淀） ---------------- */

async function saveAsScript(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    const { spec } = collectCustomSpec();
    const scenList = await A.listScenarios().catch(() => ({ count: 0, items: [] as { id: string; display_name: string }[] }));
    if (!scenList.items.length) {
      toast("暂无场景：请先到「评估场景」页新建场景，脚本须归属场景", true);
      return;
    }
    const scenHint = scenList.items.map((c) => `${c.id}（${c.display_name}）`).join("、");
    const scen = prompt(`保存到哪个场景？填场景英文编号\n可选：${scenHint}`, scenList.items[0].id);
    if (!scen) return;
    if (!scenList.items.some((c) => c.id === scen.trim())) {
      toast(`场景不存在：${scen}（可选：${scenHint}）`, true);
      return;
    }
    const id = prompt("脚本英文 id（小写字母开头，字母/数字/-/_；全平台唯一）：");
    if (!id) return;
    if (!ACC_ID_RE.test(id.trim())) {
      toast(`脚本 id 不合法：${id}（须匹配 ${ACC_ID_RE.source}）`, true);
      return;
    }
    const sid = id.trim();
    const name = prompt("脚本中文名称：", spec.run_name || sid);
    if (name === null) return;
    // RISK: 网络 POST——spec 经 resolve_suite 真实校验后落资产文件
    await A.createScript({ scenario_id: scen.trim(), id: sid, name: name.trim() || sid, description: "", spec });
    toast(`已保存为脚本「${name.trim() || sid}」→ 场景 ${scen.trim()}（运行参数不沉淀），到「脚本库」查看`);
  } catch (err) {
    toast(`保存失败：${(err as Error).message}`, true);
  }
}
</script>

<template>
  <div>
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer drawer-lg">
      <div class="d-head">
        <div class="row">
          <h2>
            {{ mode === "new" ? "新建精度评测" : mode === "copy" ? "复制任务（草稿）" : "编辑评测任务" }}
          </h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">engine=evalscope · spec = suite raw（契约 TOOL-SUITE-PARAMS.md）· 结果按被测版本进趋势</div>
      </div>
      <div class="d-body">
        <div v-if="!isEditState" class="form-sec">
          <div class="sec-head">
            <span class="sec-num">0</span><b>发起方式</b>
            <small>脚本复用（spec 整体接管）或自定义六卡</small>
          </div>
          <div class="chips-edit">
            <span class="chip" :class="{ on: srcTab === 'script' }" style="cursor: pointer" @click="srcTab = 'script'">从脚本发起</span>
            <span class="chip" :class="{ on: srcTab === 'custom' }" style="cursor: pointer" @click="srcTab = 'custom'">自定义配置</span>
          </div>
          <div v-if="srcTab === 'script'" style="margin-top: 12px">
            <div class="p-row">
              <span class="p-label">评测脚本<i class="req">*</i></span>
              <select v-model="form.scriptId" class="in" style="max-width: 380px" @change="syncScriptDefaults">
                <option value="">请选择脚本…</option>
                <option v-for="s in scripts" :key="s.id" :value="s.id">
                  {{ s.id }} · {{ s.name }}（{{ (s.datasets || []).join("/") }}）
                </option>
              </select>
            </div>
            <div class="p-row">
              <span class="p-label">任务名称<i class="req">*</i></span>
              <input v-model="form.name" class="in" placeholder="同域唯一（便于列表检索）" style="max-width: 380px" />
            </div>
            <div class="p-row">
              <span class="p-label">目标模型</span>
              <select v-model="form.scriptModelKey" class="in" style="max-width: 380px">
                <option value="">沿用脚本配置</option>
                <option v-for="m in modelSources" :key="m.key" :value="m.key">{{ m.label }}</option>
                <option value="__custom__">自定义（手填端点）</option>
              </select>
            </div>
            <div v-if="form.scriptModelKey === '__custom__'" class="subpane">
              <div class="p-row">
                <span class="p-label">模型访问 url</span>
                <input v-model="custom.baseUrl" class="in" placeholder="如 http://10.1.2.3:8000/v1" style="max-width: 380px" />
              </div>
              <div class="p-row">
                <span class="p-label">模型名称</span>
                <input v-model="custom.modelName" class="in" placeholder="请求体 model 字段" style="max-width: 300px" />
              </div>
            </div>
            <div class="p-row">
              <span class="p-label">被测版本</span>
              <input v-model="form.scriptVer" class="in" list="acc-vers" placeholder="覆盖脚本版本（可留空沿用）" style="max-width: 380px" />
              <datalist id="acc-vers">
                <option v-for="v in versions" :key="v" :value="v" />
              </datalist>
            </div>
            <div class="hint" style="font-size: 11.5px; color: var(--tx3); padding-left: 124px">
              脚本 spec 整体复用（含数据集/抽样/Judge/阈值/扩展参数）；名/模型/版本按上面覆盖
            </div>
          </div>
        </div>

        <template v-if="isEditState || srcTab === 'custom'">
          <div class="form-sec">
            <div class="sec-head"><span class="sec-num">1</span><b>基础配置</b><small>任务标识与被测对象</small></div>
            <div class="p-row">
              <span class="p-label">任务名称<i class="req">*</i></span>
              <input v-model="form.name" class="in" placeholder="同域唯一（便于列表检索）" style="max-width: 380px" />
            </div>
            <div class="p-row">
              <span class="p-label">目标模型<i class="req">*</i></span>
              <select v-model="form.modelKey" class="in" style="max-width: 380px">
                <option v-for="m in modelSources" :key="m.key" :value="m.key">{{ m.label }}</option>
                <option value="__custom__">自定义（手填端点）</option>
              </select>
            </div>
            <div v-if="form.modelKey === '__custom__'" class="subpane">
              <div class="p-row">
                <span class="p-label">模型访问 url</span>
                <input v-model="custom.baseUrl" class="in" placeholder="如 http://10.1.2.3:8000/v1" style="max-width: 380px" />
              </div>
              <div class="p-row">
                <span class="p-label">模型名称</span>
                <input v-model="custom.modelName" class="in" placeholder="请求体 model 字段" style="max-width: 300px" />
              </div>
              <div class="p-row">
                <span class="p-label">鉴权密钥</span>
                <div class="keyrow">
                  <select v-model="custom.keySel" class="in">
                    <option value="">不显式指定（引擎默认）</option>
                    <option v-for="s in secrets" :key="s.name" :value="s.name">
                      {{ s.name }}{{ s.mask ? ` 🔑 ${s.mask}` : "" }}
                    </option>
                    <option value="__env__">仅环境变量（手填名字）</option>
                  </select>
                  <input v-if="custom.keySel === '__env__'" v-model="custom.keyEnv" class="in" placeholder="本机已有变量名" />
                </div>
              </div>
            </div>
            <div class="p-row">
              <span class="p-label">Judge 裁判模型</span>
              <select v-model="form.judgeKey" class="in" style="max-width: 380px">
                <option value="">不配（规则基准零成本；judge 类基准起跑即拒）</option>
                <option v-for="m in modelSources" :key="`j:${m.key}`" :value="m.target.profile || ''">{{ m.label }}</option>
              </select>
            </div>
            <div v-if="form.judgeKey" class="subpane">
              <div class="p-row">
                <span class="p-label">评分标准</span>
                <div class="keyrow">
                  <select v-model="form.rubricSel" class="in" style="max-width: 320px">
                    <option value="">手写（用下方文本域）</option>
                    <option v-for="r in rubrics" :key="r.id" :value="r.id">{{ r.name }} · {{ r.fingerprint }}</option>
                  </select>
                  <button class="btn sm" type="button" @click="() => { const r = rubrics.find(x => x.id === form.rubricSel); if (r) form.rubricText = r.content; }">载入资产</button>
                </div>
              </div>
              <div class="p-row">
                <span class="p-label">rubric 文本</span>
                <div style="flex: 1">
                  <textarea v-model="form.rubricText" class="in" rows="4" placeholder="判官用户提示词（含 {question}/{pred}/{gold} 占位符），进 tools.judge.prompt_template" />
                  <div style="margin-top: 6px">
                    <button class="btn sm" type="button" @click="saveRubricAsset">沉淀为 rubric 资产</button>
                  </div>
                </div>
              </div>
            </div>
            <div class="p-row">
              <span class="p-label">被测版本</span>
              <div class="keyrow">
                <select v-model="form.version" class="in">
                  <option v-for="v in versions" :key="v" :value="v">{{ v }}</option>
                  <option v-if="!versions.length" value="">暂无版本 —— 点「＋ 新版本」创建</option>
                </select>
                <button class="btn sm" type="button" title="就地创建到全局版本管理" @click="createVersionInline">＋ 新版本</button>
              </div>
            </div>
          </div>

          <div class="form-sec">
            <div class="sec-head"><span class="sec-num">2</span><b>数据集与抽样</b><small>evalscope 基准目录 · 每子集条数</small></div>
            <div v-if="benchmarksError" class="hint" style="color: var(--bad); margin-bottom: 8px">
              基准目录加载失败：{{ benchmarksError }}（.venv 未装 evalscope？可手填数据集名）
            </div>
            <DsPicker v-model="form.datasets" :items="benchmarks" />
            <div style="display: flex; gap: 8px; margin-top: 8px; align-items: center; flex-wrap: wrap">
              <input v-model="form.datasetsManual" class="in" style="width: 240px" placeholder="手填数据集名回车追加…" list="bm-names" @keydown.enter.prevent="(e) => { const v = (e.target as HTMLInputElement).value.trim(); if (v && !form.datasets.includes(v)) form.datasets.push(v); (e.target as HTMLInputElement).value = ''; }" />
              <datalist id="bm-names">
                <option v-for="b in benchmarks" :key="b.name" :value="b.name" />
              </datalist>
            </div>
            <div class="p-row" style="margin-top: 12px">
              <span class="p-label">每子集抽样</span>
              <div>
                <div class="chips-edit">
                  <span
                    v-for="c in LIMIT_CHIPS"
                    :key="c"
                    class="chip"
                    :class="{ on: !form.limitCustom && form.limitChip === c }"
                    style="cursor: pointer"
                    @click="form.limitChip = c; form.limitCustom = ''"
                  >{{ c }}</span>
                  <input v-model="form.limitCustom" class="in" style="width: 120px" placeholder="自定义条数" @input="form.limitChip = '全量'" />
                </div>
                <div class="hint" style="font-size: 11.5px; color: var(--tx3); margin-top: 5px">
                  ceval 52 科 × 5 = 260 条（limit 语义 = 每子集）；总抽样条数为预留位（evalscope 原生无总条数）
                </div>
              </div>
            </div>
            <div class="p-row">
              <span class="p-label">随机种子 seed</span>
              <input v-model="form.seed" class="in" placeholder="抽样/乱序种子（留空随机）" style="max-width: 200px" />
            </div>
          </div>

          <div class="form-sec">
            <div class="sec-head"><span class="sec-num">3</span><b>压力</b><small>并发与墙钟上限</small></div>
            <div class="p-row">
              <span class="p-label">并发数</span>
              <input v-model="form.batch" class="in" placeholder="eval_batch_size（缺省引擎默认）" style="max-width: 260px" />
            </div>
            <div class="p-row">
              <span class="p-label">最大运行时间</span>
              <input v-model="form.timeout" class="in" placeholder="timeout_s 秒（缺省 14400）" style="max-width: 260px" />
            </div>
            <div class="p-row">
              <span class="p-label">断点续推</span>
              <select v-model="form.resume" class="in" style="max-width: 260px">
                <option value="auto">auto（状态感知）</option>
                <option value="true">true（强制续推）</option>
                <option value="false">false（全新起跑）</option>
              </select>
            </div>
          </div>

          <div class="form-sec">
            <div class="sec-head"><span class="sec-num">4</span><b>扩展参数</b><small>generation_config + 高级 JSON</small></div>
            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 14px">
              <div class="ns-field"><label>max_tokens</label><input v-model="form.maxTokens" class="in" placeholder="如 8192" /></div>
              <div class="ns-field"><label>temperature</label><input v-model="form.temperature" class="in" placeholder="如 0" /></div>
              <div class="ns-field"><label>top_p</label><input v-model="form.topP" class="in" /></div>
              <div class="ns-field"><label>top_k</label><input v-model="form.topK" class="in" /></div>
              <div class="ns-field"><label>生成 seed</label><input v-model="form.genSeed" class="in" placeholder="generation_config.seed" /></div>
              <div class="ns-field">
                <label>thinking</label>
                <select v-model="form.thinking" class="in">
                  <option value="">—</option>
                  <option value="low">low</option>
                  <option value="medium">medium</option>
                  <option value="high">high</option>
                </select>
              </div>
            </div>
            <div class="p-row" style="margin-top: 6px">
              <span class="p-label">高级 JSON</span>
              <div style="flex: 1">
                <textarea v-model="form.advJson" class="in" rows="5" spellcheck="false" placeholder='长尾透传：{"dataset_args": {"ceval": {"subset_list": ["computer_network"]}}, "generation_config": {"stop_seqs": [...]}}（dataset_args 按基准覆盖元数据；保护键会被拒）' />
                <div class="hint" style="font-size: 11.5px; color: var(--tx3); margin-top: 5px">
                  humaneval 判分需 review_timeout ≥60（默认 4s 出假 0 分）；常用：subset_list 钉科目 / few_shot_num / review_timeout
                </div>
              </div>
            </div>
          </div>

          <div class="form-sec">
            <div class="sec-head"><span class="sec-num">5</span><b>指标阈值</b><small>判定口径（不配 = 仅记录）</small></div>
            <div class="chips-edit" style="margin-bottom: 10px">
              <span class="chip" :class="{ on: form.thMode === '不判定' }" style="cursor: pointer" @click="form.thMode = '不判定'">不判定</span>
              <span class="chip" :class="{ on: form.thMode === 'auto' }" style="cursor: pointer" @click="form.thMode = 'auto'">auto（内置基准推荐阈值）</span>
              <span class="chip" :class="{ on: form.thMode === '自定义' }" style="cursor: pointer" @click="form.thMode = '自定义'">自定义</span>
            </div>
            <template v-if="form.thMode === '自定义'">
              <div v-for="(r, i) in form.thRows" :key="i" class="ns-asserts-line" style="margin-bottom: 6px">
                <span class="tag mono">≥</span>
                <input v-model="r.metric" class="in mono" style="width: 200px" placeholder="指标名（如 mean_acc）" />
                <input v-model="r.val" class="in" style="width: 140px" placeholder="阈值" />
                <button class="btn sm" type="button" style="margin-left: auto" @click="form.thRows.splice(i, 1)">移除</button>
              </div>
              <button class="btn sm" type="button" @click="form.thRows.push({ metric: '', val: '' })">＋ 阈值行</button>
              <span class="hint" style="font-size: 11.5px; color: var(--tx3); margin-left: 8px">精度域阈值暂只支持 ≥（contract map 语义）</span>
            </template>
          </div>
        </template>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">{{ isEditState || srcTab === 'custom' ? '6' : '1' }}</span><b>执行方式</b></div>
          <div class="chips-edit">
            <span class="chip" :class="{ on: form.execMode === 'now' }" style="cursor: pointer" @click="form.execMode = 'now'">立即执行</span>
            <span class="chip" :class="{ on: form.execMode === 'scheduled' }" style="cursor: pointer" @click="form.execMode = 'scheduled'">定时执行</span>
            <span class="chip" :class="{ on: form.execMode === 'manual' }" style="cursor: pointer" @click="form.execMode = 'manual'">仅创建</span>
          </div>
          <div v-if="form.execMode === 'scheduled'" class="p-row" style="margin-top: 10px">
            <span class="p-label">执行时间</span>
            <input v-model="form.schedAt" type="datetime-local" class="in" style="max-width: 260px" />
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button
          v-if="!isEditState && srcTab === 'custom'"
          class="btn"
          :disabled="busy"
          title="把当前六卡配置沉淀为脚本资产（运行参数不沉淀）"
          @click="saveAsScript"
        >
          保存为脚本
        </button>
        <button v-if="isEditState" class="btn" :disabled="busy" @click="submit">{{ mode === "copy" ? "创建副本" : "保存" }}</button>
        <button class="btn primary" :disabled="busy" @click="submit">
          {{ form.execMode === "manual" ? "仅创建" : mode === "new" ? "创建并运行" : mode === "copy" ? "创建并运行" : "保存并运行" }}
        </button>
      </div>
    </aside>
  </div>
</template>
