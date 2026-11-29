"""locust 适配器（通用 HTTP 压测，evalscope-perf 的并列备选）。

suite yaml 写 ``engine: locust`` 即路由到本适配器；压测委托 locust 子进程
（gevent 协程 + 分布式 worker 支持），aite 负责编排与统一入库。与
evalscope-perf 的分工：后者 LLM 原生指标（TPOT/ITL/吞吐分档）更全，本适配器
面向非 OpenAI 兼容端点改造 / 极端规模分布式 / 通用 HTTP 打点场景。

**复用 suite 的 ``perf`` 配置段**（与 evalscope-perf 同键同语义）：

- 负载：``dataset``（jsonl/csv 逐行 prompt）/ ``prompt``（固定提示词）/
  ``synthetic``（确定性合成）三选一
- 模式：``baseline`` / ``ramp`` / ``soak`` / 省略 mode 直配 ``parallel``；
  **probe 不支持**（SLA 二分搜索是 evalscope perf 专有，配置即报错）；
  **ramp.sla / rate.sla 熔断不支持**（需逐档起压收口判定，配置即报错）
- 时长：``duration``（整场总时长，多档均分）/ ``level_duration``（每档秒数）
  二选一——locust 每档是独立 ``-t`` 进程，到点自退出，无看门狗
- ``spawn_rate``：每档用户拉起速率（用户/秒），缺省 = 档位并发（瞬时拉满）
- ``qps``：闭环封顶目标 QPS（constant_total_pacing）——服务端拖慢时实际
  QPS 随之下降；精确开环 QPS 用 evalscope-perf 的 ``perf.rate``
- ``jitter``：到达抖动秒数（每请求前随机等待 U(0, jitter)；缺省 0——
  零思考时间与 evalscope 形态同构，突发场景测试才显式开启）；
  ``arrival``：到达模型
  poisson（泊松到达）/spike（浪涌）/custom（自定义 QPS 曲线，现网流量形状）
  ——全局节拍器接管限速，并发数退化为在途上限；``extra_body``：请求体扩展
  （vLLM ignore_eos/min_tokens 定长输出等）；``custom_json``：表单兜底透传
  （对象，合并进请求体 extra_body，同键 custom_json 覆盖）；``number`` 对
  locust 无语义，配了忽略

**采集通道（全部走 jsonl 文件，不经 locust stats）**：每档一个
``locust_uN_metrics.jsonl``，每请求一条 {t, ok, error?, latency_ms, ttft_ms,
tpot_ms, itl_avg, itl_p95, itl_n, tokens, gen_ms, prompt_tokens}——collect 从
jsonl 聚合档级指标、秒级时序与全场阶梯曲线（combined，按各档进程墙钟拼接）。
locust stats 通道只保留 POST 原生行（TTFT/
ITL/TPOT 自定义事件会污染 Aggregated 且 int 取整损失精度，故不进 stats）；
请求经 stream=True 真流式读取，端到端延迟单独记录。
"""

from __future__ import annotations

import json
from pathlib import Path

from aite.tools.base import (
    ToolAdapter,
    ToolRunRequest,
    ToolRunResult,
    api_endpoint,
    register_tool,
    run_sync_in_thread,
)
from aite.tools.perf_common import (
    LOWER_IS_BETTER,
    append_metric_rows,
    attach_threshold_verdict,
    export_prompts,
    generate_synthetic_prompts,
    group_errors,
    overall_metrics_map,
    resolve_durations,
    resolve_load,
    resolve_mode_parallel,
    resolve_sla,
    ts_cache_load,
    ts_cache_path,
    ts_cache_save,
    write_timeseries,
)
from aite.tools.subproc import glob_report_files, run_tool_subprocess, which_or_fail
from aite.utils.logging import get_logger

logger = get_logger(__name__)

