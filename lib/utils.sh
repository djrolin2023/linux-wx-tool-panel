#!/bin/bash
# ============================================
# 工具函数模块 - 乾明Linux微信运维管理面板
# 作者：乾明工作室 
# ============================================

source "${WECHAT_ROOT}/lib/constants.sh"
source "${WECHAT_ROOT}/lib/detect_os.sh"

# ============================================
# 日志记录函数
# ============================================
log_info() {
    echo -e "[$(date '+%Y-%m-%d %H:%M:%S')] ${GREEN}[INFO]${NC} $*" | tee -a "$WECHAT_LOG"
}

log_warn() {
    echo -e "[$(date '+%Y-%m-%d %H:%M:%S')] ${YELLOW}[WARN]${NC} $*" | tee -a "$WECHAT_LOG"
}

log_error() {
    echo -e "[$(date '+%Y-%m-%d %H:%M:%S')] ${RED}[ERROR]${NC} $*" | tee -a "$WECHAT_LOG"
}

# ============================================
# 加载配置
# ============================================
load_config() {
    if [ -f "$ENV_FILE" ]; then
        source "$ENV_FILE"
    fi
}

# 保存配置
save_env() {
    local key="$1"
    local value="$2"
    if [ -f "$ENV_FILE" ]; then
        sed -i "/^${key}=/d" "$ENV_FILE"
    fi
    echo "${key}=\"${value}\"" >> "$ENV_FILE"
}

get_env() {
    local key="$1"
    if [ -f "$ENV_FILE" ]; then
        source "$ENV_FILE"
        echo "${!key:-}"
    fi
}

# ============================================
# 安装依赖
# ============================================
install_deps() {
    log_info "开始安装系统依赖..."
    
    local pkg_manager=$(detect_pkg_manager)
    local deps_common=(curl wget vim unzip git xvfb x11vnc websockify python3 python3-pip caddy dbus-x11)
    local deps_extra=()
    
    case "$pkg_manager" in
        apt)
            apt-get update -y >> "$INSTALL_LOG" 2>&1
            # 安装tightvnc或tigervnc
            if apt-cache show tightvncserver &>/dev/null; then
                deps_extra=(tightvncserver)
            elif apt-cache show tigervnc-standalone-server &>/dev/null; then
                deps_extra=(tigervnc-standalone-server tigervnc-common)
            fi
            # 安装轻量桌面
            deps_extra+=(xfce4 xfce4-goodies firefox)
            apt-get install -y "${deps_common[@]}" "${deps_extra[@]}" >> "$INSTALL_LOG" 2>&1
            ;;
        yum|dnf)
            $pkg_manager install -y epel-release >> "$INSTALL_LOG" 2>&1
            if $pkg_manager list tigervnc-server &>/dev/null; then
                deps_extra=(tigervnc-server)
            fi
            deps_extra+=(firefox)
            $pkg_manager install -y "${deps_common[@]}" "${deps_extra[@]}" >> "$INSTALL_LOG" 2>&1
            ;;
        zypper)
            zypper --non-interactive install -y "${deps_common[@]}" xfce4 tightvnc >> "$INSTALL_LOG" 2>&1
            ;;
        pacman)
            pacman -S --noconfirm "${deps_common[@]}" xfce4 tigervnc >> "$INSTALL_LOG" 2>&1
            ;;
        *)
            log_error "不支持的包管理器: $pkg_manager"
            return 1
            ;;
    esac
    
    log_info "系统依赖安装完成"
}

# ============================================
# 安装微信
# ============================================
install_wechat() {
    log_info "开始安装微信..."
    
    local deb_file="$PACKAGE_DIR/WeChatLinux_x86_64.deb"
    
    if [ ! -f "$deb_file" ]; then
        log_info "下载微信安装包..."
        wget -O "$deb_file" "$WECHAT_URL" >> "$INSTALL_LOG" 2>&1
        if [ $? -ne 0 ]; then
            log_error "下载微信安装包失败"
            return 1
        fi
    fi

    local pkg_manager=$(detect_pkg_manager)
    case "$pkg_manager" in
        apt)
            dpkg -i "$deb_file" >> "$INSTALL_LOG" 2>&1
            apt-get install -f -y >> "$INSTALL_LOG" 2>&1
            ;;
        yum|dnf)
            # 非 Debian 系统：解压到临时目录再摊平，
            # 避免 deb 内部 ./opt/wechat 直接落进目标目录产生
            # /wechat/program/wechat/opt/wechat/wechat 的嵌套路径。
            log_warn "非Debian系统，尝试解压安装..."
            local _tmp_extract
            _tmp_extract="$(mktemp -d)"
            dpkg-deb -x "$deb_file" "$_tmp_extract" >> "$INSTALL_LOG" 2>&1
            if [ -d "$_tmp_extract/opt/wechat" ]; then
                mkdir -p /wechat/program/wechat
                cp -a "$_tmp_extract/opt/wechat/." /wechat/program/wechat/
            fi
            rm -rf "$_tmp_extract"
            ln -sf /wechat/program/wechat/wechat /usr/local/bin/wechat-app 2>/dev/null
            ;;
        *)
            log_error "不支持的包管理器"
            return 1
            ;;
    esac
    
    log_info "微信安装完成"
}

