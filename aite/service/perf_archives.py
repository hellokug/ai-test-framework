"""压测版本结果归档与对比（手动归档 + 人工参数，V1 归档对比功能）。

归档：perf 域 run 收口后由人在「版本归档」页 / 任务详情页手动发起——快照
overall / 档级指标 + 阈值 / SLA 结论 + 负载档案，连同人工填写的部署 / 输入
参数（batch_size、部署形态等 KV 行）落 perf_archive。同一 run 只允许一档
（重复 409）；同一版本允许多档——参数不同正是对比的意义。分析只读归档表，
不扫原始 run（与 functional version_result 同原则）。

对比：任意 2~N 条归档按指标并集矩阵并排，Δ 与判定相对基线归档；方向单一
来源 perf_common.LOWER_IS_BETTER（越低越好指标下降 = 改善，反之劣化），
判定语义与 functional 质量大屏同构：改善 / 劣化 / 持平 / 新增 / 缺失。
"""

from __future__ import annotations

import logging
from typing import Any

from aite.core.types import TASK_TERMINAL

logger = logging.getLogger("aite.service.perf_archives")

PERF_PREFIX = "perf:"

# 判定词表（前端直接渲染中文，不另做映射）
VERDICT_IMPROVED = "改善"
VERDICT_DEGRADED = "劣化"
VERDICT_SAME = "持平"
VERDICT_ADDED = "新增"
VERDICT_MISSING = "缺失"


def _model_of(config: dict) -> str:
    target = config.get("target") or {}
    if isinstance(target, dict):
        return str(target.get("profile") or target.get("model") or "")
    return str(target or "")


async def snapshot_run(repo: Any, *, run_id: str) -> dict:
    """run 行 + 统计摘要 → 归档结果快照。

    守卫：run 不存在 → KeyError（404）；未收口 / 无压测统计摘要 →
    ValueError（422）。overall 行（dataset=None）与档级行（dataset=perf:*）
    分别提取，值统一 round(6)；details.perf 的 threshold_verdict/sla/load
    有则随档（老运行可缺）。
    """
    run = await repo.get_run(run_id)
    if run is None:
        raise KeyError(f"run {run_id} 不存在")
    if run.get("status") not in TASK_TERMINAL:
        raise ValueError(f"run 尚未收口（status={run.get('status')}），不能归档")
    summaries = await repo.list_metric_summaries(run_id)
    overall: dict[str, float] = {}
    levels: dict[str, dict[str, float]] = {}
    for s in summaries:
        if s.get("value") is None:
            continue
        dataset = s.get("dataset")
        value = round(float(s["value"]), 6)
        if not dataset:
            overall[str(s["metric"])] = value
        elif str(dataset).startswith(PERF_PREFIX):
            levels.setdefault(str(dataset), {})[str(s["metric"])] = value
    if not overall and not levels:
        raise ValueError("该 run 无压测统计摘要（overall / 档级行均空），不能归档")
    perf = (run.get("details") or {}).get("perf") or {}
    config = run.get("config") or {}
    details: dict[str, Any] = {"overall": overall, "levels": levels}
    for key in ("threshold_verdict", "sla", "load"):
        if perf.get(key) is not None:
            details[key] = perf[key]
    return {"run_id": run_id, "run_name": run.get("run_name", ""),
            "status": run.get("status", ""), "finished_at": run.get("finished_at"),
            "engine": str(config.get("engine") or ""), "model": _model_of(config),
            "details": details}


async def archive_from_run(repo: Any, *, run_id: str, version: str,
                           params: dict | None = None, notes: str = "",
                           task_id: str | None = None,
                           task_name: str | None = None) -> dict:
    """手动归档入口：version 必填（422），快照 + 人工参数一次成型落一档。

    同 run 重复归档由 repo.create_perf_archive 查重抛 FileExistsError（409）；
    params 键空串行剔除，值原样存 JSON（前端传字符串，数字/布尔也兼容）。
    """
    version = str(version or "").strip()
    if not version:
        raise ValueError("归档需标注被测版本（version）")
    snap = await snapshot_run(repo, run_id=run_id)
    clean_params = {str(k): v for k, v in dict(params or {}).items()
                    if str(k).strip()}
    return await repo.create_perf_archive({
        "run_id": run_id,
        "task_id": task_id,
        "task_name": task_name or "",
        "engine": snap["engine"],
        "version": version,
        "model": snap["model"],
        "params": clean_params,
        "notes": str(notes or ""),
        "details": snap["details"],
    })


def _metric_maps(row: dict) -> tuple[dict, dict]:
    details = row.get("details") or {}
    return details.get("overall") or {}, details.get("levels") or {}


