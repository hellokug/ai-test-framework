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

export interface TaskSpec {
  module?: string;
  engine?: string;
  version?: string;
  run_name?: string;
  target?: TargetSpec;
  extra?: { timeout?: number } & Record<string, unknown>;
  tools?: { tests_dir?: string; datasets?: string[]; cases?: string[] } & Record<string, unknown>;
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
}

export interface HistoryRound {
  run_id?: number;
  status?: string;
  trigger?: string;
  started_at?: string;
  finished_at?: string;
  [key: string]: unknown;
}

export interface Task {
  id: string;
  name?: string;
  status: TaskStatus;
  created_at?: string;
  retry_of?: string;
  retry_count?: number;
  spec?: TaskSpec;
  result?: TaskResult;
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
  /** 行索引 [caseId, 说明]；新建任务的场景用例清单数据源（live 合并进选择器） */
  row_index?: [string, string?][];
}

export interface VersionEntry {
  version: string;
  description?: string;
}

export interface CommonModel {
  name: string;
  model?: string;
  base_url?: string;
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
  metric?: string;
  value?: number | null;
  count?: number;
}

export interface RunRecord {
  id?: number;
  status?: string;
  summaries?: RunSummary[];
  total_cases?: number;
  error_cases?: number;
  details?: { progress?: { done?: number; total?: number } } & Record<string, unknown>;
}

export interface CaseMetric {
  passed?: boolean;
  [key: string]: unknown;
}

export interface CaseRecord {
  id?: string;
  input?: unknown;
  expected?: unknown;
  output?: unknown;
  raw?: unknown;
  error?: string;
  metrics?: CaseMetric[];
}

/** 任务列表统计卡（对齐 v1 fapiRenderRunsStats 口径：累计运行/运行中/评估场景/版本结果） */
export interface DomainStats {
  total: number;
  running: number;
  scenarios: number;
  vresults: number | null;
}
