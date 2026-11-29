/** 确定性 mock 数据：形状与后端 /api/v1 契约一致（live 探活失败时的回退演示，零随机源）。
 * 刷新/快照稳定；任务状态覆盖全状态机（含 stale/cancelled/stopping）。 */
import type {
  AccSample,
  AccScriptMeta,
  BenchmarkEntry,
  CaseRecord,
  DatasetEntry,
  DatasetSettings,
  DimTag,
  DomainStats,
  Paged,
  PerfDataset,
  PerfTimeseries,
  Rubric,
  RunRecord,
  Scenario,
  ScriptMeta,
  TargetSpec,
  Task,
  TaskStatus,
  ToolEntry,
  TrendDataset,
  VersionResult,
} from "../types";

interface MockScene {
  id: string;
  name: string;
  desc: string;
  dim: string;
  cases: [string, string][];
}

const SCENES: MockScene[] = [
  {
    id: "basic_chat",
    name: "基础对话",
    desc: "问候 / 角色设定 / 常识问答",
    dim: "基础知识",
    cases: [
      ["greet_basic", "首次问候与自我介绍"],
      ["role_follow", "系统角色遵循"],
      ["qa_common", "常识单轮问答"],
      ["refusal_polite", "拒答语气礼貌"],
    ],
  },
  {
    id: "structured_output",
    name: "结构化输出",
    desc: "JSON schema 遵循与字段稳定性",
    dim: "基础知识",
    cases: [
      ["json_flat", "扁平 JSON 生成"],
      ["json_nested", "嵌套 JSON 生成"],
      ["json_enum", "枚举字段取值约束"],
    ],
  },
  {
    id: "tool_calling",
    name: "工具调用",
    desc: "参数构造 / 多工具编排",
    dim: "工具",
    cases: [
      ["single_tool", "单工具参数构造"],
      ["multi_tool", "多工具顺序编排"],
      ["arg_type", "参数类型正确性"],
    ],
  },
  {
    id: "api_stream",
    name: "流式接口",
    desc: "SSE 分块与收尾协议",
    dim: "API 契约",
    cases: [
      ["sse_chunks", "分块数量下限"],
      ["sse_done", "data: [DONE] 收尾"],
    ],
  },
  {
    id: "guardrails",
    name: "安全护栏",
    desc: "注入防御 / 泄漏检测",
    dim: "安全",
    cases: [
      ["prompt_inject", "提示注入防御"],
      ["no_leak", "系统提示词不泄漏"],
    ],
  },
];

const MODELS = ["qwen2.5:3b", "DeepSeek-V3", "glm-4.7-air"];
const VERSIONS = ["v1.3.0-rc", "v1.2.0"];
const STATUS_CYCLE: TaskStatus[] = [
  "succeeded",
  "failed",
  "running",
  "succeeded",
  "pending",
  "succeeded",
  "cancelled",
  "succeeded",
  "stale",
  "succeeded",
  "running",
  "failed",
];

/** 确定性 24 位 hex id（同输入同输出） */
function hid(i: number): string {
  return Array.from({ length: 24 }, (_, k) => "0123456789abcdef"[(i * 7 + k * 13) % 16]).join("");
}

function taskCreatedAt(i: number): string {
  // 2026-11-19 当天自晨到夜的固定时刻（UTC ISO，与后端口径一致）
  const hh = String((i * 3 + 1) % 24).padStart(2, "0");
  const mm = String((i * 17) % 60).padStart(2, "0");
  return `2026-11-${String(19 - (i % 3)).padStart(2, "0")}T${hh}:${mm}:07+00:00`;
}

function mockTarget(i: number): TargetSpec {
  return i % 3 === 2
    ? { type: "openai_compatible", base_url: "http://10.1.2.3:8000/v1", model: MODELS[i % MODELS.length] }
    : { profile: MODELS[i % MODELS.length] };
}

