/** 确定性 mock 数据：形状与后端 /api/v1 契约一致（live 探活失败时的回退演示，零随机源）。
 * 刷新/快照稳定；任务状态覆盖全状态机（含 stale/cancelled/stopping）。 */
import type {
  CaseRecord,
  DimTag,
  DomainStats,
  Paged,
  RunRecord,
  Scenario,
  ScriptMeta,
  TargetSpec,
  Task,
  TaskStatus,
  ToolEntry,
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
