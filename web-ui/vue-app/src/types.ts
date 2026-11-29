/** 前端领域模型：与后端 /api/v1 契约对齐（v1 对接层 api32.js 是事实参照）。
 * 后端任务形状原样透传（spec/result 留宽索引），页面层用 utils/composables 消费。 */

/** 任务层状态机（与后端 core.types 对齐；stop 为协作式，有 stopping 过渡态） */
export type TaskStatus =
  | "pending"
  | "running"
  | "stopping"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "stale";

/** 终态集合（对齐后端 TASK_TERMINAL）：run/编辑可重入，retry/delete 仅终态 */
export const TERMINAL_STATUSES: readonly TaskStatus[] = [
  "succeeded",
  "failed",
  "cancelled",
  "stale",
];

export function isTerminal(s: TaskStatus): boolean {
  return (TERMINAL_STATUSES as readonly string[]).includes(s);
}

export const STATUS_LABEL: Record<TaskStatus, string> = {
  pending: "排队中",
  running: "进行中",
  stopping: "停止中",
  succeeded: "已完成",
  failed: "执行异常",
  cancelled: "已取消",
  stale: "已过期",
};

export interface TargetSpec {
  /** 预制模型档案名（「公共 · 模型管理」common.yaml） */
  profile?: string;
  type?: string;
  base_url?: string;
  model?: string;
  api_key_env?: string;
}

/** 低代码阈值规则（tools.metric_thresholds 列表形状，仅压测域消费；
 * join = 本行与下一行的连接符，not = 取反该条；后端 parse 于 aite/tools/__init__.py） */
export interface PerfThresholdRule {
  metric: string;
  op: ">=" | "<";
  value: number;
  not?: boolean;
  join?: "and" | "or";
}

export interface TaskSpec {
  module?: string;
  engine?: string;
  version?: string;
  run_name?: string;
  target?: TargetSpec;
  task_type?: string;
  dataset?: string;
  judge?: TargetSpec & { prompt_template?: string };
  rubric_id?: string;
  rubric_text?: string;
  limit?: number;
  extra?: { timeout?: number } & Record<string, unknown>;
  tools?: {
    tests_dir?: string;
    datasets?: string[];
    cases?: string[];
    limit_per_subset?: number;
    resume?: string;
    metric_thresholds?: Record<string, number> | "auto" | PerfThresholdRule[];
    judge?: { profile?: string; prompt_template?: string } & Record<string, unknown>;
  } & Record<string, unknown>;
  [key: string]: unknown;
}

export interface TaskResult {
  run_id?: number;
  status?: string;
  pass_rate?: number;
  evaluated_cases?: number;
  passed_cases?: number;
  total_cases?: number;
  error_cases?: number;
  /** 远程执行机名称（SuiteTaskExecutor agent 分流产物；缺省 = 本机） */
  executor?: string;
}

export interface HistoryRound {
  run_id?: number;
  n?: number;
  status?: string;
  trigger?: string;
  started_at?: string;
  finished_at?: string;
  pass_rate?: number;
  error?: string;
  spec?: TaskSpec;
  [key: string]: unknown;
}

export interface Task {
  id: string;
  name?: string;
  status: TaskStatus;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
  scheduled_at?: string;
  error?: string;
  retry_of?: string;
  retry_count?: number;
  spec?: TaskSpec;
  result?: TaskResult & { calibration_report?: CalibrationReport; [key: string]: unknown };
  history?: HistoryRound[];
  [key: string]: unknown;
}

export interface Paged<T> {
  count: number;
  items: T[];
}

export interface Scenario {
  id: string;
  display_name: string;
  description?: string;
  cases?: number;
  dimension?: string;
  /** "script" = 复杂脚本场景，否则低代码数据驱动 */
  forms?: string;
  coverage?: Record<string, number>;
  levels?: Record<string, number>;
}

export interface ScriptMeta {
  id: string;
  name?: string;
  scenario: string;
  scenario_name?: string;
  row_count?: number;
  source?: string;
  updated_at?: string;
  case_type?: string;
  external_ref?: string;
  /** 行类型分布（类型标签去重清单，列表「类型」列展示） */
  row_types?: string[];
  /** 行索引 [caseId, 说明]；新建任务的场景用例清单数据源（live 合并进选择器） */
  row_index?: [string, string?][];
}

export interface ScriptDetail extends ScriptMeta {
  rows?: ScriptRow[];
}