_LEVEL_GRACE = 120          # 每档子进程超时 = 档时长 + 宽限（locust -t 自退出）
_LOCUSTFILE_TEMPLATE = '''# 由 aite locust 适配器生成（勿手改；regenerate per run）
import json
import os
import random
import time

import gevent
from gevent.lock import Semaphore
from locust import HttpUser, constant, constant_pacing, task
from requests.exceptions import RequestException

URL = os.environ["AITE_LOCUST_URL"]
MODEL = os.environ["AITE_LOCUST_MODEL"]
API_KEY = os.environ.get("AITE_LOCUST_API_KEY", "none")
STREAM = os.environ.get("AITE_LOCUST_STREAM", "1") == "1"
MAX_TOKENS = os.environ.get("AITE_LOCUST_MAX_TOKENS")
PROMPTS_FILE = os.environ["AITE_LOCUST_PROMPTS_FILE"]
METRICS_FILE = os.environ["AITE_LOCUST_METRICS_FILE"]
# 请求留痕（可选）：每请求一行打码后的 request/response 结构 + request_id
# （详情页「请求留痕」tab 数据源；未设置 = 不落留痕）
TRACE_FILE = os.environ.get("AITE_LOCUST_TRACE_FILE", "")
LEVEL_LABEL = os.environ.get("AITE_LOCUST_LEVEL_LABEL", "u")
# QPS 限速（可选）：闭环封顶语义——服务端拖慢时实际 QPS 随之下降；
# user 数退化为最大并发上限。未设置 = 并发模式（无间隔连发）。
QPS = os.environ.get("AITE_LOCUST_QPS")
# 到达抖动（秒）：并发闭环模式每请求前随机等待 U(0, JITTER)——打散同步波次
# （8 user 同相起跑会被服务端批处理正反馈锁死：TTFT 尖峰周期化 + 吞吐虚低）
JITTER = float(os.environ.get("AITE_LOCUST_JITTER", "0") or 0)
# 到达模型（可选，配置后接管限速）：poisson（泊松到达，需 QPS）/ spike（浪涌）/
# custom（自定义 QPS 曲线，模拟现网流量形状）——配置校验见 aite 侧 build_config
ARRIVAL = json.loads(os.environ.get("AITE_LOCUST_ARRIVAL") or "null") or {}
# 请求体扩展（可选）：JSON object 合并进 payload——如 vLLM 定长输出
# {"min_tokens": 256, "ignore_eos": true}（一般 OpenAI 兼容端点不认识会 4xx）
EXTRA_BODY = json.loads(os.environ.get("AITE_LOCUST_EXTRA_BODY") or "{}")

with open(PROMPTS_FILE, encoding="utf-8") as fh:
    PROMPTS = [line for line in (l.strip() for l in fh) if line]


def _record(rec: dict):
    """请求级指标落盘（jsonl）——aite 侧统计与时序的唯一数据源。"""
    with open(METRICS_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\\n")


def _mask_obj(obj):
    """留痕打码：message 内容键值 → ***，结构（role/model/usage）保留。

    键名集合与 aite/tools/perf_common._MASK_KEYS 同步（生成代码无法 import，
    改任一侧搜另一侧）。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            out[k] = ("***" if k in ("content", "text", "prompt", "arguments",
                                     "reasoning", "reasoning_content")
                      else _mask_obj(v))
        return out
    if isinstance(obj, list):
        return [_mask_obj(x) for x in obj]
    return obj


def _trace(rec: dict):
    """请求留痕落盘（jsonl，与 metrics 分文件——不拖慢 partial_timeseries
    1s 轮询热路径）：打码后的 request/response 结构 + request_id。
    失败静默（留痕故障不影响压测）。"""
    if not TRACE_FILE:
        return
    try:
        with open(TRACE_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\\n")
    except OSError:
        pass


def _rate_at(now: float) -> float:
    """到达模型在时刻 now 的全局目标 QPS。"""
    mode = ARRIVAL.get("mode")
    if mode == "poisson":
        return float(QPS)
    if mode == "spike":
        sp = ARRIVAL["spike"]
        in_window = (now % sp["period"]) < sp["spike_duration"]
        return float(sp["spike_qps"] if in_window else sp["base_qps"])
    profile = ARRIVAL["profile"]            # custom：[[t, qps], ...] 阶梯
    span = profile[-1][0]
    if ARRIVAL.get("repeat") and span > 0:
        now = now % span
    rate = float(profile[0][1])
    for t, q in profile:
        if now >= t:
            rate = float(q)
        else:
            break
    return rate


class _Pacer:
    """全局到达节拍器：全部 user 共享一把锁，按到达模型发放请求时隙。

    与 per-user constant_pacing 不同，admission 时刻集中计算间隔——泊松模式
    逐时隙指数随机（真全局泊松过程），浪涌/自定义按当前目标速率均匀发牌。
    并发数（-u）退化为在途上限：user 全忙时请求在节拍器前排队。
    """

    def __init__(self):
        self._next = time.time()
        self._sem = Semaphore()

    def wait(self) -> float:
        with self._sem:
            now = time.time()
            delay = self._next - now
            rate = max(_rate_at(now), 1e-6)
            step = (random.expovariate(rate) if ARRIVAL.get("mode") == "poisson"
                    else 1.0 / rate)
            self._next = max(self._next, now) + step
        return max(delay, 0.0)


_PACER = _Pacer() if ARRIVAL.get("mode") in ("poisson", "spike", "custom") else None


def _wait_time():
    if _PACER is not None:
        return lambda self: _PACER.wait()
    if QPS:
        return constant_pacing(1.0 / float(QPS), constant_total_pacing=True)
    if JITTER > 0:
        return lambda self: random.uniform(0, JITTER)
    return constant(0)


class ChatUser(HttpUser):
    """闭环压测用户：并发模式（连发）或 QPS 限速模式（封顶）。"""

    wait_time = _wait_time()
    host = os.environ.get("AITE_LOCUST_HOST")

    def on_start(self):
        self.client.headers.update({
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
            # requests 缺省携带 Accept-Encoding: gzip——SSE 过压缩网关会被
            # 重缓冲（首包延迟/合批）；aiohttp（evalscope）缺省不请求压缩
            "Accept-Encoding": "identity",
        })
        self._i = -1
        self._seq = 0   # 请求留痕客户端序号（request_id = LEVEL_LABEL#seq）

    def _next_prompt(self):
        self._i = (self._i + 1) % len(PROMPTS)
        return PROMPTS[self._i]

    @task
    def chat(self):
        prompt = self._next_prompt()
        payload = {"model": MODEL, "stream": STREAM,
                   "stream_options": {"include_usage": True},
                   "messages": [{"role": "user", "content": prompt}]}
        if MAX_TOKENS:
            payload["max_tokens"] = int(MAX_TOKENS)
        if EXTRA_BODY:
            payload.update(EXTRA_BODY)
        rid = f"{LEVEL_LABEL}#{self._seq:06d}"
        self._seq += 1
        trace = {"request_id": rid, "resp_id": None, "level": LEVEL_LABEL,
                 "ok": 1, "status": None, "error": None, "t": None,
                 "latency_ms": None, "ttft_ms": None, "tokens": None,
                 "prompt_tokens": None,
                 "request": _mask_obj(payload),
                 "response": None}
        t0 = time.perf_counter()
        # stream=True：真流式观测（TTFT/ITL/TPOT 的前提）——False 时响应
        # 完整缓冲后一次读取，所有到达间隔为 0（观测全废）
        try:
            with self.client.post(URL, json=payload,
                                  name="POST /chat/completions",
                                  catch_response=True, timeout=300,
                                  stream=True) as resp:
                if resp.status_code != 200:
                    resp.failure(f"HTTP {resp.status_code}: "
                                 f"{resp.text[:200]}")
                    _record({"t": time.time(), "ok": 0,
                             "error": f"HTTP {resp.status_code}: "
                                      f"{resp.text[:160]}"})
                    trace.update({"ok": 0, "status": resp.status_code,
                                  "error": f"HTTP {resp.status_code}: "
                                           f"{resp.text[:160]}",
                                  "t": time.time(),
                                  "response": {"_text": resp.text[:200]}})
                    _trace(trace)
                    return
                rec = (self._stream_metrics(resp, t0, trace) if STREAM
                       else self._json_metrics(resp, t0, trace))
                rec["t"] = time.time()
                rec["ok"] = 1
                _record(rec)
                trace.update({"t": rec["t"], "latency_ms": rec["latency_ms"],
                              "ttft_ms": rec["ttft_ms"], "tokens": rec["tokens"],
                              "prompt_tokens": rec["prompt_tokens"]})
                _trace(trace)
                resp.success()
        except RequestException as exc:   # RISK: 捕获面 = 全部 requests 异常（含流中断），一律记失败行——不重试不吞数
            # 连接错误/读超时：client 异常穿出 task，此前这类请求完全不进
            # metrics（请求计数缺失、无文本可归类）——就地记失败行，error
            # 文本归 "0" 桶 + classify_error 归类（aite 侧 _err_types）
            err = (str(exc) or exc.__class__.__name__)[:200]
            _record({"t": time.time(), "ok": 0, "error": err})
            trace.update({"ok": 0, "status": None, "error": err,
                          "t": time.time(), "response": None})
            _trace(trace)


    def _stream_metrics(self, resp, t0: float, trace: dict) -> dict:
        """流式逐块采集：TTFT 首包、ITL 逐块间隔、TPOT（生成段 / (tokens-1)）。

        token 数取 usage.completion_tokens（端点回传 usage 时精确），否则以
        chunk 数近似（主流推理服务 1 chunk ≈ 1 token）。
        """
        ttft_ms = None
        prev_ms = None
        chunk_count = 0
        completion_tokens = None
        prompt_tokens = None
        cached_tokens = None
        itls = []
        # iter_lines 缺省 512B 分块：合批到达的多行共享同一读取时间戳（间隔
        # 记 0）——evalscope 逐 read 同样如此（其 ITL p50 即为 0），ITL 对齐
        # 的关键是下方全量入样不过滤。勿改 chunk_size=1：逐字节读 CPU 开销
        # ~80×（实测 16.7ms vs 0.2ms/请求），gevent 单线程 hub 饱和后首包
        # 读取饿死——TTFT 尾部尖峰（30%+ 请求 >1s）+ QPS 虚低 32%
        for raw in resp.iter_lines():
            if not raw.startswith(b"data: "):
                continue
            now_ms = (time.perf_counter() - t0) * 1000.0
            if ttft_ms is None:
                ttft_ms = now_ms
            elif prev_ms is not None:
                # 全量入样（含合批 0 间隔）——与 evalscope 逐 token 口径一致；
                # 网关缓冲型端点（整包到达）的假流式由 collect 侧守卫拦截
                itls.append(now_ms - prev_ms)
            prev_ms = now_ms
            chunk_count += 1
            data = raw[6:].strip()
            if data == b"[DONE]":
                # 不 break：继续读完尾部空行直至流自然结束——提前退出会让
                # urllib3 判定响应未消费完而弃用连接，每请求重付 TCP+TLS
                # 握手（TTFT 平抬 ~100ms + 服务端连接 churn）
                continue
            if trace["resp_id"] is None:
                # 服务端响应 id（OpenAI 兼容端点首个数据 chunk 即带）——留痕定位键
                try:
                    first = json.loads(data)
                    trace["resp_id"] = (first.get("id")
                                        if isinstance(first, dict) else None)
                except ValueError:
                    pass
            if b'"usage"' in data:
                try:
                    usage = json.loads(data).get("usage") or {}
                    if usage.get("completion_tokens"):
                        completion_tokens = int(usage["completion_tokens"])
                    if usage.get("prompt_tokens"):
                        prompt_tokens = int(usage["prompt_tokens"])
                    # prompt_tokens_details.cached_tokens（OpenAI 兼容缓存明细）：
                    # 有明细对象即纳入分母，显式 0 保留——聚合侧 is not None
                    # 区分「端点没回传」（未知 ≠ 0，整档无明细则不产出该指标）
                    details = usage.get("prompt_tokens_details") or {}
                    if details.get("cached_tokens") is not None:
                        # RISK: 非数值 cached_tokens 抛 ValueError → 外层 except
                        # 吞掉整块解析降级（completion/prompt 已解析值保留，cached 记未知）
                        cached_tokens = int(details["cached_tokens"])
                except ValueError:
                    pass
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        tokens = completion_tokens if completion_tokens else max(chunk_count - 1, 1)
        gen_ms = (prev_ms - ttft_ms) if (ttft_ms is not None and prev_ms is not None) else 0.0
        tpot_ms = round(gen_ms / (tokens - 1), 1) if tokens > 1 and gen_ms > 0 else None
        itl_avg = round(sum(itls) / len(itls), 1) if itls else None
        itl_p95 = round(sorted(itls)[int(0.95 * (len(itls) - 1))], 1) if itls else None
        trace["n_chunks"] = chunk_count
        # 流式响应留痕：只记可定位结构（id/chunk 数/usage），不逐 chunk 落盘
        # （与 evalscope 侧 collapse_stream_chunks 同口径——数百 chunk 会撑爆留痕）
        trace["response"] = {"id": trace["resp_id"], "stream": True,
                             "chunks": chunk_count,
                             "usage": {"completion_tokens": completion_tokens,
                                       "prompt_tokens": prompt_tokens,
                                       "cached_tokens": cached_tokens}}
        return {"latency_ms": latency_ms,
                "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
                "tpot_ms": tpot_ms, "itl_avg": itl_avg, "itl_p95": itl_p95,
                "itl_n": len(itls), "tokens": tokens, "gen_ms": round(gen_ms, 1),
                "prompt_tokens": prompt_tokens, "cached_tokens": cached_tokens}

    def _json_metrics(self, resp, t0: float, trace: dict) -> dict:
        """非流式：整段均摊口径的 TPOT（无 TTFT/ITL，与 evalscope 一致）。"""
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        try:
            data = resp.json()
        except ValueError:
            trace["response"] = {"_text": resp.text[:200]}
            return {"latency_ms": latency_ms, "ttft_ms": None, "tpot_ms": None,
                    "itl_avg": None, "itl_p95": None, "itl_n": 0,
                    "tokens": 0, "gen_ms": 0.0, "prompt_tokens": None,
                    "cached_tokens": None}
        trace["resp_id"] = data.get("id") if isinstance(data, dict) else None
        # 非流式响应留痕：整 payload 打码（content→***，usage/finish_reason 保留）
        trace["response"] = _mask_obj(data) if isinstance(data, dict) else None
        usage = data.get("usage") or {}
        tokens = int(usage.get("completion_tokens") or 0)
        # prompt_tokens_details.cached_tokens：显式 0 保留（未知 ≠ 0，聚合侧
        # 以 is not None 区分「端点没回传」与「回传 0」）
        details = usage.get("prompt_tokens_details") or {}
        cached = details.get("cached_tokens")
        tpot_ms = round(latency_ms / tokens, 1) if tokens > 0 else None
        return {"latency_ms": latency_ms, "ttft_ms": None, "tpot_ms": tpot_ms,
                "itl_avg": None, "itl_p95": None, "itl_n": 0,
                "tokens": tokens, "gen_ms": round(latency_ms, 1),
                "prompt_tokens": int(usage.get("prompt_tokens") or 0) or None,
                # RISK: int(cached) 对非数值串抛 ValueError 且无外层捕获 → 请求记
                # 错（响应体已过 resp.json()，真实端点 cached_tokens 恒为 int，异常面窄）
                "cached_tokens": int(cached) if cached is not None else None}
'''


