"""suite 型域任务执行器：functional / accuracy / perf 三域共用（domain-backends.md §6）。

spec 即 suite raw（与 CLI `aite run`、POST /runs 的 YAML/dict 同构），统一经
execute_suite 引擎管道执行（tool 域 subprocess 三连 / 自研域 engine），结果落
公共 run 存储，任务表 result 只存概要引用。停止语义（两段式）：立即停止 =
cancel_event 协作（工具域子进程经监督循环排空收尾）；强制停止 = force_event
（监督循环直接杀进程树，在途请求即弃）。

远程执行分流（2026-11-29）：spec 顶层 ``agent: <执行机名>``（PerfFormDrawer
「执行机」下拉产物）→ 不在本地执行，走 agent_service.dispatch_task 派发
（拉取式协议：agent 心跳认领 → 执行 → 回传）。master 预建 run 行/work_dir
保持 running 即时可见（运行中日志/db 快照经 files 端点增量落盘同目录），
轮询 agent_task 终态后组同形 suite_summary；停止信令经 agent_task 状态
stopping/force_stopping 下传（agent 轮询消费置 ToolRunControl 事件，产物
照常回传，复用预建 run 行收口）。
"""

from __future__ import annotations

import asyncio
import contextlib

from aite.core.taskkit import TaskExecutor, TaskRunContext
from aite.service.run_service import execute_suite
from aite.service.version_results import archive_maybe

AGENT_POLL_INTERVAL_S = 3.0   # master 等 agent_task 终态的轮询间隔


class SuiteRunError(RuntimeError):
    """run 级失败（report.status=error：框架/评测基建挂了，run 没跑成）→
    任务层必须 failed。与评估结论 failed（指标低分/用例没过，run 跑成了）
    严格区分：前者不抛错会被 taskkit 收口 succeeded，任务列表「已成功」
    掩盖真实故障，错误文本也只在 run 行里前端不可见（owner 2026-11-15）。"""


def run_error_text(report) -> str:
    """error 报告 → 任务层 error 文案（details.error 由引擎/工具适配层统一落）。"""
    detail = str((getattr(report, "details", None) or {}).get("error") or "").strip()
    if detail:
        return f"run 执行失败: {detail}"
    return (f"run 执行失败（status=error，run_id={getattr(report, 'run_id', None)}，"
            "无错误详情）")


def suite_summary(report) -> dict:
    """RunReport → 套件型任务统一概要（suite 型域任务 result 形态，§10）。"""
    summary = {
        "run_id": report.run_id,
        "run_name": report.run_name,
        "status": report.status,
        "total_cases": report.total_cases,
        "error_cases": report.error_cases,
        "reports": report.details.get("reports", {}),
    }
    summary.update(evaluation_stats(report))
    return summary


def evaluation_stats(report) -> dict:
    """评估层用例统计（functional pytest 行专有；其他域无 pytest: 行 → 空缺省）。

    与 version_results.extract_dimensions 同源口径：dataset=pytest:<场景> 行的
    value=场景通过率、count=用例数，按 count 加权。执行层 status（阈值未配置时
    进程跑完即 passed，≠用例全过）之外的评估层真值，任务列表直读免二次查询。
    """
    rows = [s for s in getattr(report, "summaries", None) or []
            if (getattr(s, "dataset", None) or "").startswith("pytest:")
            and s.value is not None]
    if not rows:
        return {}
    total = sum(s.count or 0 for s in rows)
    rate = (sum((s.value or 0) * (s.count or 0) for s in rows) / total) if total else None
    passed = sum(round((s.value or 0) * (s.count or 0)) for s in rows)
    return {"pass_rate": round(rate, 6) if rate is not None else None,
            "evaluated_cases": total, "passed_cases": passed}