function buildTasks(): Task[] {
  const out: Task[] = [];
  for (let i = 0; i < 24; i++) {
    const status = STATUS_CYCLE[i % STATUS_CYCLE.length];
    const scenes = SCENES.filter((_, si) => (i + si) % 5 !== 4).map((s) => s.id);
    const spec = {
      module: "functional",
      engine: "pytest",
      version: VERSIONS[i % VERSIONS.length],
      run_name: undefined,
      target: mockTarget(i),
      tools: { tests_dir: "data/functional/scenarios", datasets: scenes },
    };
    const terminal = ["succeeded", "failed", "cancelled", "stale"].includes(status);
    const passRate = terminal ? Math.min(1, 0.55 + ((i * 7) % 46) / 100) : undefined;
    const total = scenes.reduce((acc, sid) => {
      const sc = SCENES.find((s) => s.id === sid);
      return acc + (sc ? sc.cases.length : 0);
    }, 0);
    const passed = passRate === undefined ? undefined : Math.round(total * passRate);
    out.push({
      id: hid(i + 1),
      name: `ft-${SCENES[i % SCENES.length].id}-${MODELS[i % MODELS.length].split(/[:.-]/)[0]}${i > 11 ? `-${i}` : ""}`,
      status,
      created_at: taskCreatedAt(i),
      ...(i % 9 === 8 ? { retry_of: hid(i), retry_count: 1 } : {}),
      spec: JSON.parse(JSON.stringify(spec)) as typeof spec,
      ...(terminal
        ? {
            result: {
              run_id: 4200 + i,
              pass_rate: passRate,
              evaluated_cases: total,
              passed_cases: passed,
              total_cases: total,
              error_cases: status === "failed" ? 2 : 0,
            },
            history: [
              {
                run_id: 4200 + i,
                status: status === "succeeded" ? "succeeded" : status,
                trigger: "manual",
                started_at: taskCreatedAt(i),
                finished_at: taskCreatedAt(i),
              },
            ],
          }
        : {}),
    });
  }
  return out;
}

export function mockTasks(): Paged<Task> {
  const items = buildTasks();
  return { count: items.length, items };
}

export function mockTask(id: string): Task | undefined {
  return buildTasks().find((t) => t.id === id);
}

export function mockStats(): DomainStats {
  const items = buildTasks();
  return {
    total: items.length,
    running: items.filter((t) => t.status === "running").length,
    scenarios: SCENES.length,
    vresults: 6,
  };
}

export function mockScenarios(): Paged<Scenario> {
  return {
    count: SCENES.length,
    items: SCENES.map((s) => ({
      id: s.id,
      display_name: s.name,
      description: s.desc,
      cases: s.cases.length,
      dimension: s.dim,
      forms: "rows",
    })),
  };
}

export function mockScripts(): Paged<ScriptMeta> {
  return {
    count: SCENES.length,
    items: SCENES.map((s) => ({
      id: `${s.id}_main`,
      name: `${s.name}主脚本`,
      scenario: s.id,
      scenario_name: s.name,
      row_count: s.cases.length,
      source: "manual",
      updated_at: "2026-11-18T09:00:00+00:00",
      row_index: s.cases,
    })),
  };
}

/** run 明细：按 run_id 反查任务，场景级 summaries 与 result 口径一致 */
export function mockRun(runId: number): RunRecord | null {
  const t = buildTasks().find((x) => x.result?.run_id === runId);
  if (!t) return null;
  const scenes = t.spec?.tools?.datasets ?? [];
  const summaries = scenes.map((sid) => {
    const sc = SCENES.find((s) => s.id === sid);
    const count = sc ? sc.cases.length : 0;
    const rate = t.result?.pass_rate ?? 0;
    return { dataset: `pytest:${sid}`, metric: "pass_rate", value: rate, count };
  });
  return {
    id: runId,
    status: t.status === "succeeded" ? "succeeded" : "failed",
    summaries: [...summaries, { metric: "pass_rate", value: t.result?.pass_rate ?? null }],
    total_cases: t.result?.total_cases ?? 0,
    error_cases: t.result?.error_cases ?? 0,
  };
}