def _compare_row(rows: list[dict], ids: list[str], baseline: str,
                 scope: str, key: str, lower_is_better: bool) -> dict:
    """单指标行：各归档取值 + 相对基线的 Δ/判定（基线自身不判）。"""
    values: dict[str, float] = {}
    for row, aid in zip(rows, ids, strict=True):
        overall, levels = _metric_maps(row)
        source = overall if scope == "overall" else levels.get(scope) or {}
        raw = source.get(key)
        if raw is not None:
            values[aid] = round(float(raw), 6)
    base_val = values.get(baseline)
    delta: dict[str, float | None] = {}
    verdict: dict[str, str] = {}
    for aid in ids:
        if aid == baseline:
            continue
        val = values.get(aid)
        if base_val is None:   # 基线缺该指标：其余档的值成「新增」
            delta[aid] = None
            verdict[aid] = VERDICT_ADDED
            continue
        if val is None:        # 该档缺基线有的指标
            delta[aid] = None
            verdict[aid] = VERDICT_MISSING
            continue
        d = round(val - base_val, 6)
        delta[aid] = d
        if d == 0:
            verdict[aid] = VERDICT_SAME
        elif (d < 0) == lower_is_better:   # 越低越好且降了 / 越高越好且升了
            verdict[aid] = VERDICT_IMPROVED
        else:
            verdict[aid] = VERDICT_DEGRADED
    return {"key": key, "scope": scope, "lower_is_better": lower_is_better,
            "values": values, "delta": delta, "verdict": verdict}


def compute_compare(rows: list[dict], *, baseline: str | None = None) -> dict:
    """纯函数：归档行（列表顺序即对比列序）→ 指标并集矩阵 + Δ 判定 + KPI。

    指标并集键序：基线键优先（保持归档时的摘要行序），其余归档的新键按出现
    顺序追加。方向单一来源 perf_common.LOWER_IS_BETTER（懒导入：service 不在
    顶层依赖 tools）；判定相对 baseline 归档，delta = 该档值 − 基线值。
    """
    if len(rows) < 2:
        raise ValueError("对比至少需要 2 条归档（ids 逗号分隔传 ≥2 个）")
    ids = [str(r["id"]) for r in rows]
    baseline = str(baseline or ids[0])
    if baseline not in ids:
        raise ValueError(f"基线归档 {baseline} 不在对比列表内")
    # 懒导入：分层合同 service->tools 合法但按惯例不进顶层（避免环依赖风险）
    from aite.tools.perf_common import LOWER_IS_BETTER  # noqa: PLC0415

    base_row = next(r for r in rows if str(r["id"]) == baseline)
    base_overall, base_levels = _metric_maps(base_row)
    overall_keys = [str(k) for k in base_overall]
    level_keys: list[tuple[str, str]] = [
        (str(lv), str(k)) for lv in base_levels for k in base_levels[lv]]
    for row in rows:
        overall, levels = _metric_maps(row)
        for k in overall:
            if str(k) not in overall_keys:
                overall_keys.append(str(k))
        for lv, metrics in levels.items():
            for k in metrics:
                pair = (str(lv), str(k))
                if pair not in level_keys:
                    level_keys.append(pair)
    matrix = [_compare_row(rows, ids, baseline, "overall", k,
                           k in LOWER_IS_BETTER)
              for k in overall_keys]
    matrix += [_compare_row(rows, ids, baseline, lv, k,
                            k in LOWER_IS_BETTER)
               for lv, k in level_keys]
    kpi: dict[str, dict[str, int]] = {}
    for aid in ids:
        if aid == baseline:
            continue
        verdicts = [m["verdict"][aid] for m in matrix]
        kpi[aid] = {VERDICT_IMPROVED: verdicts.count(VERDICT_IMPROVED),
                    VERDICT_DEGRADED: verdicts.count(VERDICT_DEGRADED),
                    VERDICT_SAME: verdicts.count(VERDICT_SAME),
                    VERDICT_ADDED: verdicts.count(VERDICT_ADDED),
                    VERDICT_MISSING: verdicts.count(VERDICT_MISSING)}
    return {"baseline": baseline, "archives": rows, "rows": matrix, "kpi": kpi}


async def compare(repo: Any, *, ids: list[str],
                  baseline: str | None = None) -> dict:
    """读侧聚合：逐 id 取档（顺序 = 列序），缺档 ValueError → 422。"""
    wanted = [str(i).strip() for i in ids if str(i).strip()]
    rows = []
    for aid in wanted:
        row = await repo.get_perf_archive(aid)
        if row is None:
            raise ValueError(f"归档 {aid} 不存在")
        rows.append(row)
    return compute_compare(rows, baseline=baseline)
