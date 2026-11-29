"""执行机纳管 service（模块 G）：派发/回传/停止信令/产物回传的业务编排。

形态：拉取式 agent（出站 HTTP）+ 结果 HTTP 回传 master 统一入库。
一期范围：压测域两引擎（evalscope-perf / locust）；协议与引擎域解耦，
二期放开其他域只需改白名单。全部函数 async（Web 直接 await；CLI 派发
经 asyncio.run 桥接，见 cli/main.py）。

产物回传双通道（2026-11-29 远程执行观测补齐）：①运行中增量——agent 把
日志追加与 benchmark_data.db 快照（sqlite backup API + gzip）经
POST /agent-tasks/{id}/files 周期上传，master 落盘派发期预建的 work_dir，
现有读取链路（logs tab / partial timeseries）零改动生效；②终态随
result payload 附 files（work_dir 全树文本产物 gzip_b64，.db 除外）。
"""

from __future__ import annotations

import base64
import contextlib
import gzip
import json
import os
import tempfile
from dataclasses import fields as dataclass_fields
from datetime import datetime
from pathlib import Path
from typing import Any

from aite import config
from aite.tools.base import ToolMetricRow, ToolRunResult
from aite.utils.logging import get_logger

logger = get_logger(__name__)

# 一期压测域白名单（master 派发侧与 agent 执行侧双保险）
AGENT_ENGINES = ("evalscope-perf", "locust")
STALE_AFTER_SECONDS = 30.0   # 心跳超时判定

# agent_task 状态机（拉取式停止协议）：queued → dispatched → running →
# （stopping | force_stopping）→ done/error/stale。stopping=立即停止（排空
# 在途后收口）、force_stopping=强制停止（在途即弃）——master 停止 perf 任务
# 时落此二态，agent 侧执行循环轮询消费置 ToolRunControl 事件，产物照常回传。
AGENT_TASK_ACTIVE = ("queued", "dispatched", "running")
AGENT_TASK_STOPPING = ("stopping", "force_stopping")
AGENT_TASK_TERMINAL = ("done", "error", "stale")

# 终态产物回传单文件上限：超过跳过并记入 payload.files_skipped（master 端
# 该文件缺失）；benchmark_data.db 走运行中快照通道，不进终态 payload。
TRANSFER_FILE_CAP = 50 * 1024 * 1024

# 终态回传排除项：timeseries.json 已单独随 payload.timeseries 走；侧车缓存
# 是 master 读取方私有加速层，agent 侧不产生也无回传意义。
_TRANSFER_EXCLUDED = {"timeseries.json", "timeseries_partial_cache.json"}
# 文本产物后缀白名单（.db* 天然排除；无后缀二进制不在内）
_TRANSFER_SUFFIXES = (".json", ".jsonl", ".txt", ".html", ".log", ".csv")


async def _find_agent(repo: Any, node: str) -> dict | None:
    """按名称或 id 查执行机（派发与运行时前置校验共用）。"""
    agents = await repo.list_agents()
    return next((a for a in agents
                 if a["id"] == node or a["name"] == node), None)


async def validate_agent_target(repo: Any, spec: dict, node: str) -> str:
    """运行时指定执行机的同步前置校验（POST run/retry body.agent）。

    节点存在（名称或 id）+ 任务引擎在 AGENT_ENGINES 白名单，不合法抛
    ValueError（router 映射 422），返回节点 id。完整派发校验（工具域等）
    仍在 dispatch_task 异步执行前把关，这里只挡「弹窗选完立即报错」的
    即时用户错误。"""
    found = await _find_agent(repo, node)
    if found is None:
        raise ValueError(f"执行机不存在: {node}")
    engine = spec.get("engine")
    if engine not in AGENT_ENGINES:
        raise ValueError(f"执行机一期仅支持 {list(AGENT_ENGINES)}，"
                         f"任务引擎 {engine!r} 不支持远程派发")
    return found["id"]


async def dispatch_task(repo: Any, raw: dict, node: str | None = None) -> dict:
    """校验并创建派发任务：工具域校验 + 引擎白名单 + 节点存在性（名称或 id）。"""
    from aite.service import resolve_suite

    sreq = resolve_suite(raw)
    if not sreq.is_tool:
        raise ValueError("agent dispatch 只支持工具域 suite（engine 字段）")
    engine = raw.get("engine")
    if engine not in AGENT_ENGINES:
        raise ValueError(f"agent dispatch 一期仅支持 {list(AGENT_ENGINES)}，"
                         f"收到 {engine!r}")
    node_id = None
    if node is not None:
        found = await _find_agent(repo, node)
        if found is None:
            raise ValueError(f"执行机不存在: {node}")
        node_id = found["id"]
    return await repo.create_agent_task(sreq.run_name, engine, raw, node_id)


