"""pytest 适配器（模块 D：功能测试执行引擎）。

suite yaml 写 ``engine: pytest`` 即路由到本适配器；一个场景 = 一个子目录
（数据驱动 ``cases.jsonl`` 或手写 ``test_*.py``），逐场景 subprocess
跑 ``python -m pytest``，从 junit-xml 收集 ``pass_rate``，复用平台的
入库 / 阈值 / 趋势链路。场景全部用户自管：``tools.tests_dir`` 指定，
缺省 = 平台托管场景根（``config.DEFAULT_FUNCTIONAL_SCENARIOS_DIR``，
与资产层同源）。

- 模型访问经 ``-p aite.functional.harness`` 插件按导入路径加载（安装/源码环境
  行为一致，规避 conftest confcutdir 陷阱）
- 退出码 0/1 = 正常（有失败用例）；2/3/4/5 = 执行异常，抛错走 run 级 error
- ``tools.datasets``：可空 = 跑全部子目录，非空时作为子目录名筛选
- ``tools.cases``：用例 id 数组（省略 = 全部），单用例问题复现。精确定向
  ``cases.jsonl::<id>`` nodeid（非 -k 子串匹配，打错 id 显式报错）；id 在任一
  选中场景存在即合法，无匹配 id 的场景整场景跳过（日志可见）；仅支持
  cases.jsonl 数据驱动场景。repeat 用例：指定原 id 选中其全部轮次
  （id / id[r2]…），``id[r3]`` 精确复现单轮
- ``limit_per_subset`` 对 pytest 无语义，忽略
- 阈值：显式 ``metric_thresholds: {pass_rate: x}`` 优先；``auto`` → 1.0
  （功能测试零容忍口径）；不配则无判定
"""

from __future__ import annotations

import json
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from aite import config
from aite.tools.base import (
    ToolAdapter,
    ToolMetricRow,
    ToolRunRequest,
    ToolRunResult,
    api_endpoint,
    register_tool,
    run_sync_in_thread,
)
from aite.tools.subproc import run_tool_subprocess
from aite.utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_TIMEOUT = 1800   # 单场景总超时（秒），req.extra.timeout 可覆盖

# 任务级默认生成参数不允许覆盖的请求体保留键（model 由 target 决定，messages 由用例决定）
_GEN_PARAMS_FORBIDDEN = ("model", "messages")


