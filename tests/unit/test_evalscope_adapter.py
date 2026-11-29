"""evalscope 适配器 collect / 基准依赖预检测试（全离线：不装 evalscope）。

schema v2 报告把指标名放 metrics[n].identity.name（如 accuracy），旧版平铺
name；取错字段会把指标全部记成 score，auto/显式阈值别名双双静默失效。
依赖预检：假 evalscope 包布局（tmp 目录 + PYTHONPATH 注入子进程）验证
requirements.txt 发现与 pip 调用决策，不碰网络。
"""

import json
import os
import sys

import pytest

from aite.tools import evalscope_adapter as ea
from aite.tools.base import ToolRunRequest
from aite.tools.evalscope_adapter import EvalscopeAdapter, partial_stats


def make_req(tmp_path, dataset="gpqa_diamond", thresholds=None, auto=False):
    return ToolRunRequest(
        run_name="t", target={}, datasets=[dataset], work_dir=tmp_path,
        metric_thresholds=thresholds or {}, auto_thresholds=auto)


def write_report(tmp_path, payload, model="deepseek-chat", ds="gpqa_diamond"):
    d = tmp_path / "reports" / model
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{ds}.json"
    p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def v2_report(metric_name="accuracy", score=0.8, num=5, ds="gpqa_diamond"):
    """2026-11 实测 gpqa_diamond 报告形态：schema_version 2 + identity.name。"""
    return {
        "schema_version": 2, "dataset_name": ds, "model_name": "deepseek-chat",
        "score": score,
        "metrics": [{"identity": {"name": metric_name, "aggregation": "mean"},
                     "num": num, "score": score}],
        "perf_metrics": {"summary": {"n_samples": num}},
    }


class TestCollectMetricName:
    def test_v2_identity_name_not_degraded_to_score(self, tmp_path):
        write_report(tmp_path, v2_report())
        out = EvalscopeAdapter().collect(make_req(tmp_path))
        assert [r.metric for r in out.rows] == ["accuracy"]
        assert out.rows[0].value == 0.8 and out.rows[0].count == 5
        assert out.raw_score["gpqa_diamond"] == 0.8

    def test_legacy_flat_name_still_works(self, tmp_path):
        write_report(tmp_path, {"dataset_name": "gsm8k", "score": 0.9,
                                "metrics": [{"name": "mean_acc", "num": 4, "score": 0.9}]})
        out = EvalscopeAdapter().collect(make_req(tmp_path))
        assert [r.metric for r in out.rows] == ["mean_acc"]

    def test_nameless_aggregate_row_falls_back_to_score(self, tmp_path):
        write_report(tmp_path, {"dataset_name": "swe_bench",
                                "metrics": [{"num": 2, "score": 0.5}]})
        out = EvalscopeAdapter().collect(make_req(tmp_path, dataset="swe_bench"))
        assert [r.metric for r in out.rows] == ["score"]
        assert out.raw_score["swe_bench"] == 0.5


