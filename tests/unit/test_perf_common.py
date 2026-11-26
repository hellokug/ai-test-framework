"""perf_common 低代码阈值规则与 custom_json 兜底透传单测（v2 表单共享实现）。"""

import pytest

from aite.tools.base import ToolRunResult
from aite.tools.perf_common import (
    append_metric_rows,
    attach_threshold_verdict,
    eval_metric_rules,
    expand_extra_flags,
    overall_metrics_map,
    validate_metric_rules,
)

RULES = [
    {"metric": "ttft_p95_ms", "op": "<", "value": 800, "join": "and"},
    {"metric": "error_rate", "op": "<", "value": 0.02, "not": True, "join": "or"},
    {"metric": "qps", "op": ">=", "value": 5},
]


class TestValidateMetricRules:
    def test_normalizes(self):
        rules = validate_metric_rules([{"metric": " ttft_p95_ms ", "op": "<", "value": 800}])
        assert rules == [{"metric": "ttft_p95_ms", "op": "<", "value": 800.0}]

    def test_rejects_bad_op_value_metric(self):
        with pytest.raises(ValueError, match="op"):
            validate_metric_rules([{"metric": "x", "op": ">", "value": 1}])
        with pytest.raises(ValueError, match="value"):
            validate_metric_rules([{"metric": "x", "op": "<", "value": "abc"}])
        with pytest.raises(ValueError, match="metric"):
            validate_metric_rules([{"metric": "", "op": "<", "value": 1}])

    def test_rejects_bad_join_and_non_list(self):
        with pytest.raises(ValueError, match="join"):
            validate_metric_rules([{"metric": "x", "op": "<", "value": 1, "join": "not"}])
        with pytest.raises(ValueError, match="非空数组"):
            validate_metric_rules([])
        with pytest.raises(ValueError, match="对象"):
            validate_metric_rules(["x"])


class TestEvalMetricRules:
    def test_and_or_not_left_to_right(self):
        m = {"ttft_p95_ms": 750.0, "error_rate": 0.05, "qps": 6.0}
        verdict, detail = eval_metric_rules(RULES, m)
        # 750<800(True) AND !(0.05<0.02)(True) OR 6>=5(True) → True（左结合）
        assert verdict is True
        assert [d["cond"] for d in detail] == [True, True, True]
        assert detail[1]["not"] is True and detail[1]["observed"] == 0.05

    def test_join_changes_verdict(self):
        m = {"ttft_p95_ms": 750.0, "error_rate": 0.05, "qps": 6.0}
        # 首行 join 忽略 → 去掉首行 join 后：!(0.05<0.02)(True) OR (6>=5)(True)
        verdict, _ = eval_metric_rules(RULES[1:], m)
        assert verdict is True
        # 首条 False AND 第二条 True → False（join 缺省 and）
        verdict2, _ = eval_metric_rules(
            [{"metric": "qps", "op": "<", "value": 5},
             {"metric": "ttft_p95_ms", "op": "<", "value": 8000}], m)
        assert verdict2 is False

    def test_missing_metric_is_unset(self):
        verdict, detail = eval_metric_rules(RULES, {"ttft_p95_ms": 750.0})
        assert verdict is None
        assert detail[-1]["metric"] == "error_rate" and detail[-1]["cond"] is None

    def test_boundary_equality_follows_op(self):
        assert eval_metric_rules([{"metric": "x", "op": "<", "value": 10}], {"x": 10})[0] is False
        assert eval_metric_rules([{"metric": "x", "op": ">=", "value": 10}], {"x": 10})[0] is True

    def test_not_flips_condition(self):
        verdict, _ = eval_metric_rules([{"metric": "x", "op": ">=", "value": 1, "not": True}], {"x": 2})
        assert verdict is False


class TestOverallMetricsMap:
    def test_count_weighted_mean(self):
        om = overall_metrics_map([({"ttft_p95_ms": 100.0, "qps": 2.0}, 10),
                                  ({"ttft_p95_ms": 50.0}, 30)])
        assert om["ttft_p95_ms"] == (100 * 10 + 50 * 30) / 40
        assert om["qps"] == 2.0

    def test_empty_levels(self):
        assert overall_metrics_map([]) == {}


