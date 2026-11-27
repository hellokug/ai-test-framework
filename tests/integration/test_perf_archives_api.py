"""perf 版本归档 API 测试：带外种子（test_run + run_metric_summary，同库文件
独立连接）+ TestClient 走 POST/GET/compare/PATCH/DELETE 全链路与 409/422/404
边界。compute_compare 纯函数判定矩阵在 tests/unit/test_perf_archives.py。"""

import asyncio

import pytest

from aite.core.types import MetricSummary
from aite.storage.db import Database
from aite.storage.repositories import SqlAlchemyRepository


def _summaries(qps: float, ttft: float, success: float,
               extra_level: bool) -> list[MetricSummary]:
    rows = [MetricSummary(metric="qps", dataset=None, value=qps, count=200),
            MetricSummary(metric="ttft_ms", dataset=None, value=ttft, count=200),
            MetricSummary(metric="success_rate", dataset=None, value=success, count=200),
            MetricSummary(metric="qps", dataset="perf:c8", value=qps, count=200)]
    if extra_level:   # 多出的档级 → 对比时基线侧「新增/缺失」样例
        rows.append(MetricSummary(metric="qps", dataset="perf:c16",
                                  value=qps * 1.8, count=200))
    return rows


@pytest.fixture()
def client(tmp_path):
    from fastapi.testclient import TestClient

    from aite.web.app import create_app

    db_url = f"sqlite+aiosqlite:///{tmp_path / 'web.db'}"
    app = create_app(storage_url=db_url)
    with TestClient(app) as c:
        # 带外种子：同库文件独立连接（WAL + busy_timeout 支持并发写）
        async def seed():
            repo = SqlAlchemyRepository(Database(db_url))
            await repo.init()
            plan = [
                ("perf-v20", "succeeded", {"module": "perf", "engine": "evalscope-perf",
                                           "version": "v2.0",
                                           "target": {"profile": "deepseek-chat"}},
                 4.2, 780.0, 0.995, False),
                ("perf-v21", "succeeded", {"module": "perf", "engine": "evalscope-perf",
                                           "version": "v2.1",
                                           "target": {"profile": "deepseek-chat"}},
                 4.9, 690.0, 0.991, True),
                ("perf-empty", "succeeded", {"module": "perf",
                                             "engine": "evalscope-perf"}, None, None, None, False),
                ("perf-live", "running", {"module": "perf", "engine": "evalscope-perf"},
                 1.0, 100.0, 1.0, False),
            ]
            for run_name, status, config, qps, ttft, success, extra in plan:
                run_id = await repo.create_run(run_name, config)
                await repo.update_run(run_id, status=status)
                if qps is None:
                    continue
                for s in _summaries(qps, ttft, success, extra):
                    await repo.save_metric_summary(run_id, s)
            await repo.close()
        asyncio.run(seed())
        yield c


def _run_ids_by_name(client, names: list[str]) -> dict[str, str]:
    runs = client.get("/api/v1/runs", params={"limit": 100}).json()
    by_name = {r["run_name"]: r["id"] for r in runs.get("items", runs) if isinstance(r, dict)}
    return {n: by_name[n] for n in names}


