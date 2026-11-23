"""GET /runs/{id}/logs 执行日志端点集成测试（四域通用）。

pytest 逐场景 stdout/stderr 落 work_dir/logs/*.log；evalscope/perf/locust 同
目录同口径。scope=logs（缺省）只收执行日志；scope=all 收 work_dir 一层全
产物（logs/junit/results/根目录散文件），items 带 group。「场景启动前」
fail-fast 的 run 无产物 → 200 空 items（错误文本由任务详情错误横幅兜底）；
极旧运行无 work_dir → 404。
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from aite.storage.db import Database
from aite.storage.repositories import SqlAlchemyRepository


@pytest.fixture()
def seeded(tmp_path):
    """种四个 run：双场景日志+全产物 / 200KB+ 大日志（截断）/ 无 logs 目录 / 无 work_dir。"""
    work_dir = tmp_path / "work"
    logs = work_dir / "logs"
    logs.mkdir(parents=True)
    (logs / "s1_chat.log").write_text("场景 s1_chat 日志\n第二行\n", encoding="utf-8")
    (logs / "s2_json.log").write_text("PASS\n", encoding="utf-8")
    (work_dir / "junit").mkdir()
    (work_dir / "junit" / "s1_chat.xml").write_text("<testsuite/>", encoding="utf-8")
    (work_dir / "results").mkdir()
    (work_dir / "results" / "s1_chat.jsonl").write_text('{"external_key": "TC_1"}\n', encoding="utf-8")
    (work_dir / "run_state.json").write_text("{}", encoding="utf-8")
    big_dir = tmp_path / "big" / "logs"
    big_dir.mkdir(parents=True)
    big = big_dir / "big.log"
    big.write_bytes(b"x" * (201 * 1024) + b"TAIL-MARKER")
    empty_wd = tmp_path / "empty-wd"
    empty_wd.mkdir()

    async def _seed():
        repo = SqlAlchemyRepository(Database(f"sqlite+aiosqlite:///{tmp_path / 'web.db'}"))
        await repo.init()
        run_id = await repo.create_run("pytest-demo", {"engine": "pytest"})
        await repo.update_run(run_id, status="passed",
                              details={"work_dir": str(work_dir)})
        big_id = await repo.create_run("pytest-big", {"engine": "pytest"})
        await repo.update_run(big_id, details={"work_dir": str(tmp_path / "big")})
        fail_id = await repo.create_run("pytest-failfast", {"engine": "pytest"})
        await repo.update_run(fail_id, status="error",
                              details={"work_dir": str(empty_wd)})
        bare_id = await repo.create_run("no-workdir", {"engine": "pytest"})
        await repo.close()
        return run_id, big_id, fail_id, bare_id

    run_id, big_id, fail_id, bare_id = asyncio.run(_seed())

    from aite.web.app import create_app

    app = create_app(storage_url=f"sqlite+aiosqlite:///{tmp_path / 'web.db'}")
    with TestClient(app) as c:
        yield c, run_id, big_id, fail_id, bare_id


class TestRunLogsApi:
    def test_logs_shape_and_order(self, seeded):
        client, run_id, *_ = seeded
        resp = client.get(f"/api/v1/runs/{run_id}/logs")
        assert resp.status_code == 200
        data = resp.json()
        assert data["run_id"] == run_id and data["status"] == "passed"
        assert data["work_dir"].endswith("work")
        names = [i["name"] for i in data["items"]]
        assert names == ["s1_chat.log", "s2_json.log"]   # 字典序 = 场景序
        first = data["items"][0]
        assert first["content"].startswith("场景 s1_chat 日志")
        assert first["size"] > 0 and first["path"].endswith("s1_chat.log")

    def test_big_log_tail_truncated_with_marker(self, seeded):
        client, _, big_id, *_ = seeded
        data = client.get(f"/api/v1/runs/{big_id}/logs").json()
        (item,) = data["items"]
        assert item["size"] == 201 * 1024 + len(b"TAIL-MARKER")   # 原始字节数
        assert "仅保留尾部" in item["content"]
        assert item["content"].endswith("TAIL-MARKER")
        # content 长度 ≈ 截断上限 + 标注行，远小于原始 201KB
        assert len(item["content"].encode()) < 210 * 1024

    def test_failfast_run_empty_items_200(self, seeded):
        """work_dir 在但无 logs 子目录（场景启动前 fail-fast）→ 200 空 items。"""
        client, _, _, fail_id, _ = seeded
        resp = client.get(f"/api/v1/runs/{fail_id}/logs")
        assert resp.status_code == 200
        assert resp.json()["items"] == []
        # scope=all 同口径：无任何产物 → 空 items（fail-fast 本来就没跑起来）
        assert client.get(f"/api/v1/runs/{fail_id}/logs",
                          params={"scope": "all"}).json()["items"] == []

    def test_scope_all_groups_and_order(self, seeded):
        """scope=all 收全产物并按 logs→junit→results→root 分组排序，items 带 group。"""
        client, run_id, *_ = seeded
        data = client.get(f"/api/v1/runs/{run_id}/logs", params={"scope": "all"}).json()
        groups = [i["group"] for i in data["items"]]
        names = [i["name"] for i in data["items"]]
        assert groups == ["logs", "logs", "junit", "results", "root"]
        assert names == ["s1_chat.log", "s2_json.log", "s1_chat.xml",
                         "s1_chat.jsonl", "run_state.json"]
        assert data["items"][0]["content"].startswith("场景 s1_chat 日志")
        assert data["items"][-1]["path"].endswith("run_state.json")

    def test_bad_scope_422(self, seeded):
        client, run_id, *_ = seeded
        assert client.get(f"/api/v1/runs/{run_id}/logs",
                          params={"scope": "nope"}).status_code == 422

    def test_run_without_workdir_404(self, seeded):
        client, _, _, _, bare_id = seeded
        assert client.get(f"/api/v1/runs/{bare_id}/logs").status_code == 404
        assert client.get("/api/v1/runs/nope/logs").status_code == 404
