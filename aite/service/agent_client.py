"""拉取式 agent 客户端（模块 G）：注册/心跳/执行/回传。

线程模型：心跳后台线程（保持在线 + 领任务入队）+ 主线程执行回传——
长任务执行期间心跳不中断，否则会被 master 判 stale 误杀。
agent 只做出站 HTTP（master URL 单向可达即可），执行复用 tools 层适配器。

执行期双后台线程（2026-11-29 远程执行观测补齐）：①停止信令消费——轮询
任务状态，master 停 perf 任务落 agent_task stopping/force_stopping，此处
置 ToolRunControl 事件（PerfAdapter 监督循环照常排空/杀树）；②产物增量
上传（_TaskMonitor）——日志追加 + benchmark_data.db 快照周期上传，master
落盘派发期预建 work_dir，运行中「日志」tab 与分位时序零改动生效。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import gzip
import queue
import shutil
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

from aite import __version__, config
from aite.service.agent_service import AGENT_ENGINES, serialize_result
from aite.tools import execute_tool
from aite.tools.base import ToolRunControl
from aite.utils.logging import get_logger

logger = get_logger(__name__)


class AgentClient:
    """拉取式 agent：心跳线程 + 执行主循环。"""

    def __init__(self, master: str, name: str, labels: list[str] | None = None,
                 token: str | None = None, interval: float = 5.0,
                 work_root: Path | None = None,
                 monitor_interval: float = 15.0) -> None:
        self.master = master.rstrip("/")
        self.name = name
        self.labels = labels or []
        self.interval = interval
        self.monitor_interval = monitor_interval   # 产物增量上传周期（秒）
        self.work_root = work_root or Path(config.DEFAULT_REPORTS_DIR) / "agent"
        self.agent_id: str | None = None
        self._current_task_id: str | None = None
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}

    # ------------------------------------------------------------------ loop

    def run_forever(self) -> None:
        """注册 → 启动心跳线程 → 主循环执行任务；Ctrl+C 退出。"""

        self._register()
        tasks: queue.Queue = queue.Queue()
        threading.Thread(target=self._heartbeat_loop, args=(tasks,),
                         daemon=True).start()
        logger.info("agent 循环启动（master=%s, interval=%.1fs）",
                    self.master, self.interval)
        while True:
            try:
                task = tasks.get(timeout=3600)
            except queue.Empty:
                continue
            except KeyboardInterrupt:
                logger.info("agent 退出（Ctrl+C）")
                return
            self._current_task_id = task["id"]
            try:
                self._run_task(task)
            finally:
                self._current_task_id = None

    def _heartbeat_loop(self, tasks: queue.Queue) -> None:
        """后台心跳：保持在线；心跳响应携带认领到的任务（派发即经此通道）。"""
        while True:
            try:
                data = self._post(f"/agents/{self.agent_id}/heartbeat",
                                  {"current_task_id": self._current_task_id})
                task = data.get("task")
                if task:
                    logger.info("认领任务 %s（%s / %s）",
                                task["id"], task["engine"], task["run_name"])
                    tasks.put(task)
            except Exception as exc:  # noqa: BLE001 - 常驻心跳：错误不崩线程
                logger.warning("心跳失败: %s", exc)
            time.sleep(self.interval)

    # ------------------------------------------------------------------ task

    def _run_task(self, task: dict) -> None:
        """执行并回传；执行期起双后台线程（停止信令消费 + 产物增量上传），
        收尾做最后一轮增量上传再 POST 终态；任何失败回传 error payload。"""
        task_id = task["id"]
        engine = task.get("engine")
        if engine not in AGENT_ENGINES:
            self._post(f"/agent-tasks/{task_id}/result",
                       {"payload": {"status": "error",
                                    "error": f"agent 不支持引擎 {engine!r}"}})
            return
        work_dir = self.work_root / task["run_name"] / self._stamp()
        raw = dict(task["suite_raw"])
        chaos_raw = raw.pop("chaos", None)   # 故障注入在 agent 侧（贴近被测系统）
        control = ToolRunControl()
        loop = asyncio.new_event_loop()
        listener_stop = threading.Event()
        listener = threading.Thread(
            target=self._watch_stop, daemon=True,
            args=(task_id, control, loop, listener_stop))
        monitor = _TaskMonitor(self, task_id, work_dir, self.monitor_interval)
        try:
            listener.start()
            monitor.start()
            result, chaos_events = loop.run_until_complete(
                self._execute(raw, work_dir, chaos_raw, control))
        except Exception as exc:  # noqa: BLE001 - 执行失败回传 error
            logger.exception("任务 %s 执行失败", task_id)
            payload: dict = {"status": "error",
                             "error": f"{type(exc).__name__}: {exc}"}
        else:
            payload = serialize_result(result, work_dir)
            if chaos_events is not None:
                payload["chaos_events"] = chaos_events
        finally:
            # 停信令线程随事件退出；monitor 收尾先做最后一轮增量上传（数据
            # 最全），再关 loop——顺序颠倒会让 listener 对已关闭 loop 置事件
            listener_stop.set()
            listener.join(timeout=self.interval + 2)
            monitor.stop()
            with contextlib.suppress(Exception):
                loop.close()
        resp = self._post(f"/agent-tasks/{task_id}/result", {"payload": payload})
        logger.info("任务 %s 回传完成: run_id=%s status=%s",
                    task_id, resp.get("run_id"), resp.get("status"))

    @staticmethod
    async def _execute(raw: dict, work_dir: Path,
                       chaos_raw: list[dict] | None,
                       control: ToolRunControl
                       ) -> tuple[object, list[dict] | None]:
        """纯执行（不序列化）：ToolRunControl 透传适配器停止通道；chaos 包装
        时同时返回注入事件（终态 payload 附带 chaos_events）。"""
        if chaos_raw:
            from aite.chaos import run_with_chaos

            async def _business():
                return await execute_tool(raw, work_dir=work_dir,
                                          control=control)

            (result, _snap, _req), events = await run_with_chaos(chaos_raw,
                                                                 _business)
            return result, events
        result, _snap, _req = await execute_tool(raw, work_dir=work_dir,
                                                 control=control)
        return result, None

    def _watch_stop(self, task_id: str, control: ToolRunControl,
                    loop: asyncio.AbstractEventLoop,
                    stop: threading.Event) -> None:
        """master 停止信令消费线程：轮询任务状态，stopping/force_stopping →
        置对应 ToolRunControl 事件（适配器监督循环排空/杀树）后退出。"""
        while not stop.is_set():
            if stop.wait(self.interval):
                return
            try:
                data = self._get(f"/agent-tasks/{task_id}")
            except Exception as exc:  # noqa: BLE001 - 常驻监听：网络抖动不退出
                logger.debug("停止信令轮询失败（重试）: %s", exc)
                continue
            status = data.get("status")
            if status not in ("stopping", "force_stopping"):
                continue
            event = (control.force_event if status == "force_stopping"
                     else control.cancel_event)
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                return   # 执行 loop 已收尾关闭，信令失去意义
            logger.info("收到停止信令 %s: task=%s", status, task_id)
            return

    def _get(self, path: str) -> dict:
        with httpx.Client(timeout=30, headers=self._headers) as client:
            resp = client.get(f"{self.master}/api/v1{path}")
            resp.raise_for_status()
            return resp.json()

    def _post_file(self, task_id: str, rel_path: str, data: str, *,
                   mode: str, encoding: str) -> None:
        """产物增量上传（独立长超时：db 快照 gzip 后仍可能数 MB）。"""
        with httpx.Client(timeout=120, headers=self._headers) as client:
            resp = client.post(
                f"{self.master}/api/v1/agent-tasks/{task_id}/files",
                json={"path": rel_path, "mode": mode,
                      "encoding": encoding, "data": data})
            resp.raise_for_status()

    # ------------------------------------------------------------------ http

    def _register(self) -> None:
        body = {"name": self.name, "labels": self.labels, "version": __version__}
        data = self._post("/agents/register", body)
        self.agent_id = data["id"]
        logger.info("agent 已注册: %s (%s)", data["name"], self.agent_id)

    def _post(self, path: str, body: dict) -> dict:
        with httpx.Client(timeout=30, headers=self._headers) as client:
            resp = client.post(f"{self.master}/api/v1{path}", json=body)
            resp.raise_for_status()
            return resp.json()

    @staticmethod
    def _stamp() -> str:
        return datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")


class _TaskMonitor:
    """执行期产物增量上传线程（拉取式协议观测通道的 agent 侧）。

    每 monitor_interval 秒做两件事：①work_dir/logs/*.log 增量 append 上传
    （master 端运行中「日志」tab 实时可见）；②perf_raw/**/benchmark_data.db
    经 sqlite backup API 取一致性快照 gzip 上传（master 端运行中分位时序
    现算生效——直接拷文件会丢 WAL 未 checkpoint 数据）。stop() 阻塞等线程
    退出后补最后一轮上传（执行刚结束数据最全），再由调用方 POST 终态。
    """

    def __init__(self, client: AgentClient, task_id: str, work_dir: Path,
                 interval: float) -> None:
        self._client = client
        self._task_id = task_id
        self._work_dir = work_dir
        self._interval = interval
        self._offsets: dict[Path, int] = {}   # 日志增量水位（按文件）
        self._stop_evt = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """停止线程并做收尾上传；周期 + 上传耗时上限兜底 join。"""
        self._stop_evt.set()
        self._thread.join(timeout=self._interval + 120)
        self._flush()

    # ------------------------------------------------------------------ loop
    def _loop(self) -> None:
        while not self._stop_evt.wait(self._interval):
            self._flush()

    def _flush(self) -> None:
        """一轮增量上传：日志 + db 快照；单轮失败不退出（下轮重试）。"""
        try:
            self._upload_logs()
            self._upload_dbs()
        except Exception as exc:  # noqa: BLE001 - 常驻监控：网络抖动不退出
            logger.warning("产物增量上传失败（下轮重试）: %s", exc)

    # ----------------------------------------------------------------- logs
    def _upload_logs(self) -> None:
        logs_dir = self._work_dir / "logs"
        if not logs_dir.is_dir():
            return
        for path in sorted(logs_dir.glob("*.log")):
            try:
                size = path.stat().st_size
            except OSError:
                continue
            offset = self._offsets.get(path, 0)
            if size < offset:        # 日志被重写/轮转：从头重传
                offset = 0
            if size == offset:
                continue
            with open(path, "rb") as fh:
                fh.seek(offset)
                chunk = fh.read(size - offset)
            text, consumed = _safe_decode_head(chunk)
            if not text:
                continue
            self._offsets[path] = offset + consumed
            rel = path.relative_to(self._work_dir).as_posix()
            self._client._post_file(self._task_id, rel, text,
                                    mode="append", encoding="utf8")

    # ------------------------------------------------------------------ dbs
    def _upload_dbs(self) -> None:
        for db_path in sorted(self._work_dir.glob("**/benchmark_data.db")):
            blob = self._snapshot_db(db_path)
            if blob is None:
                continue
            rel = db_path.relative_to(self._work_dir).as_posix()
            self._client._post_file(
                self._task_id, rel, base64.b64encode(blob).decode("ascii"),
                mode="replace", encoding="gzip_b64")

    @staticmethod
    def _snapshot_db(db_path: Path) -> bytes | None:
        """sqlite backup API 一致性快照 → gzip 字节；占用/损坏返回 None
        （下轮重试）。子进程持续写库，直接 read 会拿到撕裂页。"""
        import sqlite3

        tmp_dir = Path(tempfile.mkdtemp(prefix="agent_snap_"))
        tmp = tmp_dir / "snap.db"
        src = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(str(tmp))
            try:
                src.backup(dst)
            finally:
                dst.close()
            return gzip.compress(tmp.read_bytes())
        except (sqlite3.Error, OSError):
            logger.warning("db 快照失败（下轮重试）: %s", db_path)
            return None
        finally:
            src.close()
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _safe_decode_head(chunk: bytes) -> tuple[str, int]:
    """解码日志增量的安全前缀：返回 (文本, 消费字节数)。chunk 尾部截断的
    多字节序列（UTF-8 中文被读边界切开）留待下轮，避免边界替换字符。"""
    for cut in range(4):
        try:
            return chunk[: len(chunk) - cut].decode("utf-8"), len(chunk) - cut
        except UnicodeDecodeError:
            continue
    return "", 0
