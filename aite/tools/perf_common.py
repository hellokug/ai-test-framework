"""perf / locust 两压测适配器的共享解析、常量与产出逻辑（DRY 收口，原则 3）。

load：dataset / prompt / synthetic 三选一；mode：baseline / ramp / soak（probe 为
evalscope-perf 特有，由 allow_probe 控制）；duration：整场总时长与 level_duration
每档秒数二选一（probe+duration → 看门狗语义仅 perf 使用）；梯度：ramp（并发）
与 rate（QPS 开环）统一 {from, to, step} 展开，sla 键随载体（ramp.sla /
rate.sla，[{metric, op, value}] 规则列表，兼容旧 {指标: 阈值} dict）驱动逐档熔断。
两适配器共用同一套错误文案、校验口径、阈值方向（LOWER_IS_BETTER）、指标行
发射（append_metric_rows）与时序落盘（write_timeseries）——任何一处出现第二
份副本即漂移温床（教训：_LOWER_IS_BETTER 双份定义曾致 evalscope 的
tpot_p95/itl_p95 阈值方向误判）。
"""

from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aite.tools.base import ToolMetricRow, ToolRunResult

DEFAULT_TIMEOUT = 3600                 # 整场压测总超时（秒），extra.timeout 可覆盖
DURATION_DRIVEN_NUMBER_CAP = 1_000_000  # 时长驱动安全上限（先到为准，防默认条数提前结束）
MODES = ("baseline", "ramp", "probe", "soak")
# 时延族指标（ttft/latency/tpot/itl）：均值档 + p50/p90/p95/p99/max 五档位。
# 两压测适配器同名产出（locust 逐请求样本现算，evalscope 读分位文件/逐请求 db）。
LATENCY_TIERS = ("p50", "p90", "p95", "p99", "max")
# 阈值方向单一来源：越低越好（<=）；qps/output_tps/avg_* 越高越好（>=）。
# 两压测适配器共用——此前双份定义曾漂移（perf 缺 *_p95_ms 致方向误判）。
LOWER_IS_BETTER = frozenset(
    {"ttft_ms", "latency_avg_ms", "itl_ms", "tpot_ms"}        # 均值档
    | {f"{base}_{tier}_ms" for base in ("ttft", "latency", "tpot", "itl")
       for tier in LATENCY_TIERS}
    | {"error_rate"})
# SLA 爬坡可判指标 = 档级指标行的键全集（_SUMMARY_METRICS + latency_avg + 分位
# 档 + max 档 + error_rate/success_rate）；方向随规则显式 op（旧 {指标: 阈值}
# dict 兼容路径才复用 LOWER_IS_BETTER 推断），前端可选清单副本见 vue-app
# perfMetrics.ts。
LEVEL_SLA_METRICS = frozenset({
    "ttft_ms", "tpot_ms", "itl_ms", "latency_avg_ms", "error_rate",
    "success_rate",
    "qps", "output_tps", "avg_input_tokens", "avg_output_tokens",
    *{f"{base}_{tier}_ms" for base in ("ttft", "latency", "tpot", "itl")
      for tier in LATENCY_TIERS},
})
# 平台数据集输入键约定（与 aite/datasets/local 一致，自包含避免深 import）
INPUT_KEYS = ("input", "question", "instruction", "prompt", "query", "user")


def positive_ints(value) -> bool:
    return (isinstance(value, list) and bool(value)
            and all(isinstance(v, int) and not isinstance(v, bool) and v >= 1
                    for v in value))


# 梯度载体的合法键：展开三键 + sla（SLA 熔断判据随载体走，与 probe.sla 同构）
GRADIENT_KEYS = frozenset({"from", "to", "step", "sla"})


