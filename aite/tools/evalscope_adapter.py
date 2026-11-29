"""evalscope 适配器（模块 C：平台化首个工具接入）。

已验证（2026-09-01 本地微跑）：evalscope 1.9.1，`run_task(dict)` 进程内执行；
`eval_type: openai_api` + `api_url` 直连 OpenAI 兼容端点；返回
`{dataset: Report}`，Report.metrics=[Metric(name,num,score)]，另产
reports/*.json + HTML；eval_backend 可选 Native/OpenCompass/VLMEvalKit/RAGEval。

注意：`limit` 语义是**每科目**条数（ceval limit=3 实跑 52×3=156 题），
平台的 ``limit_per_subset`` 直接映射，文档必须标明。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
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
from aite.tools.subproc import glob_report_files, kill_tree
from aite.utils.logging import get_logger

logger = get_logger(__name__)

# metric_thresholds: auto 时的推荐阈值（选择题类 = 随机基线；开放题不设默认）。
# 只列有客观随机基线的选择题基准，避免给开放生成题一个会误导的门槛。
RECOMMENDED_THRESHOLDS: dict[str, dict[str, float]] = {
    "mmlu": {"mean_acc": 0.25},       # 4 选 1
    "ceval": {"mean_acc": 0.25},      # 4 选 1
    "cmmlu": {"mean_acc": 0.25},      # 4 选 1
    "arc": {"mean_acc": 0.25},        # 4 选 1
    "hellaswag": {"mean_acc": 0.25},  # 4 选 1
    "winogrande": {"mean_acc": 0.5},  # 2 选 1
    "truthful_qa": {"mean_acc": 0.25},
    # gsm8k/math 等开放生成题：无客观随机基线，不给默认（避免误导）
}

# Docker Desktop 已知安装目录（per-user 安装只进用户 PATH，老进程拿不到）
DOCKER_DESKTOP_BIN_CANDS: tuple[Path, ...] = (
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DockerDesktop"
    / "resources" / "bin",
    Path("C:/Program Files/Docker/Docker/resources/bin"),
)

# evalscope 子进程 stderr 尾巴里的已知环境故障 → 可行动提示（2026-11-27 swebench
# 实踩：16:30 daemon 没起、16:42 凭据助手不在后端 PATH，各白等一次才知道原因）
EVALSCOPE_FAILURE_HINTS: tuple[tuple[str, str], ...] = (
    ("Error while fetching server API version",
     "Docker daemon 不可达——先启动 Docker Desktop 再重试"),
    ("docker-credential",
     "Docker 凭据助手不可达（~/.docker/config.json 的 credsStore=desktop 需要"
     " docker-credential-desktop）：用新终端重启 aite serve 让用户 PATH 生效，"
     "或临时移除该 credsStore 条目后重试"),
)


def apply_failure_hint(tail: str) -> str:
    """已知环境故障 → 提示前缀；命中第一条即止，原样保留 stderr 尾巴。"""
    for needle, hint in EVALSCOPE_FAILURE_HINTS:
        if needle in tail:
            return f"[{hint}]\n{tail}"
    return tail


def shim_docker_desktop_path(env: dict[str, str]) -> str | None:
    """凭据助手兜底：~/.docker/config.json 的 ``credsStore=desktop`` 要求
    docker-py 能拉起 docker-credential-desktop，否则 swe_bench 的 pull/build
    全部 StoreError（助手不在**后端进程** PATH 时）。已知安装目录存在且助手
    不可达时补进 env PATH，返回补上的目录；没动返回 None。"""
    helper = "docker-credential-desktop.exe" if os.name == "nt" \
        else "docker-credential-desktop"
    cur = env.get("PATH", "")
    if shutil.which("docker-credential-desktop", path=cur):
        return None
    for cand in DOCKER_DESKTOP_BIN_CANDS:
        if (cand / helper).is_file():
            env["PATH"] = f"{cand}{os.pathsep}{cur}" if cur else str(cand)
            return cand
    return None


def _preflight_swebench_docker(env: dict[str, str]) -> None:
    """swe_bench 专属前置：Docker daemon 必须可达（镜像 pull/build 全走
    docker-py）。不可达趁早失败并给可行动提示，别等数据集加载数分钟后才在
    evalscope build_images 里炸（2026-11-27 实测白等 6 分钟）。"""
    shim = shim_docker_desktop_path(env)
    if shim:
        logger.warning("docker-credential-desktop 不在后端 PATH，已补 %s", shim)
    exe = shutil.which("docker", path=env.get("PATH", ""))
    if exe is None:
        raise RuntimeError(
            "swe_bench 前置检查失败：docker CLI 不可达且未找到 Docker Desktop "
            "安装目录——确认 Docker Desktop 已安装后重试")
    try:
        proc = subprocess.run([exe, "info", "--format", "{{.ServerVersion}}"],
                              capture_output=True, timeout=15, env=env)
        ok, err = proc.returncode == 0, proc.stderr.decode(errors="replace")[-200:]
    except (subprocess.TimeoutExpired, OSError) as exc:  # RISK: 前置失败即整 run 报错（fail fast，替代 6 分钟后才炸）
        ok, err = False, str(exc)
    if not ok:
        raise RuntimeError(
            "swe_bench 前置检查失败：Docker daemon 不可达（docker info: "
            f"{err.strip() or 'timeout'}）——先启动 Docker Desktop 再重试")


def _normalize_metric_names(metric_list: list) -> list[str]:
    """evalscope metric_list → 报告可见的指标名列表。

    metric_list 两种形态：``['acc']`` 或 ``[{'acc': {'numeric': True}}]``；
    evalscope 内部名 ``acc``（accuracy）在报告/阈值中显示为 ``mean_acc``。
    """
    names: list[str] = []
    for m in metric_list or []:
        if isinstance(m, str):
            names.append(m)
        elif isinstance(m, dict):
            names.extend(m.keys())
    return ["mean_acc" if n == "acc" else n for n in names]


def _threshold_aliases(name: str) -> tuple[str, ...]:
    """阈值键容错序列：各基准报告指标名不一（gsm8k 报 ``mean_acc``，有的基准
    报原始名 ``acc``，schema v2 报告报 ``accuracy``），suite 阈值按任一写法
    都不该静默失效成「不判定」。"""
    return {"acc": ("acc", "mean_acc"),
            "mean_acc": ("mean_acc", "acc"),
            "accuracy": ("accuracy", "mean_acc", "acc")}.get(name, (name,))


def _metric_name(m: dict) -> str:
    """报告指标行取名：schema v2 把名字放在 identity.name（如 ``accuracy``），
    旧版平铺在 name；聚合基准无名行兜底 ``score``。只读旧字段时 v2 报告
    指标全部记成 score，auto 阈值与显式阈值别名都会静默失效。"""
    ident = m.get("identity")
    return str((ident or {}).get("name") or m.get("name") or "score")


# 占位子集名（evalscope 单科目/无拆分基准的兜底名，不区分大小写）
_PLACEHOLDER_SUBSETS = {"default", "default_subset", "main"}


def _subset_stats(data: dict) -> list[dict]:
    """报告 JSON → 子集级统计 [{metric, name, score, num, aggregate}]。

    evalscope v2 报告结构：metrics[].categories[].subsets[]
    （name/score/num/is_aggregate）；聚合子集（bfcl_v4 的 agentic/overall
    等，由基准自身加权合成）带 aggregate=True。兼容旧版 metrics[].subsets
    （dict {子集: 分} 或平铺 list）。占位子集名（default/default_subset/
    main，单科目或无拆分基准的兜底名）剔除后 ≤1 个真子集 → 整份不产出
    ——单子集/单科 run 没有拆分对比意义。
    """
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for m in data.get("metrics") or []:
        metric = _metric_name(m)
        entries: list[tuple[str, float | None, int | None, bool]] = []
        for cat in m.get("categories") or []:
            for s in cat.get("subsets") or []:
                entries.append((s.get("name"), s.get("score"), s.get("num"),
                                bool(s.get("is_aggregate"))))
        if not entries and m.get("subsets"):
            subs = m["subsets"]
            if isinstance(subs, dict):
                entries = [(k, v, None, False) for k, v in subs.items()]
            else:
                entries = [(s.get("name"), s.get("score"), s.get("num"),
                            bool(s.get("is_aggregate"))) for s in subs]
        for name, score, num, agg in entries:
            if (not name or name == "default_subset"
                    or not isinstance(score, (int, float))):
                continue
            key = (metric, str(name))
            if key in seen:
                continue
            seen.add(key)
            out.append({"metric": metric, "name": str(name),
                        "score": float(score), "num": int(num or 0),
                        "aggregate": agg})
    # 占位子集（default/main 等，无拆分语义）剔除后只剩 ≤1 个真子集 →
    # 整份不产出（单子集/单科 run 没有对比意义，ifeval 全 default 表是噪声）
    real = [e for e in out if e["name"].lower() not in _PLACEHOLDER_SUBSETS]
    return real if len(real) > 1 else []


_PROGRESS_RE = re.compile(
    r"(Evaluating\[[^\]]*\]|Running\[[^\]]*\])\s+\d+%\|\s*(\d+)/(\d+)")
_PROGRESS_RE_PULL = re.compile(
    r"Pulling SWE-Bench images\s+\d+%\|\s*(\d+)/(\d+)")

# 阶段行（无 done/total，仅状态播报——运行期"现在在干嘛"可见性）
_STAGE_PATTERNS = (
    (re.compile(r"Start loading benchmark dataset"), "加载数据集"),
    (re.compile(r"Attempting to pull (\d+) SWE-Bench images", re.I), r"拉取实例镜像 ×\1"),
    (re.compile(r"Base images built successfully"), "基础镜像就绪"),
    (re.compile(r"No environment images need to be built"), "环境镜像就绪"),
    (re.compile(r"Building instance images for (\d+) instances"), r"构建实例镜像 ×\1"),
    (re.compile(r"SandboxService: manager started"), "沙箱已启动"),
)


def parse_progress(line: str) -> dict | None:
    """evalscope 日志行 → 进度/阶段事件（与原生引擎 progress 事件同形）。

    计数行（Evaluating/Running/拉取进度）带 done/total；阶段行仅 phase。"""
    m = _PROGRESS_RE.search(line)
    if m:
        return {"type": "progress", "phase": m.group(1),
                "done": int(m.group(2)), "total": int(m.group(3))}
    m = _PROGRESS_RE_PULL.search(line)
    if m:
        return {"type": "progress", "phase": "拉取实例镜像",
                "done": int(m.group(1)), "total": int(m.group(2))}
    for pat, text in _STAGE_PATTERNS:
        m = pat.search(line)
        if m:
            return {"type": "progress",
                    "phase": m.expand(text) if m.groups() else text}
    return None


def _tasks_from_stdout(stdout: str) -> list[dict]:
    """bootstrap stdout → 任务列表；evalscope import 期 banner 可能混入，
    从末行倒序取首个可解析的 JSON 数组（bootstrap 的 print 在最后）。"""
    for line in reversed((stdout or "").strip().splitlines()):
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, list):
            return data
    raise RuntimeError("benchmarks 列举无 JSON 输出")


def _dispatch_line(line: str, cb) -> None:
    """evalscope 日志行分流：命中进度模式 → 进度事件（驱动进度条）；
    其余原始行 → log 镜像事件（控制台可见性——跑着的时候后台在干嘛不用猜）。
    截断 300 字符防 tqdm 长行刷屏；空行丢弃。"""
    ev = parse_progress(line)
    if ev:
        cb(ev)
        return
    trimmed = line.strip()
    if trimmed:
        cb({"type": "log", "line": trimmed[:300]})


def _is_identity_conflict(tail: str) -> bool:
    """evalscope 续推身份校验失败：上次目录无快照（中断早于落盘）或异版本写入。"""
    return "Cached evaluation identity does not match" in tail


def _track_review_progress(work_dir: Path, seen: dict[str, int],
                           marker_path: Path) -> None:
    """reviews/**/*.jsonl 行数 diff → 逐题完成标记追加进 logs/aite_progress.log。

    evalscope 判分主循环每完成一题即 flush 一行（跨进程可读），监督循环 3s
    一拍 diff 行数，每数据集新增时写一行「已完成 N 题（+k）」——运行中
    「日志」tab 直接可见答题进度（evalscope 自身心跳是 60s 粒度）。读/写
    失败静默跳过：标记是观测辅助，绝不拖垮 run。"""
    try:
        files = sorted(work_dir.glob("reviews/**/*.jsonl"))
    except OSError:
        return
    if not files:
        return
    lines: list[str] = []
    for p in files:
        try:
            with p.open(encoding="utf-8", errors="replace") as f:
                n = sum(1 for _ in f)
        except OSError:
            continue
        prev = seen.get(str(p), 0)
        if n > prev:
            label = p.stem.removesuffix("_default")
            lines.append(f"[aite] {time.strftime('%H:%M:%S')} "
                         f"{label} 已完成 {n} 题（+{n - prev}）")
        seen[str(p)] = n
    if not lines:
        return
    try:
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        with marker_path.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


@register_tool("evalscope")
class EvalscopeAdapter(ToolAdapter):
    name = "evalscope"

    # 适配器保留键（tools.extra_args 内）：不透传给 TaskConfig
    RESERVED_KEYS = ("python_exe", "timeout_s")

    # 独立环境子进程引导：配置经文件契约传入（零 CLI 旗标漂移风险），
    # 报告由 collect() 按既有 reports/*.json 契约回收（原则 12）
    RUN_TASK_BOOTSTRAP = """