export interface VersionEntry {
  version: string;
  description?: string;
}

export interface CommonModel {
  name: string;
  model?: string;
  base_url?: string;
  api_key_env?: string;
}

export interface DbModel {
  id: string;
  name: string;
  model?: string;
  base_url?: string;
  api_key_env?: string;
}

export interface SecretEntry {
  name: string;
  mask?: string;
}

/** 目标模型下拉项（对齐 v1 MODEL_SOURCES）：key = common:<名> / db:<id> / __custom__ */
export interface ModelSource {
  key: string;
  label: string;
  target: TargetSpec;
}

export interface RunSummary {
  dataset?: string;
  group?: string;
  metric?: string;
  value?: number | null;
  count?: number;
  threshold?: number | null;
  passed?: boolean | null;
}

export interface RunRecord {
  id?: number;
  status?: string;
  summaries?: RunSummary[];
  total_cases?: number;
  error_cases?: number;
  overall_score?: number;
  error?: string;
  details?: {
    progress?: { done?: number; total?: number; note?: string };
    tool?: string;
    work_dir?: string;
    reports?: Record<string, string>;
    failures?: Record<string, unknown>[];
    /** 多子集基准（bfcl_v4 等）子集级统计，dataset -> 子集行（aggregate=基准官方加权合成） */
    subsets?: Record<string, SubsetStat[]>;
  } & Record<string, unknown>;
}

/** evalscope 报告子集级统计行（run.details.subsets 的值元素，collect 提取）。 */
export interface SubsetStat {
  metric: string;
  name: string;
  score: number;
  num: number;
  /** true = 基准官方口径加权合成的综合子集（bfcl_v4 的 agentic/overall 等） */
  aggregate?: boolean;
}

/** GET /runs/{id}/stats：运行中实时统计（Fn/Acc 详情页轮询数据源）。
 * 每题/每用例完成即重算的 partial 汇总（threshold/passed=None 等收口）+ 进度
 * +（功能域）已完成用例行（与 /runs/{id}/cases 行同形，超长字段截断）。 */
export interface RunLiveStats {
  run_id?: string;
  status?: string;
  engine: string;
  partial: true;
  progress: {
    done: number;
    total?: number | null;
    /** evalscope：当前阶段（评测中 · bfcl_v4 / 加载数据集 · x / 启动引擎） */
    phase?: string;
    /** evalscope agentic 预热子进度（memory prereq 等主进度开动前的真实进度） */
    warmup?: { label: string; done: number; total?: number | null } | null;
  };
  summaries: RunSummary[];
  /** 功能域：已完成用例行（尾部 cases_limit 条，形状同 CaseRecord） */
  cases?: CaseRecord[];
  cases_total?: number;
  /** 精度域：未出分（模型调用异常/判分失败）样本数 */
  error_samples?: number;
}

/** GET /runs/{id}/logs：执行日志/产物（单文件超 200KB 留尾部并标注）。
 * scope=logs 只有 logs 组；scope=all 收 work_dir 一层全产物并标 group */
export interface RunLogFile {
  name: string;
  path: string;
  size: number;
  content: string;
  /** 产物分组：logs（执行日志）/ junit（报告）/ results（用例原始留痕）/
   * root（根目录散文件）/ 其余子目录名 */
  group?: string;
}

export interface RunLogs {
  run_id?: string;
  status?: string;
  work_dir?: string;
  items: RunLogFile[];
}

/** 压测每请求留痕行（perf/locust 统一形状）：request/response 已由后端打码
 * （message 内容 ***、结构保留）；request_id 客户端序号，resp_id 服务端响应
 * id（去服务端日志对定位的键）。 */
export interface RequestTraceRow {
  request_id: string;
  resp_id?: string | null;
  level: string;
  ok: number;
  status?: number | null;
  error?: string | null;
  t?: number | null;
  latency_ms?: number | null;
  ttft_ms?: number | null;
  tokens?: number | null;
  prompt_tokens?: number | null;
  request?: unknown;
  response?: unknown;
}

export interface RequestTracePage {
  items: RequestTraceRow[];
  total: number;
  /** 全量档位清单（筛选下拉数据源，不受过滤影响） */
  levels: string[];
  /** false = 该轮无留痕可查（perf 运行中未收口 / 旧版本采集端），看 reason */
  available: boolean;
  reason?: string;
  run_id?: string;
  status?: string;
}

export interface CaseMetric {
  passed?: boolean;
  [key: string]: unknown;
}

