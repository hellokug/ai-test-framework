/** 前端领域模型（与后端 REST 契约对齐的精简视图） */

export type Domain = "functional" | "accuracy" | "perf" | "reliability";

export type TaskStatus = "running" | "queued" | "passed" | "failed" | "stopped";

export interface Task {
  id: string;
  name: string;
  /** 任务标签：CI·nightly / 回归 / 冒烟… */
  tag: string;
  suite: string;
  model: string;
  status: TaskStatus;
  /** 运行中进度（0-100），仅 running 有值 */
  progress?: number;
  /** 通过率（0-1）；运行中未知为 null */
  passRate: number | null;
  /** 最近一次耗时秒数；未跑过为 null */
  durationSec: number | null;
  lastRunAt: string;
  /** 次要说明行（失败原因/排队位置等） */
  note?: string;
}

export interface ScenarioStat {
  name: string;
  cases: number;
  passed: number;
}

export interface RunSummary {
  runId: number;
  status: TaskStatus;
  passRate: number | null;
  at: string;
  duration: string;
}

export interface TaskDetail extends Task {
  trigger: string;
  nextSchedule: string;
  scenarios: ScenarioStat[];
  runs: RunSummary[];
}

export interface DomainStats {
  running: number;
  queued: number;
  passedToday: number;
  failedToday: number;
  avgPassRate: number;
  /** 平均通过率 7 日变化（百分点，正=升） */
  deltaPct: number;
}