class TestCollectSubsetStats:
    """子集级统计：多子集基准（bfcl_v4 等）报告里的 categories[].subsets[]。"""

    def test_bfcl_categories_subsets_with_aggregates(self, tmp_path):
        # v2 报告：聚合子集（基准自身加权合成的 agentic 等）带 is_aggregate=True
        payload = v2_report(ds="bfcl_v4")
        payload["metrics"][0]["categories"] = [{
            "name": ["bfcl_v4"], "num": 10, "score": 0.8,
            "subsets": [
                {"name": "simple_python", "score": 0.9, "num": 4, "is_aggregate": False},
                {"name": "multi_turn_base", "score": 0.7, "num": 6, "is_aggregate": False},
                {"name": "agentic", "score": 0.75, "num": 0, "is_aggregate": True},
            ]}]
        write_report(tmp_path, payload, ds="bfcl_v4")
        subs = EvalscopeAdapter().collect(
            make_req(tmp_path, dataset="bfcl_v4")).subsets
        assert subs["bfcl_v4"] == [
            {"metric": "accuracy", "name": "simple_python", "score": 0.9,
             "num": 4, "aggregate": False},
            {"metric": "accuracy", "name": "multi_turn_base", "score": 0.7,
             "num": 6, "aggregate": False},
            {"metric": "accuracy", "name": "agentic", "score": 0.75,
             "num": 0, "aggregate": True},
        ]

    def test_default_subset_and_scoreless_entries_skipped(self, tmp_path):
        # 单子集基准占位 default_subset 无拆分信息 → 不产生子集统计
        payload = v2_report()
        payload["metrics"][0]["categories"] = [{
            "name": ["gpqa"], "num": 5, "score": 0.8,
            "subsets": [{"name": "default_subset", "score": 0.8, "num": 5}]}]
        write_report(tmp_path, payload)
        assert EvalscopeAdapter().collect(make_req(tmp_path)).subsets == {}

    def test_placeholder_only_subsets_dropped(self, tmp_path):
        # ifeval 型：多指标下全是占位名 default → 剔除后 0 个真子集 → 不产出
        payload = v2_report(metric_name="prompt_level_strict_acc")
        payload["metrics"][0]["subsets"] = [
            {"name": "default", "score": 0.5, "num": 2},
            {"name": "default", "score": 0.6, "num": 2},
            {"name": "default", "score": 0.7, "num": 2},
            {"name": "default", "score": 0.8, "num": 2},
        ]
        write_report(tmp_path, payload)
        assert EvalscopeAdapter().collect(make_req(tmp_path)).subsets == {}

    def test_single_real_subset_dropped(self, tmp_path):
        # 单科 run（mmlu 只选 astronomy）：1 个真子集无对比意义 → 不产出
        payload = v2_report(ds="mmlu")
        payload["metrics"][0]["categories"] = [{
            "name": ["mmlu"], "num": 3, "score": 0.9,
            "subsets": [{"name": "astronomy", "score": 0.9, "num": 3}]}]
        write_report(tmp_path, payload, ds="mmlu")
        assert EvalscopeAdapter().collect(make_req(tmp_path, dataset="mmlu")).subsets == {}

    def test_legacy_dict_subsets(self, tmp_path):
        # 旧版报告：metrics[].subsets 是 {子集名: 分} 平铺 dict
        write_report(tmp_path, {"dataset_name": "ceval", "score": 0.6,
                                "metrics": [{"name": "mean_acc", "num": 2,
                                             "score": 0.6,
                                             "subsets": {"accountant": 0.5,
                                                         "agriculture": 0.7}}]},
                     ds="ceval")
        subs = EvalscopeAdapter().collect(
            make_req(tmp_path, dataset="ceval")).subsets
        assert subs["ceval"] == [
            {"metric": "mean_acc", "name": "accountant", "score": 0.5,
             "num": 0, "aggregate": False},
            {"metric": "mean_acc", "name": "agriculture", "score": 0.7,
             "num": 0, "aggregate": False},
        ]


class TestThresholdResolution:
    def test_explicit_threshold_via_accuracy_alias(self, tmp_path):
        # suite 阈值按 mean_acc 写，v2 报告报 accuracy → 别名链必须接通
        write_report(tmp_path, v2_report(ds="mmlu"))
        req = make_req(tmp_path, dataset="mmlu", thresholds={"mean_acc": 0.3})
        row = EvalscopeAdapter().collect(req).rows[0]
        assert row.threshold == 0.3 and row.passed is True

    def test_auto_threshold_for_recommended_benchmark(self, tmp_path):
        write_report(tmp_path, v2_report(ds="mmlu"))
        req = make_req(tmp_path, dataset="mmlu", auto=True)
        row = EvalscopeAdapter().collect(req).rows[0]
        assert row.threshold == 0.25 and row.passed is True

    def test_no_recommended_threshold_stays_unjudged(self, tmp_path):
        # gpqa 无客观随机基线：auto 不给默认阈值（避免误导），只报告值
        write_report(tmp_path, v2_report())
        row = EvalscopeAdapter().collect(make_req(tmp_path, auto=True)).rows[0]
        assert row.threshold is None and row.passed is None


def fake_evalscope_pkg(tmp_path, reqs: dict[str, str]) -> str:
    """造假 evalscope 包布局：{基准名: requirements.txt 内容}；空串=空文件。

    目录必须字面命名 evalscope（find_spec 按名查找），返回父目录喂 PYTHONPATH。"""
    pkg = tmp_path / "evalscope"
    (pkg / "benchmarks").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    for ds, content in reqs.items():
        d = pkg / "benchmarks" / ds
        d.mkdir(parents=True, exist_ok=True)
        (d / "requirements.txt").write_text(content, encoding="utf-8")
    return str(tmp_path)


