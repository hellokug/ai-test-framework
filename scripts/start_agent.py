"""启动执行机 agent（aite agent serve）——先等 master 就绪再常驻领任务。

    .venv/Scripts/python.exe scripts/start_agent.py
    .venv/Scripts/python.exe scripts/start_agent.py --master http://127.0.0.1:8300 --name bench-1 --labels perf
    .venv/Scripts/python.exe scripts/start_agent.py --master http://<远程IP>:8300 --name node-2

价值点：①master 未就绪时 AgentClient._register 直接崩（无重试），这里先轮询
/api/v1/health（缺省上限 60s，低内存换页机导入慢）再拉 agent，失败给明确提示；
②执行机名称缺省取主机名；③日志直落当前控制台，Ctrl+C 退出。master 另起：
scripts/start_serve.py。
"""
from __future__ import annotations

import argparse
import contextlib
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
HEALTH_PATH = "/api/v1/health"


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="启动执行机 agent（aite agent serve）")
    ap.add_argument("--master", default="http://127.0.0.1:8300",
                    help="master 地址（aite serve）")
    ap.add_argument("--name", default=None, help="执行机名称，缺省取主机名")
    ap.add_argument("--labels", default=None, help="执行机标签，逗号分隔")
    ap.add_argument("--interval", type=float, default=5.0, help="心跳间隔（秒）")
    ap.add_argument("--health-timeout", type=float, default=60.0,
                    help="等 master 就绪的上限（秒）")
    return ap.parse_args()


def _wait_health(base: str, deadline_s: float) -> bool:
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        try:
            if httpx.get(base + HEALTH_PATH, timeout=3.0).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    return False


def main() -> int:
    args = _parse_args()
    # RISK: 全局 chdir 到仓库根——agent 执行工具时的产物/日志相对路径约定跟随
    os.chdir(ROOT)
    name = args.name or socket.gethostname().split(".")[0].lower() or "local"
    base = args.master.rstrip("/")
    if not _wait_health(base, args.health_timeout):
        print(f"[!] master {base} 在 {args.health_timeout}s 内未就绪，"
              f"agent 注册必崩；先起 master：scripts/start_serve.py")
        return 1

    cmd = [sys.executable, "-m", "aite.cli.main", "agent", "serve",
           "--master", base, "--name", name, "--interval", str(args.interval)]
    if args.labels:
        cmd += ["--labels", args.labels]
    print(f"[run] {' '.join(cmd)}", flush=True)
    # RISK: 子进程不设 CREATE_NEW_PROCESS_GROUP——共享控制台，Ctrl+C 原生送达
    proc = subprocess.Popen(cmd, cwd=ROOT)
    # 控制台 Ctrl+C 已同时送达子进程，这里只兜住脚本自身不打印堆栈
    with contextlib.suppress(KeyboardInterrupt):
        proc.wait()
    return proc.returncode if proc.returncode is not None else 0


if __name__ == "__main__":
    sys.exit(main())