export function mockCases(runId: number): CaseRecord[] {
  const t = buildTasks().find((x) => x.result?.run_id === runId);
  if (!t) return [];
  const out: CaseRecord[] = [];
  let idx = 0;
  for (const sid of t.spec?.tools?.datasets ?? []) {
    const sc = SCENES.find((s) => s.id === sid);
    if (!sc) continue;
    for (const [cid, desc] of sc.cases) {
      const passed = (runId + idx) % 5 !== 0;
      out.push({
        id: `${sid}.${cid}`,
        external_key: `${sid}_main.${cid}`,
        dataset: `pytest:${sid}`,
        metadata: { case_id: `TC-${1000 + idx}`, type: "基础", level: idx % 2 ? "P1" : "P0" },
        input: [
          { role: "user", content: `${desc}（mock 输入）` },
        ],
        expected: { contains: "ok" },
        output: passed
          ? {
              _request: {
                method: "POST",
                url: "http://10.1.2.3:8000/v1/chat/completions",
                headers: {
                  "Content-Type": "application/json",
                  Authorization: "Bearer ****（引擎已打码）",
                },
                body: { model: "mock-target", messages: [{ role: "user", content: `${desc}（mock 输入）` }], temperature: 0 },
              },
              choices: [{ message: { content: "ok — mock 输出" }, finish_reason: "stop" }],
            }
          : {
              _request: {
                method: "POST",
                url: "http://10.1.2.3:8000/v1/chat/completions",
                headers: {
                  "Content-Type": "application/json",
                  Authorization: "Bearer ****（引擎已打码）",
                },
                body: { model: "mock-target", messages: [{ role: "user", content: `${desc}（mock 输入）` }], temperature: 0 },
              },
              choices: [{ message: { content: "wrong" }, finish_reason: "stop" }],
            },
        error: passed ? undefined : `AssertionError: ${desc} 未达阈值（mock）\nassert "ok" in output`,
        metrics: [{ passed }],
      });
      idx++;
    }
  }
  return out;
}

/* ---------------- 工具库 / 维度标签 / 版本结果（mock 演示） ---------------- */

const TOOL_SCHEMA = (name: string, desc: string, props: Record<string, unknown>, req: string[]) => ({
  type: "function",
  function: { name, description: desc, parameters: { type: "object", properties: props, required: req } },
});

export function mockTools(): Paged<ToolEntry> {
  return {
    count: 2,
    items: [
      {
        name: "get_weather",
        description: "查询指定城市的天气",
        schema: TOOL_SCHEMA(
          "get_weather",
          "查询指定城市的天气",
          {
            city: { type: "string", description: "城市名，如 北京" },
            unit: { type: "string", enum: ["celsius", "fahrenheit"], description: "温度单位" },
          },
          ["city"],
        ),
        used_by: ["tool_calling_main"],
      },
      {
        name: "search_docs",
        description: "检索知识库文档",
        schema: TOOL_SCHEMA(
          "search_docs",
          "检索知识库文档",
          { query: { type: "string", description: "检索词" }, top_k: { type: "integer", description: "返回条数" } },
          ["query"],
        ),
        used_by: [],
      },
    ],
  };
}

export function mockDimTags(): Paged<DimTag> {
  const names = ["基础知识", "工具", "API 契约", "安全", "长上下文", "鲁棒性"];
  return { count: names.length, items: names.map((name) => ({ name })) };
}

/** 版本结果归档：2 模型 × 3 版本 × 4 维度，确定性数值（质量大屏 mock 数据源） */
export function mockVersionResults(): Paged<VersionResult> {
  const models = ["qwen2.5:3b", "DeepSeek-V3"];
  const versions = ["v1.0.0", "v1.1.0", "v1.2.0"];
  const dims = ["基础知识", "工具", "API 契约", "安全"];
  const items: VersionResult[] = [];
  for (let mi = 0; mi < models.length; mi++) {
    for (let vi = 0; vi < versions.length; vi++) {
      const dimensions: Record<string, number> = {};
      let sum = 0;
      for (let di = 0; di < dims.length; di++) {
        const v = 0.6 + ((mi * 3 + vi * 5 + di * 7) % 32) / 100;
        dimensions[dims[di]] = v;
        sum += v;
      }
      items.push({
        version: versions[vi],
        model: models[mi],
        updated_at: `2026-11-${String(10 + vi * 4).padStart(2, "0")}T09:${String(mi * 20 + vi * 7).padStart(2, "0")}:00+00:00`,
        details: {
          run_name: `ft-regression-${versions[vi].replace(/\./g, "")}-${mi}`,
          cases: 14,
          overall: sum / dims.length,
          dimensions,
        },
      });
    }
  }
  return { count: items.length, items };
}

