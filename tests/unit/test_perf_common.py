"""perf_common 低代码阈值规则与 custom_json 兜底透传单测（v2 表单共享实现）。"""

import pytest

from aite.tools.base import ToolRunResult
from aite.tools.perf_common import (
    GUARD_DEFAULTS,
    append_metric_rows,
    attach_threshold_verdict,
    classify_error,
    collapse_stream_chunks,
    eval_metric_rules,
    expand_extra_flags,
    finalize_err_types,
    mask_payload,
    overall_metrics_map,
    resolve_guard,
    resolve_sla,
    sla_verdict,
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

    def test_join_consumes_previous_row(self):
        # 判别性用例（join 错位回归钉）：第 k 行 join 连接第 k 与 k+1 行——
        # [A join=or, B]：A 过 B 挂 → 组合（错读当前行 join 的旧实现按 and 判 False）
        m = {"ttft_p95_ms": 750.0, "error_rate": 0.5}
        verdict, _ = eval_metric_rules(
            [{"metric": "ttft_p95_ms", "op": "<", "value": 800, "join": "or"},
             {"metric": "error_rate", "op": "<", "value": 0.02}], m)
        assert verdict is True
        # 对照：同条件换 and → False
        verdict2, _ = eval_metric_rules(
            [{"metric": "ttft_p95_ms", "op": "<", "value": 800, "join": "and"},
             {"metric": "error_rate", "op": "<", "value": 0.02}], m)
        assert verdict2 is False
        # 三行左结合：A过 or B挂 and C挂 → (True or False) and False = False
        m3 = {"ttft_p95_ms": 750.0, "error_rate": 0.5, "qps": 1.0}
        verdict3, _ = eval_metric_rules(
            [{"metric": "ttft_p95_ms", "op": "<", "value": 800, "join": "or"},
             {"metric": "error_rate", "op": "<", "value": 0.02, "join": "and"},
             {"metric": "qps", "op": ">=", "value": 5}], m3)
        assert verdict3 is False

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
        # join 消费修正后：False and !(0.0<0.02) or qps>=5 → 尾行 or 会兜底，fail 需三行全不满足
        attach_threshold_verdict(out2, RULES, [({"ttft_p95_ms": 900.0, "error_rate": 0.0, "qps": 1.0}, 100)])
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


class TestResolveSla:
    """resolve_sla 列表形状 join 校验/保留（与阈值 validate 同词汇）+ 旧 dict 兼容。"""

    def test_list_form_keeps_join(self):
        rules = resolve_sla({"ramp": {"from": 1, "to": 4, "step": 3,
                                      "sla": [{"metric": "ttft_ms", "op": "<", "value": 3000, "join": "or"},
                                              {"metric": "qps", "op": ">=", "value": 5}]}}, allow=True)
        assert rules == [{"metric": "ttft_ms", "op": "<", "value": 3000.0, "join": "or"},
                         {"metric": "qps", "op": ">=", "value": 5.0}]

    def test_rejects_bad_join(self):
        with pytest.raises(ValueError, match="join"):
            resolve_sla({"ramp": {"from": 1, "to": 2, "step": 1,
                                  "sla": [{"metric": "qps", "op": ">=", "value": 5, "join": "not"}]}},
                        allow=True)

    def test_dict_form_unchanged_and_joinless(self):
        rules = resolve_sla({"ramp": {"from": 1, "to": 2, "step": 1, "sla": {"ttft_ms": 3000}}},
                            allow=True)
        assert rules == [{"metric": "ttft_ms", "op": "<", "value": 3000.0}]


class TestResolveGuard:
    def test_default_on_absent_off_explicit(self):
        """缺省键=默认开启；null/false=显式关闭；true=全默认。"""
        assert resolve_guard({}) == dict(GUARD_DEFAULTS)
        assert resolve_guard({"guard": None}) is None
        assert resolve_guard({"guard": False}) is None
        assert resolve_guard({"guard": True}) == dict(GUARD_DEFAULTS)

    def test_merge_override_and_invalid(self):
        """映射=逐键覆盖；未知键/非法值显式报错（评估前失败优于中途事故）。"""
        merged = resolve_guard({"guard": {"max_error_rate": 0.5}})
        assert merged["max_error_rate"] == 0.5
        assert merged["min_samples"] == GUARD_DEFAULTS["min_samples"]
        with pytest.raises(ValueError, match="未知键"):
            resolve_guard({"guard": {"nope": 1}})
        with pytest.raises(ValueError, match="max_error_rate"):
            resolve_guard({"guard": {"max_error_rate": 1.5}})
        with pytest.raises(ValueError, match="须为"):
            resolve_guard({"guard": "on"})


class TestSlaVerdict:
    """sla_verdict 行间 join 左结合折叠（缺指标跳过；纯 AND 组与历史行为逐位一致）。"""

    def test_default_and_matches_history(self):
        # 全 AND：任一违反即整组违规，报首个违反指标
        rules = [{"metric": "ttft_ms", "op": "<", "value": 3000},
                 {"metric": "qps", "op": ">=", "value": 5}]
        assert sla_verdict({"ttft_ms": 5000.0, "qps": 6.0}, rules) == (False, "ttft_ms")
        assert sla_verdict({"ttft_ms": 5000.0, "qps": 1.0}, rules) == (False, "ttft_ms")
        assert sla_verdict({"ttft_ms": 800.0, "qps": 6.0}, rules) == (True, None)

    def test_or_group_passes_with_one_ok(self):
        # [A or B]：A 挂 B 过 → 组合规（历史隐含 AND 会误熔断）
        rules = [{"metric": "ttft_ms", "op": "<", "value": 3000, "join": "or"},
                 {"metric": "qps", "op": ">=", "value": 5}]
        assert sla_verdict({"ttft_ms": 5000.0, "qps": 6.0}, rules) == (True, None)
        # 全挂 → 违规，报首个违反指标
        assert sla_verdict({"ttft_ms": 5000.0, "qps": 1.0}, rules) == (False, "ttft_ms")

    def test_missing_metrics_skipped(self):
        # 缺指标行跳过（join 归其左右两行）；全缺 → 视为合规（宁缺毋错）
        rules = [{"metric": "ttft_ms", "op": "<", "value": 3000},
                 {"metric": "qps", "op": ">=", "value": 5, "join": "or"}]
        # ttft 缺 → 只评 qps：qps 过 → 合规
        assert sla_verdict({"qps": 6.0}, rules) == (True, None)
        # qps 挂 → 违规（缺省跳过的 ttft 不参与折叠，qps 单行即组）
        assert sla_verdict({"qps": 1.0}, rules) == (False, "qps")
        assert sla_verdict({}, rules) == (True, None)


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


class TestMaskPayload:
    """请求留痕打码（message 内容 ***，结构保留）：键名规则与递归行为。"""

    def test_masks_content_keys_keeps_structure(self):
        payload = {
            "model": "qwen2.5:3b", "stream": True, "max_tokens": 512,
            "messages": [
                {"role": "system", "content": "你是助手"},
                {"role": "user", "content": [{"type": "text", "text": "敏感"}]},
            ],
        }
        masked = mask_payload(payload)
        assert masked["model"] == "qwen2.5:3b" and masked["stream"] is True
        assert masked["max_tokens"] == 512
        assert masked["messages"][0]["role"] == "system"
        assert masked["messages"][0]["content"] == "***"
        # 分块列表按长度替换（保留块数），其余键递归
        assert masked["messages"][1]["content"] == ["***"]

    def test_masks_tool_arguments_and_reasoning(self):
        payload = {"tools": [{"function": {"name": "f", "arguments": "{}"}}],
                   "reasoning_content": "思考过程"}
        masked = mask_payload(payload)
        assert masked["tools"][0]["function"]["name"] == "f"
        assert masked["tools"][0]["function"]["arguments"] == "***"
        assert masked["reasoning_content"] == "***"

    def test_prompt_tokens_not_masked(self):
        # usage 数字键含 prompt 字样但不能误伤（精确键名匹配，非子串）
        masked = mask_payload({"usage": {"prompt_tokens": 20,
                                         "completion_tokens": 40}})
        assert masked["usage"]["prompt_tokens"] == 20
        assert masked["usage"]["completion_tokens"] == 40

    def test_scalars_and_lists_pass_through(self):
        assert mask_payload("plain") == "plain"
        assert mask_payload([1, {"x": 2}]) == [1, {"x": 2}]


class TestCollapseStreamChunks:
    """流式逐 chunk 响应折叠：首块+省略计数+末块（防留痕被 chunk 数撑爆）。"""

    def test_short_list_kept_whole(self):
        chunks = [{"id": "c1"}, {"id": "c2"}]
        assert collapse_stream_chunks(chunks) == chunks

    def test_long_list_collapsed_with_count(self):
        chunks = [{"id": "c1", "choices": [{"delta": {"content": "a"}}]}]
        chunks += [{"id": "c1"}] * 5
        collapsed = collapse_stream_chunks(chunks)
        assert len(collapsed) == 3
        assert collapsed[0]["choices"][0]["delta"]["content"] == "***"
        assert collapsed[1] == {"_collapsed": "4 chunks"}
        assert collapsed[2] == {"id": "c1"}

    def test_empty_list(self):
        assert collapse_stream_chunks([]) == []


class TestClassifyError:
    """无码失败文本归类：正则表按序匹配（中英双份，子进程报错随 locale 走），
    未命中 → None（调用方归 other）。类别键前端原样显示。"""

    def test_categories(self):
        cases = [
            ("Request timed out", "timeout"),
            ("Timeout of 300 seconds exceeded", "timeout"),
            ("asyncio.TimeoutError", "timeout"),
            ("等待连接超时", "timeout"),
            ("Connection refused by peer", "conn_refused"),
            ("[WinError 10061] 由于目标计算机积极拒绝，无法连接。", "conn_refused"),
            ("aiohttp.ClientConnectorError: Cannot connect to host localhost:8300",
             "conn_refused"),
            ("Connection reset by peer", "conn_reset"),
            ("Server disconnected without sending a response", "conn_reset"),
            ("远程主机强迫关闭了一个现有的连接", "conn_reset"),
            ("Remote end closed connection without response", "conn_closed"),
            ("ChunkedEncodingError: Connection broken: IncompleteRead(0 bytes read)",
             "conn_closed"),
            ("ssl.SSLCertVerificationError: certificate verify failed", "ssl"),
            ("[Errno -2] Name or service not known", "dns"),
            ("getaddrinfo failed", "dns"),
            ("SomethingExploded: boom", None),
            ("", None),
        ]
        for text, want in cases:
            assert classify_error(text) == want, text


class TestFinalizeErrTypes:
    """err_types 收口：other = 无码失败总数 − Σ归类（负差不补），键序稳定。"""

    def test_remainder_and_clamp(self):
        assert finalize_err_types({"timeout": 2}, 5) == {"timeout": 2, "other": 3}
        assert finalize_err_types({"timeout": 2}, 2) == {"timeout": 2}
        assert finalize_err_types({}, 4) == {"other": 4}
        assert finalize_err_types({}, 0) == {}
        # 归类数多于库内失败行（日志残留）不补 other，也不翻转已有键
        assert finalize_err_types({"timeout": 5}, 2) == {"timeout": 5}

    def test_zero_count_dropped_and_sorted(self):
        assert finalize_err_types({"b": 1, "a": 0, "c": 2}, 3) == {"b": 1, "c": 2}
