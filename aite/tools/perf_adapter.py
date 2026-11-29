"""evalscope-perf 适配器（模块 E：性能测试执行引擎）。

suite yaml 写 ``engine: evalscope-perf`` 即路由到本适配器；压测委托给
evalscope perf 子命令（vLLM 社区同源的 LLM 压测方案：aiohttp + 多 worker，
TTFT/TPOT/ITL/吞吐原生分档），aite 负责编排与统一入库——不自研压测客户端
（单进程 asyncio 客户端在高并发下自身即瓶颈，测的是客户端排队不是服务端）。

**负载**（``dataset`` / ``prompt`` / ``synthetic`` 三选一）：

- ``dataset``：本地 jsonl/csv 文件，行数 = 条数，输入键同平台数据集约定
  （input/question/instruction/prompt/query/user 取首个命中）；适配器导出为
  逐行 prompt 文件（evalscope ``custom`` 数据集），打流时逐条取用
- ``prompt``：固定提示词
- ``synthetic``：合成负载 {count, prompt_length}——确定性生成固定输入
  （输入一致则输出分布一致，曲线可比）
- ``max_tokens``：标量 = 定长；``[min, max]`` = 每请求均匀采样（输出长度分布）。
  优先级：任务显式配置 > 平台数据集 meta（同名 ``.stats.json`` 的
  ``output_tokens``，任务未配时定长兜底，输出对齐场景设计）
- ``min/max_prompt_length`` + ``tokenizer_path``：按真实 token 数过滤输入

**生成/采样参数**（显式配置才上 CLI，留空 = 端点缺省）：``temperature`` /
``top_p`` / ``top_k`` / ``min_tokens`` / ``frequency_penalty`` /
``repetition_penalty`` / ``seed`` / ``stop``（标量或数组）/
``query_template``（请求体 JSON 模板，``messages`` 由负载填充，``@file``
引用文件）/ ``apply_chat_template``（bool；chat 与 completions 端点二选）。
``custom_json``：表单兜底透传（对象，键 snake → ``--kebab`` CLI 旗标，
值标量/标量数组/bool；展开在显式旗标之后，同键兜底覆盖，见
``expand_extra_flags``）。

**模式**（``perf.mode`` 四选一；省略 = 兼容直配 ``parallel``/``number``）：

- ``baseline``：固定并发基准 → 单值 ``--parallel``
- ``ramp``：并发爬坡（``ramp: {from, to, step}`` 自动展开为梯度，``to`` 必含，
  不手写档位数组）→ 多值 ``--parallel``；配 ``ramp.sla`` 后转为逐档熔断执行
- ``probe``：摸高（SLA 约束下二分搜索最大可持续并发）→ ``--sla-auto-tune``；
  ``sla: {指标: 上限}`` 全部按 ``<`` 组成 AND 组
- ``soak``：长稳（时间驱动）→ ``--parallel`` + ``--duration``

**QPS 开环爬坡**（``perf.rate``，与 parallel/mode 互斥）：标量 = 单档；
``{from, to, step}`` = 自动展开梯度（开环 ``--rate`` sweep，等价 ramp 的 QPS
版）；配 ``rate.sla`` 后同样逐档熔断。

**SLA 爬坡自动停止**（``ramp.sla`` / ``rate.sla``，``[{metric, op, value}]``
规则列表（多行隐含 AND，兼容旧 ``{指标: 阈值}`` dict），指标 ∈
``LEVEL_SLA_METRICS``）：配置后整场改为**逐档独立起子进程**，每档收口即读
档级 summary/db 按显式 op 判定 SLA（等于边界按 op 精确区分），
**首次违反即停**——不再升档，结论（``perf.sla`` / ``timeseries.sla``）报告
最大合规并发/QPS：``verdict`` ∈ violated（违反档 + 观测值）/ all_passed
（全档合规，最大 = 末档）/ stopped（人工停止或预算截断，最大 = 最后完成档）。
不配 sla 行为完全不变（单进程 sweep，evalscope 原生档间无缝）。

**时长**（``duration`` 与 ``level_duration`` 二选一）：

- ``duration``：整场压测总时长（秒）。单档模式（baseline/soak/直配单档）总时长
  即单档时长直传；多档梯度均分为每档秒数（近似预算，不含 warmup/档间开销）；
  probe 搜索轮数不可预知、无法均分 → 看门狗：到时杀子进程，收集已完成轮次
  （日志标注截断，不报错）
- ``level_duration``：每档固定秒数。多档直传；probe = 每轮墙钟上限（每轮采样
  数仍由 SLA 逻辑强制 = 并发×2）；单档模式与 duration 等价

采样：``warmup_num`` 预热不计入（整数为条数、小数为 ``number`` 占比；引擎侧不进
summary/分位/db——开局冷启动尖峰污染 TTFT 统计与 SLA 判定时用它排除，SLA 逐档
进程每档各自生效）；``stream: true``（默认）才有真 TTFT；
``number``/``--duration`` 先到为准；时长驱动（配了任一时长键且未显式配
``number``）时 number 自动放大安全上限（防默认条数提前结束），否则缺省 8。
中途熔断上游不支持（SLA 档间判定），backlog。

连接预检：默认跳过 evalscope 的连接预检（``--no-test-connection``）——预检把
429/402 等服务端拒绝当 4xx 配置错误直接判死进程（exit 1 → 任务失败），而那是
请求级失败，应由统计承载（成功率 0%，逐请求响应码分布见详情页响应码图）；
``no_test_connection: false`` 显式换回预检快速失败（仅连接级错误 DNS/拒连
才有预检价值，服务端 HTTP 状态不应拦截）。

**停止（两段式，任务域 ToolRunControl 通道）**：

- 立即停止（``cancel_event``）：监督循环写协停请求文件，wrapper（
  ``perf_wrapper.py``）触发策略软退出——停止派发新请求、排空在途后当前档
  正常收尾落盘，统计含排空返回的请求；排空超过 ``GRACEFUL_DRAIN_BUDGET_S``
  仍未返回（服务端挂死）→ 升级杀树按强制停止兜底。
- 强制停止（``force_event`` 或 ``perf.force_stop_minutes`` 到时）：监督循环
  taskkill 杀整棵进程树，在途请求即弃；已完成请求已由 evalscope 逐条流式
  写入 ``benchmark_data.db``，collect 对有库无 summary 的档位按库兜底合成
  指标（未返回请求天然不在库中 = 不计入统计），并打 ``_stop`` 截断标记。

collect 从各档 ``benchmark_summary.json`` / ``benchmark_percentile.json`` 提取
指标 → 每档每指标一行 ``dataset="perf:c<并发>"``；阈值方向区分越高/越低越好。
负载/模式/时长解析与 locust 适配器共用 ``perf_common``；子进程执行共用
``subproc``。
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import pickle
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from aite.tools.base import (
    ToolAdapter,
    ToolRunControl,
    ToolRunRequest,
    ToolRunResult,
    api_endpoint,
    register_tool,
    run_sync_in_thread,
)
from aite.tools.perf_common import (
    DEFAULT_TIMEOUT,
    DURATION_DRIVEN_NUMBER_CAP,
    LOWER_IS_BETTER,
    append_metric_rows,
    attach_threshold_verdict,
    collapse_stream_chunks,
    dataset_output_tokens,
    expand_extra_flags,
    expand_gradient,
    export_prompts,
    generate_synthetic_prompts,
    mask_payload,
    overall_metrics_map,
    positive_ints,
    resolve_durations,
    resolve_guard,
    resolve_load,
    resolve_mode_parallel,
    resolve_sla,
    sla_verdict,
    ts_cache_load,
    ts_cache_path,
    ts_cache_save,
    write_timeseries,
)
from aite.tools.subproc import (
    glob_report_files,
    kill_tree,
    which_or_fail,
)
from aite.utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_BUCKET_SECONDS = 5.0   # 时序聚合桶间隔（秒），perf.bucket_seconds 可覆盖
SLEEP_INTERVAL_BETWEEN_LEVELS = 5.0   # evalscope 多档 sweep 档间默认间隔（秒）
SUPERVISE_POLL_INTERVAL_S = 0.5      # 子进程监督循环轮询间隔（秒）
GRACEFUL_DRAIN_BUDGET_S = 600.0      # 立即停止排空在途的等待预算，超时升级杀树
STOP_FILE_NAME = "stop_request.json"   # 协停请求文件（监督循环写 / wrapper 轮询读）

# 停止结局（_supervise 返回 how）：exit=自然退出；timeout=整场预算耗尽；
# force=强制杀树（stop force / force_stop_minutes 到时 / 排空预算超时升级）
_HOW_EXIT, _HOW_TIMEOUT, _HOW_FORCE = "exit", "timeout", "force"

# evalscope SLA 可断言指标（sla_run.get_metric_values 键）；
# 单位：latency 秒、ttft/tpot 毫秒、rps/tps 原生单位
_SLA_METRICS = {"avg_latency", "avg_ttft", "avg_tpot", "p99_latency", "p99_ttft",
                "p99_tpot", "p50_ttft", "p90_ttft", "p50_tpot", "p90_tpot",
                "rps", "tps"}

# benchmark_summary.json → 入库指标映射（None 跳过）
_SUMMARY_METRICS = {
    "ttft_ms": "TTFT (ms)",
    "tpot_ms": "TPOT (ms)",
    "itl_ms": "ITL (ms)",
    "qps": "Req Throughput (req/s)",
    "output_tps": "Output Throughput (tok/s)",
    "avg_input_tokens": "Avg Input Tokens",
    "avg_output_tokens": "Avg Output Tokens",
}
# benchmark_percentile.json 分位行 → 入库多档位指标（秒→毫秒仅 Latency）；
# 行缺失（上游版本无该分位）→ None 跳过（宁缺毋错）
_PERCENTILE_METRICS = {
    f"{base}_{tier}_ms": (row, column, scale)
    for base, (column, scale) in {
        "ttft": ("TTFT (ms)", 1.0), "latency": ("Latency (s)", 1000.0),
        "tpot": ("TPOT (ms)", 1.0), "itl": ("ITL (ms)", 1.0)}.items()
    for tier, row in {"p50": "50%", "p90": "90%", "p95": "95%",
                      "p99": "99%"}.items()
}


def _sla_params_json(sla: dict) -> str:
    """{指标: 上限} → evalscope --sla-params JSON（单 AND 组，全部 <）。"""
    if not isinstance(sla, dict) or not sla:
        raise ValueError("perf.probe.sla 须为 {指标: 上限} 非空对象")
    unknown = set(sla) - _SLA_METRICS
    if unknown:
        raise ValueError(f"perf.probe.sla 未知指标 {sorted(unknown)}（可用: {sorted(_SLA_METRICS)}）")
    for v in sla.values():
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
            raise ValueError("perf.probe.sla 的值须为正数（指标上限）")
    return json.dumps([{k: f"< {v}" for k, v in sla.items()}])


_TOKEN_TIMING_FLOOR_MS = 1.0   # ITL/TPOT 失真门槛：avg < 1ms = 读缓冲批量到达


def _gated(value: float | None) -> float | None:
    """token 时延失真门槛（宁缺毋错）：正常 LLM ITL/TPOT ≥ 数 ms。"""
    if value is None:
        return None
    return None if value < _TOKEN_TIMING_FLOOR_MS else value


def _ms(vals: list[float], *, avg: bool) -> float | None:
    """桶内毫秒值列表 → avg 或 p95（线性插值分位，先排序——2026-11-28 修复
    原直传到达序取错分位）；空列表 → None。"""
    if not vals:
        return None
    return round((sum(vals) / len(vals)) if avg else _quantile(sorted(vals), 0.95), 1)


def _quantile(sorted_vals: list[float], q: float) -> float | None:
    """线性插值分位数（与 numpy 默认插值一致）。"""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def _open_db_readable(db_path: Path,
                      live: bool = False) -> tuple[sqlite3.Connection, Path | None] | None:
    """打开档位逐请求库（benchmark_data.db），强停遗留热日志也可读。

    收口后库（live=False）：首选 mode=ro 直开；首查询打不开（典型：强停杀树
    遗留热日志，只读连接无法回滚，报 attempt to write a readonly database——
    2026-11-27 长稳 test1 实踩，72MB 产出整库读不出；注意 connect 对热日志
    惰性成功，错误在首条查询才爆，须以探针查询判定）→ 拷 db 与
    -journal/-wal/-shm 到临时目录可写打开，SQLite 回滚恢复后照常查询。

    运行中库（live=True）：绝不 mode=ro 直开——只读连接语句活跃期持 SHARED
    锁，上游 evalscope 写者走 rollback journal + 默认 5s busy 超时，读者持锁
    超 5s 其 commit 即报 database is locked、整场 run 报废（2026-11-27 长稳
    test1 实踩：35 分钟 run 死于详情页轮询读库）。live 直入快照拷贝路径：
    拷贝是纯文件 IO 不取 sqlite 锁，写者完全无感；-journal 随拷，副本可写
    打开恢复出已提交状态（在途批次不计，宁缺毋错）；撞上 commit 撕窗口的
    损坏副本重拷一次，再失败整体 None（下一轮轮询自愈）。返回 (连接,
    临时目录)，临时目录非 None 时调用方在 close 后负责删除；彻底打不开 →
    None（宁缺毋错）。
    """
    if not live:
        uri = f"file:{db_path.as_posix()}?mode=ro"
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(uri, uri=True)
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1")   # 热日志检测探针
            return conn, None
        except sqlite3.Error:
            if conn is not None:
                conn.close()
    # 运行中库（live=True）/ ro 探针失败 → 快照拷贝路径（可写打开触发副本回滚）
    tmp_dir = Path(tempfile.mkdtemp(prefix="aite_perf_db_"))
    for _attempt in (1, 2):
        copy_path = tmp_dir / db_path.name
        conn = None
        try:
            shutil.copy(db_path, copy_path)
            for suffix in ("-journal", "-wal", "-shm"):
                sidecar = Path(f"{db_path}{suffix}")
                if sidecar.exists():
                    shutil.copy(sidecar, Path(f"{copy_path}{suffix}"))
            # RISK: 可写打开临时副本触发热日志回滚（物理丢弃未提交行）——只写
            # 副本，原库永不改动；拷贝失败/磁盘满走 except 清理返回 None
            conn = sqlite3.connect(copy_path)
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1")   # 触发副本回滚
            return conn, tmp_dir
        except (OSError, sqlite3.Error):
            if conn is not None:
                conn.close()
            for suffix in ("", "-journal", "-wal", "-shm"):
                Path(f"{copy_path}{suffix}").unlink(missing_ok=True)
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return None


def _db_level_max(db_path: Path, live: bool = False,
                  opened: tuple | None = None) -> dict[str, float] | None:
    """单档 benchmark_data.db 逐请求记录 → 各时延指标最大值（毫秒）。

    分位文件无 max 档，最大值只能从逐请求记录取（成功请求；秒→毫秒）。
    db 缺失/列缺失（上游版本差异）→ None（宁缺毋错）。live 语义见
    _open_db_readable（运行中库快照打开）；opened=外部共享快照连接
    （conn, tmp_dir，调用方负责关闭与清理），运行中轮询多消费共用一次
    拷贝省重复 IO，缺省自开自清。
    """
    shared = opened is not None
    if opened is None:
        opened = _open_db_readable(db_path, live=live)
        if opened is None:
            return None
    conn, tmp_dir = opened
    try:
        rows = conn.execute(
            "SELECT latency, first_chunk_latency, time_per_output_token,"
            " inter_token_latencies FROM result WHERE success").fetchall()
    except sqlite3.Error:
        return None
    finally:
        if not shared:   # 共享连接由调用方统一关闭（后续消费还要用）
            conn.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    if not rows:
        return None
    maxes = {"latency": 0.0, "ttft": 0.0, "tpot": 0.0, "itl": 0.0}
    for latency, ttft, tpot, itl_json in rows:
        if latency is not None:
            maxes["latency"] = max(maxes["latency"], float(latency) * 1000.0)
        if ttft is not None:
            maxes["ttft"] = max(maxes["ttft"], float(ttft) * 1000.0)
        if tpot is not None:
            maxes["tpot"] = max(maxes["tpot"], float(tpot) * 1000.0)
        if itl_json:
            try:
                for iv in json.loads(itl_json):
                    maxes["itl"] = max(maxes["itl"], float(iv) * 1000.0)
            except ValueError:
                pass
    return maxes


def _error_code_from_blob(blob) -> str:
    """失败行 response_messages（base64+pickle）→ 响应码文本；解析失败 →
    "error"（pickle 损坏/未知结构只丢码，不丢聚合）。"""
    try:
        raw = base64.b64decode(blob) if isinstance(blob, str) else blob
        for msg in pickle.loads(raw) or []:
            if isinstance(msg, dict):
                sc = msg.get("status_code") or msg.get("code")
                if isinstance(sc, int) and not isinstance(sc, bool):
                    return str(sc)
    except Exception:
        pass
    return "error"


def _error_status_map(db_path: Path, live: bool = False,
                      opened: tuple | None = None) -> dict[float, str]:
    """失败请求 completed_time → 响应码文本（新版 evalscope 失败行
    response_messages pickle 里带 status_code；旧版/解析失败 → "error"）。

    db 打不开 / 无该列（上游版本差异）→ {}（宁缺毋错）。live 语义见
    _open_db_readable（运行中库快照打开）；opened=外部共享快照连接
    （conn, tmp_dir，调用方负责关闭与清理），缺省自开自清。"""
    shared = opened is not None
    if opened is None:
        opened = _open_db_readable(db_path, live=live)
        if opened is None:
            return {}
    conn, tmp_dir = opened
    try:
        rows = conn.execute(
            "SELECT completed_time, response_messages FROM result"
            " WHERE NOT success").fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        if not shared:   # 共享连接由调用方统一关闭（后续消费还要用）
            conn.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    return {float(completed or 0.0): _error_code_from_blob(blob)
            for completed, blob in rows}


def _trace_row(label: str, rowid: int, req_json, blob, rid, start, completed,
               latency, ttft, success, p_tokens, c_tokens) -> str | None:
    """result 表单行 → 留痕 json 行（坏数据整行跳过，宁缺毋错）。

    request/response 打码（mask_payload）；response_messages 为 base64+pickle
    的消息列表（流式=逐 chunk、非流式=完整 payload、失败行=错误 payload），
    解析口径同 _error_status_map；resp_id 取首个非空 str id（服务端响应 id，
    可去服务端日志对定位）；request_id 列 NULL → {label}-r{rowid} 兜底。"""
    try:
        request = mask_payload(json.loads(req_json)) if req_json else None
    except ValueError:
        request = None
    messages: list[dict] = []
    if blob:
        try:
            raw = base64.b64decode(blob) if isinstance(blob, str) else blob
            messages = [m for m in (pickle.loads(raw) or [])
                        if isinstance(m, dict)]
        except Exception:   # RISK: pickle 损坏/上游结构变化——只丢响应侧留痕
            messages = []
    resp_id = next((m.get("id") for m in messages
                    if isinstance(m.get("id"), str) and m.get("id")), None)
    status = None
    for m in messages:
        sc = m.get("status_code") or m.get("code")
        if isinstance(sc, int) and not isinstance(sc, bool):
            status = sc
            break
    ok = bool(success)
    row = {
        "request_id": (rid if isinstance(rid, str) and rid
                       else f"{label}-r{rowid}"),
        "resp_id": resp_id,
        "level": label,
        "ok": 1 if ok else 0,
        "status": status,
        "error": None if ok else (f"HTTP {status}" if status else "error"),
        "t": float(completed or start or 0.0),
        "latency_ms": (round(float(latency) * 1000.0, 1)
                       if latency is not None else None),
        "ttft_ms": (round(float(ttft) * 1000.0, 1)
                    if ttft is not None else None),
        "tokens": int(c_tokens) if c_tokens is not None else None,
        "prompt_tokens": int(p_tokens) if p_tokens is not None else None,
        "request": request,
        "response": collapse_stream_chunks(messages) if messages else None,
    }
    return json.dumps(row, ensure_ascii=False, default=str)


def _level_trace_lines(label: str, db_path: Path) -> list[str]:
    """单档逐请求库 → 留痕行列表（db 打不开/列缺失 → []，宁缺毋错）。"""
    opened = _open_db_readable(db_path)
    if opened is None:
        return []
    conn, tmp_dir = opened
    try:
        try:
            rows = conn.execute(
                "SELECT rowid, request, response_messages, request_id,"
                " start_time, completed_time, latency, first_chunk_latency,"
                " success, prompt_tokens, completion_tokens FROM result"
                " ORDER BY start_time, rowid").fetchall()
        except sqlite3.Error:
            return []
    finally:
        conn.close()
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    lines: list[str] = []
    for row in rows:
        line = _trace_row(label, *row)
        if line is not None:
            lines.append(line)
    return lines


def export_request_trace(work_dir: Path, grouped: dict) -> Path | None:
    """各档逐请求 db → <work_dir>/request_trace.jsonl（collect 收口调用）。

    每请求一行（与 locust 采集端同形状）：request_id / resp_id / level / ok /
    status / error / t / latency_ms / ttft_ms / tokens / prompt_tokens /
    request / response——message 内容打码 ***（结构保留），流式 chunk 折叠
    （collapse_stream_chunks）。无任何行 → None（不落空文件）。"""
    lines: list[str] = []
    for label, items in sorted(grouped.items(), key=_level_sort_key):
        for _summary, _pct, path, _users in items:
            db_path = path.parent / "benchmark_data.db"
            if db_path.is_file():
                lines.extend(_level_trace_lines(label, db_path))
    if not lines:
        return None
    out_path = Path(work_dir) / "request_trace.jsonl"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def rebuild_request_trace(work_dir: Path) -> bool:
    """旧产物读路径自愈：从逐请求库现导 request_trace.jsonl（RISK: 读路径回写
    产物到 work_dir，同 rebuild_timeseries 口径）。无可导数据 → False。"""
    try:
        grouped, _labels, _extra = _collect_level_group(
            Path(work_dir) / "perf_raw", lenient=True)
        return export_request_trace(Path(work_dir), grouped) is not None
    except (RuntimeError, OSError, sqlite3.Error):
        return False


def _export_trace_quiet(work_dir: Path, grouped: dict, out: ToolRunResult) -> None:
    """请求留痕导出的 collect 挂接：失败只告警，不拖垮统计结论（宁缺毋错）。"""
    try:
        trace = export_request_trace(work_dir, grouped)
        if trace is not None:
            out.report_files["request_trace.jsonl"] = str(trace)
    except (OSError, ValueError, sqlite3.Error) as exc:
        logger.warning("请求留痕导出失败（不影响统计结论）: %s", exc)


def read_request_trace(work_dir: Path, *, level: str | None = None,
                       failed: bool = False, q: str = "",
                       offset: int = 0, limit: int = 50) -> dict:
    """读 request_trace.jsonl → 留痕查询（过滤 + 分页；坏行跳过，同 _read_recs 口径）。

    level 精确匹配档位标签；failed 只留 ok=0；q 空白拆词全部 AND 于
    request_id/resp_id/error（子串）。返回 {available, reason, items, total, levels}——levels 为全量
    档位清单（前端筛选下拉数据源，不受过滤影响）。"""
    path = Path(work_dir) / "request_trace.jsonl"
    levels: list[str] = []
    rows: list[dict] = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            lv = str(row.get("level") or "")
            if lv and lv not in levels:
                levels.append(lv)
            if level and lv != level:
                continue
            if failed and row.get("ok"):
                continue
            if q:
                # q 多词 AND（FilterSearchBox 条件 token 值空白拼接进 q）；单词行为同旧子串匹配
                hay = " ".join(
                    str(row.get(k) or "")
                    for k in ("request_id", "resp_id", "error")
                ).lower()
                if any(t not in hay for t in q.lower().split()):
                    continue
            rows.append(row)
    return {"available": path.is_file(), "reason": "",
            "items": rows[offset:offset + limit], "total": len(rows),
            "levels": levels}


def _timeline_cache_buckets(db_path: Path, bucket: float) -> dict[int, float | None] | None:
    """workload_timeline.json 累计缓存/新增 prompt token → 桶级缓存命中率（%）。

    evalscope 逐完成请求写累计值（cum_new_prompt/cum_cached_prompt，两者之和
    = 该请求 prompt_tokens）：相邻点做差得每请求缓存占比，按完成时刻落桶
    （与 db 聚合同基准：相对首个完成请求），桶内 Δcached/(Δnew+Δcached)×100。
    timeline 缺失 / 无缓存字段（老版引擎）→ None（宁缺毋错，前端显示暂无数据）。
    """
    tl_path = db_path.parent / "workload_timeline.json"
    if not tl_path.is_file():
        return None
    try:
        pts = (json.loads(tl_path.read_text(encoding="utf-8"))
               .get("points") or [])
        if not pts or any("cum_cached_prompt" not in p for p in pts):
            return None
    except (OSError, ValueError):
        return None
    t0 = float(pts[0]["t"])
    agg: dict[int, list[float]] = {}
    prev_n = prev_c = 0.0
    for pt in pts:
        d_new = float(pt.get("cum_new_prompt") or 0) - prev_n
        d_cached = float(pt.get("cum_cached_prompt") or 0) - prev_c
        prev_n = float(pt.get("cum_new_prompt") or 0)
        prev_c = float(pt.get("cum_cached_prompt") or 0)
        idx = int(max(float(pt["t"]) - t0, 0.0) // bucket)
        cell = agg.setdefault(idx, [0.0, 0.0])
        cell[0] += d_new
        cell[1] += d_cached
    out: dict[int, float | None] = {}
    for idx, (n, c) in agg.items():
        out[idx] = round(c / (n + c) * 100, 1) if n + c > 0 else None
    return out


def _bucket_point(b: dict, bucket: float, idx: int) -> dict:
    """单桶聚合状态 → 时序点基底（不含失败码/缓存命中率 overlay，由
    _apply_ts_overlay 按桶号补齐——增量折叠路径复用同一构造，保证与全量
    管线逐字段同形）。"""
    resp_ok = b["n"] - b["errors"]
    return {
        "t": round(idx * bucket, 3),
        "ttft_avg": _ms(b["ttft"], avg=True),
        "ttft_p95": _ms(b["ttft"], avg=False),
        "latency_avg": _ms(b["latency"], avg=True),
        "latency_p95": _ms(b["latency"], avg=False),
        # tpot/itl 失真门槛：<1ms 为读缓冲批量到达（观测失真），置 None
        "tpot_avg": _gated(_ms(b["tpot"], avg=True)),
        "tpot_p95": _gated(_ms(b["tpot"], avg=False)),
        "itl_avg": _gated(_ms(b["itl"], avg=True)),
        "itl_p95": _gated(_ms(b["itl"], avg=False)),
        "rps": round(b["n"] / bucket, 3),
        "tok_s": round(b["tokens"] / bucket, 1),
        "errors": b["errors"],
        "resp_ok": resp_ok,
        "cache_hit": None,
        "resp_codes": ({"200": resp_ok} if resp_ok else {}),
    }


def _apply_ts_overlay(points: list[dict], err_bucket: dict[int, dict[str, int]],
                      cache_hits: dict, bucket: float) -> list[dict]:
    """时序点按桶号补失败码计数与缓存命中率（全量/增量两路共用）。"""
    for pt in points:
        idx = round(pt["t"] / bucket)
        codes = pt["resp_codes"] or {}
        codes.update(err_bucket.get(idx, {}))
        pt["resp_codes"] = codes
        pt["cache_hit"] = cache_hits.get(idx)
    return points


def _bucket_stat_points(buckets: dict[int, dict], bucket: float,
                        db_path: Path, t0: float, live: bool = False,
                        opened: tuple | None = None) -> list[dict]:
    """桶 → 时序点：TTFT/延迟/TPOT/ITL 分位均值 + rps/tok_s/错误数，并补
    响应码计数（resp_ok/resp_codes，失败码从 response_messages 提取，旧版
    引擎归 "error"）与缓存命中率（cache_hit，timeline 累计差分，无数据为 None）。"""
    err_bucket: dict[int, dict[str, int]] = {}
    for completed, code in _error_status_map(db_path, live=live,
                                             opened=opened).items():
        idx_e = int(max(completed - t0, 0.0) // bucket)
        cell = err_bucket.setdefault(idx_e, {})
        cell[code] = cell.get(code, 0) + 1
    cache_hits = _timeline_cache_buckets(db_path, bucket) or {}
    series = [_bucket_point(buckets[idx], bucket, idx) for idx in sorted(buckets)]
    return _apply_ts_overlay(series, err_bucket, cache_hits, bucket)


def _aggregate_level_db(db_path: Path, bucket: float, live: bool = False,
                        opened: tuple | None = None
                        ) -> tuple[list[dict], float] | None:
    """单档 benchmark_data.db → 桶级时序点（大屏曲线数据源）。

    逐请求记录（evalscope perf 子进程流式写入）事后聚合：按 completed_time 落桶，
    t = 桶起点相对该档首个请求开始的秒数。成功请求计 TTFT/延迟分位，失败计错误数；
    rps/tok_s = 桶内完成请求数 / completion_tokens 和 ÷ 桶时长。响应码计数与缓存
    命中率同桶落点（见 _bucket_stat_points）。live 语义见 _open_db_readable
    （运行中库快照打开）；opened=外部共享快照连接（conn, tmp_dir，调用方
    负责关闭与清理），缺省自开自清。返回 (点列表, raw_t0)——raw_t0 为同源
    原始时钟（perf 进程相对秒），供 combined 跨档拼接与 epoch 换算。
    """
    shared = opened is not None
    if opened is None:
        opened = _open_db_readable(db_path, live=live)
        if opened is None:
            return None
    conn, tmp_dir = opened
    try:
        rows = conn.execute(
            "SELECT completed_time, latency, first_chunk_latency, success,"
            " completion_tokens, time_per_output_token, inter_token_latencies"
            " FROM result ORDER BY completed_time").fetchall()
    except sqlite3.Error:
        return None
    finally:
        if not shared:   # 共享连接由调用方统一关闭（后续消费还要用）
            conn.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    if not rows:
        return None
    t0 = rows[0][0]
    buckets: dict[int, dict] = {}
    for completed, latency, ttft, ok, tokens, tpot, itl_json in rows:
        idx = int(max((completed or 0) - t0, 0.0) // bucket)
        b = buckets.setdefault(idx, {"n": 0, "errors": 0, "tokens": 0.0,
                                     "ttft": [], "latency": [], "tpot": [],
                                     "itl": []})
        b["n"] += 1
        b["tokens"] += float(tokens or 0)
        if ok:
            if ttft is not None:
                b["ttft"].append(float(ttft) * 1000.0)   # 秒 → 毫秒
            if latency is not None:
                b["latency"].append(float(latency) * 1000.0)
            if tpot is not None:
                b["tpot"].append(float(tpot) * 1000.0)
            if itl_json:
                try:
                    for iv in json.loads(itl_json):
                        b["itl"].append(float(iv) * 1000.0)
                except ValueError:
                    pass
        else:
            b["errors"] += 1

    return _bucket_stat_points(buckets, bucket, db_path, t0, live=live), t0


def _resolve_rate(cfg: dict) -> list[float] | None:
    """QPS 模式（perf.rate，开环）→ rate 梯度；与 parallel/mode 互斥。

    开环语义（evalscope --open-loop --rate）：按 Poisson 到达率发射请求、并发
    无界——服务端拖慢时排队/过载真实显现（与闭环限速的 locust qps 相对）。
    标量 = 单档；列表 = 显式梯度；``{from, to, step}`` = 自动展开（QPS 爬坡
    与并发 ramp 同一交互：最小/最大/跨度三值，不手写档位数组）。
    """
    rate = cfg.get("rate")
    if rate is None:
        return None
    if cfg.get("parallel"):
        raise ValueError("perf.rate（QPS 模式）与 perf.parallel 互斥——"
                         "并发梯度请用 perf.parallel")
    if cfg.get("mode"):
        raise ValueError("perf.rate（QPS 模式）与 perf.mode 互斥——rate 列表本身"
                         "即梯度（等价 ramp 的 QPS 版）")
    if isinstance(rate, dict):
        levels, _sla = expand_gradient(rate, name="rate", integer=False)
        return levels
    values = [rate] if isinstance(rate, (int, float)) and         not isinstance(rate, bool) else list(rate)
    if not values or not all(isinstance(v, (int, float))
                             and not isinstance(v, bool) and v > 0 for v in values):
        raise ValueError("perf.rate 须为 >0 的数字（标量 / 梯度数组 / "
                         "{from, to, step} 对象，req/s）")
    return [float(v) for v in values]


def _probe_args(mode: str | None, probe_cfg: dict) -> list[str]:
    """probe 模式 → --sla-* 参数（SLA 校验见 _sla_params_json）。"""
    if mode != "probe":
        return []
    max_parallel = probe_cfg.get("max_parallel")
    if not isinstance(max_parallel, int) or isinstance(max_parallel, bool) or max_parallel < 1:
        raise ValueError("perf.probe 需要 max_parallel（≥1 整数，搜索上界）")
    args = [
        "--sla-auto-tune", "--sla-variable", "parallel",
        "--sla-upper-bound", str(max_parallel),
        "--sla-params", _sla_params_json(probe_cfg.get("sla") or {}),
    ]
    if probe_cfg.get("min_parallel"):
        args += ["--sla-lower-bound", str(int(probe_cfg["min_parallel"]))]
    if probe_cfg.get("runs"):
        args += ["--sla-num-runs", str(int(probe_cfg["runs"]))]
    return args


def _resolve_number(cfg: dict, plan, n_levels: int,
                    open_loop: bool = False) -> list[int]:
    """number 采样：显式配 → 先到为准；时长/数量驱动且未配 → 放大安全上限。

    开环 QPS 模式也放大（缺省 8 条会让 rate 压测瞬间结束——QPS 模式的终止
    条件是时长或数量，两者都不设即数量驱动到安全上限）。
    """
    number = cfg.get("number")
    if number is None:
        number = (DURATION_DRIVEN_NUMBER_CAP
                  if (plan.duration_driven or open_loop) else 8)
    if isinstance(number, int) and not isinstance(number, bool) and number >= 1:
        number = [number] * n_levels   # 标量自动对齐梯度长度
    if not positive_ints(number) or len(number) != n_levels:
        raise ValueError("perf.number 须为 ≥1 整数，或与 parallel 等长的数组"
                         "（evalscope 校验规则：两者等长）")
    return number


def _assemble_args(cfg: dict, *, url: str, model: str, api_key: str,
                   parallel: list[int], number: list[int], plan,
                   dataset: str, prompt: str, synthetic: dict | None,
                   output_dir: Path, probe_args: list[str],
                   rates: list[float] | None = None) -> list[str]:
    """解析结果 → evalscope perf CLI 参数（rates 非空 = 开环 QPS 模式）。"""
    args = [
        "perf",
        "--url", url, "--model", model, "--api", "openai",
        "--api-key", api_key,
    ]
    if rates is not None:
        # 开环：--rate sweep 替代 --parallel；number 与 rate 等长（evalscope 校验）
        args += ["--open-loop", "--rate", *[str(r) for r in rates]]
    else:
        args += ["--parallel", *[str(p) for p in parallel]]
    args += ["--number", *[str(n) for n in number],
             "--no-timestamp",
             "--outputs-dir", str(output_dir),
             # 逐请求库提交间隔压到 10（上游缺省 1000）：强停杀树最多丢 9 条，
             # 兜底合成才有料（2026-11-27 长稳 test1：935 条 < 1000 整库未提交，
             # 产出为空）；custom_json db_commit_interval 可覆盖
             # RISK: 高频 commit 轻微磁盘开销；正常收尾上游有最终 commit 不受影响
             "--db-commit-interval", "10",
             "--stream" if cfg.get("stream", True) else "--no-stream"]
    if plan.per_level is not None:
        # 整数秒发整数（CLI 可读性：30 而非 30.0）
        dur = plan.per_level
        args += ["--duration", str(int(dur) if dur == int(dur) else dur)]
    if dataset or synthetic:
        # dataset 由 run 阶段导出 / synthetic 由 run 阶段生成，统一走 custom 数据集
        args += ["--dataset", "custom", "--dataset-path",
                 str(output_dir.parent / "load" / "prompts.txt")]
    else:
        args += ["--prompt", prompt]
    max_tokens = cfg.get("max_tokens")
    if isinstance(max_tokens, list):
        if (len(max_tokens) != 2 or not all(
                isinstance(v, int) and not isinstance(v, bool) and v >= 1
                for v in max_tokens) or max_tokens[0] > max_tokens[1]):
            raise ValueError("perf.max_tokens 区间须为 [min, max]（≥1 整数，min ≤ max）")
        args += ["--max-tokens", str(max_tokens[0]), str(max_tokens[1])]
    elif max_tokens:
        args += ["--max-tokens", str(int(max_tokens))]
    if cfg.get("warmup_num"):
        # 小数比例（0<x<1 = number 占比）按 float 透传——int() 会把 0.1 截成 0，
        # 静默丢预热（冷启动尖峰漏回统计/判定）
        # RISK: float() 对非数值 spec 直接 ValueError（与原 int() 同为快速失败）
        args += ["--warmup-num", f"{float(cfg['warmup_num']):g}"]
    if cfg.get("tokenizer_path"):
        args += ["--tokenizer-path", str(cfg["tokenizer_path"])]
    for key, flag in (("min_prompt_length", "--min-prompt-length"),
                      ("max_prompt_length", "--max-prompt-length")):
        if cfg.get(key):
            args += [flag, str(int(cfg[key]))]
    # 生成/采样参数透传（显式配置才上 CLI——留空保持端点缺省，不抢先覆盖；
    # 旗标拼写对齐 evalscope perf 1.15 Arguments：query-template /
    # apply-chat-template / frequency-penalty / repetition-penalty 等）
    if cfg.get("temperature") is not None:
        args += ["--temperature", str(float(cfg["temperature"]))]
    if cfg.get("top_p") is not None:
        args += ["--top-p", str(float(cfg["top_p"]))]
    if cfg.get("top_k") is not None:
        args += ["--top-k", str(int(cfg["top_k"]))]
    if cfg.get("min_tokens") is not None:
        args += ["--min-tokens", str(int(cfg["min_tokens"]))]
    if cfg.get("frequency_penalty") is not None:
        args += ["--frequency-penalty", str(float(cfg["frequency_penalty"]))]
    if cfg.get("repetition_penalty") is not None:
        args += ["--repetition-penalty", str(float(cfg["repetition_penalty"]))]
    if cfg.get("seed") is not None:
        args += ["--seed", str(int(cfg["seed"]))]
    if cfg.get("stop"):
        stop = cfg["stop"] if isinstance(cfg["stop"], list) else [cfg["stop"]]
        args += ["--stop", *[str(s) for s in stop]]
    if cfg.get("query_template"):
        args += ["--query-template", str(cfg["query_template"])]
    if cfg.get("apply_chat_template") is not None:
        args.append("--apply-chat-template" if cfg["apply_chat_template"]
                    else "--no-apply-chat-template")
    # 连接预检默认跳过：evalscope 预检把 429/402 等服务端拒绝当 4xx 配置错误
    # 直接判死进程（exit 1 → 任务失败）；跳过后失败请求照常跑完进统计
    # （成功率 0%，逐请求响应码分布见详情页响应码图）；显式 false 换回预检。
    if cfg.get("no_test_connection", True):   # RISK: 默认值变更——服务端拒绝/配错 URL 不再快速失败，整场跑完以 0% 成功率呈现
        args.append("--no-test-connection")
    # custom_json 兜底透传：展开在显式旗标之后（同键兜底覆盖语义）
    args += expand_extra_flags(cfg)
    return args + probe_args


def _collect_level_group(output_dir: Path, *,
                         lenient: bool) -> tuple[dict, list[str], dict]:
    """产出分组收集；主动终止（停止/预算终止）空产出吞错改停止语义收口。

    owner 2026-11-27：白跑不能挂「失败」——lenient 时空产出 RuntimeError
    （压测产出为空/未找到压测产出）吞掉，落空分组 + {"empty": True} 附加
    标记；自然退出（含进程崩溃）空产出照常抛错判失败。
    """
    try:
        grouped, partial_labels = _group_summaries(output_dir)
        return grouped, partial_labels, {}
    except RuntimeError as exc:
        if not (lenient and ("压测产出为空" in str(exc)
                             or "未找到压测产出" in str(exc))):
            raise
        logger.warning("主动终止收口无统计产出（%s）——以停止语义收尾", exc)
        return {}, [], {"empty": True}


def _group_summaries(output_dir: Path, live: bool = False) -> tuple[
        dict[str, list[tuple[dict, dict, Path, int]]], list[str]]:
    """glob 全部档位产出并按并发分组（兼容普通/摸高两种目录布局）。

    看门狗截断可能杀在写盘中途：损坏/截断的产出跳过（告警），收集其余轮次。
    强制停止杀树后 summary json 只在完整跑完的档位存在——有 ``benchmark_data.db``
    无 summary 的档位按库兜底合成（逐请求记录流式落库，已完成请求都在），
    返回值第二项为兜底合成的档位标签（截断标记用）。live 语义见
    _open_db_readable（运行中库快照打开）。
    """
    summaries = sorted(output_dir.glob("**/benchmark_summary.json"))
    if not summaries and not list(output_dir.glob("**/benchmark_data.db")):
        raise RuntimeError(f"未找到压测产出（{output_dir}/**/benchmark_summary.json），"
                           "查看 logs/perf.log")
    grouped: dict[str, list[tuple[dict, dict, Path, int]]] = {}
    for summary_path in summaries:
        try:
            data = json.loads(summary_path.read_text(encoding="utf-8"))
        except ValueError:
            logger.warning("跳过损坏/截断的压测产出 %s", summary_path)
            continue
        # 上游版本键名兼容：新版 evalscope 均值档改名 Avg <指标>（旧名映射不到
        # 即 ttft/tpot/itl_ms 均值档整族缺失，test3 统计表实踩）——按旧名回填
        # 别名，下游 _SUMMARY_METRICS 单映射不变
        for new_key, old_key in (("Avg TTFT (ms)", "TTFT (ms)"),
                                 ("Avg TPOT (ms)", "TPOT (ms)"),
                                 ("Avg ITL (ms)", "ITL (ms)")):
            if old_key not in data and new_key in data:
                data[old_key] = data[new_key]
        pct_rows: dict[str, dict] = {}
        pct_path = summary_path.parent / "benchmark_percentile.json"
        if pct_path.is_file():
            try:
                rows = json.loads(pct_path.read_text(encoding="utf-8"))
            except ValueError:
                rows = []
            pct_rows = {r.get("Percentiles"): r for r in rows
                        if r.get("Percentiles") in
                        {row for _n, (row, _c, _s) in _PERCENTILE_METRICS.items()}}
        concurrency = int(data.get("Concurrency") or 0)
        # 开环 QPS 档（Concurrency=-1/INF）按 rate 值区分档位
        if concurrency < 0:
            label = f"perf:q{float(data.get('Request Rate (req/s)') or 0):g}"
        else:
            label = f"perf:c{concurrency}"
        grouped.setdefault(label, []).append((data, pct_rows, summary_path, concurrency))
    partial_labels: list[str] = []
    seen_dirs = {p.parent for p in summaries}
    for db_path in sorted(output_dir.glob("**/benchmark_data.db")):
        if db_path.parent in seen_dirs:
            continue
        stats = _db_level_stats(db_path, live=live)
        if stats is None:
            continue
        db_summary, db_pct_rows = stats
        label, concurrency = _dir_level_label(db_path.parent)
        logger.warning("档位 %s 无 benchmark_summary.json（强制停止截断），"
                       "按 benchmark_data.db 兜底合成（在途未返回请求不计入）", label)
        grouped.setdefault(label, []).append(
            (db_summary, db_pct_rows, db_path, concurrency))
        if label not in partial_labels:
            partial_labels.append(label)
    if not grouped:
        if not summaries:
            # 只捞到逐请求库、没有任何可统计行：上游按 db_commit_interval 批量
            # 提交，强停过早会整库未提交（热日志回滚后同样为空）——给可行动口径
            raise RuntimeError(
                "压测产出为空（档位逐请求库存在但无已提交请求行——上游按"
                f" db_commit_interval 批量提交，强停过早整库未提交；{output_dir}），"
                "查看 logs/perf.log")
        raise RuntimeError(f"压测产出为空（无已完成请求的档位，{output_dir}），"
                           "查看 logs/perf.log")
    return grouped, partial_labels


def _dir_level_label(level_dir: Path) -> tuple[str, int]:
    """从档位目录名（parallel_N_number_M / sla_parallel_N_run_i / rate_R_number_M）
    推断档位标签与并发（summary json 缺失时的兜底）。"""
    name = level_dir.name
    m = re.search(r"(?:sla_)?parallel_(\d+)", name)
    if m:
        users = int(m.group(1))
        return f"perf:c{users}", users
    m = re.search(r"rate_([\d.]+)", name)
    if m:
        rate = float(m.group(1))
        return f"perf:q{rate:g}", -1
    return "perf:c0", 0


def _pct_rows_from_vals(vals_by_col: dict[str, list[float]]) -> dict:
    """各列样本值 → benchmark_percentile.json 同形状分位行（行键 50%/90%/
    95%/99%，_quantile 线性插值与终态同口径）；空列该格缺席（宁缺毋错）。"""
    rows: dict[str, dict] = {}
    for row, q in (("50%", 0.50), ("90%", 0.90), ("95%", 0.95), ("99%", 0.99)):
        cells = {col: _quantile(sorted(vals), q)
                 for col, vals in vals_by_col.items()}
        cells = {col: v for col, v in cells.items() if v is not None}
        if cells:
            rows[row] = cells
    return rows


def _db_level_stats(db_path: Path, live: bool = False,
                    opened: tuple | None = None
                    ) -> tuple[dict, dict] | None:
    """逐请求库 → (evalscope benchmark_summary 同键位合成, 分位行)（强停截断
    /运行中兜底）。未提交批次不落库（_assemble_args 已压 commit 间隔），强停
    只丢尾部未提交行。列缺失（上游版本差异）→ None 宁缺毋错；0 行 → None。
    分位行同 benchmark_percentile.json 形状（无分位文件的档从已提交行现算，
    TPOT/ITL 失真门槛由 _level_metrics 统一施加）。live 语义见
    _open_db_readable；opened=外部共享快照连接，关闭与清理归调用方，缺省自开自清。
    """
    shared = opened is not None
    if opened is None:
        opened = _open_db_readable(db_path, live=live)
        if opened is None:
            return None
    conn, tmp_dir = opened
    try:
        rows = conn.execute(
            "SELECT latency, first_chunk_latency, time_per_output_token,"
            " inter_token_latencies, prompt_tokens, completion_tokens, success,"
            " start_time, completed_time FROM result").fetchall()
    except sqlite3.Error:
        return None
    finally:
        if not shared:   # 共享连接由调用方统一关闭（后续消费还要用）
            conn.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    if not rows:
        return None
    total = len(rows)
    ok = [r for r in rows if r[6]]
    n_ok = len(ok)
    lat_vals = [float(r[0]) for r in ok if r[0] is not None]
    ttft_vals = [float(r[1]) for r in ok if r[1] is not None]
    tpot_vals = [float(r[2]) for r in ok if r[2] is not None]
    itl_vals: list[float] = []
    for r in ok:
        if r[3]:
            with contextlib.suppress(ValueError):
                itl_vals.extend(float(iv) for iv in json.loads(r[3]))
    prompt_sum = sum(int(r[4] or 0) for r in ok)
    completion_sum = sum(int(r[5] or 0) for r in ok)
    starts = [float(r[7]) for r in ok if r[7] is not None]
    ends = [float(r[8]) for r in rows if r[8] is not None]
    span = (max(ends) - min(starts)) if starts and ends else 0.0

    def avg(vals: list[float], scale: float = 1.0) -> float | None:
        return (sum(vals) / len(vals)) * scale if vals else None

    _label, concurrency = _dir_level_label(db_path.parent)
    summary: dict = {
        "_partial": True,
        "Total Requests": total,
        "Failed Requests": total - n_ok,
        "Avg Latency (s)": avg(lat_vals),
        "TTFT (ms)": avg(ttft_vals, 1000.0),
        "TPOT (ms)": _gated(avg(tpot_vals, 1000.0)),
        "ITL (ms)": _gated(avg(itl_vals, 1000.0)),
        "Avg Input Tokens": (prompt_sum / n_ok) if n_ok else None,
        "Avg Output Tokens": (completion_sum / n_ok) if n_ok else None,
    }
    if span > 0:
        summary["Req Throughput (req/s)"] = n_ok / span
        summary["Output Throughput (tok/s)"] = completion_sum / span
    if concurrency >= 0:
        summary["Concurrency"] = concurrency
    else:
        m = re.search(r"rate_([\d.]+)", db_path.parent.name)
        summary["Request Rate (req/s)"] = float(m.group(1)) if m else 0.0
    # RISK: 分位从运行中/强停截断的已提交行现算（在途未返回不计入），与终态
    # percentile json 同口径；上游换列名/单位时这里要同步
    pct_rows = _pct_rows_from_vals({
        "TTFT (ms)": [v * 1000.0 for v in ttft_vals],
        "Latency (s)": lat_vals,
        "TPOT (ms)": [v * 1000.0 for v in tpot_vals],
        "ITL (ms)": [v * 1000.0 for v in itl_vals],
    })
    return summary, pct_rows


def _resolve_bucket(cfg: dict) -> float:
    """时序桶间隔（秒）：perf.bucket_seconds 可覆盖，缺省 5s。"""
    bucket = cfg.get("bucket_seconds")
    if bucket is not None:
        bucket = float(bucket)
        if bucket <= 0:
            raise ValueError("perf.bucket_seconds 须为正数（秒）")
        return bucket
    return DEFAULT_BUCKET_SECONDS


def _level_metrics(items: list[tuple[dict, dict, Path, int]], live: bool = False,
                   opened_map: dict | None = None) -> tuple[dict, int]:
    """同并发多 run 聚合 → (指标名→值, 总请求数)。

    均值/分位档跨 run 取均值；max 档从逐请求 db 取并跨 run 取最大（均值会
    低估尾部）。db 无缓存明细列 → cache_hit_rate 不产出（locust/自研引擎可测）。
    live 语义见 _open_db_readable（运行中库快照打开）；opened_map={db 路径:
    共享快照连接}，运行中轮询多消费共用一次拷贝（关闭与清理归调用方）。
    """
    def mean(display_key: str, source: str = "summary") -> float | None:
        vals = []
        for data, pct_rows, _path, _users in items:
            v = (data.get(display_key) if source == "summary"
                 else pct_rows.get(source, {}).get(display_key))
            if v is not None:
                vals.append(float(v))
        return sum(vals) / len(vals) if vals else None

    metrics: dict[str, float | None] = {
        name: mean(key) for name, key in _SUMMARY_METRICS.items()
    }
    avg_latency = mean("Avg Latency (s)")
    metrics["latency_avg_ms"] = avg_latency * 1000 if avg_latency is not None else None
    for name, (row, key, scale) in _PERCENTILE_METRICS.items():
        v = mean(key, source=row)
        metrics[name] = v * scale if v is not None else None
    # 最大值：分位文件无 max 档，逐请求 db 取（多 run 取最大；无 db 跳过）
    for _data, _pct, summary_path, _users in items:
        max_db = summary_path.parent / "benchmark_data.db"
        db_max = _db_level_max(max_db, live=live,
                               opened=(opened_map or {}).get(max_db))
        if not db_max:
            continue
        for base, value in db_max.items():
            key = f"{base}_max_ms"
            metrics[key] = (value if metrics.get(key) is None
                            else max(metrics[key], value))
    total = sum(int(d.get("Total Requests") or 0)
                for d, _p, _path, _users in items)
    failed = sum(int(d.get("Failed Requests") or 0)
                 for d, _p, _path, _users in items)
    if total:
        metrics["error_rate"] = failed / total
        metrics["success_rate"] = 1 - failed / total   # 成功率与错误率同行产出
    # ITL/TPOT 失真门槛（含全部档位与 max）：高并发读缓冲批量到达时 ≈0
    # （宁缺毋错）
    for name in list(metrics):
        if (name.startswith(("tpot", "itl")) and metrics.get(name) is not None
                and metrics[name] < _TOKEN_TIMING_FLOOR_MS):
            metrics[name] = None
    return metrics, total


def _level_sort_key(item) -> tuple:
    """档位排序键：并发档按数值升序（perf:c4），开环 rate 档排后按数值。"""
    label = item[0]
    return ((0, int(label.rsplit("c", 1)[1])) if ":c" in label
            else (1, float(label.rsplit("q", 1)[1])))


def _load_profile(grouped: dict, cfg: dict) -> dict | None:
    """实际负载档案（详情页「实际档位/最大并发」数据源）：档位与最大并发取自
    实际产出（档位目录名 parallel_N / rate_R——配置被静默忽略或截断时，这里
    如实反映实际执行的负载形状）。开环 QPS 档并发无界 → max_concurrency=None。"""
    levels = [label for label, _items in sorted(grouped.items(), key=_level_sort_key)]
    max_users = max((users for items in grouped.values()
                     for _d, _p, _s, users in items if users >= 0), default=None)
    if not levels:
        return None
    return {"axis": "rate" if cfg["open_loop"] else "parallel",
            "levels": levels, "max_concurrency": max_users}


def _level_timeseries_points(grouped: dict, bucket: float,
                             live: bool = False) -> tuple[
        list[tuple[str, int, list[dict], float]], float | None, float]:
    """各档 db → 桶级时序点（档序遍历）+ epoch 换算用的 raw 时钟跨度。

    返回 (level_points, min_raw, max_raw)：各档 db 共用 perf 进程时钟（同源
    相对秒），collect 换算 epoch 基准后点即可映射墙钟。live 语义见
    _open_db_readable（运行中库快照打开）。"""
    level_points: list[tuple[str, int, list[dict], float]] = []
    min_raw, max_raw = None, 0.0
    for label, items in sorted(grouped.items(), key=_level_sort_key):
        for _d, _p, summary_path, users in items:
            agg = _aggregate_level_db(
                summary_path.parent / "benchmark_data.db", bucket, live=live)
            if agg:
                points, raw_t0 = agg
                level_points.append((label, users, points, raw_t0))
                min_raw = raw_t0 if min_raw is None else min(min_raw, raw_t0)
                max_raw = max(max_raw, raw_t0 + points[-1]["t"] + bucket)
    return level_points, min_raw, max_raw


def _resolve_force_stop_seconds(cfg: dict) -> float | None:
    """强制停止时长（perf.force_stop_minutes，分钟）→ 秒；None = 不设。

    到时监督循环直接杀树：在途请求即弃、未返回请求不计入统计（db 只落
    已完成请求），任务按截断收集收口。"""
    value = cfg.get("force_stop_minutes")
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise ValueError("perf.force_stop_minutes 须为 >0 的数字（分钟）")
    return float(value) * 60.0


def _timeout_progress_rows(output_dir: Path) -> int:
    """看门狗超时收口的进度证据：各档 benchmark_data.db 已完成请求行数合计。

    长稳类任务（number 上限远大于预算内可完成量）跑满整场预算是预期终态，
    不该整轮判 failed 把样本作废——库里有已完成请求即按截断收集收口；
    整库读不出/空库维持报错（真挂死仍要显式失败）。live=False 语义：调用
    时子进程已被杀，热日志由 _open_db_readable 副本恢复兜底。"""
    rows = 0
    for db in Path(output_dir).glob("**/benchmark_data.db"):
        opened = _open_db_readable(db, live=False)
        if opened is None:
            continue
        conn, tmp_dir = opened
        try:
            rows += int(conn.execute(
                "SELECT COUNT(*) FROM result").fetchone()[0])
        except sqlite3.Error:
            pass
        finally:
            conn.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    return rows


@register_tool("evalscope-perf")
class PerfAdapter(ToolAdapter):
    name = "evalscope-perf"

    def build_config(self, req: ToolRunRequest) -> dict:
        """perf yaml 段 → evalscope perf CLI 参数（纯函数可单测）。

        负载/模式/时长解析共用 perf_common；本方法只做编排与组装。
        """
        cfg = req.perf
        if cfg.get("arrival"):
            raise ValueError("perf.arrival 到达模型（poisson/spike/custom）为 locust"
                             " 专有——evalscope perf 上游仅支持固定速率（perf.rate）")
        model = str(req.target.get("model") or "").strip()
        if not model:
            raise ValueError("evalscope-perf 需要 target.model")
        url, api_key = api_endpoint(req.target)
        dataset, prompt, synthetic = resolve_load(cfg)
        # max_tokens 优先级：任务显式 > 平台数据集 meta.output_tokens 定长兜底
        # （生成长度对齐场景设计）；其余采样参数只有任务侧一个来源，无歧义
        if dataset and cfg.get("max_tokens") is None:
            expect = dataset_output_tokens(dataset)
            if expect is not None:
                cfg = {**cfg, "max_tokens": expect}   # 拷贝，不改动原 spec dict
                logger.info("perf.max_tokens 未指定，按数据集 meta 定长兜底: %s",
                            expect)
        rates = _resolve_rate(cfg)   # QPS 模式（开环）：与 parallel/mode 互斥
        open_loop = rates is not None
        mode, parallel, probe_cfg = resolve_mode_parallel(cfg, allow_probe=True)
        if open_loop:
            parallel = rates   # rate 列表即梯度（档数载体：number 对齐/时长均分）
        sla = resolve_sla(cfg, allow=True)   # ramp.sla / rate.sla → 逐档熔断
        if sla and mode == "probe":
            raise ValueError("perf.ramp.sla / perf.rate.sla 与 mode=probe 互斥"
                             "（probe 自带 sla 判据：probe.sla）")
        plan = resolve_durations(cfg, mode=mode, n_levels=len(parallel))
        number = _resolve_number(cfg, plan, len(parallel), open_loop=open_loop)
        # 看门狗即总时长预算：覆盖 extra.timeout（用户显式给的整场预算优先于兜底超时）
        timeout = (int(plan.watchdog) if plan.watchdog is not None
                   else int(req.extra.get("timeout", DEFAULT_TIMEOUT)))
        base = {
            "env": {"PYTHONIOENCODING": "utf-8"},
            "timeout": timeout,
            "duration_watchdog": int(plan.watchdog) if plan.watchdog is not None else None,
            "force_stop_seconds": _resolve_force_stop_seconds(cfg),
            "output_dir": str(req.work_dir / "perf_raw"),
            "dataset": dataset,   # run 阶段导出 prompt 文件用
            "synthetic": synthetic,   # run 阶段生成 prompt 文件用
            "open_loop": open_loop,   # collect 档位标签用（perf:q<rate>）
            "guard": resolve_guard(cfg),   # 单档错误率熔断（_supervise 消费）
        }
        if sla:
            # SLA 爬坡：逐档执行计划——每档单值梯度独立拼参（probe_args 必空，
            # 档间熔断逻辑取代 evalscope 进程内 sweep），档产出目录仍为
            # parallel_N_number_M / rate_R_number_M（与 sweep 同布局，collect 不分叉）
            base.update({
                "args": None,
                "levels": [
                    _assemble_args(
                        cfg, url=url, model=model, api_key=api_key,
                        parallel=[value], number=[num], plan=plan,
                        dataset=dataset, prompt=prompt, synthetic=synthetic,
                        output_dir=req.work_dir / "perf_raw", probe_args=[],
                        rates=[value] if open_loop else None)
                    for value, num in zip(parallel, number, strict=True)],
                "sla": sla,
                "sla_values": list(parallel),   # 档位值（结论/标签共用载体）
            })
            return base
        args = _assemble_args(
            cfg, url=url, model=model, api_key=api_key, parallel=parallel,
            number=number, plan=plan, dataset=dataset, prompt=prompt,
            synthetic=synthetic, output_dir=req.work_dir / "perf_raw",
            probe_args=_probe_args(mode, probe_cfg), rates=rates)
        base["args"] = args
        return base

    async def run(self, req: ToolRunRequest) -> ToolRunResult:
        cfg = self.build_config(req)
        if cfg["dataset"]:   # 负载导出：平台数据集文件 → 逐行 prompt（custom 数据集）
            n = export_prompts(cfg["dataset"], req.work_dir / "load" / "prompts.txt")
            logger.info("perf 数据集负载导出 %d 条 prompt", n)
        elif cfg["synthetic"]:   # 合成负载：确定性生成（输入一致 → 曲线可比）
            prompts = generate_synthetic_prompts(**cfg["synthetic"])
            path = req.work_dir / "load" / "prompts.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(prompts) + "\n", encoding="utf-8")
            logger.info("perf 合成负载生成 %d 条 prompt（%d 字符）",
                        len(prompts), cfg["synthetic"]["prompt_length"])
        outcome = await run_sync_in_thread(self._exec, cfg, req.control)
        stop_info = self._stop_info(outcome, cfg)
        # SLA 爬坡结论（gated 路径 outcome.sla；单进程 sweep 无该键 → None）
        sla_info = outcome.get("sla") if cfg.get("sla") else None
        # 主动终止（停止/预算到时/排空升级强杀）空产出不判失败——以 _stop 标记
        # 空手收口（owner 2026-11-27：白跑不能挂「失败」）
        return self.collect(req, stop_info=stop_info, sla_info=sla_info,
                            terminated=outcome.get("how")
                            in (_HOW_FORCE, _HOW_TIMEOUT))

    @staticmethod
    def _stop_info(outcome: dict, cfg: dict) -> dict | None:
        """停止结局 → _stop 截断标记（None = 自然跑完/普通看门狗超时，无标记）。"""
        how = outcome.get("how")
        if how != _HOW_FORCE and not outcome.get("stop_requested"):
            return None
        info: dict = {
            "how": how,
            "stop_requested": bool(outcome.get("stop_requested")),
            "graceful": how == _HOW_EXIT and bool(outcome.get("stop_requested")),
        }
        if outcome.get("force_reason"):
            info["reason"] = outcome["force_reason"]
        elif outcome.get("guard_reason"):
            info["reason"] = outcome["guard_reason"]
        if cfg.get("force_stop_seconds") is not None:
            info["force_stop_minutes"] = cfg["force_stop_seconds"] / 60.0
        return info

    @staticmethod
    def _launch_command(binary: str, stop_file: Path) -> tuple[list[str], bool]:
        """evalscope 启动命令；能定位同 venv 解释器时走协停 wrapper（立即停止
        依赖它），否则直接跑 evalscope（仅强制停止可用，告警显式降级）。

        解释器探测两处：与入口同目录（venv/pip 布局）→ env 根目录（conda
        布局——Windows 下入口在 <env>/Scripts、解释器在 <env>，miniconda
        evalscope env 实踩；POSIX conda 入口与解释器同在 bin/，第一处已命中）。"""
        wrapper = Path(__file__).with_name("perf_wrapper.py")
        exe = "python.exe" if sys.platform == "win32" else "python"
        sibling = Path(binary).with_name(exe)
        env_root = Path(binary).parent.parent / exe
        if sibling.is_file():
            return [str(sibling), str(wrapper), str(stop_file)], True
        if env_root.is_file():
            return [str(env_root), str(wrapper), str(stop_file)], True
        logger.warning("未找到 evalscope 同目录解释器（%s 与 %s），协停 wrapper "
                       "不可用——仅强制停止可用，立即停止将退化为排空预算后杀树",
                       sibling, env_root)
        return [binary], False

    def _exec(self, cfg: dict, control: ToolRunControl | None = None) -> dict:
        """Popen + 监督循环执行 evalscope perf（经协停 wrapper）；日志流式落盘。

        SLA 爬坡（cfg.levels 非空）转逐档熔断执行 _exec_gated；单进程路径返回
        {how, stop_requested, force_reason?}：exit=自然退出（含 wrapper
        软退出）；timeout=整场预算耗尽（看门狗/产物兜底语义不变）；force=
        强制杀树（在途即弃，已完成请求经 db 兜底收集）。"""
        if cfg.get("levels"):
            return self._exec_gated(cfg, control)
        binary = which_or_fail("evalscope",
                               "未找到 evalscope CLI——压测经其子进程执行，"
                               "请 pip install evalscope")
        output_dir = Path(cfg["output_dir"])
        log_path = output_dir.parent / "logs" / "perf.log"
        stop_file = output_dir.parent / "perf_control" / STOP_FILE_NAME
        stop_file.parent.mkdir(parents=True, exist_ok=True)
        stop_file.unlink(missing_ok=True)   # 重跑复用 work_dir 时清掉上轮残留
        launch, wrapped = self._launch_command(binary, stop_file)
        env = dict(os.environ) | {"PYTHONIOENCODING": "utf-8"} | cfg.get("env", {})
        log_path.parent.mkdir(parents=True, exist_ok=True)
        outcome: dict = {"how": _HOW_EXIT, "stop_requested": False}
        with open(log_path, "w", encoding="utf-8", errors="replace") as log_fh:
            # 首行产物路径头；RISK: 子进程继承同 fd，头部不先 flush 会被排进子进程输出之后
            log_fh.write(self._report_header(output_dir))
            log_fh.flush()
            proc = subprocess.Popen([*launch, *cfg["args"]], stdout=log_fh,
                                    stderr=subprocess.STDOUT, env=env)
            how = self._supervise(proc, cfg, control, stop_file, log_path,
                                  wrapped, outcome)
            outcome["how"] = how
        self._settle_outcome(outcome, cfg, log_path, proc)
        return outcome

    def _exec_gated(self, cfg: dict, control: ToolRunControl | None) -> dict:
        """SLA 爬坡逐档执行：每档单值梯度独立起子进程，档间收口判定 SLA，
        首次违反即停（不再升档）；停止/强停/整场预算在档间即时生效（不发起
        新档）。档产出与 sweep 同布局（parallel_N_number_M），collect 不分叉。

        返回在单进程语义（how/stop_requested/force_reason）上增 sla 结论：
        verdict ∈ violated / all_passed / stopped（halt_reason 注明中断缘由）。"""
        binary = which_or_fail("evalscope",
                               "未找到 evalscope CLI——压测经其子进程执行，"
                               "请 pip install evalscope")
        output_dir = Path(cfg["output_dir"])
        log_path = output_dir.parent / "logs" / "perf.log"
        stop_file = output_dir.parent / "perf_control" / STOP_FILE_NAME
        stop_file.parent.mkdir(parents=True, exist_ok=True)
        launch, wrapped = self._launch_command(binary, stop_file)
        env = dict(os.environ) | {"PYTHONIOENCODING": "utf-8"} | cfg.get("env", {})
        log_path.parent.mkdir(parents=True, exist_ok=True)
        outcome: dict = {"how": _HOW_EXIT, "stop_requested": False,
                         "sla": self._sla_state(cfg)}
        start = time.monotonic()
        deadline = start + cfg["timeout"]
        force_at = (start + cfg["force_stop_seconds"]
                    if cfg.get("force_stop_seconds") is not None else None)
        halted = None
        with open(log_path, "w", encoding="utf-8", errors="replace") as log_fh:
            log_fh.write(self._report_header(output_dir))
            log_fh.flush()   # 首档子进程继承同 fd，头部须先落盘（同 _exec）
            for index, args in enumerate(cfg["levels"]):
                label = self._sla_level_label(cfg, index)
                now = time.monotonic()
                halted = self._gate_halt(control, outcome, cfg, force_at,
                                         deadline, now)
                if halted:
                    outcome["how"] = {"force": _HOW_FORCE,
                                      "timeout": _HOW_TIMEOUT}.get(halted,
                                                                   _HOW_EXIT)
                    self._log_marker(log_path,
                                     f"SLA GATE HALT before {label} ({halted})")
                    break
                stop_file.unlink(missing_ok=True)   # 档级隔离：上档残留作废
                self._log_marker(log_path, f"LEVEL {label} START")
                proc = subprocess.Popen([*launch, *args], stdout=log_fh,
                                        stderr=subprocess.STDOUT, env=env)
                view = {**cfg, "level_label": label,
                        "timeout": max(int(deadline - now), 1)}
                if force_at is not None:
                    view["force_stop_seconds"] = max(force_at - now, 0.001)
                outcome["how"] = self._supervise(proc, view, control, stop_file,
                                                 log_path, wrapped, outcome)
                self._settle_outcome(outcome, view, log_path, proc)
                if outcome["how"] != _HOW_EXIT:
                    halted = outcome["how"]
                    break
                state = outcome["sla"]
                state["levels_run"].append(label)
                passed, bad, observed = self._sla_check(cfg, label)
                if not passed:
                    rule = next((r for r in cfg["sla"]
                                 if r["metric"] == bad), None)
                    # RISK: rule 缺失（判据非归一化规则列表）时 thr 兜底 "?"——仅日志降级，不中断逐档执行
                    thr = f"{rule['op']} {rule['value']:g}" if rule else "?"
                    state.update(verdict="violated", violated_label=label,
                                 violated_metric=bad, observed=observed)
                    self._log_marker(log_path,
                                     f"SLA GATE STOP — {label} violates "
                                     f"{bad}={observed.get(bad)} "
                                     f"(阈值 {thr})")
                    break
                state["max_compliant"] = cfg["sla_values"][index]
                state["max_compliant_label"] = label
            else:
                outcome["sla"]["verdict"] = "all_passed"
        if halted and outcome["sla"]["verdict"] == "running":
            outcome["sla"].update(verdict="stopped", halt_reason=str(halted))
        return outcome

    @staticmethod
    def _sla_level_label(cfg: dict, index: int) -> str:
        """档位标签（与 collect/_group_summaries 同规则：c<并发> / q<rate:g>）。"""
        value = cfg["sla_values"][index]
        return f"perf:q{value:g}" if cfg["open_loop"] else f"perf:c{value}"

    @staticmethod
    def _sla_state(cfg: dict) -> dict:
        """SLA 结论骨架（运行中逐步填充；终值语义见模块 docstring SLA 段）。"""
        return {
            "metrics": [dict(r) for r in cfg["sla"]],   # 判据回显（规则列表；旧运行是 {指标: 阈值} dict）
            "axis": "rate" if cfg["open_loop"] else "parallel",
            "values": list(cfg["sla_values"]),   # 计划梯度全档（未跑完的说明口径）
            "verdict": "running",
            "levels_run": [],
            "max_compliant": None,
            "max_compliant_label": None,
            "violated_label": None,
            "violated_metric": None,
            "observed": {},
        }

    @staticmethod
    def _gate_halt(control: ToolRunControl | None, outcome: dict, cfg: dict,
                   force_at: float | None, deadline: float, now: float) -> str | None:
        """档间闸门：返回非 None 中断原因（stop/force/timeout），None = 继续升档。"""
        if control is not None and control.force_event is not None \
                and control.force_event.is_set():
            outcome["force_reason"] = "强制停止（人工）：后续档位不再发起"
            return "force"
        if control is not None and control.cancel_event is not None \
                and control.cancel_event.is_set():
            outcome["stop_requested"] = True
            return "stop"
        if force_at is not None and now >= force_at:
            outcome["force_reason"] = (f"强制停止时长到（{cfg['force_stop_seconds'] / 60.0:g} 分钟），"
                                       "后续档位不再发起")
            return "force"
        if now >= deadline:
            return "timeout"
        return None

    def _sla_check(self, cfg: dict, label: str) -> tuple[bool, str | None, dict]:
        """档收口 → (合规?, 首个违反指标, SLA 指标观测值)。

        读取路径与 collect 同源（_group_summaries 分组 + _level_metrics 合成，
        含强制停止 db 兜底）；档产出缺失 = 执行异常（进程 exit 0 却无产物），
        显式抛错不静默放行。"""
        grouped, _ = _group_summaries(Path(cfg["output_dir"]))
        items = grouped.get(label)
        if not items:
            raise RuntimeError(f"SLA 爬坡档 {label} 无压测产出"
                               "（summary 与 db 均缺失），查看 logs/perf.log")
        metrics, _total = _level_metrics(items)
        observed = {name: metrics.get(name)
                    for name in dict.fromkeys(r["metric"] for r in cfg["sla"])}
        passed, bad = sla_verdict(metrics, cfg["sla"])
        return passed, bad, observed

    def _supervise(self, proc: subprocess.Popen, cfg: dict,
                   control: ToolRunControl | None, stop_file: Path,
                   log_path: Path, wrapped: bool, outcome: dict) -> str:
        """监督循环：0.5s 轮询退出码 + 停止事件 + 双截止（强制时长/整场预算）
        + 单档错误率熔断。

        立即停止：cancel_event 置位 → 写协停请求文件（wrapper 触发策略软退
        出：停止派发、排空在途）；排空超 GRACEFUL_DRAIN_BUDGET_S → 升级杀树。
        强制停止：force_event 置位 / force_stop_seconds 到时 → 立即杀树。
        错误率熔断（单档路径独有，gated 逐档已有 SLA 门）：对濒死目标不再
        满载锤到预算尽头——持续高错误率即协停（同排空升级语义）。"""
        start = time.monotonic()
        force_at = (start + cfg["force_stop_seconds"]
                    if cfg.get("force_stop_seconds") is not None else None)
        overall_at = start + cfg["timeout"]
        drain_at: float | None = None
        guard = None if cfg.get("level_label") else cfg.get("guard")
        guard_state = ({"trips": 0, "next": start + guard["warmup_s"]}
                       if guard else None)
        while True:
            rc = proc.poll()
            if rc is not None:
                return _HOW_EXIT
            now = time.monotonic()
            if control is not None and control.force_event is not None \
                    and control.force_event.is_set():
                return self._kill(proc, log_path, outcome, _HOW_FORCE,
                                  "强制停止（在途请求已取消，未返回请求不计入统计）")
            if force_at is not None and now >= force_at:
                return self._kill(proc, log_path, outcome, _HOW_FORCE,
                                  f"强制停止时长到（{cfg['force_stop_seconds'] / 60.0:g} 分钟），"
                                  "在途请求已取消，未返回请求不计入统计")
            if control is not None and control.cancel_event is not None \
                    and control.cancel_event.is_set():
                outcome["stop_requested"] = True
                if not stop_file.exists():
                    self._write_stop_file(stop_file, log_path, wrapped)
                    drain_at = now + GRACEFUL_DRAIN_BUDGET_S
            # 排空升级独立判定：guard 协停（cancel_event 未置位）同样要能
            # 在预算内升级杀树，否则熔断后服务端挂死会干等到整场超时
            if drain_at is not None and now >= drain_at:
                return self._kill(proc, log_path, outcome, _HOW_FORCE,
                                  f"排空在途超 {GRACEFUL_DRAIN_BUDGET_S:g}s 未返回"
                                  "（服务端挂死），升级强制停止")
            if guard_state is not None and now >= guard_state["next"]:
                guard_state["next"] = now + guard["check_interval_s"]
                reason = self._guard_check(cfg, guard_state)
                if reason:
                    outcome["stop_requested"] = True
                    outcome["guard_reason"] = reason
                    guard_state = None   # 已触发，后续轮询不再评估
                    self._log_marker(log_path,
                                     f"ERROR_RATE_GUARD_TRIPPED — {reason}")
                    logger.warning("perf 错误率熔断协停：%s", reason)
                    if not stop_file.exists():
                        self._write_stop_file(stop_file, log_path, wrapped)
                        drain_at = now + GRACEFUL_DRAIN_BUDGET_S
            if now >= overall_at:
                kill_tree(proc)
                self._log_marker(log_path, f"SUBPROCESS TIMEOUT after {cfg['timeout']}s")
                return _HOW_TIMEOUT
            time.sleep(SUPERVISE_POLL_INTERVAL_S)

    def _guard_check(self, cfg: dict, state: dict) -> str | None:
        """错误率熔断检查一轮：读运行中库累计失败率，连续命中 trips_required
        次即熔断。库打不开/无表/样本不足 → 计数清零视为无新证据（宁缺毋错，
        2026-11-27 长稳 test1 实踩：读库持锁会弄死 evalscope 写者）。返回
        熔断原因文本（None = 继续）。"""
        guard = cfg["guard"]
        opened = self._guard_db_snapshot(cfg)
        if opened is None:
            state["trips"] = 0
            return None
        conn, tmp_dir = opened
        try:
            total, failed = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(NOT success), 0)"
                " FROM result").fetchone()
        except sqlite3.Error:
            state["trips"] = 0
            return None
        finally:
            conn.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        if total < guard["min_samples"]:
            state["trips"] = 0
            return None
        if failed / total < guard["max_error_rate"]:
            state["trips"] = 0
            return None
        state["trips"] += 1
        if state["trips"] < guard["trips_required"]:
            return None
        return (f"累计错误率 {failed}/{total}={failed / total:.0%} ≥ "
                f"{guard['max_error_rate']:.0%}（连续 {state['trips']} 次命中）"
                "——请求协停排空在途")

    @staticmethod
    def _guard_db_snapshot(cfg: dict) -> tuple | None:
        """运行中档库最新快照（live=True：绝不 ro 直开持锁——快照拷贝路径，
        写者无感）；无库/消失 → None（宁缺毋错）。"""
        stats = []
        for db in Path(cfg["output_dir"]).glob("**/benchmark_data.db"):
            try:
                stats.append((db.stat().st_mtime, db))
            except OSError:
                continue
        if not stats:
            return None
        newest = max(stats, key=lambda pair: pair[0])[1]
        return _open_db_readable(newest, live=True)

    @staticmethod
    def _write_stop_file(stop_file: Path, log_path: Path, wrapped: bool) -> None:
        """协停请求落盘 + 日志标记（wrapper 轮询读取后触发策略软退出）。"""
        try:
            stop_file.write_text(
                json.dumps({"mode": "graceful", "ts": time.time()}),
                encoding="utf-8")
        except OSError as exc:
            logger.error("协停请求文件写入失败：%s（排空预算后仍会杀树兜底）", exc)
        if not wrapped:
            logger.warning("协停 wrapper 未启用（无同目录解释器），立即停止无效果，"
                           "将在排空预算后强制杀树")
        PerfAdapter._log_marker(log_path, "GRACEFUL_STOP_REQUESTED "
                                          "(stop dispatching, drain in-flight)")

    @staticmethod
    def _report_header(output_dir: Path) -> str:
        """perf.log 首行产物路径头（报告路径以日志为准——详情页结果卡已下线）。"""
        return (f"[报告产物目录] {output_dir.resolve()}\n"
                f"[运行统计] {(output_dir.parent / 'timeseries.json').resolve()}\n\n")

    @staticmethod
    def _log_marker(log_path: Path, text: str) -> None:
        """perf.log 追加停止标记行（流式子进程输出之外的过程留痕）。"""
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(f"\n[aite-perf] {time.strftime('%H:%M:%S')} {text}\n")
        except OSError:
            pass

    def _kill(self, proc: subprocess.Popen, log_path: Path, outcome: dict,
              how: str, reason: str) -> str:
        """杀进程树 + 日志标记（Windows proc.kill 只杀直接子进程，孙进程残留）。"""
        kill_tree(proc)
        outcome["force_reason"] = reason
        logger.warning("perf 子进程强制终止：%s", reason)
        self._log_marker(log_path, f"FORCE_STOP_KILLED — {reason}")
        return how

    def _settle_outcome(self, outcome: dict, cfg: dict, log_path: Path,
                        proc: subprocess.Popen) -> None:
        """结局裁定（日志已流式落盘）：force=截断收集不报错；timeout 维持原
        看门狗/产物兜底语义；exit 非零 = 真失败抛错（错误提示从日志提取）。"""
        how = outcome["how"]
        if how == _HOW_FORCE:
            return
        out = self._read_log_tail(log_path)
        if how == _HOW_TIMEOUT:
            if cfg.get("duration_watchdog"):
                logger.warning("perf 总时长预算 %ss 耗尽，截断 probe 搜索"
                               "（已完成轮次保留）", cfg["duration_watchdog"])
                self._log_marker(log_path, f"DURATION_BUDGET_EXHAUSTED after "
                                           f"{cfg['duration_watchdog']}s")
                return
            summaries = list(Path(cfg["output_dir"])
                             .glob("**/benchmark_summary.json"))
            if summaries:
                logger.warning("压测子进程超时（%ss）但测量产物已完整（%s）"
                               "——按完成处理继续采集，结果可信度请核对"
                               " error_rate 与样本跨度", cfg["timeout"],
                               summaries[0].parent)
                return
            progress = _timeout_progress_rows(Path(cfg["output_dir"]))
            if progress:
                logger.warning("压测子进程超时（%ss）但目标仍在出数（库内 %s"
                               " 条已完成请求）——按截断收集收口，不整轮判"
                               " failed（样本跨度与 error_rate 请核对详情页）",
                               cfg["timeout"], progress)
                self._log_marker(log_path,
                                 f"TIMEOUT_TRUNCATED_COLLECTION — 库内 "
                                 f"{progress} 条已完成请求，按截断收集")
                return
            raise RuntimeError(f"压测超时（{cfg['timeout']}s），日志: {log_path}")
        if proc.returncode != 0:
            where = f"档 {cfg['level_label']} " if cfg.get("level_label") else ""
            raise RuntimeError(f"evalscope perf {where}执行失败"
                               f"（exit={proc.returncode}），"
                               f"{self._api_error_hint(out)}"
                               f"日志: {log_path}\n{out[-2000:]}")

    @staticmethod
    def _read_log_tail(log_path: Path, limit: int = 20000) -> str:
        try:
            return log_path.read_text(encoding="utf-8", errors="replace")[-limit:]
        except OSError:
            return ""

    @staticmethod
    def _api_error_hint(out: str) -> str:
        """提取服务端拒绝类错误（401 密钥/402 余额/403 权限）到异常消息——
        原则 9 错误显式化：根因直达，不必翻日志。"""
        hits = re.findall(r"Non-retryable error \(HTTP (\d+)\): (.+)", out)
        if not hits:
            return ""
        code, msg = hits[-1]
        # 剥掉 evalscope 提示语尾巴（1.12 起带 --model 前缀，泛化匹配）
        msg = re.sub(r"\s*Please check your .+settings\.?$", "", msg.strip())
        return f"服务端拒绝（HTTP {code}）——{msg[:200]}。"

    def collect(self, req: ToolRunRequest,
                stop_info: dict | None = None,
                sla_info: dict | None = None,
                terminated: bool = False) -> ToolRunResult:
        """解析各档 benchmark_summary/percentile → 指标行（dataset=perf:c<并发>）。

        统一 glob ``**/benchmark_summary.json``：sweep/摸高/SLA 爬坡逐档进程三布局都覆盖；
        同并发多 run 轮次聚合、count 求和；截断档位（有 db 无 summary）按库兜底合成；
        stop_info/sla_info 经 _stop/sla 标记随结果与 timeseries 双落（前端截断口径卡
        与 SLA 结论卡数据源）；load 档案同双落（详情页「实际档位/最大并发」数据源）。"""
        cfg = self.build_config(req)   # 纯函数，重复调用拿 output_dir
        out = ToolRunResult()
        grouped, partial_labels, stop_extra = _collect_level_group(
            Path(cfg["output_dir"]), lenient=bool(stop_info) or terminated)
        bucket = _resolve_bucket(cfg)
        timeseries: dict = {"engine": self.name, "run_name": req.run_name,
                            "bucket_seconds": bucket, "version": 3,
                            "series": [], "combined": [], "errors": []}
        # 各档 db 共用 perf 进程时钟（同源相对秒）——换算 epoch 基准后点即可
        # 映射墙钟；combined 用同源原值直接拼接（天然连续，无近似偏移）
        level_points, min_raw, max_raw = _level_timeseries_points(grouped, bucket)
        epoch_base = (time.time() - max_raw - 1.0) if max_raw else 0.0

        level_metrics: list[tuple[dict, int]] = []
        for label, items in sorted(grouped.items(), key=_level_sort_key):
            metrics, total = _level_metrics(items)
            level_metrics.append((metrics, total))
            append_metric_rows(out.rows, req.metric_thresholds, label,
                               metrics, total, rules=req.metric_rules)
            tps = metrics.get("output_tps")
            if tps is not None:
                out.raw_score[label] = float(tps)
        # 低代码阈值规则组：overall 加权图上判 and/or/! 结论（result.perf 持久化）
        attach_threshold_verdict(out, req.metric_rules, level_metrics)
        load = _load_profile(grouped, cfg)   # 实际负载档案：perf.load / timeseries.load 双落
        if load:
            out.perf["load"] = load
            timeseries["load"] = load
        for label, users, points, raw_t0 in level_points:
            for pt in points:
                pt["ts"] = round(epoch_base + raw_t0 + pt["t"], 3)
            timeseries["series"].append({
                "users": users, "run": 0, "label": label, "points": points})
            for pt in points:   # combined：同源原值直接拼接（天然阶梯连续）
                timeseries["combined"].append({
                    **pt, "t": round(raw_t0 + pt["t"] - (min_raw or 0), 3),
                    "users": users})

        total_failed = sum(int(d.get("Failed Requests") or 0)
                           for items in grouped.values()
                           for d, _p, _path, _users in items)
        if total_failed:
            # evalscope 错误文本在 pickle 响应里，只给计数（文本级错误分布见 locust）
            timeseries["errors"] = [{"key": "failed", "count": total_failed}]
        if sla_info:
            # SLA 结论：timeseries（大屏/历史轮）+ result.perf（details 持久化，
            # 前端详情页结论卡数据源）
            timeseries["sla"] = sla_info
            out.perf["sla"] = sla_info
        if (stop_mark := dict(stop_info or {}) | stop_extra) or partial_labels:
            timeseries["stop"] = {**stop_mark,
                                  "truncated_levels": partial_labels}
            # 细节随 run details 持久化（persist_tool_result 落 result.perf），
            # 前端详情页据 _stop 展示截断口径（在途未返回请求不计入统计）
            out.perf["_stop"] = timeseries["stop"]
        from aite.tools import serialize_summaries  # 懒导入：包 __init__ 注册适配器，顶层导入成环
        timeseries["summaries"] = serialize_summaries(out.rows)
        write_timeseries(out, Path(cfg["output_dir"]).parent, timeseries)
        _export_trace_quiet(Path(cfg["output_dir"]).parent, grouped, out)
        out.report_files.update(glob_report_files(
            Path(cfg["output_dir"]).parent, (
                "request_trace.jsonl",
                "perf_raw/**/performance_summary.txt",
                "perf_raw/**/perf_report.html",
                "perf_raw/**/sla_summary.json",
                "perf_raw/**/workload_timeline.json",
                "perf_raw/**/benchmark_data.db",
                "logs/perf.log",
            )))
        return out

    def list_tasks(self) -> list[dict]:
        """压测无任务目录概念，返回单一 chat 压测伪任务（指标清单）。"""
        return [{
            "name": "chat",
            "pretty_name": "Chat 压测（OpenAI 兼容端点）",
            "metrics": ["ttft_ms", "ttft_p50_ms", "ttft_p90_ms", "ttft_p95_ms",
                        "ttft_p99_ms", "ttft_max_ms",
                        "latency_avg_ms", "latency_p50_ms", "latency_p90_ms",
                        "latency_p95_ms", "latency_p99_ms", "latency_max_ms",
                        "tpot_ms", "tpot_p50_ms", "tpot_p90_ms", "tpot_p95_ms",
                        "tpot_p99_ms", "tpot_max_ms",
                        "itl_ms", "itl_p50_ms", "itl_p90_ms", "itl_p95_ms",
                        "itl_p99_ms", "itl_max_ms",
                        "qps", "output_tps",
                        "avg_input_tokens", "avg_output_tokens",
                        "error_rate", "success_rate"],
            "tags": ["perf"],
            "few_shot_num": None,
        }]


def _merge_missing_means(old_summaries: list[dict], grouped: dict) -> list[dict]:
    """老运行 summaries 补缺失均值档（v3 自愈）：新版引擎摘要键改名
    （``Avg <指标> (ms)``），改名前收集的 run 无 ttft/tpot/itl_ms 行——按产物
    重算逐档均值并合成 overall 行。只增不改：已有 (dataset, metric) 行一律
    保留（阈值判定原样）；补的行 threshold/passed=None（历史 run 阈值上下文
    不可恢复，宁缺毋错）。"""
    existing = {(r.get("dataset"), r.get("metric")) for r in old_summaries}
    added: list[tuple[str, str, float, int]] = []
    for label, items in sorted(grouped.items(), key=_level_sort_key):
        metrics, total = _level_metrics(items)
        for name in ("ttft_ms", "tpot_ms", "itl_ms"):
            v = metrics.get(name)
            if v is not None and (label, name) not in existing:
                added.append((label, name, float(v), total))
    if not added:
        return old_summaries
    weighted: dict[str, list[float]] = {}   # name → [Σ value·count, Σ count]
    for _label, name, v, total in added:
        w = weighted.setdefault(name, [0.0, 0])
        w[0] += v * total
        w[1] += total
    out = list(old_summaries)
    for name, (vs, cs) in weighted.items():
        if (None, name) not in existing:
            out.append({"metric": name, "dataset": None, "value": vs / cs,
                        "count": int(cs), "threshold": None, "passed": None,
                        "higher_is_better": name not in LOWER_IS_BETTER})
    out += [{"metric": name, "dataset": label, "value": v, "count": total,
             "threshold": None, "passed": None,
             "higher_is_better": name not in LOWER_IS_BETTER}
            for label, name, v, total in added]
    return out


def rebuild_timeseries(work_dir: Path, bucket: float) -> dict | None:
    """旧版 timeseries.json 自愈重建：用原始产物补响应码/缓存命中率/均值行。

    读路径（web_service.load_run_timeseries）检测到产物无 version=3 标记时调
    这里：perf_raw 下各档 benchmark_data.db / workload_timeline.json 重算桶级
    点（resp_ok/cache_hit/resp_codes 补齐），engine/run_name/sla/stop/load
    原样保留。旧点已带 ts（epoch 墙钟）→ 按序逐点复用（重算只补桶级
    统计，不重估墙钟）；点数对不上（产物中途变更）则丢弃 ts，前端回退相对轴。
    summaries 按 _merge_missing_means 补缺失均值档（v2 产物因上游键改名整族
    缺失，test3 实踩）。产物缺失 / 重算失败 → None（调用方保留旧文件，读路径
    记忆跳过）。
    """
    ts_path = work_dir / "timeseries.json"
    try:
        old = json.loads(ts_path.read_text(encoding="utf-8"))
        grouped, _partial = _group_summaries(work_dir / "perf_raw")
        level_points, min_raw, _max_raw = _level_timeseries_points(grouped, bucket)
        if not level_points:
            return None
        old_pts = old.get("combined") or []
        total = sum(len(pts) for _l, _u, pts, _r in level_points)
        reuse_ts = len(old_pts) == total
        flat = 0
        for _label, _users, points, _raw_t0 in level_points:
            for pt in points:
                if reuse_ts and old_pts[flat].get("ts") is not None:
                    pt["ts"] = old_pts[flat]["ts"]
                flat += 1
        data: dict = {
            "engine": old.get("engine"), "run_name": old.get("run_name"),
            "bucket_seconds": bucket, "version": 3,
            "series": [{"users": users, "run": 0, "label": label, "points": pts}
                       for label, users, pts, _raw_t0 in level_points],
            "combined": [], "errors": old.get("errors") or [],
            "sla": old.get("sla"), "stop": old.get("stop"),
            "load": old.get("load"),
            "summaries": _merge_missing_means(old.get("summaries") or [], grouped),
        }
        for _label, users, points, raw_t0 in level_points:
            for pt in points:   # combined：与 collect 同款拼接（t 重定基全场首秒）
                data["combined"].append({
                    **pt, "t": round(raw_t0 + pt["t"] - (min_raw or 0), 3),
                    "users": users})
        ts_path.write_text(json.dumps(data, ensure_ascii=False),
                           encoding="utf-8")  # RISK: 回写报告产物文件（原内容被重建覆盖）
        return data
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        logger.warning("timeseries 自愈重建跳过（%s）：%s", work_dir, exc)
        return None


def _partial_summaries(grouped: dict, live: bool = False,
                       opened_map: dict | None = None) -> list[dict]:
    """运行中部分统计行（partial summaries）：overall（count 加权）+ 逐档行。

    opened_map={db 路径: 共享快照连接}——运行中轮询多消费共用一次拷贝，
    关闭与清理归调用方（见 _level_metrics）。overall 供前端统计矩阵运行中
    实时出值，加权函数与终态 attach_threshold_verdict 同源（overall_metrics_map）；
    阈值/达标语义要等收口产物（append_metric_rows/attach_threshold_verdict 在
    collect 内、依赖 spec 规则），运行中给不出就置 None 宁缺毋错；统计口径与
    终态一致（未返回的请求不计入）。live 语义见 _open_db_readable（运行中库
    快照打开）。"""
    levels = [(label, _level_metrics(items, live=live, opened_map=opened_map))
              for label, items in sorted(grouped.items(), key=_level_sort_key)]
    total_all = sum(total for _lb, (_m, total) in levels)
    rows: list[dict] = []
    # overall 行在前（与 serialize_summaries 序一致）
    for name, v in overall_metrics_map([mt for _lb, mt in levels]).items():
        rows.append({"metric": name, "dataset": None, "value": float(v),
                     "count": int(total_all), "threshold": None, "passed": None,
                     "higher_is_better": name not in LOWER_IS_BETTER})
    for label, (metrics, total) in levels:
        for name, v in metrics.items():
            if v is None:
                continue
            rows.append({"metric": name, "dataset": label, "value": float(v),
                         "count": int(total), "threshold": None, "passed": None,
                         "higher_is_better": name not in LOWER_IS_BETTER})
    return rows


# --- 运行中部分时序增量缓存（2026-11-28）：此前每轮询每档 5 次整库快照拷贝
# --- + 全量重算；数据源是引擎流式追加的逐请求库（rowid 单调 = 完成序），已
# --- 冻结桶的点永不变化 → 缓存只存「已冻结点 + 开放桶累计态」，签名不变零
# --- 拷贝、签名变更共享一次拷贝 + O(增量) 折叠。

_TS_ROWS_SQL = (
    "SELECT rowid, completed_time, latency, first_chunk_latency, success,"
    " completion_tokens, time_per_output_token, inter_token_latencies"
    " FROM result WHERE rowid > ? ORDER BY rowid")
_TS_ERRS_SQL = (
    "SELECT completed_time, response_messages FROM result"
    " WHERE NOT success AND rowid > ?")


def _ts_sig(out_dir: Path, bucket: float) -> dict:
    """部分时序缓存签名：各档 db / timeline 文件 mtime_ns+size + 桶秒。引擎
    每批提交都会改动这些文件 → 签名不变 = 无新数据，调用方直接复用缓存响应。"""
    sig: dict = {"bucket": bucket}
    files = sorted(out_dir.glob("**/benchmark_data.db"))
    files += sorted(out_dir.glob("**/workload_timeline.json"))
    for f in files:
        st = f.stat()
        sig[f.relative_to(out_dir).as_posix()] = [st.st_mtime_ns, st.st_size]
    return sig


def _ts_new_state() -> dict:
    """单档增量折叠状态：last_rowid 水位 / t0 同源原始时钟 / 已冻结点 /
    开放桶累计值 / 失败码 (completed, code) 列表。"""
    return {"last_rowid": 0, "t0": None, "frozen": [], "open_idx": None,
            "open": None, "errs": []}


def _ts_fold(state: dict, rows: list[tuple], bucket: float) -> bool:
    """新行折叠进桶状态（rowid 升序 = 完成序；乱序落桶返回 False，调用方
    整档回退全量）。取值语义与 _aggregate_level_db 逐字段一致（秒→毫秒、
    失败只计数、itl JSON 逐段展开、completed 空值兜 0）。"""
    for rowid, completed, latency, ttft, ok, tokens, tpot, itl_json in rows:
        if state["t0"] is None:
            state["t0"] = float(completed or 0.0)
        idx = int(max((completed or 0.0) - state["t0"], 0.0) // bucket)
        prev = state["open_idx"]
        if prev is not None and idx < prev:
            return False
        if prev is None or idx > prev:
            if state["open"] is not None:
                state["frozen"].append(_bucket_point(state["open"], bucket,
                                                     prev))
            state["open"] = {"n": 0, "errors": 0, "tokens": 0.0,
                             "ttft": [], "latency": [], "tpot": [], "itl": []}
            state["open_idx"] = idx
        b = state["open"]
        b["n"] += 1
        b["tokens"] += float(tokens or 0)
        if ok:
            if ttft is not None:
                b["ttft"].append(float(ttft) * 1000.0)
            if latency is not None:
                b["latency"].append(float(latency) * 1000.0)
            if tpot is not None:
                b["tpot"].append(float(tpot) * 1000.0)
            if itl_json:
                try:
                    for iv in json.loads(itl_json):
                        b["itl"].append(float(iv) * 1000.0)
                except ValueError:
                    pass
        else:
            b["errors"] += 1
        state["last_rowid"] = rowid
    return True


def _ts_state_points(state: dict, db_path: Path, bucket: float) -> list[dict]:
    """桶状态 → 时序点：已冻结点 + 开放桶，补失败码与缓存命中率 overlay
    （errs 为增量累计；timeline 文件纯文本无 blob，直接全量差分代价小）。"""
    raw = list(state["frozen"])
    if state["open"] is not None:
        raw.append(_bucket_point(state["open"], bucket, state["open_idx"]))
    err_bucket: dict[int, dict[str, int]] = {}
    t0 = state["t0"] or 0.0
    for completed, code in state["errs"]:
        idx_e = int(max(completed - t0, 0.0) // bucket)
        cell = err_bucket.setdefault(idx_e, {})
        cell[code] = cell.get(code, 0) + 1
    cache_hits = _timeline_cache_buckets(db_path, bucket) or {}
    return _apply_ts_overlay(raw, err_bucket, cache_hits, bucket)


def _ts_level_points(cache: dict, db_path: Path, opened: tuple,
                     bucket: float) -> tuple[list[dict], float] | None:
    """单档部分时序点：rowid 水位增量折叠；状态缺失从 rowid 0 整扫初始化
    （O(N) 一次）；乱序/异常整档状态作废并回退全量管线（同一共享拷贝）。
    返回 (点列表, raw_t0)；档位无任何已提交行 → None（与全量管线同语义）。"""
    levels = cache.setdefault("levels", {})
    key = str(db_path)
    st = levels.get(key)
    conn = opened[0]
    water = st["last_rowid"] if st else 0
    try:
        rows = conn.execute(_TS_ROWS_SQL, (water,)).fetchall()
    except sqlite3.Error:
        return None
    if st is None:
        st = levels[key] = _ts_new_state()
    if rows and not _ts_fold(st, rows, bucket):
        levels.pop(key, None)
        return _aggregate_level_db(db_path, bucket, opened=opened)
    try:
        errs = conn.execute(_TS_ERRS_SQL, (water,)).fetchall()
    except sqlite3.Error:
        errs = []
    st["errs"] += [(float(completed or 0.0), _error_code_from_blob(blob))
                   for completed, blob in errs]
    pts = _ts_state_points(st, db_path, bucket)
    return (pts, st["t0"]) if pts else None


def _ts_resp_from_cache(cache: dict, bucket: float) -> dict:
    """签名命中快速路径：缓存序列重建响应——combined/ts 用当前时刻重锚
    （锚公式同实时管线：最新点≈现在），summaries/errors 原样复用，全程
    零拷贝零查询。"""
    resp = cache["resp"]
    series: list[dict] = []
    combined: list[dict] = []
    t0s = [lv["t0"] for lv in cache.get("levels", {}).values()
           if lv.get("t0") is not None]
    min_raw = min(t0s) if t0s else None
    max_raw = max((e["t0"] + e["points"][-1]["t"] + bucket
                   for e in resp["series"] if e["points"]), default=0.0)
    epoch_base = (time.time() - max_raw - 1.0) if max_raw else 0.0
    for entry in resp["series"]:
        users, raw_t0 = entry["users"], entry["t0"]
        spts = [{**pt, "ts": round(epoch_base + raw_t0 + pt["t"], 3)}
                for pt in entry["points"]]
        series.append({"users": users, "run": 0, "label": entry["label"],
                       "points": spts})
        combined.extend({**pt, "t": round(raw_t0 + pt["t"] - (min_raw or 0), 3),
                         "users": users} for pt in spts)
    return {"engine": "evalscope-perf", "run_name": resp["run_name"],
            "bucket_seconds": bucket, "version": 3, "partial": True,
            "series": series, "combined": combined,
            "errors": resp["errors"], "sla": None, "stop": None,
            "load": None, "summaries": resp["summaries"]}


def partial_timeseries(work_dir: Path, bucket: float) -> dict | None:
    """运行中部分时序合成（实时曲线数据源）：timeseries.json 只在 collect 收口
    写盘，运行中据 perf_raw 下流式落库的逐请求 benchmark_data.db 现算部分曲线
    ——已完成请求全部计入、未返回不计（与终态统计口径一致）。

    三级成本控制（2026-11-28 增量缓存，此前每轮询每档 5 次整库快照拷贝）：
    ①签名命中（无新提交）→ 缓存响应重锚 ts 直接返回，零拷贝零查询；②签名
    变更 → 每档共享一次快照拷贝，点/失败码/统计/max 多消费复用；③点序列按
    rowid 水位增量折叠（已冻结桶不重算），乱序整档回退全量管线。epoch 基准
    同款公式（最新点≈现在）；summaries 为 overall + 逐档行（threshold/passed
    =None，收口后终态产物接替）。非 perf 布局 / 无已完成请求 / 撞写锁 →
    None（404 语义，下轮自然重试）；缓存侧车损坏自动全量重建（纯加速层）。
    """
    out_dir = work_dir / "perf_raw"
    if not out_dir.is_dir():
        return None
    cache_path = ts_cache_path(work_dir)
    try:
        sig = _ts_sig(out_dir, bucket)
        cached = ts_cache_load(cache_path, sig)
        if cached is not None and cached.get("resp"):
            return _ts_resp_from_cache(cached, bucket)
        grouped, _truncated = _group_summaries(out_dir, live=True)
        opened_map: dict[Path, tuple] = {}
        level_points: list[tuple] = []
        cache: dict = {"levels": {}, "resp": None}
        try:
            for label, items in sorted(grouped.items(), key=_level_sort_key):
                for _d, _p, summary_path, users in items:
                    db_path = summary_path.parent / "benchmark_data.db"
                    opened = _open_db_readable(db_path, live=True)
                    if opened is None:
                        continue
                    opened_map[db_path] = opened
                    pts = _ts_level_points(cache, db_path, opened, bucket)
                    if pts is not None:
                        level_points.append((label, users, pts[0], pts[1]))
            summaries = _partial_summaries(grouped, live=True,
                                           opened_map=opened_map)
        finally:
            for conn, tmp_dir in opened_map.values():   # 共享拷贝统一关闭清理
                conn.close()
                if tmp_dir is not None:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
        if not level_points:
            return None
        min_raw = min(t0 for _lb, _u, _pts, t0 in level_points)
        max_raw = max(t0 + pts[-1]["t"] + bucket
                      for _lb, _u, pts, t0 in level_points)
        epoch_base = (time.time() - max_raw - 1.0) if max_raw else 0.0
        data: dict = {
            "engine": "evalscope-perf", "run_name": work_dir.name,
            "bucket_seconds": bucket, "version": 3, "partial": True,
            "series": [{"users": u, "run": 0, "label": lb, "points": pts}
                       for lb, u, pts, _t0 in level_points],
            "combined": [], "errors": [], "sla": None, "stop": None,
            "load": None, "summaries": summaries,
        }
        for _label, users, points, raw_t0 in level_points:
            for pt in points:
                pt["ts"] = round(epoch_base + raw_t0 + pt["t"], 3)
                data["combined"].append({
                    **pt, "t": round(raw_t0 + pt["t"] - (min_raw or 0), 3),
                    "users": users})
        total_failed = sum(int(d.get("Failed Requests") or 0)
                           for items in grouped.values()
                           for d, _p, _path, _u in items)
        if total_failed:
            data["errors"] = [{"key": "failed", "count": total_failed}]
        cache["resp"] = {
            "run_name": work_dir.name, "errors": data["errors"],
            "summaries": summaries,
            "series": [{"label": lb, "users": u, "t0": t0, "points": pts}
                       for lb, u, pts, t0 in level_points],
        }
        ts_cache_save(cache_path, sig, cache)
        return data
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        logger.warning("运行中部分时序合成跳过（%s）：%s", work_dir, exc)
        return None