import json, pathlib, sys

_orig_write_text = pathlib.Path.write_text

def _lf_write_text(self, data, *args, **kwargs):
    kwargs.setdefault("newline", "\\n")
    return _orig_write_text(self, data, *args, **kwargs)

pathlib.Path.write_text = _lf_write_text   # Windows 宿主 CRLF 毒化容器内 eval.sh/补丁

from evalscope import run_task
from evalscope.config import TaskConfig
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
run_task(TaskConfig(**cfg))
"""

    # 独立环境列举基准：主环境未装 evalscope（仅 .venv-evalscope/conda env 有）
    # 时 `aite tool benchmarks` 的回退路径。字段抽取与 list_tasks 同口径；结果
    # 走 stdout 末行 JSON（evalscope import 期可能在 stdout 打 banner，取末行
    # 可解析的 JSON 数组最稳）。独立环境无 aite 包，归一化逻辑就地内联。
    LIST_TASKS_BOOTSTRAP = """
import json

from evalscope.api.registry import BENCHMARK_REGISTRY


def _norm(metric_list):
    names = []
    for m in metric_list or []:
        if isinstance(m, str):
            names.append(m)
        elif isinstance(m, dict):
            names.extend(m.keys())
    return ["mean_acc" if n == "acc" else n for n in names]