class TestBenchmarkDepPreflight:
    async def test_no_extra_requirements_is_fast_noop(self, tmp_path):
        # 无 requirements.txt / 空文件：不调 pip，直接报 no extra requirements
        pkg = fake_evalscope_pkg(
            tmp_path, {"gsm8k": "", "bfcl_v3": "# comment only\n\n"})
        seen: list[dict] = []

        def cb(ev):
            seen.append(ev)

        lines = await EvalscopeAdapter()._ensure_benchmark_deps(
            sys.executable, ["gsm8k", "bfcl_v3"], cb,
            env_extra={"PYTHONPATH": pkg})
        assert lines[-1].endswith("no extra requirements")
        assert [ev["type"] for ev in seen] == ["log"] * len(lines)

    async def test_satisfied_requirement_goes_through_pip_idempotently(
            self, tmp_path):
        # requirements.txt 非空 → 真走 pip（pytest 已装、无版本升级 → 不碰网络）
        pkg = fake_evalscope_pkg(tmp_path, {"bfcl_v3": "pytest\n"})
        lines = await EvalscopeAdapter()._ensure_benchmark_deps(
            sys.executable, ["bfcl_v3"], None, env_extra={"PYTHONPATH": pkg})
        assert any("pip install -r" in ln for ln in lines)
        assert lines[-1].endswith("['bfcl_v3']")

    async def test_family_dir_requirements_matched_by_registry_name(
            self, tmp_path):
        # bfcl_v3 注册名 ≠ 目录名（benchmarks/bfcl/，v3/v4 共用）：
        # 祖先候选必须命中，且两个注册名去重后只装一次
        pkg = fake_evalscope_pkg(tmp_path, {"bfcl": "pytest\n"})
        lines = await EvalscopeAdapter()._ensure_benchmark_deps(
            sys.executable, ["bfcl_v3", "bfcl_v4"], None,
            env_extra={"PYTHONPATH": pkg})
        pip_lines = [ln for ln in lines if "pip install -r" in ln]
        assert len(pip_lines) == 1
        assert lines[-1].endswith("['bfcl']")

    async def test_bad_interpreter_surfaces_runtime_error(self, tmp_path):
        import pytest
        with pytest.raises(RuntimeError, match="基准依赖预检失败"):
            await EvalscopeAdapter()._ensure_benchmark_deps(
                str(tmp_path / "nope.exe"), ["bfcl_v3"], None)

    async def test_subprocess_run_preflights_before_spawn(self, tmp_path,
                                                          monkeypatch):
        # _run_subprocess_impl 必须先预检依赖再拉起 RUN_TASK_BOOTSTRAP
        order: list[str] = []
        adapter = EvalscopeAdapter()

        async def fake_ensure(python_exe, datasets, progress_cb=None,
                              env_extra=None):
            order.append(f"ensure:{python_exe}:{datasets}")
            return []

        monkeypatch.setattr(adapter, "_ensure_benchmark_deps", fake_ensure)

        class FakeProc:
            returncode = 0

            def poll(self):
                return 0

        monkeypatch.setattr(
            "aite.tools.evalscope_adapter.subprocess.Popen",
            lambda *a, **k: order.append("popen") or FakeProc())
        req = make_req(tmp_path, dataset="bfcl_v3")
        await adapter._run_subprocess_impl(req, "py310.exe")
        assert order == ["ensure:py310.exe:['bfcl_v3']", "popen"]
        assert (tmp_path / "proc_stdout.log").read_bytes().startswith(
            "[报告产物目录] ".encode())   # 首行报告产物路径（结果卡已下线）


