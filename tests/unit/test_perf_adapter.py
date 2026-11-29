"""evalscope-perf 适配器单测（build_config / collect fixture 解析 / 离线端到端）。"""

import json
import shutil
import sqlite3
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from aite.tools.base import ToolRunControl, ToolRunRequest
from aite.tools.locust_adapter import LocustAdapter
from aite.tools.perf_adapter import (
    PerfAdapter,
    _db_level_stats,
    _group_summaries,
    _open_db_readable,
    _sla_params_json,
    rebuild_timeseries,
)
from aite.tools.perf_common import (
    DURATION_DRIVEN_NUMBER_CAP,
    expand_gradient,
    expand_ramp,
    export_prompts,
    sla_verdict,
)


class _FakeProc:
    """监督循环的子进程替身：poll 序列驱动（耗尽后恒返回 rc 并同步 returncode）。"""

    def __init__(self, polls, rc=0) -> None:
        self._polls = list(polls)
        self._rc = rc
        self.returncode = None

    def poll(self):
        value = self._polls.pop(0) if self._polls else self._rc
        if value is not None:
            self.returncode = value
        return value


def make_request(**kw):
    base = dict(
        run_name="perf",
        target={"type": "openai_compatible", "base_url": "http://localhost:11434/v1",
                "model": "qwen2.5:3b"},
        datasets=[],
        work_dir=Path("./outputs"),
        perf={"prompt": "写一段介绍", "parallel": [1, 4], "number": 8},
    )
    base.update(kw)
    return ToolRunRequest(**base)


class TestBuildConfig:
    def test_args_mapping(self):
        cfg = PerfAdapter().build_config(make_request(work_dir=Path("w")))
        args = cfg["args"]
        assert args[0] == "perf"
        assert "--parallel" in args
        i = args.index("--parallel")
        assert args[i + 1:i + 3] == ["1", "4"]
        j = args.index("--number")
        assert args[j + 1:j + 3] == ["8", "8"]      # 标量自动对齐梯度长度
        assert args[args.index("--url") + 1] == "http://localhost:11434/v1/chat/completions"
        assert args[args.index("--model") + 1] == "qwen2.5:3b"
        assert args[args.index("--prompt") + 1] == "写一段介绍"
        assert "--stream" in args and "--no-stream" not in args   # 默认流式（真 TTFT）
        assert args[args.index("--outputs-dir") + 1] == str(Path("w/perf_raw"))
        assert cfg["timeout"] == 3600

    def test_explicit_options(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [2], "number": [5],
            "max_tokens": 64, "warmup_num": 3, "stream": False,
            "no_test_connection": True}))
        args = cfg["args"]
        assert args[args.index("--number") + 1] == "5"
        assert args[args.index("--max-tokens") + 1] == "64"
        assert args[args.index("--warmup-num") + 1] == "3"
        assert "--no-stream" in args and "--stream" not in args
        assert "--no-test-connection" in args

    def test_db_commit_interval_default_and_override(self):
        """逐请求库提交间隔压到 10（上游缺省 1000）——强停杀树时最多丢 9 条，
        benchmark_data.db 兜底合成才有料；custom_json 同键可覆盖（后值生效）。"""
        cfg = PerfAdapter().build_config(make_request())
        args = cfg["args"]
        assert args[args.index("--db-commit-interval") + 1] == "10"
        cfg2 = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [2], "number": 4,
            "custom_json": {"db_commit_interval": 1}}))
        args2 = cfg2["args"]
        i = args2.index("--db-commit-interval")
        j = args2.index("--db-commit-interval", i + 1)
        assert args2[j + 1] == "1"

    def test_warmup_ratio_passthrough(self):
        """warmup_num 小数比例（0<x<1 = number 占比）按 float 透传——int() 截断
        会把 0.1 变 0，静默丢预热（冷启动尖峰漏回统计与 SLA 判定）。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [2], "number": [5], "warmup_num": 0.1}))
        args = cfg["args"]
        assert args[args.index("--warmup-num") + 1] == "0.1"

    def test_no_test_connection_defaults_skipped(self):
        """连接预检默认跳过——429 等请求级失败由统计承载（成功率 0%），
        不再判死整场任务；显式 no_test_connection: false 换回预检快速失败。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [2], "number": [5]}))
        assert "--no-test-connection" in cfg["args"]
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [2], "number": [5],
            "no_test_connection": False}))
        assert "--no-test-connection" not in cfg["args"]

    def test_timeout_from_extra(self):
        cfg = PerfAdapter().build_config(make_request(extra={"timeout": 60}))
        assert cfg["timeout"] == 60

    def test_force_stop_minutes_mapping(self):
        """强制停止时长（分钟）→ cfg 秒；不配为 None。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [4], "force_stop_minutes": 15}))
        assert cfg["force_stop_seconds"] == 900.0
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [4]}))
        assert cfg["force_stop_seconds"] is None
        with pytest.raises(ValueError, match="force_stop_minutes"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "parallel": [4], "force_stop_minutes": 0}))

    @pytest.mark.parametrize("perf,err_match", [
        ({"parallel": [1]}, "prompt"),                                   # 缺 prompt
        ({"prompt": "p", "parallel": [0]}, "parallel"),                  # 并发 <1
        ({"prompt": "p", "parallel": ["4"]}, "parallel"),                # 非整数
        ({"prompt": "p", "parallel": [1], "number": [1, 2]}, "number"),  # 长度不齐
        ({"prompt": "p", "parallel": [1], "number": 0}, "number"),       # 采样 <1
    ])
    def test_validation_errors(self, perf, err_match):
        with pytest.raises(ValueError, match=err_match):
            PerfAdapter().build_config(make_request(perf=perf))

    def test_missing_model_raises(self):
        with pytest.raises(ValueError, match="target.model"):
            PerfAdapter().build_config(make_request(
                target={"type": "openai_compatible", "base_url": "http://x/v1"}))

    def test_list_tasks_shape(self):
        tasks = PerfAdapter().list_tasks()
        assert len(tasks) == 1
        assert tasks[0]["name"] == "chat" and "ttft_ms" in tasks[0]["metrics"]


class TestModes:
    """模式层：baseline / ramp / probe / soak → CLI 映射。"""

    def test_baseline(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "baseline", "baseline": {"parallel": 4}}))
        args = cfg["args"]
        i = args.index("--parallel")
        assert args[i + 1] == "4"
        j = args.index("--number")
        assert len(args) == j + 2 or args[j + 2].startswith("--")   # number 单值

    def test_ramp_expands_with_to_included(self):
        assert expand_ramp({"from": 1, "to": 16, "step": 4}) == [1, 5, 9, 13, 16]
        assert expand_ramp({"from": 1, "to": 8, "step": 4}) == [1, 5, 8]
        assert expand_ramp({"from": 2, "to": 2, "step": 3}) == [2]
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "ramp",
            "ramp": {"from": 1, "to": 9, "step": 4}, "duration": 30, "number": 5}))
        args = cfg["args"]
        i = args.index("--parallel")
        assert args[i + 1:i + 4] == ["1", "5", "9"]        # to=9 已含，3 档
        assert args[args.index("--duration") + 1] == "10"  # 总 30s 均分 3 档
        j = args.index("--number")
        assert args[j + 1:j + 4] == ["5", "5", "5"]        # 标量对齐档数

    def test_probe_sla_params(self):
        assert json.loads(_sla_params_json({"avg_ttft": 2000, "p99_latency": 10})) == \
            [{"avg_ttft": "< 2000", "p99_latency": "< 10"}]
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "probe",
            "probe": {"max_parallel": 32, "from": 2, "sla": {"avg_ttft": 2000},
                      "min_parallel": 1, "runs": 3}}))
        args = cfg["args"]
        assert "--sla-auto-tune" in args
        assert args[args.index("--sla-variable") + 1] == "parallel"
        assert args[args.index("--sla-upper-bound") + 1] == "32"
        assert json.loads(args[args.index("--sla-params") + 1]) == [{"avg_ttft": "< 2000"}]
        assert args[args.index("--sla-num-runs") + 1] == "3"
        i = args.index("--parallel")
        assert args[i + 1] == "2"                          # 搜索起点

    def test_soak_duration_and_number_cap(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "soak", "soak": {"parallel": 8}, "duration": 3600}))
        args = cfg["args"]
        assert args[args.index("--parallel") + 1] == "8"
        assert args[args.index("--duration") + 1] == "3600"   # 单档：总时长即每档
        assert args[args.index("--number") + 1] == str(DURATION_DRIVEN_NUMBER_CAP)

    def test_mode_conflicts_and_errors(self):
        with pytest.raises(ValueError, match="不要直接配"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "baseline", "baseline": {"parallel": 4},
                "parallel": [1]}))
        for perf, err in [
            ({"prompt": "p", "mode": "wizard"}, "mode"),
            ({"prompt": "p", "mode": "baseline", "baseline": {}}, "baseline"),
            ({"prompt": "p", "mode": "ramp", "ramp": {"from": 9, "to": 1, "step": 2}}, "ramp"),
            ({"prompt": "p", "mode": "soak", "soak": {}, "duration": 60}, "soak"),
            ({"prompt": "p", "mode": "probe", "probe": {"sla": {"avg_ttft": 1}}}, "max_parallel"),
            ({"prompt": "p", "mode": "probe", "probe": {"max_parallel": 8,
                                                        "sla": {"nope": 1}}}, "sla"),
            ({"prompt": "p", "duration": -1}, "duration"),
            ({"prompt": "p", "level_duration": 0}, "level_duration"),
            ({"prompt": "p", "duration": 60, "level_duration": 30}, "二选一"),
        ]:
            with pytest.raises(ValueError, match=err):
                PerfAdapter().build_config(make_request(perf=perf))

    def test_v1_compat_without_mode(self):
        """省略 mode = v1 直配 parallel/number，行为不变。"""
        cfg = PerfAdapter().build_config(make_request(
            perf={"prompt": "p", "parallel": [1, 4], "number": 8}))
        i = cfg["args"].index("--parallel")
        assert cfg["args"][i + 1:i + 3] == ["1", "4"]

    def test_missing_mode_infers_from_section(self):
        """旧规格缺 mode（表单曾漏写 → 段配置被静默忽略、全场按并发 1 空跑）：
        唯一模式段按段推断，重试历史任务即按配置正确执行。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "number": 8, "ramp": {"from": 1, "to": 9, "step": 4}}))
        i = cfg["args"].index("--parallel")
        assert cfg["args"][i + 1:i + 4] == ["1", "5", "9"]
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "baseline": {"parallel": 10}}))
        assert cfg["args"][cfg["args"].index("--parallel") + 1] == "10"
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "soak": {"parallel": 8}, "duration": 60}))
        assert cfg["args"][cfg["args"].index("--parallel") + 1] == "8"

    def test_missing_mode_ambiguous_raises(self):
        """mode 缺失且模式段不唯一 / 段与 parallel 直配并存 → 显式报错不猜。"""
        for perf in [
            {"prompt": "p", "baseline": {"parallel": 4},
             "ramp": {"from": 1, "to": 9, "step": 4}},
            {"prompt": "p", "soak": {"parallel": 4}, "probe": {"max_parallel": 8}},
            {"prompt": "p", "baseline": {"parallel": 4}, "parallel": [1]},
        ]:
            with pytest.raises(ValueError, match="显式写 perf.mode"):
                PerfAdapter().build_config(make_request(perf=perf))


