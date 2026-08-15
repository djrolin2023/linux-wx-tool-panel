#!/bin/bash
# ============================================
# 乾明Linux微信运维管理面板 - 一键安装脚本
# 作者：乾明工作室 | https://wanglin.gd.cn
# 版本：1.0.0
# ============================================
set -e

# 颜色定义
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; CYAN='\033[0;36m'; PURPLE='\033[0;35m'; WHITE='\033[1;37m'; NC='\033[0m'

# 路径常量
WECHAT_ROOT="/wechat"
CONFIG_DIR="$WECHAT_ROOT/config"
FILES_DIR="$WECHAT_ROOT/files"
BACKUP_DIR="$WECHAT_ROOT/backup"
DOWNLOADS_DIR="$WECHAT_ROOT/downloads"
VNC_DIR="$WECHAT_ROOT/vnc"
NOVNC_DIR="$WECHAT_ROOT/program/noVNC"
LOG_DIR="$WECHAT_ROOT/logs"
PACKAGE_DIR="$WECHAT_ROOT/package"
SSL_DIR="$WECHAT_ROOT/ssl"
DDNS_DIR="$WECHAT_ROOT/ddns-go"
SHURUFA_DIR="$WECHAT_ROOT/shurufa"
LIB_DIR="$WECHAT_ROOT/lib"
ENV_FILE="$CONFIG_DIR/env.sh"
INSTALL_LOG="$LOG_DIR/install-$(date +%Y%m%d).log"

# 默认配置
VNC_PORT="5901"
NOVNC_PORT="6080"
API_PORT="8090"
DDNS_PORT="9876"
VNC_RESOLUTION="1920x1080"

# 如果用户已修改 env.sh，用 env.sh 覆盖默认值（实现端口动态配置）
[ -f "$ENV_FILE" ] && source "$ENV_FILE" 2>/dev/null || true
HEARTBEAT_INTERVAL="30"
LOG_RETENTION_DAYS="30"

# 日志函数
log_info()  { echo -e "[$(date '+%Y-%m-%d %H:%M:%S')] ${GREEN}[INFO]${NC} $*" | tee -a "$INSTALL_LOG"; }
log_warn()  { echo -e "[$(date '+%Y-%m-%d %H:%M:%S')] ${YELLOW}[WARN]${NC} $*" | tee -a "$INSTALL_LOG"; }
log_error() { echo -e "[$(date '+%Y-%m-%d %H:%M:%S')] ${RED}[ERROR]${NC} $*" | tee -a "$INSTALL_LOG"; }

# ============================================
# 检测操作系统
# ============================================
detect_os_type() {
    if [ -f /etc/os-release ]; then
        . /etc/os-release
        OS_TYPE="${ID}"
        OS_VERSION="${VERSION_ID}"
        OS_NAME="${PRETTY_NAME}"
    elif [ -f /etc/debian_version ]; then
        OS_TYPE="debian"
        OS_VERSION=$(cat /etc/debian_version)
        OS_NAME="Debian ${OS_VERSION}"
    else
        OS_TYPE="unknown"
        OS_VERSION="unknown"
        OS_NAME="Unknown"
    fi
}

# ============================================
# 获取网络信息
# ============================================
get_local_ip() {
    ip -4 addr show scope global 2>/dev/null | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | grep -v '127.0.0.1' | head -1 || \
    hostname -I 2>/dev/null | awk '{print $1}' || echo "未检测到"
}

get_public_ip() {
    local pub=$(curl -s --connect-timeout 5 "https://v4.yinghualuo.cn/bejson" 2>/dev/null | grep -oP '(?<="ip":")[^"]*')
    if [ -n "$pub" ] && [[ "$pub" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "$pub"; return 0
    fi
    echo "未检测到"; return 1
}

get_ipv6() {
    ip -6 addr show scope global 2>/dev/null | grep -oP '(?<=inet6\s)[0-9a-f:]+' | grep -v '^fe80' | head -1 || echo "未检测到"
}

# ============================================
# 确认框
# ============================================
confirm() {
    local prompt="${1:-确认操作?}"
    echo -ne "${YELLOW}${prompt} (y/n): ${NC}"
    read -r answer
    case "$answer" in y|Y|yes|YES|是) return 0 ;; *) return 1 ;; esac
}

