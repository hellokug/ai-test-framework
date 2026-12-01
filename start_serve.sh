#!/usr/bin/env bash
# start_serve.sh —— 后端 aite serve + 前端 vite dev 一键启动（跨平台 Windows/Linux）。
# 用法：见下方各段注释；执行机另起 ./start_agent.sh。
set -u
cd "$(dirname "$0")"   # RISK: 切仓库根，./aite.db ./logs ./reports 跟随启动 CWD
HOST="${HOST:-0.0.0.0}"   # RISK: 缺省对外暴露（云服务器即开即用）；仅本机用 HOST=127.0.0.1
PORT="${PORT:-8300}"
DB="${DB:-}"
WEB="${WEB:-1}"
WEB_PORT="${WEB_PORT:-5173}"

resolve_py() {
    # 解释器探测：PYTHON 覆盖 > 已激活 conda > Linux venv > Windows venv > python3 > python
    [ -n "${PYTHON:-}" ] && { printf '%s\n' "$PYTHON"; return; }
    if [ -n "${CONDA_PREFIX:-}" ]; then
        [ -x "$CONDA_PREFIX/bin/python" ] && { printf '%s\n' "$CONDA_PREFIX/bin/python"; return; }
        [ -x "$CONDA_PREFIX/python.exe" ] && { printf '%s\n' "$CONDA_PREFIX/python.exe"; return; }
    fi
    [ -x ".venv/bin/python" ] && { printf '%s\n' ".venv/bin/python"; return; }
    [ -x ".venv/Scripts/python.exe" ] && { printf '%s\n' ".venv/Scripts/python.exe"; return; }
    command -v python3 >/dev/null 2>&1 && { printf '%s\n' "python3"; return; }
    printf '%s\n' "python"
}

# 端口占用探测：Linux 用 ss，Windows 用 netstat -an；都没有则放行不拦
port_busy() {
    if command -v ss >/dev/null 2>&1; then
        ss -ltn 2>/dev/null | grep -qE "[:.]${1}[[:space:]]"
    elif command -v netstat >/dev/null 2>&1; then
        netstat -an 2>/dev/null | grep -qE "[:.]${1}[[:space:]].*LISTEN"
    else
        return 1   # RISK: 探测工具都缺时不拦截，宁可放行
    fi
}

# 后端端口守卫：双进程同端口监听会抢请求（Windows SO_REUSEADDR）
if port_busy "$PORT"; then
    echo "[!] 后端端口 ${PORT} 已被占用，拒绝重复启动；先查监听归属再决定"
    exit 1
fi

PY="$(resolve_py)"

web_pid=""
if [ "$WEB" = "1" ]; then
    if port_busy "$WEB_PORT"; then
        echo "[web] ${WEB_PORT} 已被占用，跳过前端启动（复用现有实例）"
    else
        vite_args=(--port "$WEB_PORT" --strictPort)
        [ "$HOST" = "0.0.0.0" ] && vite_args+=(--host 0.0.0.0)
        echo "[run] web-ui/vue-app: npm run dev ${vite_args[*]}"
        # RISK: AITE_API 跟随后端 PORT，vite 的 /api 代理指到本次后端
        ( cd web-ui/vue-app && \
          { [ -d node_modules ] || npm install; } && \
          AITE_API="http://127.0.0.1:${PORT}" npm run dev -- "${vite_args[@]}"; ) 2>&1 | sed -u 's/^/[web] /' &
        web_pid=$!
    fi
fi

cleanup() { [ -n "$web_pid" ] && kill "$web_pid" 2>/dev/null || true; }
# RISK: Ctrl+C 走控制台广播 vite 自退；trap 补后端先亡路径的 vite 击杀（best-effort）
trap cleanup EXIT

cmd=("$PY" -m aite.cli.main serve --host "$HOST" --port "$PORT")
[ -n "$DB" ] && cmd+=(--db "$DB")
echo "[run] ${cmd[*]}"
"${cmd[@]}" "$@"