out = []
for name, meta in sorted(BENCHMARK_REGISTRY.items()):
    out.append({
        "name": name,
        "pretty_name": meta.pretty_name or name,
        "metrics": _norm(meta.metric_list),
        "tags": list(meta.tags or []),
        "few_shot_num": meta.few_shot_num,
        "subsets": list(meta.subset_list or []),
        "dataset_id": meta.dataset_id,
    })
print(json.dumps(out, ensure_ascii=False))
"""

    @classmethod
    def list_tasks_via(cls, python_exe: str) -> list[dict]:
        """经独立环境解释器列举基准（环境注入与 run 子进程同款）。"""
        env = {**os.environ, "PYTHONUTF8": "1"}
        proc = subprocess.run(
            [python_exe, "-c", cls.LIST_TASKS_BOOTSTRAP],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=300, env=env)
        if proc.returncode != 0:
            raise RuntimeError(
                f"benchmarks 列举失败（{python_exe}）：{(proc.stderr or '')[-400:]}")
        return _tasks_from_stdout(proc.stdout)

    # 基准额外依赖跑前预检：evalscope 把部分基准的判分器拆在独立 pip 包里
    # （如 bfcl_v3/v4 → bfcl-eval==2025.10.27.1，声明在
    # benchmarks/bfcl/requirements.txt），且只在判分阶段懒加载——不预装
    # 就每次跑到一半才报 ModuleNotFoundError。注册名与目录名不保证一致
    # （bfcl_v3 的代码在 benchmarks/bfcl/v3/，evalscope 靠 glob 自发现），
    # 预检按注册名下划线拆段、从长到短枚举祖先目录找 requirements.txt。
    # find_spec 定位不执行 evalscope 包代码，无事可做时秒级返回；pip 对
    # 已满足的 == 锁定不发网络请求，重复跑幂等。
    DEP_PREFLIGHT_BOOTSTRAP = """
