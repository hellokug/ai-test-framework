"""Web 路由的细粒度业务编排（P2-3 路由瘦身：解析/聚合/文件 IO 收口于此）。

与 run_service（执行编排）并列；路由只做参数校验 → 调本层 → 返回。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


def list_perf_datasets() -> list[dict]:
    """性能场景数据集产物清单（模块 J）：stats 摘要 + 时间倒序。

    磁盘枚举收口本层（原则 1：路由不直接读磁盘）；产物目录随数据集设置
    （``<datasets_dir>/datasets/perf``，缺省 ``./data/datasets/perf``）。
    """
    from aite.datasets import userstore

    base = userstore.dataset_dir("perf")
    if not base.is_dir():
        return []
    items = []
    for stats_path in sorted(base.glob("*.stats.json"),
                             key=lambda p: p.stat().st_mtime, reverse=True):
        file_path = stats_path.with_name(
            stats_path.name[:-len(".stats.json")] + ".jsonl")
        items.append({
            "file": file_path.name,
            "path": str(file_path),
            "stats": json.loads(stats_path.read_text(encoding="utf-8")),
            "created_at": datetime.fromtimestamp(
                stats_path.stat().st_mtime).isoformat(timespec="seconds"),
        })
    return items


def parse_jsonl_records(text: str) -> list[dict]:
    """JSONL 文本 → 记录列表；坏行显式报错（原则 9，带行号定位）。"""
    records: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSONL line: {exc}") from exc
    return records


def to_import_cases(records: list[dict], fields: dict[str, str]) -> list[Any]:
    """上传记录 → TestCase 列表（经 LocalFileDataset 的公开转换入口）。"""
    from aite.core.loader import DatasetConfig
    from aite.datasets.local import LocalFileDataset

    config_ = DatasetConfig(type="local", path="uploaded.jsonl", fields=fields)
    cases = LocalFileDataset().to_cases(records, config_, "uploaded")
    for case in cases:
        case.dataset = "uploaded"
    return cases


def select_manual_tasks(results: list[dict], case_result_ids: list[int] | None,
                        limit: int | None) -> list[dict]:
    """人工评测候选筛选：base 变体 → 指定 id（否则取前 N）。"""
    picked = [r for r in results if r.get("variant", "base") == "base"]
    if case_result_ids:
        return [r for r in picked if r["id"] in set(case_result_ids)]
    return picked[:limit]


def compute_platform_stats(runs: list[dict], active_tasks: int) -> dict:
    """平台统计聚合（runs_by_status / 成本合计）。"""
    statuses: dict[str, int] = {}
    for r in runs:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    return {
        "runs_total": len(runs),
        "runs_by_status": statuses,
        "total_cost_usd": round(sum(r.get("cost_usd", 0) or 0 for r in runs), 6),
        "active_tasks": active_tasks,
    }


# ------------------------------------------------------------ 域过滤（§V1 规划 10.3）
DOMAINS = ("functional", "accuracy", "perf", "reliability")
_PERF_ENGINES = frozenset({"evalscope-perf", "locust"})


def run_domain(run: dict) -> str:
    """run → 所属域（单一事实来源，/runs 与 /stats 的 domain 过滤共用）。

    engine 取 config_snapshot.engine（工具域 suite raw 原样入库）；带 engine
    按引擎归类，无 engine = 自研引擎评测 run → accuracy；self-built run 的
    config_snapshot 带 chaos 声明 → reliability。
    """
    config = run.get("config") or {}
    engine = config.get("engine")
    if engine in _PERF_ENGINES:
        return "perf"
    if engine == "pytest":
        return "functional"
    if engine:
        return "accuracy"          # evalscope / evalscope-rageval 等工具评测
    if config.get("chaos"):
        return "reliability"
    return "accuracy"


def filter_runs_by_domain(runs: list[dict], domain: str) -> list[dict]:
    """按域过滤 run 列表；未知域显式报错（原则 9）。"""
    if domain not in DOMAINS:
        raise ValueError(f"未知域 {domain!r}（合法：{'/'.join(DOMAINS)}）")
    return [r for r in runs if run_domain(r) == domain]


async def import_functional_dataset(repo: Any, *, name: str, jsonl: str,
                                    notes: str = "", force: bool = False) -> dict:
    """REST 摄取功能数据集：JSONL 文本 → 临时文件 → 域校验/落盘/登记。"""
    import tempfile

    from aite.functional.ingest import ingest_functional

    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False,
                                     encoding="utf-8") as f:
        f.write(jsonl)
        tmp_path = f.name
    try:
        return await ingest_functional(repo, tmp_path, name, notes=notes,
                                       force=force)
    finally:
        Path(tmp_path).unlink(missing_ok=True)


# 旧产物自愈重建失败过的 ts_path（记忆跳过：产物已删时不再逐次重试）
_TS_REBUILD_SKIPPED: set[str] = set()


def load_run_timeseries(run: dict) -> dict | None:
    """按 run 详情读取压测时序文件；无产出返回 None（404 语义由路由定）。

    旧版产物（v1 缺响应码/缓存命中率键；v2 缺均值行——上游键改名 Avg <指标>
    实踩 test3）读时自愈：调 perf_adapter.rebuild_timeseries 用原始产物重算
    一次并回写；不可为时记忆跳过。懒导入——aite.tools 包 __init__ 注册适配
    器，顶层导入成环。"""
    work_dir = (run.get("details") or {}).get("work_dir")
    ts_path = Path(work_dir) / "timeseries.json" if work_dir else None
    if not ts_path or not ts_path.is_file():
        # 运行中降级：timeseries.json 只在 collect 收口写盘；evalscope-perf 布局
        # 已流式落库逐请求 db、locust 布局逐请求 metrics jsonl——按产物目录布局
        # 路由到各引擎现算部分时序（partial=True），前端 5s 轮询动态刷新曲线。
        # 仅在跑动态启用——终态 run 缺产物保持 None（404 语义不变）。
        if run.get("status") not in ("running", "stopping", "pending") or not work_dir:
            return None
        if (Path(work_dir) / "locust_raw").is_dir():
            from aite.tools.locust_adapter import partial_timeseries  # 懒导入，见 docstring
            return partial_timeseries(Path(work_dir))
        from aite.tools.perf_adapter import DEFAULT_BUCKET_SECONDS, partial_timeseries  # 懒导入，见 docstring
        cfg = run.get("config") if isinstance(run.get("config"), dict) else {}
        bs = (cfg.get("perf") or {}).get("bucket_seconds")
        bucket = (float(bs) if isinstance(bs, (int, float))
                  and not isinstance(bs, bool) and bs > 0 else DEFAULT_BUCKET_SECONDS)
        return partial_timeseries(Path(work_dir), bucket)
    try:
        data = json.loads(ts_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise RuntimeError(f"corrupted timeseries: {exc}") from exc
    if (data.get("version") != 3 and data.get("engine") == "evalscope-perf"
            and str(ts_path) not in _TS_REBUILD_SKIPPED):
        from aite.tools.perf_adapter import rebuild_timeseries  # 懒导入，见 docstring
        rebuilt = rebuild_timeseries(Path(work_dir),  # RISK: 读路径回写重建产物到 work_dir
                                     float(data.get("bucket_seconds") or 5.0))
        if rebuilt is None:
            _TS_REBUILD_SKIPPED.add(str(ts_path))
            return data
        return rebuilt
    if (data.get("engine") == "locust"
            and not (data.get("combined") or [{}])[0].get("resp_codes")
            and str(ts_path) not in _TS_REBUILD_SKIPPED):
        # locust 旧产物自愈（点缺响应码键 → locust_raw jsonl 重算时序）；
        # 命中率取决于旧采集记录有无 cached_tokens——旧采集端不记，按缺测展示
        from aite.tools.locust_adapter import rebuild_timeseries as rebuild_locust_ts  # 懒导入
        rebuilt = rebuild_locust_ts(Path(work_dir))  # RISK: 读路径回写重建产物到 work_dir
        if rebuilt is None:
            _TS_REBUILD_SKIPPED.add(str(ts_path))
            return data
        return rebuilt
    return data


def load_run_partial_stats(run: dict, *, cases_limit: int = 200) -> dict | None:
    """运行中实时统计（Fn/Acc 详情页轮询数据源）：按域路由到适配器 partial 函数。

    功能域解析 results/*.jsonl（harness 逐 case flush）、精度域解析
    reviews/**/*.jsonl（evalscope 逐样本 flush）——两者都是引擎增量落盘产物，
    全量重扫现算（partial=true），前端 5s 轮询即「每跑完一题重算一次」。
    仅运行态启用（running/stopping/pending）：终态由 run_metric_summary
    （/runs/{id} summaries，DB 权威）接替，此处返回 None（404 语义由路由定）。
    非 Fn/Acc 域（perf/reliability/自研引擎）返回 None；懒导入——aite.tools
    包 __init__ 注册适配器，顶层导入成环。"""
    if run.get("status") not in ("running", "stopping", "pending"):
        return None
    work_dir = (run.get("details") or {}).get("work_dir")
    if not work_dir:
        return None
    domain = run_domain(run)
    if domain == "functional":
        from aite.tools.pytest_adapter import partial_stats  # 懒导入，见 docstring
        return partial_stats(Path(work_dir), cases_limit=cases_limit)
    if domain == "accuracy":
        from aite.tools.evalscope_adapter import partial_stats  # 懒导入，见 docstring
        return partial_stats(Path(work_dir))
    return None


def load_run_requests(run: dict, *, level: str | None = None,
                      failed: bool = False, q: str = "",
                      offset: int = 0, limit: int = 50) -> dict | None:
    """压测每请求留痕查询（perf/locust 统一形状；详情页「请求留痕」tab 数据源）。

    locust：各档 locust_raw/locust_u*_trace.jsonl 由采集端实时落盘（运行中
    即可查）；perf：request_trace.jsonl 在 collect 收口导出，运行中不可查
    （available=False 提示），旧版产物终态无该文件时读路径现场自愈导出
    （RISK: 回写产物，同 rebuild_timeseries 口径）。无 work_dir / 无压测产物
    → None（404 语义由路由定）。"""
    work_dir = (run.get("details") or {}).get("work_dir")
    if not work_dir:
        return None
    root = Path(work_dir)
    if (root / "locust_raw").is_dir():
        from aite.tools.locust_adapter import read_request_trace  # 懒导入，见 load_run_timeseries
        return read_request_trace(root, level=level, failed=failed, q=q,
                                  offset=offset, limit=limit)
    if (root / "perf_raw").is_dir():
        from aite.tools.perf_adapter import read_request_trace  # 懒导入
        if not (root / "request_trace.jsonl").is_file():
            if run.get("status") in ("running", "stopping", "pending"):
                return {"available": False,
                        "reason": "运行中：请求留痕在收尾收集时生成",
                        "items": [], "total": 0, "levels": []}
            from aite.tools.perf_adapter import rebuild_request_trace  # 懒导入
            if not rebuild_request_trace(root):
                return {"available": False,
                        "reason": "逐请求库无已提交请求行，无留痕可导出",
                        "items": [], "total": 0, "levels": []}
        return read_request_trace(root, level=level, failed=failed, q=q,
                                  offset=offset, limit=limit)
    return None


# 逐样本字段截断上限：详情页只需要可判定 + 可定位的量，全文走 work_dir 落盘产物
_SAMPLE_CLIP = {"question": 300, "prediction": 2000, "explanation": 500}


def _clip(text: Any, limit: int) -> str:
    if text is None:
        return ""
    s = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit] + "…"


def _sample_message_text(messages: Any) -> str:
    """messages 首条 user 内容 → 纯文本摘要（content 可能是字符串或分块列表）。"""
    for m in messages or []:
        if (m or {}).get("role") != "user":
            continue
        content = m.get("content")
        if isinstance(content, list):
            content = "\n".join(str(b.get("text") or "") for b in content
                                if isinstance(b, dict))
        return str(content or "")
    return ""


def _sample_row(raw: dict, dataset: str) -> dict:
    """reviews jsonl 行（evalscope 逐样本评分）→ 详情页行；缺字段全部容忍。"""
    ss = raw.get("sample_score") or {}
    sc = ss.get("score") or {}
    values = sc.get("value") if isinstance(sc.get("value"), dict) else {}
    main = sc.get("main_score_name")
    value = values.get(main) if main else None
    if value is None and values:
        value = next(iter(values.values()), None)
    meta = ss.get("sample_metadata") or raw.get("sample_metadata") or {}
    return {
        "dataset": dataset,
        "index": raw.get("index"),
        "sample_id": ss.get("sample_id"),
        "score": value,
        "status": sc.get("status"),
        "passed": (value >= 1.0) if isinstance(value, (int, float)) else None,
        "extracted_prediction": _clip(sc.get("extracted_prediction"), 200),
        "prediction": _clip(sc.get("prediction"), _SAMPLE_CLIP["prediction"]),
        "judge_summary": sc.get("judge_summary"),
        "explanation": _clip(sc.get("explanation"), _SAMPLE_CLIP["explanation"]),
        "target": _clip(raw.get("target"), 200),
        "correct_answer": _clip(meta.get("correct_answer"), 200),
        "question": _clip(_sample_message_text(raw.get("messages")),
                          _SAMPLE_CLIP["question"]),
    }


def load_run_samples(run: dict, *, limit: int = 200, offset: int = 0,
                     wrong_only: bool = False) -> dict | None:
    """读 run.details.work_dir 下 reviews/**/*.jsonl（evalscope 逐样本评分契约）。

    返回 {items, total, wrong, passed, error, datasets}：wrong=答错
    （passed=False），passed=答对，error=执行失败/未出分（value 缺失，如模型
    调用异常）。run 无 work_dir 或无逐样本产物返回 None（404 语义由路由定
    ——自研引擎域与旧运行没有该产物）。坏行跳过不致命（单行损坏不该拖垮整页）。
    wrong_only 只留 passed=False 的行。
    """
    work_dir = (run.get("details") or {}).get("work_dir")
    if not work_dir:
        return None
    files = sorted(Path(work_dir).glob("reviews/**/*.jsonl"))
    if not files:
        return None
    rows: list[dict] = []
    wrong = 0
    passed_ct = 0
    error_ct = 0
    for p in files:
        dataset = p.stem.removesuffix("_default")
        with p.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except ValueError:
                    continue
                row = _sample_row(raw, dataset)
                # RISK: 统计口径——value 缺失（passed=None）一律计执行失败，不进答错
                if row["passed"] is False:
                    wrong += 1
                elif row["passed"] is True:
                    passed_ct += 1
                else:
                    error_ct += 1
                if wrong_only and row["passed"] is not False:
                    continue
                rows.append(row)
    return {"items": rows[offset:offset + limit], "total": len(rows),
            "wrong": wrong, "passed": passed_ct, "error": error_ct,
            "datasets": sorted({r["dataset"] for r in rows})}


def load_run_logs(run: dict, *, scope: str = "logs", max_bytes: int = 200_000) -> dict | None:
    """读 run.details.work_dir 执行日志/产物（四域通用），按 group 分型。

    scope="logs"（缺省，兼容旧口径）：只收 logs/*.log 执行日志，group 恒为
    "logs"。scope="all"：work_dir 一层全产物分型——logs/（执行日志）、
    junit/（junit 报告）、results/（用例原始留痕）、根目录散文件（run_state.json
    等，组 root）、其余子目录以目录名为组兜底；只走一层不递归。

    返回 {items: [{name, path, size, content, group}], work_dir}：content 为
    文件全文（超 max_bytes 从头截断只留尾部并标注——诊断看尾部足够）。run 无
    work_dir 返回 None（404 语义由路由定——极旧运行无 details）；目录不存在/
    为空返回空 items（200：「场景启动前」fail-fast 的 run 本来就没有产物，
    报错文本走任务详情错误横幅）。单个坏文件读取失败跳过，不拖垮其余。
    """
    work_dir = (run.get("details") or {}).get("work_dir")
    if not work_dir:
        return None
    root = Path(work_dir)
    if not root.is_dir():
        # work_dir 已登记但目录尚未创建（起跑极早窗口）/已被清理 → 空产物
        # （docstring 口径本就承诺目录不存在返回空 items；scope=all 的 iterdir
        # 不兜住会 500）
        return {"items": [], "work_dir": str(work_dir)}
    picked: list[tuple[str, Path]] = []
    if scope == "all":
        for p in sorted(root.iterdir()):
            if p.is_dir():
                picked.extend((p.name, f) for f in sorted(p.iterdir()) if f.is_file())
            elif p.is_file():
                picked.append(("root", p))
    else:
        picked = [("logs", p) for p in sorted(root.glob("logs/*.log"))]
    rank = {"logs": 0, "junit": 1, "results": 2, "root": 3}
    picked.sort(key=lambda t: (rank.get(t[0], 9), t[0], t[1].name))
    items: list[dict] = []
    for group, p in picked:
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        # RISK: size 是原始字节数，content 可能只是尾部（截断时标注在前）
        size = len(raw)
        content = raw.decode("utf-8", errors="replace")
        if size > max_bytes:
            content = (f"（日志 {size} 字节，超过 {max_bytes}，仅保留尾部）\n"
                       + raw[-max_bytes:].decode("utf-8", errors="replace"))
        items.append({"name": p.name, "path": str(p), "size": size,
                      "content": content, "group": group})
    return {"items": items, "work_dir": str(work_dir)}


__all__ = ["compute_platform_stats", "filter_runs_by_domain",
           "import_functional_dataset", "load_run_logs", "load_run_partial_stats",
           "load_run_samples",
           "load_run_timeseries",
           "parse_jsonl_records", "run_domain", "select_manual_tasks",
           "to_import_cases"]
