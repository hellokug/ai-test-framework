"""SuiteTaskExecutor agent 分流集成测试（spec.agent → 派发/停止信令/回传复用预建 run）。

fake 工具照 test_agent.py 范式（白名单引擎名注册假工具）；master 侧产物目录
monkeypatch config.DEFAULT_REPORTS_DIR → tmp，避免测试写仓库 reports/。
轮询间隔压到毫秒级（AGENT_POLL_INTERVAL_S / 停止桥），kit 全链异步驱动。
"""

import asyncio
from pathlib import Path

import pytest


class _Bus:
    """EventSink 桩：SSE 频道 no-op。"""

    def publish(self, channel: str, event: dict) -> None:
        pass

    def close(self, channel: str) -> None:
        pass


class _AgentSim:
    """模拟执行机侧全流程：注册 → 认领 → 执行（写产物）→（可选等停止信令）→
    回传。任何异常都转 error 回传（不悬死主流程），断言在主流程侧收口。"""

    def __init__(self, repo, tmp_path, wait_stop: bool = False) -> None:
        self._repo = repo
        self._tmp = tmp_path
        self._wait_stop = wait_stop
        self.at_id: str | None = None
        self.claimed: dict | None = None

    async def run(self, agent_id: str) -> None:
        from aite.service.agent_service import receive_result, serialize_result
        from aite.tools import execute_tool

        for _ in range(200):                     # 等派发落地（agent_task 出现）
            tasks = await self._repo.list_agent_tasks(limit=5)
            if tasks:
                break
            await asyncio.sleep(0.02)
        claimed = await self._repo.claim_agent_task(agent_id)
        if claimed is None:
            raise RuntimeError("agent 未认领到任务")
        self.at_id = claimed["id"]
        self.claimed = claimed
        await self._repo.update_agent_task(claimed["id"], status="running")
        if self._wait_stop:
            for _ in range(200):                 # 等 master 下传停止信令
                cur = await self._repo.get_agent_task(claimed["id"])
                if cur["status"] in ("stopping", "force_stopping"):
                    break
                await asyncio.sleep(0.02)
        work_dir = self._tmp / "agent-side" / claimed["run_name"] / "s1"
        (work_dir / "logs").mkdir(parents=True, exist_ok=True)
        (work_dir / "logs" / "perf.log").write_text("agent log line\n",
                                                    encoding="utf-8")
        try:
            result, _snap, _req = await execute_tool(claimed["suite_raw"],
                                                     work_dir=work_dir)
        except Exception as exc:                 # fake 工具执行失败也照常回传
            payload = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        else:
            payload = serialize_result(result, work_dir)
        task_full = await self._repo.get_agent_task(claimed["id"])
        # 等 master 预建落地（work_dir/run_id 写入 agent_task.result，files
        # 上传通道的前提；真实 agent 由 409 重试兜底）
        for _ in range(200):
            if (task_full.get("result") or {}).get("work_dir"):
                break
            await asyncio.sleep(0.02)
            task_full = await self._repo.get_agent_task(claimed["id"])
        await receive_result(self._repo, task_full, payload)


@pytest.fixture()
def fast_polls(monkeypatch):
    """轮询间隔压到毫秒级（executor 轮询 + kit 停止桥）。"""
    monkeypatch.setattr("aite.service.suite_task.AGENT_POLL_INTERVAL_S", 0.05)
    monkeypatch.setattr("aite.core.taskkit.STOP_POLL_INTERVAL_S", 0.2)


@pytest.fixture()
def tmp_reports(monkeypatch, tmp_path):
    from aite import config

    monkeypatch.setattr(config, "DEFAULT_REPORTS_DIR", str(tmp_path / "reports"))
    return tmp_path / "reports"


@pytest.fixture(autouse=True)
def fake_tool():
    """白名单引擎名注册假工具（复用 test_agent.py 的 _FakePerfTool），teardown 恢复。"""
    from aite.tools.base import register_tool, unregister_tool
    from aite.tools.perf_adapter import PerfAdapter
    from tests.unit.test_agent import _FakePerfTool

    register_tool("evalscope-perf")(_FakePerfTool)
    yield
    unregister_tool("evalscope-perf")
    register_tool("evalscope-perf")(PerfAdapter)


