#!/bin/bash
# ============================================
# UI界面模块 - 乾明Linux微信运维管理面板
# 作者：乾明工作室 | https://wanglin.gd.cn
# ============================================

source "${WECHAT_ROOT}/lib/constants.sh"

# 显示Banner
show_banner() {
    clear
    echo -e "${CYAN}"
    echo "╔══════════════════════════════════════════════════╗"
    echo "║            乾明Linux微信运维管理面板               ║"
    echo "║            作者：乾明工作室 | https://wanglin.gd.cn        ║"
    echo "║                  版本: ${VERSION}                     ║"
    echo "╚══════════════════════════════════════════════════╝"
    echo -e "${NC}"
}

# 显示主菜单
show_main_menu() {
    echo -e "${GREEN}========================================${NC}"
    echo -e "${YELLOW}   乾明Linux微信运维管理面板${NC}"
    echo -e "${GREEN}  作者：乾明工作室 | https://wanglin.gd.cn${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo -e "  ${WHITE}1${NC}  重启服务        ${WHITE}7${NC}  修改VNC密码"
    echo -e "  ${WHITE}2${NC}  停止服务        ${WHITE}8${NC}  推送通知配置"
    echo -e "  ${WHITE}3${NC}  查看状态        ${WHITE}9${NC}  DDNS管理(动态DNS)"
    echo -e "  ${WHITE}4${NC}  实时日志       ${WHITE}10${NC}  SSL证书管理"
    echo -e "  ${WHITE}5${NC}  备份聊天记录    ${WHITE}11${NC}  域名配置"
    echo -e "  ${WHITE}6${NC}  恢复备份记录    ${WHITE}12${NC}  反向代理(Caddy)"
    echo -e "  ${WHITE}13${NC} 清理30天旧备份  ${WHITE}14${NC}  查看容量信息"
    echo -e "  ${WHITE}15${NC} 掉线通知开关    ${WHITE}16${NC}  检查微信更新"
    echo -e "  ${WHITE}17${NC} 卸载微信"
    echo -e "  ${WHITE}18${NC} 防火墙管理      ${WHITE}19${NC}  输入法管理"
    echo -e "  ${WHITE}20${NC} 日志排查指令"
    echo -e "  ${WHITE}0${NC}  退出菜单"
    echo -e "${GREEN}========================================${NC}"
}

# 显示服务状态面板
show_status() {
    load_config
    local vnc_port="${VNC_PORT:-$DEFAULT_VNC_PORT}"
    local novnc_port="${NOVNC_PORT:-$DEFAULT_NOVNC_PORT}"
    local resolution="${VNC_RESOLUTION:-$DEFAULT_RESOLUTION}"
    
    echo -e "${CYAN}========================================${NC}"
    echo -e "${YELLOW}        系统运行状态${NC}"
    echo -e "${CYAN}========================================${NC}"
    
    # 系统信息
    echo -e "\n${GREEN}【系统信息】${NC}"
    echo "  操作系统: $(detect_os | cut -d'|' -f3)"
    echo "  内核版本: $(detect_kernel | cut -d'|' -f1)"
    echo "  主机名:   $(get_hostname)"
    
    # 网络信息
    echo -e "\n${GREEN}【网络信息】${NC}"
    echo "  局域网IP: $(get_local_ip)"
    echo "  公网IP:   $(get_public_ip)"
    echo "  IPv6地址: $(get_ipv6)"
    
    # VNC状态
    echo -e "\n${GREEN}【VNC服务】${NC}"
    if netstat -tlnp 2>/dev/null | grep -q ":$vnc_port "; then
        echo -e "  状态:     ${GREEN}运行中${NC}"
        echo "  端口:     $vnc_port"
        echo "  分辨率:   $resolution"
        echo "  VNC地址:  $(get_local_ip):$vnc_port"
    else
        echo -e "  状态:     ${RED}未运行${NC}"
    fi
    
    # noVNC状态
    echo -e "\n${GREEN}【Web访问】${NC}"
    if ss -ltn 2>/dev/null | grep -q ":$novnc_port "; then
        echo -e "  状态:     ${GREEN}运行中${NC}"
        echo "  端口:     $novnc_port"
        echo "  Web地址:  http://$(get_local_ip):$novnc_port/vnc.html"
    else
        echo -e "  状态:     ${RED}未运行${NC}"
    fi
    
    # 微信状态
    echo -e "\n${GREEN}【微信客户端】${NC}"
    if pgrep -f "wechat" &>/dev/null || pgrep -f "WeChat" &>/dev/null; then
        echo -e "  状态:     ${GREEN}运行中${NC}"
    else
        echo -e "  状态:     ${RED}未运行${NC}"
    fi
    
    # 心跳服务
    echo -e "\n${GREEN}【心跳监控服务】${NC}"
    if systemctl is-active wechat-heart.service &>/dev/null; then
        echo -e "  状态:     ${GREEN}运行中${NC}"
    else
        echo -e "  状态:     ${RED}未运行${NC}"
    fi
    
    # 通知状态
    local notify=$(get_env "NOTIFY_ENABLED")
    echo -e "\n${GREEN}【掉线通知】${NC}"
    if [ "${notify}" == "true" ]; then
        echo -e "  状态:     ${GREEN}已开启${NC}"
    else
        echo -e "  状态:     ${YELLOW}已关闭${NC}"
    fi
    
    # 域名信息
    local domain=$(get_env "DOMAIN_NAME")
    if [ -n "${domain}" ]; then
        echo -e "\n${GREEN}【域名配置】${NC}"
        echo "  域名:     $domain"
    fi
    
    echo -e "\n${CYAN}========================================${NC}"
    echo -e "${YELLOW}提示: 输入 wechat 或 wx 进入运维菜单${NC}"
    echo -e "${CYAN}========================================${NC}"
}

# 确认框
confirm() {
    local prompt="${1:-确认操作?}"
    echo -ne "${YELLOW}${prompt} (y/n): ${NC}"
    read -r answer
    case "$answer" in
        y|Y|yes|YES|是) return 0 ;;
        *) return 1 ;;
    esac
}

# 等待按键
press_any_key() {
    echo ""
    echo -ne "${CYAN}按任意键继续...${NC}"
    read -r -n 1 -s
    echo ""
}

# 显示错误
show_error() {
    echo -e "${RED}✗ 错误: $*${NC}"
}

# 显示成功
show_success() {
    echo -e "${GREEN}✓ $*${NC}"
}

# 显示信息
show_info() {
    echo -e "${BLUE}ℹ $*${NC}"
}
