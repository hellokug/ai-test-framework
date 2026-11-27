<script setup lang="ts">
/** 新建/编辑/复制压测抽屉（v2 表单，对齐 owner 5 点反馈）：
 * 基础（任务名/目标模型/版本）× 引擎与模式（baseline/ramp/probe/soak）
 * × 数据集（个人数据集 | 固定输出）+ 扩展参数（行式说明 + custom_json 兜底）
 * + 模式压力字段（行式，枚举走筛选框）+ 阈值判定低代码规则组（指标×op×值，
 * and/or/! 组合）。edit/copy 态原 spec 回填、未知键保留；copy 提交走 duplicate 真建副本再
 * PATCH（名字冲突时副本已按「· 副本」名留在列表）；旧 dict 阈值回填按方向表副本（LOWER_IS_BETTER）推断 op。 */
import { computed, onMounted, reactive, ref } from "vue";
import SelBox from "./SelBox.vue";
import ComboBox from "./ComboBox.vue";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import * as F from "../api/functional";
import { mockPerfDatasets } from "../data/mock";
import { toast } from "../stores/toast";
import {
  JOIN_OPTS,
  LOWER_IS_BETTER,
  PERF_METRICS,
  emptyRuleRow,
  emptySlaRow,
  type PerfSlaRow,
  type PerfThresholdRuleRow,
} from "../utils/perfMetrics";
import type { ModelSource, PerfDataset, PerfThresholdRule, Task, TaskSpec, TargetSpec } from "../types";

/** 抽屉数据源最小面：Task（任务列表）与 PerfScript（脚本库快照）都满足——
 * fillSpec/提交链路只读 id/name/spec，不读 status 等任务态字段 */
type PerfFormSource = Pick<Task, "id" | "name" | "spec">;

const props = defineProps<{ mode: "new" | "edit" | "copy"; task?: PerfFormSource | null;
  /** 保存目标：task = 压测任务（缺省，任务列表口径）；script = 脚本库 spec 快照 */
  target?: "task" | "script";
  /** new 态预填（脚本库「发起压测」：按脚本 spec 打底；edit/copy 态忽略） */
  prefill?: PerfFormSource | null }>();
const emit = defineEmits<{ close: []; saved: [] }>();

const ENGINES = [
  { key: "evalscope-perf", label: "evalscope-perf（LLM 原生指标）" },
  { key: "locust", label: "locust（通用 HTTP/分布式备选）" },
] as const;
const MODES = [
  { key: "baseline", label: "基准（固定并发）" },
  { key: "ramp", label: "爬坡（from→to 梯度）" },
  { key: "probe", label: "摸高（SLA 二分）" },
  { key: "soak", label: "长稳（duration 驱动）" },
] as const;
/** 规则行下拉选项（SelBox 用；v-model 值与后端 perf_common op/join 词汇一致，
 * JOIN_OPTS 自 perfMetrics 导入——阈值/SLA 行共用） */
const OP_OPTS = [
  { value: ">=", label: "≥（大于等于）" },
  { value: "<", label: "＜（小于）" },
];
/** 指标候补（ComboBox 用；自由手填自定义键始终允许） */
const METRIC_OPTS = PERF_METRICS.map((m) => ({ value: m.k, label: m.label }));

const busy = ref(false);
const perfDatasets = ref<PerfDataset[]>([]);
const modelSources = ref<ModelSource[]>([]);
const versions = ref<string[]>([]);

const form = reactive({
  engine: "evalscope-perf",
  perfMode: "baseline",
  name: "",
  modelKey: "",
  version: "",
  // 数据集（个人数据集 | 固定输出）
  loadKind: "dataset" as "dataset" | "synthetic",
  dataset: "",
  maxTokens: "",
  synCount: "",
  synLen: "",
  synOut: "",
  // 扩展参数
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
  customJson: "",
  // 阈值判定低代码规则行
  ruleRows: [emptyRuleRow()] as PerfThresholdRuleRow[],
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
  // 爬坡/QPS 爬坡的 SLA 判据规则行（probe 摸高仍用上面的 slaMetric/slaValue 上限对）
  slaRows: [emptySlaRow()] as PerfSlaRow[],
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
});
const custom = reactive({ baseUrl: "", modelName: "", keyEnv: "" });