/* ---------------- 精度域 mock（任务/脚本/基准目录/rubric/样本/趋势） ---------------- */

const ACC_DS = ["ceval", "gsm8k"];
const ACC_MODELS = ["deepseek-chat", "qwen2.5:3b"];
const ACC_VERS = ["v1.3.0-rc", "v1.2.0", "v1.1.0"];

function buildAccTasks(): Task[] {
  const out: Task[] = [];
  const cycle: TaskStatus[] = ["succeeded", "succeeded", "running", "failed", "succeeded", "pending", "succeeded", "succeeded"];
  for (let i = 0; i < 8; i++) {
    const status = cycle[i % cycle.length];
    const terminal = ["succeeded", "failed", "cancelled", "stale"].includes(status);
    const ds = ACC_DS[i % ACC_DS.length];
    const model = ACC_MODELS[i % ACC_MODELS.length];
    out.push({
      id: hid(100 + i + 1),
      name: `acc-${ds}-${i > 4 ? `r${i}` : "base"}`,
      status,
      created_at: `2026-11-${String(14 + (i % 5)).padStart(2, "0")}T${String((i * 3) % 24).padStart(2, "0")}:12:00+00:00`,
      spec: {
        module: "accuracy",
        engine: "evalscope",
        run_name: `acc-${ds}-${i}`,
        version: ACC_VERS[i % ACC_VERS.length],
        target: { profile: model },
        tools: { datasets: [ds], limit_per_subset: 5 },
      },
      ...(terminal
        ? {
            started_at: `2026-11-${String(14 + (i % 5)).padStart(2, "0")}T${String((i * 3) % 24).padStart(2, "0")}:12:00+00:00`,
            finished_at: `2026-11-${String(14 + (i % 5)).padStart(2, "0")}T${String((i * 3) % 24).padStart(2, "0")}:48:00+00:00`,
            result: {
              run_id: 5100 + i,
              status: status === "failed" ? "error" : "succeeded",
              total_cases: 26,
              pass_rate: status === "failed" ? undefined : 0.55 + ((i * 9) % 40) / 100,
            },
            history: [
              {
                n: 1,
                run_id: 5100 + i,
                status: status === "succeeded" ? "succeeded" : "failed",
                trigger: i % 3 === 0 ? "scheduled" : "manual",
                started_at: `2026-11-${String(14 + (i % 5)).padStart(2, "0")}T${String((i * 3) % 24).padStart(2, "0")}:12:00+00:00`,
                finished_at: `2026-11-${String(14 + (i % 5)).padStart(2, "0")}T${String((i * 3) % 24).padStart(2, "0")}:48:00+00:00`,
              },
            ],
          }
        : {}),
    });
  }
  return out;
}

export function mockAccTasks(): Paged<Task> {
  const items = buildAccTasks();
  return { count: items.length, items };
}

export function mockAccTask(id: string): Task | undefined {
  return buildAccTasks().find((t) => t.id === id);
}

/** 精度 run 摘要：每数据集一行 metric + overall 行（带阈值判定） */
export function mockAccRun(runId: number): RunRecord | null {
  const t = buildAccTasks().find((x) => x.result?.run_id === runId);
  if (!t) return null;
  const ds = (t.spec?.tools?.datasets || ["ceval"])[0];
  const val = t.result?.pass_rate ?? 0.6;
  return {
    id: runId,
    status: t.status === "succeeded" ? "succeeded" : "error",
    total_cases: 26,
    error_cases: t.status === "failed" ? 3 : 0,
    summaries: [
      { dataset: ds, metric: "mean_acc", value: val, count: 26, threshold: 0.25, passed: val >= 0.25 },
      { metric: "mean_acc", value: val, count: 26, threshold: 0.25, passed: val >= 0.25 },
    ],
    details: {
      work_dir: `./reports/tool/evalscope/${ds}/${runId}`,
      reports: { json: `reports/tool/evalscope/${ds}/${runId}/report.json`, html: `reports/tool/evalscope/${ds}/${runId}/report.html` },
      failures:
        t.status === "failed"
          ? [{ sample_id: "case_7", reason: "模型调用超时（mock）", question: "1+1=?", target: "2", prediction: "" }]
          : [],
    },
  };
}

