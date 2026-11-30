"""一键启动：master（aite serve）+ 执行机 agent（aite agent serve）。

把平时分开敲的两条常驻命令合成一条：

    .venv/Scripts/python.exe scripts/start_all.py
    .venv/Scripts/python.exe scripts/start_all.py --port 8300 --name bench-1 --labels perf
    .venv/Scripts/python.exe scripts/start_all.py --db "sqlite+aiosqlite:///D:/x.db"

行为：先拉 master，轮询 /api/v1/health 就绪后再拉 agent（--master 指向 master）；
两侧日志带 [master]/[agent] 前缀转发到当前控制台；Ctrl+C 一次双停（master 先
等 uvicorn 优雅停机窗口，超时才强杀）。启动前端口被占直接拒绝并提示 netstat
排查——Windows SO_REUSEADDR 允许双进程同端口监听，残留实例会抢请求。
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
HEALTH_PATH = "/api/v1/health"
GRACEFUL_WAIT_S = 15


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="一键启动 master + 执行机 agent")
    ap.add_argument("--host", default="127.0.0.1", help="master 监听地址")
    ap.add_argument("--port", type=int, default=8300, help="master 端口")
    ap.add_argument("--db", default=None, help="storage url override（SQLAlchemy URL）")
    ap.add_argument("--name", default=None, help="执行机名称，缺省取主机名")
    ap.add_argument("--labels", default=None, help="执行机标签，逗号分隔")
    ap.add_argument("--interval", type=float, default=5.0, help="心跳间隔（秒）")
    ap.add_argument("--health-timeout", type=float, default=60.0,
                    help="master 健康探活等待上限（秒）；低内存换页机导入慢，别给太小")
    return ap.parse_args()


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _relay(proc: subprocess.Popen, tag: str) -> None:
    # RISK: 子进程输出按行转发，坏编码行 errors=replace 容错，不让转发线程中断
    if proc.stdout is None:
        return
    for line in proc.stdout:
        print(f"[{tag}] {line.rstrip()}", flush=True)


def _spawn(cmd: list[str], tag: str) -> subprocess.Popen:
    print(f"[run] {' '.join(cmd)}", flush=True)
    # RISK: 不设 CREATE_NEW_PROCESS_GROUP——子进程共享控制台，Ctrl+C 原生送达走优雅停机
    proc = subprocess.Popen(
        cmd, cwd=ROOT, env=_child_env(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    threading.Thread(target=_relay, args=(proc, tag), daemon=True).start()
    return proc


def _port_taken(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        return s.connect_ex((host, port)) == 0


def _wait_health(base: str, deadline_s: float, master: subprocess.Popen) -> bool:
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        if master.poll() is not None:
            return False
        try:
            if httpx.get(base + HEALTH_PATH, timeout=2.0).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    return False


def _shutdown(procs: list[subprocess.Popen]) -> None:
    for proc in procs:
        if proc.poll() is not None:
            continue
        # RISK: 先等优雅停机（uvicorn timeout_graceful_shutdown=15），超时才 terminate/kill
        try:
            proc.wait(timeout=GRACEFUL_WAIT_S)
            continue
        except subprocess.TimeoutExpired:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> int:
    args = _parse_args()
    # RISK: 全局 chdir 到仓库根——./aite.db ./logs ./reports 约定跟随启动时 CWD
    os.chdir(ROOT)
    connect_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    base = f"http://{connect_host}:{args.port}"
    if _port_taken(connect_host, args.port):
        print(f"[!] 端口 {args.port} 已被占用，拒绝重复启动；"
              f"先 `netstat -ano | rg ':{args.port}.*LISTEN'` 查残留归属")
        return 1

    serve_cmd = [sys.executable, "-m", "aite.cli.main", "serve",
                 "--host", args.host, "--port", str(args.port)]
    if args.db:
        serve_cmd += ["--db", args.db]
    master = _spawn(serve_cmd, "master")
    if not _wait_health(base, args.health_timeout, master):
        print(f"[!] master 未就绪（超时 {args.health_timeout}s 或已退出），收工")
        _shutdown([master])
        return 1

    agent_cmd = [sys.executable, "-m", "aite.cli.main", "agent", "serve",
                 "--master", base, "--name", args.name or _default_name(),
                 "--interval", str(args.interval)]
    if args.labels:
        agent_cmd += ["--labels", args.labels]
    agent = _spawn(agent_cmd, "agent")
    print(f"[ok] master {base}（UI {base}/ui/）+ agent「{args.name or _default_name()}」"
          f"已拉起，Ctrl+C 双停")

    code = 0
    try:
        while True:
            if master.poll() is not None:
                print(f"[!] master 退出（code={master.returncode}），停 agent 收工")
                code = master.returncode or 1
                break
            if agent.poll() is not None:
                print(f"[!] agent 退出（code={agent.returncode}），停 master 收工")
                code = agent.returncode or 1
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[i] Ctrl+C，双停中…")
    finally:
        _shutdown([agent, master])
    print("[ok] 已全部停止")
    return code


def _default_name() -> str:
    return socket.gethostname().split(".")[0].lower() or "local"


if __name__ == "__main__":
    # 探活阶段被 Ctrl+C 时子进程同控制台会自行退出，这里兜底不打印堆栈
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