# ============================================
# 初始化目录
# ============================================
init_dirs() {
    local dirs=(
        "$WECHAT_ROOT"
        "$CONFIG_DIR"
        "$FILES_DIR"
        "$BACKUP_DIR"
        "$DOWNLOADS_DIR"
        "$VNC_DIR"
        "$NOVNC_DIR"
        "$LOG_DIR"
        "$PACKAGE_DIR"
        "$SSL_DIR"
        "$DDNS_DIR"
        "$SHURUFA_DIR"
        "$LIB_DIR"
    )
    
    for dir in "${dirs[@]}"; do
        mkdir -p "$dir"
    done
    
    touch "$WECHAT_LOG" "$HEARTBEAT_LOG" "$NOVNC_LOG" 2>/dev/null
    chmod -R 755 "$WECHAT_ROOT" 2>/dev/null
    log_info "目录初始化完成"
}

# ============================================
# VNC 密码设置（交互式）
# ============================================
set_vnc_password() {
    local password=""
    local password2=""
    
    echo -e "${CYAN}========================================${NC}"
    echo -e "${YELLOW}        设置 VNC 密码（固定 8 位）${NC}"
    echo -e "${CYAN}========================================${NC}"
    
    while true; do
        read -s -p "请输入VNC密码: " password
        echo ""
        read -s -p "请再次输入VNC密码: " password2
        echo ""
        
        if [ "$password" != "$password2" ]; then
            echo -e "${RED}两次密码不一致，请重新输入${NC}"
            continue
        fi
        
        if [ ${#password} -ne 8 ]; then
            echo -e "${RED}VNC 协议按 8 字节校验，密码必须为 8 位（当前 ${#password} 位），请重新输入${NC}"
            continue
        fi
        
        break
    done
    
    mkdir -p "$VNC_DIR/.vnc" /root/.vnc
    echo "$password" | vncpasswd -f > "$VNC_DIR/.vnc/passwd"
    chmod 600 "$VNC_DIR/.vnc/passwd"
    # 同步到 VNC 实际读取的密码文件，避免 wechat-start 启动时被旧副本覆盖
    cp "$VNC_DIR/.vnc/passwd" /root/.vnc/passwd
    chmod 600 /root/.vnc/passwd
    # 同步 xrdp 连后端 VNC(:91) 的固定密码，否则 RDP 会报 VNC password failed
    VNC_PW="$password" python3 -c "
import os
p = '/etc/xrdp/xrdp.ini'
pw = os.environ.get('VNC_PW', '')
if pw and os.path.exists(p):
    lines = open(p, encoding='utf-8').read().split('\n')
    in_sec = False
    for i, l in enumerate(lines):
        if l.strip() == '[wechat-vnc]':
            in_sec = True
            continue
        if in_sec and l.startswith('['):
            break
        if in_sec and l.strip().startswith('password='):
            lines[i] = 'password=' + pw
            open(p, 'w', encoding='utf-8').write('\n'.join(lines))
            break
" 2>/dev/null || true
    systemctl restart xrdp 2>/dev/null || true
    echo "$password" > "$VNC_DIR/vnc_password.txt"
    chmod 600 "$VNC_DIR/vnc_password.txt"
    
    save_env "VNC_PASSWORD_SET" "true"
    log_info "VNC密码设置完成"
    echo -e "${YELLOW}注意：新密码需重启微信桌面后生效（systemctl restart wechat-vnc，会重启微信客户端）${NC}"
}

# ============================================
# 获取VNC密码
# ============================================
get_vnc_password() {
    if [ -f "$VNC_DIR/vnc_password.txt" ]; then
        cat "$VNC_DIR/vnc_password.txt"
    else
        echo ""
    fi
}

# ============================================
# VNC 服务控制
# ============================================
vnc_start() {
    local resolution="${VNC_RESOLUTION:-$DEFAULT_RESOLUTION}"
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    local display=$(($vnc_port - 5900))
    
    log_info "启动VNC服务 (端口:$vnc_port, 分辨率:$resolution)"
    
    export DISPLAY=:$display
    export USER=root
    export HOME=/root
    
    # 杀掉旧进程
    vncserver -kill :$display &>/dev/null
    sleep 1
    
    mkdir -p "$VNC_DIR/.vnc" /root/.vnc
    cp "$VNC_DIR/.vnc/passwd" /root/.vnc/passwd 2>/dev/null
    chmod 600 /root/.vnc/passwd 2>/dev/null
    
    # 创建 xstartup (含中文输入法支持)
    cat > /root/.vnc/xstartup << 'XSTARTUP'
#!/bin/bash
export GTK_IM_MODULE=fcitx
export QT_IM_MODULE=fcitx
export XMODIFIERS=@im=fcitx
export LC_CTYPE=zh_CN.UTF-8
export LANG=zh_CN.UTF-8
export LANGUAGE=zh_CN:zh
export LC_ALL=zh_CN.UTF-8

# 启动 fcitx 输入法
if command -v fcitx5 &>/dev/null; then
    fcitx5 -d &
elif command -v fcitx &>/dev/null; then
    fcitx -d &
fi

# 禁用屏保和电源管理
xset -dpms &
xset s off &

# 启动桌面环境
if command -v startxfce4 &>/dev/null; then
    startxfce4
elif command -v xfce4-session &>/dev/null; then
    xfce4-session
fi
XSTARTUP
    chmod +x /root/.vnc/xstartup
    
    # 启动VNC
    if command -v tightvncserver &>/dev/null; then
        tightvncserver :$display -geometry "$resolution" -depth 24 -localhost >> "$WECHAT_LOG" 2>&1
    elif command -v vncserver &>/dev/null; then
        vncserver :$display -geometry "$resolution" -depth 24 -localhost >> "$WECHAT_LOG" 2>&1
    fi
    
    sleep 2
    
    # 等待VNC就绪
    local max_retry=10
    for i in $(seq 1 $max_retry); do
        if ss -ltn 2>/dev/null | grep -q ":$vnc_port "; then
            log_info "VNC服务已启动 (端口:$vnc_port)"
            return 0
        fi
        sleep 2
    done
    
    log_error "VNC服务启动超时"
    return 1
}

vnc_stop() {
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    local display=$(($vnc_port - 5900))
    vncserver -kill :$display &>/dev/null
    log_info "VNC服务已停止"
}

vnc_status() {
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    if netstat -tlnp 2>/dev/null | grep -q ":$vnc_port "; then
        return 0
    fi
    return 1
}

# ============================================
# noVNC 服务控制
# ============================================
novnc_setup() {
    log_info "配置noVNC..."
    
    if [ ! -d "$NOVNC_DIR" ]; then
        mkdir -p "$NOVNC_DIR"
    fi
    
    # 下载noVNC
    if [ ! -f "$NOVNC_DIR/websockify/run" ] && [ ! -f "$NOVNC_DIR/utils/websockify/run" ]; then
        cd /tmp
        rm -rf novnc-tmp
        git clone https://github.com/novnc/noVNC.git novnc-tmp >> "$INSTALL_LOG" 2>&1
        cp -r novnc-tmp/* "$NOVNC_DIR/"
        rm -rf novnc-tmp
    fi
    
    log_info "noVNC配置完成"
}

novnc_start() {
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    local novnc_port="${NOVNC_PORT:-$DEFAULT_NOVNC_PORT}"
    
    log_info "启动noVNC (端口:$novnc_port -> VNC:$vnc_port)"
    
    # 杀掉旧进程
    pkill -f "websockify.*$novnc_port" 2>/dev/null
    sleep 1
    
    if [ -f /wechat/templates/start-novnc.sh ]; then
        nohup /bin/bash /wechat/templates/start-novnc.sh >> "$NOVNC_LOG" 2>&1 &
    elif [ -f "$NOVNC_DIR/utils/novnc_proxy" ]; then
        nohup python3 "$NOVNC_DIR/utils/novnc_proxy" --listen "127.0.0.1:$novnc_port" --vnc "localhost:$vnc_port" --web "$NOVNC_DIR" >> "$NOVNC_LOG" 2>&1 &
    fi
    
    sleep 2
    
    if ss -ltn 2>/dev/null | grep -q ":$novnc_port "; then
        log_info "noVNC已启动 (端口:$novnc_port)"
        return 0
    fi
    
    log_error "noVNC启动失败"
    return 1
}

novnc_stop() {
    local novnc_port="${NOVNC_PORT:-$DEFAULT_NOVNC_PORT}"
    pkill -f "websockify.*$novnc_port" 2>/dev/null
    pkill -f "novnc_proxy.*$novnc_port" 2>/dev/null
    log_info "noVNC已停止"
}

# ============================================
# XFCE桌面 + 微信自动启动
# ============================================
start_desktop() {
    local resolution="${VNC_RESOLUTION:-$DEFAULT_RESOLUTION}"
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    local display=$(($vnc_port - 5900))
    
    export DISPLAY=:$display
    
    # 设置输入法环境变量
    export GTK_IM_MODULE=fcitx
    export QT_IM_MODULE=fcitx
    export XMODIFIERS=@im=fcitx
    export LC_CTYPE=zh_CN.UTF-8
    export LANG=zh_CN.UTF-8
    export LANGUAGE=zh_CN:zh
    export LC_ALL=zh_CN.UTF-8
    
    # 确保 locale 支持中文
    if ! locale -a 2>/dev/null | grep -qi "zh_CN.utf8"; then
        locale-gen zh_CN.UTF-8 2>/dev/null || true
    fi
    
    # 启动 fcitx 输入法
    if command -v fcitx5 &>/dev/null; then
        fcitx5 -d >> "$WECHAT_LOG" 2>&1 &
        log_info "fcitx5 中文输入法已启动"
    elif command -v fcitx &>/dev/null; then
        fcitx -d >> "$WECHAT_LOG" 2>&1 &
        log_info "fcitx 中文输入法已启动"
    else
        log_warn "未检测到 fcitx/fcitx5 输入法，中文输入可能不可用。请通过输入法管理菜单安装。"
    fi
    
    # 启动xfce桌面
    if command -v startxfce4 &>/dev/null; then
        nohup startxfce4 >> "$WECHAT_LOG" 2>&1 &
    elif command -v xfce4-session &>/dev/null; then
        nohup xfce4-session >> "$WECHAT_LOG" 2>&1 &
    fi
    
    sleep 3
    
    # 启动微信
    if command -v wechat &>/dev/null; then
        nohup wechat >> "$WECHAT_LOG" 2>&1 &
    elif [ -f "/wechat/program/wechat/wechat" ]; then
        nohup /wechat/program/wechat/wechat >> "$WECHAT_LOG" 2>&1 &
    fi
    
    log_info "桌面和微信已启动"
}

# ============================================
# 微信崩溃检测和自动重启
# ============================================
check_wechat_running() {
    if pgrep -f "wechat" &>/dev/null || pgrep -f "WeChat" &>/dev/null; then
        return 0
    fi
    return 1
}

restart_wechat_if_down() {
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    local display=$(($vnc_port - 5900))
    
    if ! pgrep -f "Xtightvnc" &>/dev/null && ! pgrep -f "Xtigervnc" &>/dev/null && ! pgrep -f "Xvnc" &>/dev/null; then
        log_warn "VNC未运行，重新启动..."
        vnc_start
        start_desktop
    fi
    
    if ! check_wechat_running; then
        log_warn "微信未运行，重新启动..."
        export DISPLAY=:$display
        if command -v wechat &>/dev/null; then
            nohup wechat >> "$WECHAT_LOG" 2>&1 &
        elif [ -f "/wechat/program/wechat/wechat" ]; then
            nohup /wechat/program/wechat/wechat >> "$WECHAT_LOG" 2>&1 &
        fi
        # 发送掉线通知
        send_offline_notification
    fi
}

# ============================================
# 掉线通知 - 通过小龙虾发送
# ============================================
source /wechat/lib/openclaw_notify.sh 2>/dev/null

send_offline_notification() {
    local notify_enabled=$(get_env "NOTIFY_ENABLED")
    if [ "${notify_enabled}" != "true" ]; then
        return 0
    fi
    local hostname=$(get_hostname)
    local current_time=$(date '+%Y-%m-%d %H:%M:%S')
    send_openclaw_alert "wechat_offline" \
        "${hostname}微信掉线通知" \
        "您的Linux微信已掉线。\n时间: ${current_time}" \
        10
}

send_config_notification() {
    local notify_enabled=$(get_env "NOTIFY_ENABLED")
    if [ "${notify_enabled}" != "true" ]; then
        return 0
    fi
    local hostname=$(get_hostname)
    local current_time=$(date '+%Y-%m-%d %H:%M:%S')
    send_openclaw_alert "password_change" \
        "${hostname}配置变更通知" \
        "配置已修改。\n时间: ${current_time}\n操作: $1" \
        5
}

# ============================================
# 聊天记录备份与恢复
# ============================================
backup_chat() {
    local backup_name="wechat_backup_$(date +%Y%m%d_%H%M%S).zip"
    local backup_path="$BACKUP_DIR/$backup_name"
    
    log_info "开始备份聊天记录..."
    
    if [ -d "$FILES_DIR" ]; then
        cd "$WECHAT_ROOT"
        zip -r "$backup_path" "files/" >> "$LOG_DIR/backup.log" 2>&1
        log_info "备份完成: $backup_path"
        echo "$backup_path"
        return 0
    fi
    
    log_error "聊天记录目录不存在"
    return 1
}

restore_chat() {
    local backup_file="$1"
    
    if [ ! -f "$backup_file" ]; then
        log_error "备份文件不存在: $backup_file"
        return 1
    fi
    
    log_info "开始恢复聊天记录..."
    
    # 先备份当前
    backup_chat
    
    # 清空并恢复
    rm -rf "$FILES_DIR"/*
    unzip -o "$backup_file" -d "$WECHAT_ROOT" >> "$LOG_DIR/restore.log" 2>&1
    
    log_info "聊天记录恢复完成"
}

# ============================================
# 清理旧备份
# ============================================
clean_old_backups() {
    log_info "清理30天前的备份..."
    find "$BACKUP_DIR" -name "wechat_backup_*.zip" -type f -mtime +30 -delete 2>/dev/null
    log_info "旧备份清理完成"
}

# ============================================
# 容量信息
# ============================================
show_disk_usage() {
    echo -e "${CYAN}========================================${NC}"
    echo -e "${YELLOW}        磁盘容量信息${NC}"
    echo -e "${CYAN}========================================${NC}"
    
    echo -e "\n${GREEN}各目录占用:${NC}"
    echo "  根目录:       $(du -sh "$WECHAT_ROOT" 2>/dev/null | cut -f1)"
    echo "  聊天文件:     $(du -sh "$FILES_DIR" 2>/dev/null | cut -f1)"
    echo "  备份文件:     $(du -sh "$BACKUP_DIR" 2>/dev/null | cut -f1)"
    echo "  下载文件:     $(du -sh "$DOWNLOADS_DIR" 2>/dev/null | cut -f1)"
    echo "  日志文件:     $(du -sh "$LOG_DIR" 2>/dev/null | cut -f1)"
    echo "  安装包:       $(du -sh "$PACKAGE_DIR" 2>/dev/null | cut -f1)"
    
    echo -e "\n${GREEN}系统磁盘:${NC}"
    df -h / | tail -1
}

# ============================================
# 检查微信更新
# ============================================
check_wechat_update() {
    log_info "检查微信更新..."
    
    local current_version=""
    if dpkg -l wechat 2>/dev/null | grep -q wechat; then
        current_version=$(dpkg -l wechat 2>/dev/null | grep wechat | awk '{print $3}')
    fi
    
    echo -e "${CYAN}当前安装版本: ${current_version:-未安装}${NC}"
    
    # 尝试获取最新版本信息
    local page_content=$(curl -s --connect-timeout 10 "$WECHAT_CHECK_URL" 2>/dev/null)
    if [ -n "$page_content" ]; then
        local latest_version=$(echo "$page_content" | grep -oP 'WeChatLinux_x86_64.*?\.deb' | head -1 | grep -oP '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+')
        if [ -n "$latest_version" ]; then
            echo -e "${GREEN}最新版本: ${latest_version}${NC}"
            if [ "$current_version" != "$latest_version" ] && [ -n "$current_version" ]; then
                echo -e "${YELLOW}发现新版本，建议更新!${NC}"
            fi
        else
            echo -e "${YELLOW}无法解析最新版本号，请访问 ${WECHAT_CHECK_URL}${NC}"
        fi
    else
        echo -e "${RED}无法连接微信更新服务器${NC}"
    fi
}

# ============================================
# 下载最新微信安装包
# ============================================
download_latest_wechat() {
    log_info "下载最新微信安装包..."
    
    wget -O "$PACKAGE_DIR/WeChatLinux_x86_64_new.deb" "$WECHAT_URL" >> "$INSTALL_LOG" 2>&1
    
    if [ $? -eq 0 ] && [ -f "$PACKAGE_DIR/WeChatLinux_x86_64_new.deb" ]; then
        dpkg -i "$PACKAGE_DIR/WeChatLinux_x86_64_new.deb" >> "$INSTALL_LOG" 2>&1
        apt-get install -f -y >> "$INSTALL_LOG" 2>&1
        mv "$PACKAGE_DIR/WeChatLinux_x86_64_new.deb" "$PACKAGE_DIR/WeChatLinux_x86_64.deb" 2>/dev/null
        log_info "微信更新完成"
        return 0
    fi
    
    log_error "下载失败"
    return 1
}

# ============================================
# 防火墙一键放行
# ============================================
firewall_allow() {
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    local novnc_port="${NOVNC_PORT:-$DEFAULT_NOVNC_PORT}"
    local api_port="${API_PORT:-$DEFAULT_API_PORT}"
    local ddns_port="${DDNS_PORT:-$DEFAULT_DDNS_PORT}"
    
    log_info "配置防火墙放行..."
    
    if command -v ufw &>/dev/null; then
        ufw allow "$vnc_port"/tcp 2>/dev/null
        ufw allow "$novnc_port"/tcp 2>/dev/null
        ufw allow "$api_port"/tcp 2>/dev/null
        ufw allow "$ddns_port"/tcp 2>/dev/null
        ufw allow 80/tcp 2>/dev/null
        ufw allow 443/tcp 2>/dev/null
        ufw --force enable 2>/dev/null
        echo "UFW防火墙已配置"
    elif command -v firewall-cmd &>/dev/null; then
        firewall-cmd --permanent --add-port="$vnc_port"/tcp 2>/dev/null
        firewall-cmd --permanent --add-port="$novnc_port"/tcp 2>/dev/null
        firewall-cmd --permanent --add-port="$api_port"/tcp 2>/dev/null
        firewall-cmd --permanent --add-port="$ddns_port"/tcp 2>/dev/null
        firewall-cmd --permanent --add-port=80/tcp 2>/dev/null
        firewall-cmd --permanent --add-port=443/tcp 2>/dev/null
        firewall-cmd --reload 2>/dev/null
        echo "FirewallD已配置"
    elif command -v iptables &>/dev/null; then
        iptables -I INPUT -p tcp --dport "$vnc_port" -j ACCEPT 2>/dev/null
        iptables -I INPUT -p tcp --dport "$novnc_port" -j ACCEPT 2>/dev/null
        iptables -I INPUT -p tcp --dport "$api_port" -j ACCEPT 2>/dev/null
        iptables -I INPUT -p tcp --dport "$ddns_port" -j ACCEPT 2>/dev/null
        iptables -I INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null
        iptables -I INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null
        echo "iptables已配置"
    else
        echo "未检测到防火墙"
    fi
}

# ============================================
# 关闭系统休眠
# ============================================
disable_sleep() {
    systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target 2>/dev/null
    # 关闭systemd的挂起
    if [ -f /etc/systemd/logind.conf ]; then
        sed -i 's/^#HandleLidSwitch=.*/HandleLidSwitch=ignore/' /etc/systemd/logind.conf
        sed -i 's/^#HandleLidSwitchExternalPower=.*/HandleLidSwitchExternalPower=ignore/' /etc/systemd/logind.conf
        systemctl restart systemd-logind 2>/dev/null
    fi
    log_info "系统休眠已关闭"
}

# ============================================
# DNS/域名解析
# ============================================
resolve_domain() {
    local domain="$1"
    if [ -z "$domain" ]; then
        return 1
    fi
    nslookup "$domain" 2>/dev/null | grep -A1 "Name:" | grep "Address:" | awk '{print $2}' | head -1
}

# 获取时间戳
get_timestamp() {
    date '+%Y-%m-%d %H:%M:%S'
}
