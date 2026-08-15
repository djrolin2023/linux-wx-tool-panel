#!/bin/bash
# ============================================
# 中文输入法安装脚本
# ============================================
set -e

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; NC='\033[0m'
LOG_FILE="/tmp/shurufa_install.log"

log_info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }

# 检测已安装的输入法
check_installed() {
    echo -e "${CYAN}=== 当前输入法状态 ===${NC}"
    
    local installed=0
    
    if command -v fcitx5 &>/dev/null; then
        echo -e "  fcitx5: ${GREEN}已安装${NC}"; installed=1
    else
        echo -e "  fcitx5: ${RED}未安装${NC}"
    fi
    
    if command -v fcitx &>/dev/null; then
        echo -e "  fcitx:  ${GREEN}已安装${NC}"; installed=1
    else
        echo -e "  fcitx:  ${RED}未安装${NC}"
    fi
    
    if dpkg -l 2>/dev/null | grep "^ii" | grep -q "sogoupinyin"; then
        echo -e "  搜狗拼音: ${GREEN}已安装${NC}"; installed=1
    else
        echo -e "  搜狗拼音: ${RED}未安装${NC}"
    fi
    
    echo ""
    if locale -a 2>/dev/null | grep -qi "zh_CN.utf8"; then
        echo -e "  中文locale: ${GREEN}已配置${NC}"
    else
        echo -e "  中文locale: ${RED}未配置${NC} (需要 zh_CN.UTF-8)"
    fi
    
    if pgrep -f fcitx &>/dev/null; then
        echo -e "  fcitx进程: ${GREEN}运行中${NC}"; installed=1
    else
        echo -e "  fcitx进程: ${YELLOW}未运行${NC}"
    fi
    
    # 输出机器可读标记
    echo ""
    if [ $installed -eq 1 ]; then
        echo "IM_STATUS:INSTALLED"
    else
        echo "IM_STATUS:NOT_INSTALLED"
    fi
}

# 安装 fcitx5 + 拼音 (带日志)
install_fcitx5() {
    > "$LOG_FILE"
    exec 3>&1 4>&2
    exec 1> >(tee -a "$LOG_FILE") 2>&1

    log_info "=== 开始安装 fcitx5 中文输入法 ==="
    log_info "时间: $(date '+%Y-%m-%d %H:%M:%S')"
    
    log_info "[1/4] 更新软件包列表..."
    apt-get update -y
    
    log_info "[2/4] 安装 fcitx5 及中文组件..."
    apt-get install -y \
        fcitx5 \
        fcitx5-frontend-gtk2 \
        fcitx5-frontend-gtk3 \
        fcitx5-frontend-gtk4 \
        fcitx5-frontend-qt5 \
        fcitx5-chinese-addons \
        fcitx5-pinyin \
        fcitx5-config-qt \
        fcitx5-module-xorg \
        locales-all 2>/dev/null || true
    
    log_info "[3/4] 配置中文 locale..."
    locale-gen zh_CN.UTF-8 2>/dev/null || true
    update-locale LANG=zh_CN.UTF-8 2>/dev/null || true
    
    log_info "[4/4] 生成 fcitx5 配置文件..."
    mkdir -p /root/.config/fcitx5/conf
    cat > /root/.config/fcitx5/profile << 'PROFILE'
[Groups/0]
# 默认分组
Name=默认
Default Layout=us
DefaultIM=pinyin

[Groups/0/Items/0]
# 键盘-英文
Name=keyboard-us
Layout=

[Groups/0/Items/1]
# 拼音
Name=pinyin
Layout=

[GroupOrder]
0=默认
PROFILE
    
    log_info ""
    log_info "=== fcitx5 安装完成 ==="
    echo "IM_DONE:OK"

    exec 1>&3 2>&4
}