class SuiteTaskExecutor(TaskExecutor):
    """spec = suite raw；result 见 suite_summary（域差异化结果视图在 C1-C4
    展示端点层做）。functional 域任务终态后顺手归档版本结果（spec.version
    标注才归档；失败仅告警，见 version_results.archive_maybe）。spec.agent
    非空时改派远程执行机执行（见 _execute_on_agent）。"""

    async def execute(self, ctx: TaskRunContext) -> dict:
        if ctx.spec.get("agent"):
            return await self._execute_on_agent(ctx)
        # 普通运行/重跑固定 resume=False 真执行（断点续推复用会让重跑瞬完成不跑样本，
        # owner 2026-11-12 反馈「重跑没跑成功」）；续推只在显式档位放开——ctx.resume
        # 由 resume 触发传入（accuracy 专有端点），与 CLI `aite run --resume` 同语义
        from aite.tools.base import ToolRunControl  # 懒导入：service 不在顶层依赖 tools

        control = ToolRunControl(cancel_event=ctx.cancel_event,
                                 force_event=ctx.force_event)
        report = await execute_suite(ctx.spec, ctx.repo,
                                     event_cb=ctx.emit_raw,
                                     resume=ctx.resume or False,
                                     run_cb=ctx.run_cb, control=control)
        await archive_maybe(ctx.repo, ctx.spec, report)
        if report.status == "error":
            raise SuiteRunError(run_error_text(report))
        return suite_summary(report)

    async def cancel(self, ctx: TaskRunContext) -> None:
        """停止请求钩子：本地路径置事件即可；agent 分流路径还需把停止信令
        写进 agent_task（stopping/force_stopping），agent 侧轮询消费。"""
        ctx.cancel_event.set()
        agent_task_id = getattr(ctx, "agent_task_id", None)
        if agent_task_id is None:
            return
        mode = "force_stopping" if ctx.force_event.is_set() else "stopping"
        # RISK: master→agent 停止信令落点之一（execute 轮询循环里同款双保险）
        with contextlib.suppress(Exception):
            await ctx.repo.update_agent_task(agent_task_id, status=mode)

    # ------------------------------------------------------- 远程执行分流
    async def _execute_on_agent(self, ctx: TaskRunContext) -> dict:
        """远程执行：派发 → 预建 run 行（running 即时可见，停止/失败轮也有
        run_id 可追溯）→ 轮询 agent_task 终态 → 统一组 suite_summary。

        停止信令双保险：kit stop 钩子（cancel 覆写）+ 本轮询循环检测 ctx
        事件，都把 stopping/force_stopping 落 agent_task；agent 侧执行循环
        轮询消费后照常回传（部分产物），master 复用预建 run 行收口。"""
        from aite.service import agent_service
        from aite.tools import parse_tool_suite

        agent_name = str(ctx.spec.get("agent") or "").strip()
        if not agent_name:
            raise SuiteRunError("spec.agent 为空（须为执行机名称）")
        dispatched = await agent_service.dispatch_task(ctx.repo, ctx.spec,
                                                       node=agent_name)
        at_id = dispatched["id"]
        ctx.agent_task_id = at_id
        req, cfg_snapshot = parse_tool_suite(ctx.spec)
        work_dir = agent_service.agent_work_dir(req.run_name)
        work_dir.mkdir(parents=True, exist_ok=True)
        suite_id = await ctx.repo.upsert_suite(req.run_name, cfg_snapshot)
        run_id = await ctx.repo.create_run(req.run_name, cfg_snapshot, suite_id)
        if ctx.run_cb is not None:
            await ctx.run_cb(run_id)
        # RISK: 预建 run 行复用是 run_id 稳定的前提——回传侧 receive_result
        # 按 agent_task.result.run_id/work_dir 复用同一行，两侧约定键不可改名
        await ctx.repo.update_agent_task(
            at_id, result={"run_id": run_id, "work_dir": str(work_dir),
                           "agent": agent_name})
        ctx.emit({"note": f"已派发到执行机 {agent_name}（agent_task={at_id[:8]}）"})
        return await self._await_agent_result(ctx, at_id)

    async def _await_agent_result(self, ctx: TaskRunContext,
                                  at_id: str) -> dict:
        """轮询 agent_task：终态出结果；ctx 停止事件 → 下传信令后继续等回传
        （部分产物收口）。执行机被下线/注销导致任务永不认领时，靠 kit 停止
        桥升级强停（stop_timeout + STOP_FORCE_GRACE 后 cancel 句柄）兜底退出。"""
        from aite.service import agent_service

        while True:
            current = await ctx.repo.get_agent_task(at_id)
            if current is None:
                raise SuiteRunError(f"agent 任务丢失: {at_id}")
            if current["status"] in agent_service.AGENT_TASK_TERMINAL:
                return await self._agent_summary(ctx, current)
            if ctx.force_event.is_set():
                await ctx.repo.update_agent_task(at_id, status="force_stopping")
            elif ctx.cancel_event.is_set():
                await ctx.repo.update_agent_task(at_id, status="stopping")
            await asyncio.sleep(AGENT_POLL_INTERVAL_S)

    async def _agent_summary(self, ctx: TaskRunContext, current: dict) -> dict:
        """agent_task 终态 → suite_summary 同形结果（run 行权威口径）；
        executor 带执行机名（前端详情页展示，本机路径无此键 = 本机执行）。"""
        meta = current.get("result") or {}
        run_id = meta.get("run_id") or ctx.run_id
        run = await ctx.repo.get_run(run_id) if run_id else None
        if current["status"] != "done" or run is None:
            raise SuiteRunError(
                f"执行机回传异常（agent_task={current['status']}，"
                f"run_id={run_id}）：{current.get('error') or '无回传错误详情'}")
        if run["status"] == "error":
            detail = str((run.get("details") or {}).get("error") or "").strip()
            raise SuiteRunError(f"run 执行失败: {detail}" if detail else
                                f"run 执行失败（status=error，run_id={run_id}，"
                                "无错误详情）")
        details = run.get("details") or {}
        return {
            "run_id": run_id,
            "run_name": run.get("run_name"),
            "status": run.get("status"),
            "total_cases": run.get("total_cases"),
            "error_cases": run.get("error_cases"),
            "reports": details.get("reports", {}),
            "executor": meta.get("agent"),
        }