class TestDuration:
    """时长层：duration（整场总时长）/ level_duration（每档秒数）各模式语义。"""

    def test_baseline_duration_passthrough_and_cap(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "baseline", "baseline": {"parallel": 4},
            "duration": 300}))
        args = cfg["args"]
        assert args[args.index("--duration") + 1] == "300"   # 单档直传
        assert args[args.index("--number") + 1] == str(DURATION_DRIVEN_NUMBER_CAP)

    def test_ramp_duration_split_evenly(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "ramp",
            "ramp": {"from": 1, "to": 16, "step": 4}, "duration": 90}))
        args = cfg["args"]
        i = args.index("--parallel")
        levels = args[i + 1:i + 6]
        assert len(levels) == 5                              # 1/5/9/13/16 共 5 档
        assert args[args.index("--duration") + 1] == "18"    # 总 90s 均分 5 档（整数秒）
        assert args[args.index("--number") + 1] == str(DURATION_DRIVEN_NUMBER_CAP)

    def test_ramp_level_duration_passthrough(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "ramp",
            "ramp": {"from": 1, "to": 9, "step": 4}, "level_duration": 60}))
        assert cfg["args"][cfg["args"].index("--duration") + 1] == "60"   # 每档 60s 直传

    def test_v1_multilevel_duration_split(self):
        cfg = PerfAdapter().build_config(make_request(
            perf={"prompt": "p", "parallel": [1, 4, 8], "duration": 60}))
        assert cfg["args"][cfg["args"].index("--duration") + 1] == "20"   # 60/3 档（整数秒）

    def test_probe_duration_watchdog(self):
        """probe 总时长无法均分 → 看门狗：timeout=duration、CLI 不带 --duration。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "probe",
            "probe": {"max_parallel": 8, "sla": {"avg_ttft": 2000}}, "duration": 600}))
        assert "--duration" not in cfg["args"]
        assert cfg["timeout"] == 600                          # 看门狗即总时长预算
        assert cfg["duration_watchdog"] == 600
        assert cfg["args"][cfg["args"].index("--number") + 1] == str(
            DURATION_DRIVEN_NUMBER_CAP)

    def test_probe_level_duration_per_round(self):
        """probe + level_duration = 每轮墙钟上限（deepcopy 继承，先到为准）。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "probe",
            "probe": {"max_parallel": 8, "sla": {"avg_ttft": 2000}},
            "level_duration": 120}))
        assert cfg["args"][cfg["args"].index("--duration") + 1] == "120"
        assert cfg["duration_watchdog"] is None
        assert cfg["timeout"] == 3600                         # 未配 duration 不动看门狗

    def test_explicit_number_not_amplified(self):
        """显式配 number → 尊重先到为准（时长只作上限）。"""
        cfg = PerfAdapter().build_config(make_request(
            perf={"prompt": "p", "parallel": [4], "duration": 120, "number": 50}))
        assert cfg["args"][cfg["args"].index("--number") + 1] == "50"

    def test_no_duration_default_number_unchanged(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "baseline", "baseline": {"parallel": 4}}))
        assert cfg["args"][cfg["args"].index("--number") + 1] == "8"

    def _stub_evalscope(self, monkeypatch, tmp_path, proc, *, wrapped=True):
        """_exec 子进程替身：shutil.which 指向 tmp 布局 + Popen 返回可控假进程。"""
        import shutil as sh
        import subprocess as sp

        import aite.tools.perf_adapter as pp

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir(exist_ok=True)
        exe = bin_dir / "evalscope.exe"
        exe.write_text("", encoding="utf-8")
        if wrapped:
            (bin_dir / "python.exe").write_text("", encoding="utf-8")
        monkeypatch.setattr(sh, "which", lambda name: str(exe))
        monkeypatch.setattr(sp, "Popen", lambda *a, **k: proc)
        monkeypatch.setattr(pp, "SUPERVISE_POLL_INTERVAL_S", 0.01)
        return exe

    def test_watchdog_exec_returns_normally(self, tmp_path, monkeypatch):
        """_exec 整场预算耗尽（probe 看门狗）→ 杀树落标记不报错（截断语义）。"""
        import aite.tools.perf_adapter as pp

        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "mode": "probe",
            "probe": {"max_parallel": 8, "sla": {"avg_ttft": 2000}}, "duration": 600}))
        cfg["timeout"] = 1
        proc = _FakeProc([None] * 10_000)
        kills: list[object] = []
        monkeypatch.setattr(pp, "kill_tree", lambda p: kills.append(p))
        self._stub_evalscope(monkeypatch, tmp_path, proc)
        outcome = PerfAdapter()._exec(cfg)                    # 不应抛错
        assert outcome["how"] == "timeout" and kills == [proc]
        log = (tmp_path / "logs" / "perf.log").read_text(encoding="utf-8")
        assert "DURATION_BUDGET_EXHAUSTED" in log
        assert "SUBPROCESS TIMEOUT" in log

    def test_exec_plain_timeout_still_raises(self, tmp_path, monkeypatch):
        """无看门狗的普通超时且无产物 → 维持报错语义。"""
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        cfg["timeout"] = 1
        import aite.tools.perf_adapter as pp
        monkeypatch.setattr(pp, "kill_tree", lambda p: None)
        self._stub_evalscope(monkeypatch, tmp_path, _FakeProc([None] * 10_000))
        with pytest.raises(RuntimeError, match="超时"):
            PerfAdapter()._exec(cfg)

    def test_api_error_hint_surfaces_root_cause(self):
        """服务端拒绝（402 余额/401 密钥）根因直达异常消息，不必翻日志。"""
        from aite.tools.perf_adapter import PerfAdapter

        log_line = ('2026-09-17 22:44:03 - evalscope - ERROR: Non-retryable '
                    'error (HTTP 402): {"error": {"message": "Insufficient '
                    'Balance", "type": "unknown_error"}}. Please check your '
                    '--url and --api settings.')
        hint = PerfAdapter._api_error_hint(log_line)
        assert "HTTP 402" in hint and "Insufficient Balance" in hint
        assert "Please check" not in hint
        # evalscope 1.12 起提示语带 --model 前缀（429 余额不足等），一并剥掉
        log_line = ('2026-11-23 22:25 - evalscope - ERROR: Non-retryable '
                    'error (HTTP 429): {"error":{"code":"1113","message":'
                    '"余额不足或无可用资源包,请充值。"}}. Please check your '
                    '--model, --url and --api settings.')
        hint = PerfAdapter._api_error_hint(log_line)
        assert "HTTP 429" in hint and "余额不足" in hint
        assert "Please check" not in hint
        assert PerfAdapter._api_error_hint("no error here") == ""

    def test_exec_timeout_with_summary_collects(self, tmp_path, monkeypatch):
        """超时但测量产物已完整（典型：机器睡眠/唤醒进程未及退出）→
        显式告警后按完成处理，不整轮报错（污染数据由 error_rate 阈值显式 FAIL）。"""
        from pathlib import Path

        import aite.tools.perf_adapter as pp

        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        cfg["timeout"] = 1
        summary = (Path(cfg["output_dir"]) / "m" / "parallel_8_number_8"
                   / "benchmark_summary.json")
        summary.parent.mkdir(parents=True)
        summary.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(pp, "kill_tree", lambda p: None)
        self._stub_evalscope(monkeypatch, tmp_path, _FakeProc([None] * 10_000))
        PerfAdapter()._exec(cfg)                              # 不应抛错

    def test_exec_graceful_writes_stop_file(self, tmp_path, monkeypatch):
        """立即停止：cancel_event 置位 → 写协停请求文件，子进程随后自然退出
        （wrapper 软退出 rc=0）→ outcome 标记 stop_requested 且非强杀。"""
        import asyncio

        control = ToolRunControl(cancel_event=asyncio.Event())
        control.cancel_event.set()
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        proc = _FakeProc([None, 0])                           # 排空后退出
        self._stub_evalscope(monkeypatch, tmp_path, proc)
        outcome = PerfAdapter()._exec(cfg, control)
        assert outcome == {"how": "exit", "stop_requested": True}
        stop_file = tmp_path / "perf_control" / "stop_request.json"
        assert stop_file.is_file()
        log = (tmp_path / "logs" / "perf.log").read_text(encoding="utf-8")
        assert log.startswith("[报告产物目录] ")   # 首行产物路径头（结果卡已下线）
        assert "GRACEFUL_STOP_REQUESTED" in log

    def test_exec_force_event_kills_tree(self, tmp_path, monkeypatch):
        """强制停止：force_event 置位 → 杀树 + FORCE_STOP_KILLED 标记，
        rc 非 0 不抛错（截断收集语义）。"""
        import asyncio

        import aite.tools.perf_adapter as pp

        control = ToolRunControl(force_event=asyncio.Event())
        control.force_event.set()
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        proc = _FakeProc([None] * 10_000)
        kills: list[object] = []
        monkeypatch.setattr(pp, "kill_tree", lambda p: kills.append(p))
        self._stub_evalscope(monkeypatch, tmp_path, proc)
        outcome = PerfAdapter()._exec(cfg, control)
        assert outcome["how"] == "force" and kills == [proc]
        assert "在途请求已取消" in outcome["force_reason"]
        log = (tmp_path / "logs" / "perf.log").read_text(encoding="utf-8")
        assert "FORCE_STOP_KILLED" in log

    def test_exec_force_stop_deadline_kills(self, tmp_path, monkeypatch):
        """创建时配置的强制停止时长（force_stop_minutes→秒）到时 → 杀树。"""
        import aite.tools.perf_adapter as pp

        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8,
            "force_stop_minutes": 0.001}))                    # 0.06s，到时即杀
        assert cfg["force_stop_seconds"] == pytest.approx(0.06)
        proc = _FakeProc([None] * 10_000)
        kills: list[object] = []
        monkeypatch.setattr(pp, "kill_tree", lambda p: kills.append(p))
        self._stub_evalscope(monkeypatch, tmp_path, proc)
        outcome = PerfAdapter()._exec(cfg)
        assert outcome["how"] == "force" and kills == [proc]
        assert "强制停止时长到" in outcome["force_reason"]

    def test_exec_drain_budget_escalates_to_kill(self, tmp_path, monkeypatch):
        """立即停止后服务端挂死：排空预算耗尽 → 升级强制杀树（stop 必达）。"""
        import asyncio

        import aite.tools.perf_adapter as pp

        monkeypatch.setattr(pp, "GRACEFUL_DRAIN_BUDGET_S", 0.02)
        control = ToolRunControl(cancel_event=asyncio.Event())
        control.cancel_event.set()
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        proc = _FakeProc([None] * 10_000)
        kills: list[object] = []
        monkeypatch.setattr(pp, "kill_tree", lambda p: kills.append(p))
        self._stub_evalscope(monkeypatch, tmp_path, proc)
        outcome = PerfAdapter()._exec(cfg, control)
        assert outcome["how"] == "force" and kills == [proc]
        assert "升级强制停止" in outcome["force_reason"]

    def test_exec_without_wrapper_degrades_to_force(self, tmp_path, monkeypatch):
        """无同目录解释器（wrapper 不可用）→ 直接跑 evalscope；立即停止退化
        为排空预算后杀树，仍显式告警。"""
        import asyncio
        import subprocess as sp

        import aite.tools.perf_adapter as pp

        monkeypatch.setattr(pp, "GRACEFUL_DRAIN_BUDGET_S", 0.02)
        control = ToolRunControl(cancel_event=asyncio.Event())
        control.cancel_event.set()
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        launch_holder: dict = {}
        self._stub_evalscope(monkeypatch, tmp_path, None, wrapped=False)
        monkeypatch.setattr(sp, "Popen",
                            lambda args, **k: launch_holder.update(
                                args=list(args)) or _FakeProc([None] * 10_000))
        monkeypatch.setattr(pp, "kill_tree", lambda p: None)
        PerfAdapter()._exec(cfg, control)
        assert launch_holder["args"][0].endswith("evalscope.exe")   # 直跑无 wrapper

    def test_exec_plain_timeout_with_db_progress_collects(self, tmp_path, monkeypatch):
        """无看门狗的普通超时但目标仍在出数（库有已完成请求）→ 按截断收集
        不整轮报 failed（2026-11-29 长稳 test1 跑满预算 58 分钟样本作废教训）。"""
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        cfg["timeout"] = 1
        db = (Path(cfg["output_dir"]) / "m" / "parallel_4_number_8"
              / "benchmark_data.db")
        db.parent.mkdir(parents=True)
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE result (id INTEGER PRIMARY KEY,"
                     " success INTEGER)")
        conn.executemany("INSERT INTO result (success) VALUES (?)",
                         [(1,)] * 12)
        conn.commit()
        conn.close()
        import aite.tools.perf_adapter as pp
        monkeypatch.setattr(pp, "kill_tree", lambda p: None)
        self._stub_evalscope(monkeypatch, tmp_path, _FakeProc([None] * 10_000))
        outcome = PerfAdapter()._exec(cfg)                    # 不应抛错
        assert outcome["how"] == "timeout"
        log = (tmp_path / "logs" / "perf.log").read_text(encoding="utf-8")
        assert "TIMEOUT_TRUNCATED_COLLECTION" in log

    def test_exec_guard_trips_on_sustained_error_rate(self, tmp_path, monkeypatch):
        """错误率熔断（默认开启）：持续高错误率连续命中 → 写协停文件，子进程
        软退出后按 stop_requested+guard_reason 收口（不强杀、不报错）。"""
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8,
            "guard": {"warmup_s": 0.05, "check_interval_s": 0.05,
                      "min_samples": 2, "max_error_rate": 0.5}}))
        db = (Path(cfg["output_dir"]) / "m" / "parallel_4_number_8"
              / "benchmark_data.db")
        db.parent.mkdir(parents=True)
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE result (id INTEGER PRIMARY KEY,"
                     " success INTEGER)")
        conn.executemany("INSERT INTO result (success) VALUES (?)",
                         [(1,), (1,), (0,), (0,)])
        conn.commit()
        conn.close()
        self._stub_evalscope(monkeypatch, tmp_path, _FakeProc([None] * 200))
        outcome = PerfAdapter()._exec(cfg)
        assert outcome["how"] == "exit"
        assert outcome["stop_requested"] is True
        assert "错误率" in outcome["guard_reason"]
        stop_file = tmp_path / "perf_control" / "stop_request.json"
        assert stop_file.is_file()
        log = (tmp_path / "logs" / "perf.log").read_text(encoding="utf-8")
        assert "ERROR_RATE_GUARD_TRIPPED" in log

    def test_guard_check_resets_below_threshold(self, tmp_path):
        """错误率未达阈值 → 不熔断且命中计数清零（连续命中语义；样本
        达 min_samples 边界即评估）。"""
        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "prompt": "p", "parallel": [4], "number": 8}))
        db = (Path(cfg["output_dir"]) / "m" / "parallel_4_number_8"
              / "benchmark_data.db")
        db.parent.mkdir(parents=True)
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE result (id INTEGER PRIMARY KEY,"
                     " success INTEGER)")
        conn.executemany("INSERT INTO result (success) VALUES (?)",
                         [(1,)] * 29 + [(0,)])
        conn.commit()
        conn.close()
        state = {"trips": 1}
        assert PerfAdapter()._guard_check(cfg, state) is None
        assert state["trips"] == 0

    def test_collect_tolerates_truncated_summary(self, tmp_path):
        """看门狗截断可能杀在写盘中途：损坏产出跳过，其余轮次照常收集。"""
        d = tmp_path / "perf_raw" / "m" / "sla_parallel_8_run_0"
        d.mkdir(parents=True)
        (d / "benchmark_summary.json").write_text('{"Concurrency": 8, "Tot',
                                                  encoding="utf-8")
        good = tmp_path / "perf_raw" / "m" / "sla_parallel_4_run_0"
        good.mkdir()
        (good / "benchmark_summary.json").write_text(json.dumps(SUMMARY),
                                                     encoding="utf-8")
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        assert {r.dataset for r in result.rows} == {"perf:c4"}


