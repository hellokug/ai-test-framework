"""perf_archives 单测：快照守卫/提取 + compute_compare 方向判定（fake repo，无 DB）。

集成层（真仓储 + TestClient）见 tests/integration/test_perf_archives_api.py。
"""

import pytest

from aite.service import perf_archives as pa


def mk_run(run_id="r1", status="succeeded", config=None, perf=None):
    return {"id": run_id, "run_name": f"rn-{run_id}", "status": status,
            "config": config if config is not None else {},
            "details": {"perf": perf} if perf else {},
            "finished_at": "2026-11-27T00:00:00+00:00"}


def mk_summary(dataset, metric, value):
    return {"metric": metric, "dataset": dataset, "group": None,
            "aggregation": "avg", "value": value, "threshold": None,
            "passed": None, "count": 100, "pass_rate": None}


class FakeRepo:
    """照 SqlAlchemyRepository 的归档契约做内存实现（查重 / id / 键形状一致）。"""

    def __init__(self, runs=(), summaries=()):
        self.runs = {r["id"]: r for r in runs}
        self.summaries = dict(summaries)
        self.archives: list[dict] = []
        self._seq = 0

    async def get_run(self, run_id):
        return self.runs.get(run_id)

    async def list_metric_summaries(self, run_id):
        return self.summaries.get(run_id, [])

    async def create_perf_archive(self, entry):
        if any(a["run_id"] == entry["run_id"] for a in self.archives):
            raise FileExistsError(f"run {entry['run_id']} 已归档")
        self._seq += 1
        row = {"id": f"a{self._seq}", "created_at": "t0", "updated_at": "t0",
               **entry}
        self.archives.append(row)
        return dict(row)

    async def get_perf_archive(self, archive_id):
        return next((a for a in self.archives if a["id"] == archive_id), None)


class TestSnapshotRun:
    async def test_missing_run_key_error(self):
        with pytest.raises(KeyError):
            await pa.snapshot_run(FakeRepo(), run_id="ghost")

    async def test_not_terminal_rejected(self):
        repo = FakeRepo(runs=[mk_run(status="running")],
                        summaries={"r1": [mk_summary(None, "qps", 1.0)]})
        with pytest.raises(ValueError, match="收口"):
            await pa.snapshot_run(repo, run_id="r1")

    async def test_empty_summaries_rejected(self):
        repo = FakeRepo(runs=[mk_run()])
        with pytest.raises(ValueError, match="无压测统计摘要"):
            await pa.snapshot_run(repo, run_id="r1")

    async def test_extract_overall_levels_and_perf_extras(self):
        run = mk_run(config={"engine": "evalscope-perf",
                             "target": {"profile": "deepseek-chat"}},
                     perf={"threshold_verdict": {"verdict": "pass"},
                           "sla": None, "load": {"axis": "parallel",
                                                 "levels": ["perf:c4"],
                                                 "max_concurrency": 4}})
        summaries = [
            mk_summary(None, "qps", 10.5),
            mk_summary(None, "ttft_ms", 100.0),
            mk_summary("perf:c4", "qps", 5.2),
            mk_summary("pytest:case_a", "pass_rate", 0.9),   # 非 perf 域行不收
            mk_summary(None, "latency_p95_ms", None),        # 空值行不收
        ]
        repo = FakeRepo(runs=[run], summaries={"r1": summaries})
        snap = await pa.snapshot_run(repo, run_id="r1")
        details = snap["details"]
        assert details["overall"] == {"qps": 10.5, "ttft_ms": 100.0}
        assert details["levels"] == {"perf:c4": {"qps": 5.2}}
        assert snap["engine"] == "evalscope-perf"
        assert snap["model"] == "deepseek-chat"
        assert details["threshold_verdict"] == {"verdict": "pass"}
        assert details["load"]["max_concurrency"] == 4
        assert "sla" not in details   # perf.sla=None 不随档


class TestArchiveFromRun:
    async def test_version_required(self):
        repo = FakeRepo(runs=[mk_run()], summaries={"r1": [mk_summary(None, "qps", 1)]})
        with pytest.raises(ValueError, match="version"):
            await pa.archive_from_run(repo, run_id="r1", version="  ")

    async def test_archive_shape_and_params_cleaned(self):
        repo = FakeRepo(runs=[mk_run()], summaries={"r1": [mk_summary(None, "qps", 1)]})
        row = await pa.archive_from_run(repo, run_id="r1", version=" v2.1 ",
                                        params={"batch_size": "8", "": "x"},
                                        notes="n", task_id="t1", task_name="压测A")
        assert row["version"] == "v2.1"
        assert row["params"] == {"batch_size": "8"}   # 空键行剔除
        assert row["task_id"] == "t1" and row["task_name"] == "压测A"
        assert row["details"]["overall"] == {"qps": 1}

    async def test_same_run_second_archive_rejected(self):
        repo = FakeRepo(runs=[mk_run()], summaries={"r1": [mk_summary(None, "qps", 1)]})
        await pa.archive_from_run(repo, run_id="r1", version="v1")
        with pytest.raises(FileExistsError):
            await pa.archive_from_run(repo, run_id="r1", version="v1", notes="改参")


