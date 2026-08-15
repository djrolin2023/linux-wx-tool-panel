#!/bin/bash
set -e
# ============================================================
# linux微信 ISO 构建脚本
# 启动后 VNC/WeChat/noVNC/管理面板 全部自动运行
# 作者：乾明 | QQ：139606886 | 乾明工作室 | https://wanglin.gd.cn
# ============================================================

ISO_OUTPUT="/wechat/wechat-system.iso"
BUILD_DIR="/tmp/iso-build"
SQUASHFS_FILE="${BUILD_DIR}/live/filesystem.squashfs"
KERNEL_VER=$(uname -r)

# 加载当前环境配置，构建时服务端口以 env.sh 为准
[ -f /wechat/config/env.sh ] && source /wechat/config/env.sh 2>/dev/null || true

echo ""
echo "========================================"
echo "  linux微信 ISO 构建"
echo "  作者：乾明 | QQ：139606886 | 乾明工作室"
echo "  https://wanglin.gd.cn"
echo "  内核: ${KERNEL_VER}"
echo "========================================"
echo ""

# ============================================================
# Step 1: 开箱即用 — 配置开机自启动
# ============================================================
echo "[1/5] 配置开箱即用..."

# 1.1 创建密码所需目录（密码由首次启动向导引导用户设置）
echo "  → 创建密码目录..."
mkdir -p /wechat/vnc/.vnc /root/.vnc /wechat/config /wechat/logs

# 1.2 创建首次启动安全配置向导脚本
echo "  → 创建首次启动配置向导..."
cat > /usr/local/bin/wechat-firstboot << 'FIRSTBOOT'
#!/bin/bash
# ============================================================
# 微信系统 - 首次启动安全配置向导
# 作者：乾明 | QQ：139606886
# 乾明工作室 | https://wanglin.gd.cn
# 在 VNC 启动前，引导用户设置 root/VNC/管理面板密码
# ============================================================
set -e

MARKER="/wechat/config/.firstboot-done"
PASSWD_VNC="/root/.vnc/passwd"
PASSWD_PANEL="/wechat/config/.panel_passwd"
LOG="/wechat/logs/firstboot.log"

# 如果已配置过，跳过
if [ -f "$MARKER" ] && [ -f "$PASSWD_VNC" ]; then
    exit 0
fi

# 只在物理控制台运行，SSH 登录则跳过
TTY_NAME=$(tty 2>/dev/null || echo "")
if [ -z "$TTY_NAME" ] || ! echo "$TTY_NAME" | grep -qE '^/dev/tty'; then
    echo "[$(date)] 非控制台环境，跳过交互配置" | tee -a "$LOG"
    exit 0
fi

# 检查 whiptail 是否可用
if ! command -v whiptail &>/dev/null; then
    echo "[$(date)] whiptail 未安装，无法运行配置向导" | tee -a "$LOG"
    exit 0
fi

mkdir -p /wechat/config /wechat/logs /root/.vnc /wechat/vnc/.vnc
exec >> "$LOG" 2>&1
echo "[$(date)] ========== 首次启动配置向导开始 =========="

# 欢迎界面
whiptail --title "Linux 微信运维管理面板 — 乾明工作室" \
    --msgbox "欢迎使用乾明Linux微信运维管理面板！\n\n检测到这是首次启动，接下来将引导您设置系统安全密码。\n\n作者：乾明 | 乾明工作室\n域名：https://wanglin.gd.cn" \
    12 55