async def sweep_stale(repo: Any) -> int:
    """懒式 stale 回收（路由在 agents 相关请求时顺带调用）。"""
    return await repo.sweep_stale_agents(STALE_AFTER_SECONDS)


async def receive_result(repo: Any, task: dict, payload: dict) -> dict:
    """回传结果入库：master 按派发期预建目录落产物 → ToolRunResult 重建 → 统一入库。

    payload：{status: done|error, error?, rows, raw_score, failures,
              report_files, perf, timeseries?, files?: {相对路径: gzip_b64}}
    返回 {run_id, status}。error 回传同样收口 run 行（保留审计，与本地执行
    失败路径一致）。派发期 master 预建了 run 行/work_dir（SuiteTaskExecutor
    agent 分流），此处复用同一 run_id 与目录——运行中增量落盘的日志与
    benchmark_data.db 快照（files 端点）已在同目录，终态 files 补齐其余产物；
    CLI 直派（`aite run --agent`）无预建时回退新建，兼容旧路径。
    """
    from aite.core.types import utcnow
    from aite.tools import parse_tool_suite, persist_tool_result

    status = payload.get("status", "error")
    prev = task.get("result") or {}
    work_dir = (Path(prev["work_dir"]) if prev.get("work_dir")
                else _agent_work_dir(task["run_name"]))
    work_dir.mkdir(parents=True, exist_ok=True)
    run_id = prev.get("run_id")
    # timeseries 先落盘再重建（_rebuild_result 按文件存在性登记 report_files）
    timeseries = payload.get("timeseries")
    if timeseries is not None:
        (work_dir / "timeseries.json").write_text(
            json.dumps(timeseries, ensure_ascii=False), encoding="utf-8")
    staged = _stage_payload_files(work_dir, payload.get("files") or {})
    result = _rebuild_result(payload, work_dir, staged)

    if status == "done":
        run = await persist_tool_result(task["suite_raw"], repo, result,
                                        work_dir, run_id=run_id)
        await repo.update_agent_task(
            task["id"], status="done",
            result={"status": run.status, "run_id": run.run_id,
                    "work_dir": str(work_dir), "agent": prev.get("agent")})
        return {"run_id": run.run_id, "status": run.status}

    await repo.update_agent_task(task["id"], status="error",
                                 error=payload.get("error"),
                                 result={"work_dir": str(work_dir),
                                         "agent": prev.get("agent")})
    if run_id is not None:
        # 预建 run 行复用：终止在同一行（详情页/执行历史轮 run_id 稳定）
        await repo.update_run(run_id, status="error",
                              error=str(payload.get("error", "unknown"))[:2000],
                              finished_at=utcnow(),
                              details={"work_dir": str(work_dir)})
        return {"run_id": run_id, "status": "error"}
    req, cfg_snapshot = parse_tool_suite(task["suite_raw"])
    suite_id = await repo.upsert_suite(req.run_name, cfg_snapshot)
    run_id = await repo.create_run(req.run_name, cfg_snapshot, suite_id)
    await repo.update_run(run_id, status="error",
                          error=str(payload.get("error", "unknown"))[:2000],
                          finished_at=utcnow(),
                          details={"work_dir": str(work_dir)})
    return {"run_id": run_id, "status": "error"}


def serialize_result(result: ToolRunResult, work_dir: Path) -> dict:
    """agent 侧：ToolRunResult + timeseries + work_dir 文本产物 → 可回传 payload。

    files：work_dir 全树文本产物（.db* 天然排除、timeseries.json 已单独随
    payload.timeseries）按相对路径 gzip_b64，master 端按原布局落盘重建
    （日志 tab / 请求留痕 / 报告链接全部可用）；超 cap 单文件跳过记入
    files_skipped。benchmark_data.db 走运行中快照通道（files 端点
    replace），终态前最后一次快照即最新数据，不重复进终态 payload。
    """
    files, skipped = collect_transfer_files(work_dir)
    payload: dict[str, Any] = {
        "status": "done",
        "rows": [{k: getattr(r, k) for k in (f.name for f in dataclass_fields(r))}
                 for r in result.rows],
        "raw_score": result.raw_score,
        "failures": result.failures,
        "report_files": result.report_files,
        "perf": result.perf,
        "subsets": result.subsets,
        "files": files,
    }
    if skipped:
        payload["files_skipped"] = skipped
    ts_path = work_dir / "timeseries.json"
    if ts_path.is_file():
        with contextlib.suppress(ValueError):
            payload["timeseries"] = json.loads(
                ts_path.read_text(encoding="utf-8"))   # 损坏时序不阻断回传
    return payload