def _mk_archive(aid, overall, levels=None):
    return {"id": aid, "version": f"v-{aid}", "model": "m",
            "params": {}, "notes": "",
            "details": {"overall": overall, "levels": levels or {}}}


class TestComputeCompare:
    def setup_method(self):
        # qps/output_tps 越高越好；ttft_ms 越低越好（LOWER_IS_BETTER）；success_rate 越高越好
        self.a1 = _mk_archive("a1", overall={"qps": 10.0, "ttft_ms": 100.0,
                                             "success_rate": 0.99},
                              levels={"perf:c1": {"qps": 5.0}})
        self.a2 = _mk_archive("a2", overall={"qps": 12.0, "ttft_ms": 80.0,
                                             "success_rate": 0.98,
                                             "output_tps": 500.0},
                              levels={"perf:c2": {"qps": 8.0}})

    def test_direction_aware_verdicts_and_kpi(self):
        out = pa.compute_compare([self.a1, self.a2])
        assert out["baseline"] == "a1"
        rows = {r["key"]: r for r in out["rows"] if r["scope"] == "overall"}
        assert rows["qps"]["verdict"]["a2"] == "改善"          # 高者优，升了
        assert rows["qps"]["delta"]["a2"] == 2.0
        assert rows["ttft_ms"]["verdict"]["a2"] == "改善"      # 低者优，降了
        assert rows["ttft_ms"]["delta"]["a2"] == -20.0
        assert rows["success_rate"]["verdict"]["a2"] == "劣化"  # 高者优，降了
        assert rows["output_tps"]["verdict"]["a2"] == "新增"    # 基线没有
        assert rows["output_tps"]["delta"]["a2"] is None
        scopes = {r["scope"] for r in out["rows"]}
        assert scopes == {"overall", "perf:c1", "perf:c2"}
        by_pair = {(r["scope"], r["key"]): r for r in out["rows"]
                   if r["scope"] != "overall"}
        assert by_pair[("perf:c1", "qps")]["verdict"]["a2"] == "缺失"
        assert by_pair[("perf:c2", "qps")]["verdict"]["a2"] == "新增"
        assert out["kpi"]["a2"] == {"改善": 2, "劣化": 1, "持平": 0,
                                    "新增": 2, "缺失": 1}

    def test_same_verdict_and_baseline_switch(self):
        out = pa.compute_compare([self.a1, self.a2], baseline="a2")
        assert out["baseline"] == "a2"
        rows = {r["key"]: r for r in out["rows"] if r["scope"] == "overall"}
        assert rows["output_tps"]["verdict"]["a1"] == "缺失"   # 视角翻转
        assert rows["qps"]["verdict"]["a1"] == "劣化"
        a3 = _mk_archive("a3", overall={"qps": 10.0, "ttft_ms": 100.0,
                                        "success_rate": 0.99})
        out3 = pa.compute_compare([self.a1, a3])
        assert out3["kpi"]["a3"]["持平"] == 3

    def test_input_validation(self):
        with pytest.raises(ValueError, match="至少需要 2 条"):
            pa.compute_compare([self.a1])
        with pytest.raises(ValueError, match="不在对比列表"):
            pa.compute_compare([self.a1, self.a2], baseline="ghost")

    async def test_compare_fetches_in_order(self):
        repo = FakeRepo()
        repo.archives = [dict(self.a1), dict(self.a2)]
        repo.archives[0]["id"], repo.archives[1]["id"] = "a1", "a2"
        out = await pa.compare(repo, ids=["a2", "a1"])
        assert [a["id"] for a in out["archives"]] == ["a2", "a1"]   # ids 序 = 列序
        assert out["baseline"] == "a2"

    async def test_compare_missing_archive_raises(self):
        repo = FakeRepo()
        repo.archives = [dict(self.a1)]
        with pytest.raises(ValueError, match="不存在"):
            await pa.compare(repo, ids=["a1", "ghost"])