def expand_gradient(spec: dict, *, name: str, integer: bool) -> tuple[list, dict]:
    """{from, to, step[, sla]} → (梯度值列表, sla 载体剥离)。

    并发 ramp（integer=True，整数档）与 QPS 开环 rate（integer=False，浮点档）
    共用同一展开与校验；to 必含且必含在梯度里（爬坡终点即最大值）。
    用户不再手写档位数组——给最小/最大/跨度三值自动展开（owner 2026-11-15
    指正：手写 "1,2,3,4,5,5,6,7,8" 既是输入负担也是错值温床）。
    """
    if not isinstance(spec, dict):
        raise ValueError(f"perf.{name} 梯度须为 {{from, to, step}} 对象")
    unknown = set(spec) - GRADIENT_KEYS
    if unknown:
        raise ValueError(f"perf.{name} 未知键 {sorted(unknown)}"
                         f"（可用: {sorted(GRADIENT_KEYS)}）")
    try:
        start, stop, step = (int(spec["from"]) if integer else float(spec["from"]),
                             int(spec["to"]) if integer else float(spec["to"]),
                             int(spec["step"]) if integer else float(spec["step"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"perf.{name} 需要 from / to / step "
                         f"{'整数' if integer else '数值'}") from exc
    if start < 1 or stop < start or step <= 0:
        raise ValueError(f"perf.{name} 需要 from ≥1、to ≥ from 且 step > 0")
    n = int((stop - start) / step + 1e-9)
    levels = [round(start + i * step, 6) if not integer else start + i * step
              for i in range(n + 1)]
    if levels[-1] != stop:
        levels.append(stop)
    raw_sla = spec.get("sla")
    sla = (dict(raw_sla) if isinstance(raw_sla, dict)
           else list(raw_sla) if isinstance(raw_sla, list) else {})
    return levels, sla


def expand_ramp(ramp: dict) -> list[int]:
    """from/to/step → 并发梯度（to 必含：爬坡终点即最大并发）。"""
    levels, _sla = expand_gradient(ramp, name="ramp", integer=True)
    return levels


def _positive_finite(value) -> bool:
    """SLA 阈值合法：有限正数（bool 排除；NaN/±Inf 比较为 False 一并拒绝）。"""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 < value < float("inf"))


def resolve_sla(cfg: dict, *, allow: bool) -> list[dict]:
    """爬坡 SLA（ramp.sla / rate.sla）→ 归一化判据规则列表（空 = 未配）。

    新形状 [{metric, op, value, join?}]（低代码行，与 tools.metric_thresholds
    同构：op ∈ RULE_OPS，join = 本行与下一行的连接符（缺省 and），行间
    and/or 左结合——组合规才继续升档）；兼容旧 {指标: 阈值}
    dict（方向按 LOWER_IS_BETTER 推断：≤ 阈值合规，其余 ≥）。配置后压测逐档
    收口判定、首次违反即停（不再升档）并报告最大合规档。
    allow=False（无逐档熔断能力的引擎）配了即报错——错误显式化，不静默忽略。
    """
    raw: Any = None
    for key in ("ramp", "rate"):
        carrier = cfg.get(key)
        if isinstance(carrier, dict) and carrier.get("sla") is not None:
            if raw is not None:
                raise ValueError("perf.ramp.sla 与 perf.rate.sla 只能配一处"
                                 "（两载体互斥，正常不会同时出现）")
            raw = carrier["sla"]
    if not raw:
        return []
    if not allow:
        raise ValueError("SLA 爬坡自动停止仅 evalscope-perf 引擎支持"
                         "（需逐档起压、档间收口判定）；locust 如需摸高请分档"
                         "建多次任务，或移除 sla 配置")
    if isinstance(raw, dict):   # 旧 {指标: 阈值} → 方向表推断转规则列表
        unknown = set(raw) - LEVEL_SLA_METRICS
        if unknown:
            raise ValueError(f"SLA 未知指标 {sorted(unknown)}"
                             f"（可用: {sorted(LEVEL_SLA_METRICS)}）")
        for v in raw.values():
            if not _positive_finite(v):
                raise ValueError("SLA 阈值须为正数（指标上限/下限）")
        return [{"metric": k, "op": "<" if k in LOWER_IS_BETTER else ">=",
                 "value": float(v)} for k, v in raw.items()]
    if not isinstance(raw, list) or not raw:
        raise ValueError("perf.sla 须为 [{metric, op, value}] 非空数组"
                         "（或兼容旧 {指标: 阈值} 对象）")
    rules: list[dict] = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"SLA 规则第 {i} 条须为对象")
        metric = str(item.get("metric") or "").strip()
        if not metric:
            raise ValueError(f"SLA 规则第 {i} 条缺 metric（指标名）")
        if metric not in LEVEL_SLA_METRICS:
            raise ValueError(f"SLA 规则第 {i} 条未知指标 {metric!r}"
                             f"（可用: {sorted(LEVEL_SLA_METRICS)}）")
        op = item.get("op")
        if op not in RULE_OPS:
            raise ValueError(f"SLA 规则第 {i} 条（{metric}）op 须为 "
                             f"{' / '.join(RULE_OPS)}，得到 {op!r}")
        if not _positive_finite(item.get("value")):
            raise ValueError(f"SLA 规则第 {i} 条（{metric}）value 须为正数")
        rule: dict = {"metric": metric, "op": op, "value": float(item["value"])}
        join = item.get("join")
        if join is not None:
            if join not in RULE_JOINS:
                raise ValueError(f"SLA 规则第 {i} 条（{metric}）join 须为 "
                                 f"{' / '.join(RULE_JOINS)}，得到 {join!r}")
            rule["join"] = join
        rules.append(rule)
    return rules


