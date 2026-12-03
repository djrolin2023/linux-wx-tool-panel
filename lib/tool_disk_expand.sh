#!/bin/bash
# 磁盘扩容工具：scan | init <整盘> <令牌> | plan <设备> <挂载点> | apply <设备> <挂载点> <确认令牌>
# 新硬盘建议挂载点：
#   /wechat/www/memotrace/data  —— 专用于留痕导出/媒体（推荐，当前占 47G+）
#   /wechat                     —— 整个项目扩容（需先迁移数据，风险高）
# init 对全新整盘创建单一 GPT 分区，令牌为 INIT:<设备名>。
# apply 会格式化无文件系统的分区并写入 /etc/fstab，令牌为 EXPAND:<设备名>。
set -uo pipefail
LOG="/wechat/logs/disk-expand.log"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }
valid_dev() { [[ "$1" =~ ^/dev/(sd[a-z][0-9]*|nvme[0-9]+n[0-9]+p[0-9]+|vd[a-z][0-9]*|mmcblk[0-9]+p?[0-9]*)$ ]] && [ -b "$1" ]; }
valid_disk() { [[ "$1" =~ ^/dev/(sd[a-z]|nvme[0-9]+n[0-9]+|vd[a-z]|mmcblk[0-9]+)$ ]] && [ -b "$1" ]; }

scan() {
    echo "=== 块设备 ==="
    lsblk -o NAME,SIZE,FSTYPE,UUID,MOUNTPOINT 2>/dev/null
    echo "=== 未挂载磁盘/分区（可考虑扩容） ==="
    lsblk -rn -o NAME,SIZE,FSTYPE,MOUNTPOINT,TYPE 2>/dev/null | awk '$4=="" && $5=="part" {print "  /dev/"$1"  "$2"  文件系统:"($3?$3:"无")}'
    echo "=== 当前空间 ==="
    df -h / /wechat 2>/dev/null
    echo "=== 推荐挂载点 ==="
    echo "  · /wechat/www/memotrace/data —— 留痕聊天导出/媒体（当前最大头）"
    echo "  · /wechat                     —— 整个项目（需先迁移数据）"
    echo "=== 设备列表 ==="
    lsblk -P -o NAME,SIZE,FSTYPE,MOUNTPOINT,TYPE 2>/dev/null
}

# 对一块全新整盘创建单一 GPT 分区（插入新盘后使用）
init() {
    dev="${2:-}"; token="${3:-}"
    valid_disk "$dev" || { echo "错误: 整盘设备不合法或不存在: $dev"; exit 2; }
    if mount | grep -qE "^${dev}([0-9]+|p[0-9]+)? on "; then echo "错误: $dev 或其分区已被挂载，拒绝初始化"; exit 2; fi
    npart=$(lsblk -rn -o NAME "$dev" 2>/dev/null | tail -n +2 | grep -c .)
    if [ "${npart:-0}" -gt 0 ]; then
        echo "错误: $dev 已有 $npart 个分区，为避免破坏数据拒绝初始化。请直接选择已有分区挂载。"
        exit 3
    fi
    expect="INIT:$(basename "$dev")"
    [ "$token" = "$expect" ] || { echo "错误: 确认令牌不匹配。需要: $expect"; exit 2; }
    log "初始化整盘 $dev（创建 GPT 单分区）"
    parted -s "$dev" mklabel gpt mkpart primary ext4 1MiB 100% >>"$LOG" 2>&1 || { echo "分区创建失败，详见 $LOG"; exit 1; }
    partprobe "$dev" >>"$LOG" 2>&1 || true
    sleep 1
    case "$dev" in
      *nvme*|*mmcblk*) part="${dev}p1" ;;
      *) part="${dev}1" ;;
    esac
    [ -b "$part" ] || { echo "未检测到新分区 $part，请手动检查 lsblk"; exit 1; }
    echo "✅ 已在 $dev 创建分区 $part ($(lsblk -no SIZE "$part" 2>/dev/null | head -1))"
    echo "下一步：在下拉框选择 $part，填挂载点 →「生成扩容方案」→「执行扩容」。"
    log "分区创建完成: $part"
}

