#!/usr/bin/env bash
# 启动执行机 agent（aite agent serve）——先等 master 就绪再常驻领任务。
# 用法：
#   ./start_agent.sh                                        # 连本机 8300，名取主机名
#   MASTER=http://192.168.x.x:8300 NAME=node-2 LABELS=perf,gpu ./start_agent.sh
# master 另起：./start_serve.sh。
set -u
cd "$(dirname "$0")"            # RISK: 切仓库根——agent 执行工具的产物/日志相对路径约定跟随
MASTER="${MASTER:-http://127.0.0.1:8300}"
# RISK: 主机名含非 ASCII 时按字节透传（tr 只动 A-Z，多字节不受伤，同 Python 版行为）
NAME="${NAME:-$(hostname | cut -d. -f1 | tr '[:upper:]' '[:lower:]')}"
LABELS="${LABELS:-}"
INTERVAL="${INTERVAL:-5.0}"
TIMEOUT="${TIMEOUT:-60}"

# master 未就绪时 AgentClient._register 直接崩（无重试），先轮询健康口
deadline=$(( $(date +%s) + TIMEOUT ))
ok=0
while [ "$(date +%s)" -lt "$deadline" ]; do
    if curl -fsS --max-time 3 "$MASTER/api/v1/health" >/dev/null 2>&1; then ok=1; break; fi
    sleep 0.5
done
if [ "$ok" != 1 ]; then
    echo "[!] master $MASTER 在 ${TIMEOUT}s 内未就绪，agent 注册必崩；先起 master：./start_serve.sh"
    exit 1
fi

cmd=(.venv/Scripts/python.exe -m aite.cli.main agent serve --master "$MASTER" --name "$NAME" --interval "$INTERVAL")
[ -n "$LABELS" ] && cmd+=(--labels "$LABELS")
echo "[run] ${cmd[*]}"
# RISK: exec 让 python 接管本 shell——Ctrl+C 直达 agent，退出码原样透传
exec "${cmd[@]}" "$@"