GUARD_DEFAULTS = {
    "max_error_rate": 0.2,     # 失败率 ≥ 20% 命中一次熔断检查
    "min_samples": 30,         # 样本数不足不评估（避开起步抖动）
    "warmup_s": 180.0,         # 起压热身期不评估（秒）
    "check_interval_s": 30.0,  # 熔断检查间隔（秒）
    "trips_required": 2,       # 连续命中次数（单次抖动不熔断）
}
"""错误率熔断默认值（2026-11-29 长稳把后端压挂事故的防复发项）。

语义：起压 warmup_s 后每 check_interval_s 对运行中库做一次快照读数，
累计失败率 ≥ max_error_rate 且样本 ≥ min_samples 记一次命中；连续
trips_required 次命中 → 协停排空在途（排空超预算升级杀树）。
"""


def resolve_guard(cfg: dict) -> dict | None:
    """perf.guard → 校验并回填默认值（缺省键=默认开启；null/false=显式关闭）。

    防「对濒死目标满载锤到预算尽头」（2026-11-29 长稳压挂事故防复发项）。
    渐进式延迟退化类判据不在此列——阈值语义待定，当前由整场预算截断收集
    + 事后阈值判定覆盖。
    """
    raw = cfg.get("guard")
    if raw is None:
        return None if "guard" in cfg else dict(GUARD_DEFAULTS)
    if raw is False:
        return None
    guard = {} if raw is True else None
    if isinstance(raw, dict):
        guard = dict(raw)
    if guard is None:
        raise ValueError("perf.guard 须为映射 / true / null（false=显式关闭）")
    unknown = set(guard) - set(GUARD_DEFAULTS)
    if unknown:
        raise ValueError(f"perf.guard 未知键 {sorted(unknown)}"
                         f"（可用: {sorted(GUARD_DEFAULTS)}）")
    merged = {**GUARD_DEFAULTS, **guard}
    rate = merged["max_error_rate"]
    if not isinstance(rate, (int, float)) or isinstance(rate, bool) \
            or not 0 < rate < 1:
        raise ValueError("perf.guard.max_error_rate 须为 0~1 之间的数字")
    for key in ("min_samples", "trips_required"):
        v = merged[key]
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            raise ValueError(f"perf.guard.{key} 须为 ≥1 的整数")
    for key in ("warmup_s", "check_interval_s"):
        v = merged[key]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
            raise ValueError(f"perf.guard.{key} 须为 ≥0 的数字（秒）")
    if merged["check_interval_s"] == 0:
        raise ValueError("perf.guard.check_interval_s 须 >0（秒）")
    return merged


def sla_verdict(metrics: dict, rules: list[dict]) -> tuple[bool, str | None]:
    """档级指标 × SLA 规则组 → (规则组是否合规, 首个违反指标)。

    逐条 cond = observed OP value（等于边界按 op 精确区分 ≥ 与 <，与
    tools.metric_thresholds 同语义）；该指标本档未产出（None）不判定——
    宁缺毋错，不让缺数据误触发熔断。行间 join（缺省 and）左结合折叠：
    第 k 行 join 连接第 k 与 k+1 行，缺指标行跳过后连接符仍归其左右两行；
    纯 AND 组与历史隐含 AND 行为逐位一致。
    """
    violated: str | None = None
    result: bool | None = None
    prev_idx = -1   # 上一「已评估」行下标（缺指标行跳过，join 读它的）
    for idx, rule in enumerate(rules):
        value = metrics.get(rule["metric"])
        if value is None:
            continue
        cond = (float(value) >= rule["value"] if rule["op"] == ">="
                else float(value) < rule["value"])
        if result is None:
            result = cond
        else:
            # RISK: join 读上一已评估行（prev_idx），非当前行——与阈值 eval 同约定
            result = ((result and cond)
                      if rules[prev_idx].get("join", "and") == "and"
                      else (result or cond))
        if not cond and violated is None:
            violated = rule["metric"]   # 首个违反行（仅整组违规时返回）
        prev_idx = idx
    # result None = 无可评估指标（宁缺毋错，视为合规）；False 必有违反行（折叠不变量）
    return (result is None or result), (violated if result is False else None)