class TestRateQPS:
    """QPS 模式（perf.rate，开环）：与并发模式互斥，rate 列表即梯度。"""

    def test_rate_scalar_open_loop(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "rate": 10, "duration": 60}))
        args = cfg["args"]
        assert "--open-loop" in args
        i = args.index("--rate")
        assert args[i + 1] == "10.0"
        j = args.index("--number")
        assert args[j + 1] == str(DURATION_DRIVEN_NUMBER_CAP)  # duration 驱动放大
        assert "--parallel" not in args
        assert cfg["open_loop"] is True

    def test_rate_gradient_number_required(self):
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "rate": [5, 10, 20], "number": [20, 20, 20]}))
        args = cfg["args"]
        i = args.index("--rate")
        assert args[i + 1:i + 4] == ["5.0", "10.0", "20.0"]
        j = args.index("--number")
        assert args[j + 1:j + 4] == ["20", "20", "20"]   # 显式 number 等长
        # 无 duration 且无 number → 数量驱动（自动放大安全上限，先到为准）
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "rate": [5, 10]}))
        j = cfg["args"].index("--number")
        assert cfg["args"][j + 1:j + 3] == [str(DURATION_DRIVEN_NUMBER_CAP)] * 2

    def test_rate_mutually_exclusive(self):
        with pytest.raises(ValueError, match="parallel"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "rate": 10, "parallel": [4], "number": 8}))
        with pytest.raises(ValueError, match="mode"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "rate": 10, "mode": "baseline",
                "baseline": {"parallel": 4}, "number": 8}))
        with pytest.raises(ValueError, match=">0"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "rate": 0, "duration": 60}))

    def test_collect_open_loop_labels(self, tmp_path):
        """开环档位（Concurrency=-1）按 Request Rate 标签且不互相合并。"""
        summary_q10 = dict(SUMMARY, Concurrency=-1, **{"Request Rate (req/s)": 10})
        summary_q20 = dict(SUMMARY, Concurrency=-1, **{"Request Rate (req/s)": 20})
        d1 = tmp_path / "perf_raw" / "m" / "parallel_-1_number_8"
        d1.mkdir(parents=True)
        (d1 / "benchmark_summary.json").write_text(json.dumps(summary_q10),
                                                   encoding="utf-8")
        d2 = tmp_path / "perf_raw" / "m2"
        d2.mkdir(parents=True)
        (d2 / "benchmark_summary.json").write_text(json.dumps(summary_q20),
                                                   encoding="utf-8")
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        labels = {r.dataset for r in result.rows}
        assert labels == {"perf:q10", "perf:q20"}


class TestSlaRamp:
    """SLA 爬坡（ramp.sla / rate.sla）：梯度对象展开 + 逐档熔断执行 + 结论。

    语义（owner 2026-11-15 指正）：爬坡给最小/最大/跨度三值自动展开档位，
    配 SLA 规则行（如 ttft_ms < 3000；owner 2026-11-25 改低代码列表形状）后
    逐档收口判定、首次违反即停，报告最大合规并发/QPS——不再手写档位数组、
    不让超 SLA 的档白跑完整场。"""

    @staticmethod
    def _level_summary(tmp_path, concurrency, ttft_ms, number=8):
        d = tmp_path / "perf_raw" / "m" / f"parallel_{concurrency}_number_{number}"
        d.mkdir(parents=True)
        (d / "benchmark_summary.json").write_text(json.dumps(
            dict(SUMMARY, Concurrency=concurrency, **{"TTFT (ms)": ttft_ms})),
            encoding="utf-8")

    @staticmethod
    def _stub_gated(monkeypatch, tmp_path, launches):
        """逐档子进程替身：每次 Popen 记参并返回立即退出(rc=0)的假进程。"""
        import shutil as sh
        import subprocess as sp

        import aite.tools.perf_adapter as pp

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir(exist_ok=True)
        exe = bin_dir / "evalscope.exe"
        exe.write_text("", encoding="utf-8")
        monkeypatch.setattr(sh, "which", lambda name: str(exe))

        def fake_popen(cmd, **_kw):
            launches.append(cmd)
            return _FakeProc([0])
        monkeypatch.setattr(sp, "Popen", fake_popen)
        monkeypatch.setattr(pp, "SUPERVISE_POLL_INTERVAL_S", 0.01)

    @staticmethod
    def _gated_request(work_dir=None, ramp=None):
        perf = {"prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 9, "step": 4,
                         "sla": [{"metric": "ttft_ms", "op": "<", "value": 3000}]},
                "number": 8}
        if ramp is not None:
            perf["ramp"] = ramp
        return make_request(work_dir=work_dir, perf=perf)

    def test_rate_gradient_object_expands(self):
        """rate {from,to,step} 对象 → 浮点梯度（含 to 终值）；step ≤ 0 校验。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "rate": {"from": 1, "to": 2.4, "step": 0.7},
            "number": 20}))
        assert cfg["open_loop"] is True and "levels" not in cfg   # 无 sla 不熔断
        i = cfg["args"].index("--rate")
        assert cfg["args"][i + 1:i + 4] == ["1.0", "1.7", "2.4"]
        with pytest.raises(ValueError, match="step > 0"):
            expand_gradient({"from": 1, "to": 4, "step": 0},
                            name="rate", integer=False)

    def test_gradient_unknown_key_rejected(self):
        """梯度对象未知键（拼写漂移）显式报错；sla 键合法并剥离。"""
        with pytest.raises(ValueError, match="未知键"):
            expand_gradient({"form": 1, "to": 4, "step": 1},
                            name="ramp", integer=True)
        levels, sla = expand_gradient(
            {"from": 1, "to": 4, "step": 3, "sla": {"ttft_ms": 3000}},
            name="ramp", integer=True)
        assert levels == [1, 4] and sla == {"ttft_ms": 3000}
        levels, sla = expand_gradient(
            {"from": 1, "to": 4, "step": 3,
             "sla": [{"metric": "ttft_ms", "op": "<", "value": 3000}]},
            name="ramp", integer=True)
        assert levels == [1, 4]
        assert sla == [{"metric": "ttft_ms", "op": "<", "value": 3000}]

    def test_sla_verdict_direction(self):
        """显式 op 判定（与 tools.metric_thresholds 同语义）：等于边界按 op 区分。"""
        rules = [{"metric": "ttft_ms", "op": "<", "value": 3000},
                 {"metric": "qps", "op": ">=", "value": 5}]
        passed, bad = sla_verdict({"ttft_ms": 500.0, "qps": 8.0}, rules)
        assert passed is True and bad is None
        passed, bad = sla_verdict({"ttft_ms": 500.0, "qps": 4.0}, rules)
        assert passed is False and bad == "qps"
        # 等于边界：op 精确区分 ≥ 与 <
        passed, _ = sla_verdict({"ttft_ms": 3000.0},
                                [{"metric": "ttft_ms", "op": "<", "value": 3000}])
        assert passed is False
        passed, _ = sla_verdict({"ttft_ms": 3000.0},
                                [{"metric": "ttft_ms", "op": ">=", "value": 3000}])
        assert passed is True
        # 缺值指标不判定（宁缺毋错）
        passed, bad = sla_verdict({"error_rate": None},
                                  [{"metric": "tpot_p95_ms", "op": "<", "value": 100}])
        assert passed is True and bad is None

    def test_sla_validation(self):
        """SLA 白名单/op 枚举/正数阈值校验（列表形状与旧 dict 兼容路径同口径）；
        locust 配置即拒绝。"""
        with pytest.raises(ValueError, match="未知指标"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 4, "step": 3,
                         "sla": [{"metric": "nope", "op": "<", "value": 1}]}}))
        with pytest.raises(ValueError, match="未知指标"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 4, "step": 3, "sla": {"nope": 1}}}))
        with pytest.raises(ValueError, match="op 须为"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 4, "step": 3,
                         "sla": [{"metric": "ttft_ms", "op": "==", "value": 1}]}}))
        with pytest.raises(ValueError, match="正数"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 4, "step": 3,
                         "sla": [{"metric": "ttft_ms", "op": "<", "value": 0}]}}))
        with pytest.raises(ValueError, match="正数"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 4, "step": 3, "sla": {"ttft_ms": 0}}}))
        with pytest.raises(ValueError, match="非空数组"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 4, "step": 3, "sla": "ttft<3000"}}))
        with pytest.raises(ValueError, match="evalscope-perf"):
            LocustAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "ramp",
                "ramp": {"from": 1, "to": 4, "step": 3, "sla": {"ttft_ms": 3000}},
                "duration": 60}))

    def test_sla_legacy_dict_normalized(self):
        """旧 {指标: 阈值} dict → 方向表推断转规则列表（向后兼容已存任务）。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "ramp",
            "ramp": {"from": 1, "to": 9, "step": 4,
                     "sla": {"qps": 5, "ttft_ms": 3000}}}))
        assert cfg["sla"] == [{"metric": "qps", "op": ">=", "value": 5.0},
                              {"metric": "ttft_ms", "op": "<", "value": 3000.0}]

    def test_sla_probe_mutex(self):
        """ramp.sla 与 mode=probe 互斥（probe 自带 sla 判据，两处配置必歧义）。"""
        with pytest.raises(ValueError, match="互斥"):
            PerfAdapter().build_config(make_request(perf={
                "prompt": "p", "mode": "probe",
                "probe": {"max_parallel": 8, "sla": {"avg_ttft": 100}},
                "ramp": {"from": 1, "to": 4, "step": 3, "sla": {"ttft_ms": 3000}}}))

    def test_build_config_gated_levels(self):
        """SLA 爬坡 → levels 每档单值梯度独立拼参；时长均分与 number 对齐不变。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "mode": "ramp",
            "ramp": {"from": 1, "to": 9, "step": 4,
                     "sla": [{"metric": "ttft_ms", "op": "<", "value": 3000}]},
            "duration": 30, "number": 5}))
        assert cfg["args"] is None and len(cfg["levels"]) == 3
        assert cfg["sla"] == [{"metric": "ttft_ms", "op": "<", "value": 3000.0}]
        assert cfg["sla_values"] == [1, 5, 9]
        for i, value in enumerate((1, 5, 9)):
            args = cfg["levels"][i]
            j = args.index("--parallel")
            assert args[j + 1:j + 2] == [str(value)]          # 单值档
            assert args[args.index("--number") + 1] == "5"
            assert args[args.index("--duration") + 1] == "10"  # 总 30s 均分 3 档
            assert "--sla-auto-tune" not in args

    def test_build_config_gated_rate(self):
        """QPS 开环 SLA 爬坡：rate 对象 + sla → 单值 --rate 档位。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p",
            "rate": {"from": 2, "to": 4, "step": 2,
                     "sla": [{"metric": "ttft_p95_ms", "op": "<", "value": 800}]},
            "level_duration": 20, "number": 30}))
        assert cfg["open_loop"] is True and cfg["sla_values"] == [2.0, 4.0]
        assert len(cfg["levels"]) == 2
        i = cfg["levels"][1].index("--rate")
        assert cfg["levels"][1][i + 1] == "4.0"
        assert cfg["levels"][0][i + 1] == "2.0"

    def test_exec_gated_stops_on_violation(self, tmp_path, monkeypatch):
        """档 2 违反 SLA → 档 3 不再发起；结论 violated + 最大合规 = 档 1。"""
        self._level_summary(tmp_path, 1, 500.0)      # 合规（< 3000）
        self._level_summary(tmp_path, 5, 5000.0)     # 违反（≥ 3000）
        launches: list[list[str]] = []
        self._stub_gated(monkeypatch, tmp_path, launches)
        cfg = PerfAdapter().build_config(self._gated_request(tmp_path))
        outcome = PerfAdapter()._exec(cfg)
        assert len(launches) == 2                    # 档 3（c9）未发起
        sla = outcome["sla"]
        assert sla["verdict"] == "violated"
        assert sla["metrics"] == [{"metric": "ttft_ms", "op": "<", "value": 3000.0}]
        assert sla["violated_label"] == "perf:c5"
        assert sla["violated_metric"] == "ttft_ms"
        assert sla["observed"] == {"ttft_ms": pytest.approx(5000.0)}
        assert sla["max_compliant"] == 1
        assert sla["max_compliant_label"] == "perf:c1"
        assert sla["levels_run"] == ["perf:c1", "perf:c5"]
        assert outcome["how"] == "exit"

    def test_exec_gated_all_passed(self, tmp_path, monkeypatch):
        """全档合规 → 跑满梯度；verdict all_passed + 最大合规 = 末档。"""
        for value in (1, 5, 9):
            self._level_summary(tmp_path, value, 500.0)
        launches: list[list[str]] = []
        self._stub_gated(monkeypatch, tmp_path, launches)
        cfg = PerfAdapter().build_config(self._gated_request(tmp_path))
        outcome = PerfAdapter()._exec(cfg)
        assert len(launches) == 3
        assert outcome["sla"]["verdict"] == "all_passed"
        assert outcome["sla"]["max_compliant"] == 9
        assert outcome["sla"]["levels_run"] == ["perf:c1", "perf:c5", "perf:c9"]

    def test_exec_gated_cancel_before_levels(self, tmp_path, monkeypatch):
        """档间闸门：cancel 已置位 → 不发起任何档，结论 stopped。"""
        import asyncio

        control = ToolRunControl(cancel_event=asyncio.Event())
        control.cancel_event.set()
        launches: list[list[str]] = []
        self._stub_gated(monkeypatch, tmp_path, launches)
        cfg = PerfAdapter().build_config(self._gated_request(tmp_path))
        outcome = PerfAdapter()._exec(cfg, control)
        assert launches == []
        assert outcome["stop_requested"] is True
        assert outcome["sla"]["verdict"] == "stopped"
        assert outcome["sla"]["halt_reason"] == "stop"

    def test_exec_gated_missing_output_raises(self, tmp_path, monkeypatch):
        """档进程 exit 0 却无产出 → 显式报错（不静默放行熔断判定）。"""
        launches: list[list[str]] = []
        self._stub_gated(monkeypatch, tmp_path, launches)
        cfg = PerfAdapter().build_config(self._gated_request(tmp_path))
        with pytest.raises(RuntimeError, match="压测产出"):
            PerfAdapter()._exec(cfg)

    def test_collect_attaches_sla(self, tmp_path):
        """collect 透传 sla_info → result.perf 与 timeseries.json 双落。"""
        import sqlite3

        d = tmp_path / "perf_raw" / "m" / "parallel_2_number_8"
        d.mkdir(parents=True)
        (d / "benchmark_summary.json").write_text(
            json.dumps(dict(SUMMARY, Concurrency=2)), encoding="utf-8")
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute("CREATE TABLE result (start_time REAL, completed_time REAL,"
                     " latency REAL, first_chunk_latency REAL, success INT,"
                     " completion_tokens INT, time_per_output_token REAL,"
                     " inter_token_latencies TEXT)")
        conn.execute("INSERT INTO result VALUES (0.0, 4.0, 1.0, 0.1, 1, 40,"
                     " 0.05, '[0.1, 0.2]')")
        conn.commit()
        conn.close()
        sla_info = {"verdict": "all_passed", "max_compliant": 2}
        result = PerfAdapter().collect(make_request(work_dir=tmp_path),
                                       sla_info=sla_info)
        assert result.perf["sla"] == sla_info
        ts = json.loads((tmp_path / "timeseries.json").read_text(encoding="utf-8"))
        assert ts["sla"] == sla_info