def agent_work_dir(run_name: str, stamp: str | None = None) -> Path:
    """master 侧回传产物重建目录：派发期（SuiteTaskExecutor 分流）定死 stamp，
    运行中增量通道（files 端点）与终态回传统一落同一目录。"""
    stamp = stamp or datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    return Path(config.DEFAULT_REPORTS_DIR) / "agent" / run_name / stamp


def stage_transfer_file(work_dir: Path, rel_path: str, *, mode: str,
                        encoding: str, data: str) -> Path:
    """上传产物落盘（运行中增量通道）：路径穿越校验 → 解码 → append/原子替换。

    mode=append（日志增量，字节追加）、replace（db 快照等，临时文件 +
    os.replace 原子替换——partial 管线可能正打开旧快照读，非原子写会被
    读到中间态）。master 读取方占用旧快照时 os.replace 抛 PermissionError，
    调用方（路由层）映射 409 让 agent 下轮重传。
    """
    # RISK: rel_path 来自 agent 上报，穿越校验必须先行——resolve 后仍须在
    # work_dir 内，否则 agent 可借上传通道写 master 任意文件
    root = work_dir.resolve()
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"非法产物路径（越出 work_dir）: {rel_path}")
    if mode not in ("append", "replace"):
        raise ValueError(f"mode 须为 append / replace，收到 {mode!r}")
    if encoding not in ("utf8", "gzip_b64"):
        raise ValueError(f"encoding 须为 utf8 / gzip_b64，收到 {encoding!r}")
    raw = (data.encode("utf-8") if encoding == "utf8"
           else gzip.decompress(base64.b64decode(data)))
    target.parent.mkdir(parents=True, exist_ok=True)
    if mode == "append":
        with open(target, "ab") as fh:
            fh.write(raw)
        return target
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), suffix=".upload")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, target)   # RISK: Windows 读取方占用 → PermissionError（上抛映射 409）
    except PermissionError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    return target


def collect_transfer_files(work_dir: Path) -> tuple[dict[str, str], list[str]]:
    """agent 侧终态回传清单：work_dir 全树文本产物 → ({相对路径: gzip_b64},
    超限/读取失败跳过清单）。"""
    files: dict[str, str] = {}
    skipped: list[str] = []
    for path in sorted(work_dir.rglob("*")):
        if not path.is_file() or path.suffix not in _TRANSFER_SUFFIXES:
            continue
        rel = path.relative_to(work_dir).as_posix()
        if rel in _TRANSFER_EXCLUDED:
            continue
        try:
            blob = path.read_bytes()
        except OSError:
            skipped.append(rel)
            continue
        if len(blob) > TRANSFER_FILE_CAP:
            skipped.append(rel)
            continue
        files[rel] = base64.b64encode(gzip.compress(blob)).decode("ascii")
    return files, skipped


# ---------------------------------------------------------------- internal

def _agent_work_dir(run_name: str) -> Path:
    """兼容旧入口（CLI 直派回传统一目录）；派发期定死 stamp 走 agent_work_dir。"""
    return agent_work_dir(run_name)


def _stage_payload_files(work_dir: Path,
                         files: dict[str, str]) -> dict[str, Path]:
    """终态 payload.files 逐文件落盘；单文件失败只跳过该文件不阻断回传入库。"""
    staged: dict[str, Path] = {}
    for rel, blob in files.items():
        try:
            staged[rel] = stage_transfer_file(work_dir, rel, mode="replace",
                                              encoding="gzip_b64", data=blob)
        except (ValueError, OSError, EOFError) as exc:
            logger.warning("回传产物落盘失败（跳过）: %s: %s", rel, exc)
    return staged


def _rebuild_result(payload: dict, work_dir: Path,
                    staged: dict[str, Path] | None = None) -> ToolRunResult:
    """回传 payload → ToolRunResult（report_files 指向 master 侧重建目录）。"""
    valid = {f.name for f in dataclass_fields(ToolMetricRow)}
    rows = [ToolMetricRow(**{k: v for k, v in row.items() if k in valid})
            for row in payload.get("rows", [])]
    report_files: dict[str, str] = {}
    ts_path = work_dir / "timeseries.json"
    if ts_path.is_file():
        report_files["timeseries.json"] = str(ts_path)
    for path in (staged or {}).values():
        report_files[path.name] = str(path)   # basename 键对齐 glob_report_files 口径
    return ToolRunResult(
        rows=rows,
        raw_score=payload.get("raw_score") or {},
        failures=payload.get("failures") or [],
        report_files=report_files,
        perf=payload.get("perf") or {},
        subsets=payload.get("subsets") or {},
    )
