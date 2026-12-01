#!/usr/bin/env bash
# 启动 master + 前端 dev（后端 aite serve + 前端 vite，Ctrl+C 一起停）。
# 用法：
#   ./start_serve.sh                              # 后端 127.0.0.1:8300 + 前端 http://localhost:5173
#   PORT=8391 ./start_serve.sh                    # 后端换端口（vite /api 代理自动跟随）
#   WEB=0 ./start_serve.sh                        # 只起后端
#   WEB_PORT=5174 ./start_serve.sh                # 前端换端口
#   DB="sqlite+aiosqlite:///D:/x.db" ./start_serve.sh
#   ./start_serve.sh --reload                     # 额外旗标透传给 aite serve
# 执行机另起：./start_agent.sh。
set -u
cd "$(dirname "$0")"            # RISK: 切仓库根——./aite.db ./logs ./reports 约定跟随启动 CWD
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8300}"
DB="${DB:-}"
WEB="${WEB:-1}"
WEB_PORT="${WEB_PORT:-5173}"

# 后端端口守卫：Windows SO_REUSEADDR 允许双进程同端口监听，残留实例会抢请求
# （守卫→子进程 bind 之间约 8s 竞态窗口，窗口内双开拦不住，启动后核对 [run] 行只一份）
if netstat -ano | grep -qE ":${PORT}[[:space:]].*LISTENING"; then
    echo "[!] 后端端口 ${PORT} 已被占用，拒绝重复启动；先 netstat -ano | grep ':${PORT}.*LISTENING' 查归属"
    exit 1
fi

web_pid=""
if [ "$WEB" = "1" ]; then
    # 前端端口守卫：5173 被占时 vite 会静默换 5174+，owner 按文档访问 5173 会撞旧实例——直接跳过
    if netstat -ano | grep -qE ":${WEB_PORT}[[:space:]].*LISTENING"; then
        echo "[web] ${WEB_PORT} 已被占用，跳过前端启动（复用现有实例；确认是旧 vite 先关掉再跑本脚本）"
    else
        echo "[run] web-ui/vue-app: npm run dev -- --port ${WEB_PORT} --strictPort"
        # RISK: AITE_API 跟随后端 PORT——vite 的 /api 代理必须指到本次后端，别落缺省 8300
        ( cd web-ui/vue-app && AITE_API="http://127.0.0.1:${PORT}" \
          npm run dev -- --port "$WEB_PORT" --strictPort 2>&1 | sed -u 's/^/[web] /' ) &
        web_pid=$!
    fi
fi

cleanup() { [ -n "$web_pid" ] && kill "$web_pid" 2>/dev/null; }
# RISK: Ctrl+C 走控制台广播 vite 自退；此 trap 补「后端先亡/退出」路径的 vite 击杀（best-effort）
trap cleanup EXIT

cmd=(.venv/Scripts/python.exe -m aite.cli.main serve --host "$HOST" --port "$PORT")
[ -n "$DB" ] && cmd+=(--db "$DB")
echo "[run] ${cmd[*]}"
"${cmd[@]}" "$@"