class TestSwebenchDockerPreflight:
    """swe_bench Docker 前置检查与失败提示（2026-11-27 swebench run 实踩）。"""

    def test_shim_adds_known_desktop_bin_when_helper_missing(
            self, tmp_path, monkeypatch):
        fake_bin = tmp_path / "ddb"
        fake_bin.mkdir()
        (fake_bin / "docker-credential-desktop.exe").write_bytes(b"")
        monkeypatch.setattr(ea, "DOCKER_DESKTOP_BIN_CANDS", (fake_bin,))
        env = {"PATH": str(tmp_path / "nowhere")}
        assert ea.shim_docker_desktop_path(env) == fake_bin
        assert env["PATH"].startswith(str(fake_bin) + os.pathsep)

    def test_shim_noop_when_helper_already_resolvable(self, tmp_path, monkeypatch):
        fake_bin = tmp_path / "ddb2"
        fake_bin.mkdir()
        (fake_bin / "docker-credential-desktop.exe").write_bytes(b"")
        monkeypatch.setattr(ea, "DOCKER_DESKTOP_BIN_CANDS", (fake_bin,))
        env = {"PATH": str(fake_bin)}
        assert ea.shim_docker_desktop_path(env) is None
        assert env["PATH"] == str(fake_bin)

    def test_shim_noop_when_no_known_dir(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ea, "DOCKER_DESKTOP_BIN_CANDS", (tmp_path / "gone",))
        env = {"PATH": str(tmp_path / "nowhere")}
        assert ea.shim_docker_desktop_path(env) is None
        assert env["PATH"] == str(tmp_path / "nowhere")

    def test_preflight_raises_when_daemon_unreachable(self, monkeypatch):
        monkeypatch.setattr(ea.shutil, "which",
                            lambda name, path=None: "C:/fake/docker.exe")

        def boom(*a, **k):
            raise OSError("pipe gone")

        monkeypatch.setattr(ea.subprocess, "run", boom)
        with pytest.raises(RuntimeError, match="Docker daemon 不可达"):
            ea._preflight_swebench_docker({"PATH": "D:/nowhere"})

    def test_preflight_passes_when_docker_info_ok(self, monkeypatch):
        monkeypatch.setattr(ea.shutil, "which",
                            lambda name, path=None: "C:/fake/docker.exe")

        class R:
            returncode = 0
            stderr = b""

        monkeypatch.setattr(ea.subprocess, "run", lambda *a, **k: R())
        ea._preflight_swebench_docker({"PATH": "D:/nowhere"})  # 不抛即过

    def test_preflight_raises_when_docker_cli_missing(self, monkeypatch):
        monkeypatch.setattr(ea.shutil, "which", lambda name, path=None: None)
        with pytest.raises(RuntimeError, match="docker CLI 不可达"):
            ea._preflight_swebench_docker({"PATH": "D:/nowhere"})

    def test_failure_hint_docker_credential(self):
        out = ea.apply_failure_hint("BuildImageError: docker-credential-desktop"
                                    " not installed")
        assert out.startswith("[") and "credsStore" in out
        assert "docker-credential-desktop not installed" in out

    def test_failure_hint_passthrough(self):
        assert ea.apply_failure_hint("plain boom") == "plain boom"


