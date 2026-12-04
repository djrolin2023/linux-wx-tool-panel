#!/bin/bash
# 自动备份周期设置：show | set <周期秒数|preset> [nextday0] | check
# 配置存于 /wechat/config/env.sh；cron 每 10 分钟调用 check 判断是否到期。
# preset: 1d / 3d / 7d / 30d；自定义直接传秒数。
set -uo pipefail
ENV="/wechat/config/env.sh"
CRON="/etc/cron.d/wechat-backup"
LOG="/wechat/logs/backup.log"
LAST="/wechat/backup/.last_auto_backup"

get_val() { grep -E "^$1=" "$ENV" 2>/dev/null | tail -1 | cut -d'"' -f2; }
set_val() {
  sed -i "/^$1=/d" "$ENV" 2>/dev/null || true
  printf '%s="%s"\n' "$1" "$2" >> "$ENV"
}
write_cron() {
  cat > "$CRON" <<'EOF'
# /wechat 自动备份：每 10 分钟检查是否到期（周期由面板设置）
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin
*/10 * * * * root /bin/bash /wechat/lib/backup_schedule.sh check >> /wechat/logs/backup.log 2>&1
EOF
  chmod 644 "$CRON"
}

human() {
  local s="${1:-0}" d h m
  d=$((s/86400)); h=$(((s%86400)/3600)); m=$(((s%3600)/60))
  local out=''
  [ "$d" -gt 0 ] && out+="${d}天"
  [ "$h" -gt 0 ] && out+="${h}小时"
  [ "$m" -gt 0 ] && out+="${m}分"
  [ -z "$out" ] && out='0分'
  echo "$out"
}

case "${1:-show}" in
  show)
    en=$(get_val BACKUP_ENABLED); en=${en:-1}
    sec=$(get_val BACKUP_INTERVAL_SEC); [ -n "$sec" ] || sec=86400
    nd=$(get_val BACKUP_NEXTDAY0); nd=${nd:-0}
    last=0; [ -f "$LAST" ] && last=$(cat "$LAST" 2>/dev/null || echo 0)
    printf '自动备份开关: %s\n' "$([ "$en" = "1" ] && echo '已启用' || echo '已关闭')"
    printf '当前自动备份周期: 每隔 %s（%s 秒）\n' "$(human "$sec")" "$sec"
    [ "$nd" = "1" ] && printf '起始基准: 上次备份次日 00:00\n' || printf '起始基准: 上次备份完成时刻\n'
    if [ "$last" -gt 0 ] 2>/dev/null; then
      printf '上次备份: %s\n' "$(date -d "@$last" '+%Y-%m-%d %H:%M:%S' 2>/dev/null)"
    else
      printf '上次备份: 尚未执行\n'
    fi
    grep -q 'backup_schedule.sh check' "$CRON" 2>/dev/null && printf '调度状态: cron 每10分钟检查\n' || printf '警告: cron 未安装\n'
    ;;
  enable|disable)
    if [ "$1" = "enable" ]; then val=1; label='已启用'; else val=0; label='已关闭'; fi
    set_val BACKUP_ENABLED "$val"
    chmod 600 "$ENV" 2>/dev/null || true
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] 自动备份$label" >> "$LOG"
    printf '自动备份%s\n' "$label"
    ;;
  set)
    raw="${2:-86400}"
    case "$raw" in
      1d) sec=86400 ;; 3d) sec=259200 ;; 7d) sec=604800 ;; 30d) sec=2592000 ;;
      *) [[ "$raw" =~ ^[0-9]+$ ]] && sec="$raw" || { echo "错误: 周期必须是秒数或 1d/3d/7d/30d"; exit 2; } ;;
    esac
    [ "$sec" -ge 60 ] || { echo "错误: 周期至少 60 秒"; exit 2; }
    nd="${3:-0}"; case "$nd" in 1|true|yes|on) nd=1 ;; *) nd=0 ;; esac
    set_val BACKUP_INTERVAL_SEC "$sec"
    set_val BACKUP_NEXTDAY0 "$nd"
    chmod 600 "$ENV" 2>/dev/null || true
    write_cron
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] 自动备份周期改为 $(human "$sec")（nextday0=$nd）" >> "$LOG"
    printf '已设置自动备份周期: 每隔 %s\n' "$(human "$sec")"
    ;;
  check)
    en=$(get_val BACKUP_ENABLED); en=${en:-1}
    [ "$en" = "1" ] || exit 0
    sec=$(get_val BACKUP_INTERVAL_SEC); [ -n "$sec" ] || sec=86400
    nd=$(get_val BACKUP_NEXTDAY0); nd=${nd:-0}
    last=0; [ -f "$LAST" ] && last=$(cat "$LAST" 2>/dev/null || echo 0)
    now=$(date +%s)
    if [ "$last" -le 0 ] 2>/dev/null; then
      # 从未备份：立即执行一次作为基准
      base=$now
    elif [ "$nd" = "1" ]; then
      # 基准对齐到上次备份日期的次日 00:00
      base=$(date -d "@$last" '+%Y-%m-%d' 2>/dev/null)
      base=$(date -d "$base +1 day" +%s 2>/dev/null)
    else
      base=$last
    fi
    next=$((base+sec))
    if [ "$now" -ge "$next" ]; then
      echo "[$(date '+%Y-%m-%d %H:%M:%S')] 自动备份到期（周期 $(human "$sec")），开始执行" >> "$LOG"
      bash /wechat/lib/backup.sh >> "$LOG" 2>&1 && date +%s > "$LAST"
    fi
    ;;
  *) echo "用法: $0 show | set <秒数|1d|3d|7d|30d> [nextday0] | enable | disable | check"; exit 2 ;;
esac