# 设置 root 密码
while true; do
    P1=$(whiptail --title "① 设置系统 root 密码" \
        --passwordbox "请输入 root 管理员密码\n（至少 6 位，留空则跳过此步骤）" \
        12 55 3>&1 1>&2 2>&3)
    RC=$?
    if [ $RC -ne 0 ] || [ -z "$P1" ]; then
        whiptail --title "提示" --msgbox "root 密码未修改，将保持当前状态。" 8 50
        break
    fi
    if [ ${#P1} -lt 6 ]; then
        whiptail --title "错误" --msgbox "密码长度不能少于 6 位，请重试。" 8 50
        continue
    fi
    P2=$(whiptail --title "① 设置系统 root 密码" \
        --passwordbox "请再次输入 root 密码以确认：" \
        10 55 3>&1 1>&2 2>&3)
    if [ "$P1" = "$P2" ]; then
        echo "root:$P1" | chpasswd
        whiptail --title "完成" --msgbox "✓ root 密码已成功设置。" 8 50
        break
    else
        whiptail --title "错误" --msgbox "两次输入的密码不一致，请重试。" 8 50
    fi
done

# 设置 VNC 密码
while true; do
    P1=$(whiptail --title "② 设置 VNC 远程桌面密码" \
        --passwordbox "请输入 VNC 远程桌面连接密码\n（6-8 位，留空则跳过）" \
        12 55 3>&1 1>&2 2>&3)
    RC=$?
    if [ $RC -ne 0 ] || [ -z "$P1" ]; then
        whiptail --title "提示" --msgbox "VNC 密码未设置，请稍后通过管理面板设置。" 8 55
        break
    fi
    if [ ${#P1} -lt 6 ]; then
        whiptail --title "错误" --msgbox "VNC 密码长度不能少于 6 位，请重试。" 8 50
        continue
    fi
    if [ ${#P1} -gt 8 ]; then
        P1="${P1:0:8}"
    fi
    P2=$(whiptail --title "② 设置 VNC 远程桌面密码" \
        --passwordbox "请再次输入 VNC 密码以确认：" \
        10 55 3>&1 1>&2 2>&3)
    if [ "$P1" = "$P2" ]; then
        printf "%s\n%s\n" "$P1" "$P1" | tightvncpasswd /root/.vnc/passwd >/dev/null 2>&1
        cp /root/.vnc/passwd /wechat/vnc/.vnc/passwd
        chmod 600 /root/.vnc/passwd /wechat/vnc/.vnc/passwd
        whiptail --title "完成" --msgbox "✓ VNC 密码已成功设置。" 8 50
        break
    else
        whiptail --title "错误" --msgbox "两次输入的密码不一致，请重试。" 8 50
    fi
done

# 设置管理面板密码
while true; do
    P1=$(whiptail --title "③ 设置 Web 管理面板密码" \
        --passwordbox "请输入 Web 管理面板登录密码\n（至少 6 位，留空则跳过）" \
        12 55 3>&1 1>&2 2>&3)
    RC=$?
    if [ $RC -ne 0 ] || [ -z "$P1" ]; then
        whiptail --title "提示" --msgbox "管理面板密码未设置，将保持默认值。" 8 55
        break
    fi
    if [ ${#P1} -lt 6 ]; then
        whiptail --title "错误" --msgbox "密码长度不能少于 6 位，请重试。" 8 50
        continue
    fi
    P2=$(whiptail --title "③ 设置 Web 管理面板密码" \
        --passwordbox "请再次输入管理面板密码以确认：" \
        10 55 3>&1 1>&2 2>&3)
    if [ "$P1" = "$P2" ]; then
        echo "$P1" > "$PASSWD_PANEL"
        chmod 600 "$PASSWD_PANEL"
        whiptail --title "完成" --msgbox "✓ 管理面板密码已成功设置。" 8 50
        break
    else
        whiptail --title "错误" --msgbox "两次输入的密码不一致，请重试。" 8 50
    fi
done

# 写标记文件
touch "$MARKER"

# 完成界面
whiptail --title "配置完成 — 乾明工作室" \
    --msgbox "初始安全配置已完成！\n\n系统即将启动以下服务：\n\n  • VNC 远程桌面 : 端口 ${VNC_PORT:-5901}\n  • noVNC Web   : http://(此机IP):${NOVNC_PORT:-6080}/vnc.html\n  • 管理面板    : http://(此机IP):${API_PORT:-8090}\n\n作者：乾明 | 乾明工作室\n Web : https://wanglin.gd.cn" \
    15 60

echo "[$(date)] ========== 首次启动配置向导完成 =========="
exit 0
FIRSTBOOT
chmod +x /usr/local/bin/wechat-firstboot

# 1.3 创建首次启动 systemd 服务（在 VNC 之前运行）
cat > /etc/systemd/system/wechat-firstboot.service << 'FBSVC'
[Unit]
Description=微信系统 首次启动安全配置向导
Documentation=https://wanglin.gd.cn
Before=wechat-vnc.service
After=multi-user.target
ConditionPathExists=!/wechat/config/.firstboot-done

[Service]
Type=oneshot
ExecStart=/usr/local/bin/wechat-firstboot
StandardInput=tty
StandardOutput=tty
StandardError=tty
TTYPath=/dev/tty1
TTYReset=yes
RemainAfterExit=yes
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
FBSVC

# 1.4 创建统一启动脚本 (VNC → XFCE → WeChat → noVNC)
echo "  → 创建启动脚本..."

cat > /usr/local/bin/wechat-start << 'STARTSCRIPT'
#!/bin/bash
# 微信系统统一启动脚本
source /wechat/config/env.sh 2>/dev/null

VNC_PORT="${VNC_PORT:-5901}"
NOVNC_PORT="${NOVNC_PORT:-6080}"
DISPLAY_NUM=$((VNC_PORT - 5900))

export DISPLAY=:${DISPLAY_NUM}
export USER=root
export HOME=/root
export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/0/bus"

case "$1" in
  start)
    echo "[wechat-start] 启动 VNC 服务..."
    # 确保密码文件存在（首次启动向导被跳过时的回退）
    if [ ! -f /root/.vnc/passwd ]; then
        echo "[wechat-start] 警告: VNC 密码文件不存在，创建临时密码"
        echo "[wechat-start] 请运行 wechat-firstboot 或在管理面板重新设置"
        mkdir -p /root/.vnc /wechat/vnc/.vnc
        # 生成随机临时密码使 VNC 能够启动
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

    # 杀掉旧进程
    tightvncserver -kill :${DISPLAY_NUM} 2>/dev/null || true
    pkill -f "novnc_proxy" 2>/dev/null || true
    pkill -f websockify 2>/dev/null || true
    sleep 1

    # 启动 VNC
    tightvncserver :${DISPLAY_NUM} -geometry 1920x1080 -depth 24 -localhost no
    sleep 2

    # 启动 XFCE 桌面
    echo "[wechat-start] 启动 XFCE 桌面..."
    export DISPLAY=:${DISPLAY_NUM}
    if command -v startxfce4 &>/dev/null; then
        nohup startxfce4 >> /wechat/logs/wechat.log 2>&1 &
    elif command -v xfce4-session &>/dev/null; then
        nohup xfce4-session >> /wechat/logs/wechat.log 2>&1 &
    fi
    sleep 3

    # 启动搜狗输入法
    if command -v fcitx &>/dev/null; then
        nohup fcitx -d >> /wechat/logs/wechat.log 2>&1 &
    fi

    # 启动微信
    echo "[wechat-start] 启动微信..."
    if [ -x /wechat/program/wechat/wechat ]; then
        nohup /wechat/program/wechat/wechat >> /wechat/logs/wechat.log 2>&1 &
    fi
    sleep 2

    # 启动 noVNC (websockify)
    echo "[wechat-start] 启动 noVNC..."
    if command -v python3 &>/dev/null && python3 -c "import websockify" 2>/dev/null; then
        nohup python3 -m websockify --web /wechat/program/noVNC ${NOVNC_PORT} localhost:${VNC_PORT} >> /wechat/logs/novnc.log 2>&1 &
        echo "[wechat-start] noVNC 已启动: http://localhost:${NOVNC_PORT}/vnc.html"
    fi
    ;;

  stop)
    echo "[wechat-start] 停止所有服务..."
    pkill -f "/wechat/program/wechat/wechat" 2>/dev/null || true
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
STARTSCRIPT

chmod +x /usr/local/bin/wechat-start

# 1.5 更新 systemd VNC 服务（在 firstboot 之后运行）
echo "  → 更新 systemd 服务..."

cat > /etc/systemd/system/wechat-vnc.service << 'VNCSVC'
[Unit]
Description=WeChat VNC Service
After=network.target wechat-firstboot.service

[Service]
Type=forking
User=root
Environment=HOME=/root
ExecStartPre=/bin/sleep 3
ExecStart=/usr/local/bin/wechat-start start
ExecStop=/usr/local/bin/wechat-start stop
Restart=on-failure
RestartSec=15
StandardOutput=append:/wechat/logs/wechat.log
StandardError=append:/wechat/logs/wechat.log

[Install]
WantedBy=multi-user.target
VNCSVC

# 1.6 确保 noVNC 服务在 VNC 之后启动
cat > /etc/systemd/system/wechat-novnc.service << 'NOVNCSVC'
[Unit]
Description=WeChat noVNC Web Service
After=wechat-vnc.service
Requires=wechat-vnc.service

[Service]
Type=simple
User=root
ExecStart=/bin/bash -c 'source /wechat/config/env.sh 2>/dev/null; python3 -m websockify --web /wechat/program/noVNC ${NOVNC_PORT:-8060} localhost:${VNC_PORT:-5991}'
ExecStop=/bin/bash -c 'source /wechat/config/env.sh 2>/dev/null; pkill -f "websockify.*${NOVNC_PORT:-8060}"'
Restart=always
RestartSec=10
StandardOutput=append:/wechat/logs/novnc.log
StandardError=append:/wechat/logs/novnc.log

[Install]
WantedBy=multi-user.target
NOVNCSVC

# 1.7 重新加载 systemd 并启用所有服务
systemctl daemon-reload
systemctl enable wechat-firstboot wechat-vnc wechat-novnc wechat-api wechat-heart 2>/dev/null || true
# 创建标记文件防止构建机本身触发首次启动向导
touch /wechat/config/.firstboot-done 2>/dev/null || true

echo "  → 开机自启配置完成"

# ============================================================
# Step 2: 排除清单（不删除活系统文件，仅通过 squashfs -e 过滤）
# ============================================================
echo "[2/5] 配置 squashfs 排除清单..."
echo "  → 不删除活系统任何文件，以下内容仅从 ISO 过滤排除"
echo ""
echo "  排除类别:"
echo "    • IDE/开发工具痕迹  (codebuddy, trae, vscode, cursor 等)"
echo "    • 系统缓存           (/root/.cache, /var/cache/apt 等)"
echo "    • 系统日志           (journal, *.gz, *.1 等)"
echo "    • Shell/编辑器历史   (.bash_history, .viminfo 等)"
echo "    • 微信登录数据       (确保 ISO 启动后需扫码登录)"
echo "    • 临时文件           (/tmp, /var/tmp 等)"
echo "    • 桌面/X11 会话残留  (.Xauthority, .xsession-errors 等)"
echo "    • 敏感配置           (.gitconfig, .firstboot-done 等)"
echo ""

# 仅做不干扰活系统的轻微清理（如果 apt cache 很大可释放磁盘）
apt-get clean 2>/dev/null || true
journalctl --rotate 2>/dev/null || true
journalctl --vacuum-size=1M 2>/dev/null || true

echo "  → 排除清单配置完成"

# ============================================================
# Step 3: 创建构建目录 + squashfs
# ============================================================
echo "[3/5] 创建构建目录..."
rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}/live"

echo "[4/5] 生成 squashfs (xz压缩, 约需 2-5 分钟)..."

mksquashfs / "${SQUASHFS_FILE}" \
    -comp xz \
    -b 1048576 \
    -Xdict-size 100% \
    -noappend \
    -wildcards \
    -e "proc" "sys" "dev" "run" "tmp" \
    -e "mnt" "media" "lost+found" \
    -e "etc/mtab" \
    -e "*.pyc" "__pycache__" \
    \
    -e "wechat/wechat-system.iso" \
    -e "wechat/package/*.deb" \
    -e "wechat/logs/*" \
    -e "wechat/config/.firstboot-done" \
    -e "wechat/config/.panel_passwd" \
    -e "wechat/config/backups/*" \
    -e "wechat/.codebuddy*" \
    \
    -e "root/.codebuddy*" \
    -e "root/.trae-cn*" \
    -e "root/.ai_completion" \
    -e "root/.vscode*" \
    -e "root/.cursor*" \
    -e "root/.github-copilot" \
    -e "root/.gitconfig" \
    \
    -e "root/.cache/*" \
    -e "var/cache/apt/archives/*.deb" \
    -e "var/cache/apt/*.bin" \
    -e "var/cache/fontconfig/*" \
    \
    -e "var/log/journal" \
    -e "var/log/*.gz" \
    -e "var/log/*.1" \
    -e "var/log/*.old" \
    -e "var/log/apt/*.log" \
    -e "var/log/apt/*.gz" \
    \
    -e "root/.bash_history" \
    -e "root/.wget-hsts" \
    -e "root/.viminfo" \
    -e "root/.lesshst" \
    -e "root/.mysql_history" \
    -e "root/.python_history" \
    -e "root/.node_repl_history" \
    \
    -e "root/.ICEauthority" \
    -e "root/.Xauthority" \
    -e "root/.xsession-errors*" \
    -e "root/.thumbnails" \
    \
    -e "root/Documents/WeChat*" \
    -e "root/Documents/Tencent*" \
    -e "root/xwechat_files" \
    -e "root/.xwechat" \
    -e "root/.local/share/WeChat*" \
    -e "root/.local/share/wechat*" \
    -e "root/.local/share/Weixin*" \
    -e "root/.local/share/com.tencent*" \
    -e "root/.config/WeChat*" \
    -e "root/.config/wechat*" \
    -e "root/.config/com.tencent*" \
    -e "root/.cache/WeChat*" \
    -e "root/.cache/wechat*" \
    \
    -e "root/install-wechat.sh" \
    -e "root/.sys1og.conf" \
    -e "tmp/*" \
    -e "var/tmp/*"

echo "  squashfs 大小: $(du -sh ${SQUASHFS_FILE} | cut -f1)"

# ============================================================
# Step 5: 配置 GRUB2 中文引导 + 生成 ISO
# ============================================================
echo "[5/5] 配置 GRUB2 中文引导并生成 ISO..."

# 复制内核和 initrd
cp /boot/vmlinuz-${KERNEL_VER} "${BUILD_DIR}/live/vmlinuz"
cp /boot/initrd.img-${KERNEL_VER} "${BUILD_DIR}/live/initrd.img"

# 创建 GRUB 目录结构
mkdir -p "${BUILD_DIR}/boot/grub/fonts"
mkdir -p "${BUILD_DIR}/boot/grub/i386-pc"

# 生成 GRUB 中文字体（pf2 格式）
echo "  -> 生成中文字体..."
grub-mkfont -o "${BUILD_DIR}/boot/grub/fonts/unicode.pf2" \
    -s 18 \
    /usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf 2>/dev/null && \
    echo "    中文字体已生成" || echo "    警告: 字体生成失败，将使用英文菜单"

# 创建 GRUB 配置（中文菜单）
cat > "${BUILD_DIR}/boot/grub/grub.cfg" << 'GRUBCFG'
set timeout=10
set default=0
set gfxmode=1024x768

insmod gfxterm
insmod png
insmod gettext
loadfont /boot/grub/fonts/unicode.pf2
terminal_output gfxterm

# 颜色主题
set menu_color_normal=white/black
set menu_color_highlight=black/light-gray

menuentry "启动 Linux微信" {
    linux /live/vmlinuz boot=live quiet hostname=wechat console=tty0 locale=zh_CN.UTF-8
    initrd /live/initrd.img
}

menuentry "启动 Linux微信 (调试模式)" {
    linux /live/vmlinuz boot=live hostname=wechat console=tty0 3 locale=zh_CN.UTF-8
    initrd /live/initrd.img
}

menuentry "启动 Linux微信 (安全视频模式)" {
    linux /live/vmlinuz boot=live quiet hostname=wechat console=tty0 nomodeset locale=zh_CN.UTF-8
    initrd /live/initrd.img
}
GRUBCFG

# 构建 GRUB core.img（内嵌 ISO 引导所需模块）
echo "  -> 构建 GRUB core.img..."
grub-mkimage \
    -O i386-pc \
    -o "${BUILD_DIR}/boot/grub/core.img" \
    -p /boot/grub \
    biosdisk iso9660 part_msdos part_gpt \
    search ext2 fat configfile normal linux \
    gfxterm png gettext font terminal \
    2>/dev/null || echo "    警告: core.img 构建失败"

# 组合 boot.img + core.img 作为 BIOS 启动镜像
cat /usr/lib/grub/i386-pc/boot.img \
    "${BUILD_DIR}/boot/grub/core.img" \
    > "${BUILD_DIR}/boot/grub/eltorito.img"

# 生成 ISO
echo "  -> 构建 ISO..."
xorriso -as mkisofs \
    -iso-level 3 \
    -full-iso9660-filenames \
    -volid "WECHAT_SYSTEM" \
    -appid "WeChat_System_Debian12" \
    -output "${ISO_OUTPUT}" \
    -isohybrid-mbr /usr/lib/grub/i386-pc/boot_hybrid.img \
    -eltorito-boot boot/grub/eltorito.img \
    -eltorito-catalog boot/grub/boot.cat \
    -no-emul-boot \
    -boot-load-size 4 \
    -boot-info-table \
    -isohybrid-gpt-basdat \
    "${BUILD_DIR}"

rm -rf "${BUILD_DIR}"

echo ""
echo "========================================"
echo "  ISO 构建完成!"
echo "  文件: ${ISO_OUTPUT}"
echo "  大小: $(du -sh ${ISO_OUTPUT} | cut -f1)"
echo "========================================"
echo ""
echo "  开箱即用 — 启动后自动运行:"
echo "    VNC 桌面:    wechat（含微信+搜狗输入法+桌面）"
echo "    noVNC Web:   http://服务器IP:${NOVNC_PORT:-6080}/vnc.html"
echo "    管理面板:    http://服务器IP:${API_PORT:-8090}"
echo "    DDNS面板:    http://服务器IP:${DDNS_PORT:-9876}（如启用）"
echo ""
echo "  首次启动：将在控制台引导设置 root/VNC/管理面板 密码"
echo ""
echo "  系统基础信息:"
echo "    基于: Debian 12 (bookworm) x86_64"
echo "    微信: WeChat 4.1.1.7 | 桌面: XFCE 4.18"
echo "    VNC: TightVNC 1.3 | noVNC WebSocket"
echo "    输入法: Fcitx + 搜狗拼音"
echo "    输入wx或wechat即可打开控制面板"
echo ""
echo "  运行环境要求:"
echo "    最低: CPU 2核 | 内存 2GB | 磁盘 10GB"
echo "    推荐: CPU 4核 | 内存 4GB+ | 磁盘 20GB+"
echo ""
echo "  作者：乾明 | QQ：139606886 | 乾明工作室 | https://wanglin.gd.cn"
echo "========================================"