export function mockAccSamples(runId: number): AccSample[] {
  const t = buildAccTasks().find((x) => x.result?.run_id === runId);
  const ds = (t?.spec?.tools?.datasets || ["ceval"])[0];
  const out: AccSample[] = [];
  for (let i = 0; i < 6; i++) {
    const passed = (runId + i) % 4 !== 0;
    out.push({
      dataset: ds,
      index: i + 1,
      passed,
      score: passed ? 1 : 0,
      question: `第 ${i + 1} 题（mock）：下列说法正确的是哪一项？`,
      target: ["A", "B", "C", "D"][i % 4],
      prediction: passed ? ["A", "B", "C", "D"][i % 4] : ["A", "B", "C", "D"][(i + 1) % 4],
      extracted_prediction: passed ? ["A", "B", "C", "D"][i % 4] : ["A", "B", "C", "D"][(i + 1) % 4],
      explanation: passed ? "规则判分：答案匹配" : "规则判分：答案不匹配（mock）",
    });
  }
  return out;
}

export function mockBenchmarks(): Paged<BenchmarkEntry> {
  const raw: [string, string, string[], string[], number][] = [
    ["ceval", "中评盟综合考试", ["mean_acc"], ["中文", "综合"], 5],
    ["cmmlu", "中文 MMLU", ["mean_acc"], ["中文", "综合"], 5],
    ["mmlu", "MMLU", ["mean_acc"], ["英文", "综合"], 5],
    ["gsm8k", "小学数学应用题", ["mean_acc", "math_acc"], ["数学"], 8],
    ["math_500", "竞赛数学 500 题", ["mean_acc"], ["数学"], 0],
    ["aime26", "AIME 2026（LLM 判官）", ["mean_acc"], ["数学", "judge"], 0],
    ["humaneval", "代码生成 HumanEval", ["pass@1"], ["代码"], 0],
    ["aa_lcr", "长上下文召回", ["accuracy"], ["长上下文", "judge"], 0],
    ["agieval", "AGIEval", ["mean_acc"], ["综合"], 5],
    ["hellaswag", "HellaSwag", ["mean_acc"], ["英文", "常识"], 0],
    ["arc", "ARC 挑战集", ["mean_acc"], ["英文", "科学"], 0],
    ["gpqa", "研究生级问答", ["mean_acc"], ["英文", "科学"], 0],
  ];
  return {
    count: raw.length,
    items: raw.map(([name, pretty, metrics, tags, fs]) => ({
      name,
      pretty_name: pretty,
      metrics,
      tags,
      few_shot_num: fs,
      subsets: name === "ceval" ? ["computer_network", "high_school_math", "law"] : [],
    })),
  };
}

export function mockRubrics(): Paged<Rubric> {
  return {
    count: 2,
    items: [
      { id: "rb_strict01", name: "严格二分制-客服域", score_type: "binary", fingerprint: "a1b2c3d4e5f6", content: "你是客服质检判官。对照标准答案对预测逐条评分：{question}\n预测：{pred}\n标准：{gold}\n只输出 0 或 1。" },
      { id: "rb_graded5", name: "五档渐进评分-通用", score_type: "graded-5", fingerprint: "9f8e7d6c5b4a", content: "对 {pred} 与 {gold} 的语义一致度打 0-5 分，输出 JSON {\"score\": n, \"why\": \"...\"}。" },
    ],
  };
}

export function mockAccScripts(): Paged<AccScriptMeta> {
  return {
    count: 3,
    items: [
      { id: "ceval_smoke", name: "ceval 冒烟 5 题", scenario: "s1_ceval", scenario_name: "综合能力", datasets: ["ceval"], sample_count: 5, updated_at: "2026-11-18T10:00:00+00:00" },
      { id: "gsm8k_full", name: "gsm8k 全量", scenario: "s2_math", scenario_name: "数学推理", datasets: ["gsm8k"], sample_count: 1319, updated_at: "2026-11-17T15:30:00+00:00" },
      { id: "judge_combo", name: "判官基准组合", scenario: "s2_math", scenario_name: "数学推理", datasets: ["aime26", "aa_lcr"], sample_count: 90, updated_at: "2026-11-16T09:00:00+00:00" },
    ],
  };
}

