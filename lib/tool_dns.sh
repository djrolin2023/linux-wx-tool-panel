#!/bin/bash
# DNS 工具：show | set <主DNS> [备DNS] | reset | test
# 修改前自动备份 /etc/resolv.conf 到 /wechat/backup/network/
set -uo pipefail
RESOLV="/etc/resolv.conf"
BKDIR="/wechat/backup/network"
MODE="${1:-show}"
valid_ip() { [[ "$1" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1; local IFS=.; read -r a b c d <<<"$1"; for v in "$a" "$b" "$c" "$d"; do [ "$v" -le 255 ] || return 1; done; }

case "$MODE" in
  show)
    echo "=== 当前 DNS ==="
    cat "$RESOLV" 2>/dev/null || echo "无法读取 $RESOLV"
    echo "=== 解析测试 ==="
    getent hosts wx.wl.gd.cn >/dev/null 2>&1 && echo "域名解析: 正常" || echo "域名解析: 失败"
    ;;
  set)
    dns1="${2:-}"
    dns2="${3:-}"
    valid_ip "$dns1" || { echo "错误: 主 DNS 不是合法 IPv4 地址"; exit 2; }
    if [ -n "$dns2" ]; then valid_ip "$dns2" || { echo "错误: 备 DNS 不是合法 IPv4 地址"; exit 2; }; fi
    mkdir -p "$BKDIR"
    cp -a "$RESOLV" "$BKDIR/resolv.conf.$(date +%Y%m%d-%H%M%S)" 2>/dev/null
    printf 'nameserver %s\n' "$dns1" > "$RESOLV"
    [ -n "$dns2" ] && printf 'nameserver %s\n' "$dns2" >> "$RESOLV"
    echo "已设置 DNS: $dns1${dns2:+ / $dns2}"
    echo "注意：若网卡使用 DHCP，续租后可能覆盖此文件；面板会保留修改前备份。"
    getent hosts wx.wl.gd.cn >/dev/null 2>&1 && echo "解析测试: 正常" || echo "解析测试: 失败（请检查 DNS 可达性）"
    ;;
  reset)
    latest=$(ls -1t "$BKDIR"/resolv.conf.* 2>/dev/null | head -1)
    if [ -z "$latest" ]; then printf 'nameserver 192.168.1.1\n' > "$RESOLV"; echo "无历史备份，已恢复默认 192.168.1.1";
    else cp -a "$latest" "$RESOLV"; echo "已恢复备份: $latest"; fi
    cat "$RESOLV"
    ;;
  test)
    getent hosts wx.wl.gd.cn >/dev/null 2>&1 && echo "域名解析: 正常" || echo "域名解析: 失败"
    curl -s -o /dev/null -w "外网连通: HTTP %{http_code}\n" --max-time 8 https://www.baidu.com || echo "外网连通: 失败"
    ;;
  *)
    echo "用法: $0 show|set <主DNS> [备DNS]|reset|test"
    exit 2
    ;;
esac