@register_tool("locust")
class LocustAdapter(ToolAdapter):
    name = "locust"

    def build_config(self, req: ToolRunRequest) -> dict:
        """perf yaml 段 → 每档 locust CLI 参数（纯函数可单测）。

        负载/模式/时长解析共用 perf_common（probe 拒绝、时长必配）。
        """
        cfg = req.perf
        model = str(req.target.get("model") or "").strip()
        if not model:
            raise ValueError("locust 需要 target.model")
        url, api_key = api_endpoint(req.target)
        dataset, prompt, synthetic = resolve_load(cfg)
        resolve_sla(cfg, allow=False)   # ramp.sla/rate.sla 显式拒绝（无档间熔断）
        mode, parallel, _probe = resolve_mode_parallel(cfg, allow_probe=False)
        if cfg.get("number") is not None:
            logger.info("locust 忽略 perf.number（locust 按时长/用户数驱动）")
        plan = resolve_durations(cfg, mode=mode, n_levels=len(parallel), require=True)

        qps = cfg.get("qps")
        if qps is not None and (not isinstance(qps, (int, float))
                                or isinstance(qps, bool) or qps <= 0):
            raise ValueError("perf.qps 须为 >0 的数字（目标总 QPS，闭环封顶）")

        jitter = cfg.get("jitter")
        if jitter is not None and (not isinstance(jitter, (int, float))
                                   or isinstance(jitter, bool) or jitter < 0):
            raise ValueError("perf.jitter 须为 ≥0 的数字（秒，到达抖动——打散同步波次）")
        if jitter is None:
            jitter = 0.0   # 缺省 0 = 零思考时间在途钉满，与 evalscope 形态同构
                           # （keep-alive 修复后到达自然错开，无需抖动护航；
                           #  突发场景显式配 jitter/arrival 刻意制造）
        arrival = self._resolve_arrival(cfg, qps)
        if arrival is not None and arrival["mode"] != "poisson" and qps is not None:
            logger.info("locust arrival=%s 接管限速，perf.qps=%s 忽略",
                        arrival["mode"], qps)
        extra_body = cfg.get("extra_body") or {}
        if not isinstance(extra_body, dict):
            raise ValueError("perf.extra_body 须为对象（合并进请求体，"
                             "如 vLLM 的 {min_tokens, ignore_eos} 定长输出）")
        custom_json = cfg.get("custom_json")
        if custom_json is not None:
            # 表单兜底透传（v2 表单扩展参数卡）：合并进请求体，同键覆盖 extra_body
            if not isinstance(custom_json, dict):
                raise ValueError("perf.custom_json 须为对象"
                                 "（locust 引擎兜底 = 合并进请求体）")
            extra_body = {**extra_body, **custom_json}

        spawn_rate = cfg.get("spawn_rate")
        output_dir = req.work_dir / "locust_raw"
        # 重复并发档（如 [4, 4] 稳定性复跑）共用此前缀会互相覆盖/append 合并
        # → 全档加执行序后缀消歧（collect 侧 locust_u<users>_<序> → u<users>#<序>）
        duplicated = len(parallel) != len(set(parallel))
        runs = []
        for i, (users, secs) in enumerate(
                zip(parallel, self._level_seconds(plan, parallel), strict=True), 1):
            stem = f"locust_u{users}" + (f"_{i}" if duplicated else "")
            prefix = output_dir / stem
            rate = int(spawn_rate) if spawn_rate else users   # 缺省瞬时拉满
            runs.append({"users": users, "spawn_rate": rate, "seconds": float(secs),
                         "csv": str(prefix), "html": f"{prefix}_report.html",
                         "metrics_file": str(output_dir / f"{stem}_metrics.jsonl"),
                         "trace_file": str(output_dir / f"{stem}_trace.jsonl"),
                         "label": "u" + stem[len("locust_u"):].replace("_", "#")})

        return {
            "url": url, "model": model, "api_key": api_key,
            "dataset": dataset, "prompt": prompt, "synthetic": synthetic,
            "stream": bool(cfg.get("stream", True)),
            "qps": float(qps) if qps is not None else None,
            "max_tokens": cfg.get("max_tokens"),
            "jitter": float(jitter) if jitter else 0.0,
            "arrival": arrival, "extra_body": extra_body,
            "locustfile": str(req.work_dir / "locustfile.py"),
            "prompts_file": str(req.work_dir / "load" / "prompts.txt"),
            "runs": runs,
            "output_dir": str(output_dir),
        }

    @staticmethod
    def _resolve_arrival(cfg: dict, qps) -> dict | None:
        """perf.arrival 到达模型校验 → 模板环境 JSON（locust 专有）。

        poisson 泊松到达（需 qps 作平均速率）；spike 浪涌（基线与峰值 QPS 按
        周期切换）；custom 自定义 QPS 阶梯曲线（模拟现网流量形状，可 repeat
        循环）。配置后由全局节拍器接管限速（qps 封顶不再生效）。
        """
        raw = cfg.get("arrival")
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ValueError("perf.arrival 须为对象（mode: poisson | spike | custom）")
        mode = raw.get("mode")
        if mode == "poisson":
            if qps is None:
                raise ValueError("arrival.mode=poisson 需要 perf.qps（平均到达率）")
            return {"mode": "poisson"}
        if mode == "spike":
            sp = raw.get("spike")
            if not isinstance(sp, dict):
                raise ValueError("arrival.spike 须为对象 {base_qps, spike_qps, "
                                 "period, spike_duration}")
            keys = ("base_qps", "spike_qps", "period", "spike_duration")
            if any(not isinstance(sp.get(k), (int, float)) or isinstance(sp.get(k), bool)
                   or sp.get(k) <= 0 for k in keys):
                raise ValueError(f"arrival.spike 的 {keys} 须为 >0 的数字")
            if sp["spike_duration"] > sp["period"]:
                raise ValueError("arrival.spike.spike_duration 须 ≤ period（浪涌窗口）")
            return {"mode": "spike",
                    "spike": {k: float(sp[k]) for k in keys}}
        if mode == "custom":
            profile = raw.get("profile")
            if (not isinstance(profile, list) or len(profile) < 1
                    or not all(isinstance(pt, (list, tuple)) and len(pt) == 2
                               and isinstance(pt[0], (int, float))
                               and not isinstance(pt[0], bool) and pt[0] >= 0
                               and isinstance(pt[1], (int, float))
                               and not isinstance(pt[1], bool) and pt[1] > 0
                               for pt in profile)):
                raise ValueError("arrival.custom.profile 须为 [[t 秒, qps], ...] "
                                 "数组（t ≥ 0 升序，qps > 0）")
            times = [pt[0] for pt in profile]
            if times != sorted(times):
                raise ValueError("arrival.custom.profile 的 t 须升序")
            return {"mode": "custom",
                    "profile": [[float(t), float(q)] for t, q in profile],
                    "repeat": bool(raw.get("repeat"))}
        raise ValueError("perf.arrival.mode 须为 poisson | spike | custom")

    @staticmethod
    def _level_seconds(plan, parallel: list[int]) -> list[float]:
        """每档秒数：level_duration 直传；duration 单档直传/多档均分。"""
        per = plan.per_level
        return [per] * len(parallel) if per is not None else [0.0] * len(parallel)

    async def run(self, req: ToolRunRequest) -> ToolRunResult:
        cfg = self.build_config(req)
        self._write_load(cfg)
        await run_sync_in_thread(self._exec, cfg)
        return self.collect(req)

    def _write_load(self, cfg: dict) -> None:
        """负载落盘：locustfile + 逐行 prompt 文件（dataset/prompt/synthetic 统一）。"""
        Path(cfg["locustfile"]).parent.mkdir(parents=True, exist_ok=True)
        Path(cfg["locustfile"]).write_text(_LOCUSTFILE_TEMPLATE, encoding="utf-8")
        dest = Path(cfg["prompts_file"])
        if cfg["dataset"]:
            n = export_prompts(cfg["dataset"], dest)
            logger.info("locust 数据集负载导出 %d 条 prompt", n)
        elif cfg["synthetic"]:
            prompts = generate_synthetic_prompts(**cfg["synthetic"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text("\n".join(prompts) + "\n", encoding="utf-8")
            logger.info("locust 合成负载生成 %d 条 prompt", len(prompts))
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(cfg["prompt"] + "\n", encoding="utf-8")

    def _exec(self, cfg: dict) -> None:
        """逐档 subprocess 执行 locust；任一档超时/失败即抛错（后续档不跑）。"""
        binary = which_or_fail("locust", "未找到 locust CLI——请 pip install"
                               " 'aite[locust]'（或 pip install locust）")
        out_dir = Path(cfg["output_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        log_path = out_dir.parent / "logs" / "locust.log"
        # 首行产物路径头（报告路径以日志为准——详情页结果卡已下线）；各档追加写
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            f"[报告产物目录] {out_dir.resolve()}\n"
            f"[运行统计] {(out_dir.parent / 'timeseries.json').resolve()}\n\n",
            encoding="utf-8")
        base_env = {
            "PYTHONUTF8": "1",
            "AITE_LOCUST_URL": cfg["url"],
            "AITE_LOCUST_MODEL": cfg["model"],
            "AITE_LOCUST_API_KEY": cfg["api_key"],
            "AITE_LOCUST_STREAM": "1" if cfg["stream"] else "0",
            "AITE_LOCUST_PROMPTS_FILE": cfg["prompts_file"],
        }
        if cfg["max_tokens"]:
            base_env["AITE_LOCUST_MAX_TOKENS"] = str(int(cfg["max_tokens"]))
        if cfg["qps"]:
            base_env["AITE_LOCUST_QPS"] = str(cfg["qps"])
        base_env["AITE_LOCUST_JITTER"] = str(cfg["jitter"])   # 缺省 0（与 evalscope 同形态）
        if cfg["arrival"]:
            base_env["AITE_LOCUST_ARRIVAL"] = json.dumps(cfg["arrival"])
        if cfg["extra_body"]:
            base_env["AITE_LOCUST_EXTRA_BODY"] = json.dumps(cfg["extra_body"])
        host = cfg["url"].rsplit("/chat/completions", 1)[0]
        for run in cfg["runs"]:
            env_extra = dict(base_env, AITE_LOCUST_METRICS_FILE=run["metrics_file"],
                             AITE_LOCUST_TRACE_FILE=run["trace_file"],
                             AITE_LOCUST_LEVEL_LABEL=run["label"])
            args = [
                binary, "-f", cfg["locustfile"], "--headless", "--only-summary",
                "--csv", run["csv"],
                "--html", run["html"],
                "-u", str(run["users"]), "-r", str(run["spawn_rate"]),
                "-t", f"{int(run['seconds'])}s", "--host", host,
            ]
            outcome, out, err = run_tool_subprocess(
                args, log_path=log_path, timeout=int(run["seconds"]) + _LEVEL_GRACE,
                env_extra=env_extra,
                # RISK: 首行头已预写，append_log 恒 True——若回退首轮截断会吃掉头部
                append_log=True,
                log_prefix=f"=== u{run['users']} × {run['seconds']}s ===\n")
            if outcome is None:
                raise RuntimeError(
                    f"locust 档位超时（u{run['users']}，"
                    f"{int(run['seconds']) + _LEVEL_GRACE}s）")
            if outcome != 0:
                raise RuntimeError(f"locust 执行失败（u{run['users']}，exit={outcome}），"
                                   f"日志: {log_path}\n{out[-2000:]}")

    # ---------------------------------------------------------------- collect

    def collect(self, req: ToolRunRequest) -> ToolRunResult:
        """解析各档 locust_uN_metrics.jsonl → 指标行 + 失败明细 + 秒级时序。"""
        cfg = self.build_config(req)   # 纯函数，重复调用拿 output_dir
        out = ToolRunResult()
        metrics_files = sorted(Path(cfg["output_dir"]).glob("locust_u*_metrics.jsonl"))
        if not metrics_files:
            raise RuntimeError(f"未找到压测产出（{cfg['output_dir']}/locust_u*_metrics.jsonl），"
                               "查看 logs/locust.log")
        all_recs: list[dict] = []
        level_metrics: list[tuple[dict, int]] = []
        for mf in metrics_files:
            # 档名 locust_u<users> 或重复档消歧 locust_u<users>_<执行序>
            stem = mf.name[len("locust_u"):-len("_metrics.jsonl")]
            users = int(stem.partition("_")[0])
            label = "locust:u" + stem.replace("_", "#")
            recs = self._read_recs(mf)
            metrics = self._collect_level(req, out, recs, label)
            self._collect_failures(out, recs, label)
            if metrics is not None:
                level_metrics.append((metrics, len(recs)))
            all_recs.extend({**r, "users": users} for r in recs)
        # 低代码阈值规则组：overall 图上判 and/or/! 结论（result.perf 持久化）
        attach_threshold_verdict(out, req.metric_rules, level_metrics)

        # ---- 秒级时序（请求完成时刻 epoch → 1s 桶）----
        series, combined = self._series_from_recs(all_recs)
        from aite.tools import serialize_summaries  # 懒导入：包 __init__ 注册适配器，顶层导入成环
        err_groups = self._err_groups(all_recs)
        timeseries: dict = {"engine": self.name, "run_name": req.run_name,
                            "bucket_seconds": 1.0,
                            "series": series, "combined": combined,
                            "errors": self._errors_summary(all_recs),
                            "summaries": serialize_summaries(out.rows)}
        if err_groups:
            timeseries["err_groups"] = err_groups
        write_timeseries(out, Path(cfg["output_dir"]).parent, timeseries)
        out.report_files.update(glob_report_files(Path(cfg["output_dir"]).parent, (
            "locust_raw/**/*.html",
            "locust_raw/**/*_metrics.jsonl",
            "locust_raw/**/*_trace.jsonl",
            "logs/locust.log",
        )))
        return out

    @staticmethod
    def _read_recs(path: Path) -> list[dict]:
        """读 metrics jsonl（跳过损坏行——截断/写盘竞争时宁缺毋错）。"""
        recs = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except ValueError:
                logger.warning("locust %s: 跳过损坏的指标行", path.name)
        return recs

    def _collect_level(self, req: ToolRunRequest, out: ToolRunResult,
                       recs: list[dict], label: str) -> dict | None:
        """单档 metrics jsonl → 指标行，返回档级指标图（无请求记录时 None）。"""
        if not recs:
            logger.warning("locust %s: 无请求记录，跳过", label)
            return None
        ok_recs = [r for r in recs if r.get("ok")]
        share = self._buffered_share(ok_recs)
        if share >= 0.9:
            logger.warning(
                "locust %s: %.0f%% 请求 TTFT≈总延迟——端点疑似整包缓冲（非真流式），"
                "TPOT/ITL 不可测拒绝入库（output_tps 墙钟聚合口径仍可测，保留）",
                label, share * 100)
            # 就地置空：指标行与秒级时序同步剔除假流式测量（TTFT 保留，退化为端到端口径）
            for r in recs:
                for k in ("tpot_ms", "itl_avg", "itl_p50", "itl_p90",
                          "itl_p95", "itl_p99", "itl_max", "gen_ms"):
                    r[k] = None
        def mean(key: str) -> float | None:
            vals = [float(r[key]) for r in ok_recs if r.get(key) is not None]
            return round(sum(vals) / len(vals), 1) if vals else None

        def p95(key: str) -> float | None:
            vals = sorted(float(r[key]) for r in ok_recs if r.get(key) is not None)
            if not vals:
                return None
            pos = min(int(0.95 * (len(vals) - 1)) + 1, len(vals) - 1)
            return vals[pos]

        metrics = self._aggregate_request_metrics(ok_recs, recs)
        append_metric_rows(out.rows, req.metric_thresholds, label,
                           metrics, len(recs), rules=req.metric_rules)
        if metrics.get("qps") is not None:
            out.raw_score[label] = metrics["qps"]
        return metrics

    def _aggregate_request_metrics(self, ok_recs: list[dict],
                                   recs: list[dict]) -> dict:
        """请求级样本 → 档级指标字典（时延族全分位表驱动；键名保持兼容）。

        时延族（latency/ttft/tpot）逐请求一个样本 → 档级分位即精确值；ITL
        逐请求存同档统计量（itl_p50 等）→ 档级 pXX 为其再聚合、max 为精确值。
        采样缺失的键直接省略（旧版 jsonl 无 itl 档位 / 缓冲门禁清空后：
        未知 ≠ 0，原则 9——宁缺毋错）。
        """

        def mean(key: str) -> float | None:
            vals = [float(r[key]) for r in ok_recs if r.get(key) is not None]
            return round(sum(vals) / len(vals), 1) if vals else None

        def pct(key: str, q: float) -> float | None:
            vals = sorted(float(r[key]) for r in ok_recs if r.get(key) is not None)
            if not vals:
                return None
            pos = min(int(q * (len(vals) - 1)) + 1, len(vals) - 1)
            return vals[pos]

        def vmax(key: str) -> float | None:
            vals = [float(r[key]) for r in ok_recs if r.get(key) is not None]
            return max(vals) if vals else None

        metrics: dict = {}
        families = (("latency", "latency_ms", "latency_avg_ms"),
                    ("ttft", "ttft_ms", "ttft_ms"),
                    ("tpot", "tpot_ms", "tpot_ms"))
        for name, key, avg_key in families:
            if (avg := mean(key)) is not None:
                metrics[avg_key] = avg
            for tag, q in (("p50", 0.50), ("p90", 0.90), ("p95", 0.95),
                           ("p99", 0.99)):
                if (v := pct(key, q)) is not None:
                    metrics[f"{name}_{tag}_ms"] = v
            if (v := vmax(key)) is not None:
                metrics[f"{name}_max_ms"] = v
        if (v := mean("itl_avg")) is not None:
            metrics["itl_ms"] = v
        for tag, q in (("p50", 0.50), ("p90", 0.90), ("p95", 0.95),
                       ("p99", 0.99)):
            if (v := pct(f"itl_{tag}", q)) is not None:
                metrics[f"itl_{tag}_ms"] = v
        if (v := vmax("itl_max")) is not None:
            metrics["itl_max_ms"] = v

        total = len(recs)
        failed = total - len(ok_recs)
        span = self._span_seconds(recs)
        metrics["qps"] = round(total / span, 3) if span and span > 0 else None
        error_rate = failed / total if total else None
        metrics["error_rate"] = error_rate
        metrics["success_rate"] = 1 - error_rate if error_rate is not None else None
        metrics["output_tps"] = self._global_tps(recs)
        metrics["avg_input_tokens"] = self._mean_key(recs, "prompt_tokens")
        metrics["avg_output_tokens"] = self._mean_key(recs, "tokens")
        # 缓存命中率 = Σcached / Σprompt（仅端点回传缓存明细的请求；token 加权，
        # 未回传 = 未知而非 0——整档无回传则不产出该指标）
        with_cache = [r for r in ok_recs
                      if r.get("cached_tokens") is not None
                      and r.get("prompt_tokens")]
        if with_cache:
            metrics["cache_hit_rate"] = round(
                sum(float(r["cached_tokens"]) for r in with_cache)
                / sum(float(r["prompt_tokens"]) for r in with_cache), 4)
        return metrics

    @staticmethod
    def _buffered_share(ok_recs: list[dict]) -> float:
        """TTFT≈端到端延迟的请求占比（网关缓冲/假流式检测）。

        整包缓冲的响应首字节随完整 body 一起到达（ttft_ms ≥ 0.95×latency_ms），
        ITL 全 0、TPOT 失真。真流式请求 TTFT 占比通常 <0.5，阈值留足余量。
        """
        if not ok_recs:
            return 0.0
        hits = sum(1 for r in ok_recs
                   if r.get("ttft_ms") is not None and r.get("latency_ms")
                   and float(r["ttft_ms"]) >= 0.95 * float(r["latency_ms"]))
        return hits / len(ok_recs)

    @staticmethod
    def _span_seconds(recs: list[dict]) -> float | None:
        """首末请求完成时刻差（秒）；不足两条返回 None。"""
        ts = sorted(float(r["t"]) for r in recs if r.get("t"))
        return (ts[-1] - ts[0]) if len(ts) >= 2 else None

    @staticmethod
    def _mean_key(recs: list[dict], key: str) -> float | None:
        vals = [float(r[key]) for r in recs if r.get(key) is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    @staticmethod
    def _global_tps(recs: list[dict]) -> float | None:
        """输出吞吐（与 evalscope Output Throughput 同口径）：Σtokens ÷ 墙钟时长。

        evalscope 按测试墙钟聚合（8 并发的 tok/s 是 8 流之和）；locust 旧口径
        Σtokens/Σ生成秒实为单流速率（≈1000/ITL），同名指标差 ~在途并发倍——
        2026-09-17 对比工具首次暴露。单流速率由 ITL 已覆盖，此处对齐聚合口径。
        """
        with_tok = [r for r in recs if r.get("ok") and r.get("tokens")]
        if len(with_tok) < 2:
            return None
        total_tokens = sum(float(r["tokens"]) for r in with_tok)
        start = min(float(r["t"]) - float(r.get("latency_ms") or 0) / 1000.0
                    for r in with_tok)
        end = max(float(r["t"]) for r in with_tok)
        wall = end - start
        return round(total_tokens / wall, 1) if wall > 0 else None

    @staticmethod
    def _collect_failures(out: ToolRunResult, recs: list[dict], label: str) -> None:
        """错误明细聚合：错误文本 × 次数。"""
        errs: dict[str, int] = {}
        for rec in recs:
            if rec.get("ok") or not rec.get("error"):
                continue
            errs[rec["error"]] = errs.get(rec["error"], 0) + 1
        for err, n in sorted(errs.items(), key=lambda kv: -kv[1]):
            out.failures.append({"dataset": label, "case": "POST",
                                 "detail": f"{err} ×{n}"})

    def _series_from_recs(self, recs: list[dict]) -> tuple[list[dict], list[dict]]:
        """全部请求（带 users 标记）→ 各档 1s 桶 series + 全场 combined 阶梯。

        series 每档独立相对轴（t 自档内首秒起）；combined 复制各档点、按墙钟
        ts（各档进程同源时钟）排序、t 重定基为全场首秒——多档 ramp 一条
        连续曲线看完整个爬坡（与 evalscope-perf 的 combined 同语义）。
        点补响应码计数（resp_ok/resp_codes：成功记 "200"，失败按 error 的
        "HTTP <码>" 前缀解析、非 HTTP 错误归 "error"——与 evalscope 失败行
        口径一致）与缓存命中率（cache_hit = 桶内 Σcached/Σprompt×100，分母
        只取回传明细的请求，无明细为 None——未知 ≠ 0）。
        """
        if not recs:
            return [], []
        by_user_sec: dict[tuple[int, int], dict] = {}
        for r in recs:
            t = r.get("t")
            if t is None:
                continue
            key = (int(r.get("users") or 0), int(t))
            b = by_user_sec.setdefault(key, {"n": 0, "fails": 0, "tokens": 0.0,
                                             "cached": 0.0, "prompt_c": 0.0,
                                             "codes": {},
                                             "ttft": [], "latency": [], "tpot": [],
                                             "itl": []})
            b["n"] += 1
            b["tokens"] += float(r.get("tokens") or 0)
            if r.get("ok"):
                for dst, src in (("ttft", "ttft_ms"), ("latency", "latency_ms"),
                                 ("tpot", "tpot_ms"), ("itl", "itl_avg")):
                    v = r.get(src)
                    if v is not None:
                        b[dst].append(float(v))
                # 桶级命中率分母只取带回传明细的请求（未知 ≠ 0）
                if r.get("cached_tokens") is not None and r.get("prompt_tokens"):
                    b["cached"] += float(r["cached_tokens"])
                    b["prompt_c"] += float(r["prompt_tokens"])
                b["codes"]["200"] = b["codes"].get("200", 0) + 1
            else:
                b["fails"] += 1
                err = str(r.get("error") or "")
                # "HTTP 429" → "429"；非 HTTP 错误（连接/超时）无码 → "0"
                code = (err[5:].split(":", 1)[0].strip()
                        if err.startswith("HTTP ") else "0") or "0"
                b["codes"][code] = b["codes"].get(code, 0) + 1
        t0_global = min(sec for _u, sec in by_user_sec)
        series: list[dict] = []
        combined: list[dict] = []
        for u in sorted({users for users, _sec in by_user_sec}):
            secs = {sec: b for (uu, sec), b in by_user_sec.items() if uu == u}
            t0 = min(secs)
            points = []
            for sec in sorted(secs):
                b = secs[sec]
                ttft_avg = round(sum(b["ttft"]) / len(b["ttft"]), 1) if b["ttft"] else None
                ttft_p95 = round(max(b["ttft"]), 1) if b["ttft"] else None
                lat_avg = round(sum(b["latency"]) / len(b["latency"]), 1) if b["latency"] else None
                lat_p95 = round(max(b["latency"]), 1) if b["latency"] else None
                tpot_avg = round(sum(b["tpot"]) / len(b["tpot"]), 1) if b["tpot"] else None
                tpot_p95 = round(max(b["tpot"]), 1) if b["tpot"] else None
                itl_avg = round(sum(b["itl"]) / len(b["itl"]), 1) if b["itl"] else None
                itl_p95 = round(max(b["itl"]), 1) if b["itl"] else None
                pt = {
                    "t": round(sec - t0, 3), "users": u, "ts": round(sec, 3),
                    "ttft_avg": ttft_avg, "ttft_p95": ttft_p95,
                    "latency_avg": lat_avg, "latency_p95": lat_p95,
                    "tpot_avg": tpot_avg, "tpot_p95": tpot_p95,
                    "itl_avg": itl_avg, "itl_p95": itl_p95,
                    "rps": round(b["n"], 3), "tok_s": round(b["tokens"], 1),
                    "errors": int(b["fails"]),
                    "resp_ok": b["n"] - b["fails"],
                    "resp_codes": b["codes"],
                    "cache_hit": (round(b["cached"] / b["prompt_c"] * 100, 1)
                                  if b["prompt_c"] > 0 else None),
                }
                points.append(pt)
                combined.append({**pt, "t": round(sec - t0_global, 3)})
            series.append({"users": u, "run": 0, "label": f"locust:u{u}",
                           "points": points})
        combined.sort(key=lambda p: p["ts"])
        return series, combined

    def _errors_summary(self, recs: list[dict]) -> list[dict]:
        errs: dict[str, int] = {}
        for r in recs:
            if not r.get("ok") and r.get("error"):
                errs[r["error"]] = errs.get(r["error"], 0) + 1
        return [{"key": k, "count": c} for k, c in
                sorted(errs.items(), key=lambda kv: -kv[1])]

    def _err_groups(self, recs: list[dict]) -> list[dict]:
        """失败内容分组（timeseries.err_groups 数据源，失败详情表行序）：非 200
        → (码, 响应体片段)，异常 → ("0", 异常文本)——group_errors 归一分组
        （request_id 等变量剥掉，同类报错一行），条数降序。HTTP 码失败与无码
        失败同表呈现，内容可见。"""
        pairs: list[tuple[str, str]] = []
        for r in recs:
            if r.get("ok") or not r.get("error"):
                continue
            err = str(r["error"])
            if err.startswith("HTTP "):
                code, _, body = err[5:].partition(":")
                pairs.append((code.strip() or "0", body))
            else:
                pairs.append(("0", err))
        return group_errors(pairs)

    def list_tasks(self) -> list[dict]:
        """locust 无任务目录概念，返回单一 chat 压测伪任务（指标清单）。"""
        return [{
            "name": "chat",
            "pretty_name": "Chat 压测（通用 HTTP / locust）",
            "metrics": ["ttft_ms", "ttft_p95_ms", "latency_avg_ms", "latency_p95_ms",
                        "itl_ms", "itl_p95_ms", "tpot_ms", "tpot_p95_ms",
                        "qps", "output_tps", "avg_input_tokens", "avg_output_tokens",
                        "error_rate", "success_rate", "cache_hit_rate"],
            "tags": ["perf", "locust"],
            "few_shot_num": None,
        }]


def rebuild_timeseries(work_dir: Path) -> dict | None:
    """旧版 locust timeseries.json 自愈重建：locust_raw/**/*_metrics.jsonl 原始
    采集记录 → _series_from_recs 重算桶级响应码/缓存命中率 + errors，其余字段
    （engine/run_name/summaries 等）原样保留。

    web_service.load_run_timeseries 检测到产物点缺 resp_codes 键时调（读路径
    回写重建产物到 work_dir，同 evalscope 旧产物自愈）；旧 jsonl 无
    cached_tokens → 命中率点为 None 缺测（宁缺毋错），新采集端起跑的轮次才
    有真实命中率。jsonl 全无 / 全损坏 / 无有效点 → None（调用侧记忆跳过）。"""
    ts_path = work_dir / "timeseries.json"
    try:
        old = json.loads(ts_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    recs: list[dict] = []
    for mf in sorted(work_dir.glob("locust_raw/locust_u*_metrics.jsonl")):
        stem = mf.name[len("locust_u"):-len("_metrics.jsonl")]
        users = int(stem.partition("_")[0])
        recs.extend({**r, "users": users} for r in LocustAdapter._read_recs(mf))
    if not recs:
        return None
    adapter = LocustAdapter()
    series, combined = adapter._series_from_recs(recs)
    if not series:
        return None
    err_groups = adapter._err_groups(recs)
    merged = {**old, "series": series, "combined": combined,
              "errors": adapter._errors_summary(recs)}
    if err_groups:
        merged["err_groups"] = err_groups
    # RISK: 读路径（web_service）调用时回写重建产物到 work_dir（同 evalscope 自愈写回）
    ts_path.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
    return merged


def _metrics_sig(work_dir: Path) -> dict:
    """partial 时序缓存签名：各档 metrics jsonl 的 mtime_ns+size。采集端每完成
    一请求追加一行即改动文件 → 签名不变 = 无新数据（响应级缓存直接复用，
    免重复全量重读重算）。"""
    sig: dict = {}
    for mf in sorted(work_dir.glob("locust_raw/locust_u*_metrics.jsonl")):
        st = mf.stat()
        sig[mf.name] = [st.st_mtime_ns, st.st_size]
    return sig


def partial_timeseries(work_dir: Path) -> dict | None:
    """运行中部分时序合成（locust 实时曲线数据源）：timeseries.json 只在
    collect 收口写盘，运行中据 locust_raw 下逐请求 metrics jsonl（采集端
    _record 完成一条 append 一行即落盘）现算部分曲线——已完成请求全部计入、
    在途不计（与终态统计口径一致）。

    与 collect 同款管线：_read_recs（跳损坏行）→ 缓冲门禁（与 _collect_level
    同款：TTFT≈延迟 ≥90% 剔除假流式 TPOT/ITL）→ _series_from_recs →
    _errors_summary；点 ts 即采集端完成时刻 epoch（jsonl t 键，与终态产物
    同源），轮询逐次整条重算（幂等，天然随进度增长）。响应级签名缓存
    （2026-11-28，纯加速层：jsonl 追加型文本无 sqlite 锁问题，不需快照拷贝，
    只省无新数据轮询的重复重算）：签名命中直接复用缓存响应。响应带
    partial=True 标记；summaries 为 overall（count 加权）+ 逐档行
    （threshold/passed=None——收口后终态产物接替）。无 jsonl / 无有效点 →
    None（调用方保持 404 语义，下一轮轮询自然重试）。
    """
    sig = _metrics_sig(work_dir)
    cached = ts_cache_load(ts_cache_path(work_dir), sig)
    if cached is not None and cached.get("resp"):
        return {**cached["resp"], "partial": True}
    adapter = LocustAdapter()
    recs: list[dict] = []
    levels: list[tuple[str, list[dict]]] = []
    for mf in sorted(work_dir.glob("locust_raw/locust_u*_metrics.jsonl")):
        stem = mf.name[len("locust_u"):-len("_metrics.jsonl")]
        users = int(stem.partition("_")[0])
        level_recs = LocustAdapter._read_recs(mf)
        if not level_recs:
            continue
        ok = [r for r in level_recs if r.get("ok")]
        if adapter._buffered_share(ok) >= 0.9:
            # 假流式测量就地剔除（与 collect/_collect_level 同款门禁口径）
            for r in level_recs:
                for k in ("tpot_ms", "itl_avg", "itl_p50", "itl_p90",
                          "itl_p95", "itl_p99", "itl_max", "gen_ms"):
                    r[k] = None
        levels.append(("locust:u" + stem.replace("_", "#"), level_recs))
        recs.extend({**r, "users": users} for r in level_recs)
    if not recs:
        return None
    series, combined = adapter._series_from_recs(recs)
    if not series:
        return None
    level_stats: list[tuple[str, tuple[dict, int]]] = []
    for label, level_recs in levels:
        ok_recs = [r for r in level_recs if r.get("ok")]
        metrics = adapter._aggregate_request_metrics(ok_recs, level_recs)
        level_stats.append((label, (metrics, len(level_recs))))
    total_all = sum(total for _lb, (_m, total) in level_stats)
    summaries: list[dict] = []
    # overall 行在前（dataset=None，count 加权，与终态 persist 口径同源）
    for name, v in overall_metrics_map([mt for _lb, mt in level_stats]).items():
        summaries.append({"metric": name, "dataset": None, "value": float(v),
                          "count": int(total_all), "threshold": None,
                          "passed": None,
                          "higher_is_better": name not in LOWER_IS_BETTER})
    for label, (metrics, total) in level_stats:
        for name, v in metrics.items():
            if v is None:
                continue
            summaries.append({"metric": name, "dataset": label,
                              "value": float(v), "count": int(total),
                              "threshold": None, "passed": None,
                              "higher_is_better": name not in LOWER_IS_BETTER})
    resp = {"engine": "locust", "run_name": work_dir.name,
            "bucket_seconds": 1.0, "version": 5, "partial": True,
            "series": series, "combined": combined,
            "errors": adapter._errors_summary(recs),
            "err_groups": adapter._err_groups(recs),
            "sla": None, "stop": None, "load": None,
            "summaries": summaries}
    ts_cache_save(ts_cache_path(work_dir), sig, {"resp": resp})
    return resp


def read_request_trace(work_dir: Path, *, level: str | None = None,
                       failed: bool = False, q: str = "",
                       offset: int = 0, limit: int = 50) -> dict:
    """读各档 locust_u*_trace.jsonl → 留痕查询（与 perf read_request_trace 同形状）。

    行已由采集端（locustfile _mask_obj）打码落盘，读取侧只过滤分页：
    level 精确匹配档位标签（u8 / u8#2）；failed 只留 ok=0；q 空白拆词全部
    AND 于 request_id / resp_id / error（子串）。无 trace 文件（旧版本采集端跑的 run）→
    available=False（reason 提示），不算 404——运行中新文件出现后自然可查。
    返回 {available, reason, items, total, levels}。"""

    # 档位按数值序（u4 → u4#2，与执行顺序一致；字符串序会把 u4_2 排在 u4 前面）
    def _file_order(path: Path) -> tuple[int, int]:
        stem = path.name[len("locust_u"):-len("_trace.jsonl")]
        head, _, tail = stem.partition("_")
        try:
            return (int(head), int(tail) if tail else 0)
        except ValueError:
            return (0, 0)

    files = sorted(Path(work_dir).glob("locust_raw/locust_u*_trace.jsonl"),
                   key=_file_order)
    levels: list[str] = []
    rows: list[dict] = []
    for path in files:
        label = "u" + path.name[len("locust_u"):-len("_trace.jsonl")].replace("_", "#")
        levels.append(label)
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            row.setdefault("level", label)
            if level and row.get("level") != level:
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
    return {"available": bool(files),
            "reason": "" if files else "本次运行未采集请求留痕（旧版本采集端）",
            "items": rows[offset:offset + limit], "total": len(rows),
            "levels": levels}