export interface CaseRecord {
  id?: string;
  /** 执行记录的行 id（= 脚本行 id，编辑直达的定位键） */
  external_key?: string;
  /** 所属场景（pytest:<场景> 前缀，来自 run 指标行同口径） */
  dataset?: string;
  /** 脚本行 case_id/type/level 透传（外部用例平台编号等） */
  metadata?: Record<string, unknown>;
  input?: unknown;
  expected?: unknown;
  output?: unknown;
  raw?: unknown;
  error?: string;
  metrics?: CaseMetric[];
}

/** 脚本数据行（harness.Case 平铺形状）：messages/tools 独立键，其余请求键进 params */
export interface ScriptRow {
  id?: string;
  case_id?: string;
  desc?: string;
  messages?: unknown[];
  tools?: unknown;
  params?: Record<string, unknown>;
  expect?: Record<string, unknown>;
  vars?: Record<string, Record<string, unknown>>;
  type?: string;
  level?: string;
  [key: string]: unknown;
}

export interface ScriptSaveBody {
  scenario_id?: string;
  script_id?: string;
  name: string;
  case_type?: string;
  external_ref?: string;
  rows: ScriptRow[];
}

export interface ScriptSaveResult {
  id: string;
  row_count: number;
}

export interface ScriptImportBody {
  scenario_id: string;
  script_id: string;
  name: string;
  case_type?: string;
  external_ref?: string;
  jsonl?: string;
  dataset?: string;
}

/** OpenAI tools 条目（工具库） */
export interface ToolEntry {
  name: string;
  description?: string;
  schema: {
    type?: string;
    function?: {
      name?: string;
      description?: string;
      parameters?: { required?: string[]; properties?: Record<string, unknown> } & Record<string, unknown>;
    } & Record<string, unknown>;
  } & Record<string, unknown>;
  used_by?: string[];
}

export interface DimTag {
  name: string;
}

/** 版本结果归档行（功能域质量大屏/版本结果库数据源） */
export interface VersionResult {
  version: string;
  model: string;
  updated_at?: string;
  details?: {
    run_name?: string;
    cases?: number;
    overall?: number | null;
    dimensions?: Record<string, number | null>;
  };
}

export interface QualityBoard {
  kpi: {
    target_overall: number | null;
    delta: number | null;
    degraded: number;
    improved: number;
    dimensions: number;
    added?: number;
    missing?: number;
  };
  dimensions: {
    scenario: string;
    baseline: number | null;
    target: number | null;
    delta: number | null;
    verdict: string;
    cases?: number;
  }[];
}

/* ---------------- 精度域 ---------------- */

/** 精度脚本清单瘦身口径：数据集 + 条数 + 更新时间（详情才带 spec） */
export interface AccScriptMeta {
  id: string;
  name?: string;
  scenario: string;
  scenario_name?: string;
  datasets?: string[];
  sample_count?: number;
  updated_at?: string;
  [key: string]: unknown;
}

export interface AccScriptDetail extends AccScriptMeta {
  description?: string;
  spec?: TaskSpec;
}

/** 判官评分标准资产（录入一次按 id 引用，任务整文落 spec 快照） */
export interface Rubric {
  id: string;
  name: string;
  content: string;
  score_type?: string;
  fingerprint?: string;
  updated_at?: string;
  [key: string]: unknown;
}

/** evalscope 基准目录条目（GET /tools/benchmarks?engine=evalscope） */
export interface BenchmarkEntry {
  name: string;
  pretty_name?: string;
  metrics?: string[];
  tags?: string[];
  few_shot_num?: number;
  subsets?: string[];
  subset_count?: number;
  dataset_id?: string;
  capabilities?: string[];
  ownership?: string;
  [key: string]: unknown;
}

/** 逐样本明细行（GET /runs/{id}/samples，reviews/*.jsonl 落盘） */
export interface AccSample {
  dataset?: string;
  index?: number;
  sample_id?: string;
  passed?: boolean;
  score?: number | string;
  question?: string;
  input?: string;
  prompt?: string;
  target?: string;
  correct_answer?: string;
  expected?: string;
  answer?: string;
  prediction?: string;
  output?: string;
  response?: string;
  extracted_prediction?: string;
  explanation?: string;
  judge_summary?: unknown;
  status?: string;
  [key: string]: unknown;
}