def _spec(agent: str = "node-1") -> dict:
    return {
        "run_name": "agent-flow",
        "engine": "evalscope-perf",
        "target": {"type": "openai_compatible", "base_url": "http://x/v1",
                   "model": "m"},
        "perf": {"prompt": "p", "parallel": [2], "duration": 10},
        "agent": agent,
    }


async def _drive_scenario(tmp_path, *, stop: bool) -> dict:
    """kit 全链驱动：建 perf 任务 → run →（可选 stop）→ 模拟执行机回传 → 终态。"""
    from aite.core.taskkit import DomainTaskKit
    from aite.service.suite_task import SuiteTaskExecutor
    from aite.storage import repo_session
    from aite.storage.models import PerfTaskRow

    url = f"sqlite+aiosqlite:///{tmp_path / 'k.db'}"
    spec = _spec()

    async with repo_session(url) as repo:
        created = await repo.create_domain_task(PerfTaskRow, spec,
                                                name="agent-flow")
        task_id = created["id"]
        # 执行机先纳管再派发（dispatch_task 校验节点存在，真实流程同序）
        agent = await repo.register_agent("node-1", [], "t")
        kit = DomainTaskKit("perf", PerfTaskRow, SuiteTaskExecutor(), _Bus())
        await kit.run(repo, task_id)
        sim = _AgentSim(repo, tmp_path, wait_stop=stop)
        sim_task = asyncio.create_task(sim.run(agent["id"]))
        if stop:
            # 等认领落地（agent_task dispatched/running）再发停止
            for _ in range(200):
                tasks = await repo.list_agent_tasks(limit=5)
                if tasks and tasks[0]["status"] in ("dispatched", "running"):
                    break
                await asyncio.sleep(0.02)
            await kit.stop(repo, task_id, mode="graceful")
        final = await asyncio.wait_for(kit.wait(repo, task_id), timeout=20)
        await asyncio.wait_for(sim_task, timeout=20)
        agent_task = await repo.get_agent_task(sim.at_id)
        run = await repo.get_run((agent_task.get("result") or {}).get("run_id"))
        return {"final": final, "agent_task": agent_task, "run": run,
                "reports_dir": tmp_path / "reports"}


def test_agent_dispatch_roundtrip(tmp_path, fast_polls, tmp_reports):
    """spec.agent 全链：派发 → 认领执行回传 → 预建 run 复用 → 任务 succeeded。"""
    out = asyncio.run(_drive_scenario(tmp_path, stop=False))

    final = out["final"]
    assert final["status"] == "succeeded"
    # 预建 run 复用：执行历史轮 run_id == 回传 run_id == 任务 result.run_id
    run_id = final["result"]["run_id"]
    hist = (final.get("history") or [])[-1]
    assert hist["run_id"] == run_id
    assert out["agent_task"]["status"] == "done"
    assert out["agent_task"]["result"]["run_id"] == run_id
    assert out["agent_task"]["result"]["agent"] == "node-1"
    assert out["run"]["status"] == "passed"
    # executor 字段（前端执行机标识）+ 汇总与 reports 映射
    assert final["result"]["executor"] == "node-1"
    assert final["result"]["reports"].get("timeseries.json")
    assert final["result"]["reports"].get("perf.log")
    # master 侧产物目录重建：timeseries + 日志（终态 files 落盘）
    work_dir = Path(out["run"]["details"]["work_dir"])
    assert (tmp_path / "reports" / "agent") in work_dir.parents
    assert (work_dir / "timeseries.json").is_file()
    assert (work_dir / "logs" / "perf.log").read_text(
        encoding="utf-8") == "agent log line\n"


def test_agent_stop_flow(tmp_path, fast_polls, tmp_reports):
    """停止信令全链：stop → agent_task stopping → 回传部分产物 → 任务 cancelled
    且历史轮带 run_id（预建行复用），run 行收口 passed（部分产物入库）。"""
    out = asyncio.run(_drive_scenario(tmp_path, stop=True))

    final = out["final"]
    assert final["status"] == "cancelled"
    run_id = (final.get("history") or [])[-1].get("run_id")
    assert run_id, "取消轮历史必须带预建 run_id"
    assert out["agent_task"]["status"] == "done"
    assert out["agent_task"]["result"]["run_id"] == run_id
    assert out["run"]["status"] == "passed"
    # 取消任务的 result 键为 None（_finish_cancelled 不写 result），产物追溯走历史轮 run_id