def resolve_load(cfg: dict) -> tuple[str, str, dict | None]:
    """负载 dataset / prompt / synthetic 三选一 → (dataset, prompt, synthetic)。

    synthetic 归一化为 {count, prompt_length}（int 已校验）。
    """
    dataset = str(cfg.get("dataset") or "").strip()
    prompt = str(cfg.get("prompt") or "").strip()
    synthetic = cfg.get("synthetic")
    chosen = [k for k, v in (("dataset", dataset), ("prompt", prompt),
                             ("synthetic", synthetic)) if v]
    if len(chosen) > 1:
        raise ValueError("perf.dataset / perf.prompt / perf.synthetic 三选一")
    if not chosen:
        raise ValueError("perf.dataset（数据集文件）/ perf.prompt（固定提示词）"
                         " / perf.synthetic（合成负载）三选一")
    if synthetic:
        if (not isinstance(synthetic, dict)
                or not isinstance(synthetic.get("count"), int)
                or isinstance(synthetic.get("count"), bool) or synthetic["count"] < 1
                or not isinstance(synthetic.get("prompt_length"), int)
                or isinstance(synthetic.get("prompt_length"), bool)
                or synthetic["prompt_length"] < 1):
            raise ValueError("perf.synthetic 须为 {count: ≥1, prompt_length: ≥1}"
                             "（条数 / 每条目标字符数）")
        synthetic = {"count": synthetic["count"],
                     "prompt_length": synthetic["prompt_length"]}
    return dataset, prompt, synthetic


def dataset_output_tokens(dataset: str | Path) -> int | None:
    """平台数据集 meta（同名 .stats.json）声明的期望输出长度；缺失/非法 → None。

    供 perf 适配器做 max_tokens 兜底：数据集生成时 output_tokens 写 meta，
    任务未显式配 max_tokens 时按其定长施压（输出长度对齐场景设计）。
    """
    meta = Path(dataset).with_suffix(".stats.json")
    if not meta.is_file():
        return None
    try:
        value = json.loads(meta.read_text(encoding="utf-8")).get("output_tokens")
    except (OSError, ValueError):
        return None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


def resolve_mode_parallel(cfg: dict, *, allow_probe: bool) -> tuple[str | None, list[int], dict]:
    """mode 分派 → (mode, parallel, probe_cfg)。

    baseline/ramp/soak/直配(v1) 公共解析；probe 仅 perf 支持（allow_probe=False
    时配置即报错）。probe_cfg 为 probe 段原 dict，供 perf 拼装 SLA 参数。
    mode 缺失但配了唯一模式段 → 按段推断（旧规格兼容）；歧义显式报错。
    """
    mode = cfg.get("mode")
    if mode is not None and mode not in MODES:
        raise ValueError(f"perf.mode 须 ∈ {sorted(MODES)}")
    if mode is None:
        # 旧规格兼容推断：表单曾漏写 perf.mode（mode 分派不识别段配置 → 全场
        # 静默按并发 1 空跑，test1~test4 实踩）；配了模式段时按唯一段推断；
        # 多段/段与 parallel 直配并存 = 解析歧义，显式报错不猜。
        sections = [name for name in MODES if isinstance(cfg.get(name), dict)]
        if len(sections) > 1 or (sections and cfg.get("parallel")):
            raise ValueError("perf.mode 缺失但配了多个模式段（或段与 parallel 直配"
                             "并存）——解析歧义，spec 须显式写 perf.mode")
        if sections:
            mode = sections[0]   # RISK: 旧规格行为变更——缺 mode 的存量 spec 由「静默 c1」改为按段执行；歧义改为显式报错
    if mode == "probe" and not allow_probe:
        raise ValueError("该引擎不支持 probe 模式（SLA 二分搜索是 evalscope perf"
                         " 专有）——如需摸高请用 engine: evalscope-perf")
    parallel: list[int] | None = None
    probe_cfg: dict = {}
    if mode in ("baseline", "soak"):
        b = cfg.get(mode) or {}
        if not isinstance(b.get("parallel"), int) or isinstance(b.get("parallel"), bool):
            raise ValueError(f"perf.{mode} 需要 parallel（整数）")
        parallel = [b["parallel"]]
    elif mode == "ramp":
        parallel = expand_ramp(cfg.get("ramp") or {})
    elif mode == "probe":
        probe_cfg = cfg.get("probe") or {}
        start = probe_cfg.get("from", 1)
        if not isinstance(start, int) or isinstance(start, bool) or start < 1:
            raise ValueError("perf.probe.from 须为 ≥1 整数（搜索起点）")
        parallel = [start]
    elif mode is None:
        parallel = cfg.get("parallel") or [1]   # v1 兼容：直配梯度
    if mode is not None and cfg.get("parallel"):
        raise ValueError(f"perf.mode={mode} 模式下不要直接配 perf.parallel")
    if not positive_ints(parallel):
        raise ValueError("perf.parallel 须为 ≥1 的整数数组")
    return mode, parallel, probe_cfg


