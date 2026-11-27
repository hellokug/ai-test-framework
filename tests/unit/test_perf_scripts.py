"""perf 脚本库 service 校验单测：validate_script_spec 拒绝分支 + 合法快照。

口径 = 与运行时同函数（perf_common.resolve_sla / validate_metric_rules），
本文件钉死保存时拦截行为；REST 层行为在
tests/integration/test_perf_scripts_api.py。
"""

import pytest

from aite.service.perf_scripts import PERF_ENGINES, PERF_MODES, validate_script_spec


def _spec() -> dict:
    return {"module": "perf", "engine": "evalscope-perf",
            "perf": {"mode": "baseline", "parallel": 8, "duration": "60s"},
            "target": {"model": "qwen3"},
            "tools": {"metric_thresholds": [
                {"metric": "ttft_p99_ms", "op": ">=", "value": 0.1}]}}


def test_valid_baseline_and_ramp_sla_passes():
    validate_script_spec(_spec())
    ramp = _spec()
    ramp["perf"] = {"mode": "ramp", "ramp": {"from": 1, "to": 4, "step": 1,
                                             "sla": [{"metric": "ttft_p99_ms",
                                                      "op": "<", "value": 1500}]}}
    validate_script_spec(ramp)


def test_rejects_non_dict_and_bad_module_engine_mode():
    for bad, fragment in [
        ("x", "spec 须为对象"),
        ({"module": "functional"}, 'spec.module 须为 "perf"'),
        ({"module": "perf", "engine": "pytest"}, "spec.engine 须为"),
        ({"module": "perf", "engine": "evalscope-perf"}, "spec.perf 须为对象"),
        ({"module": "perf", "engine": "evalscope-perf", "perf": {"mode": "x"}},
         "perf.mode 须为"),
    ]:
        with pytest.raises(ValueError, match=fragment):
            validate_script_spec(bad)


def test_rejects_sla_on_locust():
    sla = [{"metric": "ttft_p99_ms", "op": "<", "value": 1500}]
    locust = {"module": "perf", "engine": "locust",
              "perf": {"mode": "ramp",
                       "ramp": {"from": 1, "to": 4, "step": 1, "sla": sla}}}
    with pytest.raises(ValueError, match="SLA 爬坡自动停止仅 evalscope-perf"):
        validate_script_spec(locust)


def test_rejects_probe_sla_conflict():
    sla = [{"metric": "ttft_p99_ms", "op": "<", "value": 1500}]
    probe = {"module": "perf", "engine": "evalscope-perf",
             "perf": {"mode": "probe", "ramp": {"sla": sla}}}
    with pytest.raises(ValueError, match="与 mode=probe 互斥"):
        validate_script_spec(probe)


def test_rejects_bad_threshold_rule():
    bad_tools = {"metric_thresholds": [{"metric": "ttft_p99_ms", "op": ">", "value": 1}]}
    with pytest.raises(ValueError, match="op 须为"):
        validate_script_spec({**_spec(), "tools": bad_tools})


def test_engines_and_modes_vocab():
    assert PERF_ENGINES == ("evalscope-perf", "locust")
    assert PERF_MODES == ("baseline", "ramp", "probe", "soak")
