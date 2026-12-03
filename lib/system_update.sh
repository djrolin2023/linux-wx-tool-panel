#!/bin/bash
# ============================================
# 系统更新助手：plan（更新前检查）/ apply（执行更新）
# 输出中文摘要，供 ClawBot 原样转述给用户。
# 用法: /bin/bash /wechat/lib/system_update.sh plan|apply
# ============================================
set -uo pipefail

LOG_DIR="/wechat/logs"
MODE="${1:-plan}"
TS="$(date +%Y%m%d-%H%M%S)"

pkg_list_from() {
    grep '^Inst ' "$1" 2>/dev/null | awk '{print $2}' | sort -u
}

size_line_from() {
    grep -E 'Need to get|After this operation|INSTALL|Upgraded' "$1" 2>/dev/null | tail -4 | tr '\n' ' ' \
        | sed 's/  */ /g' \
        | sed -E \
          -e 's/Need to get ([0-9.]+ [A-Za-z]+) of archives\./需下载 \1 安装包。/g' \
          -e 's/After this operation, ([0-9.]+ [A-Za-z]+) of additional disk space will be used\./磁盘额外占用约 \1。/g' \
          -e 's/([0-9]+) upgraded, ([0-9]+) newly installed/升级 \1 个、新装 \2 个/g' \
          -e 's/Upgraded ([0-9]+) packages/升级 \1 个软件包/g'
}

human_duration() {
    local s="$1" m=$(( $1 / 60 )) r=$(( $1 % 60 ))
    if [ "$m" -gt 0 ]; then echo "${m} 分 ${r} 秒"; else echo "${r} 秒"; fi
}

if [ "$MODE" = "plan" ]; then
    echo "【更新前检查】正在刷新软件源..." 
    timeout 180 apt-get update -qq >/dev/null 2>>"$LOG_DIR/apt-update.log"
    update_rc=$?
    if [ "$update_rc" -ne 0 ] && [ "$update_rc" -ne 124 ]; then
        echo "⚠️ 软件源刷新失败（错误码 $update_rc），以下清单可能不是最新。"
    fi

    sim="$LOG_DIR/apt-plan-$TS.txt"
    apt-get -s upgrade > "$sim" 2>&1
    pkgs="$(pkg_list_from "$sim")"
    count="$(printf '%s\n' "$pkgs" | grep -c . || true)"
    if [ "$count" -eq 0 ]; then
        echo "✅ 当前系统已是最新，没有可升级的软件包。"
        exit 0
    fi

    sizes="$(size_line_from "$sim")"
    # apt-get -s 不打印下载体积，再向 apt 要一次 --assume-no 的预估（不会真的安装）
    dryrun="$LOG_DIR/apt-dryrun-$TS.txt"
    timeout 120 apt-get upgrade --assume-no > "$dryrun" 2>&1
    sizes="$(size_line_from "$dryrun")"
    if printf '%s' "$sizes" | grep -qE '[0-9]+ MB'; then
        mb=$(printf '%s' "$sizes" | grep -oE '[0-9]+(\.[0-9]+)? MB' | head -1 | cut -d' ' -f1)
        if awk -v x="$mb" 'BEGIN{exit !(x>500)}'; then eta="约 10~20 分钟";
        elif awk -v x="$mb" 'BEGIN{exit !(x>100)}'; then eta="约 5~10 分钟";
        else eta="约 2~5 分钟"; fi
    else
        eta="约 2~10 分钟（视网速而定）"
    fi

    echo "可升级软件包：${count} 个"
    echo "下载与磁盘变化：${sizes:-未获取到预估大小}"
    echo "预计耗时：${eta}（仅供参考）"
    keys="$(printf '%s\n' "$pkgs" | grep -E '^(nginx|openssl|linux-image|python3|libc6|libssl3|libcurl)' | awk 'NR>1{printf "、"} {printf "%s",$0} END{print ""}')"
    if [ -n "$keys" ]; then echo "其中涉及关键组件：$keys"; fi
    echo "软件清单（前 20 个）："
    printf '%s\n' "$pkgs" | head -20 | sed 's/^/  · /'
    if [ "$count" -gt 20 ]; then echo "  …… 其余 $((count-20)) 个略"; fi
    echo "完整清单：$sim"
    echo "⚠️ 尚未执行任何安装。请用户确认后再运行 apply。"
    exit 0
fi

if [ "$MODE" = "apply" ]; then
    start="$(date +%s)"
    log="$LOG_DIR/apt-upgrade-$TS.log"
    echo "【系统更新】开始执行，日志：$log"
    DEBIAN_FRONTEND=noninteractive apt-get upgrade -y > "$log" 2>&1
    rc=$?
    dur="$(human_duration $(( $(date +%s) - start )))"
    if [ "$rc" -ne 0 ]; then
        echo "❌ 更新失败（退出码 $rc），耗时 $dur。请查看日志尾部："
        tail -15 "$log"
        exit "$rc"
    fi
    pkgs="$(pkg_list_from "$log")"
    count="$(printf '%s\n' "$pkgs" | grep -c . || true)"
    sizes="$(size_line_from "$log")"
    echo "✅ 更新完成"
    echo "本次升级软件包：${count} 个"
    echo "下载与磁盘变化：${sizes:-未获取到预估大小}"
    echo "总耗时：${dur}"
    keys="$(printf '%s\n' "$pkgs" | grep -E '^(nginx|openssl|linux-image|python3|libc6|libssl3|libcurl)' | awk 'NR>1{printf "、"} {printf "%s",$0} END{print ""}')"
    if [ -n "$keys" ]; then echo "其中涉及关键组件：$keys"; fi
    echo "升级清单（前 20 个）："
    printf '%s\n' "$pkgs" | head -20 | sed 's/^/  · /'
    if [ "$count" -gt 20 ]; then echo "  …… 其余 $((count-20)) 个略"; fi
    echo "完整日志：$log"
    exit 0
fi

echo "用法: /bin/bash $0 plan|apply"
exit 2