/** 判官校准报告（judge_calibration 任务 result.calibration_report） */
export interface CalibrationReport {
  partial?: boolean;
  judge?: string;
  dataset?: string;
  rubric_sha256_12?: string;
  metrics?: {
    kappa: number | string;
    kappa_verdict: string;
    agreement: number | string;
    agreement_ci95: [number | string, number | string];
    miss_rate_漏放: number | string;
    kill_rate_误杀: number | string;
    n: number;
    n_valid: number;
    parse_failures: number;
  };
  confusion_matrix?: { "行=人工分,列=判官分"?: Record<string, Record<string, number>> } & Record<
    string,
    unknown
  >;
  disagree_rows?: { i: number | string; question: string; human: number | string; judge: number | string }[];
}

/** 趋势页聚合结果（数据集 → 指标 + 版本轴 + 模型分序列） */
export interface TrendDataset {
  metric: string;
  axis: string[];
  models: Record<string, { base: number; scores: (number | null)[] }>;
}

/* ---------------- 公共资源域 ---------------- */

/** 数据集目录行（catalog ⊕ 本机扫描合并；bench 行另带 local/local_like） */
export interface DatasetEntry {
  type?: string;
  name: string;
  id?: string;
  notes?: string;
  version?: string;
  source?: string;
  path?: string;
  ownership?: string;
  registered?: boolean;
  capabilities?: string[];
  stats?: { count?: number; [k: string]: unknown };
  statsText?: string;
  schema_version?: string;
  [key: string]: unknown;
}

/** 数据集设置快照（四键 + env 锁定提示） */
export interface DatasetSettings {
  settings: {
    datasets_dir?: string;
    cache_dir?: string;
    hf_endpoint?: string;
    remote_url?: string;
  };
  env_locked: Record<string, boolean>;
}

/** HF 全库搜索条目 */
export interface HfSearchItem {
  id?: string;
  hf_id?: string;
  name?: string;
  downloads?: number;
  likes?: number;
  [key: string]: unknown;
}

/* ---------------- 性能域 ---------------- */

/** 实际负载档案（perf/locust collect 落 timeseries.load 与 run.details.perf.load） */
export interface PerfLoadInfo {
  axis: "parallel" | "rate";
  /** 实际执行的档位标签（perf:cN / perf:qR） */
  levels: string[];
  /** 实际最大并发（开环 QPS 档为 null） */
  max_concurrency: number | null;
}

/** 压测时序（GET /runs/{id}/timeseries；evalscope-perf 逐请求事后桶聚合 / locust 1s 打点） */
export interface PerfTimeseries {
  status?: string;
  engine?: string;
  run_name?: string;
  bucket_seconds?: number;
  /** 运行中部分时序（逐请求 db 现算）：true = 曲线实时刷新中，收口后终态产物接替 */
  partial?: boolean;
  combined?: {
    t: number;
    ttft?: number | null;
    ttft_p95?: number | null;
    latency?: number | null;
    latency_p95?: number | null;
    tpot?: number | null;
    tpot_p95?: number | null;
    itl?: number | null;
    itl_p95?: number | null;
    rps?: number | null;
    tok_s?: number | null;
    users?: number | null;
    ts?: number | null;
    ttft_avg?: number | null;
    latency_avg?: number | null;
    tpot_avg?: number | null;
    itl_avg?: number | null;
    resp_ok?: number | null;
    cache_hit?: number | null;
    resp_codes?: Record<string, number>;
    [k: string]: unknown;
  }[];
  /** 逐档时序（档位标签 + 计划并发；老运行无 load 时前端由此推导负载档案） */
  series?: { users?: number | null; run?: number; label?: string; points: unknown[] }[];
  errors?: { key: string; count: number }[];
  /** 失败内容分组（失败详情表数据源）：非 200 → (码, 响应体片段)，无码失败 →
   * ("0", 归一报错原文——request_id 等变量已剥)；条数降序 */
  err_groups?: { code: string; text: string; count: number }[];
  summaries?: RunSummary[];
  stop?: { graceful?: boolean; reason?: string; force_stop_minutes?: number | null } | null;
  /** 实际负载档案（collect 落盘）：实际执行档位标签 + 最大并发（开环 rate 档为 null） */
  load?: PerfLoadInfo;
  sla?: {
    axis?: string;
    verdict?: string;
    max_compliant?: number | null;
    max_compliant_label?: string;
    violated_label?: string;
    violated_metric?: string;
    observed?: Record<string, number>;
    /** 判据回显：新运行 = 规则列表 [{metric, op, value, join?}]（join = 本行与
     * 下一行的连接符，缺省 and）；旧运行 = {指标: 阈值} dict */
    metrics?: Record<string, number> | { metric: string; op: string; value: number; join?: string }[];
    levels_run?: number[];
    values?: number[];
  } | null;
}