class TestPartialStats:
    """partial_stats：reviews/*.jsonl 逐样本增量评分 → 运行中实时统计
    （GET /runs/{id}/stats 数据源）。"""

    @staticmethod
    def _row(i, value=1.0, main="accuracy"):
        return {"index": i, "target": "42",
                "messages": [{"role": "user", "content": f"q{i}"}],
                "sample_score": {"score": {"value": {"accuracy": value},
                                           "status": "success",
                                           "main_score_name": main,
                                           "extracted_prediction": "42"},
                                 "sample_id": i}}

    @staticmethod
    def _seed(tmp_path, rows, name="aime26_default.jsonl"):
        d = tmp_path / "reviews" / "deepseek-chat"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8")

    def test_summaries_mean_and_overall(self, tmp_path):
        self._seed(tmp_path, [self._row(0, 1.0), self._row(1, 0.0), self._row(2, 1.0)])
        data = partial_stats(tmp_path)
        assert data["engine"] == "evalscope" and data["partial"] is True
        assert data["progress"]["done"] == 3 and data["progress"]["total"] is None
        assert data["progress"]["phase"] and data["progress"]["warmup"] is None
        assert data["error_samples"] == 0
        (ov,) = [s for s in data["summaries"] if s["dataset"] is None]
        assert ov["metric"] == "accuracy" and ov["count"] == 3
        assert ov["value"] == pytest.approx(2 / 3)
        (row,) = [s for s in data["summaries"] if s["dataset"]]
        assert row["dataset"] == "evalscope:aime26"   # 文件名去 _default + 前缀（终态同口径）
        assert row["threshold"] is None and row["passed"] is None

    def test_error_samples_counted(self, tmp_path):
        """未出分（value 缺失/非数值）→ 不进均值、计执行失败样本。"""
        bad = self._row(0)
        bad["sample_score"]["score"]["value"] = {}
        self._seed(tmp_path, [self._row(1, 1.0), bad])
        data = partial_stats(tmp_path)
        assert data["progress"]["done"] == 2
        assert data["error_samples"] == 1
        (row,) = [s for s in data["summaries"] if s["dataset"]]
        assert row["count"] == 1 and row["value"] == 1.0

    def test_main_name_missing_falls_back_to_first_key(self, tmp_path):
        r = self._row(0, main="nope")
        r["sample_score"]["score"]["value"] = {"mean_acc": 0.5}
        self._seed(tmp_path, [r])
        (row,) = [s for s in partial_stats(tmp_path)["summaries"] if s["dataset"]]
        assert row["metric"] == "mean_acc"

    def test_bad_lines_tolerated(self, tmp_path):
        d = tmp_path / "reviews" / "m"
        d.mkdir(parents=True)
        (d / "ds_default.jsonl").write_text(
            "garbage\n" + json.dumps(self._row(0)) + "\n", encoding="utf-8")
        assert partial_stats(tmp_path)["progress"]["done"] == 1

    def test_no_reviews_returns_warmup(self, tmp_path):
        """首样本未落盘的预热窗口 → 阶段拍（不再 None/404，前端有得显示）。"""
        data = partial_stats(tmp_path)
        assert data["engine"] == "evalscope" and data["partial"] is True
        assert data["summaries"] == [] and data["error_samples"] == 0
        assert data["progress"]["done"] == 0
        assert data["progress"]["phase"]   # 启动引擎 / 准备数据（默认阶段）
        assert data["progress"]["warmup"] is None

    def test_empty_reviews_returns_warmup(self, tmp_path):
        self._seed(tmp_path, [])
        data = partial_stats(tmp_path)
        assert data["progress"]["done"] == 0 and data["summaries"] == []
        assert data["progress"]["phase"]

    def test_heartbeat_and_prereq_parsed(self, tmp_path):
        """eval_log 心跳 → phase/total；proc_stderr 预热条 → warmup 进度。"""
        logd = tmp_path / "logs"
        logd.mkdir()
        (logd / "eval_log.log").write_text(
            "2026-11-28 17:08:32 - evalscope - INFO: Evaluating[bfcl_v4]   0%| 0/22 "
            "[Elapsed: 01:00 < Remaining: ?, ?it/s]\n"
            "2026-11-28 17:14:35 - evalscope - INFO: Evaluating[bfcl_v4]   0%| 0/22 "
            "[Elapsed: 07:03 < Remaining: ?, ?it/s]\n", encoding="utf-8")
        (tmp_path / "proc_stderr.log").write_text(
            "Running prereq inferences for memory snapshots...:   6%|\u258b         "
            "| 7/111 [02:15<15:05,  8.71s/it]\r\n"
            "Running prereq inferences for memory snapshots...:  17%|\u258b\u250b        "
            "| 19/111 [01:25<04:06,  2.68s/it]\r\n", encoding="utf-8")
        prog = partial_stats(tmp_path)["progress"]
        assert prog["phase"] == "评测中 · bfcl_v4"
        assert prog["total"] == 22 and prog["done"] == 0
        assert prog["warmup"] == {"label": "memory 预热推理", "done": 19, "total": 111}
        # 主进度开动（心跳 done>0）后预热条只是 stderr 历史尾巴，不再展示
        (logd / "eval_log.log").write_text(
            "2026-11-28 17:20:00 - evalscope - INFO: Evaluating[bfcl_v4]   5%| 1/22 "
            "[Elapsed: 12:00 < Remaining: ?, ?it/s]\n", encoding="utf-8")
        prog = partial_stats(tmp_path)["progress"]
        assert prog["done"] == 0 and prog["total"] == 22
        assert prog["warmup"] is None
