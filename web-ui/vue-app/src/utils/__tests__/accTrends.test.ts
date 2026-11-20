/** 趋势聚合纯函数语义测试（对照 v1 wireAccTrends 聚合口径） */
import { describe, expect, it } from "vitest";
import { aggregateTrends, pickTrendRunId, trendCandidates } from "../accTrends";
import type { RunRecord, Task } from "../../types";

function task(over: Partial<Task>): Task {
  return {
    id: over.id || "t1",
    name: "t",
    status: "succeeded",
    created_at: "2026-11-01T00:00:00+00:00",
    spec: { version: "v1", target: { profile: "m1" }, tools: { datasets: ["ceval"] } },
    ...over,
  } as Task;
}

describe("trendCandidates / pickTrendRunId", () => {
  it("只取 succeeded + 带版本 + 非校准任务", () => {
    const items = [
      task({ id: "a" }),
      task({ id: "b", status: "running" }),
      task({ id: "c", spec: { version: undefined } }),
      task({ id: "d", spec: { version: "v1", task_type: "judge_calibration" } }),
    ];
    expect(trendCandidates(items).map((t) => t.id)).toEqual(["a"]);
  });

  it("最新成功轮优先；有历史无成功轮不入；旧数据回退 result 快照（error 排除）", () => {
    expect(pickTrendRunId(task({ history: [{ status: "failed", run_id: 1 }, { status: "succeeded", run_id: 2 }, { status: "succeeded", run_id: 3 }] }))).toBe(3);
    expect(pickTrendRunId(task({ history: [{ status: "failed", run_id: 1 }] }))).toBeNull();
    expect(pickTrendRunId(task({ result: { run_id: 9, status: "succeeded" } }))).toBe(9);
    expect(pickTrendRunId(task({ result: { run_id: 9, status: "error" } }))).toBeNull();
  });
});

describe("aggregateTrends", () => {
  const run = (rows: { ds?: string; metric?: string; value: number }[]): RunRecord => ({
    summaries: rows.map((r) => ({ dataset: r.ds, metric: r.metric || "mean_acc", value: r.value })),
  });

  it("按（数据集×模型×版本）聚合，基线 = 首个非空实测分，缺席版本断点 null", () => {
    const out = aggregateTrends([
      { task: task({ spec: { version: "v1", target: { profile: "m1" } } }), run: run([{ ds: "ceval", value: 0.6 }]) },
      { task: task({ spec: { version: "v2", target: { profile: "m1" } } }), run: run([{ ds: "ceval", value: 0.7 }]) },
      { task: task({ spec: { version: "v2", target: { profile: "m2" } } }), run: run([{ ds: "ceval", value: 0.5 }]) },
    ]);
    expect(Object.keys(out)).toEqual(["ceval"]);
    const ds = out.ceval;
    expect(ds.metric).toBe("mean_acc");
    expect(ds.axis).toEqual(["v1", "v2"]);
    expect(ds.models.m1).toEqual({ base: 0.6, scores: [0.6, 0.7] });
    expect(ds.models.m2).toEqual({ base: 0.5, scores: [null, 0.5] });
  });

  it("同版本重跑取最新一次（at 比较）；无逐数据集行回退 overall 口径", () => {
    const out = aggregateTrends([
      {
        task: task({ created_at: "2026-11-02T00:00:00+00:00", spec: { version: "v1", target: { profile: "m1" } } }),
        run: run([{ value: 0.5 }]),
      },
      {
        task: task({ created_at: "2026-11-03T00:00:00+00:00", spec: { version: "v1", target: { profile: "m1" } } }),
        run: run([{ value: 0.8 }]),
      },
    ]);
    expect(out["(overall)"].models.m1.scores).toEqual([0.8]);
    expect(out["(overall)"].metric).toBe("mean_acc");
  });
});