import importlib.util, json, pathlib, subprocess, sys

datasets = json.loads(sys.argv[1])
spec = importlib.util.find_spec("evalscope")
if spec is None or not spec.submodule_search_locations:
    raise SystemExit("evalscope 未安装于该环境——先 pip install evalscope")
base = pathlib.Path(list(spec.submodule_search_locations)[0]) / "benchmarks"
planned, seen = [], set()
for ds in datasets:
    parts = ds.split("_")
    cands = [base / ds] + [base.joinpath(*parts[:i])
                           for i in range(len(parts), 0, -1)]
    for cand in cands:
        req = cand / "requirements.txt"
        if not req.exists() or str(req) in seen:
            continue
        lines = [ln.strip() for ln in req.read_text(encoding="utf-8").splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
        if lines:
            planned.append(req)
            seen.add(str(req))
for req in planned:
    print("[dep-preflight] pip install -r", req, flush=True)
    proc = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(req)])
    if proc.returncode != 0:
        raise SystemExit(
            f"pip install -r {req} 失败（exit {proc.returncode}）："
            "请在该环境手动执行同一命令排查后重跑")
print("[dep-preflight] done:",
      [str(p.parent.relative_to(base)) for p in planned]
      or "no extra requirements", flush=True)
"""

    async def _ensure_benchmark_deps(self, python_exe: str, datasets: list[str],
                                     progress_cb=None,
                                     env_extra: dict[str, str] | None = None,
                                     ) -> list[str]:
        """跑前把基准自带的额外依赖装进目标环境，返回 [dep-preflight] 输出行。

        env_extra 附加注入子进程环境（测试用 PYTHONPATH 指向假包布局）。
        失败抛 RuntimeError（带输出尾部与手动命令提示）——把「跑到判分段才
        炸 ModuleNotFoundError」提前成起跑前 30 秒内的可行动报错。"""
        env = {**os.environ, "PYTHONUTF8": "1"}
        if env_extra:
            env.update(env_extra)
        # RISK: 在目标环境执行 pip install（变更其 site-packages）；只装
        # evalscope 官方 benchmarks/<ds>/requirements.txt 锁定的内容
        try:
            proc = await run_sync_in_thread(
                subprocess.run,
                [python_exe, "-c", self.DEP_PREFLIGHT_BOOTSTRAP,
                 json.dumps(datasets)],
                capture_output=True, encoding="utf-8", errors="replace",
                timeout=900, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(
                f"基准依赖预检失败（{python_exe}）：{exc}") from exc
        lines = [ln for ln in (proc.stdout or "").splitlines()
                 if ln.startswith("[dep-preflight]")]
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "")[-500:]
            raise RuntimeError(f"基准依赖预检失败（{python_exe}）：{tail}")
        for ln in lines:
            logger.info(ln)
            if progress_cb:
                progress_cb({"type": "log", "line": ln})
        return lines

    def build_config(self, req: ToolRunRequest) -> dict:
        url, api_key = api_endpoint(req.target)
        cfg: dict[str, Any] = {
            "model": req.target.get("model"),
            "api_url": url,
            "api_key": api_key,
            "eval_type": "openai_api",
            "datasets": list(req.datasets),
            "work_dir": str(req.work_dir),
            "stream": bool(req.target.get("stream", False)),
            "no_timestamp": True,     # 输出直接进 work_dir；时间戳由 aite 侧目录承担
        }
        if req.limit_per_subset:
            cfg["limit"] = req.limit_per_subset
        if req.resume:
            # 断点续推：evalscope 会就地续推该目录（work_dir = use_cache），
            # 按 sample_id 复用已完成预测/判分；改判官后想只复用预测重判，
            # 另传 extra_args.rerun_review: true
            cfg["use_cache"] = str(req.work_dir)
        extra = {k: v for k, v in (req.extra or {}).items()
                 if k not in self.RESERVED_KEYS}
        if req.judge:
            self._apply_judge(cfg, req.judge, extra)
        cfg.update(extra)             # eval_backend / generation_config 等原生参数透传
        return cfg

    @staticmethod
    def _apply_judge(cfg: dict, judge: dict, extra: dict) -> None:
        """tools.judge 预制（已展开为 target 同形态）→ evalscope 原生 typed judge。

        新版 evalscope 对 LLM 判官类基准强制要求显式 judge.models（不配起跑
        即拒，旧的「被测模型自判」缺省已移除）；这里映射成 TaskConfig 原生
        ``judge.models[]`` 结构。评分语义键（prompt_template/system_prompt/
        score_type/score_mapping）映射为原生 ``judge.contract``，由 evalscope
        合入每个 LLMJudge——自定义评分 rubric 即 prompt_template（占位符
        {question}/{pred}/{gold}）。语义校验交给 evalscope 侧。"""
        if "judge" in extra:
            raise ValueError(
                "tools.judge（预制引用）与 tools.extra_args.judge（原生透传）同时配置——二选一")
        if not judge.get("model") or not judge.get("base_url"):
            raise ValueError(
                "tools.judge 须含 base_url 与 model（{profile: <common 预制>} 引用，"
                "或内联 {base_url, model, api_key_env}）")
        url, api_key = api_endpoint(judge)
        model: dict[str, Any] = {
            "model_id": judge["model"], "api_url": url, "api_key": api_key}
        if isinstance(judge.get("params"), dict):
            model["generation_config"] = judge["params"]
        cfg["judge"] = {"models": [model]}
        contract = {k: judge[k] for k in ("prompt_template", "system_prompt",
                                          "score_type", "score_mapping")
                    if judge.get(k) is not None}
        if contract:              # 评分语义契约，evalscope 侧合入每个 LLMJudge
            cfg["judge"]["contract"] = contract

    async def run(self, req: ToolRunRequest) -> ToolRunResult:
        python_exe = (req.extra or {}).get("python_exe")
        if python_exe:
            # agent 级长任务 + evalscope 独立环境（如 py3.10 venv）：子进程 + 文件契约
            return await self._run_subprocess(req, str(python_exe))
        try:
            from evalscope import run_task  # 进程内依赖；装在统一 conda 环境
        except ImportError as exc:
            raise RuntimeError(
                "evalscope 不可导入：安装到 aite 环境，或在 tools.extra_args."
                f"python_exe 指向独立 evalscope 环境（原错误：{exc}）") from exc
        cfg = self.build_config(req)
        await self._ensure_benchmark_deps(  # 进程内跑：目标环境即当前解释器
            sys.executable, cfg["datasets"], req.progress_cb)
        await run_sync_in_thread(run_task, cfg)
        return self.collect(req)

    async def _run_subprocess(self, req: ToolRunRequest, python_exe: str
                              ) -> ToolRunResult:
        try:
            await self._run_subprocess_impl(req, python_exe)
        except RuntimeError as exc:
            if not (req.resume and _is_identity_conflict(str(exc))):
                raise
            # evalscope 设计的显式覆盖路径：上次目录无有效身份快照（中断早于
            # 快照落盘/异版本写入）→ 复用已完成预测、重算判分。判分调用会重
            # 花，但预测（生成成本大头）保留；仅自动兜底一次，不循环。
            notice = ("缓存身份校验不符（上次目录无有效快照）→ 自动 rerun_review："
                      "复用已完成预测、重算判分")
            logger.warning(notice)
            if req.progress_cb:
                req.progress_cb({"type": "log", "line": notice})
            req.extra = {**req.extra, "rerun_review": True}
            await self._run_subprocess_impl(req, python_exe)
        return self.collect(req)

    @staticmethod
    def _normalize_cfg_paths(cfg: dict, work_dir: Path) -> None:
        """子进程 cwd 切进 work_dir，配置里的路径字段一律改写绝对路径——相对
        路径会在切换后的 cwd 下二次拼接。use_cache 漏改的实弹教训（2026-09-29）：
        续推产物整套嵌套进 work_dir/reports/tool/.../，collect 靠 glob 兜住但
        产物错位、报告路径翻倍。"""
        cfg["work_dir"] = str(work_dir)
        if cfg.get("use_cache"):
            cfg["use_cache"] = str(work_dir)

    async def _run_subprocess_impl(self, req: ToolRunRequest, python_exe: str
                                   ) -> None:
        work_dir = req.work_dir.resolve()
        cfg = self.build_config(req)
        self._normalize_cfg_paths(cfg, work_dir)
        timeout_s = float((req.extra or {}).get("timeout_s")
                          or config.DEFAULT_EVALSCOPE_TASK_TIMEOUT_S)
        cfg_path = work_dir / "task_cfg.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                            encoding="utf-8")
        # 起跑前先补基准额外依赖（bfcl 等判分器独立 pip 包；幂等，已装秒过）
        await self._ensure_benchmark_deps(
            python_exe, cfg["datasets"], req.progress_cb)
        # 中文 Windows 保命：docker-py/工具链读 UTF-8 文件（如 docker context
        # meta 含用户名路径）默认用 GBK 解码会炸，UTF-8 模式一揽子纠正；
        # HF 镜像默认注入（环境变量 > 数据集设置 > 默认镜像，开箱即用）；
        # HF_HOME 同步注入：基准运行时自动下载随「数据集设置 cache_dir」落位，
        # 不再落默认 ~/.cache/hf；.resolve() 防相对路径在 work_dir cwd 下二次拼接
        from aite.datasets.settings import resolve_cache_dir, resolve_hf_endpoint
        env = {**os.environ, "PYTHONUTF8": "1"}
        env.setdefault("HF_ENDPOINT", resolve_hf_endpoint())
        env.setdefault("HF_HOME", str(resolve_cache_dir().resolve()))
        # swe_bench 独有前置：Docker daemon + 凭据助手（镜像 pull/build 全走
        # docker-py，环境没就绪就趁早失败，别烧几分钟数据集加载才炸）
        if any("swe" in str(name).lower() for name in cfg["datasets"]):
            _preflight_swebench_docker(env)  # RISK: daemon/助手缺失时直接抛错终止 run（fail fast）
        log_path = work_dir / "logs" / "eval_log.log"   # evalscope 自写日志
        stdout_path = work_dir / "proc_stdout.log"
        stderr_path = work_dir / "proc_stderr.log"
        with stdout_path.open("wb") as out_fh, stderr_path.open("wb") as err_fh:
            # 首行报告产物路径（报告路径以日志为准——详情页结果卡已下线）；
            # RISK: 子进程继承同句柄，头部不先 flush 会被排进子进程输出之后
            out_fh.write(f"[报告产物目录] {(work_dir / 'reports').resolve()}\n\n"
                         .encode())
            out_fh.flush()
            # 句柄仅 spawn 需要（子进程自行持有副本），随后即可关闭
            proc = subprocess.Popen(
                [python_exe, "-c", self.RUN_TASK_BOOTSTRAP, str(cfg_path)],
                cwd=str(work_dir), env=env, stdout=out_fh, stderr=err_fh)
        deadline = asyncio.get_event_loop().time() + timeout_s
        offset = 0
        # 逐题完成标记：reviews jsonl 行数 diff → logs/aite_progress.log
        # （evalscope 判分逐题 flush，监督循环每拍 diff 行数即可见「跑完几题」）
        seen_reviews: dict[str, int] = {}
        marker_path = work_dir / "logs" / "aite_progress.log"
        try:
            while proc.poll() is None:
                if asyncio.get_event_loop().time() > deadline:
                    kill_tree(proc)
                    raise RuntimeError(
                        f"evalscope task timed out after {timeout_s}s — "
                        "可用 tools.extra_args.timeout_s 调大")
                if req.progress_cb and log_path.exists():
                    with log_path.open(encoding="utf-8", errors="replace") as fh:
                        fh.seek(offset)
                        new_text = fh.read()
                        offset = fh.tell()
                    for raw_line in new_text.splitlines():
                        _dispatch_line(raw_line, req.progress_cb)
                _track_review_progress(work_dir, seen_reviews, marker_path)
                await asyncio.sleep(3)
        except BaseException:
            kill_tree(proc)
            raise
        if proc.returncode != 0:
            tail = stderr_path.read_text(encoding="utf-8", errors="replace")[-800:] \
                or stdout_path.read_text(encoding="utf-8", errors="replace")[-800:]
            raise RuntimeError(f"evalscope task failed: {apply_failure_hint(tail)}")

    def list_tasks(self) -> list[dict]:
        """枚举 evalscope 全部基准：name/metrics/tags/few_shot_num/subsets。"""
        from evalscope.api.registry import BENCHMARK_REGISTRY  # 进程内依赖

        out: list[dict] = []
        for name, meta in sorted(BENCHMARK_REGISTRY.items()):
            out.append({
                "name": name,
                "pretty_name": meta.pretty_name or name,
                "metrics": _normalize_metric_names(meta.metric_list),
                "tags": list(meta.tags or []),
                "few_shot_num": meta.few_shot_num,
                "subsets": list(meta.subset_list or []),
                "dataset_id": meta.dataset_id,
            })
        return out

    def collect(self, req: ToolRunRequest) -> ToolRunResult:
        """从 work_dir 的 reports/*.json 收集（稳定文件契约，不依赖内存返回对象）。

        文件结构（已实测验证）：dataset_name / score / metrics[{name,num,score}] /
        metrics[].categories[].subsets[]（子集级得分，经 _subset_stats 提取）/
        perf_metrics.summary{n_samples,...}。
        """
        import json as _json

        out = ToolRunResult()
        seen: set[str] = set()
        # 布局两种都兼容：reports/<model>@<ds>.json（带时间戳模式）与
        # reports/<model>/<ds>.json（no_timestamp 模式）
        for p in sorted(req.work_dir.glob("**/reports/**/*.json")):
            try:
                data = _json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            ds_name = str(data.get("dataset_name") or p.stem.split("@")[-1])
            if ds_name in seen:
                continue
            seen.add(ds_name)
            label = f"evalscope:{ds_name}"
            if data.get("score") is not None:
                out.raw_score[ds_name] = float(data["score"])
            metrics = [m for m in data.get("metrics") or [] if m.get("score") is not None]
            # 聚合基准（如 swe_bench agentic）metrics 可能无名且缺顶层 score——
            # 单指标时以 "score" 兜底命名并回填 raw_score
            if data.get("score") is None and len(metrics) == 1:
                out.raw_score[ds_name] = float(metrics[0]["score"])
            for m in metrics:
                name = _metric_name(m)
                thr = next((req.metric_thresholds[a]
                            for a in _threshold_aliases(name)
                            if req.metric_thresholds.get(a) is not None), None)
                rec = (RECOMMENDED_THRESHOLDS.get(ds_name) or {}
                       ) if (thr is None and req.auto_thresholds) else {}
                if thr is None:
                    thr = next((rec[a] for a in _threshold_aliases(name)
                                if rec.get(a) is not None), None)
                value = float(m["score"])
                out.rows.append(ToolMetricRow(
                    dataset=label, metric=name, value=value,
                    count=int(m.get("num") or 0), threshold=thr,
                    passed=(value >= thr) if thr is not None else None,
                ))
            perf = data.get("perf_metrics") or {}
            summary = perf.get("summary") if isinstance(perf, dict) else None
            if summary:
                out.perf[ds_name] = summary
            subs = _subset_stats(data)   # 多子集基准（bfcl_v4 等）的子集级得分
            if subs:
                out.subsets[ds_name] = subs
        files = glob_report_files(req.work_dir,
                                  ("**/reports/**/*.json", "**/reports/**/*.html"))
        for name, path in files.items():
            out.report_files.setdefault(name, path)
        return out


