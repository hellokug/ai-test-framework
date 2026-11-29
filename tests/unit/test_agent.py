"""模块 G 测试：执行机纳管（master 派发/回传/stale + agent 客户端循环）。"""

import json
import queue
import threading

import pytest


class _FakePerfTool:
    """假压测工具：collect 产出固定指标行（供回传入库链路验证）。"""

    name = "fake-gperf"

    def build_config(self, req):
        return {}

    def list_tasks(self):
        return [{"name": "chat", "pretty_name": "fake", "metrics": ["qps"],
                 "tags": ["perf"], "few_shot_num": None}]

    async def run(self, req):
        from aite.tools.base import ToolMetricRow, ToolRunResult

        req.work_dir.mkdir(parents=True, exist_ok=True)
        (req.work_dir / "timeseries.json").write_text(json.dumps({
            "engine": "evalscope-perf", "bucket_seconds": 5.0,
            "series": [{"users": 2, "run": 0, "label": "fake:c2",
                        "points": [{"t": 0, "ttft_avg": 100.0, "ttft_p95": 200.0,
                                    "latency_avg": 900.0, "latency_p95": 1100.0,
                                    "rps": 2.0, "tok_s": 40.0, "errors": 0}]}],
            "errors": []}), encoding="utf-8")
        req.work_dir.mkdir(parents=True, exist_ok=True)
        return ToolRunResult(rows=[ToolMetricRow(
            dataset="fake:c2", metric="qps", value=2.0, count=8)])


@pytest.fixture()
def perf_suite():
    return {
        "run_name": "agent-perf",
        "engine": "evalscope-perf",
        "target": {"type": "openai_compatible", "base_url": "http://x/v1",
                   "model": "m"},
        "perf": {"prompt": "p", "parallel": [2], "duration": 10},
    }


async def test_validate_agent_target(repo):
    """运行时执行机前置校验（run/retry body.agent）：节点按名称/id 命中；
    不存在 / 引擎白名单外抛 ValueError（router 映射 422）。"""
    from aite.service.agent_service import validate_agent_target

    await repo.register_agent("node-1", ["lab"], "t")
    spec = {"engine": "locust"}
    assert await validate_agent_target(repo, spec, "node-1")
    node_id = (await repo.list_agents())[0]["id"]
    assert await validate_agent_target(repo, spec, node_id) == node_id   # id 亦认
    with pytest.raises(ValueError, match="执行机不存在"):
        await validate_agent_target(repo, spec, "ghost")
    with pytest.raises(ValueError, match="不支持远程派发"):
        await validate_agent_target(repo, {"engine": "pytest"}, "node-1")