class TestDatasetLoad:
    """负载层：数据集导出 + max_tokens 区间。"""

    def test_export_jsonl(self, tmp_path):
        src = tmp_path / "ds.jsonl"
        src.write_text("\n".join([
            json.dumps({"id": 1, "question": "第一个问题"}),
            "",
            json.dumps({"id": 2, "query": "第二个问题"}),
            json.dumps({"id": 3, "input": "第三个问题"}),
        ]) + "\n", encoding="utf-8")
        dest = tmp_path / "load" / "prompts.txt"
        assert export_prompts(str(src), dest) == 3
        assert dest.read_text(encoding="utf-8").splitlines() == \
            ["第一个问题", "第二个问题", "第三个问题"]

    def test_export_csv(self, tmp_path):
        src = tmp_path / "ds.csv"
        src.write_text("id,prompt\n1,甲\n2,乙\n", encoding="utf-8")
        dest = tmp_path / "load" / "prompts.txt"
        assert export_prompts(str(src), dest) == 2

    def test_export_errors(self, tmp_path):
        with pytest.raises(ValueError, match="不存在"):
            export_prompts(str(tmp_path / "nope.jsonl"), tmp_path / "d.txt")
        bad = tmp_path / "bad.jsonl"
        bad.write_text(json.dumps({"id": 1, "answer": "无输入字段"}) + "\n",
                       encoding="utf-8")
        with pytest.raises(ValueError, match="无输入字段"):
            export_prompts(str(bad), tmp_path / "d.txt")

    def test_build_config_dataset_args(self):
        cfg = PerfAdapter().build_config(make_request(work_dir=Path("w"), perf={
            "dataset": "ds.jsonl", "mode": "baseline", "baseline": {"parallel": 2},
            "max_tokens": [64, 256]}))
        args = cfg["args"]
        assert args[args.index("--dataset") + 1] == "custom"
        assert args[args.index("--dataset-path") + 1] == str(Path("w/load/prompts.txt"))
        mt = args.index("--max-tokens")
        assert args[mt + 1:mt + 3] == ["64", "256"]         # 区间采样
        assert cfg["dataset"] == "ds.jsonl"
        assert "--prompt" not in args

    def test_dataset_prompt_synthetic_mutually_exclusive(self):
        with pytest.raises(ValueError, match="三选一"):
            PerfAdapter().build_config(make_request(
                perf={"dataset": "a.jsonl", "prompt": "p"}))
        with pytest.raises(ValueError, match="三选一"):
            PerfAdapter().build_config(make_request(
                perf={"prompt": "p", "synthetic": {"count": 10, "prompt_length": 200}}))
        with pytest.raises(ValueError, match="perf.dataset"):
            PerfAdapter().build_config(make_request(perf={}))
        with pytest.raises(ValueError, match="synthetic"):
            PerfAdapter().build_config(make_request(
                perf={"synthetic": {"count": 0}}))

    def test_synthetic_load(self, tmp_path):
        """合成负载：确定性生成 + 走 custom 数据集路径。"""
        from aite.tools.perf_adapter import generate_synthetic_prompts

        cfg = PerfAdapter().build_config(make_request(work_dir=tmp_path, perf={
            "synthetic": {"count": 3, "prompt_length": 100}, "parallel": [2],
            "number": 2}))
        assert cfg["synthetic"] == {"count": 3, "prompt_length": 100}
        assert "--prompt" not in cfg["args"]
        assert cfg["args"][cfg["args"].index("--dataset") + 1] == "custom"
        p1 = generate_synthetic_prompts(3, 100)
        assert p1 == generate_synthetic_prompts(3, 100)      # 确定性
        assert len(p1) == 3 and all(len(p) >= 100 for p in p1)

    def test_timeseries_aggregation(self, tmp_path):
        """collect 从 benchmark_data.db 聚合桶级时序并落 timeseries.json。"""
        import sqlite3

        d = tmp_path / "perf_raw" / "m" / "parallel_2_number_4"
        d.mkdir(parents=True)
        (d / "benchmark_summary.json").write_text(json.dumps(SUMMARY), encoding="utf-8")
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute("CREATE TABLE result (start_time REAL, completed_time REAL,"
                     " latency REAL, first_chunk_latency REAL, success INT,"
                     " completion_tokens INT, time_per_output_token REAL,"
                     " inter_token_latencies TEXT)")
        # 0-5s 桶：2 成功（ttft 0.1/0.3s，latency 1/2s，54 tok）+1 失败；5-10s 桶：1 成功
        conn.executemany(
            "INSERT INTO result VALUES (?,?,?,?,?,?,?,?)",
            [(0.0, 1.0, 1.0, 0.1, 1, 54, 0.012, "[10,20,30]"),
             (1.0, 2.5, 1.5, 0.3, 1, 54, 0.014, "[40,50]"),
             (2.0, 3.0, 0.5, None, 0, 0, None, None),
             (6.0, 7.0, 1.0, 0.2, 1, 60, 0.016, "[60,70,80]")])
        conn.commit()
        conn.close()
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        ts = json.loads((tmp_path / "timeseries.json").read_text(encoding="utf-8"))
        assert ts["engine"] == "evalscope-perf"
        assert ts["bucket_seconds"] == 5.0
        assert len(ts["series"]) == 1
        line = ts["series"][0]
        assert line["users"] == 4 and line["label"] == "perf:c4"
        b0, b1 = line["points"]
        # combined 阶梯曲线：单档时偏移 0，users 恒定
        assert ts["combined"][0]["users"] == 4
        assert ts["combined"][0]["t"] == line["points"][0]["t"]
        assert b0["t"] == 0 and b0["rps"] == pytest.approx(0.6)   # 3 条 / 5s
        assert b0["ttft_avg"] == pytest.approx(200.0)             # (100+300)/2
        assert b0["errors"] == 1
        assert b1["t"] == 5 and b1["ttft_p95"] == pytest.approx(200.0)
        assert "timeseries.json" in result.report_files
        # summaries：大屏统计表数据源（overall 行与 CLI 汇总同源；
        # overall = 档级行按 count 加权——单档即档级值本身，来自 summary 级指标）
        level_ttft = next(r.value for r in result.rows if r.metric == "ttft_ms")
        overall = {s["metric"]: s for s in ts["summaries"] if s["dataset"] is None}
        assert overall["ttft_ms"]["value"] == pytest.approx(level_ttft)
        assert {"perf:c4"} <= {s["dataset"] for s in ts["summaries"]}
        # bucket_seconds 可配
        cfg = PerfAdapter().build_config(make_request(
            perf={"prompt": "p", "parallel": [2], "number": 2, "bucket_seconds": 10}))
        assert cfg["dataset"] == ""      # 不影响 build_config 主体

    def test_arrival_locust_only(self):
        """到达模型（poisson/spike/custom）为 locust 专有，evalscope 配置即报错。"""
        with pytest.raises(ValueError, match="locust"):
            PerfAdapter().build_config(make_request(
                perf={"prompt": "p", "parallel": [2], "number": 2,
                      "arrival": {"mode": "poisson"}}))

    def test_max_tokens_bad_range(self):
        with pytest.raises(ValueError, match="max_tokens"):
            PerfAdapter().build_config(make_request(
                perf={"prompt": "p", "max_tokens": [100, 10]}))
        with pytest.raises(ValueError, match="max_tokens"):
            PerfAdapter().build_config(make_request(
                perf={"prompt": "p", "max_tokens": [1, 2, 3]}))

    def test_generation_params_passthrough(self):
        """生成/采样参数透传 evalscope CLI；显式配置才上旗标（留空 = 端点缺省）。"""
        cfg = PerfAdapter().build_config(make_request(perf={
            "prompt": "p", "parallel": [2], "number": 2,
            "temperature": 0.7, "top_p": 0.9, "top_k": 50, "seed": 42,
            "min_tokens": 16, "stop": ["END", "###"],
            "query_template": '{"model": "m", "stream": true}',
            "apply_chat_template": False,
            "frequency_penalty": 0.5, "repetition_penalty": 1.1}))
        args = cfg["args"]
        assert args[args.index("--temperature") + 1] == "0.7"
        assert args[args.index("--top-p") + 1] == "0.9"
        assert args[args.index("--top-k") + 1] == "50"
        assert args[args.index("--seed") + 1] == "42"
        assert args[args.index("--min-tokens") + 1] == "16"
        s = args.index("--stop")
        assert args[s + 1:s + 3] == ["END", "###"]
        assert args[args.index("--query-template") + 1] \
            == '{"model": "m", "stream": true}'
        assert "--no-apply-chat-template" in args
        assert args[args.index("--frequency-penalty") + 1] == "0.5"
        assert args[args.index("--repetition-penalty") + 1] == "1.1"
        plain = PerfAdapter().build_config(make_request(
            perf={"prompt": "p", "parallel": [2], "number": 2}))["args"]
        for flag in ("--temperature", "--top-p", "--top-k", "--seed",
                     "--min-tokens", "--stop", "--query-template",
                     "--apply-chat-template", "--no-apply-chat-template",
                     "--frequency-penalty", "--repetition-penalty"):
            assert flag not in plain

    def test_dataset_meta_output_tokens_priority(self, tmp_path):
        """max_tokens 优先级：任务显式 > 数据集 meta.output_tokens 定长兜底。"""
        from aite.tools.perf_common import dataset_output_tokens

        ds = tmp_path / "scene-1.jsonl"
        ds.write_text(json.dumps({"input": "问一"}) + "\n", encoding="utf-8")
        (tmp_path / "scene-1.stats.json").write_text(
            json.dumps({"output_tokens": 256}), encoding="utf-8")
        perf = {"dataset": str(ds), "mode": "baseline",
                "baseline": {"parallel": 2}, "number": 2}
        args = PerfAdapter().build_config(
            make_request(work_dir=tmp_path, perf=dict(perf)))["args"]
        assert args[args.index("--max-tokens") + 1] == "256"   # meta 定长兜底
        assert dataset_output_tokens(ds) == 256
        # 任务显式配置优先于 meta
        args = PerfAdapter().build_config(make_request(
            work_dir=tmp_path,
            perf={**perf, "max_tokens": [64, 256]}))["args"]
        mt = args.index("--max-tokens")
        assert args[mt + 1:mt + 3] == ["64", "256"]
        # 无 meta 文件 / meta 无 output_tokens → 不注入
        ds2 = tmp_path / "scene-2.jsonl"
        ds2.write_text(json.dumps({"input": "问二"}) + "\n", encoding="utf-8")
        args = PerfAdapter().build_config(make_request(
            work_dir=tmp_path, perf={**perf, "dataset": str(ds2)}))["args"]
        assert "--max-tokens" not in args
        assert dataset_output_tokens(ds2) is None


SUMMARY = {
    "Test Duration (s)": 14.55, "Concurrency": 4, "Total Requests": 8,
    "Success Requests": 8, "Failed Requests": 0, "Req Throughput (req/s)": 0.55,
    "Avg Latency (s)": 9.10, "Output Throughput (tok/s)": 8.8,
    "TTFT (ms)": 5591.59, "TPOT (ms)": 113.3, "ITL (ms)": 109.76,
    "Avg Input Tokens": 43.0, "Avg Output Tokens": 54.0,
}
PERCENTILE = [
    {"Percentiles": "50%", "Latency (s)": 10.92, "TTFT (ms)": 7405.51,
     "TPOT (ms)": 100.0, "ITL (ms)": 95.0},
    {"Percentiles": "90%", "Latency (s)": 13.01, "TTFT (ms)": 9000.0,
     "TPOT (ms)": 150.0, "ITL (ms)": 130.0},
    {"Percentiles": "95%", "Latency (s)": 14.55, "TTFT (ms)": 11042.56,
     "TPOT (ms)": 180.0, "ITL (ms)": 150.0},
    {"Percentiles": "99%", "Latency (s)": 15.5, "TTFT (ms)": 12000.0,
     "TPOT (ms)": 200.0, "ITL (ms)": 170.0},
]  # noqa: E501


