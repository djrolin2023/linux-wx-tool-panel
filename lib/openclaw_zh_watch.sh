#!/bin/bash
# OpenClaw npm 升级检测：一旦 dist 里重新出现英文回执，自动重跑中文化补丁并重启网关。
# 每 30 分钟由 /etc/cron.d/openclaw-zh 调用；无变化时不重启，不打扰服务。
DIST="${OPENCLAW_DIST:-/root/.nvm/versions/node/v22.23.1/lib/node_modules/openclaw/dist}"
LOG="${OPENCLAW_ZH_LOG:-/wechat/logs/openclaw-zh.log}"

has_english() {
    grep -RFq -e '✅ New session started.' -e '✅ Session reset.' \
        -e '✅ ACP session reset in place.' -e '⚠️ ACP session reset failed.' \
        "$DIST"/*.js 2>/dev/null
}

if has_english; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] 检测到英文回执，重跑中文化补丁..." >> "$LOG"
    /bin/bash /wechat/lib/patch_openclaw_zh.sh >> "$LOG" 2>&1
    if ! has_english; then
        systemctl restart openclaw-gateway.service >> "$LOG" 2>&1
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] 补丁完成，网关已重启" >> "$LOG"
    else
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] 仍有英文回执残留，请人工检查" >> "$LOG"
    fi
fi