/** 性能数据集生成物（负载 jsonl + stats 摘要） */
export interface PerfDataset {
  file: string;
  name?: string;
  path?: string;
  created_at?: string;
  stats?: {
    count?: number;
    seed?: number;
    shared_ratio?: number;
    output_tokens?: number;
    buckets?: Record<string, number>;
    [k: string]: unknown;
  };
  [key: string]: unknown;
}

/** 生成器入参（validate 干跑 / save 落盘共用） */
export interface PerfGenBody {
  corpus: string;
  count: number;
  input_lengths: number[];
  name?: string;
  input_weights?: number[];
  seed?: number;
  prefix_sharing?: number;
  prefix_groups?: number;
  output_tokens?: number;
}

/** 性能脚本库条目（编排 spec 快照；1 脚本 = 1 份可复用 perf 任务 spec） */
export interface PerfScript {
  id: string;
  name: string;
  spec: TaskSpec;
  created_at: string;
  updated_at: string;
}

/** 脚本保存入参（create 整包必填 / patch Partial） */
export interface PerfScriptBody {
  name: string;
  spec: TaskSpec;
}

/** 版本归档（手动归档：run 结果快照 + 人工 KV 参数；同 run 一档，同版本多档） */
export interface PerfArchive {
  id: string;
  run_id: number | string;
  task_id?: string | null;
  task_name?: string;
  engine?: string;
  version: string;
  model?: string;
  params: Record<string, string>;
  notes?: string;
  details: {
    overall: Record<string, number | null>;
    levels: Record<string, Record<string, number | null>>;
    threshold_verdict?: {
      verdict: "pass" | "fail" | "unset";
      rules?: {
        metric: string;
        op: string;
        value: number;
        observed: number | null;
        cond: boolean | null;
        not?: boolean;
      }[];
    };
    sla?: Record<string, unknown> | null;
    load?: PerfLoadInfo;
  };
  created_at: string;
  updated_at?: string;
}

/** 归档创建入参（POST /perf/archives） */
export interface PerfArchiveIn {
  run_id: string | number;
  version: string;
  params?: Record<string, string>;
  notes?: string;
  task_id?: string;
  task_name?: string;
}

/** 对比矩阵单行（scope = "overall" 或档级标签；判定相对基线归档） */
export interface PerfCompareRow {
  key: string;
  scope: string;
  lower_is_better: boolean;
  values: Record<string, number | null>;
  delta: Record<string, number | null>;
  verdict: Record<string, string>;
}

/** 对比载荷（GET /perf/archives/compare?ids=…&baseline=…） */
export interface PerfCompareResult {
  baseline: string;
  archives: PerfArchive[];
  rows: PerfCompareRow[];
  kpi: Record<string, Record<string, number>>;
}

/** 任务列表统计卡（对齐 v1 fapiRenderRunsStats 口径：累计运行/运行中/评估场景/版本结果） */
export interface DomainStats {
  total: number;
  running: number;
  scenarios: number;
  vresults: number | null;
}

/* ---------------- 执行机（模块 G 拉取式纳管：agent 出站注册/心跳） ---------------- */

/** 执行机节点（GET /agents；STALE_AFTER_SECONDS=30s 无心跳判 offline） */
export interface AgentNode {
  id: string;
  name: string;
  labels: string[];
  status: "online" | "offline" | string;
  agent_version?: string | null;
  current_task_id?: string | null;
  last_heartbeat: string;
}

/** 派发任务（GET /agent-tasks；停止协议状态机见 aite/service/agent_service.py） */
export interface AgentTask {
  id: string;
  node_id?: string | null;
  status:
    | "queued"
    | "dispatched"
    | "running"
    | "stopping"
    | "force_stopping"
    | "done"
    | "error"
    | "stale"
    | string;
  run_name: string;
  engine: string;
  suite_raw?: TaskSpec;
  result?: {
    run_id?: number;
    work_dir?: string;
    agent?: string;
    status?: string;
  } | null;
  error?: string | null;
  created_at: string;
  dispatched_at?: string | null;
  finished_at?: string | null;
}
