"""GET /runs/{id}/stats 运行中实时统计端点集成测试（Fn/Acc 两域）。

功能域解析 work_dir/results/*.jsonl（harness 逐 case flush）、精度域解析
reviews/**/*.jsonl（evalscope 逐样本 flush）；仅运行态启用（running/stopping/
pending）——终态由 /runs/{id} summaries（DB 权威）接替 → 404。
"""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from aite.storage.db import Database
from aite.storage.repositories import SqlAlchemyRepository


def _fn_rec(key, passed=True):
    return {"external_key": key, "desc": key, "meta": {},
            "messages": [{"role": "user", "content": "hi"}], "params": {},
            "tools": [], "expect": {"nonempty": True},
            "response": {"choices": []}, "passed": passed, "error": None}


def _acc_row(i, value=1.0):
    return {"index": i, "target": "42",
            "messages": [{"role": "user", "content": "q"}],
            "sample_score": {"score": {"value": {"accuracy": value},
                                       "status": "success",
                                       "main_score_name": "accuracy"},
                             "sample_id": i}}


@pytest.fixture()
def seeded(tmp_path):
    """种四个 run：功能运行中（results 留痕）/ 精度运行中（reviews 留痕）/
    精度终态（stats 应 404）/ 无 work_dir。"""
    fn_wd = tmp_path / "fn-wd"
    res = fn_wd / "results"
    res.mkdir(parents=True)
    (res / "_totals.json").write_text(json.dumps({"s1": 2}), encoding="utf-8")
    (res / "s1.jsonl").write_text(
        "".join(json.dumps(_fn_rec(k), ensure_ascii=False) + "\n" for k in ("a", "b")),
        encoding="utf-8")
    acc_wd = tmp_path / "acc-wd"
    rev = acc_wd / "reviews" / "m1"
    rev.mkdir(parents=True)
    (rev / "aime26_default.jsonl").write_text(
        "".join(json.dumps(_acc_row(i, v), ensure_ascii=False) + "\n"
                for i, v in enumerate((1.0, 0.0))), encoding="utf-8")
    acc_done = tmp_path / "acc-done"
    rev2 = acc_done / "reviews" / "m1"
    rev2.mkdir(parents=True)
    (rev2 / "aime26_default.jsonl").write_text(json.dumps(_acc_row(0)) + "\n",
                                               encoding="utf-8")

    async def _open():
        repo = SqlAlchemyRepository(Database(f"sqlite+aiosqlite:///{tmp_path / 'web.db'}"))
        await repo.init()
        return repo

    repo = asyncio.run(_open())

    from aite.web.app import create_app

    app = create_app(storage_url=f"sqlite+aiosqlite:///{tmp_path / 'web.db'}")
    with TestClient(app) as c:
        # 种 run 必须在 app 启动之后：create_app 启动收敛（close_interrupted_runs）
        # 会把 running 的残留 run 标成 error——先种后启 → stats 状态门全 404（实测踩）
        async def _seed():
            fn_id = await repo.create_run("fn-live", {"engine": "pytest"})
            await repo.update_run(fn_id, details={"work_dir": str(fn_wd)})
            acc_id = await repo.create_run("acc-live", {"engine": "evalscope"})
            await repo.update_run(acc_id, details={"work_dir": str(acc_wd)})
            done_id = await repo.create_run("acc-done", {"engine": "evalscope"})
            await repo.update_run(done_id, status="passed",
                                  details={"work_dir": str(acc_done)})
            bare_id = await repo.create_run("no-workdir", {"engine": "pytest"})
            return fn_id, acc_id, done_id, bare_id

        fn_id, acc_id, done_id, bare_id = asyncio.run(_seed())
        yield c, fn_id, acc_id, done_id, bare_id
    asyncio.run(repo.close())


class TestRunStatsApi:
    def test_functional_partial(self, seeded):
        client, fn_id, *_ = seeded
        data = client.get(f"/api/v1/runs/{fn_id}/stats").json()
        assert data["run_id"] == fn_id and data["status"] == "running"
        assert data["engine"] == "pytest" and data["partial"] is True
        assert data["progress"] == {"done": 2, "total": 2}
        overall = [s for s in data["summaries"] if s["dataset"] is None]
        assert overall and overall[0]["metric"] == "pass_rate"
        assert overall[0]["count"] == 2
        assert {c["external_key"] for c in data["cases"]} == {"a", "b"}
        assert all(c["metrics"][0]["passed"] for c in data["cases"])

    def test_functional_cases_limit_param(self, seeded):
        client, fn_id, *_ = seeded
        data = client.get(f"/api/v1/runs/{fn_id}/stats",
                          params={"cases_limit": 1}).json()
        assert len(data["cases"]) == 1 and data["cases_total"] == 2

    def test_accuracy_partial(self, seeded):
        client, _, acc_id, *_ = seeded
        data = client.get(f"/api/v1/runs/{acc_id}/stats").json()
        assert data["engine"] == "evalscope" and data["partial"] is True
        assert data["progress"]["done"] == 2 and data["error_samples"] == 0
        overall = [s for s in data["summaries"] if s["dataset"] is None]
        assert overall[0]["metric"] == "accuracy"
        assert overall[0]["value"] == pytest.approx(0.5)
        (row,) = [s for s in data["summaries"] if s["dataset"]]
        assert row["dataset"] == "evalscope:aime26"

    def test_terminal_run_404(self, seeded):
        """终态由 /runs/{id} summaries（DB 权威）接替 → stats 404。"""
        client, _, _, done_id, _ = seeded
        assert client.get(f"/api/v1/runs/{done_id}/stats").status_code == 404

    def test_no_workdir_and_unknown_404(self, seeded):
        client, _, _, _, bare_id = seeded
        assert client.get(f"/api/v1/runs/{bare_id}/stats").status_code == 404
        assert client.get("/api/v1/runs/nope/stats").status_code == 404