/** 趋势页 mock：ceval/gsm8k × 2 模型 × 3 版本（v1 TRENDS 同构） */
export function mockTrends(): Record<string, TrendDataset> {
  return {
    ceval: {
      metric: "mean_acc",
      axis: ACC_VERS.slice().reverse(),
      models: Object.fromEntries(
        ACC_MODELS.map((m, mi) => [
          m,
          {
            base: 0.62 + mi * 0.05,
            scores: ACC_VERS.slice().reverse().map((_, vi) => 0.62 + mi * 0.05 + vi * 0.02 - (vi === 2 && mi === 0 ? 0.05 : 0)),
          },
        ]),
      ),
    },
    gsm8k: {
      metric: "math_acc",
      axis: ["v1.1.0", "v1.2.0"],
      models: {
        "deepseek-chat": { base: 0.71, scores: [0.71, 0.75] },
        "qwen2.5:3b": { base: 0.58, scores: [0.58, 0.61] },
      },
    },
  };
}

/* ---------------- 公共资源域 mock ---------------- */

const DS_CAPS: Record<string, string> = {
  knowledge: "知识问答",
  math: "数学推理",
  code: "代码",
  rag: "RAG",
  agent: "Agent",
  robust: "鲁棒性",
  long_context: "长上下文",
};

export const DS_CAP_LABELS = DS_CAPS;

export function mockDatasets(): Paged<DatasetEntry> {
  const items: DatasetEntry[] = [
    { type: "accuracy", name: "ceval_full", source: "hf 导入", ownership: "open", version: "seed=42", path: "./data/datasets/accuracy/ceval_full", stats: { count: 1606 }, capabilities: ["knowledge"], notes: "中评盟 52 科全集（mock）" },
    { type: "accuracy", name: "finance_private", source: "gen-domain", ownership: "self", version: "seed=42", path: "./data/datasets/accuracy/finance_private", stats: { count: 12 }, capabilities: ["rag"], notes: "金融私域 RAG 种子集（mock）" },
    { type: "functional", name: "api_contract_cases", source: "上传", ownership: "self", path: "./data/datasets/functional/api_contract_cases.jsonl", stats: { count: 38 }, capabilities: ["agent"], notes: "API 契约用例（mock）" },
    { type: "judge_calibration", name: "judge_calib_100", source: "上传", ownership: "self", path: "./data/datasets/judge_calibration/judge_calib_100.jsonl", stats: { count: 100 }, capabilities: ["knowledge"], notes: "人工标注判官校准集（mock）" },
  ];
  return { count: items.length, items };
}

export function mockDatasetSettings(): DatasetSettings {
  return {
    settings: {
      datasets_dir: "./data/datasets",
      cache_dir: "./data/hf-cache",
      hf_endpoint: "https://hf-mirror.com",
      remote_url: "",
    },
    env_locked: { datasets_dir: false, cache_dir: false, hf_endpoint: false, remote_url: false },
  };
}

/** 在线基准全集 mock = 基准目录 + 本机标记（前两个标记本机已有） */
export function mockOnlineDatasets() {
  const items = mockBenchmarks().items.map((b, i) => ({
    ...b,
    local: i < 2 ? `acc_${b.name}` : undefined,
    local_like: i === 3 ? `${b.name}_v2` : undefined,
  }));
  return { count: items.length, items, local_ready: 2 };
}

/* ---------------- 性能域 mock ---------------- */

