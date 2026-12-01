"""启动 master 服务（aite serve）——owner 常用启动命令的包装。

    .venv/Scripts/python.exe scripts/start_serve.py
    .venv/Scripts/python.exe scripts/start_serve.py --port 8300
    .venv/Scripts/python.exe scripts/start_serve.py --db "sqlite+aiosqlite:///D:/x.db"

价值点：①固定切到仓库根跑（./aite.db ./logs ./reports 约定跟随，任何 CWD 启动
都落对位置）；②启动前端口残留守卫——Windows SO_REUSEADDR 允许双进程同端口
监听，残留实例会抢请求；③日志直落当前控制台（uvicorn 自带文件双写 logs/），
Ctrl+C 走 uvicorn 优雅停机。执行机另起：scripts/start_agent.py。
"""
from __future__ import annotations

import argparse
import contextlib
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="启动 master（aite serve）")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址")
    ap.add_argument("--port", type=int, default=8300, help="监听端口")
    ap.add_argument("--db", default=None, help="storage url override（SQLAlchemy URL）")
    return ap.parse_args()


def _port_taken(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        return s.connect_ex((host, port)) == 0


def main() -> int:
    args = _parse_args()
    # RISK: 全局 chdir 到仓库根——./aite.db ./logs ./reports 约定跟随启动时 CWD
    os.chdir(ROOT)
    probe_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    if _port_taken(probe_host, args.port):
        print(f"[!] 端口 {args.port} 已被占用，拒绝重复启动；"
              f"先 `netstat -ano | rg ':{args.port}.*LISTEN'` 查残留归属")
        return 1

    cmd = [sys.executable, "-m", "aite.cli.main", "serve",
           "--host", args.host, "--port", str(args.port)]
    if args.db:
        cmd += ["--db", args.db]
    print(f"[run] {' '.join(cmd)}", flush=True)
    # RISK: 子进程不设 CREATE_NEW_PROCESS_GROUP——共享控制台，Ctrl+C 原生送达走优雅停机
    proc = subprocess.Popen(cmd, cwd=ROOT)
    # 控制台 Ctrl+C 已同时送达子进程走优雅停机，这里只兜住脚本自身不打印堆栈
    with contextlib.suppress(KeyboardInterrupt):
        proc.wait()
    return proc.returncode if proc.returncode is not None else 0


if __name__ == "__main__":
    sys.exit(main())