class _SteppedFixtureBase:
    """两档阶梯 fixture 的宿主（供 TestCollect 复用）。"""

    def test_combined_stepped_across_levels(self, tmp_path):
        """多档 combined：档序偏移累加（档时长+5s 间隔），users 阶梯。"""
        import sqlite3

        def _mk_level(dirname: str, concurrency: int, rows):
            d = tmp_path / "perf_raw" / "m" / dirname
            d.mkdir(parents=True)
            (d / "benchmark_summary.json").write_text(json.dumps(dict(
                SUMMARY, Concurrency=concurrency, **{"Test Duration (s)": 10})),
                encoding="utf-8")
            conn = sqlite3.connect(d / "benchmark_data.db")
            conn.execute("CREATE TABLE result (start_time REAL, completed_time REAL,"
                         " latency REAL, first_chunk_latency REAL, success INT,"
                         " completion_tokens INT)")
            conn.executemany("INSERT INTO result VALUES (?,?,?,?,?,?)", rows)
            conn.commit()
            conn.close()

        _mk_level("parallel_1_number_4", 1,
                  [(0.0, 4.0, 1.0, 0.1, 1, 40), (1.0, 4.5, 1.2, 0.2, 1, 40)])
        _mk_level("parallel_4_number_4", 4,
                  [(0.0, 3.0, 0.8, 0.05, 1, 30), (1.0, 5.5, 1.4, 0.3, 1, 30)])
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        ts = json.loads((tmp_path / "timeseries.json").read_text(encoding="utf-8"))
        combined = ts["combined"]
        assert len(combined) == 4
        # 档 1：t 0~4.5（users=1）；档 2 偏移 = 档时长 10 + 档间 5 = 15 起（users=4）
        assert [p["users"] for p in combined] == [1, 1, 1, 4]
        t_l1 = [p["t"] for p in combined[:2]]
        t_l2 = [p["t"] for p in combined[2:]]
        assert t_l1 == sorted(t_l1) and t_l2 == sorted(t_l2)
        assert t_l2[0] >= 15.0                                # 偏移 = 10 + 5
        assert all(p["t"] < p2["t"] for p, p2 in
                   zip(combined, combined[1:], strict=False))               # 全程单调

        # 各档明细 series 仍保留（下钻用）
        assert {s["users"] for s in ts["series"]} == {1, 4}
        _ = result


class TestCollect:
    def _write_level(self, tmp_path, level_dir, summary, percentile=None):
        d = tmp_path / "perf_raw" / "m" / level_dir
        d.mkdir(parents=True)
        (d / "benchmark_summary.json").write_text(
            json.dumps(summary), encoding="utf-8")
        if percentile is not None:
            (d / "benchmark_percentile.json").write_text(
                json.dumps(percentile), encoding="utf-8")

    def test_metrics_rows_per_level(self, tmp_path):
        self._write_level(tmp_path, "parallel_4_number_8", SUMMARY, PERCENTILE)
        result = PerfAdapter().collect(make_request(
            work_dir=tmp_path,
            metric_thresholds={"ttft_ms": 5000}))
        by_metric = {r.metric: r for r in result.rows}
        assert all(r.dataset == "perf:c4" and r.count == 8 for r in result.rows)
        assert by_metric["ttft_ms"].value == pytest.approx(5591.59)
        assert by_metric["ttft_ms"].threshold == 5000
        assert by_metric["ttft_ms"].passed is False   # 5591.59 > 5000（越低越好）
        assert by_metric["latency_avg_ms"].value == pytest.approx(9100)
        assert by_metric["latency_p95_ms"].value == pytest.approx(14550)  # 秒→毫秒
        assert by_metric["ttft_p95_ms"].value == pytest.approx(11042.56)
        assert by_metric["tpot_p95_ms"].value == pytest.approx(180.0)
        assert by_metric["itl_p95_ms"].value == pytest.approx(150.0)
        # 多档位（分位行直接映射；秒→毫秒仅 Latency）
        assert by_metric["ttft_p50_ms"].value == pytest.approx(7405.51)
        assert by_metric["latency_p90_ms"].value == pytest.approx(13010)
        assert by_metric["latency_p99_ms"].value == pytest.approx(15500)
        assert by_metric["tpot_p90_ms"].value == pytest.approx(150.0)
        assert by_metric["itl_p99_ms"].value == pytest.approx(170.0)
        assert "latency_max_ms" not in by_metric   # 无逐请求 db → max 档跳过
        assert by_metric["qps"].value == pytest.approx(0.55)
        assert by_metric["output_tps"].value == pytest.approx(8.8)
        assert by_metric["avg_input_tokens"].value == pytest.approx(43.0)
        assert by_metric["avg_output_tokens"].value == pytest.approx(54.0)
        assert by_metric["error_rate"].value == 0.0
        assert by_metric["success_rate"].value == 1.0     # 成功率 = 1 − 错误率
        assert by_metric["tpot_ms"].passed is None        # 未配阈值无判定
        assert result.raw_score == {"perf:c4": 8.8}

    def test_error_rate_computed(self, tmp_path):
        bad = dict(SUMMARY, **{"Failed Requests": 2, "Success Requests": 6})
        self._write_level(tmp_path, "parallel_1_number_8", bad)
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        rows = {r.metric: r for r in result.rows}
        assert rows["error_rate"].value == pytest.approx(0.25)
        assert rows["success_rate"].value == pytest.approx(0.75)   # 成功率 = 1 − 错误率

    def test_collect_load_profile(self, tmp_path):
        """实际负载档案（perf.load / timeseries.load 双落）：档位与最大并发取自
        实际产出（档位目录名），配置被忽略/截断时如实反映实际执行形状。"""
        self._write_level(tmp_path, "parallel_4_number_8", dict(SUMMARY, Concurrency=4))
        self._write_level(tmp_path, "parallel_16_number_8", dict(SUMMARY, Concurrency=16))
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        load = result.perf["load"]
        assert load == {"axis": "parallel",
                        "levels": ["perf:c4", "perf:c16"],
                        "max_concurrency": 16}
        # 开环 QPS 档：axis=rate，并发无界不可知 → null（先清上一场景的档位产物）
        import shutil

        for d in (tmp_path / "perf_raw").glob("**/parallel_*"):
            shutil.rmtree(d)
        q = dict(SUMMARY, Concurrency=-1, **{"Request Rate (req/s)": 20})
        self._write_level(tmp_path, "parallel_-1_number_8", q)
        result = PerfAdapter().collect(make_request(
            work_dir=tmp_path, perf={"prompt": "p", "rate": 20, "number": 8}))
        load2 = result.perf["load"]
        assert load2["axis"] == "rate" and load2["max_concurrency"] is None
        assert load2["levels"] == ["perf:q20"]

    def test_collect_summary_avg_key_aliases(self, tmp_path):
        """新版引擎摘要键改名 Avg <指标>（test3 实踩）→ 旧名别名回填，
        ttft/tpot/itl_ms 均值档照常入库。"""
        renamed = {("Avg " + k) if k in ("TTFT (ms)", "TPOT (ms)", "ITL (ms)") else k: v
                   for k, v in SUMMARY.items()}
        self._write_level(tmp_path, "parallel_4_number_8", renamed, PERCENTILE)
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        by_metric = {r.metric: r for r in result.rows}
        assert by_metric["ttft_ms"].value == pytest.approx(5591.59)
        assert by_metric["tpot_ms"].value == pytest.approx(113.3)
        assert by_metric["itl_ms"].value == pytest.approx(109.76)

    def test_threshold_directions(self, tmp_path):
        """阈值方向：延迟/错误率越低越好（<=）；qps/output_tps 越高越好（>=）。"""
        self._write_level(tmp_path, "parallel_1_number_8", SUMMARY, PERCENTILE)
        result = PerfAdapter().collect(make_request(work_dir=tmp_path, metric_thresholds={
            "error_rate": 0.05,     # 0.0 <= 0.05 → PASS
            "ttft_ms": 6000,        # 5591.59 <= 6000 → PASS
            "latency_p95_ms": 1000,  # 14550 > 1000 → FAIL
            "qps": 1.0,             # 0.55 < 1.0 → FAIL（越高越好）
            "output_tps": 5.0,      # 8.8 >= 5.0 → PASS
            "success_rate": 0.99,   # 1.0 >= 0.99 → PASS（不在 LOWER_IS_BETTER → 越高越好）
        }))
        by_metric = {r.metric: r for r in result.rows}
        assert by_metric["error_rate"].passed is True
        assert by_metric["ttft_ms"].passed is True
        assert by_metric["latency_p95_ms"].passed is False
        assert by_metric["qps"].passed is False
        assert by_metric["output_tps"].passed is True
        assert by_metric["success_rate"].passed is True   # 越高越好（>=）
        assert by_metric["success_rate"].higher_is_better is True
        assert by_metric["ttft_ms"].higher_is_better is False
        assert by_metric["qps"].higher_is_better is True

    def test_missing_percentile_tolerated(self, tmp_path):
        self._write_level(tmp_path, "parallel_1_number_8", SUMMARY)   # 无分位文件
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        names = {r.metric for r in result.rows}
        assert "ttft_p95_ms" not in names and "ttft_ms" in names

    def test_max_metrics_from_per_request_db(self, tmp_path):
        """max 档从逐请求 benchmark_data.db 取（分位文件无 max 行，秒→毫秒）。"""
        import sqlite3

        self._write_level(tmp_path, "parallel_1_number_8", SUMMARY, PERCENTILE)
        d = tmp_path / "perf_raw" / "m" / "parallel_1_number_8"
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute(
            "CREATE TABLE result (completed_time REAL, latency REAL,"
            " first_chunk_latency REAL, success INT, completion_tokens INT,"
            " time_per_output_token REAL, inter_token_latencies TEXT)")
        conn.executemany("INSERT INTO result VALUES (?,?,?,?,?,?,?)", [
            (0.0, 1.0, 0.1, 1, 40, 0.02, json.dumps([0.02, 0.03])),
            (1.0, 2.5, 0.4, 1, 40, 0.05, json.dumps([0.05, 0.04])),
            (2.0, 9.0, 0.8, 1, 40, 0.09, json.dumps([0.09, 0.06])),
        ])
        conn.commit()
        conn.close()
        result = PerfAdapter().collect(make_request(work_dir=tmp_path))
        by_metric = {r.metric: r for r in result.rows}
        assert by_metric["latency_max_ms"].value == pytest.approx(9000.0)
        assert by_metric["ttft_max_ms"].value == pytest.approx(800.0)
        assert by_metric["tpot_max_ms"].value == pytest.approx(90.0)
        assert by_metric["itl_max_ms"].value == pytest.approx(90.0)

    def test_no_output_raises(self, tmp_path):
        with pytest.raises(RuntimeError, match="压测产出"):
            PerfAdapter().collect(make_request(work_dir=tmp_path))

    def test_collect_db_fallback_partial_level(self, tmp_path):
        """强制停止截断档（有逐请求库无 summary json）→ 按库兜底合成：
        已完成请求计入统计，_stop 标记截断档位；summary+db 并存的完整档不受影响。"""
        import sqlite3

        self._write_level(tmp_path, "parallel_4_number_8", SUMMARY, PERCENTILE)
        d = tmp_path / "perf_raw" / "m" / "parallel_16_number_16"   # 截断档：仅 db
        d.mkdir(parents=True)
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute(
            "CREATE TABLE result (start_time REAL, completed_time REAL,"
            " latency REAL, first_chunk_latency REAL, success INT,"
            " completion_tokens INT, prompt_tokens INT,"
            " time_per_output_token REAL, inter_token_latencies TEXT)")
        conn.executemany("INSERT INTO result VALUES (?,?,?,?,?,?,?,?,?)", [
            (0.0, 2.0, 1.0, 0.1, 1, 40, 20, 0.02, json.dumps([0.02, 0.03])),
            (0.1, 2.5, 2.5, 0.4, 1, 40, 20, 0.05, json.dumps([0.05, 0.04])),
            (0.2, 3.0, None, None, 0, None, 20, None, None),   # 失败请求
        ])
        conn.commit()
        conn.close()
        stop_info = {"how": "force", "stop_requested": True, "graceful": False}
        result = PerfAdapter().collect(make_request(work_dir=tmp_path),
                                       stop_info=stop_info)
        by_metric = {r.metric: r for r in result.rows if r.dataset == "perf:c16"}
        assert by_metric["qps"].count == 3                # 已完成 3 条（含失败）
        assert by_metric["error_rate"].value == pytest.approx(1 / 3)
        assert by_metric["ttft_ms"].value == pytest.approx((100 + 400) / 2)
        assert by_metric["qps"].value == pytest.approx(2 / 3.0)   # span 3.0s，成功 2 条
        assert result.perf["_stop"]["truncated_levels"] == ["perf:c16"]
        assert result.perf["_stop"]["how"] == "force"

    def test_collect_db_fallback_zero_rows_skipped(self, tmp_path):
        """截断档库存在但 0 行（无任何请求完成）→ 跳过不产空档。"""
        import sqlite3

        d = tmp_path / "perf_raw" / "m" / "parallel_16_number_16"
        d.mkdir(parents=True)
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute("CREATE TABLE result (start_time REAL)")
        conn.commit()
        conn.close()
        with pytest.raises(RuntimeError, match="压测产出"):
            PerfAdapter().collect(make_request(work_dir=tmp_path))


