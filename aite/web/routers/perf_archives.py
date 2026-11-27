"""压测版本归档端点（手动归档 + 人工参数 + 对比矩阵）。

POST /perf/archives 手动归档一档（run 结果快照 + 人工 KV 参数）；GET 列表 /
GET compare 对比矩阵 / PATCH 补录修订人工参数 / DELETE 下架。compare 是静态
段，必须声明在 /{archive_id} 之前（FastAPI 按声明序匹配，datasets settings
同款坑，AGENTS 有前科）。
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from aite.service import perf_archives as parchives
from aite.web.deps import get_state

router = APIRouter(tags=["perf"])


class ArchiveIn(BaseModel):
    run_id: str
    version: str
    params: dict[str, Any] | None = None
    notes: str = ""
    task_id: str | None = None
    task_name: str | None = None


class ArchivePatchIn(BaseModel):
    params: dict[str, Any] | None = None
    notes: str | None = None
    version: str | None = None


@contextmanager
def _archive_errors():
    """服务层 / 仓储异常 → HTTP：KeyError / FileNotFoundError 404、
    FileExistsError 409、ValueError 422（functional._asset_errors 同款映射）。"""
    try:
        yield
    except FileExistsError as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/perf/archives", status_code=201)
async def create_archive(body: ArchiveIn, state: Any = Depends(get_state)):
    # RISK: 写库（perf_archive 插入）——同 run 重复归档 409，不覆盖既有档
    with _archive_errors():
        return await parchives.archive_from_run(
            state.repo, run_id=body.run_id, version=body.version,
            params=body.params, notes=body.notes, task_id=body.task_id,
            task_name=body.task_name)


@router.get("/perf/archives")
async def list_archives(version: str | None = None,
                        state: Any = Depends(get_state)):
    items = await state.repo.list_perf_archives(version=version)
    return {"items": items, "count": len(items)}


@router.get("/perf/archives/compare")
async def compare_archives(ids: str, baseline: str | None = None,
                           state: Any = Depends(get_state)):
    """ids 逗号分隔 ≥2 个（顺序即对比列序）；baseline 缺省取第一个。"""
    with _archive_errors():
        return await parchives.compare(state.repo, ids=ids.split(","),
                                       baseline=baseline)


@router.patch("/perf/archives/{archive_id}")
async def patch_archive(archive_id: str, body: ArchivePatchIn,
                        state: Any = Depends(get_state)):
    # RISK: 写库（人工参数/备注/版本修订）——exclude_unset 保只动给出的字段
    with _archive_errors():
        fields = body.model_dump(exclude_unset=True)
        if not fields:
            raise ValueError("没有需要更新的字段（params/notes/version 至少给一个）")
        return await state.repo.update_perf_archive(archive_id, **fields)


@router.delete("/perf/archives/{archive_id}", status_code=204)
async def delete_archive(archive_id: str, state: Any = Depends(get_state)):
    # RISK: 删除操作——归档不可恢复，前端确认后调用
    with _archive_errors():
        await state.repo.delete_perf_archive(archive_id)