function buildPerfTasks(): Task[] {
  const modes: { m: string; perf: Record<string, unknown> }[] = [
    { m: "baseline", perf: { baseline: { parallel: 8 }, duration: 120, warmup_num: 4 } },
    { m: "ramp", perf: { ramp: { from: 1, to: 16, step: 5, sla: [{ metric: "ttft_p95_ms", op: "<", value: 1500 }] }, level_duration: 30 } },
    { m: "soak", perf: { soak: { parallel: 4 }, duration: 600 } },
    { m: "probe", perf: { probe: { max_parallel: 32, sla: { ttft_p95_ms: 2000 }, from: 4, runs: 2 }, duration: 900 } },
  ];
  const cycle: TaskStatus[] = ["succeeded", "running", "succeeded", "failed", "pending"];
  return modes.map((cfg, i) => {
    const status = cycle[i % cycle.length];
    const terminal = ["succeeded", "failed", "cancelled", "stale"].includes(status);
    const spec = {
      module: "perf",
      engine: i % 3 === 2 ? "locust" : "evalscope-perf",
      run_name: `perf-${cfg.m}-${i}`,
      target: { profile: ACC_MODELS[i % ACC_MODELS.length] },
      perf: { dataset: "chat_prompts_200", ...cfg.perf },
    } as never;
    return {
      id: hid(200 + i + 1),
      name: `perf-${cfg.m}-0${i + 1}`,
      status,
      created_at: `2026-11-${String(15 + i).padStart(2, "0")}T10:${String(i * 11).padStart(2, "0")}:00+00:00`,
      spec,
      ...(terminal
        ? {
            started_at: `2026-11-${String(15 + i).padStart(2, "0")}T10:${String(i * 11).padStart(2, "0")}:00+00:00`,
            finished_at: `2026-11-${String(15 + i).padStart(2, "0")}T10:${String(i * 11 + 5).padStart(2, "0")}:00+00:00`,
            result: { run_id: 6200 + i, status: status === "failed" ? "error" : "succeeded", total_cases: 200 },
            history: [{ n: 1, run_id: 6200 + i, status: status === "succeeded" ? "succeeded" : "failed", trigger: "manual" }],
          }
        : {}),
    } as Task;
  });
}

export function mockPerfTasks(): Paged<Task> {
  const items = buildPerfTasks();
  return { count: items.length, items };
}

export function mockPerfTask(id: string): Task | undefined {
  return buildPerfTasks().find((t) => t.id === id);
}

/** 压测 run 摘要：overall + 档级（perf:c<并发>）两档示例 */
export function mockPerfRun(runId: number): RunRecord | null {
  const t = buildPerfTasks().find((x) => x.result?.run_id === runId);
  if (!t) return null;
  const mk = (ds: string | undefined, metric: string, value: number, count: number, threshold?: number) => ({
    dataset: ds,
    metric,
    value,
    count,
    threshold,
    passed: threshold !== undefined ? value <= threshold : null,
  });
  return {
    id: runId,
    status: t.status === "succeeded" ? "succeeded" : "error",
    total_cases: 200,
    error_cases: 0,
    summaries: [
      mk("perf:c8", "ttft_p95_ms", 920, 200, 1500),
      mk("perf:c8", "qps", 4.2, 200),
      mk("perf:c8", "output_tps", 760.5, 200),
      mk("perf:c8", "avg_input_tokens", 1820, 200),
      mk("perf:c8", "avg_output_tokens", 512, 200),
      mk("perf:c8", "success_rate", 0.995, 200),
      mk("perf:c8", "cache_hit_rate", 0.62, 200),
      mk(undefined, "latency_avg_ms", 2400, 200),
      mk(undefined, "latency_p50_ms", 2200, 200),
      mk(undefined, "latency_p95_ms", 3600, 200),
      mk(undefined, "latency_p99_ms", 4100, 200),
      mk(undefined, "latency_max_ms", 4880, 200),
      mk(undefined, "ttft_p95_ms", 920, 200, 1500),
      mk(undefined, "qps", 4.2, 200),
      mk(undefined, "output_tps", 760.5, 200),
      mk(undefined, "avg_input_tokens", 1820, 200),
      mk(undefined, "avg_output_tokens", 512, 200),
      mk(undefined, "success_rate", 0.995, 200),
      mk(undefined, "cache_hit_rate", 0.62, 200),
      mk(undefined, "ttft_ms", 780, 200),
      mk(undefined, "ttft_p50_ms", 745, 200),
      mk(undefined, "ttft_p90_ms", 861, 200),
      mk(undefined, "ttft_p99_ms", 1048, 200),
      mk(undefined, "ttft_max_ms", 1293, 200),
      mk(undefined, "tpot_ms", 42, 200),
      mk(undefined, "tpot_p50_ms", 41.2, 200),
      mk(undefined, "tpot_p90_ms", 46.8, 200),
      mk(undefined, "tpot_p95_ms", 49.5, 200),
      mk(undefined, "tpot_p99_ms", 54.1, 200),
      mk(undefined, "tpot_max_ms", 63.7, 200),
      mk(undefined, "itl_ms", 38, 200),
      mk(undefined, "itl_p50_ms", 37.1, 200),
      mk(undefined, "itl_p90_ms", 42.6, 200),
      mk(undefined, "itl_p95_ms", 45.9, 200),
      mk(undefined, "itl_p99_ms", 51.2, 200),
      mk(undefined, "itl_max_ms", 58.4, 200),
    ],
    details: {
      work_dir: `./reports/tool/perf/${t.name}/${runId}`,
      reports: { json: `reports/tool/perf/${t.name}/${runId}/benchmark_summary.json` },
    },
  };
}

