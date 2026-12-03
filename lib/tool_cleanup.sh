#!/bin/bash
# 系统缓存/日志清理：scan | clean <类别列表,逗号分隔>
# 类别：apt | autoremove | journal | logs | tmp | pip | npm
# 绝不删除微信数据库、MemoTrace 数据与 /wechat/config 配置。
set -uo pipefail
LOG="/wechat/logs/cleanup.log"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

dir_bytes() { [ -d "$1" ] && du -sb "$1" 2>/dev/null | cut -f1 || echo 0; }
human() { local n=${1:-0}; if [ "$n" -ge 1073741824 ]; then echo "$(awk -v x=$n 'BEGIN{printf "%.2f",x/1073741824}') GB"; elif [ "$n" -ge 1048576 ]; then echo "$(awk -v x=$n 'BEGIN{printf "%.1f",x/1048576}') MB"; else echo "$((n/1024)) KB"; fi; }

scan_item() {
    local id="$1" name="$2" bytes="$3" desc="$4"
    printf '%s|%s|%s|%s\n' "$id" "$name" "$bytes" "$desc"
}

scan() {
    local apt_b journal_b logs_b tmp_b pip_b npm_b
    apt_b=$(find /var/cache/apt/archives -maxdepth 1 -name '*.deb' -type f -printf '%s\n' 2>/dev/null | awk '{s+=$1} END{print s+0}')
    journal_b=$(journalctl --disk-usage 2>/dev/null | grep -oE '[0-9.]+[MGTK]' | head -1 | sed -E 's/([0-9.]+)([MGTK])/\1 \2/' | awk '{v=$1;u=$2;if(u=="G")printf "%.0f\n",v*1073741824;else if(u=="M")printf "%.0f\n",v*1048576;else if(u=="K")printf "%.0f\n",v*1024;else printf "%.0f\n",v}')
    [ -n "$journal_b" ] || journal_b=0
    logs_b=$(find /wechat/logs -maxdepth 1 -type f -name '*.log' -mtime +30 -printf '%s\n' 2>/dev/null | awk '{s+=$1} END{print s+0}')
    tmp_b=$(find /tmp -maxdepth 2 -type f -mtime +7 -printf '%s\n' 2>/dev/null | awk '{s+=$1} END{print s+0}')
    pip_b=$(dir_bytes /root/.cache/pip)
    npm_b=$(dir_bytes /root/.npm/_cacache)
    echo "=== 可清理项扫描 ==="
    echo "磁盘可用: $(df -h / | awk 'NR==2{print $4}')"
    scan_item apt "APT 安装包缓存" "$apt_b" "/var/cache/apt/archives/*.deb"
    scan_item autoremove "APT 无用依赖" 0 "需 apt-get autoremove --dry-run 评估"
    scan_item journal "systemd 日志" "$journal_b" "journalctl 保留最近 200MB"
    scan_item logs "项目旧日志(>30天)" "$logs_b" "/wechat/logs/*.log"
    scan_item tmp "/tmp 旧文件(>7天)" "$tmp_b" "仅普通文件"
    scan_item pip "pip 下载缓存" "$pip_b" "/root/.cache/pip"
    scan_item npm "npm 缓存" "$npm_b" "/root/.npm/_cacache"
}

clean_one() {
    case "$1" in
        apt)        apt-get clean && log "已清理 APT 包缓存" ;;
        autoremove) DEBIAN_FRONTEND=noninteractive apt-get autoremove -y >>"$LOG" 2>&1 && log "已移除无用依赖" ;;
        journal)    journalctl --vacuum-size=200M >>"$LOG" 2>&1 && log "已压缩 systemd 日志至 200MB" ;;
        logs)       find /wechat/logs -maxdepth 1 -type f -name '*.log' -mtime +30 -delete 2>/dev/null && log "已删除 30 天前项目日志" ;;
        tmp)        find /tmp -maxdepth 2 -type f -mtime +7 -delete 2>/dev/null && log "已删除 /tmp 7 天前普通文件" ;;
        pip)        rm -rf /root/.cache/pip && log "已清理 pip 缓存" ;;
        npm)        npm cache clean --force >>"$LOG" 2>&1 && log "已清理 npm 缓存" ;;
        *) echo "未知类别: $1"; return 1 ;;
    esac
}

case "${1:-scan}" in
  scan) scan ;;
  clean)
    IFS=',' read -ra items <<<"${2:-}"
    [ "${#items[@]}" -eq 0 ] && { echo "未指定清理类别"; exit 2; }
    echo "清理前可用: $(df -h / | awk 'NR==2{print $4}')"
    for it in "${items[@]}"; do clean_one "$it" || true; done
    echo "清理后可用: $(df -h / | awk 'NR==2{print $4}')"
    scan
    ;;
  *) echo "用法: $0 scan | clean <apt,autoremove,journal,logs,tmp,pip,npm>"; exit 2 ;;
esac
