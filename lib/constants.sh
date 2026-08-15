#!/bin/bash
# ============================================
# 常量定义 - 乾明Linux微信运维管理面板
# 作者：乾明工作室 | https://wanglin.gd.cn
# ============================================

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
PURPLE='\033[0;35m'
WHITE='\033[1;37m'
NC='\033[0m' # 无颜色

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

# 配置文件
ENV_FILE="$CONFIG_DIR/env.sh"
CONFIG_JSON="$CONFIG_DIR/config.json"
CONFIG_HTML="$CONFIG_DIR/config.html"

# 日志文件
INSTALL_LOG="$LOG_DIR/install-$(date +%Y%m%d).log"
WECHAT_LOG="$LOG_DIR/wechat.log"
HEARTBEAT_LOG="$LOG_DIR/heartbeat.log"
NOVNC_LOG="$LOG_DIR/novnc.log"

# 系统文件
WECHAT_BIN="/usr/local/bin/wechat"
WX_BIN="/usr/local/bin/wx"
NOVNC_START_BIN="/usr/local/bin/novnc-start"
VNC_SERVICE="/etc/systemd/system/wechat-vnc.service"
HEART_SERVICE="/etc/systemd/system/wechat-heart.service"
LOGROTATE_CONF="/etc/logrotate.d/wechat"

# 微信官方下载地址
WECHAT_URL="https://dldir1v6.qq.com/weixin/Universal/Linux/WeChatLinux_x86_64.deb"
WECHAT_CHECK_URL="https://linux.weixin.qq.com/"

# 默认端口
DEFAULT_VNC_PORT=5901
DEFAULT_NOVNC_PORT=6080
DEFAULT_API_PORT=8090
DEFAULT_DDNS_PORT=9876

# 默认分辨率
DEFAULT_RESOLUTION="1920x1080"

# 脚本版本
VERSION="1.0.0"
