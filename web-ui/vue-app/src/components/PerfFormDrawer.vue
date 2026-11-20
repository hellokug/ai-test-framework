<script setup lang="ts">
/** 新建/编辑压测抽屉（对齐 v1 newTaskDrawer + papiCollectSpec/papiFillSpec）：
 * 引擎（evalscope-perf/locust）× 模式（baseline/ramp/probe/soak，probe 对齐 SLA 契约）
 * × 负载（数据集 | synthetic 三项）+ 生成采样参数 + 模式压力字段 + 引擎附加 +
 * 强停分钟 + 阈值 JSON + 目标模型。edit 态原 spec 回填、未知键保留。 */
import { computed, onMounted, reactive, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import * as F from "../api/functional";
import { mockPerfDatasets } from "../data/mock";
import { toast } from "../stores/toast";
import type { ModelSource, PerfDataset, Task, TaskSpec, TargetSpec } from "../types";

const props = defineProps<{ mode: "new" | "edit"; task?: Task | null }>();
const emit = defineEmits<{ close: []; saved: [] }>();

const ENGINES = [
  { key: "evalscope-perf", label: "evalscope-perf（LLM 原生指标）" },
  { key: "locust", label: "locust（通用 HTTP/分布式备选）" },
] as const;
const MODES = [
  { key: "baseline", label: "基准（固定并发）" },
  { key: "ramp", label: "爬坡（from→to 梯度）" },
  { key: "probe", label: "摸高（SLA 二分搜索）" },
  { key: "soak", label: "长稳（duration 驱动）" },
] as const;

const busy = ref(false);
const perfDatasets = ref<PerfDataset[]>([]);
const modelSources = ref<ModelSource[]>([]);
const versions = ref<string[]>([]);

const form = reactive({
  engine: "evalscope-perf",
  perfMode: "baseline",
  name: "",
  modelKey: "",
  // 负载
  loadKind: "dataset" as "dataset" | "synthetic",
  dataset: "",
  maxTokens: "",
  synCount: "",
  synLen: "",
  synOut: "",
  // 生成/采样参数
  temperature: "",
  topP: "",
  topK: "",
  seed: "",
  minTokens: "",
  freqPenalty: "",
  repPenalty: "",
  queryTemplate: "",
  chatTemplate: "",
  stop: "",
  tokenizerPath: "",
  // 模式压力字段（按模式启用）
  parallel: "",
  qps: "",
  duration: "",
  gradFrom: "",
  gradTo: "",
  gradStep: "",
  gradAxis: "parallel" as "parallel" | "rate",
  slaMetric: "",
  slaValue: "",
  levelDuration: "",
  probeFrom: "",
  probeRuns: "",
  // 引擎附加
  warmup: "",
  spawnRate: "",
  arrival: "",
  jitter: "",
  // 其他
  forceStopMinutes: "",
  thresholds: "",
});
const custom = reactive({ baseUrl: "", modelName: "", keyEnv: "" });

const isEdit = computed(() => props.mode === "edit");

const num = (raw: string, what: string, o: { int?: boolean; min?: number; exclusive?: boolean } = {}): number | undefined => {
  const s = raw.trim();
  if (s === "") return undefined;
  const v = Number(s);
  const int = o.int !== false;
  if (Number.isNaN(v) || (int && !Number.isInteger(v)) || (o.min !== undefined && (o.exclusive ? v <= o.min : v < o.min))) {
    throw new Error(`${what} 不合法：${s}`);
  }
  return v;
};

function buildTarget(): TargetSpec {
  if (form.modelKey === "__custom__") {
    const t: TargetSpec = { type: "openai_compatible", base_url: custom.baseUrl.trim(), model: custom.modelName.trim() };
    if (custom.keyEnv.trim()) t.api_key_env = custom.keyEnv.trim();
    if (!t.base_url || !t.model) throw new Error("自定义端点需填写 模型访问 url 与 模型名称");
    return t;
  }
  const src = modelSources.value.find((s) => s.key === form.modelKey);
  if (!src) throw new Error("目标模型已失效，请重新选择");
  return { ...src.target };
}

function collectSpec(): { spec: TaskSpec; name: string } {
  const perf: Record<string, unknown> = {};
  if (form.loadKind === "dataset") {
    if (!form.dataset) throw new Error("请选择负载数据集（或切「合成负载」）");
    perf.dataset = form.dataset;
    const mt = num(form.maxTokens, "max_tokens（输出长度，支持 [min, max] 区间需手写高级场景）");
    if (mt !== undefined) perf.max_tokens = mt;
  } else {
    const count = num(form.synCount, "synthetic.count");
    if (count === undefined) throw new Error("合成负载需填 count（生成条数）");
    const len = num(form.synLen, "synthetic.prompt_length");
    perf.synthetic = { count, ...(len !== undefined ? { prompt_length: len } : {}) };
    const out = num(form.synOut, "max_tokens");
    if (out !== undefined) perf.max_tokens = out;
  }
  const optNum = (v: string, key: string, o?: Parameters<typeof num>[2]) => {
    const n = num(v, key, o);
    if (n !== undefined) perf[key] = n;
  };
  optNum(form.temperature, "temperature", { int: false, min: 0 });
  optNum(form.topP, "top_p", { int: false, min: 0, exclusive: true });
  optNum(form.topK, "top_k");
  optNum(form.seed, "seed", { min: 0 });
  optNum(form.minTokens, "min_tokens");
  optNum(form.freqPenalty, "frequency_penalty", { int: false, min: -2 });
  optNum(form.repPenalty, "repetition_penalty", { int: false, min: 0, exclusive: true });
  if (form.queryTemplate.trim()) perf.query_template = form.queryTemplate.trim();
  if (form.chatTemplate) perf.apply_chat_template = form.chatTemplate === "true";
  if (form.stop.trim()) perf.stop = form.stop.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
  if (form.tokenizerPath.trim()) perf.tokenizer_path = form.tokenizerPath.trim();

  if (form.perfMode === "baseline") {
    const parallel = num(form.parallel, "baseline.parallel");
    if (parallel === undefined) throw new Error("baseline 需要并发数 parallel");
    perf.baseline = { parallel };
    const dur = num(form.duration, "duration", { min: 1 });
    if (dur !== undefined) perf.duration = dur;
    const q = num(form.qps, "QPS rate", { int: false, min: 0, exclusive: true });
    if (q !== undefined) {
      delete perf.baseline;
      perf.rate = q;
    }
  } else if (form.perfMode === "ramp") {
    const qps = form.gradAxis === "rate";
    if (qps && form.engine === "locust") throw new Error("QPS 开环爬坡仅 evalscope-perf 引擎支持（locust 请用并发维度）");
    const o = qps ? { int: false, min: 0, exclusive: true } : { int: true, min: 1 };
    const unit = qps ? "QPS" : "并发";
    const from = num(form.gradFrom, `ramp.from（最小${unit}）`, o);
    const to = num(form.gradTo, `ramp.to（最大${unit}）`, o);
    const step = num(form.gradStep, "ramp.step（每档跨度）", o);
    if (from === undefined || to === undefined || step === undefined) {
      throw new Error(`ramp 需要 最小${unit} / 最大${unit} / 每档跨度 三项（档位自动展开）`);
    }
    if (to < from) throw new Error(`ramp 最大${unit}（to）须 ≥ 最小值（from）`);
    const grad: Record<string, unknown> = { from, to, step };
    const slaV = num(form.slaValue, "SLA 阈值", { int: false, min: 0, exclusive: true });
    if (form.slaMetric && slaV !== undefined) grad.sla = { [form.slaMetric]: slaV };
    else if (form.slaMetric || slaV !== undefined) throw new Error("SLA 判据需要 指标 与 阈值 成对填写（不配请留空跑满全部档）");
    perf[qps ? "rate" : "ramp"] = grad;
    const per = num(form.levelDuration, "level_duration", { min: 1 });
    if (per !== undefined) perf.level_duration = per;
  } else if (form.perfMode === "probe") {
    const slaV = num(form.slaValue, "SLA 上限", { int: false, min: 0, exclusive: true });
    if (!form.slaMetric || slaV === undefined) throw new Error("probe 需要 SLA 指标与上限值");
    const maxp = num(form.gradTo, "probe.max_parallel（并发上界）");
    if (maxp === undefined) throw new Error("probe 需要并发搜索上界 max_parallel");
    const probe: Record<string, unknown> = { max_parallel: maxp, sla: { [form.slaMetric]: slaV } };
    const from = num(form.probeFrom, "probe.from");
    if (from !== undefined) probe.from = from;
    const runs = num(form.probeRuns, "probe.runs");
    if (runs !== undefined) probe.runs = runs;
    perf.probe = probe;
    const dur = num(form.duration, "duration", { min: 1 });
    if (dur !== undefined) perf.duration = dur;
  } else {
    const parallel = num(form.parallel, "soak.parallel");
    if (parallel === undefined) throw new Error("soak 需要并发数 parallel");
    perf.soak = { parallel };
    const dur = num(form.duration, "duration", { min: 1 });
    if (dur === undefined) throw new Error("soak 必配 duration 总时长（长稳窗口）");
    perf.duration = dur;
  }
  if (form.engine === "evalscope-perf") {
    const warm = num(form.warmup, "warmup_num");
    if (warm !== undefined) perf.warmup_num = warm;
  } else {
    const spawn = num(form.spawnRate, "spawn_rate", { int: false, min: 0, exclusive: true });
    if (spawn !== undefined) perf.spawn_rate = spawn;
    if (form.arrival && !form.arrival.startsWith("无")) perf.arrival = form.arrival.split(/\s/)[0];
    const jit = num(form.jitter, "jitter", { int: false, min: 0 });
    if (jit !== undefined) perf.jitter = jit;
  }
  const fs = num(form.forceStopMinutes, "强制停止时长（分钟，>0）");
  if (fs !== undefined) perf.force_stop_minutes = fs;

  const spec: TaskSpec = { module: "perf", engine: form.engine, perf: perf as never };
  spec.target = buildTarget();
  if (form.name.trim()) spec.run_name = form.name.trim();
  if (form.thresholds.trim()) {
    try {
      spec.tools = { metric_thresholds: JSON.parse(form.thresholds) };
    } catch (e) {
      throw new Error(`阈值 JSON 不合法：${(e as Error).message}`);
    }
  }
  return { spec, name: form.name.trim() };
}

function fillSpec(t: Task): void {
  const spec = t.spec || {};
  const p = (spec.perf || {}) as Record<string, unknown>;
  form.name = t.name || "";
  form.engine = String(spec.engine || "evalscope-perf");
  form.perfMode = p.probe ? "probe" : p.ramp || (p.rate && typeof p.rate === "object") ? "ramp" : p.soak ? "soak" : "baseline";
  if (p.synthetic) {
    form.loadKind = "synthetic";
    const syn = p.synthetic as Record<string, unknown>;
    form.synCount = String(syn.count ?? "");
    form.synLen = String(syn.prompt_length ?? "");
    form.synOut = p.max_tokens !== undefined ? String(p.max_tokens) : "";
  } else {
    form.loadKind = "dataset";
    form.dataset = String(p.dataset || "");
    form.maxTokens = Array.isArray(p.max_tokens) ? JSON.stringify(p.max_tokens) : p.max_tokens !== undefined ? String(p.max_tokens) : "";
  }
  const str = (v: unknown) => (v === undefined || v === null ? "" : Array.isArray(v) ? v.join(", ") : String(v));
  form.temperature = str(p.temperature);
  form.topP = str(p.top_p);
  form.topK = str(p.top_k);
  form.seed = str(p.seed);
  form.minTokens = str(p.min_tokens);
  form.freqPenalty = str(p.frequency_penalty);
  form.repPenalty = str(p.repetition_penalty);
  form.queryTemplate = str(p.query_template);
  form.chatTemplate = p.apply_chat_template == null ? "" : String(p.apply_chat_template);
  form.stop = str(p.stop);
  form.tokenizerPath = str(p.tokenizer_path);
  if (form.perfMode === "baseline" || form.perfMode === "soak") {
    form.parallel = String((p.baseline as Record<string, unknown>)?.parallel ?? (p.soak as Record<string, unknown>)?.parallel ?? "");
    form.qps = typeof p.rate === "number" ? String(p.rate) : "";
    form.duration = str(p.duration);
  } else if (form.perfMode === "ramp") {
    const carrier = (p.rate && typeof p.rate === "object" ? p.rate : p.ramp || {}) as Record<string, unknown>;
    form.gradAxis = p.rate && typeof p.rate === "object" ? "rate" : "parallel";
    form.gradFrom = str(carrier.from);
    form.gradTo = str(carrier.to);
    form.gradStep = str(carrier.step);
    const sla = Object.entries((carrier.sla || {}) as Record<string, unknown>)[0];
    if (sla) {
      form.slaMetric = String(sla[0]);
      form.slaValue = String(sla[1]);
    }
    form.levelDuration = str(p.level_duration ?? p.duration);
  } else {
    const probe = (p.probe || {}) as Record<string, unknown>;
    const sla = Object.entries((probe.sla || {}) as Record<string, unknown>)[0];
    if (sla) {
      form.slaMetric = String(sla[0]);
      form.slaValue = String(sla[1]);
    }
    form.gradTo = str(probe.max_parallel);
    form.probeFrom = str(probe.from);
    form.probeRuns = str(probe.runs);
    form.duration = str(p.duration);
  }
  if (form.engine === "evalscope-perf") form.warmup = str(p.warmup_num);
  else {
    form.spawnRate = str(p.spawn_rate);
    form.arrival = str(p.arrival);
    form.jitter = str(p.jitter);
  }
  form.forceStopMinutes = str(p.force_stop_minutes);
  form.thresholds = (spec.tools as Record<string, unknown> | undefined)?.metric_thresholds
    ? JSON.stringify((spec.tools as Record<string, unknown>).metric_thresholds)
    : "";
  const target = spec.target;
  const hit = modelSources.value.find((s) => target?.profile && s.target.profile === target.profile);
  if (hit) {
    form.modelKey = hit.key;
  } else {
    form.modelKey = "__custom__";
    custom.baseUrl = target?.base_url || "";
    custom.modelName = target?.model || "";
    custom.keyEnv = target?.api_key_env || "";
  }
}

onMounted(async () => {
  await ensureLive();
  if (live.value) {
    const [ds, ms, vers] = await Promise.all([
      P.listPerfDatasets().catch(() => ({ count: 0, items: [] as PerfDataset[] })),
      F.loadModelSources(),
      F.listVersions().catch(() => ({ count: 0, items: [] as { version: string }[] })),
    ]);
    perfDatasets.value = ds.items;
    modelSources.value = ms;
    versions.value = vers.items.map((v) => v.version);
  } else {
    perfDatasets.value = mockPerfDatasets().items;
    modelSources.value = [
      { key: "common:deepseek-chat", label: "deepseek-chat（预制）", target: { profile: "deepseek-chat" } },
    ];
    versions.value = [];
  }
  if (isEdit.value && props.task) {
    fillSpec(props.task);
  } else {
    form.modelKey = modelSources.value[0]?.key ?? "__custom__";
    if (perfDatasets.value[0]) form.dataset = perfDatasets.value[0].name || perfDatasets.value[0].file;
  }
});

async function submit(runAfter = true): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    const { spec, name } = collectSpec();
    busy.value = true;
    if (isEdit.value && props.task) {
      // RISK: 网络 PATCH——pending 改首发配置 / 终态改完以新配置重跑
      const updated = await P.patchTask(props.task.id, { name: name || undefined, spec });
      toast(
        updated.status === "pending"
          ? `配置已保存：${updated.id.slice(0, 8)}（pending）——点「运行」以新配置首发`
          : `配置已保存：${updated.id.slice(0, 8)}——点「重试」以新配置再跑一轮`,
      );
    } else {
      // RISK: 网络 POST + run——真实压测（对外部端点发流量）
      const task = await P.createTask({ name: name || undefined, spec });
      if (runAfter) await P.runTask(task.id);
      toast(`压测已发起：${task.id.slice(0, 8)}（运行中，任务列表可查）`);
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
    <aside class="drawer drawer-xl">
      <div class="d-head">
        <div class="row">
          <h2>{{ isEdit ? `编辑压测配置 · ${(task?.id || "").slice(0, 8)}` : "新建压测任务" }}</h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">压测客户端不自研（evalscope-perf / locust）· aite 编排与统一入库 · TTFT/TPOT/ITL/吞吐分档</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>引擎与模式</b></div>
          <div class="chips-edit" style="margin-bottom: 10px">
            <span v-for="e in ENGINES" :key="e.key" class="chip" :class="{ on: form.engine === e.key }" style="cursor: pointer" @click="form.engine = e.key">{{ e.label }}</span>
          </div>
          <div class="chips-edit">
            <span v-for="m in MODES" :key="m.key" class="chip" :class="{ on: form.perfMode === m.key }" style="cursor: pointer" @click="form.perfMode = m.key">{{ m.label }}</span>
          </div>
          <div v-if="form.perfMode === 'probe'" class="hint" style="font-size: 11.5px; color: var(--tx3); margin-top: 8px">
            probe = SLA 下二分搜索最大并发（sla 指标集 fail-fast 校验；总预算 duration 看门狗到点截断收已完成轮）
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">2</span><b>基础</b><small>任务标识与被测对象</small></div>
          <div class="p-row">
            <span class="p-label">任务名称</span>
            <input v-model="form.name" class="in" placeholder="同域唯一（可留空自动）" style="max-width: 380px" />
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
              <input v-model="custom.baseUrl" class="in mono" placeholder="如 http://10.1.2.3:8000/v1" style="max-width: 380px" />
            </div>
            <div class="p-row">
              <span class="p-label">模型名称</span>
              <input v-model="custom.modelName" class="in mono" style="max-width: 300px" />
            </div>
            <div class="p-row">
              <span class="p-label">密钥变量名</span>
              <input v-model="custom.keyEnv" class="in mono" placeholder="api_key_env（可空）" style="max-width: 300px" />
            </div>
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">3</span><b>负载</b><small>数据集逐行取 prompt / 合成固定输入</small></div>
          <div class="chips-edit" style="margin-bottom: 10px">
            <span class="chip" :class="{ on: form.loadKind === 'dataset' }" style="cursor: pointer" @click="form.loadKind = 'dataset'">负载数据集</span>
            <span class="chip" :class="{ on: form.loadKind === 'synthetic' }" style="cursor: pointer" @click="form.loadKind = 'synthetic'">合成负载（固定输入）</span>
          </div>
          <template v-if="form.loadKind === 'dataset'">
            <div class="p-row">
              <span class="p-label">数据集<i class="req">*</i></span>
              <select v-model="form.dataset" class="in mono" style="max-width: 420px">
                <option value="">请选择…</option>
                <option v-for="d in perfDatasets" :key="d.file" :value="d.name || d.file">
                  {{ d.name || d.file }}（{{ d.stats?.count ?? "?" }} 条 · 共享 {{ d.stats?.shared_ratio ?? "—" }}）
                </option>
              </select>
            </div>
            <div class="p-row">
              <span class="p-label">max_tokens</span>
              <input v-model="form.maxTokens" class="in" placeholder="输出长度（区间采样手写数组进高级场景）" style="max-width: 320px" />
            </div>
          </template>
          <template v-else>
            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 14px; margin-left: 0">
              <div class="ns-field"><label>count<i class="req">*</i></label><input v-model="form.synCount" class="in" placeholder="生成条数" /></div>
              <div class="ns-field"><label>prompt_length</label><input v-model="form.synLen" class="in" placeholder="输入长度（可空）" /></div>
              <div class="ns-field"><label>max_tokens</label><input v-model="form.synOut" class="in" placeholder="输出长度" /></div>
            </div>
          </template>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">4</span><b>生成 / 采样参数</b><small>显式填写才透传</small></div>
          <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px 12px">
            <div class="ns-field"><label>temperature</label><input v-model="form.temperature" class="in" /></div>
            <div class="ns-field"><label>top_p</label><input v-model="form.topP" class="in" /></div>
            <div class="ns-field"><label>top_k</label><input v-model="form.topK" class="in" /></div>
            <div class="ns-field"><label>seed</label><input v-model="form.seed" class="in" /></div>
            <div class="ns-field"><label>min_tokens</label><input v-model="form.minTokens" class="in" /></div>
            <div class="ns-field"><label>frequency_penalty</label><input v-model="form.freqPenalty" class="in" /></div>
            <div class="ns-field"><label>repetition_penalty</label><input v-model="form.repPenalty" class="in" /></div>
            <div class="ns-field"><label>apply_chat_template</label>
              <select v-model="form.chatTemplate" class="in"><option value="">—</option><option value="true">true</option><option value="false">false</option></select>
            </div>
            <div class="ns-field" style="grid-column: span 2"><label>query_template</label><input v-model="form.queryTemplate" class="in" placeholder="{prompt} 模板（可空）" /></div>
            <div class="ns-field"><label>stop（逗号分隔）</label><input v-model="form.stop" class="in" /></div>
            <div class="ns-field"><label>tokenizer_path</label><input v-model="form.tokenizerPath" class="in" /></div>
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">5</span><b>压力（{{ form.perfMode }}）</b></div>
          <template v-if="form.perfMode === 'baseline'">
            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 14px">
              <div class="ns-field"><label>并发数<i class="req">*</i></label><input v-model="form.parallel" class="in" placeholder="如 8" /></div>
              <div class="ns-field"><label>QPS（开环限速）</label><input v-model="form.qps" class="in" placeholder="填则并发被忽略" /></div>
              <div class="ns-field"><label>duration 总时长（秒）</label><input v-model="form.duration" class="in" placeholder="如 300" /></div>
            </div>
          </template>
          <template v-else-if="form.perfMode === 'ramp'">
            <div class="chips-edit" style="margin-bottom: 10px">
              <span class="chip" :class="{ on: form.gradAxis === 'parallel' }" style="cursor: pointer" @click="form.gradAxis = 'parallel'">并发维度</span>
              <span class="chip" :class="{ on: form.gradAxis === 'rate' }" style="cursor: pointer" @click="form.gradAxis = 'rate'">QPS 维度（开环，仅 evalscope-perf）</span>
            </div>
            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 14px">
              <div class="ns-field"><label>最小{{ form.gradAxis === 'rate' ? 'QPS' : '并发' }}<i class="req">*</i></label><input v-model="form.gradFrom" class="in" /></div>
              <div class="ns-field"><label>最大{{ form.gradAxis === 'rate' ? 'QPS' : '并发' }}<i class="req">*</i></label><input v-model="form.gradTo" class="in" /></div>
              <div class="ns-field"><label>每档跨度<i class="req">*</i></label><input v-model="form.gradStep" class="in" /></div>
              <div class="ns-field"><label>SLA 指标</label><input v-model="form.slaMetric" class="in mono" placeholder="如 ttft_p95_ms" /></div>
              <div class="ns-field"><label>SLA 阈值</label><input v-model="form.slaValue" class="in" placeholder="逐档熔断（成对填写）" /></div>
              <div class="ns-field"><label>每档时长（秒）</label><input v-model="form.levelDuration" class="in" /></div>
            </div>
          </template>
          <template v-else-if="form.perfMode === 'probe'">
            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 14px">
              <div class="ns-field"><label>SLA 指标<i class="req">*</i></label><input v-model="form.slaMetric" class="in mono" placeholder="如 ttft_p95_ms" /></div>
              <div class="ns-field"><label>SLA 上限<i class="req">*</i></label><input v-model="form.slaValue" class="in" /></div>
              <div class="ns-field"><label>并发上界<i class="req">*</i></label><input v-model="form.gradTo" class="in" placeholder="max_parallel" /></div>
              <div class="ns-field"><label>搜索起点</label><input v-model="form.probeFrom" class="in" placeholder="from（可空）" /></div>
              <div class="ns-field"><label>每档重复</label><input v-model="form.probeRuns" class="in" placeholder="runs（可空）" /></div>
              <div class="ns-field"><label>总预算（秒）</label><input v-model="form.duration" class="in" placeholder="duration 看门狗" /></div>
            </div>
          </template>
          <template v-else>
            <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px 14px">
              <div class="ns-field"><label>并发数<i class="req">*</i></label><input v-model="form.parallel" class="in" /></div>
              <div class="ns-field"><label>duration 总时长（秒）<i class="req">*</i></label><input v-model="form.duration" class="in" placeholder="长稳窗口" /></div>
            </div>
          </template>
          <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 14px; margin-top: 10px">
            <div v-if="form.engine === 'evalscope-perf'" class="ns-field"><label>warmup_num</label><input v-model="form.warmup" class="in" /></div>
            <template v-else>
              <div class="ns-field"><label>spawn_rate（起压速率）</label><input v-model="form.spawnRate" class="in" /></div>
              <div class="ns-field"><label>arrival（到达模型）</label>
                <select v-model="form.arrival" class="in"><option value="">无</option><option value="constant">constant</option><option value="constant_pacing">constant_pacing</option></select>
              </div>
              <div class="ns-field"><label>jitter（到达抖动）</label><input v-model="form.jitter" class="in" /></div>
            </template>
            <div class="ns-field"><label>强制停止（分钟）</label><input v-model="form.forceStopMinutes" class="in" placeholder="到点杀树，未返回不计入" /></div>
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">6</span><b>阈值判定</b><small>JSON（可空 = 仅记录）</small></div>
          <textarea v-model="form.thresholds" class="in" rows="3" spellcheck="false" placeholder='如 {"ttft_p95_ms": 1500, "error_rate": 0.02}（性能绝对阈值换环境即失效，慎配）' />
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button v-if="isEdit" class="btn" :disabled="busy" @click="submit(false)">保存配置</button>
        <button class="btn primary" :disabled="busy" @click="submit(true)">{{ isEdit ? "保存并运行" : "启动压测" }}</button>
      </div>
    </aside>
  </div>
</template>
