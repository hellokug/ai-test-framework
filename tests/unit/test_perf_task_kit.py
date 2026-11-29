"""perf 域 kit 引擎能力前置校验单测：create/update 即挡 locust×ramp.sla/probe
（此前只在 run 时适配器 build_config 拒绝——坏 spec 存进去执行才炸）。

拒绝逻辑本体在 perf_common.resolve_sla / resolve_mode_parallel（两适配器
共用，各自单测已覆盖），这里只验前置校验「挡得准 + 错误转 422 语义
（TaskValidationError）+ 放行不误伤」。
"""

import pytest

from aite.core.taskkit import TaskValidationError
from aite.service.perf_tasks import (
    PerfDomainTaskKit,
    _validate_engine_capabilities,
    build_perf_task_kit,
)


def _spec(engine: str, perf: object) -> dict:
    return {"module": "perf", "engine": engine,
            "target": {"model": "m", "base_url": "http://x", "api_key_env": "K"},
            "perf": perf}


class TestValidateEngineCapabilities:
    """前置校验三面：locust 挡 SLA/probe、evalscope-perf 放行、坏形状留给 run。"""

    def test_locust_ramp_sla_rejected(self):
        spec = _spec("locust", {"mode": "ramp", "ramp": {
            "from": 1, "to": 4, "step": 1,
            "sla": [{"metric": "ttft_p95_ms", "op": "<", "value": 800}]}})
        with pytest.raises(TaskValidationError, match="SLA 爬坡自动停止仅 evalscope-perf"):
            _validate_engine_capabilities(spec)

    def test_locust_probe_rejected(self):
        spec = _spec("locust", {"mode": "probe",
                                "probe": {"max_parallel": 8, "sla": {"ttft_p95_ms": 800}}})
        with pytest.raises(TaskValidationError, match="不支持 probe 模式"):
            _validate_engine_capabilities(spec)

    def test_locust_baseline_ok(self):
        _validate_engine_capabilities(_spec(
            "locust", {"mode": "baseline", "baseline": {"parallel": 4}, "duration": 60}))

    def test_evalscope_ramp_sla_ok(self):
        _validate_engine_capabilities(_spec("evalscope-perf", {"mode": "ramp", "ramp": {
            "from": 1, "to": 4, "step": 1,
            "sla": [{"metric": "ttft_p95_ms", "op": "<", "value": 800}]}}))

    def test_non_dict_perf_left_to_run(self):
        # perf 非 dict（坏形状）不在这里报——形状校验真相只在 run 前 parse_tool_suite
        _validate_engine_capabilities(_spec("locust", "bad"))

    def test_plain_valueerror_wrapped_as_422(self):
        # SLA 阈值非法（≤0）等 ValueError 一并转 TaskValidationError（路由映射 422）
        spec = _spec("evalscope-perf", {"mode": "ramp", "ramp": {
            "from": 1, "to": 4, "step": 1, "sla": {"ttft_p95_ms": -1}}})
        with pytest.raises(TaskValidationError):
            _validate_engine_capabilities(spec)


def test_build_perf_task_kit_uses_validating_subclass():
    assert isinstance(build_perf_task_kit(), PerfDomainTaskKit)
