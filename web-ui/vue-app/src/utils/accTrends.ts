/** 精度趋势聚合纯函数（移植 v1 api-acc3.js wireAccTrends 的聚合口径）：
 * 终态成功 + spec 带 version + 非 judge_calibration 的任务取最新成功轮 run 指标
 * 摘要，按（数据集 × 模型 × 版本）聚合；基线 = 该模型同数据集最早一次实测分；
 * 同版本重跑取最新一次；版本轴按最早出现时间排。fetch 侧由页面负责。 */
import type { RunRecord, Task, TrendDataset } from "../types";

/** 任务 → 参与聚合的 run_id：最新成功轮优先；有历史无成功轮不入趋势；
 * 旧数据无 history 回退 result 快照（run 挂了的旧行按失败排除） */
export function pickTrendRunId(t: Task): number | null {
  const rounds = (t.history || []).filter((r) => r.status === "succeeded" && r.run_id);
  if (rounds.length) return rounds[rounds.length - 1].run_id ?? null;
  if ((t.history || []).length) return null;
  return t.result && t.result.status !== "error" && t.result.run_id ? t.result.run_id : null;
}

export function trendCandidates(tasks: Task[]): Task[] {
  return tasks.filter(
    (t) => t.status === "succeeded" && t.spec?.version && t.spec?.task_type !== "judge_calibration",
  );
}

export interface TrendInput {
  task: Task;
  run: RunRecord;
}

/** （数据集 × 模型 × 版本）聚合 → 数据集 → {metric, 版本轴, 模型分序列}；
 * 无逐数据集摘要行回退 overall 行（口径标 "(overall)"） */
export function aggregateTrends(inputs: TrendInput[]): Record<string, TrendDataset> {
  const byDs: Record<
    string,
    { metric: string; latest: string; models: Record<string, Record<string, { v: number; at: string }>> }
  > = {};
  for (const { task, run } of inputs) {
    const model = task.spec?.target?.profile || task.spec?.target?.model || "-";
    const at = task.finished_at || task.started_at || task.created_at || "";
    const version = String(task.spec?.version || "");
    const rows = (run.summaries || []).filter((s) => s.dataset && s.value != null);
    const put = (ds: string, metric: string, v: number) => {
      const entry = byDs[ds] || (byDs[ds] = { metric, latest: "", models: {} });
      if (at >= entry.latest) {
        entry.latest = at;
        entry.metric = metric;
      }
      const mm = entry.models[model] || (entry.models[model] = {});
      const cur = mm[version];
      // RISK: 字符串时间比较，混入无时区尾缀的旧值时序可能偏差（ISO 同构时正确）
      if (!cur || at >= cur.at) mm[version] = { v, at };
    };
    if (rows.length) {
      rows.forEach((s) => put(String(s.dataset), String(s.metric || ""), Number(s.value)));
    } else {
      const ov = (run.summaries || []).find((s) => !s.dataset) || null;
      const v = ov && ov.value != null ? Number(ov.value) : typeof run.overall_score === "number" ? run.overall_score : null;
      if (v != null) put("(overall)", String(ov?.metric || "overall"), v);
    }
  }
  const out: Record<string, TrendDataset> = {};
  for (const [ds, meta] of Object.entries(byDs)) {
    const vAt: Record<string, string> = {};
    for (const vers of Object.values(meta.models)) {
      for (const [v, x] of Object.entries(vers)) {
        if (!(v in vAt) || x.at < vAt[v]) vAt[v] = x.at; // 版本轴按最早出现时间排
      }
    }
    const axis = Object.keys(vAt).sort((a, b) => (vAt[a] < vAt[b] ? -1 : 1));
    const models: TrendDataset["models"] = {};
    for (const [m, vers] of Object.entries(meta.models)) {
      const scores = axis.map((v) => (vers[v] ? vers[v].v : null)); // 缺席版本断点
      models[m] = { base: scores.find((x) => x != null) ?? 0, scores };
    }
    out[ds] = { metric: meta.metric, axis, models };
  }
  return out;
}