@dataclass
class DurationPlan:
    """时长双键解析结果。per_level 直传 --duration；watchdog 为整场预算（probe）。"""

    per_level: float | None = None
    watchdog: float | None = None

    @property
    def duration_driven(self) -> bool:
        return self.per_level is not None or self.watchdog is not None


def resolve_durations(cfg: dict, *, mode: str | None, n_levels: int,
                      require: bool = False) -> DurationPlan:
    """duration（整场总时长）/ level_duration（每档秒数）二选一。

    单档直传；多档均分（近似预算）；probe 轮数不可预知 → 看门狗（total）。
    require=True（locust：无请求数上限语义）时长必配。
    """
    total = cfg.get("duration")
    per = cfg.get("level_duration")
    if total is not None and per is not None:
        raise ValueError("perf.duration 与 perf.level_duration 二选一"
                         "（整场总时长 / 每档秒数）")
    if total is not None:
        total = float(total)
        if total <= 0:
            raise ValueError("perf.duration 须为正数（秒）")
    if per is not None:
        per = float(per)
        if per <= 0:
            raise ValueError("perf.level_duration 须为正数（秒）")
    if require and total is None and per is None:
        raise ValueError("该引擎需要时长驱动：配 perf.duration（整场总时长）或"
                         " perf.level_duration（每档秒数）——无请求数上限语义")
    plan = DurationPlan()
    if mode == "probe" and total is not None:
        plan.watchdog = total          # 轮数不可预知，无法均分 → 看门狗
    elif per is not None:
        plan.per_level = per
    elif total is not None:
        plan.per_level = total if n_levels == 1 else total / n_levels
    return plan


def export_prompts(dataset: str, dest: Path) -> int:
    """平台数据集文件（jsonl/csv）→ 逐行 prompt 文件（evalscope custom 数据集）。

    返回导出条数。行数 = 压测条数；输入键取 input/question/instruction/
    prompt/query/user 首个命中（与平台 local 数据集约定一致）。
    """
    src = Path(dataset)
    if not src.is_file():
        raise ValueError(f"perf.dataset 文件不存在: {src}")
    records: list[dict] = []
    with open(src, encoding="utf-8") as fh:
        if src.suffix.lower() == ".csv":
            records = [dict(row) for row in csv.DictReader(fh)]
        else:
            for lineno, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError as exc:
                    raise ValueError(f"{src.name}:{lineno}: 行不是合法 JSON: {exc}") from exc
                if not isinstance(rec, dict):
                    raise ValueError(f"{src.name}:{lineno}: 行须为 JSON 对象")
                records.append(rec)
    prompts: list[str] = []
    for i, rec in enumerate(records, 1):
        for key in INPUT_KEYS:
            value = rec.get(key)
            if isinstance(value, str) and value.strip():
                prompts.append(value.strip())
                break
        else:
            raise ValueError(f"{src.name}: 第 {i} 条记录无输入字段（{list(INPUT_KEYS)}）")
    if not prompts:
        raise ValueError(f"{src.name}: 没有可用的 prompt")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(prompts) + "\n", encoding="utf-8")
    return len(prompts)


_SYNTHETIC_SKELETON = (
    "请围绕以下主题撰写一段说明文字，要求内容连贯、信息量充足：{filler}。"
    "主题编号 {i}，请从多个角度展开论述，保持输出长度稳定。"
)