class TestStopWrapper:
    """协停 wrapper 纯函数：stop 文件解析与时钟跳变（不导入 evalscope）。"""

    def test_load_stop_request(self, tmp_path):
        from aite.tools.perf_wrapper import load_stop_request

        f = tmp_path / "stop.json"
        assert load_stop_request(str(f)) is None          # 不存在
        f.write_text('{"mode": "graceful"}', encoding="utf-8")
        assert load_stop_request(str(f)) == {"mode": "graceful"}
        f.write_text("{截断", encoding="utf-8")
        assert load_stop_request(str(f)) is None          # 写盘中途

    def test_trigger_stop_jumps_clocks(self):
        import time as time_mod

        import aite.tools.perf_wrapper as pw

        pw.STATE["requested"] = False
        clocks = [pw.StopClock(), pw.StopClock()]
        pw.STATE["clocks"] = clocks
        assert all(c.jump == 0.0 for c in clocks)
        assert abs(clocks[0].perf_counter() - time_mod.perf_counter()) < 0.1
        pw.trigger_stop()
        assert clocks[0].perf_counter() > time_mod.perf_counter() + 1e5
        pw.trigger_stop()                                  # 幂等
        pw.STATE["requested"] = False
        pw.STATE["clocks"] = []

    def test_duration_sentinel_relationship(self):
        """哨兵时长必须小于时钟跳变量（跳变后能命中 start+哨兵 的 deadline）。"""
        from aite.tools.perf_wrapper import DURATION_SENTINEL_S, STOP_CLOCK_JUMP_S

        assert DURATION_SENTINEL_S < STOP_CLOCK_JUMP_S


