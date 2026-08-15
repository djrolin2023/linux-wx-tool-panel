#!/bin/bash
# ============================================
# 系统检测模块 - 乾明Linux微信运维管理面板
# 作者：乾明工作室 | https://wanglin.gd.cn
# ============================================

# 安全加载常量，处理多种source场景
if [ -f "${WECHAT_ROOT}/lib/constants.sh" ]; then
    source "${WECHAT_ROOT}/lib/constants.sh"
elif [ -f "$(dirname "${BASH_SOURCE[0]}")/constants.sh" ]; then
    source "$(dirname "${BASH_SOURCE[0]}")/constants.sh"
elif [ -f "/wechat/lib/constants.sh" ]; then
    source "/wechat/lib/constants.sh"
fi

# 检测操作系统类型
detect_os() {
    local os_type=""
    local os_version=""
    local os_name=""

    if [ -f /etc/os-release ]; then
        . /etc/os-release
        os_type="${ID}"
        os_version="${VERSION_ID}"
        os_name="${PRETTY_NAME}"
    elif [ -f /etc/redhat-release ]; then
        os_type="centos"
        os_version=$(rpm -q --qf "%{VERSION}" $(rpm -q --whatprovides redhat-release) 2>/dev/null || echo "unknown")
        os_name=$(cat /etc/redhat-release)
    elif [ -f /etc/debian_version ]; then
        os_type="debian"
        os_version=$(cat /etc/debian_version)
        os_name="Debian ${os_version}"
    else
        os_type="unknown"
        os_version="unknown"
        os_name="Unknown Linux"
    fi

    echo "${os_type}|${os_version}|${os_name}"
}

# 检测内核版本
detect_kernel() {
    local kernel_ver=$(uname -r)
    local kernel_arch=$(uname -m)
    echo "${kernel_ver}|${kernel_arch}"
}

# 判断是否为Debian系
is_debian() {
    local os_info=$(detect_os)
    local os_type=$(echo "$os_info" | cut -d'|' -f1)
    case "$os_type" in
        ubuntu|debian|deepin|uos|linuxmint|kali|raspbian|devuan) return 0 ;;
        *) return 1 ;;
    esac
}

# 判断是否为RedHat系
is_redhat() {
    local os_info=$(detect_os)
    local os_type=$(echo "$os_info" | cut -d'|' -f1)
    case "$os_type" in
        centos|rhel|fedora|rocky|almalinux|openEuler|anolis) return 0 ;;
        *) return 1 ;;
    esac
}

# 检测包管理器
detect_pkg_manager() {
    if command -v apt-get &>/dev/null; then
        echo "apt"
    elif command -v yum &>/dev/null; then
        echo "yum"
    elif command -v dnf &>/dev/null; then
        echo "dnf"
    elif command -v zypper &>/dev/null; then
        echo "zypper"
    elif command -v pacman &>/dev/null; then
        echo "pacman"
    else
        echo "unknown"
    fi
}

# 检测网络接口IP
get_local_ip() {
    # 获取局域网IPv4地址
    local ipv4=$(ip -4 addr show scope global 2>/dev/null | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | grep -v '127.0.0.1' | head -1)
    if [ -z "$ipv4" ]; then
        ipv4=$(hostname -I 2>/dev/null | awk '{print $1}')
    fi
    echo "${ipv4:-未检测到}"
}

# 获取公网IPv4地址
get_public_ip() {
    local pub_ip=$(curl -s --connect-timeout 5 "https://v4.yinghualuo.cn/bejson" 2>/dev/null | grep -oP '(?<="ip":")[^"]*')
    if [ -n "$pub_ip" ] && [[ "$pub_ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "$pub_ip"
        return 0
    fi
    echo "未检测到"
    return 1
}

# 获取IPv6地址
get_ipv6() {
    local ipv6=$(ip -6 addr show scope global 2>/dev/null | grep -oP '(?<=inet6\s)[0-9a-f:]+' | grep -v '^fe80' | head -1)
    if [ -z "$ipv6" ]; then
        echo "未检测到"
        return 1
    fi
    echo "$ipv6"
}

# 获取主机名
get_hostname() {
    echo "$(hostname)"
}

# 检测Display Manager
detect_display_manager() {
    if command -v Xvfb &>/dev/null; then
        echo "xvfb"
    elif command -v Xorg &>/dev/null; then
        echo "xorg"
    else
        echo "none"
    fi
}

# 检测VNC服务器
detect_vnc() {
    if command -v tightvncserver &>/dev/null; then
        echo "tightvnc"
    elif command -v vncserver &>/dev/null; then
        # 检查是否是tigervnc
        if vncserver --help 2>&1 | grep -qi tiger; then
            echo "tigervnc"
        else
            echo "unknown-vnc"
        fi
    else
        echo "none"
    fi
}

# 检测是否有域名配置
check_domain_configured() {
    if [ -f "$ENV_FILE" ]; then
        source "$ENV_FILE"
        if [ -n "${DOMAIN_NAME:-}" ] && [ "${DOMAIN_NAME}" != "" ]; then
            echo "$DOMAIN_NAME"
            return 0
        fi
    fi
    return 1
}

# 检测Caddy是否安装
check_caddy() {
    if command -v caddy &>/dev/null; then
        echo "installed"
        return 0
    fi
    echo "not_installed"
    return 1
}

# 检测docker是否安装
check_docker() {
    if command -v docker &>/dev/null; then
        echo "installed"
        return 0
    fi
    echo "not_installed"
    return 1
}
