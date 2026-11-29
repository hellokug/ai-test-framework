"""性能压测域任务装配（domain-backends.md）：engine=evalscope-perf/locust，
spec 支持负载/时长/到达模型（jitter/arrival）等压测一等配置。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from aite.core.taskkit import DomainTaskKit, EventSink, TaskValidationError
from aite.events import EventBus
from aite.service.suite_task import SuiteTaskExecutor
from aite.storage.models import PerfTaskRow
from aite.tools.perf_common import resolve_mode_parallel, resolve_sla

# 停止桥等待执行器自行收口的上限（秒）：立即停止要「排空在途请求」——单条
# LLM 长生成可达数分钟，60s 缺省会在排空中途强杀；兜底杀树由适配器监督循环
# 的排空预算（GRACEFUL_DRAIN_BUDGET_S）先行承担，这里是最终兜底。
PERF_STOP_TIMEOUT_S = 3600.0


def _validate_engine_capabilities(spec: dict) -> None:
    """create/update 即挡「引擎×能力」不兼容：ramp.sla / rate.sla（逐档熔断）
    与 probe（SLA 二分）仅 evalscope-perf 支持——此前只靠 run 时适配器
    build_config 拒绝，坏 spec 要到执行才炸（locust+SLA 实踩：任务存几十
    分钟跑完才报错）。只调 run 路径同两函数（perf_common 为两适配器共用，
    校验真相单一不漂移）；其余形状错误仍由 run 前 parse_tool_suite 统一报，
    不在这里复制第二套。"""
    if not isinstance(spec, dict):
        return
    perf = spec.get("perf")
    if not isinstance(perf, dict):
        return                      # 形状错误留给 run 前统一校验
    allow = spec.get("engine") != "locust"
    try:
        resolve_sla(perf, allow=allow)
        resolve_mode_parallel(perf, allow_probe=allow)
    except ValueError as exc:
        raise TaskValidationError(str(exc)) from exc   # RISK: 路由层映射 422，勿改抛裸 ValueError（会变 500）


class PerfDomainTaskKit(DomainTaskKit):
    """perf 域 kit：create/update 前置引擎能力校验（见 _validate_engine_capabilities）。"""

    async def create(self, repo: Any, spec: dict, name: str = "",
                     *, scheduled_at: datetime | None = None) -> dict:
        _validate_engine_capabilities(spec)
        return await super().create(repo, spec, name, scheduled_at=scheduled_at)

    async def update(self, repo: Any, task_id: str, *, name: str | None = None,
                     spec: dict | None = None) -> dict:
        if spec is not None:
            _validate_engine_capabilities(spec)
        return await super().update(repo, task_id, name=name, spec=spec)


def build_perf_task_kit(bus: EventSink | None = None) -> DomainTaskKit:
    kit = PerfDomainTaskKit("perf", PerfTaskRow, SuiteTaskExecutor(), bus or EventBus())
    kit.stop_timeout = PERF_STOP_TIMEOUT_S
    return kit
