"""Agents: 执行机注册/心跳派发/结果回传（模块 G，拉取式 agent 通道）。

agent 只做出站 HTTP：注册 → 心跳（响应携带派发任务）→ 执行 → 回传。
所有端点走全局 auth_guard（配置 AITE_WEB_TOKEN 时 agent 需带同一 token）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from aite.service import agent_service
from aite.web.deps import get_state

router = APIRouter(tags=["agents"])


class RegisterIn(BaseModel):
    name: str
    labels: list[str] = []
    version: str | None = None


class HeartbeatIn(BaseModel):
    current_task_id: str | None = None


class AgentTaskIn(BaseModel):
    config: dict[str, Any]           # suite raw（含 engine）
    node: str | None = None          # 执行机名称或 id（缺省 = 任意空闲节点认领）


class ResultIn(BaseModel):
    payload: dict[str, Any]          # {status, rows, raw_score, ..., timeseries}


class FileUploadIn(BaseModel):
    path: str                        # work_dir 相对路径（穿越校验后落盘）
    mode: str = "replace"            # append=日志增量 / replace=db 快照等（原子替换）
    encoding: str = "utf8"           # utf8 | gzip_b64
    data: str = ""                   # 按 encoding 解码后落盘的内容


@router.post("/agents/register")
async def register(body: RegisterIn, state: Any = Depends(get_state)):
    await agent_service.sweep_stale(state.repo)
    agent = await state.repo.register_agent(body.name, body.labels, body.version)
    return agent


@router.post("/agents/{agent_id}/heartbeat")
async def heartbeat(agent_id: str, body: HeartbeatIn,
                    state: Any = Depends(get_state)):
    """心跳即派发：响应携带认领到的任务（无任务则 null），免独立拉取端点。"""
    node = await state.repo.heartbeat_agent(agent_id, body.current_task_id)
    if node is None:
        raise HTTPException(404, "agent not registered")
    task = await state.repo.claim_agent_task(agent_id)
    return {"heartbeat": "ok", "task": task}


@router.get("/agents")
async def list_agents(state: Any = Depends(get_state)):
    await agent_service.sweep_stale(state.repo)
    items = await state.repo.list_agents()
    return {"items": items, "count": len(items)}


@router.delete("/agents/{agent_id}")
async def delete_agent(agent_id: str, state: Any = Depends(get_state)):
    """移除执行机节点（纳管页删除按钮）：有在途任务拒删 409（先停任务），
    行不存在 404。历史 agent_task 行保留审计（node_id 悬挂）。"""
    outcome = await state.repo.delete_agent(agent_id)
    if outcome is None:
        raise HTTPException(404, "agent not registered")
    if not outcome["deleted"]:
        raise HTTPException(409, f"执行机有 {outcome['active_tasks']} 个在途任务"
                                 "（含停止中），先停止/收口后再删除")
    return {"deleted": True}


@router.post("/agent-tasks")
async def create_agent_task(body: AgentTaskIn, state: Any = Depends(get_state)):
    try:
        return await agent_service.dispatch_task(state.repo, body.config, body.node)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/agent-tasks")
async def list_agent_tasks(state: Any = Depends(get_state), limit: int = 50):
    await agent_service.sweep_stale(state.repo)
    items = await state.repo.list_agent_tasks(limit=limit)
    return {"items": items, "count": len(items)}


@router.get("/agent-tasks/{task_id}")
async def get_agent_task(task_id: str, state: Any = Depends(get_state)):
    task = await state.repo.get_agent_task(task_id)
    if not task:
        raise HTTPException(404, "task not found")
    return task


@router.post("/agent-tasks/{task_id}/files")
async def upload_agent_task_file(task_id: str, body: FileUploadIn,
                                 state: Any = Depends(get_state)):
    """运行中产物增量上传（拉取式协议的观测通道）：agent 把日志追加（utf8 /
    append）与 benchmark_data.db 快照（gzip_b64 / replace）周期上传，master
    落盘派发期预建的 work_dir——现有读取链路（日志 tab / partial timeseries）
    零改动生效。终态产物走 result payload.files，不经此端点。"""
    task = await state.repo.get_agent_task(task_id)
    if not task:
        raise HTTPException(404, "task not found")
    if task["status"] not in (*agent_service.AGENT_TASK_ACTIVE,
                              *agent_service.AGENT_TASK_STOPPING):
        raise HTTPException(409, f"task in non-receivable state: {task['status']}")
    work_dir = (task.get("result") or {}).get("work_dir")
    if not work_dir:
        raise HTTPException(409, "agent task has no staged work_dir（未经 "
                                "SuiteTaskExecutor 派发，无增量通道）")
    try:
        staged = agent_service.stage_transfer_file(
            Path(work_dir), body.path,
            mode=body.mode, encoding=body.encoding, data=body.data)
    except ValueError as exc:            # 路径穿越 / mode·encoding 非法 / base64 坏
        raise HTTPException(422, str(exc)) from exc
    except PermissionError as exc:       # master 侧正读旧快照（partial 管线）
        raise HTTPException(409, f"产物正被读取占用，agent 下轮重传: {exc}") from exc
    except (OSError, EOFError) as exc:   # gzip 解码失败等
        raise HTTPException(422, f"产物解码/落盘失败: {exc}") from exc
    return {"staged": str(staged)}


@router.post("/agent-tasks/{task_id}/result")
async def agent_task_result(task_id: str, body: ResultIn,
                            state: Any = Depends(get_state)):
    """agent 回传结果：master 重建产出目录并走统一入库链路。"""
    task = await state.repo.get_agent_task(task_id)
    if not task:
        raise HTTPException(404, "task not found")
    if task["status"] not in (*agent_service.AGENT_TASK_ACTIVE,
                              *agent_service.AGENT_TASK_STOPPING):
        # 停止中（stopping/force_stopping）同样接收：agent 排空/截断后的
        # 部分产物照常入库（与本地优雅停止「run 跑成了」口径一致）
        raise HTTPException(409, f"task in non-receivable state: {task['status']}")
    run = await agent_service.receive_result(state.repo, task, body.payload)
    return {"task_id": task_id, **run}
