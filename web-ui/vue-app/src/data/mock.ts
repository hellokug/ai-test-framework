/** 确定性 mock 数据：无随机源，刷新/快照稳定 */
import type { DomainStats, Task, TaskDetail, TaskStatus } from "../types";

const MODELS = [
  "qwen3-4b-instruct",
  "deepseek-v3-chat",
  "glm-4.7-air",
  "kimi-k2-0905",
  "yi-lightning",
];
const SUITES = ["fn_suite_v3", "tool_calls_v2", "smoke_basic", "multistep_v1", "longctx_suite"];
const STATUSES: TaskStatus[] = [
  "running",
  "failed",
  "passed",
  "running",
  "queued",
  "passed",
  "stopped",
  "passed",
];
const TAGS = ["CI·nightly", "回归", "冒烟", "手动", "长上下文", "副本"];
const LAST_RUN = [
  "2 分钟前",
  "今晨 03:20",
  "昨日 22:08",
  "9 分钟前",
  "昨日 19:44",
  "昨日 16:02",
  "11-17 09:31",
  "11-16 21:15",
];

const STATUS_LABEL: Record<TaskStatus, string> = {
  running: "运行中",
  queued: "排队",
  passed: "已通过",
  failed: "失败",
  stopped: "已停止",
};

export function statusLabel(s: TaskStatus): string {
  return STATUS_LABEL[s];
}

function fmtDuration(sec: number | null): string {
  if (sec === null) return "—";
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function buildMockTasks(): Task[] {
  const out: Task[] = [];
  for (let i = 0; i < 24; i++) {
    const status = STATUSES[i % STATUSES.length];
    const passRate =
      status === "running" ? null : Math.min(1, 0.58 + ((i * 7) % 42) / 100);
    out.push({
      id: `ft-${i + 1}`,
      name: `ft-${SUITES[i % SUITES.length].split("_")[0]}-${MODELS[i % MODELS.length].split("-")[0]}${i > 7 ? `-${i}` : ""}`,
      tag: TAGS[i % TAGS.length],
      suite: SUITES[i % SUITES.length],
      model: MODELS[i % MODELS.length],
      status,
      ...(status === "running" ? { progress: 28 + ((i * 13) % 55) } : {}),
      passRate,
      durationSec:
        status === "running" || status === "queued" ? null : 90 + ((i * 37) % 1200),
      lastRunAt: LAST_RUN[i % LAST_RUN.length],
      note:
        status === "failed"
          ? `run #${4127 - i} · 场景 ${1 + (i % 4)}/9 未达阈值`
          : status === "queued"
            ? `等待执行机空闲 · 位置 ${(i % 2) + 1}/2`
            : status === "stopped"
              ? `run #${4103 - i} · 手动停止`
              : status === "passed"
                ? `run #${4126 - i} · 全场景达标`
                : undefined,
    });
  }
  return out;
}

export function buildMockStats(): DomainStats {
  return {
    running: 3,
    queued: 2,
    passedToday: 17,
    failedToday: 2,
    avgPassRate: 92.4,
    deltaPct: -0.8,
  };
}

export function buildMockDetail(id: string): TaskDetail {
  const base =
    buildMockTasks().find((t) => t.id === id) ?? buildMockTasks()[0];
  return {
    ...base,
    trigger: "schedule(nightly)",
    nextSchedule: "11-20 03:00",
    scenarios: [
      { name: "search_flights", cases: 12, passed: 12 },
      { name: "book_order", cases: 14, passed: 9 },
      { name: "refund_flow", cases: 10, passed: 6 },
      { name: "multi_tool_mix", cases: 16, passed: 16 },
      { name: "… 5 更多", cases: 32, passed: 29 },
    ],
    runs: [
      { runId: 4127, status: "failed", passRate: 0.667, at: "03:20", duration: "08:12" },
      { runId: 4098, status: "passed", passRate: 1, at: "11-18 03:20", duration: "07:55" },
      { runId: 4071, status: "passed", passRate: 0.981, at: "11-17 03:20", duration: "08:01" },
    ],
  };
}

export { fmtDuration };