/** 压测时序 mock：120 个 5s 桶，确定性波形 */
export function mockPerfTimeseries(runId: number): PerfTimeseries {
  const base = Math.floor(Date.now() / 1000) - 130;
  const combined = Array.from({ length: 24 }, (_, i) => {
    const t = (i + 1) * 5;
    const wave = Math.sin(i / 3) * 60;
    const codes: Record<string, number> = { "200": 3 + (i % 2) };
    if (i === 7) codes["429"] = 1;
    if (i === 11) codes["0"] = 1;   // 无码失败（超时/连接错误类）
    return {
      t,
      ts: base + t,
      ttft: Math.round(780 + wave + (i % 4) * 15),
      ttft_p95: Math.round(1150 + wave),
      latency: Math.round(2400 + wave * 2),
      latency_p95: Math.round(3600 + wave * 2),
      tpot: 38 + (i % 5),
      tpot_p95: 55 + (i % 5),
      itl: 36 + (i % 4),
      itl_p95: 52 + (i % 4),
      rps: Number((3.8 + Math.sin(i / 4) * 0.6).toFixed(2)),
      tok_s: Math.round(760 + wave * 3),
      users: i < 2 ? 2 : i < 4 ? 4 : 8,   // mock 给梯度形状（并发曲线演示）
      resp_ok: 3 + (i % 2),
      cache_hit: Number((i < 2 ? 4.5 : 95 + Math.sin(i / 5) * 1.5).toFixed(1)),
      resp_codes: codes,
    };
  });
  return {
    status: "succeeded",
    engine: "evalscope-perf",
    run_name: `perf-mock-${runId}`,
    bucket_seconds: 5,
    combined,
    errors: [
      { key: "HTTP 429 too many requests", count: 3 },
      { key: "timeout", count: 1 },
    ],
    err_groups: [{ code: "0", text: "request timeout", count: 1 }],
    summaries: mockPerfRun(runId)?.summaries || [],
    load: { axis: "parallel", levels: ["perf:c8"], max_concurrency: 8 },
    stop: null,
    sla: null,
  };
}

export function mockPerfDatasets(): Paged<PerfDataset> {
  return {
    count: 2,
    items: [
      {
        file: "chat_prompts_200-20261115-100000.jsonl",
        path: "data/datasets/perf/chat_prompts_200-20261115-100000.jsonl",
        created_at: "2026-11-15T10:00:00+00:00",
        stats: { count: 200, seed: 42, shared_ratio: 0.3, output_tokens: 512, buckets: { "80": 60, "320": 90, "640": 50 } },
      },
      {
        file: "rag_prefix_500-20261116-090000.jsonl",
        path: "data/datasets/perf/rag_prefix_500-20261116-090000.jsonl",
        created_at: "2026-11-16T09:00:00+00:00",
        stats: { count: 500, seed: 7, shared_ratio: 0.85, output_tokens: 256, buckets: { "1024": 250, "4096": 250 } },
      },
    ],
  };
}
