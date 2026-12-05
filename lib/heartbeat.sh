#!/bin/bash
# 微信心跳监控 - 增强版(含资源监控+小龙虾通知)
# 作者：乾明工作室 | https://wanglin.gd.cn
# 通知渠道：小龙虾(OpenClaw) → 微信消息

LOG_FILE="/wechat/logs/heartbeat.log"
MONITOR_FILE="/wechat/logs/monitor.json"
THROTTLE_FILE="/wechat/config/.notify_throttle.json"
WECHAT_BIN="/wechat/program/wechat/wechat"

source /wechat/config/env.sh 2>/dev/null
# 面板保存的配置（阈值等）在 www/config/env.sh，后者优先，缺失键沿用旧配置
source /wechat/www/config/env.sh 2>/dev/null
source /wechat/lib/openclaw_notify.sh 2>/dev/null
INTERVAL="${HEARTBEAT_INTERVAL:-30}"

# 通知函数 - 走面板模板系统
# 参数: event_id title content throttle_minutes [kwargs_json]
#   title/content 仅作日志/兼容保留，实际文案由面板模板生成
send_notify() {
    local EVENT_ID="$1" TITLE="$2" CONTENT="$3" THROTTLE_MIN="$4" KWARGS_JSON="${5:-{}}"
    [ "${NOTIFY_ENABLED:-false}" != "true" ] && return 1
    send_openclaw_alert "$EVENT_ID" "$TITLE" "$CONTENT" "$THROTTLE_MIN" "$KWARGS_JSON"
}

# 获取系统资源
get_sysinfo() {
    local CPU=0 MEM=0 DISK=0 MEM_TOTAL="" MEM_USED="" MEM_AVAIL=""
    local DISK_TOTAL="" DISK_USED="" DISK_AVAIL="" DISK_MOUNT="/" PROC_COUNT=0
    local LOAD="" UPTIME=""

    # CPU
    CPU=$(top -bn1 2>/dev/null | head -5 | grep -oP '\d+\.?\d*\s*id' | head -1 | awk '{print 100-$1}')
    CPU=${CPU:-0}

    # 内存
    read _ total used free _ <<< $(free -m 2>/dev/null | grep -E '^(Mem|内存)' | awk '{print $1,$2,$3,$4}')
    if [ -n "$total" ] && [ "$total" -gt 0 ]; then
        MEM=$((used * 100 / total))
        MEM_TOTAL="${total}MB"; MEM_USED="${used}MB"; MEM_AVAIL="${free}MB"
    fi

    # 磁盘
    DISK=$(df / 2>/dev/null | tail -1 | awk '{print $5}' | tr -d '%')
    DISK=${DISK:-0}
    read DISK_TOTAL DISK_USED DISK_AVAIL _ DISK_MOUNT <<< $(df -h / 2>/dev/null | tail -1 | awk '{print $2,$3,$4,$5,$6}')

    # 进程数
    PROC_COUNT=$(ps aux 2>/dev/null | wc -l)
    PROC_COUNT=$((PROC_COUNT - 1))

    # 负载
    LOAD=$(uptime 2>/dev/null | grep -oP 'load average:\s*\K.*' | head -1)
    UPTIME=$(uptime 2>/dev/null | head -1)

    echo "CPU=${CPU}|MEM=${MEM}|DISK=${DISK}|MEM_TOTAL=${MEM_TOTAL}|MEM_USED=${MEM_USED}|MEM_AVAIL=${MEM_AVAIL}|DISK_TOTAL=${DISK_TOTAL}|DISK_USED=${DISK_USED}|DISK_AVAIL=${DISK_AVAIL}|PROC=${PROC_COUNT}|LOAD=${LOAD}"
}

# 写入监控历史
write_monitor_history() {
    local DATA="$1"
    local CPU=$(echo "$DATA" | grep -oP 'CPU=\K[^|]+')
    local MEM=$(echo "$DATA" | grep -oP 'MEM=\K[^|]+')
    local DISK=$(echo "$DATA" | grep -oP 'DISK=\K[^|]+')
    local LOAD=$(echo "$DATA" | grep -oP 'LOAD=\K.*')
    local NOW=$(date '+%H:%M')

    python3 -c "
import json,os
h=[]
f='$MONITOR_FILE'
if os.path.exists(f):
    try:
        with open(f) as fp: h=json.load(fp)
    except: h=[]
h.append({'time':'$NOW','cpu':float($CPU or 0),'mem':float($MEM or 0),'disk':float($DISK or 0),'load':'$LOAD'})
if len(h)>288: h=h[-288:]
with open(f,'w') as fp: json.dump(h,fp,ensure_ascii=False)
" 2>/dev/null
}