# ============================================
# 主安装流程
# ============================================
main() {
    clear
    echo -e "${CYAN}"
    echo "╔══════════════════════════════════════════════════╗"
    echo "║        乾明Linux微信运维管理面板 - 一键安装脚本         ║"
    echo "║         作者：乾明工作室 | https://wanglin.gd.cn           ║"
    echo "╚══════════════════════════════════════════════════╝"
    echo -e "${NC}"

    # 检查root
    if [ "$EUID" -ne 0 ]; then
        log_error "请使用root权限运行: sudo bash install.sh"
        exit 1
    fi

    detect_os_type
    log_info "检测到系统: ${OS_NAME}"
    log_info "主机名: $(hostname)"
    log_info "局域网IP: $(get_local_ip)"
    log_info "公网IP: $(get_public_ip)"
    log_info "IPv6: $(get_ipv6)"

    # 步骤1: 安装系统依赖
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤1: 安装系统依赖${NC}"
    echo -e "${CYAN}========================================${NC}"
    install_system_deps

    # 步骤2: 初始化目录结构
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤2: 初始化目录结构${NC}"
    echo -e "${CYAN}========================================${NC}"
    init_directories

    # 步骤3: 部署核心库文件
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤3: 部署核心脚本${NC}"
    echo -e "${CYAN}========================================${NC}"
    deploy_scripts

    # 步骤4: 设置VNC密码
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤4: 设置VNC密码${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_vnc_password

    # 步骤5: 安装微信
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤5: 安装微信客户端${NC}"
    echo -e "${CYAN}========================================${NC}"
    install_wechat_client

    # 步骤6: 设置noVNC
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤6: 配置noVNC Web访问${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_novnc

    # 步骤7: 输入法
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤7: 输入法配置${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_shurufa

    # 步骤8: 域名与反向代理
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤8: 域名与反向代理${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_domain

    # 步骤9: SSL证书
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤9: SSL证书管理${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_ssl

    # 步骤10: DDNS-GO
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤10: DDNS-GO动态域名${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_ddns

    # 步骤11: 通知配置
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤11: 掉线通知配置${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_notification

    # 步骤12: 创建systemd服务
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤12: 创建系统服务${NC}"
    echo -e "${CYAN}========================================${NC}"
    create_systemd_services

    # 步骤13: 额外配置
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤13: 系统优化配置${NC}"
    echo -e "${CYAN}========================================${NC}"
    setup_system_optimizations

    # 步骤14: 启动服务
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}  步骤14: 启动所有服务${NC}"
    echo -e "${CYAN}========================================${NC}"
    start_all_services

    # 完成
    local lan_ip=$(get_local_ip)
    echo -e "\n${GREEN}"
    echo "╔══════════════════════════════════════════════════╗"
    echo "║              安装完成！                           ║"
    echo "╚══════════════════════════════════════════════════╝"
    echo -e "${NC}"
    echo -e "${CYAN}========================================${NC}"
    echo -e "${YELLOW}        访问信息${NC}"
    echo -e "${CYAN}========================================${NC}"
    echo -e "  VNC地址:    ${WHITE}${lan_ip}:${VNC_PORT}${NC}"
    echo -e "  Web访问:    ${WHITE}http://${lan_ip}:${NOVNC_PORT}/vnc.html${NC}"
    echo -e "  配置面板:   ${WHITE}http://${lan_ip}:${API_PORT}${NC}"
    echo -e "  运维菜单:   ${WHITE}输入 wechat 或 wx${NC}"
    echo -e "  公网IPv4:   ${WHITE}$(get_public_ip)${NC}"
    echo -e "  IPv6:       ${WHITE}$(get_ipv6)${NC}"

    local domain=$(grep '^DOMAIN_NAME=' "$ENV_FILE" 2>/dev/null | cut -d'"' -f2)
    if [ -n "${domain}" ]; then
        echo -e "  域名访问:   ${WHITE}https://${domain}${NC}"
    fi
    echo -e "${CYAN}========================================${NC}"
    echo -e "${YELLOW}提示: 输入 wechat 或 wx 进入运维管理菜单${NC}"
    echo -e "${CYAN}========================================${NC}"

    # 保存安装完成标记
    date '+%Y-%m-%d %H:%M:%S' > "$WECHAT_ROOT/.installed"
}

# ============================================
# 安装系统依赖
# ============================================
install_system_deps() {
    log_info "更新软件源..."
    apt-get update -y >> "$INSTALL_LOG" 2>&1

    log_info "安装基础工具..."
    apt-get install -y curl wget vim unzip git net-tools >> "$INSTALL_LOG" 2>&1

    log_info "安装虚拟桌面相关..."
    apt-get install -y xvfb x11vnc x11-utils dbus-x11 >> "$INSTALL_LOG" 2>&1

    log_info "安装VNC服务器..."
    if apt-cache show tightvncserver &>/dev/null; then
        apt-get install -y tightvncserver >> "$INSTALL_LOG" 2>&1
        VNC_TYPE="tightvnc"
    elif apt-cache show tigervnc-standalone-server &>/dev/null; then
        apt-get install -y tigervnc-standalone-server tigervnc-common >> "$INSTALL_LOG" 2>&1
        VNC_TYPE="tigervnc"
    else
        log_warn "未找到VNC包，尝试从默认源安装"
        apt-get install -y tightvncserver 2>> "$INSTALL_LOG" || apt-get install -y tigervnc-standalone-server 2>> "$INSTALL_LOG"
    fi

    log_info "安装轻量桌面环境..."
    apt-get install -y --no-install-recommends xfce4 xfce4-goodies >> "$INSTALL_LOG" 2>&1

    log_info "安装Web相关..."
    apt-get install -y python3 python3-pip nginx >> "$INSTALL_LOG" 2>&1

    log_info "安装websockify..."
    pip3 install websockify >> "$INSTALL_LOG" 2>&1

    log_info "系统依赖安装完成"
}

# ============================================
# 初始化目录
# ============================================
init_directories() {
    local dirs=(
        "$WECHAT_ROOT" "$CONFIG_DIR" "$FILES_DIR" "$BACKUP_DIR"
        "$DOWNLOADS_DIR" "$VNC_DIR" "$NOVNC_DIR" "$LOG_DIR"
        "$PACKAGE_DIR" "$SSL_DIR" "$DDNS_DIR" "$SHURUFA_DIR" "$LIB_DIR"
    )
    for dir in "${dirs[@]}"; do
        mkdir -p "$dir"
    done
    touch "$LOG_DIR/wechat.log" "$LOG_DIR/heartbeat.log" "$LOG_DIR/novnc.log" 2>/dev/null
    chmod -R 755 "$WECHAT_ROOT"
    log_info "目录结构初始化完成"
}

# ============================================
# 部署核心脚本
# ============================================
deploy_scripts() {
    # 确保库文件存在（常量定义需要在最开始）
    cat > "$LIB_DIR/constants.sh" << 'CONSTANTS_EOF'
#!/bin/bash
# ============================================
# 常量定义 - 乾明Linux微信运维管理面板
# 作者：乾明工作室 | https://wanglin.gd.cn
# ============================================
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; CYAN='\033[0;36m'; PURPLE='\033[0;35m'; WHITE='\033[1;37m'; NC='\033[0m'
WECHAT_ROOT="/wechat"; CONFIG_DIR="$WECHAT_ROOT/config"; FILES_DIR="$WECHAT_ROOT/files"
BACKUP_DIR="$WECHAT_ROOT/backup"; DOWNLOADS_DIR="$WECHAT_ROOT/downloads"
VNC_DIR="$WECHAT_ROOT/vnc"; NOVNC_DIR="$WECHAT_ROOT/program/noVNC"; LOG_DIR="$WECHAT_ROOT/logs"
PACKAGE_DIR="$WECHAT_ROOT/package"; SSL_DIR="$WECHAT_ROOT/ssl"
DDNS_DIR="$WECHAT_ROOT/ddns-go"; SHURUFA_DIR="$WECHAT_ROOT/shurufa"; LIB_DIR="$WECHAT_ROOT/lib"
ENV_FILE="$CONFIG_DIR/env.sh"; CONFIG_JSON="$CONFIG_DIR/config.json"; CONFIG_HTML="$CONFIG_DIR/config.html"
INSTALL_LOG="$LOG_DIR/install-$(date +%Y%m%d).log"; WECHAT_LOG="$LOG_DIR/wechat.log"
HEARTBEAT_LOG="$LOG_DIR/heartbeat.log"; NOVNC_LOG="$LOG_DIR/novnc.log"
WECHAT_BIN="/usr/local/bin/wechat"; WX_BIN="/usr/local/bin/wx"
NOVNC_START_BIN="/usr/local/bin/novnc-start"
VNC_SERVICE="/etc/systemd/system/wechat-vnc.service"
HEART_SERVICE="/etc/systemd/system/wechat-heart.service"
LOGROTATE_CONF="/etc/logrotate.d/wechat"
WECHAT_URL="https://dldir1v6.qq.com/weixin/Universal/Linux/WeChatLinux_x86_64.deb"
WECHAT_CHECK_URL="https://linux.weixin.qq.com/"
DEFAULT_VNC_PORT=5901; DEFAULT_NOVNC_PORT=6080
DEFAULT_API_PORT=8090; DEFAULT_DDNS_PORT=9876
DEFAULT_RESOLUTION="1920x1080"; VERSION="1.0.0"
CONSTANTS_EOF

    log_info "核心脚本部署完成"
}

# ============================================
# VNC密码设置
# ============================================
setup_vnc_password() {
    echo -e "${CYAN}设置VNC密码（用于远程桌面连接）${NC}"
    echo -e "${YELLOW}密码长度6-8位，需牢记${NC}"
    echo ""

    local p1 p2
    while true; do
        read -s -p "请输入VNC密码: " p1
        echo ""
        read -s -p "请再次输入确认: " p2
        echo ""
        if [ "$p1" != "$p2" ]; then
            echo -e "${RED}两次密码不一致，请重试${NC}"
            continue
        fi
        if [ ${#p1} -lt 6 ]; then
            echo -e "${RED}密码至少6位${NC}"
            continue
        fi
        break
    done

    mkdir -p "$VNC_DIR/.vnc" /root/.vnc
    echo "$p1" | vncpasswd -f > "$VNC_DIR/.vnc/passwd" 2>/dev/null || {
        # fallback: 使用python生成
        python3 -c "
import hashlib, struct
pw = '$p1'
result = bytearray(8)
result[:len(pw)] = pw.encode()[:8]
key = bytes([23,82,107,6,35,78,88,7])
for i in range(8):
    result[i] ^= key[i]
with open('$VNC_DIR/.vnc/passwd', 'wb') as f:
    f.write(result)
" 2>/dev/null
    }
    chmod 600 "$VNC_DIR/.vnc/passwd"
    cp "$VNC_DIR/.vnc/passwd" /root/.vnc/passwd 2>/dev/null
    chmod 600 /root/.vnc/passwd 2>/dev/null
    echo "$p1" > "$VNC_DIR/vnc_password.txt"
    chmod 600 "$VNC_DIR/vnc_password.txt"

    # 写入env
    save_env_val "VNC_PASSWORD_SET" "true"
    log_info "VNC密码设置完成"
}

# ============================================
# 安装微信客户端
# ============================================
install_wechat_client() {
    local deb_file="$PACKAGE_DIR/WeChatLinux_x86_64.deb"

    if [ ! -f "$deb_file" ]; then
        log_info "下载微信安装包..."
        wget -O "$deb_file" "$(source "$ENV_FILE" 2>/dev/null; echo "${WECHAT_URL:-https://dldir1v6.qq.com/weixin/Universal/Linux/WeChatLinux_x86_64.deb}")" >> "$INSTALL_LOG" 2>&1
        if [ $? -ne 0 ]; then
            log_error "下载失败，请检查网络"
            return 1
        fi
    fi

    log_info "安装微信..."
    dpkg -i "$deb_file" >> "$INSTALL_LOG" 2>&1
    apt-get install -f -y >> "$INSTALL_LOG" 2>&1

    # 记录版本
    local ver=$(dpkg -l wechat 2>/dev/null | grep wechat | awk '{print $3}')
    save_env_val "WECHAT_VERSION" "${ver:-unknown}"

    log_info "微信客户端安装完成 (版本: ${ver:-unknown})"
}

# ============================================
# noVNC设置
# ============================================
setup_novnc() {
    if [ ! -f "$NOVNC_DIR/utils/novnc_proxy" ]; then
        log_info "克隆noVNC..."
        cd /tmp
        rm -rf novnc-clone
        git clone https://github.com/novnc/noVNC.git novnc-clone >> "$INSTALL_LOG" 2>&1
        cp -r novnc-clone/* "$NOVNC_DIR/"
        rm -rf novnc-clone
    fi

    # 创建novnc-start脚本
    cat > "$NOVNC_START_BIN" << 'NOVNCSCRIPT'
#!/bin/bash
source /wechat/config/env.sh 2>/dev/null
VNC_PORT="${VNC_PORT:-5901}"
NOVNC_PORT="${NOVNC_PORT:-6080}"
NOVNC_DIR="/wechat/program/noVNC"
LOG_DIR="/wechat/logs"

# 杀掉旧进程
pkill -f "novnc_proxy.*$NOVNC_PORT" 2>/dev/null
pkill -f "websockify.*$NOVNC_PORT" 2>/dev/null
sleep 1

cd "$NOVNC_DIR"
if [ -f "$NOVNC_DIR/utils/novnc_proxy" ]; then
    nohup python3 "$NOVNC_DIR/utils/novnc_proxy" --listen "$NOVNC_PORT" --vnc "localhost:$VNC_PORT" --web "$NOVNC_DIR" >> "$LOG_DIR/novnc.log" 2>&1 &
fi
echo "noVNC已启动: http://$(ip -4 addr show scope global 2>/dev/null | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | head -1):$NOVNC_PORT/vnc.html"
NOVNCSCRIPT
    chmod +x "$NOVNC_START_BIN"

    log_info "noVNC配置完成"
}

# ============================================
# 输入法
# ============================================
setup_shurufa() {
    echo ""
    if confirm "是否安装搜狗输入法？"; then
        log_info "安装搜狗输入法..."
        mkdir -p "$SHURUFA_DIR"

        # 下载搜狗输入法
        local sogou_deb="$SHURUFA_DIR/sogou-input.deb"
        if [ ! -f "$sogou_deb" ]; then
            wget -O "$sogou_deb" "https://ime.sogou.com/linux/download/2.4.0.3469/sogoupinyin_4.2.1.145_amd64.deb" >> "$INSTALL_LOG" 2>&1 || {
                log_warn "搜狗输入法下载失败，请手动安装"
            }
        fi
        if [ -f "$sogou_deb" ] && [ -s "$sogou_deb" ]; then
            dpkg -i "$sogou_deb" >> "$INSTALL_LOG" 2>&1
            apt-get install -f -y >> "$INSTALL_LOG" 2>&1
            save_env_val "SHURUFA_ENABLED" "true"
            log_info "搜狗输入法安装完成"
        fi
    else
        save_env_val "SHURUFA_ENABLED" "false"
        log_info "跳过输入法安装"
    fi
}

# ============================================
# 域名配置
# ============================================
setup_domain() {
    echo ""
    if confirm "是否有域名需要配置？"; then
        read -p "请输入域名 (如 wechat.yourdomain.com): " domain_name
        if [ -n "$domain_name" ]; then
            save_env_val "DOMAIN_NAME" "$domain_name"
            save_env_val "DOMAIN_ENABLED" "true"

            if confirm "是否配置Nginx反向代理？"; then
                save_env_val "NGINX_ENABLED" "true"
                setup_nginx_proxy "$domain_name"
            fi
            log_info "域名配置完成: $domain_name"
        fi
    else
        save_env_val "DOMAIN_ENABLED" "false"
    fi
}

setup_nginx_proxy() {
    local domain="$1"
    local novnc_port="${NOVNC_PORT:-6080}"
    local api_port="${API_PORT:-8090}"
    local conf_file="/etc/nginx/conf.d/wechat.conf"

    cat > "$conf_file" << NGINX_EOF
server {
    listen 80;
    server_name ${domain};
    
    # 配置面板
    location / {
        proxy_pass http://127.0.0.1:${api_port};
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
    
    # noVNC WebSocket
    location /websockify {
        proxy_pass http://127.0.0.1:${novnc_port};
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
    }
}

# SSL配置（如需HTTPS取消注释）
# server {
#     listen 443 ssl http2;
#     server_name ${domain};
#     ssl_certificate /wechat/ssl/full.crt;
#     ssl_certificate_key /wechat/ssl/private.key;
#     
#     location / {
#         proxy_pass http://127.0.0.1:${api_port};
#         proxy_http_version 1.1;
#         proxy_set_header Upgrade \$http_upgrade;
#         proxy_set_header Connection "upgrade";
#         proxy_set_header Host \$host;
#         proxy_set_header X-Real-IP \$remote_addr;
#     }
#     
#     location /websockify {
#         proxy_pass http://127.0.0.1:${novnc_port};
#         proxy_http_version 1.1;
#         proxy_set_header Upgrade \$http_upgrade;
#         proxy_set_header Connection "upgrade";
#     }
# }
NGINX_EOF

    nginx -t >> "$INSTALL_LOG" 2>&1 && systemctl reload nginx >> "$INSTALL_LOG" 2>&1
    save_env_val "NGINX_CONF" "$conf_file"
    log_info "Nginx反向代理配置完成"
}

# ============================================
# SSL证书
# ============================================
setup_ssl() {
    local domain_enabled=$(cat "$ENV_FILE" 2>/dev/null | grep '^DOMAIN_ENABLED=' | cut -d'"' -f2)
    if [ "${domain_enabled}" != "true" ]; then
        log_info "未启用域名，跳过SSL配置"
        save_env_val "SSL_ENABLED" "false"
        return
    fi

    echo ""
    if confirm "是否需要上传SSL证书？(本地文件)"; then
        read -p "请输入证书文件路径(.crt/.pem): " cert_path
        read -p "请输入私钥文件路径(.key): " key_path
        mkdir -p "$SSL_DIR"
        if [ -f "$cert_path" ]; then
            cp "$cert_path" "$SSL_DIR/full.crt"
            log_info "证书已复制"
        else
            log_warn "证书文件不存在: $cert_path"
        fi
        if [ -f "$key_path" ]; then
            cp "$key_path" "$SSL_DIR/private.key"
            chmod 600 "$SSL_DIR/private.key"
            log_info "私钥已复制"
        else
            log_warn "私钥文件不存在: $key_path"
        fi
        save_env_val "SSL_ENABLED" "true"
    else
        save_env_val "SSL_ENABLED" "false"
    fi
}

# ============================================
# DDNS-GO
# ============================================
setup_ddns() {
    local domain_enabled=$(cat "$ENV_FILE" 2>/dev/null | grep '^DOMAIN_ENABLED=' | cut -d'"' -f2)
    if [ "${domain_enabled}" != "true" ]; then
        log_info "未启用域名，跳过DDNS配置"
        save_env_val "DDNS_ENABLED" "false"
        return
    fi

    echo ""
    if confirm "是否安装DDNS-GO动态域名解析？(https://github.com/jeessy2/ddns-go/)"; then
        save_env_val "DDNS_ENABLED" "true"
        local ddns_port="${DDNS_PORT:-9876}"
        save_env_val "DDNS_PORT" "$ddns_port"

        mkdir -p "$DDNS_DIR"

        # 下载DDNS-GO
        local arch=$(uname -m)
        local ddns_url=""
        case "$arch" in
            x86_64)  ddns_url="https://github.com/jeessy2/ddns-go/releases/latest/download/ddns-go_linux_x86_64.tar.gz" ;;
            aarch64) ddns_url="https://github.com/jeessy2/ddns-go/releases/latest/download/ddns-go_linux_arm64.tar.gz" ;;
            armv7l)  ddns_url="https://github.com/jeessy2/ddns-go/releases/latest/download/ddns-go_linux_armv7.tar.gz" ;;
        esac

        if [ -n "$ddns_url" ]; then
            cd /tmp
            wget -O ddns-go.tar.gz "$ddns_url" >> "$INSTALL_LOG" 2>&1
            tar -xzf ddns-go.tar.gz -C "$DDNS_DIR/" >> "$INSTALL_LOG" 2>&1
            rm -f ddns-go.tar.gz
            chmod +x "$DDNS_DIR/ddns-go"

            # 创建systemd服务
            cat > /etc/systemd/system/ddns-go.service << DDNS_SVC
[Unit]
Description=DDNS-GO Service
After=network.target

[Service]
ExecStart=$DDNS_DIR/ddns-go -l :${ddns_port} -f 300
WorkingDirectory=$DDNS_DIR
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
DDNS_SVC
            systemctl daemon-reload
            systemctl enable ddns-go 2>/dev/null
            systemctl start ddns-go 2>/dev/null

            log_info "DDNS-GO安装完成，管理面板: http://$(get_local_ip):${ddns_port}"
        else
            log_warn "不支持的架构: $arch"
        fi
    else
        save_env_val "DDNS_ENABLED" "false"
    fi
}

# ============================================
# 通知配置
# ============================================
setup_notification() {
    echo ""
    echo -e "${YELLOW}掉线通知使用爱语飞飞 (https://iyuu.cn/) 推送${NC}"
    if confirm "是否开启掉线通知？"; then
        read -p "请输入爱语飞飞Token: " token
        if [ -n "$token" ]; then
            save_env_val "NOTIFY_ENABLED" "true"
            save_env_val "NOTIFY_TOKEN" "$token"
            save_env_val "NOTIFY_TITLE" "{机器名}微信掉线通知"
            save_env_val "NOTIFY_CONTENT" "您的Linux微信已掉线。<br>{当前时间}"

            # 测试通知
            echo -e "${CYAN}发送测试通知...${NC}"
            local hostname=$(hostname)
            local now=$(date '+%Y-%m-%d %H:%M:%S')
            curl -s -X POST "https://iyuu.cn/${token}.send" \
                -d "text=${hostname}微信通知测试" \
                -d "desp=您的乾明Linux微信运维管理面板配置完成。<br>时间: ${now}<br>主机: ${hostname}" \
                >> "$INSTALL_LOG" 2>&1
            echo -e "${GREEN}测试通知已发送，请检查爱语飞飞${NC}"
        else
            save_env_val "NOTIFY_ENABLED" "false"
        fi
    else
        save_env_val "NOTIFY_ENABLED" "false"
    fi
}

# ============================================
# 创建systemd服务
# ============================================
create_systemd_services() {
    # 获取分辨率
    local resolution="${VNC_RESOLUTION:-1920x1080}"

    # VNC服务
    cat > /etc/systemd/system/wechat-vnc.service << VNC_SVC
[Unit]
Description=Linux WeChat VNC Service
After=network.target

[Service]
Type=forking
User=root
Environment="USER=root"
Environment="HOME=/root"
ExecStartPre=/bin/sleep 2
ExecStart=/usr/local/bin/novnc-start
ExecStop=/bin/bash -c 'vncserver -kill :1 2>/dev/null; pkill -f novnc_proxy 2>/dev/null'
ExecReload=/bin/systemctl restart wechat-vnc.service
Restart=always
RestartSec=15
StandardOutput=append:/wechat/logs/wechat.log
StandardError=append:/wechat/logs/wechat.log

[Install]
WantedBy=multi-user.target
VNC_SVC

    # 心跳监控服务
    cat > /etc/systemd/system/wechat-heart.service << HEART_SVC
[Unit]
Description=Linux WeChat Heartbeat Monitor
After=wechat-vnc.service

[Service]
Type=simple
User=root
ExecStart=/usr/local/bin/wechat heartbeat
Restart=always
RestartSec=10
StandardOutput=append:/wechat/logs/heartbeat.log
StandardError=append:/wechat/logs/heartbeat.log

[Install]
WantedBy=multi-user.target
WECHAT_HEART_SVC
HEART_SVC

    # API配置面板服务
    cat > /etc/systemd/system/wechat-api.service << API_SVC
[Unit]
Description=Linux WeChat Config API Service
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/wechat/config
ExecStart=/usr/bin/python3 /wechat/config/api.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
API_SVC

    systemctl daemon-reload
    log_info "系统服务创建完成"
}

# ============================================
# 系统优化
# ============================================
setup_system_optimizations() {
    # 关闭系统休眠
    log_info "关闭系统休眠..."
    systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target 2>/dev/null || true
    if [ -f /etc/systemd/logind.conf ]; then
        sed -i 's/^#HandleLidSwitch=.*/HandleLidSwitch=ignore/' /etc/systemd/logind.conf
        sed -i 's/^#HandleLidSwitchExternalPower=.*/HandleLidSwitchExternalPower=ignore/' /etc/systemd/logind.conf
        systemctl restart systemd-logind 2>/dev/null || true
    fi

    # 日志轮转
    cat > /etc/logrotate.d/wechat << 'LOGROTATE'
/wechat/logs/*.log {
    daily
    rotate 30
    missingok
    notifempty
    compress
    delaycompress
    copytruncate
    dateext
}
LOGROTATE

    # 防火墙一键放行
    log_info "配置防火墙..."
    if command -v ufw &>/dev/null; then
        ufw allow ${VNC_PORT}/tcp 2>/dev/null
        ufw allow ${NOVNC_PORT}/tcp 2>/dev/null
        ufw allow 80/tcp 2>/dev/null
        ufw allow 443/tcp 2>/dev/null
        ufw allow ${API_PORT}/tcp 2>/dev/null
        ufw allow ${DDNS_PORT}/tcp 2>/dev/null
        ufw --force enable 2>/dev/null
        log_info "UFW防火墙已配置"
    elif command -v firewall-cmd &>/dev/null; then
        firewall-cmd --permanent --add-port=${VNC_PORT}/tcp 2>/dev/null
        firewall-cmd --permanent --add-port=${NOVNC_PORT}/tcp 2>/dev/null
        firewall-cmd --permanent --add-port=80/tcp 2>/dev/null
        firewall-cmd --permanent --add-port=443/tcp 2>/dev/null
        firewall-cmd --permanent --add-port=8090/tcp 2>/dev/null
        firewall-cmd --reload 2>/dev/null
        log_info "FirewallD已配置"
    elif command -v iptables &>/dev/null; then
        for port in ${VNC_PORT} ${NOVNC_PORT} 80 443 ${API_PORT} ${DDNS_PORT}; do
            iptables -C INPUT -p tcp --dport $port -j ACCEPT 2>/dev/null || \
            iptables -I INPUT -p tcp --dport $port -j ACCEPT 2>/dev/null
        done
        log_info "iptables已配置"
    fi

    log_info "系统优化完成"
}

# ============================================
# 启动所有服务
# ============================================
start_all_services() {
    local vnc_port="${VNC_PORT:-5901}"
    local novnc_port="${NOVNC_PORT:-6080}"
    local resolution="${VNC_RESOLUTION:-1920x1080}"
    local display=$(($vnc_port - 5900))

    log_info "启动VNC服务..."

    # 设置环境
    export DISPLAY=:$display
    export USER=root
    export HOME=/root

    # 确保VNC密码存在
    if [ -f "$VNC_DIR/.vnc/passwd" ]; then
        mkdir -p /root/.vnc
        cp "$VNC_DIR/.vnc/passwd" /root/.vnc/passwd
        chmod 600 /root/.vnc/passwd
    fi

    # 杀掉旧VNC
    vncserver -kill :$display &>/dev/null || true
    sleep 2

    # 启动VNC
    if command -v tightvncserver &>/dev/null; then
        tightvncserver :$display -geometry "$resolution" -depth 24 -localhost no >> "$LOG_DIR/wechat.log" 2>&1
    elif command -v vncserver &>/dev/null; then
        vncserver :$display -geometry "$resolution" -depth 24 -localhost no >> "$LOG_DIR/wechat.log" 2>&1
    fi
    sleep 3

    # 启动XFCE桌面
    log_info "启动桌面环境..."
    export DISPLAY=:$display
    if command -v startxfce4 &>/dev/null; then
        nohup startxfce4 >> "$LOG_DIR/wechat.log" 2>&1 &
    elif command -v xfce4-session &>/dev/null; then
        nohup xfce4-session >> "$LOG_DIR/wechat.log" 2>&1 &
    fi
    sleep 3

    # 启动微信
    log_info "启动微信客户端..."
    export DISPLAY=:$display
    local wechat_bin=""
    if command -v wechat &>/dev/null; then
        wechat_bin="wechat"
    elif [ -f "/wechat/program/wechat/wechat" ]; then
        wechat_bin="/wechat/program/wechat/wechat"
    fi
    if [ -n "$wechat_bin" ]; then
        nohup $wechat_bin >> "$LOG_DIR/wechat.log" 2>&1 &
        sleep 2
    fi

    # 启动noVNC
    log_info "启动noVNC..."
    cd "$NOVNC_DIR"
    pkill -f "novnc_proxy" 2>/dev/null || true
    sleep 1
    if [ -f "$NOVNC_DIR/utils/novnc_proxy" ]; then
        nohup python3 "$NOVNC_DIR/utils/novnc_proxy" --listen "$novnc_port" --vnc "localhost:$vnc_port" --web "$NOVNC_DIR" >> "$LOG_DIR/novnc.log" 2>&1 &
    fi

    # 启用systemd服务
    log_info "启用开机自启..."
    systemctl daemon-reload
    systemctl enable wechat-vnc.service 2>/dev/null || true
    systemctl enable wechat-heart.service 2>/dev/null || true
    systemctl enable wechat-api.service 2>/dev/null || true
    systemctl start wechat-api 2>/dev/null || true

    # 启动心跳
    log_info "启动心跳监控..."
    systemctl start wechat-heart 2>/dev/null || true

    # 验证服务
    sleep 3
    echo ""
    echo -e "${CYAN}服务验证:${NC}"
    if netstat -tlnp 2>/dev/null | grep -q ":$vnc_port "; then
        echo -e "  VNC服务:    ${GREEN}✓ 运行中 (端口:$vnc_port)${NC}"
    else
        echo -e "  VNC服务:    ${RED}✗ 未运行${NC}"
    fi
    if netstat -tlnp 2>/dev/null | grep -q ":$novnc_port "; then
        echo -e "  noVNC:      ${GREEN}✓ 运行中 (端口:$novnc_port)${NC}"
    else
        echo -e "  noVNC:      ${RED}✗ 未运行${NC}"
    fi
    if netstat -tlnp 2>/dev/null | grep -q ":${API_PORT} "; then
        echo -e "  配置API:    ${GREEN}✓ 运行中 (端口:${API_PORT})${NC}"
    else
        echo -e "  配置API:    ${YELLOW}启动中...${NC}"
    fi
}

# ============================================
# 辅助函数
# ============================================
save_env_val() {
    local key="$1"
    local value="$2"
    if [ -f "$ENV_FILE" ]; then
        sed -i "/^${key}=/d" "$ENV_FILE"
    fi
    echo "${key}=\"${value}\"" >> "$ENV_FILE"
}

# ============================================
# 运行
# ============================================
main "$@"