def generate_synthetic_prompts(count: int, prompt_length: int) -> list[str]:
    """确定性合成负载：固定句式骨架 + 填充文本到目标字符数（每次生成完全一致）。

    「框架自动生成固定输入输出」——无数据集时压测可复现（输入一致则输出分布
    一致，TTFT/吞吐曲线可比）。填充用循环数字串避免真实语义导致的缓存命中。
    """
    if count < 1 or prompt_length < 1:
        raise ValueError("perf.synthetic 的 count / prompt_length 须为 ≥1 整数")
    prompts = []
    for i in range(1, count + 1):
        filler_cycle = "0123456789"
        filler = (filler_cycle * (prompt_length // len(filler_cycle) + 1))[:prompt_length]
        prompts.append(_SYNTHETIC_SKELETON.format(i=i, filler=filler)[: prompt_length + 60])
    return prompts


def append_metric_rows(rows: list[ToolMetricRow], thresholds: dict,
                       label: str, metrics: dict, total: int,
                       rules: list[dict] | None = None) -> None:
    """档级指标 → ToolMetricRow 追加（两压测适配器共享的发射逻辑）。

    value 为 None 跳过（宁缺毋错）；thresholds 未配的指标 passed=None（仅
    记录不判定）；方向按 LOWER_IS_BETTER（<=），其余 >=。

    rules（低代码阈值规则，tools.metric_thresholds 列表形状）配置时：命中
    规则的指标按显式 op（>= / <）判定并发规则行（一条规则一行，同指标多条
    规则即区间判定各发一行），未命中的指标照旧发普通行——值记录覆盖不变。
    """
    rule_map: dict[str, list[dict]] = {}
    if rules:
        for rule in rules:
            rule_map.setdefault(rule["metric"], []).append(rule)
    for name, value in metrics.items():
        if value is None:
            continue
        hit = rule_map.get(name)
        if hit is None:
            thr = thresholds.get(name)
            higher = name not in LOWER_IS_BETTER
            rows.append(ToolMetricRow(
                dataset=label, metric=name, value=float(value), count=total,
                threshold=thr, higher_is_better=higher,
                passed=((float(value) >= thr) if higher
                        else (float(value) <= thr)) if thr is not None else None,
            ))
            continue
        for rule in hit:   # 显式 op 判定（等于边界按 op 精确区分 >= 与 <）
            observed = float(value)
            cond = (observed >= rule["value"] if rule["op"] == ">="
                    else observed < rule["value"])
            rows.append(ToolMetricRow(
                dataset=label, metric=name, value=observed, count=total,
                threshold=rule["value"], passed=cond,
                higher_is_better=(rule["op"] == ">="),
            ))


# ---- 低代码阈值规则 + custom_json 兜底透传（v2 表单，两适配器共用）----

RULE_OPS = (">=", "<")
RULE_JOINS = ("and", "or")
_EXTRA_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def validate_metric_rules(raw: Any) -> list[dict]:
    """tools.metric_thresholds 列表形状 → 归一化规则列表（创建/运行前校验）。

    每条 {metric, op, value, not?, join?}：op ∈ {">=", "<"}；not（表单的 !）
    逐条取反；join 是本行与下一行的连接符（"and" / "or"，末行的 join 无下一行不消费）。
    """
    if not isinstance(raw, list) or not raw:
        raise ValueError("阈值规则须为非空数组（低代码行编译产物）")
    rules: list[dict] = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"阈值规则第 {i} 条须为对象")
        metric = str(item.get("metric") or "").strip()
        if not metric:
            raise ValueError(f"阈值规则第 {i} 条缺 metric（指标名）")
        op = item.get("op")
        if op not in RULE_OPS:
            raise ValueError(f"阈值规则第 {i} 条（{metric}）op 须为 "
                             f"{' / '.join(RULE_OPS)}，得到 {op!r}")
        value = item.get("value")
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or value != value or value in (float("inf"), float("-inf"))):
            raise ValueError(f"阈值规则第 {i} 条（{metric}）value 须为有限数字")
        rule: dict = {"metric": metric, "op": op, "value": float(value)}
        if item.get("not"):
            rule["not"] = True
        join = item.get("join")
        if join is not None:
            if join not in RULE_JOINS:
                raise ValueError(f"阈值规则第 {i} 条（{metric}）join 须为 "
                                 f"{' / '.join(RULE_JOINS)}，得到 {join!r}")
            rule["join"] = join
        rules.append(rule)
    return rules


def eval_metric_rules(rules: list[dict],
                      metrics: dict) -> tuple[bool | None, list[dict]]:
    """阈值规则组 × 指标图 → (整组结论, 逐条观测明细)。

    逐条 cond = observed OP value（等于边界按 op 精确区分）；not 取反该条；
    and/or 从左到右结合（低代码行语义，不引入括号/优先级）；任一指标缺失
    （None）→ 整组记 None（宁缺毋错——缺数据不误判，详情页显示「未判定」）。
    明细 [{metric, op, value, observed, cond, not}] 供详情页逐条展示。
    """
    detail: list[dict] = []
    result: bool | None = None
    for i, rule in enumerate(rules, 1):
        observed = metrics.get(rule["metric"])
        cond: bool | None = None
        if observed is not None:
            cond = (float(observed) >= rule["value"] if rule["op"] == ">="
                    else float(observed) < rule["value"])
            if rule.get("not"):
                cond = not cond
        if cond is None:   # 缺指标：整组不判定，明细保留该条（observed=None）供展示
            detail.append({"metric": rule["metric"], "op": rule["op"],
                           "value": rule["value"], "observed": None,
                           "cond": None, "not": bool(rule.get("not"))})
            return None, detail
        # RISK: join 消费读上一行（i≥2 时 rules[i-2]）——第 k 行 join 是第 k 与
        # k+1 行的连接符，与前端编译（非末行写 join）和详情页分隔文案同约定
        # （曾错读成当前行自身 join：两行组 [A join=or, B] 显示 OR 实判 AND）
        result = cond if result is None else (
            (result and cond) if rules[i - 2].get("join", "and") == "and"
            else (result or cond))
        detail.append({"metric": rule["metric"], "op": rule["op"],
                       "value": rule["value"], "observed": observed,
                       "cond": cond, "not": bool(rule.get("not"))})
    return result, detail