const isEditState = computed(() => props.mode !== "new"); // edit/copy mount 时按源任务 spec 打底回填
const isEdit = computed(() => props.mode === "edit");
const isCopy = computed(() => props.mode === "copy");
const isScript = computed(() => props.target === "script"); // 脚本库入口：保存落 /perf/scripts 快照，无运行按钮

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

/** 阈值规则行 → spec 列表形状（后端 aite/tools/perf_common.validate_metric_rules
 * 同构校验前置）；join = 本行与下一行的连接符（末行不编译），not 即「!」 */
function compileRules(): PerfThresholdRule[] {
  const out: PerfThresholdRule[] = [];
  form.ruleRows.forEach((r, idx) => {
    const metric = r.metric.trim();
    const raw = r.value.trim();
    if (!metric && !raw) return; // 空行跳过
    if (!metric || !raw) throw new Error(`阈值规则第 ${idx + 1} 行：指标与阈值需成对填写`);
    const value = Number(raw);
    if (Number.isNaN(value)) throw new Error(`阈值规则第 ${idx + 1} 行阈值须为数字：${raw}`);
    const rule: PerfThresholdRule = { metric, op: r.op, value };
    if (r.not) rule.not = true;
    if (idx < form.ruleRows.length - 1) rule.join = r.join;
    out.push(rule);
  });
  return out;
}

/** SLA 规则行 → spec 列表形状（后端 aite/tools/perf_common.resolve_sla 同构
 * 校验前置）；join = 本行与下一行的连接符（末行不编译），行间 and/or 左结合
 * ——组合规才继续升档；全空行 = 不配（跑满全部档） */
function compileSla(): PerfThresholdRule[] {
  const out: PerfThresholdRule[] = [];
  form.slaRows.forEach((r, idx) => {
    const metric = r.metric.trim();
    const raw = r.value.trim();
    if (!metric && !raw) return; // 空行跳过
    if (!metric || !raw) throw new Error(`SLA 规则第 ${idx + 1} 行：指标与阈值需成对填写（不配请整行留空）`);
    const value = Number(raw);
    if (Number.isNaN(value) || value <= 0) throw new Error(`SLA 规则第 ${idx + 1} 行阈值须为正数：${raw}`);
    const rule: PerfThresholdRule = { metric, op: r.op, value };
    if (idx < form.slaRows.length - 1) rule.join = r.join; // RISK: join 语义=本行连下一行，末行不写（与阈值行同构，后端折叠读上一行 join）
    out.push(rule);
  });
  return out;
}

const rulesPreview = computed(() => {
  const rows = form.ruleRows.filter((r) => r.metric.trim() || r.value.trim());
  if (!rows.length) return "";
  return JSON.stringify(rows.map((r) => {
    const v = Number(r.value);
    const rule: Record<string, unknown> = {
      metric: r.metric.trim(),
      op: r.op,
      value: r.value.trim() !== "" && !Number.isNaN(v) ? v : r.value.trim(),
    };
    if (r.not) rule.not = true;
    if (r.join === "or") rule.join = "or"; // 预览省略默认 and
    return rule;
  }));
});