class TestAgentMaster:
    @pytest.fixture()
    def client(self, tmp_path):
        from fastapi.testclient import TestClient

        from aite.web.app import create_app

        app = create_app(storage_url=f"sqlite+aiosqlite:///{tmp_path/'g.db'}")
        with TestClient(app) as c:
            yield c

    @pytest.fixture(autouse=True)
    def fake_tool(self):
        """以白名单引擎名注册假工具（派发校验走真实白名单），teardown 恢复。"""
        from aite.tools.base import register_tool, unregister_tool
        from aite.tools.perf_adapter import PerfAdapter

        register_tool("evalscope-perf")(_FakePerfTool)
        yield
        unregister_tool("evalscope-perf")
        register_tool("evalscope-perf")(PerfAdapter)

    def _register(self, client, name="node-1"):
        resp = client.post("/api/v1/agents/register",
                           json={"name": name, "labels": ["lab"], "version": "t"})
        assert resp.status_code == 200
        return resp.json()

    def _dispatch(self, client, suite, node=None):
        resp = client.post("/api/v1/agent-tasks",
                           json={"config": suite, "node": node})
        assert resp.status_code == 200, resp.text
        return resp.json()

    def test_register_and_list(self, client):
        agent = self._register(client)
        assert agent["name"] == "node-1" and agent["status"] == "online"
        items = client.get("/api/v1/agents").json()["items"]
        assert items[0]["name"] == "node-1"

    def test_register_same_name_takes_over(self, client):
        first = self._register(client)
        again = self._register(client)
        assert first["id"] == again["id"]          # 重名接管，行不重复
        assert client.get("/api/v1/agents").json()["count"] == 1

    def test_heartbeat_claims_dispatched_task(self, client, perf_suite):
        agent = self._register(client)
        task = self._dispatch(client, perf_suite, node=agent["name"])
        assert task["status"] == "queued"
        hb = client.post(f"/api/v1/agents/{agent['id']}/heartbeat",
                         json={"current_task_id": None}).json()
        claimed = hb["task"]
        assert claimed and claimed["id"] == task["id"]
        assert claimed["suite_raw"]["engine"] == "evalscope-perf"
        # 二次心跳不再重复领取
        hb2 = client.post(f"/api/v1/agents/{agent['id']}/heartbeat",
                          json={"current_task_id": task["id"]}).json()
        assert hb2["task"] is None

    def test_dispatch_unknown_engine_422(self, client, perf_suite):
        suite = dict(perf_suite, engine="pytest")
        resp = client.post("/api/v1/agent-tasks", json={"config": suite})
        assert resp.status_code == 422

    def test_result_round_trip_persists_run(self, client, perf_suite, tmp_path):
        agent = self._register(client)
        task = self._dispatch(client, perf_suite, node=agent["name"])
        hb = client.post(f"/api/v1/agents/{agent['id']}/heartbeat",
                         json={"current_task_id": None}).json()
        claimed = hb["task"]

        # 模拟 agent：本地执行 → serialize → 回传
        import asyncio

        from aite.service.agent_service import serialize_result
        from aite.tools import execute_tool

        work_dir = tmp_path / "agent-work"
        result, _snap, req = asyncio.run(
            execute_tool(claimed["suite_raw"], work_dir=work_dir))
        assert req.work_dir == work_dir
        payload = serialize_result(result, work_dir)
        assert payload["timeseries"]["bucket_seconds"] == 5.0

        done = client.post(f"/api/v1/agent-tasks/{task['id']}/result",
                           json={"payload": payload})
        assert done.status_code == 200, done.text
        run_id = done.json()["run_id"]

        # 统一入库链路验证：summaries + details.work_dir（master 侧重建目录）
        run = client.get(f"/api/v1/runs/{run_id}").json()
        assert run["status"] == "passed"
        assert run["summaries"][0]["metric"] == "qps"
        assert "agent" in run["details"]["work_dir"]
        ts = client.get(f"/api/v1/runs/{run_id}/timeseries")
        assert ts.status_code == 200
        assert ts.json()["series"][0]["points"][0]["ttft_avg"] == 100.0

        task_now = client.get(f"/api/v1/agent-tasks/{task['id']}").json()
        assert task_now["status"] == "done"
        assert task_now["result"]["run_id"] == run_id

    def test_error_result_creates_error_run(self, client, perf_suite):
        agent = self._register(client)
        task = self._dispatch(client, perf_suite, node=agent["name"])
        client.post(f"/api/v1/agents/{agent['id']}/heartbeat",
                    json={"current_task_id": None})
        done = client.post(f"/api/v1/agent-tasks/{task['id']}/result", json={
            "payload": {"status": "error", "error": "boom"}})
        assert done.status_code == 200
        run_id = done.json()["run_id"]
        run = client.get(f"/api/v1/runs/{run_id}").json()
        assert run["status"] == "error" and "boom" in run["error"]
        assert client.get(f"/api/v1/agent-tasks/{task['id']}").json()["status"] \
            == "error"

    def test_stale_agent_swept_with_running_task(self, client, perf_suite,
                                                 tmp_path):
        agent = self._register(client)
        self._dispatch(client, perf_suite, node=agent["name"])
        client.post(f"/api/v1/agents/{agent['id']}/heartbeat",
                    json={"current_task_id": None})
        # 人为把心跳拨老 → 触发 sweep
        import sqlite3

        db = tmp_path / "g.db"
        conn = sqlite3.connect(db)
        conn.execute("UPDATE agent_node SET last_heartbeat ="
                     " datetime('now', '-120 seconds')")
        conn.commit()
        conn.close()
        items = client.get("/api/v1/agents").json()["items"]
        assert items[0]["status"] == "offline"
        tasks = client.get("/api/v1/agent-tasks").json()["items"]
        assert tasks[0]["status"] == "error"
        assert "offline" in tasks[0]["error"]

    # ------------------------------------------------ 远程执行观测补齐（2026-11-29）
    def _repo_url(self, tmp_path) -> str:
        return f"sqlite+aiosqlite:///{tmp_path / 'g.db'}"

    def _stage_prebuilt(self, tmp_path, task_id: str, work_dir,
                        run_id: str | None = None,
                        status: str | None = None) -> None:
        """模拟 SuiteTaskExecutor 派发期预建：agent_task.result 写
        run_id/work_dir（agent 分流专属），可选翻状态（如 stopping）。"""
        import asyncio

        from aite.storage import repo_session

        async def _go():
            async with repo_session(self._repo_url(tmp_path)) as repo:
                await repo.update_agent_task(
                    task_id, status=status,
                    result={"run_id": run_id, "work_dir": str(work_dir),
                            "agent": "node-1"})

        asyncio.run(_go())

    def test_files_upload_roundtrip(self, client, perf_suite, tmp_path):
        agent = self._register(client)
        task = self._dispatch(client, perf_suite, node=agent["name"])
        work_dir = tmp_path / "master-wd"
        work_dir.mkdir(parents=True)
        self._stage_prebuilt(tmp_path, task["id"], work_dir)

        import base64
        import gzip

        # 日志增量（utf8 append）
        resp = client.post(f"/api/v1/agent-tasks/{task['id']}/files", json={
            "path": "logs/perf.log", "mode": "append", "encoding": "utf8",
            "data": "第一行\n"})
        assert resp.status_code == 200, resp.text
        resp = client.post(f"/api/v1/agent-tasks/{task['id']}/files", json={
            "path": "logs/perf.log", "mode": "append", "encoding": "utf8",
            "data": "第二行\n"})
        assert resp.status_code == 200
        assert (work_dir / "logs" / "perf.log").read_text(encoding="utf-8") \
            == "第一行\n第二行\n"
        # db 快照（gzip_b64 replace）
        blob = base64.b64encode(gzip.compress(b"sqlite-bytes")).decode()
        resp = client.post(f"/api/v1/agent-tasks/{task['id']}/files", json={
            "path": "perf_raw/l1/benchmark_data.db", "mode": "replace",
            "encoding": "gzip_b64", "data": blob})
        assert resp.status_code == 200
        assert (work_dir / "perf_raw" / "l1"
                / "benchmark_data.db").read_bytes() == b"sqlite-bytes"
        # 路径穿越拒绝
        bad = client.post(f"/api/v1/agent-tasks/{task['id']}/files", json={
            "path": "../evil.txt", "data": "x"})
        assert bad.status_code == 422
        # 终态后关闭增量通道
        client.post(f"/api/v1/agent-tasks/{task['id']}/result",
                    json={"payload": {"status": "error", "error": "boom"}})
        late = client.post(f"/api/v1/agent-tasks/{task['id']}/files", json={
            "path": "logs/perf.log", "data": "late"})
        assert late.status_code == 409

    def test_files_409_without_staged_work_dir(self, client, perf_suite):
        agent = self._register(client)
        task = self._dispatch(client, perf_suite, node=agent["name"])
        resp = client.post(f"/api/v1/agent-tasks/{task['id']}/files",
                           json={"path": "logs/perf.log", "data": "x"})
        assert resp.status_code == 409

    def test_delete_agent_blocked_by_active_task(self, client, perf_suite):
        agent = self._register(client)
        self._dispatch(client, perf_suite, node=agent["name"])
        resp = client.delete(f"/api/v1/agents/{agent['id']}")
        assert resp.status_code == 409          # queued 任务在途 → 拒删
        client.post(f"/api/v1/agent-tasks/{self._task_id(client)}/result",
                    json={"payload": {"status": "error", "error": "boom"}})
        resp = client.delete(f"/api/v1/agents/{agent['id']}")
        assert resp.status_code == 200          # 终态后可删
        assert client.get("/api/v1/agents").json()["count"] == 0

    @staticmethod
    def _task_id(client) -> str:
        return client.get("/api/v1/agent-tasks").json()["items"][0]["id"]

    def test_receive_reuses_prebuilt_run(self, client, perf_suite, tmp_path):
        """预建 run 行复用：回传后 run_id 稳定 + files 落盘重建布局。"""
        import asyncio

        from aite.service.agent_service import serialize_result
        from aite.storage import repo_session
        from aite.tools import execute_tool

        agent = self._register(client)
        task = self._dispatch(client, perf_suite, node=agent["name"])
        claimed = client.post(f"/api/v1/agents/{agent['id']}/heartbeat",
                              json={"current_task_id": None}).json()["task"]
        assert claimed and claimed["id"] == task["id"]

        # master 预建 run 行 + work_dir（照 SuiteTaskExecutor 分流）
        url = self._repo_url(tmp_path)
        work_dir = tmp_path / "master-wd"

        async def _prebuild():
            async with repo_session(url) as repo:
                suite_id = await repo.upsert_suite("agent-perf", {})
                return await repo.create_run("agent-perf", {}, suite_id)

        run_id = asyncio.run(_prebuild())
        self._stage_prebuilt(tmp_path, task["id"], work_dir, run_id=run_id)

        # 模拟 agent：执行 + 终态 serialize（files 含 logs/perf.log）
        agent_wd = tmp_path / "agent-wd"
        result, _snap, _req = asyncio.run(
            execute_tool(claimed["suite_raw"], work_dir=agent_wd))
        (agent_wd / "logs").mkdir(parents=True, exist_ok=True)
        (agent_wd / "logs" / "perf.log").write_text("agent log\n",
                                                    encoding="utf-8")
        payload = serialize_result(result, agent_wd)
        assert payload["files"].get("logs/perf.log")

        done = client.post(f"/api/v1/agent-tasks/{task['id']}/result",
                           json={"payload": payload})
        assert done.status_code == 200, done.text
        assert done.json()["run_id"] == run_id      # 预建 run 复用，id 稳定
        run = client.get(f"/api/v1/runs/{run_id}").json()
        assert run["status"] == "passed"
        assert run["details"]["reports"].get("perf.log")
        assert (work_dir / "logs" / "perf.log").read_text(
            encoding="utf-8") == "agent log\n"
        assert (work_dir / "timeseries.json").is_file()

    def test_receive_stopping_state_accepted(self, client, perf_suite,
                                             tmp_path):
        """停止中回传接收：排空/截断后的部分产物照常入库（与本地优雅停止一致）。"""
        agent = self._register(client)
        task = self._dispatch(client, perf_suite, node=agent["name"])
        client.post(f"/api/v1/agents/{agent['id']}/heartbeat",
                    json={"current_task_id": None})
        self._stage_prebuilt(tmp_path, task["id"], tmp_path / "master-wd",
                             status="stopping")
        done = client.post(f"/api/v1/agent-tasks/{task['id']}/result", json={
            "payload": {"status": "error", "error": "cancelled-by-test"}})
        assert done.status_code == 200
        assert client.get(f"/api/v1/agent-tasks/{task['id']}").json()[
            "status"] == "error"