# 构造资源告警的 kwargs JSON（CPU/内存/磁盘三处共用）
build_metric_kwargs() {
    python3 -c "import json;print(json.dumps({
        'cpu_percent':'${CPU}','memory_percent':'${MEM}',
        'memory_total':'${MEM_TOTAL}','memory_used':'${MEM_USED}',
        'disk_percent':'${DISK}','disk_total':'${DISK_TOTAL}',
        'disk_used':'${DISK_USED}','disk_available':'${DISK_AVAIL}'}))"
}

# 主循环
LAST_WECHAT_STATUS="running"
while true; do
    HOSTNAME=$(hostname)
    NOW=$(date '+%Y-%m-%d %H:%M:%S')
    # 每轮重新加载面板配置：阈值/开关改动即时生效（面板保存到 www/config/env.sh）
    source /wechat/www/config/env.sh 2>/dev/null

    # 1. 微信掉线检测（含恢复状态机）
    if ! pgrep -f "/wechat/program/wechat/wechat" > /dev/null 2>&1; then
        if [ "$LAST_WECHAT_STATUS" = "running" ]; then
            echo "$NOW 微信离线，尝试重启..." >> "$LOG_FILE"
            # 掉线通知
            send_notify "wechat_offline" \
                "${HOSTNAME}微信掉线通知" \
                "您的Linux微信已掉线，系统已尝试自动重启。时间:${NOW} 主机:${HOSTNAME}" \
                10
        fi
        export DISPLAY=:$((${VNC_PORT:-5901} - 5900))
        nohup "$WECHAT_BIN" >> /wechat/logs/wechat.log 2>&1 &
        echo "$NOW 微信已重启" >> "$LOG_FILE"
        LAST_WECHAT_STATUS="offline"
    else
        if [ "$LAST_WECHAT_STATUS" = "offline" ]; then
            echo "$NOW 微信已恢复在线" >> "$LOG_FILE"
            # 恢复通知
            send_notify "wechat_online" \
                "${HOSTNAME}微信已恢复" \
                "微信客户端已恢复正常在线。<br>恢复时间: ${NOW}<br>主机: ${HOSTNAME}" \
                30
        fi
        LAST_WECHAT_STATUS="running"
    fi

    # 2. 系统资源监控
    if [ "${NOTIFY_ENABLED:-false}" = "true" ]; then
        SYSINFO=$(get_sysinfo)
        CPU=$(echo "$SYSINFO" | grep -oP 'CPU=\K[^|]+')
        MEM=$(echo "$SYSINFO" | grep -oP 'MEM=\K[^|]+')
        DISK=$(echo "$SYSINFO" | grep -oP 'DISK=\K[^|]+')
        MEM_TOTAL=$(echo "$SYSINFO" | grep -oP 'MEM_TOTAL=\K[^|]+')
        MEM_USED=$(echo "$SYSINFO" | grep -oP 'MEM_USED=\K[^|]+')
        MEM_AVAIL=$(echo "$SYSINFO" | grep -oP 'MEM_AVAIL=\K[^|]+')
        DISK_TOTAL=$(echo "$SYSINFO" | grep -oP 'DISK_TOTAL=\K[^|]+')
        DISK_USED=$(echo "$SYSINFO" | grep -oP 'DISK_USED=\K[^|]+')
        DISK_AVAIL=$(echo "$SYSINFO" | grep -oP 'DISK_AVAIL=\K[^|]+')
        PROC_COUNT=$(echo "$SYSINFO" | grep -oP 'PROC=\K[^|]+')

        # CPU告警 (>90%)
        CPU_THRESHOLD="${NOTIFY_CPU_THRESHOLD:-90}"
        if [ "${CPU%%.*}" -ge "$CPU_THRESHOLD" ] 2>/dev/null; then
            KW=$(build_metric_kwargs)
            send_notify "cpu_high" \
                "${HOSTNAME}CPU使用率告警" \
                "CPU使用率超过阈值" \
                30 "$KW"
        fi

        # 内存告警 (>90%)
        MEM_THRESHOLD="${NOTIFY_MEM_THRESHOLD:-90}"
        if [ "${MEM%%.*}" -ge "$MEM_THRESHOLD" ] 2>/dev/null; then
            KW=$(build_metric_kwargs)
            send_notify "memory_high" \
                "${HOSTNAME}内存使用率告警" \
                "内存使用率超过阈值" \
                30 "$KW"
        fi

        # 磁盘告警：按「剩余空间档位」判定（NOTIFY_DISK_FREE_LEVELS，如 30,20,15,10,5）
        # 未配置档位时回退旧的「使用率阈值」判定（NOTIFY_DISK_THRESHOLD）
        DISK_FREE_LEVELS="${NOTIFY_DISK_FREE_LEVELS:-30,20,15,10,5}"
        DISK_FREE_PCT=""
        if [ -n "${DISK_TOTAL:-}" ] && [ -n "${DISK_AVAIL:-}" ] && [ "${DISK_TOTAL%%.*}" -gt 0 ] 2>/dev/null; then
            DISK_FREE_PCT=$(( DISK_AVAIL * 100 / DISK_TOTAL ))
        fi
        DISK_HIT=""
        if [ -n "$DISK_FREE_PCT" ] && [ -n "$DISK_FREE_LEVELS" ]; then
            _OLDIFS="$IFS"; IFS=','
            for _LV in $DISK_FREE_LEVELS; do
                _LV="${_LV// /}"
                [ -z "$_LV" ] && continue
                if [ "$DISK_FREE_PCT" -le "$_LV" ] 2>/dev/null; then
                    if [ -z "$DISK_HIT" ] || [ "$_LV" -lt "$DISK_HIT" ]; then DISK_HIT="$_LV"; fi
                fi
            done
            IFS="$_OLDIFS"
        fi
        if [ -n "$DISK_HIT" ]; then
            KW=$(build_metric_kwargs)
            KW=$(python3 -c "import json,sys;d=json.loads(sys.argv[1]);d['disk_free_level']=sys.argv[2];print(json.dumps(d,ensure_ascii=False))" "$KW" "$DISK_HIT" 2>/dev/null || echo "$KW")
            send_notify "disk_high" \
                "[紧急] ${HOSTNAME}磁盘空间告警" \
                "磁盘剩余空间低于 ${DISK_HIT}%" \
                60 "$KW"
        elif [ -z "${NOTIFY_DISK_FREE_LEVELS:-}" ]; then
            DISK_THRESHOLD="${NOTIFY_DISK_THRESHOLD:-90}"
            if [ "${DISK%%.*}" -ge "$DISK_THRESHOLD" ] 2>/dev/null; then
                KW=$(build_metric_kwargs)
                send_notify "disk_high" \
                    "[紧急] ${HOSTNAME}磁盘空间告警" \
                    "磁盘使用率超过阈值" \
                    60 "$KW"
            fi
        fi
    fi

        # 3. 小龙虾(OpenClaw) Gateway 监控
    if [ "${NOTIFY_ENABLED:-false}" = "true" ]; then
        OPENCLAW_PORT="${OPENCLAW_PORT:-18789}"
        if curl -s -o /dev/null -w "%{http_code}" --connect-timeout 2 "http://127.0.0.1:${OPENCLAW_PORT}/health" 2>/dev/null | grep -q "200"; then
            if [ "${LAST_OPENCLAW_STATUS:-online}" = "offline" ]; then
                send_notify "openclaw_online" \
                    "${HOSTNAME}小龙虾AI网关已恢复" \
                    "小龙虾(OpenClaw) Gateway 服务已恢复正常。<br>检测时间: ${NOW}<br>主机: ${HOSTNAME}" \
                    15
            fi
            LAST_OPENCLAW_STATUS="online"
        else
            if ! pgrep -f "openclaw-gateway" > /dev/null 2>&1; then
                if [ "${LAST_OPENCLAW_STATUS:-online}" = "online" ]; then
                    send_notify "openclaw_offline" \
                        "${HOSTNAME}小龙虾AI网关掉线" \
                        "小龙虾(OpenClaw) Gateway 服务已掉线！<br>检测时间: ${NOW}<br>主机: ${HOSTNAME}<br>AI 智能体和微信机器人可能无法正常工作。<br>请登录运维面板检查服务状态。" \
                        15
                fi
                LAST_OPENCLAW_STATUS="offline"
            fi
        fi
    fi

    # 4. 留痕(MemoTrace) 服务监控
    if [ "${NOTIFY_ENABLED:-false}" = "true" ]; then
        MEMOTRACE_PORT="${MEMOTRACE_PORT:-8091}"
        if curl -s -o /dev/null -w "%{http_code}" --connect-timeout 2 "http://127.0.0.1:${MEMOTRACE_PORT}/api/status" 2>/dev/null | grep -q "200"; then
            if [ "${LAST_MEMOTRACE_STATUS:-online}" = "offline" ]; then
                send_notify "memotrace_online" \
                    "${HOSTNAME}留痕分析服务已恢复" \
                    "留痕分析(MemoTrace)服务已恢复正常。<br>检测时间: ${NOW}<br>主机: ${HOSTNAME}" \
                    15
            fi
            LAST_MEMOTRACE_STATUS="online"
        else
            if ! systemctl is-active wechat-memotrace 2>/dev/null | grep -q "active"; then
                if [ "${LAST_MEMOTRACE_STATUS:-online}" = "online" ]; then
                    send_notify "memotrace_offline" \
                        "${HOSTNAME}留痕分析服务掉线" \
                        "留痕分析(MemoTrace)服务已掉线！<br>检测时间: ${NOW}<br>主机: ${HOSTNAME}<br>聊天记录分析功能暂不可用。<br>请登录运维面板检查服务状态。" \
                        15
                fi
                LAST_MEMOTRACE_STATUS="offline"
            fi
        fi
    fi

    # 4b. 图片 AES 密钥守护（微信重启后密钥会变，每 ~2 分钟补抓一次）
    if [ $(( $(date +%s) % 120 )) -lt 30 ] && [ -x /wechat/www/memotrace/scripts/guard_image_key.py ]; then
        /usr/bin/python3 /wechat/www/memotrace/scripts/guard_image_key.py >/dev/null 2>&1 &
    fi

    # 5. DDNS-GO 监控
    if [ "${DDNS_ENABLED:-false}" = "true" ] && [ "${NOTIFY_ENABLED:-false}" = "true" ]; then
        if check_ddns; then
            if [ "${LAST_DDNS_STATUS:-online}" = "offline" ]; then
                send_notify "ddns_online" \
                    "${HOSTNAME}DDNS服务已恢复" \
                    "DDNS-GO 服务已恢复正常。<br>检测时间: ${NOW}<br>主机: ${HOSTNAME}" \
                    30
            fi
            LAST_DDNS_STATUS="online"
        else
            if [ "${LAST_DDNS_STATUS:-online}" = "online" ]; then
                send_notify "ddns_offline" \
                    "${HOSTNAME}DDNS服务异常" \
                    "DDNS-GO 服务异常！<br>检测时间: ${NOW}<br>主机: ${HOSTNAME}<br>域名解析可能受影响。<br>端口: ${DDNS_PORT:-9876}" \
                    30
            fi
            LAST_DDNS_STATUS="offline"
        fi
    fi

    # 6. 写入监控历史(始终写入，供仪表盘使用)
    SYSINFO=$(get_sysinfo)
    write_monitor_history "$SYSINFO"

    # 7. SSL证书检查(每天一次) —— 证书由 Caddy 自动管理，检查当前生效证书
    if [ "$(date '+%H:%M')" = "08:00" ] || [ "$(date '+%H:%M')" = "20:00" ]; then
        if [ "${NOTIFY_ENABLED:-false}" = "true" ]; then
            END=$(echo | openssl s_client -connect 127.0.0.1:443 2>/dev/null \
                | openssl x509 -noout -enddate 2>/dev/null | sed 's/notAfter=//')
            DAYS_LEFT=999
            if [ -n "$END" ]; then
                DAYS_LEFT=$(( ( $(date -d "$END" +%s 2>/dev/null) - $(date +%s) ) / 86400 ))
            fi
            # 到期提醒档位（NOTIFY_SSL_WARN_DAYS，默认 7,3,1），取命中最紧的一档
            SSL_WARN_DAYS="${NOTIFY_SSL_WARN_DAYS:-7,3,1}"
            SSL_HIT=""
            _OLDIFS="$IFS"; IFS=','
            for _D in $SSL_WARN_DAYS; do
                _D="${_D// /}"
                [ -z "$_D" ] && continue
                if [ "$DAYS_LEFT" -le "$_D" ] 2>/dev/null; then
                    if [ -z "$SSL_HIT" ] || [ "$_D" -lt "$SSL_HIT" ]; then SSL_HIT="$_D"; fi
                fi
            done
            IFS="$_OLDIFS"
            if [ -n "$SSL_HIT" ]; then
                KW=$(python3 -c "import json;print(json.dumps({'ssl_days_left':'${DAYS_LEFT}','ssl_domain':'$(hostname -f 2>/dev/null || hostname)','ssl_expire_date':'${END}','ssl_warn_level':'${SSL_HIT}'}))")
                # 静默 1440 分钟 = 每天最多提醒一次（证书已过期时也只发一次/天）
                send_notify "ssl_expiring" \
                    "${HOSTNAME}SSL证书即将过期" \
                    "SSL证书剩余 ${DAYS_LEFT} 天，进入 ${SSL_HIT} 天提醒档位" \
                    1440 "$KW"
            fi
        fi
        # 证书续期已由 Caddy 自动接管，无需手动调用 ssl_renew.sh
    fi

    sleep "$INTERVAL"
done