def _archive(client, run_id: str, version: str, **extra) -> dict:
    body = {"run_id": run_id, "version": version, "params": {"batch_size": "8"},
            "task_name": run_name_of(version), **extra}
    resp = client.post("/api/v1/perf/archives", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def run_name_of(version: str) -> str:
    return "perf-v20" if version == "v2.0" else "perf-v21"


class TestArchiveApi:
    def test_create_list_filter_and_duplicate_409(self, client):
        ids = _run_ids_by_name(client, ["perf-v20", "perf-v21"])
        row = _archive(client, ids["perf-v20"], "v2.0")
        assert row["version"] == "v2.0"
        assert row["engine"] == "evalscope-perf"
        assert row["model"] == "deepseek-chat"
        assert row["params"] == {"batch_size": "8"}
        assert row["details"]["overall"]["qps"] == 4.2
        assert row["details"]["levels"]["perf:c8"]["qps"] == 4.2
        # 同 run 第二次归档 → 409
        dup = client.post("/api/v1/perf/archives",
                          json={"run_id": ids["perf-v20"], "version": "v2.0"})
        assert dup.status_code == 409
        # 列表 + 版本过滤
        listed = client.get("/api/v1/perf/archives").json()
        assert listed["count"] == 1
        filtered = client.get("/api/v1/perf/archives",
                              params={"version": "v2.0"}).json()
        assert filtered["count"] == 1
        assert filtered["items"][0]["id"] == row["id"]

    def test_guards_empty_and_running_and_missing_run(self, client):
        ids = _run_ids_by_name(client, ["perf-empty", "perf-live"])
        empty = client.post("/api/v1/perf/archives",
                            json={"run_id": ids["perf-empty"], "version": "v2.0"})
        assert empty.status_code == 422
        assert "无压测统计摘要" in empty.json()["detail"]
        live = client.post("/api/v1/perf/archives",
                           json={"run_id": ids["perf-live"], "version": "v2.0"})
        assert live.status_code == 422
        assert "收口" in live.json()["detail"]
        ghost = client.post("/api/v1/perf/archives",
                            json={"run_id": "ghost", "version": "v2.0"})
        assert ghost.status_code == 404
        nover = client.post("/api/v1/perf/archives",
                            json={"run_id": ids["perf-empty"], "version": "  "})
        assert nover.status_code == 422

    def test_compare_endpoint_and_baseline_switch(self, client):
        ids = _run_ids_by_name(client, ["perf-v20", "perf-v21"])
        a1 = _archive(client, ids["perf-v20"], "v2.0")["id"]
        a2 = _archive(client, ids["perf-v21"], "v2.1")["id"]
        board = client.get("/api/v1/perf/archives/compare",
                           params={"ids": f"{a1},{a2}"})
        assert board.status_code == 200
        body = board.json()
        assert body["baseline"] == a1
        rows = {(r["scope"], r["key"]): r for r in body["rows"]}
        assert rows[("overall", "qps")]["verdict"][a2] == "改善"      # 越高越好升了
        assert rows[("overall", "ttft_ms")]["verdict"][a2] == "改善"  # 越低越好降了
        assert rows[("overall", "success_rate")]["verdict"][a2] == "劣化"
        assert ("perf:c16", "qps") in rows                           # 基线没有 → 新增
        assert rows[("perf:c16", "qps")]["verdict"][a2] == "新增"
        assert body["kpi"][a2]["改善"] == 3 and body["kpi"][a2]["劣化"] == 1
        # 切基线：视角翻转
        flipped = client.get("/api/v1/perf/archives/compare",
                             params={"ids": f"{a1},{a2}", "baseline": a2}).json()
        assert flipped["baseline"] == a2
        frows = {(r["scope"], r["key"]): r for r in flipped["rows"]}
        assert frows[("overall", "qps")]["verdict"][a1] == "劣化"

    def test_compare_validation(self, client):
        ids = _run_ids_by_name(client, ["perf-v20"])
        a1 = _archive(client, ids["perf-v20"], "v2.0")["id"]
        single = client.get("/api/v1/perf/archives/compare", params={"ids": a1})
        assert single.status_code == 422
        missing = client.get("/api/v1/perf/archives/compare",
                             params={"ids": f"{a1},ghost"})
        assert missing.status_code == 422
        assert "不存在" in missing.json()["detail"]

    def test_patch_and_delete(self, client):
        ids = _run_ids_by_name(client, ["perf-v20"])
        aid = _archive(client, ids["perf-v20"], "v2.0")["id"]
        # PATCH 只动 params/notes/version（details 快照不可改语义）
        patched = client.patch(f"/api/v1/perf/archives/{aid}",
                               json={"params": {"batch_size": "16"},
                                     "notes": "换 batch 复测"})
        assert patched.status_code == 200
        assert patched.json()["params"] == {"batch_size": "16"}
        assert patched.json()["notes"] == "换 batch 复测"
        assert patched.json()["details"]["overall"]["qps"] == 4.2
        empty = client.patch(f"/api/v1/perf/archives/{aid}", json={})
        assert empty.status_code == 422
        gone = client.delete(f"/api/v1/perf/archives/{aid}")
        assert gone.status_code == 204
        assert client.get("/api/v1/perf/archives").json()["count"] == 0
        again = client.delete(f"/api/v1/perf/archives/{aid}")
        assert again.status_code == 404