def overall_metrics_map(level_metrics: list[tuple[dict, int]]) -> dict:
    """各档 (指标图, 条数) → count 加权平均的 overall 指标图（规则判定输入）。"""
    total = sum(c for _m, c in level_metrics)
    if not total:
        return {}
    keys: set[str] = set()
    for m, _c in level_metrics:
        keys.update(k for k, v in m.items() if v is not None)
    return {k: round(sum(m[k] * c for m, c in level_metrics
                         if m.get(k) is not None)
                     / sum(c for m, c in level_metrics
                           if m.get(k) is not None), 4)
            for k in keys}


def attach_threshold_verdict(out: ToolRunResult, rules: list[dict],
                             level_metrics: list[tuple[dict, int]]) -> None:
    """overall 指标图上判定低代码阈值规则组，结论落 out.perf["threshold_verdict"]。

    经 persist_tool_result 随 result.perf 持久化（详情页整组结论卡数据源）。
    rules 未配不写字段（= 仅记录无判定的现状口径）；配置了但指标缺失 →
    verdict="unset"（宁缺毋错）。逐档指标行仍由 append_metric_rows(rules=…)
    按显式 op 发射，这里是整组 and/or/! 的最终结论。
    """
    if not rules:
        return
    verdict, detail = eval_metric_rules(rules, overall_metrics_map(level_metrics))
    out.perf["threshold_verdict"] = {
        "verdict": "unset" if verdict is None else ("pass" if verdict else "fail"),
        "rules": detail,
    }


def expand_extra_flags(cfg: dict) -> list[str]:
    """perf.custom_json 兜底透传 → evalscope perf CLI 旗标（仅 evalscope-perf）。

    键 snake_case → --kebab-case；值规则：bool true = 裸旗标（false = 略过）、
    list = 逐项重复旗标、标量 = 单值；dict/嵌套值不可命令行表达 → 显式报错。
    键正则白名单（^[a-z][a-z0-9_]*$）拒绝 CLI 注入（如 "--outputs-dir" /
    含空格键）。展开结果追加在显式映射旗标之后——同键 argparse 后值生效，
    custom_json 即兜底覆盖语义（表单 tooltip 同口径）。
    """
    extra = cfg.get("custom_json")
    if extra is None:
        return []
    if not isinstance(extra, dict):
        raise ValueError("perf.custom_json 须为对象（键 → evalscope perf "
                         "CLI 参数的兜底透传）")
    args: list[str] = []
    for key, value in extra.items():
        if not isinstance(key, str) or not _EXTRA_KEY_RE.match(key):
            raise ValueError(f"perf.custom_json 键 {key!r} 不合法"
                             "（须 snake_case 标识符，如 ignore_eos）")
        flag = "--" + key.replace("_", "-")
        if isinstance(value, bool):
            if value:
                args.append(flag)
        elif isinstance(value, (int, float, str)):
            args += [flag, str(value)]
        elif isinstance(value, list) and all(
                isinstance(v, (int, float, str)) and not isinstance(v, bool)
                for v in value) and value:
            args += [x for v in value for x in (flag, str(v))]
        else:
            raise ValueError(f"perf.custom_json.{key} 值须为标量或标量数组"
                             "（命令行无法表达对象/空数组）")
    return args


def write_timeseries(out: Any, work_dir: Path, timeseries: dict) -> None:
    """秒级时序落盘（out.report_files 登记；series 为空不写，防空文件误导大屏）。"""
    if timeseries.get("series"):
        ts_path = work_dir / "timeseries.json"
        ts_path.write_text(json.dumps(timeseries, ensure_ascii=False),
                           encoding="utf-8")
        out.report_files["timeseries.json"] = str(ts_path)


# ---------------- 请求留痕：打码与流式折叠（perf/locust 统一口径）----------------

# message 内容打码替换符：命中键的值整体替换，结构（role/model/usage 等）原样
# 保留。键名集合与 locustfile 模板内 _mask_obj 副本同步（生成代码无法 import
# 本模块；两处漂移会让两引擎留痕打码口径不一致——改任一侧搜另一侧）。
TRACE_MASK = "***"
_MASK_KEYS = frozenset({"content", "text", "prompt", "arguments",
                        "reasoning", "reasoning_content"})