function collectSpec(): { spec: TaskSpec; name: string } {
  const perf: Record<string, unknown> = {};
  perf.mode = form.perfMode;   // 模式自描述：后端 mode 分派依赖——曾因缺 mode 全场静默按并发 1 空跑
  if (form.loadKind === "dataset") {
    if (!form.dataset) throw new Error("请选择个人数据集（或切「固定输出」）");
    perf.dataset = form.dataset;
    const mt = num(form.maxTokens, "max_tokens（输出长度，区间采样手写数组进 custom_json 场景）");
    if (mt !== undefined) perf.max_tokens = mt;
  } else {
    const count = num(form.synCount, "生成条数 count");
    if (count === undefined) throw new Error("固定输出需填生成条数（count）");
    const len = num(form.synLen, "输入长度 prompt_length");
    perf.synthetic = { count, ...(len !== undefined ? { prompt_length: len } : {}) };
    const out = num(form.synOut, "输出长度 max_tokens");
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
  if (form.customJson.trim()) {
    let parsed: unknown;
    try {
      parsed = JSON.parse(form.customJson);
    } catch (e) {
      throw new Error(`custom_json 不是合法 JSON：${(e as Error).message}`);
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("custom_json 须为 JSON 对象（键值兜底透传）");
    }
    perf.custom_json = parsed;
  }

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
    const sla = compileSla();
    if (sla.length) grad.sla = sla;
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
  if (form.version.trim()) spec.version = form.version.trim();
  const rules = compileRules();
  if (rules.length) spec.tools = { metric_thresholds: rules };
  return { spec, name: form.name.trim() };
}

function fillSpec(t: PerfFormSource): void {
  const spec = t.spec || {};
  const p = (spec.perf || {}) as Record<string, unknown>;
  form.name = t.name || "";
  form.version = String(spec.version || "");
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
  form.customJson = p.custom_json !== undefined ? JSON.stringify(p.custom_json) : "";
  // 阈值判定：列表形状（低代码规则）直接回填；旧 dict 数值形状按方向表副本
  // 推断 op 转 AND 规则行（近似同判：各指标独立达标 → 全部 AND）
  const mt = (spec.tools as Record<string, unknown> | undefined)?.metric_thresholds;
  if (Array.isArray(mt)) {
    form.ruleRows = mt.map((raw) => {
      const r = (raw || {}) as Record<string, unknown>;
      return {
        metric: String(r.metric ?? ""),
        op: r.op === ">=" ? (">=" as const) : ("<" as const),
        value: String(r.value ?? ""),
        not: !!r.not,
        join: r.join === "or" ? ("or" as const) : ("and" as const),
      };
    });
  } else if (mt && typeof mt === "object") {
    form.ruleRows = Object.entries(mt as Record<string, number>).map(([k, v]) => ({
      metric: k,
      op: LOWER_IS_BETTER.has(k) ? ("<" as const) : (">=" as const),
      value: String(v),
      not: false,
      join: "and" as const,
    }));
  } else {
    form.ruleRows = [emptyRuleRow()];
  }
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
    // SLA 规则行回填：列表形状直转（join：or 保留，其余含缺省归一 and）；
    // 旧 {指标: 阈值} dict 按方向表副本推断 op
    const rawSla = carrier.sla as unknown;
    form.slaRows = Array.isArray(rawSla)
      ? (rawSla as PerfThresholdRule[]).map((r) => ({
          metric: String(r?.metric ?? ""),
          op: r?.op === ">=" ? (">=" as const) : ("<" as const),
          value: String(r?.value ?? ""),
          join: r?.join === "or" ? ("or" as const) : ("and" as const), // RISK: 双形状兼容——缺省/非法 join 归一 and（旧任务 spec 无 join 字段）
        }))
      : rawSla && typeof rawSla === "object"
        ? Object.entries(rawSla as Record<string, number>).map(([k, v]) => ({
            metric: k,
            op: LOWER_IS_BETTER.has(k) ? ("<" as const) : (">=" as const),
            value: String(v),
            join: "and" as const,
          }))
        : [emptySlaRow()];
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

async function createVersionInline(): Promise<void> {
  const version = (prompt("输入版本号（如 v1.3.0）：") || "").trim();
  if (!version) return;
  try {
    await F.createVersion(version);
    versions.value = [version, ...versions.value.filter((v) => v !== version)];
    form.version = version;
    toast(`版本已创建：${version}（「公共 · 版本管理」页可管理）`);
  } catch (err) {
    toast(`创建版本失败：${(err as Error).message}`, true);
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
  if (isEditState.value && props.task) {
    fillSpec(props.task);
    // copy 态源任务名打底 +「· 副本」后缀（与后端 duplicate 默认名同款，PATCH 时覆盖副本名）
    if (isCopy.value) form.name = `${props.task.name || "任务"} · 副本`;
  } else if (props.prefill) {
    // 脚本库「发起压测」预填：按脚本 spec 打底回填，任务名以脚本名打底（可改）
    fillSpec(props.prefill);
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
    if (isScript.value && !name.trim()) {
      toast("脚本名称必填（脚本库内唯一）", true);
      return;
    }
    busy.value = true;
    if (isScript.value) {
      // 脚本库目标：只保存 spec 快照，不发起运行；409 同名由后端校验、toast 报错
      if (isEdit.value && props.task) {
        // RISK: 网络 PATCH——编辑脚本整包覆盖 name+spec
        await P.patchPerfScript(props.task.id, { name, spec });
        toast(`脚本已保存：${name}`);
      } else {
        // copy/new 同走 create（copy = 预填源脚本 + 「· 副本」名落新快照）
        const s = await P.createPerfScript({ name, spec });
        toast(`脚本已保存：${s.name}（${s.id.slice(0, 8)}）`);
      }
    } else if (isCopy.value && props.task) {
      // RISK: 网络 duplicate + PATCH——副本真建后才写表单改动；409 名字冲突时副本
      // 已按「· 副本」名留在列表（不静默回滚），修正后到编辑里重存即补写
      const nt = await P.duplicateTask(props.task.id);
      await P.patchTask(nt.id, { name: name || undefined, spec });
      if (runAfter) await P.runTask(nt.id);
      toast(`已复制为「${name}」（${nt.id.slice(0, 8)}，pending）`);
    } else if (isEdit.value && props.task) {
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
    toast(`${isScript.value ? "保存失败" : "发起失败"}：${(err as Error).message}`, true);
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
          <h2>{{ isScript
            ? (isCopy ? `复制脚本 · ${(task?.id || "").slice(0, 8)}` : isEdit ? `编辑脚本 · ${(task?.id || "").slice(0, 8)}` : "新建脚本")
            : (isCopy ? `复制压测任务 · ${(task?.id || "").slice(0, 8)}` : isEdit ? `编辑压测配置 · ${(task?.id || "").slice(0, 8)}` : "新建压测任务") }}</h2>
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
            <span class="p-label">{{ isScript ? "脚本名称" : "任务名称" }}</span>
            <input v-model="form.name" class="in" :placeholder="isScript ? '脚本库内唯一，必填（重复保存 409）' : '同域唯一（可留空自动）'" style="max-width: 380px" />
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
          <div class="p-row">
            <span class="p-label">版本<i class="q" title="被测版本号标注（进 spec.version，跨域共享的版本注册表；留空不标注）">?</i></span>
            <div class="keyrow">
              <select v-model="form.version" class="in" style="max-width: 300px">
                <option value="">—（不标注版本）</option>
                <option v-for="v in versions" :key="v" :value="v">{{ v }}</option>
              </select>
              <button class="btn sm" type="button" title="就地创建到全局版本管理" @click="createVersionInline">＋ 新版本</button>
            </div>
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">3</span><b>数据集</b><small>个人数据集逐行取 prompt / 固定输出（可复现曲线）</small></div>
          <div class="chips-edit" style="margin-bottom: 10px">
            <span class="chip" :class="{ on: form.loadKind === 'dataset' }" style="cursor: pointer" @click="form.loadKind = 'dataset'">个人数据集</span>
            <span class="chip" :class="{ on: form.loadKind === 'synthetic' }" style="cursor: pointer" @click="form.loadKind = 'synthetic'">固定输出</span>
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
            <div class="hint" style="font-size: 11.5px; color: var(--tx3)">
              列表来自「压测数据集」页生成/上传的个人数据集（逐行取 prompt 打流）
            </div>
            <div class="p-row">
              <span class="p-label">输出长度<i class="q" title="max_tokens：标量 = 定长输出；留空 = 端点缺省">?</i></span>
              <input v-model="form.maxTokens" class="in" placeholder="max_tokens（可空）" style="max-width: 320px" />
            </div>
          </template>
          <template v-else>
            <div class="p-row">
              <span class="p-label">生成条数<i class="req">*</i></span>
              <input v-model="form.synCount" class="in" placeholder="count：合成固定输入条数" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">输入长度<i class="q" title="prompt_length：合成 prompt 的目标字符长度（可空 = 内置骨架默认）">?</i></span>
              <input v-model="form.synLen" class="in" placeholder="prompt_length（可空）" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">输出长度<i class="q" title="max_tokens：标量 = 定长输出；留空 = 端点缺省">?</i></span>
              <input v-model="form.synOut" class="in" placeholder="max_tokens（可空）" style="max-width: 220px" />
            </div>
            <div class="hint" style="font-size: 11.5px; color: var(--tx3)">
              固定输出 = 确定性合成固定输入 + 输出定长——输入一致则输出分布一致，曲线可比
            </div>
          </template>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">4</span><b>扩展参数</b><small>逐行显式填写才透传（留空 = 端点缺省）</small></div>
          <div class="p-row">
            <span class="p-label">temperature<i class="q" title="采样温度 0~2，越高越随机">?</i></span>
            <input v-model="form.temperature" class="in" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">top_p<i class="q" title="核采样概率质量 0~1（只保留累计概率前 top_p 的候选）">?</i></span>
            <input v-model="form.topP" class="in" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">top_k<i class="q" title="top-k 采样候选数（整数）">?</i></span>
            <input v-model="form.topK" class="in" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">seed<i class="q" title="随机种子，固定后同负载结果可复现">?</i></span>
            <input v-model="form.seed" class="in" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">min_tokens<i class="q" title="最少生成 token 数（防短输出）">?</i></span>
            <input v-model="form.minTokens" class="in" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">frequency_penalty<i class="q" title="频率惩罚 -2~2，越高越抑制已出现的 token">?</i></span>
            <input v-model="form.freqPenalty" class="in" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">repetition_penalty<i class="q" title="重复惩罚 >1 抑制重复（常见 1.0~1.3）">?</i></span>
            <input v-model="form.repPenalty" class="in" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">apply_chat_template<i class="q" title="是否套用端点对话模板（chat 与 completions 端点二选一）">?</i></span>
            <select v-model="form.chatTemplate" class="in" style="max-width: 300px"><option value="">—</option><option value="true">true</option><option value="false">false</option></select>
          </div>
          <div class="p-row">
            <span class="p-label">query_template<i class="q" title="请求体 JSON 模板，messages 由负载填充，支持 @file 引用文件">?</i></span>
            <input v-model="form.queryTemplate" class="in mono" placeholder="{prompt} 模板（可空）" style="max-width: 420px" />
          </div>
          <div class="p-row">
            <span class="p-label">stop<i class="q" title="停止词，逗号分隔，命中即截断输出">?</i></span>
            <input v-model="form.stop" class="in" placeholder="逗号分隔（可空）" style="max-width: 300px" />
          </div>
          <div class="p-row">
            <span class="p-label">tokenizer_path<i class="q" title="分词器路径（按真实 token 数过滤输入长度）">?</i></span>
            <input v-model="form.tokenizerPath" class="in mono" style="max-width: 420px" />
          </div>
          <div class="p-row">
            <span class="p-label">custom_json<i class="q" title="兜底透传：evalscope-perf 按键展开为 CLI 参数（snake_case 键，如 {&quot;ignore_eos&quot;: true}，同键覆盖上方显式参数）；locust 合并进请求体 extra_body。可空">?</i></span>
            <textarea v-model="form.customJson" class="in mono" rows="2" spellcheck="false" placeholder='JSON 对象兜底，如 {"ignore_eos": true, "min_tokens": 8}' style="max-width: 420px" />
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">5</span><b>压力（{{ form.perfMode }}）</b><small>每项一行 · 枚举走筛选框</small></div>
          <template v-if="form.perfMode === 'baseline'">
            <div class="p-row">
              <span class="p-label">并发数<i class="req">*</i><i class="q" title="固定并发基准（--parallel）">?</i></span>
              <input v-model="form.parallel" class="in" placeholder="如 8" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">QPS<i class="q" title="开环限速（--rate）：填写则并发数被忽略">?</i></span>
              <input v-model="form.qps" class="in" placeholder="开环限速（填则并发被忽略）" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">duration 总时长（秒）<i class="q" title="整场压测总时长，多档梯度自动均分">?</i></span>
              <input v-model="form.duration" class="in" placeholder="如 300" style="max-width: 220px" />
            </div>
          </template>
          <template v-else-if="form.perfMode === 'ramp'">
            <div class="chips-edit" style="margin-bottom: 10px">
              <span class="chip" :class="{ on: form.gradAxis === 'parallel' }" style="cursor: pointer" @click="form.gradAxis = 'parallel'">并发维度</span>
              <span class="chip" :class="{ on: form.gradAxis === 'rate' }" style="cursor: pointer" @click="form.gradAxis = 'rate'">QPS 维度（开环，仅 evalscope-perf）</span>
            </div>
            <div class="p-row">
              <span class="p-label">最小{{ form.gradAxis === 'rate' ? 'QPS' : '并发' }}<i class="req">*</i></span>
              <input v-model="form.gradFrom" class="in" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">最大{{ form.gradAxis === 'rate' ? 'QPS' : '并发' }}<i class="req">*</i></span>
              <input v-model="form.gradTo" class="in" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">每档跨度<i class="req">*</i><i class="q" title="档位自动展开：from 起、每档加 step，直到 to">?</i></span>
              <input v-model="form.gradStep" class="in" style="max-width: 220px" />
            </div>
            <div v-for="(r, i) in form.slaRows" :key="i" class="p-row" style="gap: 8px; flex-wrap: wrap; align-items: center">
              <span class="p-label" style="min-width: 88px">
                <SelBox v-if="i > 0" v-model="form.slaRows[i - 1].join" :options="JOIN_OPTS" width="84px" title="本条与上一条的连接符" />
                <template v-else>SLA 判据<i class="q" title="逐档收口判定，首次违反即停（不再升档）；行间 and/or 组合（左结合，缺省 AND）——组合规才继续升档；不配则跑满全部档位">?</i></template>
              </span>
              <ComboBox v-model="r.metric" :options="METRIC_OPTS" placeholder="指标（如 ttft_p95_ms）" width="200px" />
              <SelBox v-model="r.op" :options="OP_OPTS" width="132px" />
              <input v-model="r.value" class="in" placeholder="阈值" style="width: 120px" />
              <span class="op" title="删除该行" style="cursor: pointer" @click="form.slaRows.splice(i, 1)">✕</span>
            </div>
            <div class="p-row">
              <span class="p-label"></span>
              <button class="btn sm" type="button" @click="form.slaRows.push(emptySlaRow())">＋ 添加指标</button>
              <span class="hint" style="font-size: 11px; color: var(--tx3)">逐档熔断 · and / or 组合 · 留空跑满全部档</span>
            </div>
            <div class="p-row">
              <span class="p-label">每档时长（秒）</span>
              <input v-model="form.levelDuration" class="in" placeholder="level_duration（可空）" style="max-width: 220px" />
            </div>
          </template>
          <template v-else-if="form.perfMode === 'probe'">
            <div class="p-row">
              <span class="p-label">SLA 指标<i class="req">*</i><i class="q" title="二分搜索的合规约束（引擎按上限 AND 组判）">?</i></span>
              <ComboBox v-model="form.slaMetric" :options="METRIC_OPTS" placeholder="选择或手填，如 ttft_p95_ms" width="300px" />
            </div>
            <div class="p-row">
              <span class="p-label">SLA 上限<i class="req">*</i></span>
              <input v-model="form.slaValue" class="in" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">并发上界<i class="req">*</i><i class="q" title="max_parallel：二分搜索的并发上限">?</i></span>
              <input v-model="form.gradTo" class="in" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">搜索起点<i class="q" title="probe.from（可空，缺省从 1 起）">?</i></span>
              <input v-model="form.probeFrom" class="in" placeholder="from（可空）" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">每档重复<i class="q" title="probe.runs：每档采样轮数（可空）">?</i></span>
              <input v-model="form.probeRuns" class="in" placeholder="runs（可空）" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">总预算（秒）<i class="q" title="duration 看门狗：到点截断，收已完成轮（不报错）">?</i></span>
              <input v-model="form.duration" class="in" placeholder="duration 看门狗" style="max-width: 220px" />
            </div>
          </template>
          <template v-else>
            <div class="p-row">
              <span class="p-label">并发数<i class="req">*</i></span>
              <input v-model="form.parallel" class="in" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">duration 总时长（秒）<i class="req">*</i><i class="q" title="长稳窗口总时长">?</i></span>
              <input v-model="form.duration" class="in" placeholder="长稳窗口" style="max-width: 220px" />
            </div>
          </template>
          <div v-if="form.engine === 'evalscope-perf'" class="p-row" style="margin-top: 10px">
            <span class="p-label">warmup_num<i class="q" title="预热请求数，不计入统计（summary/分位/db 均排除）；支持小数比例（0.1 = number 的 10%）。开局冷启动尖峰污染 TTFT 统计与 SLA 判定时用它排除">?</i></span>
            <input v-model="form.warmup" class="in" style="max-width: 220px" />
          </div>
          <template v-else>
            <div class="p-row" style="margin-top: 10px">
              <span class="p-label">spawn_rate<i class="q" title="每秒拉起用户数（缺省瞬时拉满）">?</i></span>
              <input v-model="form.spawnRate" class="in" style="max-width: 220px" />
            </div>
            <div class="p-row">
              <span class="p-label">arrival<i class="q" title="到达模型：constant / constant_pacing（全局节拍器接管限速，并发退化为在途上限）">?</i></span>
              <select v-model="form.arrival" class="in" style="max-width: 220px"><option value="">无</option><option value="constant">constant</option><option value="constant_pacing">constant_pacing</option></select>
            </div>
            <div class="p-row">
              <span class="p-label">jitter<i class="q" title="到达抖动秒数（每请求前随机等待，打散同步波次）">?</i></span>
              <input v-model="form.jitter" class="in" style="max-width: 220px" />
            </div>
          </template>
          <div class="p-row">
            <span class="p-label">强制停止（分钟）<i class="q" title="到点杀进程树；未返回请求不计入统计">?</i></span>
            <input v-model="form.forceStopMinutes" class="in" placeholder="到点杀树，未返回不计入" style="max-width: 220px" />
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">6</span><b>阈值判定</b><small>低代码规则组 · and / or / ! 组合（可空 = 仅记录不判定）</small></div>
          <div v-for="(r, i) in form.ruleRows" :key="i" class="p-row" style="gap: 8px; flex-wrap: wrap; align-items: center">
            <span class="p-label" style="min-width: 72px">
              <SelBox v-if="i > 0" v-model="form.ruleRows[i - 1].join" :options="JOIN_OPTS" width="84px" title="本条与上一条的连接符" />
              <template v-else>当</template>
            </span>
            <span class="chip" :class="{ on: r.not }" style="cursor: pointer" title="取反该条（!）" @click="r.not = !r.not">!</span>
            <ComboBox v-model="r.metric" :options="METRIC_OPTS" placeholder="指标（如 ttft_p95_ms）" width="220px" />
            <SelBox v-model="r.op" :options="OP_OPTS" width="132px" />
            <input v-model="r.value" class="in" placeholder="阈值" style="width: 130px" />
            <span class="op" title="删除该行" style="cursor: pointer" @click="form.ruleRows.splice(i, 1)">✕</span>
          </div>
          <div style="margin-top: 10px; display: flex; gap: 12px; align-items: center; flex-wrap: wrap">
            <button class="btn sm" type="button" @click="form.ruleRows.push(emptyRuleRow())">＋ 添加指标</button>
            <span class="hint mono" style="font-size: 11px; color: var(--tx3)">{{ rulesPreview || "未配置规则 = 仅记录不判定；缺指标的整组记「未判定」" }}</span>
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <template v-if="isScript">
          <!-- 脚本库目标：只保存快照，无运行按钮 -->
          <button class="btn primary" :disabled="busy" @click="submit(false)">{{ isCopy ? "保存副本" : "保存脚本" }}</button>
        </template>
        <template v-else>
          <button v-if="isEditState" class="btn" :disabled="busy" @click="submit(false)">{{ isCopy ? "创建副本" : "保存配置" }}</button>
          <button class="btn primary" :disabled="busy" @click="submit(true)">{{ isCopy ? "创建并运行" : isEdit ? "保存并运行" : "启动压测" }}</button>
        </template>
      </div>
    </aside>
  </div>
</template>

<style scoped>
/* 本抽屉 label 均为「文本 + 图标」单行结构，压成 row：红星/问号不再掉到文字下一行 */
.p-label {
  flex-direction: row;
  align-items: baseline;
  gap: 4px;
}
/* 参数/字段行内「?」悬浮说明徽标（title 属性承载文案） */
.q {
  cursor: help;
  font-style: normal;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  border: 1px solid var(--line2);
  border-radius: 50%;
  font-size: 10px;
  line-height: 1;
  color: var(--tx3);
  transition: color 0.15s, border-color 0.15s;
}
.q:hover {
  color: var(--ac);
  border-color: var(--ac);
}
</style>