_EVAL_HEARTBEAT_RE = re.compile(
    r"Evaluating\[(?P<ds>[^\]]+)\]\s+\d+%\|(?:[^|\n]*\|)?\s*(?P<done>\d+)/(?P<total>\d+)")
_EVAL_PREREQ_RE = re.compile(
    r"Running prereq inferences for memory snapshots\.{3}:\s+\d+%\|(?:[^|\n]*\|)?"
    r"\s*(?P<done>\d+)/(?P<total>\d+)")
_EVAL_LOADING_RE = re.compile(r"Start loading benchmark dataset: (?P<ds>\S+)")


def _read_log_tail(path: Path, nbytes: int = 65536) -> str:
    """读日志尾部（子进程持续追加，全量读随 run 时长膨胀；\\r 归一成 \\n）。"""
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - nbytes))
            return fh.read().decode("utf-8", errors="replace").replace("\r", "\n")
    except OSError:
        return ""   # RISK: 静默吞错——进度是观测辅助，读不到按「启动中」降级，绝不拖垮 stats 接口


def engine_phase(work_dir: Path) -> dict:
    """eval_log 心跳行 + proc_stderr 预热条 → 当前阶段描述。

    bfcl_v4 等 agentic 基准在首条样本落盘前有长预热（memory 子集 prereq
    推理 111 条 + multi_turn 每条几十 turn），此间 reviews 为空、主进度
    恒 0/N——阶段/预热信息是这扇窗口里唯一真实进度。读不到日志给启动默认；
    纯函数无副作用，partial_stats 每拍调用（尾部 64KB 读入，代价可忽略）。"""
    log = _read_log_tail(work_dir / "logs" / "eval_log.log")
    hb = None
    for m in _EVAL_HEARTBEAT_RE.finditer(log):
        hb = m   # 心跳 60s 一拍，取最后一拍
    if hb is not None:
        phase = f"评测中 · {hb.group('ds')}"
        done, total = int(hb.group("done")), int(hb.group("total"))
    else:
        ld = None
        for m in _EVAL_LOADING_RE.finditer(log):
            ld = m
        phase = f"加载数据集 · {ld.group('ds')}" if ld else "启动引擎 / 准备数据"
        done, total = 0, None
    bars = _EVAL_PREREQ_RE.findall(_read_log_tail(work_dir / "proc_stderr.log"))
    warmup = None
    if bars:
        d, t = bars[-1]
        warmup = {"label": "memory 预热推理", "done": int(d), "total": int(t)}
    if done > 0:
        warmup = None   # 主进度已开动：预热条只是 stderr 里的历史尾巴，不再当当前阶段
    return {"phase": phase, "done": done, "total": total, "warmup": warmup}


