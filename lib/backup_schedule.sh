#!/bin/bash
# 自动备份时间设置：show | set <小时0-23> <分钟0-59>
# 配置存于 /wechat/config/env.sh，同时重写 /etc/cron.d/wechat-backup。
set -uo pipefail
ENV="/wechat/config/env.sh"
CRON="/etc/cron.d/wechat-backup"
LOG="/wechat/logs/backup.log"
get_val() { grep -E "^$1=" "$ENV" 2>/dev/null | tail -1 | cut -d'"' -f2; }
write_cron() {
    local h="$1" m="$2"
    cat > "$CRON" <<EOF
# /wechat 关键配置与状态自动备份（由面板设置，日志见 /wechat/logs/backup.log）
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin
${m} ${h} * * * root /bin/bash /wechat/lib/backup.sh >> /wechat/logs/backup.log 2>&1
EOF
    chmod 644 "$CRON"
}

case "${1:-show}" in
  show)
    cron_line=$(grep -v '^#' "$CRON" 2>/dev/null | grep -v '^$' | tail -1)
    cron_ok=0
    if [ -n "$cron_line" ] && printf '%s\n' "$cron_line" | grep -q '/wechat/lib/backup.sh'; then
        cron_ok=1
    fi
    m=$(printf '%s\n' "$cron_line" | awk '{print $1}')
    h=$(printf '%s\n' "$cron_line" | awk '{print $2}')
    if ! [[ "$h" =~ ^[0-9]+$ ]] || ! [[ "$m" =~ ^[0-9]+$ ]]; then
        h="$(get_val BACKUP_HOUR)"; m="$(get_val BACKUP_MINUTE)"
    fi
    [ -n "$h" ] || h=3; [ -n "$m" ] || m=30
    printf '当前自动备份时间: 每天 %02d:%02d\n' "$h" "$m"
    if [ "$cron_ok" -eq 1 ]; then
        printf 'cron 条目: %s\n' "$cron_line"
    else
        printf '警告: cron 条目尚未安装，自动备份实际未启用。请在备份管理页保存配置或应用时间。\n'
    fi
    ;;
  set)
    h="${2:-}"; m="${3:-}"
    [[ "$h" =~ ^[0-9]+$ ]] && [ "$h" -ge 0 ] && [ "$h" -le 23 ] || { echo "错误: 小时必须是 0-23"; exit 2; }
    [[ "$m" =~ ^[0-9]+$ ]] && [ "$m" -ge 0 ] && [ "$m" -le 59 ] || { echo "错误: 分钟必须是 0-59"; exit 2; }
    sed -i '/^BACKUP_HOUR=/d;/^BACKUP_MINUTE=/d' "$ENV"
    printf 'BACKUP_HOUR="%d"\nBACKUP_MINUTE="%d"\n' "$h" "$m" >> "$ENV"
    chmod 600 "$ENV"
    write_cron "$h" "$m"
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] 自动备份时间改为每天 $(printf '%02d:%02d' "$h" "$m")" >> "$LOG"
    printf '已设置自动备份时间: 每天 %02d:%02d\n' "$h" "$m"
    grep -v '^#' "$CRON" | grep -v '^$' | tail -1
    ;;
  *) echo "用法: $0 show | set <小时0-23> <分钟0-59>"; exit 2 ;;
esac
