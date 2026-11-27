"""性能压测脚本库（编排 spec 快照）service：CRUD + 保存时同口径校验。

1 脚本 = 1 份可复用的 perf 任务 spec JSON 快照（PerfScriptRow，DB 存储）——
「复制/编辑」都在快照层进行，发起压测时整包 spec 交给 perf 任务创建链路，
深度校验（负载/数据集/摸高参数等）由任务创建兜底。保存时做轻校验提前拦截：
形状（module/engine/perf.mode）+ SLA/阈值直接复用 perf_common 的
``resolve_sla`` / ``validate_metric_rules``（与两适配器运行前校验同一函数，
口径不会漂移）。异常约定对标 functional_assets：FileExistsError→409、
FileNotFoundError→404、ValueError→422。
"""

from __future__ import annotations

from typing import Any

from aite.tools.perf_common import resolve_sla, validate_metric_rules

PERF_ENGINES = ("evalscope-perf", "locust")
PERF_MODES = ("baseline", "ramp", "probe", "soak")


def validate_script_spec(spec: Any) -> None:
    """保存时轻校验：形状 + SLA/阈值与运行时同函数校验（提前拦截保存即错配置）。

    spec 形状 = PerfFormDrawer collectSpec 产物 {module:"perf", engine, perf,
    target, run_name, version, tools.metric_thresholds}。
    """
    if not isinstance(spec, dict):
        raise ValueError("spec 须为对象（{module, engine, perf, target, ...}）")
    if spec.get("module") != "perf":
        raise ValueError(f'spec.module 须为 "perf"，得到 {spec.get("module")!r}')
    engine = spec.get("engine")
    if engine not in PERF_ENGINES:
        raise ValueError(f"spec.engine 须为 {' / '.join(PERF_ENGINES)}，得到 {engine!r}")
    perf = spec.get("perf")
    if not isinstance(perf, dict):
        raise ValueError("spec.perf 须为对象（负载/模式/时长/SLA 配置）")
    mode = perf.get("mode")
    if mode not in PERF_MODES:
        raise ValueError(f"perf.mode 须为 {' / '.join(PERF_MODES)}，得到 {mode!r}")
    # RISK: 与 perf_adapter.py:862 / locust_adapter.py:321 同款调用面——locust
    # 无逐档熔断（allow=False），配了 ramp.sla/rate.sla 在此即拒
    sla = resolve_sla(perf, allow=(engine != "locust"))
    if sla and mode == "probe":
        raise ValueError("perf.ramp.sla / perf.rate.sla 与 mode=probe 互斥"
                         "（probe 自带 sla 判据：probe.sla）")
    metric_rules = (spec.get("tools") or {}).get("metric_thresholds")
    if isinstance(metric_rules, list):
        validate_metric_rules(metric_rules)


async def list_scripts(repo: Any) -> list[dict]:
    return await repo.list_perf_scripts()


async def get_script(repo: Any, script_id: str) -> dict:
    script = await repo.get_perf_script(script_id)
    if script is None:
        raise FileNotFoundError(f"perf 脚本不存在: {script_id}")
    return script


async def create_script(repo: Any, *, name: str, spec: dict) -> dict:
    name = _clean_name(name)
    validate_script_spec(spec)
    dup = await repo.find_perf_script_by_name(name)
    if dup is not None:
        raise FileExistsError(f"同名脚本已存在: {name}（可改名保存，或编辑原脚本）")
    return await repo.create_perf_script(name=name, spec=spec)


async def update_script(repo: Any, script_id: str, *,
                        name: str | None = None,
                        spec: dict | None = None) -> dict:
    fields: dict[str, Any] = {}
    if name is not None:
        fields["name"] = _clean_name(name)
    if spec is not None:
        validate_script_spec(spec)
        fields["spec"] = spec
    if not fields:
        raise ValueError("无可更新字段（name / spec 至少给一个）")
    if "name" in fields:
        dup = await repo.find_perf_script_by_name(fields["name"], exclude_id=script_id)
        if dup is not None:
            raise FileExistsError(f"同名脚本已存在: {fields['name']}")
    updated = await repo.update_perf_script(script_id, **fields)
    if updated is None:
        raise FileNotFoundError(f"perf 脚本不存在: {script_id}")
    return updated


async def delete_script(repo: Any, script_id: str) -> dict:
    if not await repo.delete_perf_script(script_id):
        raise FileNotFoundError(f"perf 脚本不存在: {script_id}")
    return {"deleted": True, "id": script_id}


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("脚本名称不可为空")
    return name