def partial_stats(work_dir: Path) -> dict | None:
    """运行中实时统计（/runs/{id}/stats 数据源）：reviews/**/*.jsonl 逐样本
    增量评分 → partial 汇总行（数据集行 + count 加权 overall 行）。

    evalscope 主循环每完成一题即 flush 一行（跨进程可读），此处全量重扫即得
    「截至当前」的统计——前端 5s 轮询天然实现「每跑完一题重算一次」。metric
    名取 sample_score.score.main_score_name（缺 → value 字典首键，再缺
    "score"），与 load_run_samples 逐样本行同源。dataset 标签 = reviews 文件名
    去 _default 后缀 + "evalscope:" 前缀（终态 reports/*.json collect 同口径；
    多子集基准运行中按子集文件粒度展示）。threshold/passed 恒 None（判定等
    收口阈值行，对齐 perf partial_timeseries）。无 reviews 产物（首样本未落
    盘的预热窗口）不再返回 None，改回 engine_phase 阶段拍：summaries 空表 +
    progress.phase/warmup 描述当前阶段；reviews 出现后 done 切换为逐样本
    计数，total 用引擎心跳值回填。
    """
    root = Path(work_dir)
    hb = engine_phase(root)
    files = sorted(root.glob("reviews/**/*.jsonl"))
    if not files:
        return {"engine": "evalscope", "partial": True,
                "progress": {"done": 0, "total": hb["total"],
                             "phase": hb["phase"], "warmup": hb["warmup"]},
                "summaries": [], "error_samples": 0}
    acc: dict[str, dict[str, list[float]]] = {}   # dataset -> metric -> [values]
    done = 0
    errors = 0
    for p in files:
        dataset = p.stem.removesuffix("_default")
        with p.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except ValueError:
                    continue   # 单行损坏不致命（load_run_samples 同口径容忍）
                if not isinstance(raw, dict):
                    continue
                done += 1
                sc = (raw.get("sample_score") or {}).get("score") or {}
                values = sc.get("value") if isinstance(sc.get("value"), dict) else {}
                main = sc.get("main_score_name")
                metric = str(main if main in values
                             else next(iter(values), "score"))
                value = values.get(metric)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    errors += 1   # 未出分（模型调用异常/判分失败）→ 计执行失败样本
                    continue
                acc.setdefault(dataset, {}).setdefault(metric, []).append(float(value))
    if not done:
        return {"engine": "evalscope", "partial": True,
                "progress": {"done": 0, "total": hb["total"],
                             "phase": hb["phase"], "warmup": hb["warmup"]},
                "summaries": [], "error_samples": 0}
    rows = [ToolMetricRow(dataset=f"evalscope:{ds}", metric=m,
                          value=sum(v) / len(v), count=len(v),
                          threshold=None, passed=None)
            for ds, metrics in acc.items() for m, v in metrics.items()]
    from aite.tools import serialize_summaries  # 懒导入：tools 包 __init__ 注册适配器，顶层成环
    return {
        "engine": "evalscope",
        "partial": True,
        "progress": {"done": done, "total": hb["total"],   # 心跳计数（60s 粒度）
                     "phase": hb["phase"], "warmup": hb["warmup"]},
        "error_samples": errors,
        "summaries": serialize_summaries(rows),
    }
