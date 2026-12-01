#!/usr/bin/env bash
# 启动 master 服务（aite serve）——仓库根一键启动。
# 用法：
#   ./start_serve.sh                                        # 缺省 127.0.0.1:8300，库取 ./aite.db
#   PORT=8391 DB="sqlite+aiosqlite:///D:/x.db" ./start_serve.sh
#   ./start_serve.sh --reload                               # 额外旗标原样透传给 aite serve
# 执行机另起：./start_agent.sh（等本服务就绪后拉起）。
set -u
cd "$(dirname "$0")"            # RISK: 切仓库根——./aite.db ./logs ./reports 约定跟随启动 CWD
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8300}"
DB="${DB:-}"

# 端口残留守卫：Windows SO_REUSEADDR 允许双进程同端口监听，残留实例会抢请求
# （守卫→子进程 bind 之间约 8s 竞态窗口，窗口内双开拦不住，启动后核对 [run] 行只一份）
if netstat -ano | grep -qE ":${PORT}[[:space:]].*LISTENING"; then
    echo "[!] 端口 ${PORT} 已被占用，拒绝重复启动；先 netstat -ano | grep ':${PORT}.*LISTENING' 查归属"
    exit 1
fi

cmd=(.venv/Scripts/python.exe -m aite.cli.main serve --host "$HOST" --port "$PORT")
[ -n "$DB" ] && cmd+=(--db "$DB")
echo "[run] ${cmd[*]}"
# RISK: exec 让 python 接管本 shell——Ctrl+C 直达 uvicorn 走优雅停机，退出码原样透传
exec "${cmd[@]}" "$@"