case "${1:-scan}" in
  scan) scan ;;
  init) init "$@" ;;
  plan)
    dev="${2:-}"; mnt="${3:-}"
    valid_dev "$dev" || { echo "错误: 设备不合法或不存在: $dev"; exit 2; }
    if mount | grep -qE "^${dev} on "; then echo "错误: $dev 已挂载，不能用于扩容"; exit 2; fi
    case "$mnt" in /wechat*) ;; *) echo "错误: 挂载点必须在 /wechat 下（如 /wechat/www/memotrace/data）"; exit 2 ;; esac
    if [ -d "$mnt" ] && [ -n "$(ls -A "$mnt" 2>/dev/null)" ]; then
        echo "⚠️ 挂载点 $mnt 非空！直接挂载会遮蔽已有数据，必须先迁移："
        echo "   mkdir -p /mnt/newhdisk && mount $dev /mnt/newhdisk"
        echo "   rsync -a $mnt/ /mnt/newhdisk/ && umount /mnt/newhdisk"
        exit 3
    fi
    fs=$(lsblk -no FSTYPE "$dev" 2>/dev/null | head -1)
    echo "=== 扩容计划（仅规划，未执行） ==="
    echo "设备: $dev  ($(lsblk -no SIZE "$dev" 2>/dev/null | head -1))"
    echo "挂载点: $mnt"
    if [ -z "$fs" ]; then
        echo "步骤1: mkfs.ext4 -F $dev        # 新盘无文件系统，将格式化"
    else
        echo "步骤1: 检测到已有文件系统 $fs，跳过格式化"
    fi
    echo "步骤2: mkdir -p $mnt"
    echo "步骤3: mount $dev $mnt"
    echo "步骤4: 写入 /etc/fstab（UUID 自动获取）+ mount -a 验证"
    echo "确认执行请输入令牌: EXPAND:$(basename "$dev")"
    ;;
  apply)
    dev="${2:-}"; mnt="${3:-}"; token="${4:-}"
    valid_dev "$dev" || { echo "错误: 设备不合法或不存在: $dev"; exit 2; }
    if mount | grep -qE "^${dev} on "; then echo "错误: $dev 已挂载"; exit 2; fi
    case "$mnt" in /wechat*) ;; *) echo "错误: 挂载点必须在 /wechat 下"; exit 2 ;; esac
    expect="EXPAND:$(basename "$dev")"
    [ "$token" = "$expect" ] || { echo "错误: 确认令牌不匹配。需要: $expect"; exit 2; }
    if [ -d "$mnt" ] && [ -n "$(ls -A "$mnt" 2>/dev/null)" ]; then
        echo "错误: 挂载点 $mnt 非空，请先备份/迁移数据，拒绝直接挂载"; exit 3
    fi
    fs=$(lsblk -no FSTYPE "$dev" 2>/dev/null | head -1)
    if [ -z "$fs" ]; then
        log "格式化 $dev 为 ext4"
        mkfs.ext4 -F "$dev" >>"$LOG" 2>&1 || { echo "格式化失败，详见 $LOG"; exit 1; }
    fi
    uuid=$(blkid -s UUID -o value "$dev" 2>/dev/null)
    [ -n "$uuid" ] || { echo "无法获取 UUID"; exit 1; }
    mkdir -p "$mnt"
    mount "$dev" "$mnt" || { echo "挂载失败"; exit 1; }
    if ! grep -q "UUID=$uuid" /etc/fstab 2>/dev/null; then
        cp -a /etc/fstab "/etc/fstab.bak.$(date +%Y%m%d-%H%M%S)"
        printf 'UUID=%s  %s  ext4  defaults,noatime  0  2\n' "$uuid" "$mnt" >> /etc/fstab
    fi
    mount -a >>"$LOG" 2>&1
    echo "✅ 扩容完成: $dev -> $mnt"
    df -h "$mnt"
    log "扩容完成: $dev -> $mnt (UUID=$uuid)"
    ;;
  *) echo "用法: $0 scan | init <整盘> <令牌> | plan <设备> <挂载点> | apply <设备> <挂载点> <令牌>"; exit 2 ;;
esac