# 安装搜狗输入法（备用）
install_sogou() {
    > "$LOG_FILE"
    exec 3>&1 4>&2
    exec 1> >(tee -a "$LOG_FILE") 2>&1

    log_info "=== 开始安装搜狗拼音输入法 ==="
    log_info "时间: $(date '+%Y-%m-%d %H:%M:%S')"
    
    log_info "[1/4] 安装 fcitx 基础框架..."
    apt-get install -y fcitx fcitx-frontend-gtk2 fcitx-frontend-gtk3 fcitx-frontend-qt5 2>/dev/null || true
    
    local sogou_deb="/wechat/package/sogoupinyin_4.2.1.145_amd64.deb"
    
    if [ ! -f "$sogou_deb" ] || [ ! -s "$sogou_deb" ]; then
        log_info "[2/4] 下载搜狗输入法安装包..."
        # 尝试多个下载源
        wget -O "$sogou_deb" \
            "https://pinyin.sogou.com/linux/download.php?f=linux&bit=64" 2>/dev/null || \
        wget -O "$sogou_deb" \
            "https://ime-sec.gtimg.com/pc/dl/gzindex/1680521603/sogoupinyin_4.2.1.145_amd64.deb" 2>/dev/null || true
        
        if [ ! -s "$sogou_deb" ]; then
            log_warn "搜狗输入法下载失败，请稍后重试或选择 fcitx5 拼音"
            exec 1>&3 2>&4
            echo "IM_DONE:FAIL"
            return 1
        fi
    else
        log_info "[2/4] 使用已缓存的搜狗安装包"
    fi
    
    log_info "[3/4] 安装搜狗拼音..."
    dpkg -i "$sogou_deb" 2>/dev/null || {
        apt-get install -f -y
        dpkg -i "$sogou_deb" 2>/dev/null
    }
    apt-get install -f -y 2>/dev/null || true
    
    log_info "[4/4] 配置 locale..."
    locale-gen zh_CN.UTF-8 2>/dev/null || true
    update-locale LANG=zh_CN.UTF-8 2>/dev/null || true
    
    log_info ""
    log_info "=== 搜狗输入法安装完成 ==="
    echo "IM_DONE:OK"

    exec 1>&3 2>&4
}

# 启动输入法
start_im() {
    export DISPLAY=:1
    export GTK_IM_MODULE=fcitx
    export QT_IM_MODULE=fcitx
    export XMODIFIERS=@im=fcitx
    export LC_CTYPE=zh_CN.UTF-8
    
    if command -v fcitx5 &>/dev/null; then
        pkill fcitx5 2>/dev/null || true
        sleep 1
        fcitx5 -d &
        log_info "fcitx5 已启动"
    elif command -v fcitx &>/dev/null; then
        pkill fcitx 2>/dev/null || true
        sleep 1
        fcitx -d &
        log_info "fcitx 已启动"
    else
        log_error "未找到 fcitx，请先安装输入法"
        return 1
    fi
    
    sleep 2
    
    if pgrep -f fcitx &>/dev/null; then
        log_info "输入法进程确认运行中"
        return 0
    else
        log_warn "输入法进程可能未正常启动"
        return 1
    fi
}

# 卸载
remove_im() {
    > "$LOG_FILE"
    exec 3>&1 4>&2
    exec 1> >(tee -a "$LOG_FILE") 2>&1

    log_info "=== 卸载输入法 ==="
    log_info "时间: $(date '+%Y-%m-%d %H:%M:%S')"
    
    log_info "[1/3] 停止输入法进程..."
    pkill fcitx5 2>/dev/null || true
    pkill fcitx 2>/dev/null || true
    
    log_info "[2/3] 移除软件包..."
    apt-get remove -y fcitx5 fcitx5-* sogoupinyin fcitx fcitx-* 2>/dev/null || true
    
    log_info "[3/3] 清理依赖..."
    apt-get autoremove -y 2>/dev/null || true
    
    log_info ""
    log_info "=== 输入法已卸载 ==="
    echo "IM_DONE:OK"

    exec 1>&3 2>&4
}

# 输出安装日志
show_log() {
    if [ -f "$LOG_FILE" ]; then
        cat "$LOG_FILE"
    else
        echo "暂无安装日志"
    fi
}

# 主入口
case "${1:-status}" in
    install|install_fcitx5)
        install_fcitx5
        ;;
    install_sogou)
        install_sogou
        ;;
    install_bg|install_fcitx5_bg)
        nohup bash "$0" install > /dev/null 2>&1 &
        echo "安装已在后台启动，可通过 'log' 查看进度"
        ;;
    install_sogou_bg)
        nohup bash "$0" install_sogou > /dev/null 2>&1 &
        echo "安装已在后台启动，可通过 'log' 查看进度"
        ;;
    remove_bg|uninstall_bg)
        nohup bash "$0" remove > /dev/null 2>&1 &
        echo "卸载已在后台启动，可通过 'log' 查看进度"
        ;;
    start)
        start_im
        ;;
    restart)
        start_im
        ;;
    stop)
        pkill fcitx5 2>/dev/null || true
        pkill fcitx 2>/dev/null || true
        log_info "输入法已停止"
        ;;
    remove|uninstall)
        remove_im
        ;;
    log)
        show_log
        ;;
    status|*)
        check_installed
        ;;
esac