class TestAttachThresholdVerdict:
    def test_pass_fail_unset_and_absent(self):
        out = ToolRunResult()
        attach_threshold_verdict(out, RULES, [({"ttft_p95_ms": 750.0, "error_rate": 0.05, "qps": 6.0}, 100)])
        assert out.perf["threshold_verdict"]["verdict"] == "pass"
        out2 = ToolRunResult()
        attach_threshold_verdict(out2, RULES, [({"ttft_p95_ms": 900.0, "error_rate": 0.0, "qps": 6.0}, 100)])
        assert out2.perf["threshold_verdict"]["verdict"] == "fail"
        out3 = ToolRunResult()
        attach_threshold_verdict(out3, RULES, [({"ttft_p95_ms": 750.0}, 100)])
        assert out3.perf["threshold_verdict"]["verdict"] == "unset"
        out4 = ToolRunResult()
        attach_threshold_verdict(out4, [], [({"qps": 1.0}, 1)])
        assert "threshold_verdict" not in out4.perf   # 未配规则不写判定字段


class TestExpandExtraFlags:
    def test_shapes(self):
        args = expand_extra_flags({"custom_json": {
            "ignore_eos": True, "min_tokens": 8, "logprobs": False,
            "extra_ids": [1, 2], "api": "v1"}})
        assert args == ["--ignore-eos", "--min-tokens", "8",
                        "--extra-ids", "1", "--extra-ids", "2", "--api", "v1"]

    def test_absent_and_empty(self):
        assert expand_extra_flags({}) == []
        assert expand_extra_flags({"custom_json": {}}) == []

    def test_rejects_injection_and_objects(self):
        with pytest.raises(ValueError, match="snake_case"):
            expand_extra_flags({"custom_json": {"--outputs-dir": "/tmp"}})
        with pytest.raises(ValueError, match="snake_case"):
            expand_extra_flags({"custom_json": {"a b": 1}})
        with pytest.raises(ValueError, match="标量"):
            expand_extra_flags({"custom_json": {"nested": {"x": 1}}})
        with pytest.raises(ValueError, match="须为对象"):
            expand_extra_flags({"custom_json": "not-a-dict"})


class TestAppendMetricRowsWithRules:
    def test_rule_rows_use_explicit_op(self):
        rows = []
        append_metric_rows(rows, {}, "perf:c8", {"ttft_p95_ms": 750.0, "qps": 6.0}, 100,
                           rules=[{"metric": "ttft_p95_ms", "op": ">=", "value": 700}])
        by_metric = {r.metric: r for r in rows}
        assert by_metric["ttft_p95_ms"].passed is True       # 显式 op，非方向表
        assert by_metric["ttft_p95_ms"].higher_is_better is True
        assert by_metric["ttft_p95_ms"].threshold == 700.0
        assert by_metric["qps"].passed is None               # 未命中规则 → 普通行仅记录

    def test_range_rules_emit_two_rows(self):
        rows = []
        append_metric_rows(rows, {}, "perf:c8", {"qps": 6.0}, 10,
                           rules=[{"metric": "qps", "op": ">=", "value": 5},
                                  {"metric": "qps", "op": "<", "value": 100}])
        qps_rows = [r for r in rows if r.metric == "qps"]
        assert [r.passed for r in qps_rows] == [True, True]

    def test_dict_form_unchanged(self):
        rows = []
        append_metric_rows(rows, {"ttft_p95_ms": 800}, "perf:c8", {"ttft_p95_ms": 750.0}, 10)
        assert rows[0].passed is True and rows[0].higher_is_better is False


class TestSuccessRate:
    """成功率指标（2026-11-26 展示口径：错误率只算不展示，成功率端到端产出）。

    success_rate 不入 LOWER_IS_BETTER → 越高越好（>=）；规则判定与行发射走
    通用路径，这里只锚方向与规则可用性。"""

    def test_row_direction_higher_is_better(self):
        rows = []
        append_metric_rows(rows, {}, "perf:c8", {"success_rate": 1.0}, 10)
        assert rows[0].higher_is_better is True and rows[0].passed is None

    def test_rule_eval_on_success_rate(self):
        rules = validate_metric_rules([
            {"metric": "success_rate", "op": ">=", "value": 0.99, "join": "and"},
            {"metric": "ttft_p95_ms", "op": "<", "value": 1500},
        ])
        ok, detail = eval_metric_rules(
            rules, {"success_rate": 0.995, "ttft_p95_ms": 920.0})
        assert ok is True and detail[0]["observed"] == pytest.approx(0.995)
        fail, _ = eval_metric_rules(
            rules, {"success_rate": 0.98, "ttft_p95_ms": 920.0})
        assert fail is False
