#!/bin/bash
# noVNC 启动包装脚本：等待 VNC 端口真正就绪后再启动 websockify
# 避免开机时 VNC 尚未 listen 导致 websockify 连不上而反复失败

# 加载环境变量（失败则回退默认值）
if [ -r /wechat/config/env.sh ]; then
    set -a
    source /wechat/config/env.sh
    set +a
fi

VNC_PORT="${VNC_PORT:-5991}"
NOVNC_PORT="${NOVNC_PORT:-8060}"

echo "[novnc] VNC_PORT=${VNC_PORT} NOVNC_PORT=${NOVNC_PORT}"

# 轮询等待 VNC 端口就绪（最多 120 秒）
ready=0
for i in $(seq 1 120); do
    if (exec 3<>/dev/tcp/127.0.0.1/${VNC_PORT}) 2>/dev/null; then
        exec 3>&-
        echo "[novnc] VNC port ${VNC_PORT} ready after ${i}s"
        ready=1
        break
    fi
    echo "[novnc] waiting for VNC port ${VNC_PORT} ... (${i}s)"
    sleep 1
done

if [ "$ready" -ne 1 ]; then
    echo "[novnc] ERROR: VNC port ${VNC_PORT} not ready after 120s, aborting"
    exit 1
fi

echo "[novnc] starting websockify on 127.0.0.1:${NOVNC_PORT} -> localhost:${VNC_PORT}"
exec python3 -m websockify --web /wechat/program/noVNC "127.0.0.1:${NOVNC_PORT}" "localhost:${VNC_PORT}"
