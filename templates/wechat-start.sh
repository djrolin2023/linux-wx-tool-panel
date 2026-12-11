#!/bin/bash
# 微信系统统一启动脚本（VNC + XFCE + 微信；noVNC 由 wechat-novnc.service 管理）
source /wechat/config/env.sh 2>/dev/null

VNC_PORT="${VNC_PORT:-5901}"
NOVNC_PORT="${NOVNC_PORT:-8060}"
DISPLAY_NUM=$((VNC_PORT - 5900))

export DISPLAY=:${DISPLAY_NUM}
export USER=root
export HOME=/root
export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/0/bus"

# 优雅退出微信：先 TERM 等它自己退出，避免 X 被强杀导致微信判定异常退出、下次无法自动登录
stop_wechat_gracefully() {
    pgrep -f "/wechat/program/wechat/wechat" >/dev/null 2>&1 || return 0
    pkill -TERM -f "/wechat/program/wechat/wechat" 2>/dev/null || true
    for _ in $(seq 1 10); do
        pgrep -f "/wechat/program/wechat/wechat" >/dev/null 2>&1 || return 0
        sleep 1
    done
    pkill -KILL -f "/wechat/program/wechat/wechat" 2>/dev/null || true
}

case "$1" in
  start)
    echo "[wechat-start] 启动 VNC 服务..."
    if [ ! -f /root/.vnc/passwd ]; then
        echo "[wechat-start] 警告: VNC 密码文件不存在，创建临时密码"
        mkdir -p /root/.vnc /wechat/vnc/.vnc
        TMPPW=$(head -c 6 /dev/urandom | base64 | tr -dc 'a-zA-Z0-9' | head -c 8)
        printf "%s\n%s\n" "$TMPPW" "$TMPPW" | tightvncpasswd /root/.vnc/passwd >/dev/null 2>&1
        cp /root/.vnc/passwd /wechat/vnc/.vnc/passwd
        chmod 600 /root/.vnc/passwd /wechat/vnc/.vnc/passwd
        echo "[wechat-start] 临时 VNC 密码: $TMPPW （请尽快修改）"
        echo "$TMPPW" > /wechat/vnc/.vnc/tmp_password.txt
    elif [ -f /wechat/vnc/.vnc/passwd ]; then
        cp /wechat/vnc/.vnc/passwd /root/.vnc/passwd 2>/dev/null
        chmod 600 /root/.vnc/passwd 2>/dev/null
    fi

    stop_wechat_gracefully
    tightvncserver -kill :${DISPLAY_NUM} 2>/dev/null || true
    pkill -f "novnc_proxy" 2>/dev/null || true
    pkill -f websockify 2>/dev/null || true
    sleep 1

    tightvncserver :${DISPLAY_NUM} -geometry ${VNC_RESOLUTION:-1920x1080} -depth 24 -localhost
    sleep 2

    echo "[wechat-start] 启动 XFCE 桌面..."
    export DISPLAY=:${DISPLAY_NUM}
    # 输入法环境变量：必须在桌面与微信启动前导出，否则应用连不上 fcitx/搜狗
    export GTK_IM_MODULE=fcitx
    export QT_IM_MODULE=fcitx
    export XMODIFIERS=@im=fcitx
    export XIM=fcitx
    export XIM_PROGRAM=fcitx
    if command -v fcitx &>/dev/null; then
        nohup fcitx -d >> /wechat/logs/wechat.log 2>&1 &
        sleep 1
    fi
    # 搜狗拼音引擎：fcitx 只是前端，必须同时拉起 sogoupinyin-service，否则选不出字
    if [ -x /opt/sogoupinyin/files/bin/sogoupinyin-service ]; then
        pgrep -f sogoupinyin-service >/dev/null 2>&1 || \
            QT_PLUGIN_PATH=/usr/lib/x86_64-linux-gnu/qt5/plugins \
            nohup /opt/sogoupinyin/files/bin/sogoupinyin-service >> /wechat/logs/sogou-service.log 2>&1 &
    fi

    if command -v startxfce4 &>/dev/null; then
        nohup startxfce4 >> /wechat/logs/wechat.log 2>&1 &
    elif command -v xfce4-session &>/dev/null; then
        nohup xfce4-session >> /wechat/logs/wechat.log 2>&1 &
    fi
    sleep 3

    echo "[wechat-start] 启动微信..."
    if [ -x /wechat/program/wechat/wechat ]; then
        nohup /wechat/program/wechat/wechat >> /wechat/logs/wechat.log 2>&1 &
    fi
    sleep 2
    echo "[wechat-start] noVNC 由 wechat-novnc.service 托管，此处跳过"
    ;;

  stop)
    echo "[wechat-start] 停止所有服务..."
    stop_wechat_gracefully
    tightvncserver -kill :${DISPLAY_NUM} 2>/dev/null || true
    pkill -f "novnc_proxy" 2>/dev/null || true
    pkill -f websockify 2>/dev/null || true
    ;;

  status)
    if pgrep -f "Xtightvnc.*:${DISPLAY_NUM}" >/dev/null 2>&1; then
        echo "VNC 服务: ✓ 运行中 (端口 ${VNC_PORT})"
    else
        echo "VNC 服务: ✗ 未运行"
    fi
    if netstat -tlnp 2>/dev/null | grep -q ":${NOVNC_PORT} "; then
        echo "noVNC:    ✓ 运行中 (端口 ${NOVNC_PORT})"
    else
        echo "noVNC:    ✗ 未运行"
    fi
    ;;
esac