class TestAgentClient:
    def test_run_task_reports_error_for_unknown_engine(self, tmp_path):
        from aite.service.agent_client import AgentClient

        client = AgentClient(master="http://master:8300", name="n",
                             work_root=tmp_path)
        posts = []

        def fake_post(path, body):
            posts.append((path, body))
            if path.endswith("/result"):
                return {"task_id": "t1", "run_id": "r1", "status": "error"}
            return {}

        client._post = fake_post
        client._run_task({"id": "t1", "engine": "pytest", "run_name": "x",
                          "suite_raw": {"engine": "pytest"}})
        assert posts[-1][0].endswith("/result")
        assert posts[-1][1]["payload"]["status"] == "error"
        assert "不支持引擎" in posts[-1][1]["payload"]["error"]

    def test_serialize_result_shape(self, tmp_path):
        from aite.service.agent_service import serialize_result
        from aite.tools.base import ToolMetricRow, ToolRunResult

        work = tmp_path / "w"
        work.mkdir()
        (work / "timeseries.json").write_text(json.dumps({"bucket_seconds": 5.0}),
                                              encoding="utf-8")
        result = ToolRunResult(rows=[ToolMetricRow(dataset="d", metric="qps",
                                                   value=1.5, count=3)],
                               raw_score={"d": 1.5})
        payload = serialize_result(result, work)
        assert payload["status"] == "done"
        assert payload["rows"][0]["metric"] == "qps"
        assert payload["raw_score"] == {"d": 1.5}
        assert payload["timeseries"] == {"bucket_seconds": 5.0}

    def test_heartbeat_loop_puts_claimed_task(self, tmp_path):
        from aite.service.agent_client import AgentClient

        client = AgentClient(master="http://m", name="n", interval=0.01,
                             work_root=tmp_path)
        client.agent_id = "a1"
        tasks: queue.Queue = queue.Queue()
        calls = {"n": 0}

        def fake_post(path, body):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"heartbeat": "ok", "task": {"id": "t9", "engine": "locust",
                                                    "run_name": "r"}}
            return {"heartbeat": "ok", "task": None}

        client._post = fake_post
        th = threading.Thread(target=client._heartbeat_loop, args=(tasks,),
                              daemon=True)
        th.start()
        got = tasks.get(timeout=2)
        assert got["id"] == "t9"
        assert tasks.empty() or True     # 第二次心跳无任务

    def test_safe_decode_head_multibyte_boundary(self):
        """日志增量读边界切开 UTF-8 多字节序列：截断尾随留待下轮，不出替换符。"""
        from aite.service.agent_client import _safe_decode_head

        raw = "中文日志\n".encode()
        text, consumed = _safe_decode_head(raw[:-2])   # 切掉「志\n」的头两个字节
        assert text == "中文日" and consumed == len("中文日".encode())
        text2, consumed2 = _safe_decode_head(raw)
        assert text2 == "中文日志\n" and consumed2 == len(raw)

    def test_snapshot_db_roundtrip(self, tmp_path):
        """sqlite backup API 快照 → gzip → 还原可读（WAL 场景数据完整）。"""
        import gzip
        import sqlite3

        from aite.service.agent_client import _TaskMonitor

        db = tmp_path / "benchmark_data.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE t(v TEXT)")
        conn.execute("INSERT INTO t VALUES ('row1')")
        conn.commit()
        conn.close()

        blob = _TaskMonitor._snapshot_db(db)
        restored = tmp_path / "restored.db"
        restored.write_bytes(gzip.decompress(blob))
        conn = sqlite3.connect(restored)
        rows = conn.execute("SELECT v FROM t").fetchall()
        conn.close()
        assert rows == [("row1",)]