class _FakePerfHandler(BaseHTTPRequestHandler):
    """最小 OpenAI 兼容端点（含 usage），供 evalscope perf 离线端到端。"""

    def do_POST(self):
        body = json.dumps({
            "choices": [{"message": {"content": "hello world"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


async def test_run_offline_end_to_end(tmp_path):
    """fake 端点跑通 evalscope perf 子进程全链路：执行→产出→collect 指标行。"""
    import shutil

    if shutil.which("evalscope") is None:      # pragma: no cover - 环境守卫
        pytest.skip("evalscope CLI 不可用")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakePerfHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        req = make_request(
            work_dir=tmp_path,
            target={"type": "openai_compatible",
                    "base_url": f"http://127.0.0.1:{server.server_address[1]}/v1",
                    "model": "fake-model"},
            perf={"prompt": "hi", "parallel": [1], "number": 2,
                  "max_tokens": 8, "stream": False, "no_test_connection": True},
            metric_thresholds={"qps": 0.0})
        result = await PerfAdapter().run(req)
    finally:
        server.shutdown()
    rows = {(r.dataset, r.metric): r for r in result.rows}
    assert ("perf:c1", "qps") in rows
    assert rows[("perf:c1", "qps")].passed is True   # 阈值 0 恒过，链路判定可用
    assert (tmp_path / "logs" / "perf.log").is_file()


async def test_run_dataset_load_end_to_end(tmp_path):
    """数据集负载端到端：jsonl 导出 → evalscope custom 数据集逐条取用。"""
    import shutil

    if shutil.which("evalscope") is None:      # pragma: no cover - 环境守卫
        pytest.skip("evalscope CLI 不可用")
    ds = tmp_path / "ds.jsonl"
    ds.write_text("\n".join(
        json.dumps({"id": i, "question": f"问题 {i}"}) for i in range(1, 4)) + "\n",
        encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakePerfHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        req = make_request(
            work_dir=tmp_path,
            target={"type": "openai_compatible",
                    "base_url": f"http://127.0.0.1:{server.server_address[1]}/v1",
                    "model": "fake-model"},
            perf={"dataset": str(ds), "mode": "baseline",
                  "baseline": {"parallel": 2}, "number": 3, "stream": False,
                  "no_test_connection": True},
            metric_thresholds={"error_rate": 0.0})
        result = await PerfAdapter().run(req)
    finally:
        server.shutdown()
    exported = (tmp_path / "load" / "prompts.txt").read_text(encoding="utf-8")
    assert exported.splitlines() == ["问题 1", "问题 2", "问题 3"]   # 导出落盘
    rows = {(r.dataset, r.metric): r for r in result.rows}
    assert rows[("perf:c2", "error_rate")].passed is True


async def test_run_probe_mode_end_to_end(tmp_path):
    """摸高模式端到端：SLA 自动搜索产出 sla_summary + 各档指标行。"""
    import shutil

    if shutil.which("evalscope") is None:      # pragma: no cover - 环境守卫
        pytest.skip("evalscope CLI 不可用")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakePerfHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        req = make_request(
            work_dir=tmp_path,
            target={"type": "openai_compatible",
                    "base_url": f"http://127.0.0.1:{server.server_address[1]}/v1",
                    "model": "fake-model"},
            perf={"prompt": "hi", "mode": "probe",
                  "probe": {"max_parallel": 4, "sla": {"avg_ttft": 60000},
                            "runs": 1},
                  "stream": False, "no_test_connection": True})
        result = await PerfAdapter().run(req)
    finally:
        server.shutdown()
    assert result.rows, "摸高模式应产出指标行（各搜索档）"
    assert any("sla_summary.json" in name for name in result.report_files)


def _mk_resp_cache_level(tmp_path, with_timeline=True):
    """单档 fixture：3 成功 + 1 失败（HTTP 429）+ workload_timeline 缓存累计。

    桶 0（0-5s）= 2 成功 1 失败、桶 1（5-10s）= 1 成功；timeline 四点累计
    值按请求差分后桶 0 缓存命中率 3.0%、桶 1 = 20.0%（Δcached/Δprompt）。"""
    import base64
    import pickle
    import sqlite3

    d = tmp_path / "perf_raw" / "m" / "parallel_4_number_4"
    d.mkdir(parents=True)
    (d / "benchmark_summary.json").write_text(json.dumps(SUMMARY), encoding="utf-8")
    conn = sqlite3.connect(d / "benchmark_data.db")
    conn.execute("CREATE TABLE result (start_time REAL, completed_time REAL,"
                 " latency REAL, first_chunk_latency REAL, success INT,"
                 " completion_tokens INT, time_per_output_token REAL,"
                 " inter_token_latencies TEXT, response_messages TEXT)")
    fail_msg = base64.b64encode(pickle.dumps([{"status_code": 429}])).decode()
    conn.executemany(
        "INSERT INTO result VALUES (?,?,?,?,?,?,?,?,?)",
        [(0.0, 1.0, 1.0, 0.1, 1, 50, 0.012, "[10,20]", None),
         (1.0, 3.0, 2.0, 0.3, 1, 60, 0.014, "[30,40]", None),
         (2.0, 4.0, None, None, 0, 0, None, None, fail_msg),
         (6.0, 7.0, 1.5, 0.2, 1, 40, 0.013, "[50]", None)])
    conn.commit()
    conn.close()
    if with_timeline:
        (d / "workload_timeline.json").write_text(json.dumps({
            "wall_start": 100.0,
            "points": [
                {"t": 41.0, "cum_completion": 50,
                 "cum_new_prompt": 475, "cum_cached_prompt": 25},
                {"t": 43.0, "cum_completion": 110,
                 "cum_new_prompt": 955, "cum_cached_prompt": 45},
                {"t": 44.0, "cum_completion": 110,
                 "cum_new_prompt": 1455, "cum_cached_prompt": 45},
                {"t": 47.0, "cum_completion": 150,
                 "cum_new_prompt": 1855, "cum_cached_prompt": 145},
            ]}), encoding="utf-8")


class TestRespCacheSeries:
    def test_resp_codes_and_cache_hit(self, tmp_path):
        """时序点补响应码/缓存命中率：resp_codes 按码计数、cache_hit 桶内差分。"""
        _mk_resp_cache_level(tmp_path)
        PerfAdapter().collect(make_request(work_dir=tmp_path))
        data = json.loads((tmp_path / "timeseries.json").read_text(encoding="utf-8"))
        assert data["version"] == 3
        b0, b1 = data["series"][0]["points"]
        assert b0["resp_ok"] == 2 and b0["errors"] == 1
        assert b0["resp_codes"] == {"200": 2, "429": 1}
        assert b1["resp_ok"] == 1 and b1["resp_codes"] == {"200": 1}
        assert b0["cache_hit"] == pytest.approx(3.0)
        assert b1["cache_hit"] == pytest.approx(20.0)
        # combined 同形（前端只读 combined）
        c0 = data["combined"][0]
        assert c0["resp_codes"] == {"200": 2, "429": 1}
        assert c0["cache_hit"] == pytest.approx(3.0)

    def test_cache_hit_none_without_timeline(self, tmp_path):
        """无 workload_timeline.json（老版引擎）→ cache_hit 全 None，响应码照常。"""
        _mk_resp_cache_level(tmp_path, with_timeline=False)
        PerfAdapter().collect(make_request(work_dir=tmp_path))
        data = json.loads((tmp_path / "timeseries.json").read_text(encoding="utf-8"))
        assert all(p["cache_hit"] is None for p in data["combined"])
        assert data["combined"][0]["resp_codes"] == {"200": 2, "429": 1}


class TestTimeseriesRebuild:
    def test_rebuild_restores_v2_keys(self, tmp_path):
        """v1 产物（无新键）→ rebuild_timeseries 重算回写；ts 按序复用不重估。"""
        _mk_resp_cache_level(tmp_path)
        PerfAdapter().collect(make_request(work_dir=tmp_path))
        ts_path = tmp_path / "timeseries.json"
        v1 = json.loads(ts_path.read_text(encoding="utf-8"))
        old_ts = [p["ts"] for p in v1["combined"]]
        for p in v1["combined"]:
            p.pop("resp_ok", None)
            p.pop("cache_hit", None)
            p.pop("resp_codes", None)
        v1.pop("version", None)
        v1["load"] = {"axis": "parallel", "levels": ["perf:c2"], "max_concurrency": 2}
        ts_path.write_text(json.dumps(v1, ensure_ascii=False), encoding="utf-8")
        data = rebuild_timeseries(tmp_path, 5.0)
        assert data is not None and data["version"] == 3
        assert data["combined"][0]["resp_codes"] == {"200": 2, "429": 1}
        assert data["combined"][0]["cache_hit"] == pytest.approx(3.0)
        assert [p["ts"] for p in data["combined"]] == old_ts
        assert data["summaries"] == v1["summaries"]
        assert data["load"] == v1["load"]   # 负载档案原样保留（自愈重建不丢新键）
        assert json.loads(ts_path.read_text(encoding="utf-8"))["version"] == 3

    def test_rebuild_merges_missing_mean_rows(self, tmp_path):
        """v2 产物（上游键改名致 ttft/tpot/itl_ms 行整族缺失，test3 实踩）→
        读时重建补逐档与 overall 均值行；已有行原样保留（只增不改）。"""
        _mk_resp_cache_level(tmp_path)
        PerfAdapter().collect(make_request(work_dir=tmp_path))
        ts_path = tmp_path / "timeseries.json"
        v2 = json.loads(ts_path.read_text(encoding="utf-8"))
        v2["version"] = 2
        v2["summaries"] = [r for r in v2["summaries"]
                           if r["metric"] not in ("ttft_ms", "tpot_ms", "itl_ms")]
        n_before = len(v2["summaries"])
        ts_path.write_text(json.dumps(v2, ensure_ascii=False), encoding="utf-8")
        data = rebuild_timeseries(tmp_path, 5.0)
        assert data is not None and data["version"] == 3
        sums = data["summaries"]
        assert len(sums) == n_before + 6        # 逐档 3 行 + overall 3 行
        ov = {r["metric"]: r for r in sums if r["dataset"] is None}
        assert ov["ttft_ms"]["value"] == pytest.approx(5591.59)   # 产物摘要原值
        assert ov["ttft_ms"]["threshold"] is None and ov["ttft_ms"]["passed"] is None
        lv = {r["metric"]: r for r in sums if r["dataset"] == "perf:c4"}
        assert lv["tpot_ms"]["value"] == pytest.approx(113.3)
        assert lv["itl_ms"]["count"] == 8

    def test_rebuild_returns_none_without_artifacts(self, tmp_path):
        """原始产物已删 → None（读路径保留旧文件）。"""
        (tmp_path / "timeseries.json").write_text(
            json.dumps({"engine": "evalscope-perf"}), encoding="utf-8")
        assert rebuild_timeseries(tmp_path, 5.0) is None

    def test_loader_selfheals_v1_and_skips_unrepairable(self, tmp_path):
        """load_run_timeseries：v1 evalscope 产物读时重建；locust 旧产物同样
        自愈（locust_raw jsonl 在），无原始产物则原样返回。"""
        from aite.service.web_service import load_run_timeseries

        _mk_resp_cache_level(tmp_path)
        PerfAdapter().collect(make_request(work_dir=tmp_path))
        ts_path = tmp_path / "timeseries.json"
        v1 = json.loads(ts_path.read_text(encoding="utf-8"))
        v1.pop("version", None)
        for p in v1["combined"]:
            p.pop("resp_ok", None)
            p.pop("cache_hit", None)
            p.pop("resp_codes", None)
        ts_path.write_text(json.dumps(v1, ensure_ascii=False), encoding="utf-8")
        data = load_run_timeseries({"details": {"work_dir": str(tmp_path)}})
        assert data["version"] == 3
        assert data["combined"][0]["resp_codes"] == {"200": 2, "429": 1}

        # locust 旧产物自愈：有 jsonl → 重算点补响应码/缓存命中率（旧记录无
        # cached_tokens → 命中率缺测 None）
        loc = tmp_path / "loc"
        loc.mkdir()
        (loc / "locust_raw").mkdir()
        (loc / "locust_raw" / "locust_u4_metrics.jsonl").write_text(
            "\n".join(json.dumps(r) for r in (
                {"t": 100.0, "ok": 1, "tokens": 8.0, "prompt_tokens": 10.0},
                {"t": 100.5, "ok": 0, "error": "HTTP 429"})) + "\n",
            encoding="utf-8")
        (loc / "timeseries.json").write_text(
            json.dumps({"engine": "locust", "combined": []}), encoding="utf-8")
        got = load_run_timeseries({"details": {"work_dir": str(loc)}})
        assert got["combined"][0]["resp_codes"] == {"200": 1, "429": 1}
        assert got["combined"][0]["cache_hit"] is None

        # locust 无原始产物（jsonl 全无）→ 原样返回（读路径记忆跳过）
        locdead = tmp_path / "locdead"
        locdead.mkdir()
        (locdead / "timeseries.json").write_text(
            json.dumps({"engine": "locust", "combined": []}), encoding="utf-8")
        raw_loc = load_run_timeseries({"details": {"work_dir": str(locdead)}})
        assert raw_loc == {"engine": "locust", "combined": []}

        # 原始产物已删（无 perf_raw）→ 原数据原样返回（读路径记忆跳过）
        dead = tmp_path / "dead"
        dead.mkdir()
        raw = {"engine": "evalscope-perf", "combined": []}
        (dead / "timeseries.json").write_text(json.dumps(raw), encoding="utf-8")
        got = load_run_timeseries({"details": {"work_dir": str(dead)}})
        assert got == raw


class TestPartialTimeseries:
    """运行中部分时序（实时曲线）：逐请求 db 现算 + 读路径 running 态降级。"""

    @staticmethod
    def _mk_running_level(tmp_path):
        """db-only 档（运行中形态：evalscope 子进程流式写库，summary 未收口）。"""
        import sqlite3

        d = tmp_path / "perf_raw" / "m" / "parallel_16_number_16"
        d.mkdir(parents=True)
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute(
            "CREATE TABLE result (start_time REAL, completed_time REAL,"
            " latency REAL, first_chunk_latency REAL, success INT,"
            " completion_tokens INT, prompt_tokens INT,"
            " time_per_output_token REAL, inter_token_latencies TEXT)")
        conn.executemany("INSERT INTO result VALUES (?,?,?,?,?,?,?,?,?)", [
            (0.0, 2.0, 1.0, 0.1, 1, 40, 20, 0.02, json.dumps([0.02, 0.03])),
            (0.1, 2.5, 2.5, 0.4, 1, 40, 20, 0.05, json.dumps([0.05, 0.04])),
            (0.2, 3.0, None, None, 0, None, 20, None, None),   # 失败请求
        ])
        conn.commit()
        conn.close()

    def test_partial_timeseries_from_db(self, tmp_path):
        from aite.tools.perf_adapter import partial_timeseries

        self._mk_running_level(tmp_path)
        data = partial_timeseries(tmp_path, 5.0)
        assert data is not None and data["partial"] is True
        assert data["version"] == 3 and data["engine"] == "evalscope-perf"
        assert data["series"][0]["label"] == "perf:c16"
        assert data["series"][0]["users"] == 16
        # combined 同源拼接（全场重定基）+ ts 墙钟换算（epoch 基准 = now - max_raw - 1）
        assert len(data["combined"]) == len(data["series"][0]["points"])
        pt = data["combined"][0]
        assert pt["users"] == 16 and pt["ts"] > 0
        # 桶点统计口径：0-5s 桶 3 条（含 1 失败），rps = 桶内完成数 / 桶时长
        assert pt["errors"] == 1 and pt["resp_ok"] == 2
        assert pt["rps"] == pytest.approx(3 / 5.0)
        # summaries：overall（count 加权）在前 + 逐档行，threshold/passed 全 None
        # （阈值语义收口才判）；单档任务 overall 值与档值一致
        by_metric = {r["metric"]: r for r in data["summaries"]
                     if r["dataset"] == "perf:c16"}
        overall = {r["metric"]: r for r in data["summaries"]
                   if r["dataset"] is None}
        assert overall and all(r["threshold"] is None and r["passed"] is None
                               for r in data["summaries"])
        # db 兜底档现算分位（fixture 两 ok 值 100/400ms：p50=250 线性插值中点、
        # p99=397、max=400 取逐请求 db；overall 同值）
        assert overall["ttft_ms"]["value"] == pytest.approx((100 + 400) / 2)
        assert overall["ttft_p50_ms"]["value"] == pytest.approx(250.0)
        assert overall["ttft_p99_ms"]["value"] == pytest.approx(397.0)
        assert overall["ttft_max_ms"]["value"] == pytest.approx(400.0)
        assert overall["ttft_p50_ms"]["count"] == 3
        assert by_metric["ttft_p50_ms"]["value"] == pytest.approx(250.0)
        assert by_metric["qps"]["count"] == 3
        assert by_metric["qps"]["threshold"] is None
        assert by_metric["qps"]["passed"] is None
        # 失败请求计 errors（与终态同键 failed）
        assert data["errors"] == [{"key": "failed", "count": 1}]

    def test_partial_timeseries_zero_row_db_skipped(self, tmp_path):
        """0 行库（无任何请求完成）档位跳过，有数据的档照常产出部分时序。"""
        import sqlite3

        from aite.tools.perf_adapter import partial_timeseries

        self._mk_running_level(tmp_path)
        d = tmp_path / "perf_raw" / "m" / "parallel_1_number_1"
        d.mkdir(parents=True)
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute("CREATE TABLE result (start_time REAL)")
        conn.commit()
        conn.close()
        data = partial_timeseries(tmp_path, 5.0)
        assert data is not None
        assert [s["label"] for s in data["series"]] == ["perf:c16"]

    def test_loader_partial_only_when_running(self, tmp_path):
        """load_run_timeseries：running → partial 降级；终态缺产物保持 None
        （404 语义不变）；bucket_seconds 从 run.config.perf 取。"""
        from aite.service.web_service import load_run_timeseries

        self._mk_running_level(tmp_path)
        run = {"status": "running", "details": {"work_dir": str(tmp_path)}}
        data = load_run_timeseries(run)
        assert data is not None and data["partial"] is True
        assert load_run_timeseries({**run, "status": "succeeded"}) is None
        assert load_run_timeseries({**run, "status": "error"}) is None
        run_cfg = {**run, "config": {"perf": {"bucket_seconds": 10}}}
        data10 = load_run_timeseries(run_cfg)
        assert data10 is not None and data10["bucket_seconds"] == 10.0


class TestPartialTsIncrementalCache:
    """运行中部分时序增量缓存（2026-11-28）：签名命中零拷贝、rowid 水位增量
    折叠与全量管线逐字段等价、乱序行/缓存损坏自动回退全量。"""

    @staticmethod
    def _mk_db(tmp_path, rows):
        """db-only 档追加行（运行中形态）；rows = [(completed, latency, ok, tok)]。"""
        import sqlite3

        d = tmp_path / "perf_raw" / "m" / "parallel_16_number_1000000"
        d.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS result (start_time REAL,"
            " completed_time REAL, latency REAL, first_chunk_latency REAL,"
            " success INT, completion_tokens INT, prompt_tokens INT,"
            " time_per_output_token REAL, inter_token_latencies TEXT)")
        conn.executemany("INSERT INTO result VALUES (?,?,?,?,?,?,?,?,?)", [
            (0.0, c, lat, 0.1 if ok else None, 1 if ok else 0, tok, 20,
             0.02, json.dumps([0.02, 0.03]) if ok else None)
            for c, lat, ok, tok in rows])
        conn.commit()
        conn.close()

    @staticmethod
    def _strip_ts(data):
        """去 ts 只比统计内容（ts 每次响应按当前时刻重锚，本就不同）。"""
        return [{k: v for k, v in pt.items() if k != "ts"}
                for s in data["series"] for pt in s["points"]]

    def test_incremental_equals_full(self, tmp_path):
        """水位增量折叠结果与删缓存后的全量重算逐字段等价；已冻结桶跨轮询
        原样保留（不重算）。"""
        from aite.tools.perf_adapter import partial_timeseries

        self._mk_db(tmp_path, [(float(i), 0.5 + i * 0.01, True, 40)
                               for i in range(8)])
        p1 = partial_timeseries(tmp_path, 5.0)
        assert p1 is not None and len(p1["combined"]) == 2   # 0-5s / 5-10s 桶
        self._mk_db(tmp_path, [(10.0 + i, 1.0 + i * 0.01, True, 40)
                               for i in range(6)])
        p2 = partial_timeseries(tmp_path, 5.0)
        assert p2 is not None and len(p2["combined"]) == 4   # 追加 10-15s 两桶
        (tmp_path / "timeseries_partial_cache.json").unlink()
        full = partial_timeseries(tmp_path, 5.0)
        assert full is not None
        assert self._strip_ts(p2) == self._strip_ts(full)
        assert self._strip_ts(p1)[0] == self._strip_ts(p2)[0]   # 冻结桶不变

    def test_signature_hit_skips_db(self, tmp_path, monkeypatch):
        """签名命中（引擎无新提交）→ 缓存响应重建，零拷贝零查询。"""
        from aite.tools import perf_adapter
        from aite.tools.perf_adapter import partial_timeseries

        self._mk_db(tmp_path, [(float(i), 0.5, True, 40) for i in range(4)])
        first = partial_timeseries(tmp_path, 5.0)
        assert first is not None

        def _boom(*_a, **_k):
            raise AssertionError("签名命中路径不应打开任何 db")

        monkeypatch.setattr(perf_adapter, "_open_db_readable", _boom)
        again = partial_timeseries(tmp_path, 5.0)
        assert again is not None and again["partial"] is True
        assert self._strip_ts(again) == self._strip_ts(first)
        assert len(again["combined"]) == len(first["combined"])

    def test_corrupt_cache_falls_back_full(self, tmp_path):
        """缓存文件损坏 → 自动全量重算，结果照常正确（纯加速层语义）。"""
        from aite.tools.perf_adapter import partial_timeseries

        self._mk_db(tmp_path, [(float(i), 0.5, True, 40) for i in range(4)])
        assert partial_timeseries(tmp_path, 5.0) is not None
        (tmp_path / "timeseries_partial_cache.json").write_text(
            "{corrupt", encoding="utf-8")
        data = partial_timeseries(tmp_path, 5.0)
        assert data is not None
        assert len(data["series"][0]["points"]) == 1
        assert data["series"][0]["points"][0]["errors"] == 0

    def test_out_of_order_row_falls_back(self, tmp_path):
        """rowid 序 ≠ 完成序（乱序行）→ 折叠异常检测，整档回退全量，结果与
        全量重算一致（宁缺毋错）。"""
        from aite.tools.perf_adapter import partial_timeseries

        self._mk_db(tmp_path, [(float(i), 0.5, True, 40) for i in range(6)])
        assert partial_timeseries(tmp_path, 5.0) is not None
        self._mk_db(tmp_path, [(1.2, 0.5, True, 40)])   # 完成时刻倒序追加
        data = partial_timeseries(tmp_path, 5.0)
        assert data is not None
        (tmp_path / "timeseries_partial_cache.json").unlink()
        full = partial_timeseries(tmp_path, 5.0)
        assert full is not None
        assert self._strip_ts(data) == self._strip_ts(full)


class TestLiveDbSnapshot:
    """运行中读库不阻塞上游写者（2026-11-27 长稳 test1 实踩回归）。

    上游 evalscope 写者 rollback journal + 默认 5s busy 超时：详情页轮询的
    运行中读库若 mode=ro 直开，语句活跃期持 SHARED 锁即可卡死其 commit
    （35 分钟 run 整场报废）。live 读路径必须快照拷贝打开（纯文件 IO 不取
    sqlite 锁）——源库被写者独占时轮询照常出数、耗时不受 sqlite 锁等待拖累。"""

    def test_partial_reads_never_block_writer(self, tmp_path):
        """源库被写者独占事务持锁时，partial 读照常出数且不等 sqlite 锁。"""
        import sqlite3
        import time

        from aite.tools.perf_adapter import partial_timeseries

        TestPartialTimeseries._mk_running_level(tmp_path)
        db = tmp_path / "perf_raw" / "m" / "parallel_16_number_16" \
            / "benchmark_data.db"
        # 仿 evalscope 写者：独占事务在途（rollback journal 热文件形态），
        # 在途未提交行不得计入快照读数
        writer = sqlite3.connect(db, timeout=5)
        writer.execute("BEGIN EXCLUSIVE")
        writer.execute(
            "INSERT INTO result VALUES (?,?,?,?,?,?,?,?,?)",
            (10.0, 12.0, 1.0, 0.1, 1, 40, 20, 0.02, json.dumps([0.02])))
        try:
            t0 = time.perf_counter()
            data = partial_timeseries(tmp_path, 5.0)
            elapsed = time.perf_counter() - t0
            assert data is not None and data["partial"] is True
            # 旧实现 ro 探针等满 5s busy 超时再拷贝回退，三次读库 ≥15s；
            # 快照路径不等锁（接线断了同样落红——live 未传到读函数就走 ro）
            assert elapsed < 5.0
            assert data["errors"] == [{"key": "failed", "count": 1}]
        finally:
            writer.rollback()
            writer.close()


class TestDbSalvage:
    """强停兜底链路回归（2026-11-27 长稳 test1 实踩）：逐请求库热日志恢复 +
    db-commit-interval 压间隔 + 产出为空口径。

    上游 metrics_consumer 按 db_commit_interval（缺省 1000）批量 commit，
    强停杀树时若已提交行数为 0，兜底合成无料可捞；遗留热日志还会让 mode=ro
    直接打不开（attempt to write a readonly database）。子进程 os._exit
    模拟杀树现场：连接不 close、尾批事务不提交，热日志原样遗留。
    """

    _SCHEMA = ("CREATE TABLE result(latency REAL, first_chunk_latency REAL,"
               " time_per_output_token REAL, inter_token_latencies TEXT,"
               " prompt_tokens INTEGER, completion_tokens INTEGER,"
               " success INTEGER, start_time REAL, completed_time REAL)")
    _ROW = ("INSERT INTO result VALUES (0.5, 0.05, 0.02, '[0.02,0.03]',"
            " 10, 20, 1, 1000.0, 1001.0)")

    @staticmethod
    def _run_hot_journal_child(db: Path, committed: int, tail: int) -> None:
        """子进程建表 → 提交 committed 行 → 再插 tail 行不提交 → os._exit(0)，
        连接不 close。cache_size 压到 2 页 + 多行尾批：小事务不触发缓存溢出
        不会落盘 journal 头部（文件存在但非「热」，ro 照常读）——多行才能
        稳定复现真实强停现场的有效热日志。"""
        stmts = [
            "import os, sqlite3, sys",
            "con = sqlite3.connect(sys.argv[1])",
            "con.execute('PRAGMA cache_size = 2')",
            f"con.execute({TestDbSalvage._SCHEMA!r})",
            f"for _ in range({committed}):",
            f"    con.execute({TestDbSalvage._ROW!r}); con.commit()",
            f"for _ in range({tail}):",
            f"    con.execute({TestDbSalvage._ROW!r})",
            "os._exit(0)",
        ]
        subprocess.run([sys.executable, "-c", "\n".join(stmts), str(db)],
                       check=True)

    def test_hot_journal_recovers_committed_rows(self, tmp_path):
        """热日志让 mode=ro 打不开 → 拷贝副本可写回滚恢复，已提交行可读，
        原库与热日志文件原样不动。"""
        db = tmp_path / "benchmark_data.db"
        self._run_hot_journal_child(db, committed=2, tail=200)
        assert Path(f"{db}-journal").exists()   # 前置：热日志确实遗留
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        with pytest.raises(sqlite3.OperationalError):
            con.execute("SELECT COUNT(*) FROM result").fetchone()
        con.close()
        opened = _open_db_readable(db)
        assert opened is not None
        conn, tmp_dir = opened
        try:
            n = conn.execute("SELECT COUNT(*) FROM result").fetchone()[0]
            assert n == 2
        finally:
            conn.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        assert Path(f"{db}-journal").exists()   # 恢复只动副本，原库不回写
        summary, pct_rows = _db_level_stats(db)
        assert summary is not None
        assert summary["Total Requests"] == 2
        assert summary["Failed Requests"] == 0
        # 分位同批现算（_ROW：latency 0.5s / ttft 0.05s，两行全等）
        assert pct_rows["50%"]["Latency (s)"] == pytest.approx(0.5)
        assert pct_rows["50%"]["TTFT (ms)"] == pytest.approx(50.0)

    def test_uncommitted_only_reports_clear_error(self, tmp_path):
        """强停过早（0 已提交行）：库在但无统计料 → 明确口径而非泛化报错。"""
        db = tmp_path / "benchmark_data.db"
        self._run_hot_journal_child(db, committed=0, tail=10)
        with pytest.raises(RuntimeError) as ei:
            _group_summaries(tmp_path)
        assert "无已提交请求行" in str(ei.value)

    def test_synthesis_from_committed_db(self, tmp_path):
        """无 summary json、库有已提交行 → 兜底合成档位（perf:c10 + _partial）。"""
        level = tmp_path / "parallel_10_number_1000000"
        level.mkdir()
        db = level / "benchmark_data.db"
        con = sqlite3.connect(db)
        con.execute(self._SCHEMA)
        for _ in range(3):
            con.execute(self._ROW)
        con.commit()
        con.close()
        grouped, partial = _group_summaries(tmp_path)
        assert partial == ["perf:c10"]
        data = grouped["perf:c10"][0][0]
        assert data["Total Requests"] == 3
        assert data["_partial"] is True


class TestStopNoOutput:
    """主动终止空产出收口（owner 2026-11-27：白跑不能挂「失败」）：
    停止/预算终止 + 空产出时 collect 吞掉 _group_summaries 的空产出
    RuntimeError，落 _stop.empty 标记空手收口；自然退出空产出仍判失败。"""

    def test_stopped_empty_collects_as_stop(self, tmp_path):
        req = make_request(work_dir=tmp_path)
        res = PerfAdapter().collect(req, stop_info={
            "how": "force", "stop_requested": True, "graceful": False,
            "reason": "排空在途超 600s 未返回（服务端挂死），升级强制停止"})
        assert res.rows == []
        assert res.perf["_stop"]["empty"] is True
        assert res.perf["_stop"]["truncated_levels"] == []
        assert res.perf["_stop"]["how"] == "force"

    def test_natural_exit_empty_still_fails(self, tmp_path):
        req = make_request(work_dir=tmp_path)
        with pytest.raises(RuntimeError):
            PerfAdapter().collect(req)

    def test_terminated_timeout_empty_marked(self, tmp_path):
        req = make_request(work_dir=tmp_path)
        res = PerfAdapter().collect(req, terminated=True)
        assert res.rows == []
        assert res.perf["_stop"]["empty"] is True
        assert res.perf["_stop"]["truncated_levels"] == []


class TestRequestTrace:
    """每请求留痕（打码 + request_id）：db 导出、坏数据容忍、过滤分页、
    web_service 布局路由（运行中不可查 / 旧产物读路径自愈）。"""

    @staticmethod
    def _mk_level(tmp_path, rows):
        d = tmp_path / "perf_raw" / "m" / "parallel_4_number_4"
        d.mkdir(parents=True)
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute(
            "CREATE TABLE result (request TEXT, start_time REAL,"
            " inter_token_latencies TEXT, success INT, response_messages TEXT,"
            " completed_time REAL, latency REAL, first_chunk_latency REAL,"
            " prompt_tokens INT, completion_tokens INT, request_id TEXT,"
            " time_per_output_token REAL)")
        conn.executemany(
            "INSERT INTO result VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.commit()
        conn.close()

    @staticmethod
    def _rows():
        """两行：成功流式（3 chunk + 打码结构）+ 失败（pickle 带 status_code）。"""
        import base64
        import pickle

        ok_req = json.dumps({"model": "m", "messages": [
            {"role": "user", "content": "机密提示词"}]}, ensure_ascii=False)
        ok_resp = base64.b64encode(pickle.dumps([
            {"id": "chatcmpl-1",
             "choices": [{"delta": {"role": "assistant", "content": "答"}}]},
            {"id": "chatcmpl-1", "choices": [{"delta": {"content": "b"}}]},
            {"id": "chatcmpl-1",
             "choices": [{"delta": {}, "finish_reason": "stop"}]},
        ])).decode()
        err_req = json.dumps({"model": "m", "prompt": "另一条机密"})
        err_resp = base64.b64encode(pickle.dumps(
            [{"status_code": 429, "message": "rate limited"}])).decode()
        return [
            (ok_req, 0.0, None, 1, ok_resp, 2.0, 1.5, 0.1, 20, 40, None, 0.02),
            (err_req, 3.0, None, 0, err_resp, 3.5, None, None, 20, None, None,
             None),
        ]

    @staticmethod
    def _grouped(tmp_path):
        path = (tmp_path / "perf_raw" / "m" / "parallel_4_number_4"
                / "benchmark_summary.json")
        return {"perf:c4": [(None, None, path, 4)]}

    def test_export_masks_and_ids(self, tmp_path):
        from aite.tools.perf_adapter import export_request_trace

        self._mk_level(tmp_path, self._rows())
        out = export_request_trace(tmp_path, self._grouped(tmp_path))
        assert out is not None and out.name == "request_trace.jsonl"
        lines = out.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2
        ok_row = json.loads(lines[0])
        assert ok_row["request_id"] == "perf:c4-r1"   # db request_id NULL → rowid 兜底
        assert ok_row["resp_id"] == "chatcmpl-1"      # 服务端响应 id（定位键）
        assert ok_row["ok"] == 1 and ok_row["status"] is None
        assert ok_row["request"]["messages"][0]["content"] == "***"
        assert ok_row["request"]["messages"][0]["role"] == "user"
        resp = ok_row["response"]
        assert len(resp) == 3 and resp[1] == {"_collapsed": "1 chunks"}
        assert resp[0]["choices"][0]["delta"]["content"] == "***"
        assert resp[2]["choices"][0]["finish_reason"] == "stop"
        assert ok_row["latency_ms"] == pytest.approx(1500.0)   # 秒 → 毫秒
        assert ok_row["tokens"] == 40 and ok_row["prompt_tokens"] == 20
        err_row = json.loads(lines[1])
        assert err_row["ok"] == 0 and err_row["status"] == 429
        assert err_row["error"] == "HTTP 429"
        assert err_row["request"]["prompt"] == "***"

    def test_corrupt_pickle_drops_response_only(self, tmp_path):
        from aite.tools.perf_adapter import export_request_trace

        self._mk_level(tmp_path, [
            ('{"model": "m"}', 0.0, None, 1, "not-a-pickle",
             1.0, 1.0, 0.1, 5, 5, None, None)])
        out = export_request_trace(tmp_path, self._grouped(tmp_path))
        r = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
        assert r["resp_id"] is None and r["response"] is None
        assert r["request"] == {"model": "m"}   # 请求侧留痕仍在

    def test_missing_content_columns_tolerated(self, tmp_path):
        """列缺失（上游版本差异/旧库）→ 该档无留痕行，整体返回 None。"""
        from aite.tools.perf_adapter import export_request_trace

        d = tmp_path / "perf_raw" / "m" / "parallel_1_number_1"
        d.mkdir(parents=True)
        conn = sqlite3.connect(d / "benchmark_data.db")
        conn.execute("CREATE TABLE result (start_time REAL)")
        conn.commit()
        conn.close()
        out = export_request_trace(tmp_path, {
            "perf:c1": [(None, None, d / "benchmark_summary.json", 1)]})
        assert out is None

    def test_read_filters_and_pagination(self, tmp_path):
        from aite.tools.perf_adapter import read_request_trace

        rows = [
            {"request_id": "perf:c4-r1", "resp_id": "chatcmpl-1",
             "level": "perf:c4", "ok": 1, "status": None, "error": None, "t": 2.0},
            {"request_id": "perf:c4-r2", "resp_id": None,
             "level": "perf:c4", "ok": 0, "status": 429,
             "error": "HTTP 429", "t": 3.5},
            {"request_id": "perf:c8-r1", "resp_id": None,
             "level": "perf:c8", "ok": 0, "status": 500,
             "error": "HTTP 500", "t": 4.0},
        ]
        (tmp_path / "request_trace.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
            encoding="utf-8")
        data = read_request_trace(tmp_path)
        assert data["available"] is True and data["total"] == 3
        assert data["levels"] == ["perf:c4", "perf:c8"]   # 全量清单不受过滤影响
        failed = read_request_trace(tmp_path, failed=True)
        assert failed["total"] == 2 and all(r["ok"] == 0 for r in failed["items"])
        by_level = read_request_trace(tmp_path, level="perf:c8")
        assert by_level["total"] == 1
        assert by_level["items"][0]["request_id"] == "perf:c8-r1"
        hit = read_request_trace(tmp_path, q="chatcmpl")
        assert hit["total"] == 1
        # q 多词 AND（FilterSearchBox 条件 token 值空白拼接进 q）：两词分别命中不同字段
        both = read_request_trace(tmp_path, q="perf:c4 429")
        assert both["total"] == 1 and both["items"][0]["request_id"] == "perf:c4-r2"
        miss = read_request_trace(tmp_path, q="chatcmpl 429")
        assert miss["total"] == 0   # 单行不同时含两词
        page = read_request_trace(tmp_path, offset=1, limit=1)
        assert [r["request_id"] for r in page["items"]] == ["perf:c4-r2"]

    def test_load_run_requests_self_heal_and_running(self, tmp_path):
        from aite.service.web_service import load_run_requests

        self._mk_level(tmp_path, self._rows())
        # 运行中：留痕收尾才生成 → available=False（不算 404）
        running = {"status": "running", "details": {"work_dir": str(tmp_path)}}
        data = load_run_requests(running)
        assert data["available"] is False and data["items"] == []
        # 终态旧产物（无 trace 文件）→ 读路径自愈导出并回写
        done = {"status": "succeeded", "details": {"work_dir": str(tmp_path)}}
        data = load_run_requests(done)
        assert data["available"] is True and data["total"] == 2
        assert (tmp_path / "request_trace.jsonl").is_file()
        # 404 语义：无 work_dir / 无压测产物
        assert load_run_requests({"status": "succeeded", "details": {}}) is None
        assert load_run_requests({"status": "succeeded", "details": {
            "work_dir": str(tmp_path / "empty")}}) is None


class TestLaunchCommand:
    """协停 wrapper 解释器探测：venv 同目录 → conda env 根 → 双缺降级。"""

    def test_sibling_layout(self, tmp_path):
        exe = "python.exe" if sys.platform == "win32" else "python"
        bin_dir = tmp_path / "Scripts"
        bin_dir.mkdir()
        (bin_dir / exe).write_text("", encoding="utf-8")
        cmd, wrapped = PerfAdapter._launch_command(
            str(bin_dir / "evalscope.EXE"), tmp_path / "s.json")
        assert wrapped is True
        assert cmd[0] == str(bin_dir / exe)
        assert cmd[1].endswith("perf_wrapper.py")

    def test_conda_layout_env_root(self, tmp_path):
        """conda 布局：入口在 <env>/Scripts、解释器在 env 根（实踩）。"""
        exe = "python.exe" if sys.platform == "win32" else "python"
        bin_dir = tmp_path / "Scripts"
        bin_dir.mkdir()
        (tmp_path / exe).write_text("", encoding="utf-8")
        cmd, wrapped = PerfAdapter._launch_command(
            str(bin_dir / "evalscope.EXE"), tmp_path / "s.json")
        assert wrapped is True
        assert cmd[0] == str(tmp_path / exe)

    def test_no_interpreter_degrades(self, tmp_path):
        bin_dir = tmp_path / "Scripts"
        bin_dir.mkdir()
        cmd, wrapped = PerfAdapter._launch_command(
            str(bin_dir / "evalscope.EXE"), tmp_path / "s.json")
        assert wrapped is False
        assert cmd == [str(bin_dir / "evalscope.EXE")]