def _validate_gen_params(raw: Any) -> dict:
    """任务级默认生成参数（``tools.extra_args.gen_params``）校验归一。

    dict + 字符串键；拒绝 ``_`` 前缀（下划线键是请求构造控制键，属用例级
    params 语义，任务级混入会污染请求构造）与保留键。缺省/空返回 {}。
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("tools.extra_args.gen_params 须为对象（键值生成参数默认值）")
    out: dict = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            raise ValueError(f"gen_params 键须为字符串：{key!r}")
        if key.startswith("_"):
            raise ValueError(
                f"gen_params 键 {key!r} 以下划线开头（下划线前缀是请求构造"
                "控制键，仅用例级 params 支持）")
        if key in _GEN_PARAMS_FORBIDDEN:
            raise ValueError(
                f"gen_params 不允许覆盖保留键 {key!r}"
                "（model 由 target 决定，messages 由用例决定）")
        out[key] = value
    return out


HARNESS_PLUGIN = "aite.functional.harness"
PASS_RATE = "pass_rate"


def _scenario_total(root: Path, name: str, wanted: list[str] | None) -> int | None:
    """场景预期用例数（partial 进度分母）：cases 过滤 = 选中 nodeid 数；
    数据驱动全量 = cases.jsonl 用例数（repeat 展开）；手写 test_*.py 场景
    收集前未知 → None。坏 fixture 降级 None（分母缺失即可，场景内照常 fail）。"""
    if wanted is not None:
        return len(wanted)
    jsonl = root / name / "cases.jsonl"
    if not jsonl.is_file():
        return None
    from aite.functional.harness import load_cases  # 懒加载：tools 包不硬依赖 pytest
    try:
        return len(load_cases(jsonl))
    except ValueError:
        return None


def _available_scenarios(root: Path) -> list[str]:
    """枚举 root 下的直接子目录名（= 可用场景）。

    场景形态两种：数据驱动（含 cases.jsonl）或手写用例（含 test_*.py）。
    """
    if not root.is_dir():
        raise ValueError(f"功能测试目录不存在: {root}")
    names = sorted(d.name for d in root.iterdir()
                   if d.is_dir() and (any(d.glob("test_*.py"))
                                      or (d / "cases.jsonl").is_file()))
    if not names:
        raise ValueError(f"{root} 下没有含 cases.jsonl 或 test_*.py 的场景子目录")
    return names


def _unknown_scenarios_error(unknown: list[str], root: Path,
                             available: list[str]) -> ValueError:
    """未知场景报错：区分「目录在但无用例（空壳）」与「真不存在」。

    空壳 = 资产层「新建场景」只写 manifest.json、还没录入脚本派生
    cases.jsonl——给可行动指引（先录脚本）而不是笼统的「未知」。
    """
    empty = [s for s in unknown if (root / s).is_dir()]
    missing = [s for s in unknown if not (root / s).is_dir()]
    msg = f"功能场景不可跑: {unknown}；"
    if empty:
        msg += (f"未录入用例（需 cases.jsonl 或 test_*.py，"
                f"先到评估场景页录入脚本）: {empty}；")
    if missing:
        msg += f"不存在: {missing}；"
    return ValueError(msg + f"可跑: {available}")


def _hit(case_id: str, run_id: str) -> bool:
    """cases 过滤命中规则：原 id 命中其全部 repeat 轮次（run_id / run_id[rN]），
    id[rN] 精确单轮。"""
    return run_id == case_id or run_id.startswith(f"{case_id}[r")


def _resolve_case_filter(names: list[str], root: Path,
                         case_filter: list[str]) -> dict[str, list[str]]:
    """用例级过滤（tools.cases）解析：场景 → 选中用例 id 清单。

    打错 id 显式报错并列出可用清单；场景必须有 cases.jsonl（用例级过滤仅支持
    数据驱动场景）。"""
    from aite.functional.harness import load_cases  # 懒加载：tools 包不硬依赖 pytest
    ids_by_scenario: dict[str, list[str]] = {}
    for n in names:
        jsonl = root / n / "cases.jsonl"
        if not jsonl.is_file():
            raise ValueError(
                f"用例级过滤（tools.cases）仅支持 cases.jsonl 数据驱动场景: {root / n}")
        ids_by_scenario[n] = [c.id for c in load_cases(jsonl)]
    all_ids = {i for ids in ids_by_scenario.values() for i in ids}
    unknown = [c for c in case_filter if not any(_hit(c, i) for i in all_ids)]
    if unknown:
        raise ValueError(f"未知用例 id: {unknown}；可用: {sorted(all_ids)}")
    return ids_by_scenario


@register_tool("pytest")
class PytestAdapter(ToolAdapter):
    name = "pytest"

    def build_config(self, req: ToolRunRequest) -> dict:
        """解析场景目录 → 执行计划（纯函数：argv / env / 超时映射，可单测）。"""
        root = Path(req.tests_dir) if req.tests_dir \
            else Path(config.DEFAULT_FUNCTIONAL_SCENARIOS_DIR)
        available = _available_scenarios(root)
        if req.datasets:
            unknown = [s for s in req.datasets if s not in available]
            if unknown:
                raise _unknown_scenarios_error(unknown, root, available)
            names = list(req.datasets)
        else:
            names = available

        model = str(req.target.get("model") or "").strip()
        if not model:
            raise ValueError("pytest engine 需要 target.model")
        url, api_key = api_endpoint(req.target)
        env = {
            "AITE_FT_BASE_URL": url,
            "AITE_FT_MODEL": model,
            "AITE_FT_API_KEY": api_key,
            "PYTHONIOENCODING": "utf-8",   # 子进程 stdio 统一 utf-8，日志不乱码
        }
        gen_params = _validate_gen_params(req.extra.get("gen_params"))
        if gen_params:
            # 任务级默认生成参数 → 子进程 env（JSON）；harness 在用例 params
            # 之下合并进请求体（用例 params 同键优先）
            env["AITE_FT_GEN_PARAMS"] = json.dumps(gen_params, ensure_ascii=False)  # RISK: 子进程环境注入（env JSON 坏值由 harness 侧静默兜底）
        timeout = int(req.extra.get("timeout", DEFAULT_TIMEOUT))

        case_filter = list(req.cases) if req.cases else None
        ids_by_scenario = (_resolve_case_filter(names, root, case_filter)
                           if case_filter else None)

        scenarios: list[dict] = []
        skipped: list[str] = []
        for n in names:
            targets = [str(root / n)]
            wanted = None
            if case_filter:
                wanted = [i for i in ids_by_scenario[n]
                          if any(_hit(c, i) for c in case_filter)]
                if not wanted:   # 该场景没有要复现的用例 → 整场景跳过
                    skipped.append(n)
                    continue
                targets = [f"{root / n / 'cases.jsonl'}::{i}" for i in wanted]
            scenarios.append({
                "name": n,
                "targets": targets,
                "total": _scenario_total(root, n, wanted),
                "junit_xml": str(req.work_dir / "junit" / f"{n}.xml"),
                "log": str(req.work_dir / "logs" / f"{n}.log"),
                # 逐用例原始记录落盘路径（输入/输出/断言）→ 平台用例级数据源
                "results": str(req.work_dir / "results" / f"{n}.jsonl"),
            })
        argv = {s["name"]: [
            # -u：stdout/stderr 不块缓冲——场景日志 fd 直通落盘后运行中逐行可见
            sys.executable, "-u", "-m", "pytest", *s["targets"],
            f"--junitxml={s['junit_xml']}",
            "-p", HARNESS_PLUGIN,
            "-p", "no:cacheprovider",     # 不在 rootdir 落 .pytest_cache
            # 主套件把 fixtures 列入 norecursedirs（防误收集），显式传目录仍会被拦，
            # 统一清空兜底（pytest 行为：显式目录参数同样受 norecursedirs 过滤）
            "-o", "norecursedirs=",
            # 清空继承的根 addopts（如主套件 -n auto）——内层场景必须串行，
            # 否则嵌套 xdist worker 放大开销
            "-o", "addopts=",
        ] for s in scenarios}
        return {"scenarios": scenarios, "argv": argv, "env": env,
                "timeout": timeout, "skipped": skipped}

    async def run(self, req: ToolRunRequest) -> ToolRunResult:
        cfg = self.build_config(req)
        if cfg["skipped"]:
            logger.info("用例过滤跳过场景（无匹配用例）: %s", cfg["skipped"])
        # 预期用例数落盘（partial 进度分母）：results/*.jsonl 只记已完成的，
        # 「已完成 n/m」的分母从这里来（partial_stats 按 work_dir 独立读取）
        totals = {s["name"]: s["total"] for s in cfg["scenarios"]
                  if s.get("total") is not None}
        (req.work_dir / "results").mkdir(parents=True, exist_ok=True)
        (req.work_dir / "results" / "_totals.json").write_text(
            json.dumps(totals, ensure_ascii=False), encoding="utf-8")
        cb = req.progress_cb
        for sc in cfg["scenarios"]:
            # RISK: 进度帧必须在事件循环线程发——run_tool_suite.progress_cb 内
            # asyncio.create_task 在工作线程调用会炸，别挪进 _run_one
            if cb:
                cb({"type": "progress", "stage": "scenario_start",
                    "scenario": sc["name"], "note": f"场景 {sc['name']} 执行中"})
            rc = await run_sync_in_thread(self._run_one, sc, cfg)
            if cb:
                cb({"type": "progress", "stage": "scenario_done",
                    "scenario": sc["name"], "exit": rc,
                    "note": f"场景 {sc['name']} 完成（exit={rc}）"})
        return self.collect(req)

    def _run_one(self, sc: dict, cfg: dict) -> int:
        """单场景 subprocess 执行；stdout/stderr fd 直通流式落日志（运行中增量
        可见，harness 逐 case 标记同文件追加），异常退出码抛错。

        返回退出码供 run() 发场景完成帧（0=全过 1=有失败用例属正常完成）。"""
        for key in ("junit_xml", "log", "results"):
            Path(sc[key]).parent.mkdir(parents=True, exist_ok=True)
        env_extra = {**cfg["env"], "AITE_FT_RESULTS": sc["results"],
                     "AITE_FT_LOG": sc["log"]}
        log_prefix = f"[aite] {time.strftime('%H:%M:%S')} 场景 {sc['name']} 开始\n"
        rc, _out, _err = run_tool_subprocess(
            cfg["argv"][sc["name"]], log_path=Path(sc["log"]), timeout=cfg["timeout"],
            env_extra=env_extra, log_prefix=log_prefix, stream_log=True)
        if rc is None:
            raise RuntimeError(f"功能场景 {sc['name']} 超时（{cfg['timeout']}s）")
        if rc not in (0, 1):   # 0=全过 1=有失败用例；2+ = 执行异常
            log_p = Path(sc["log"])
            tail = log_p.read_text(encoding="utf-8", errors="replace")[-2000:] \
                if log_p.is_file() else ""
            raise RuntimeError(
                f"功能场景 {sc['name']} 执行异常（exit={rc}），"
                f"日志: {sc['log']}\n{tail}")
        with open(sc["log"], "a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"[aite] {time.strftime('%H:%M:%S')} "
                     f"场景 {sc['name']} 完成（exit={rc}）\n")
        return rc

    def collect(self, req: ToolRunRequest) -> ToolRunResult:
        """解析各场景 junit-xml → 场景级 pass_rate 行。"""
        cfg = self.build_config(req)   # 纯函数，重复调用无副作用
        out = ToolRunResult()
        for sc in cfg["scenarios"]:
            xml_path = Path(sc["junit_xml"])
            if not xml_path.is_file():
                raise RuntimeError(f"缺少 junit 报告: {xml_path}")
            tests = failures = errors = skipped = 0
            for suite in ET.parse(xml_path).getroot().iter("testsuite"):
                tests += int(suite.get("tests", 0))
                failures += int(suite.get("failures", 0))
                errors += int(suite.get("errors", 0))
                skipped += int(suite.get("skipped", 0))
            denom = tests - skipped   # skipped 剔除分母；count 同口径，overall 加权才准确
            if denom <= 0:
                raise RuntimeError(f"功能场景 {sc['name']} 未收集到用例（tests={tests}）")
            rate = (tests - failures - errors - skipped) / denom
            thr = req.metric_thresholds.get(PASS_RATE)
            if thr is None and req.auto_thresholds:
                thr = 1.0   # 功能测试零容忍口径
            out.rows.append(ToolMetricRow(
                dataset=f"pytest:{sc['name']}", metric=PASS_RATE,
                value=rate, count=denom, threshold=thr,
                passed=(rate >= thr) if thr is not None else None,
            ))
            out.raw_score[sc["name"]] = rate
            for tc in ET.parse(xml_path).getroot().iter("testcase"):
                node = tc.find("failure")
                if node is None:
                    node = tc.find("error")
                if node is None:
                    continue
                detail = (node.text or node.get("message") or "").strip()
                out.failures.append({
                    "dataset": f"pytest:{sc['name']}",
                    "case": tc.get("name") or "?",
                    "detail": (detail[:600] or "（无详情）"),
                })
            out.report_files[f"{sc['name']}.xml"] = str(xml_path)
            if Path(sc["log"]).is_file():
                out.report_files[f"{sc['name']}.log"] = sc["log"]
            results_path = Path(sc.get("results") or "")
            if results_path.is_file():
                for line in results_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    rec["scenario"] = sc["name"]
                    out.case_records.append(rec)
        return out

    def list_tasks(self) -> list[dict]:
        """枚举平台托管场景根（用户场景；根不存在/为空返回 []，列表不报错）。"""
        root = Path(config.DEFAULT_FUNCTIONAL_SCENARIOS_DIR)
        if not root.is_dir():
            return []
        return [{
            "name": n,
            "pretty_name": n,
            "metrics": [PASS_RATE],
            "tags": ["functional"],
            "few_shot_num": None,
        } for n in sorted(d.name for d in root.iterdir()
                          if d.is_dir() and (any(d.glob("test_*.py"))
                                             or (d / "cases.jsonl").is_file()))]


def _clip_blob(v: Any, limit: int = 8000) -> Any:
    """partial 用例行超长字段截断：运行中只是展示用途，全文终态入库后再查。
    可 JSON 序列化且超限 → 截断字符串；序列化失败原样返回。"""
    try:
        s = json.dumps(v, ensure_ascii=False)
    except (TypeError, ValueError):
        return v
    if len(s) <= limit:
        return v
    return s[:limit] + "…"


def _partial_case_row(rec: dict, scenario: str) -> dict:
    """results jsonl 行 → /runs/{id}/cases 同形行（save_tool_case_record
    落库形状：input=messages、expected=expect、output=response、
    raw={expect,params,tools}、metrics=[pass_rate 行]）——前端用例块零适配复用。"""
    passed = rec.get("passed") is True
    return {
        "external_key": rec.get("external_key"),
        "dataset": f"pytest:{scenario}",
        "metadata": rec.get("meta") or {},
        "input": _clip_blob(rec.get("messages")),
        "expected": _clip_blob(rec.get("expect")),
        "output": _clip_blob(rec.get("response")),
        "raw": _clip_blob({"expect": rec.get("expect"),
                           "params": rec.get("params"),
                           "tools": rec.get("tools")}),
        "error": rec.get("error"),
        "metrics": [{"metric": PASS_RATE, "value": 1.0 if passed else 0.0,
                     "passed": passed, "error": None, "source": "partial"}],
    }


def partial_stats(work_dir: Path, *, cases_limit: int = 200) -> dict | None:
    """运行中实时统计（/runs/{id}/stats 数据源）：results/*.jsonl 逐 case
    增量留痕 → partial 汇总行 + 进度 + 已完成用例行。

    harness 每跑完一个 case 即 flush 一行（跨进程可读），全量重扫即得「截至
    当前」的统计——前端 5s 轮询天然实现「每跑完一题重算一次」。分母口径：
    record_result 只记 call 阶段（skipped 不可见）→ pass_rate = passed/done，
    终态 junit 口径（剔除 skipped）收口后由 /runs/{id} summaries 接替。进度
    分母 m 读 run() 起跑时落盘的 results/_totals.json（无则 None）。
    threshold/passed 恒 None（判定等收口阈值行，对齐 perf partial_timeseries）。
    cases 取尾部 cases_limit 条（超长字段截断）；无任何 results 产物返回
    None（404 语义由路由定）。
    """
    root = Path(work_dir)
    files = sorted(root.glob("results/*.jsonl"))
    if not files:
        return None
    totals: dict[str, int] = {}
    totals_path = root / "results" / "_totals.json"
    if totals_path.is_file():
        try:
            raw = json.loads(totals_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                totals = {str(k): int(v) for k, v in raw.items()
                          if isinstance(v, (int, float)) and not isinstance(v, bool)}
        except (OSError, ValueError, TypeError):
            totals = {}
    per: dict[str, dict[str, int]] = {}   # 场景 -> {done, passed}
    cases: list[dict] = []
    for p in files:
        scenario = p.stem
        with p.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue   # 单行损坏不致命（终态 collect 同口径容忍）
                if not isinstance(rec, dict):
                    continue
                bucket = per.setdefault(scenario, {"done": 0, "passed": 0})
                bucket["done"] += 1
                if rec.get("passed") is True:
                    bucket["passed"] += 1
                cases.append(_partial_case_row(rec, scenario))
    if not cases:
        return None
    rows = [ToolMetricRow(dataset=f"pytest:{name}", metric=PASS_RATE,
                          value=(v["passed"] / v["done"]) if v["done"] else 0.0,
                          count=v["done"], threshold=None, passed=None)
            for name, v in per.items()]
    from aite.tools import serialize_summaries  # 懒导入：tools 包 __init__ 注册适配器，顶层成环
    return {
        "engine": "pytest",
        "partial": True,
        "progress": {"done": sum(v["done"] for v in per.values()),
                     "total": sum(totals.values()) if totals else None},
        "summaries": serialize_summaries(rows),
        "cases": cases[-cases_limit:] if cases_limit > 0 else cases,
        "cases_total": len(cases),
    }