def mask_payload(obj: Any) -> Any:
    """递归打码留痕 JSON：键名命中 _MASK_KEYS 的值 → "***"（list 值按长度整体
    替换，保留分块数），其余键递归——role/model/finish_reason/usage 等结构
    字段原样保留（用户口径：message 用 *** 代替，但结构要在）。"""
    if isinstance(obj, dict):
        out: dict = {}
        for key, value in obj.items():
            if str(key) in _MASK_KEYS:
                out[key] = ([TRACE_MASK] * len(value)
                            if isinstance(value, list) else TRACE_MASK)
            else:
                out[key] = mask_payload(value)
        return out
    if isinstance(obj, list):
        return [mask_payload(item) for item in obj]
    return obj


def collapse_stream_chunks(chunks: list) -> list:
    """流式逐 chunk 响应折叠：首块 + 省略计数 + 末块（各块打码）。

    长回复数百 chunk/请求，不折叠会把 request_trace.jsonl 撑爆（512 token ≈
    512 chunk）；首末块保留结构样本（首块含 id/role，末块含 finish_reason）。"""
    if len(chunks) <= 2:
        return [mask_payload(c) for c in chunks]
    return [mask_payload(chunks[0]),
            {"_collapsed": f"{len(chunks) - 2} chunks"},
            mask_payload(chunks[-1])]


# ---------------- 无码失败归类（resp_codes "0" 桶的文本级错误分布）----------------

# 正则按序匹配（小写化后搜索），顺序 = 特异性降序：timeout 的 "Connection ...
# timed out" 不含 refused/reset 词不冲突，但 refused/reset 必须在 closed 之前
# （"connection refused" 也含 "connection" 前缀）。中英双份：子进程报错文本随
# 系统 locale 走（中文 Windows OS 错误是中文）。类别键两引擎共用、前端直显。
_ERR_TYPE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("timeout", r"timed\s*out|timeout|超时"),
    ("conn_refused", r"connection\s+refused|connectionrefusederror"
                     r"|clientconnectorerror|积极拒绝"),
    ("conn_reset", r"connection\s+reset|reset\s+by\s+peer|connection\s+aborted"
                   r"|server\s*disconnected|强迫关闭|连接重置"),
    ("conn_closed", r"remotedisconnected|remote\s+end\s+closed|connection\s+closed"
                    r"|incompleter|eoferror|连接被关闭"),
    ("ssl", r"sslerror|certificate\s+(?:verify|fail)|证书"),
    ("dns", r"getaddrinfo|name\s+or\s+service\s+not\s+known|nodename"
            r"|no\s+such\s+host"),
)


def classify_error(text: str) -> str | None:
    """失败文本 → 归类键（timeout/conn_refused/...），未命中 → None（调用方归
    other）。perf 侧解析 logs/perf.log 的异常 traceback、locust 侧解析逐请求
    error 文本，两引擎同一口径；类别键前端原样显示（0 · timeout × 2）。"""
    if not text:
        return None
    low = text.lower()
    for name, pattern in _ERR_TYPE_PATTERNS:
        if re.search(pattern, low):
            return name
    return None


def finalize_err_types(cats: dict[str, int], zero_total: int) -> dict[str, int]:
    """归类计数 → err_types（排序稳定 + other 余数）：other = 无码失败总数
    （resp_codes "0" 桶计数）− Σ归类，覆盖 HTTP 码未落库（evalscope 1.12.0
    不写码列）与未识别文本两类；差值为负（日志行多于库内失败行）不补 other。
    空表原样返回 {}，调用方按真值判断是否落键。"""
    out = {k: v for k, v in sorted(cats.items()) if v}
    rest = zero_total - sum(out.values())
    if rest > 0:
        out["other"] = rest
    return out


def ts_cache_path(work_dir: Path) -> Path:
    """运行中部分时序缓存侧车路径（perf/locust 两适配器共用）。"""
    return Path(work_dir) / "timeseries_partial_cache.json"


def ts_cache_load(path: Path, sig: dict) -> dict | None:
    """读部分时序缓存并校验版本/签名；缺失/损坏/签名不符 → None（调用方
    全量重算）。签名 = 数据源文件 mtime_ns+size 快照：引擎无新提交 → 签名
    不变 → 调用方直接复用缓存响应，免重复快照拷贝与全量重算。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("v") != 2 or data.get("sig") != sig:
        return None
    return data


def ts_cache_save(path: Path, sig: dict, payload: dict) -> bool:
    """原子写缓存（temp + os.replace，防轮询读到半截缓存）；失败仅返回
    False 不影响主结果（缓存是纯加速层，宁缺毋错）。"""
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"v": 2, "sig": sig, **payload},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        return False
