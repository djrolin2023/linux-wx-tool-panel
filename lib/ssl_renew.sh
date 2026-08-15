#!/usr/bin/env bash
# ============================================================
#  SSL 自动签发 / 续期脚本 (Let's Encrypt via acme.sh, HTTP-01 webroot over IPv6)
#  用法: ssl_renew.sh {issue|install|renew|cron}
#    issue  首次签发 (需域名已解析且 80 端口公网可达)
#    install 将 acme.sh 仓库证书部署到 /wechat/ssl 并 reload caddy
#    renew  续期 (acme.sh 自行判断是否临近到期)
#    cron   供心跳每日调用: 自动续期 + 部署 (受 SSL_AUTO_RENEW 开关控制)
# ============================================================
set -u

WECHAT_ROOT="/wechat"
SSL_DIR="$WECHAT_ROOT/ssl"
WEBROOT="$SSL_DIR/acme-challenge"          # acme.sh 写入 /.well-known/acme-challenge/*
ACME_HOME="$WECHAT_ROOT/ssl/.acme.sh"
ACME="$ACME_HOME/acme.sh"
# acme.sh 默认优先 $HOME/.acme.sh，迁移后必须显式指定 home
export LE_WORKING_DIR="$ACME_HOME"
ENV_FILE="$WECHAT_ROOT/www/config/env.sh"
LOG_FILE="$WECHAT_ROOT/logs/ssl_renew.log"

DOMAIN_NAME=""
SSL_AUTO_RENEW="false"

# 读取 env 配置
if [ -f "$ENV_FILE" ]; then
  DOMAIN_NAME=$(grep -E '^DOMAIN_NAME=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'")
  SSL_AUTO_RENEW=$(grep -E '^SSL_AUTO_RENEW=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'")
fi

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG_FILE"; }

[ -z "$DOMAIN_NAME" ] && { log "未配置 DOMAIN_NAME，跳过"; exit 1; }

# 构造 -d 参数
DOMAIN_ARGS=()
for d in $(echo "$DOMAIN_NAME" | tr ',' ' '); do
  [ -n "$d" ] && DOMAIN_ARGS+=(-d "$d")
done
MAIN_DOMAIN=$(echo "$DOMAIN_NAME" | cut -d, -f1 | tr -d ' ')

mkdir -p "$WEBROOT"

[ -x "$ACME" ] || { log "acme.sh 未安装 ($ACME)，请先安装"; exit 2; }

issue() {
  log "开始签发: $DOMAIN_NAME"
  "$ACME" --home "$ACME_HOME" --issue --server letsencrypt --webroot "$WEBROOT" "${DOMAIN_ARGS[@]}" --log
}

install_cert() {
  log "部署证书到 $SSL_DIR"
  "$ACME" --home "$ACME_HOME" --installcert -d "$MAIN_DOMAIN" \
    --certpath "$SSL_DIR/cert.crt" \
    --fullchainpath "$SSL_DIR/full.crt" \
    --keypath "$SSL_DIR/private.key" \
    --reloadcmd "systemctl reload caddy" --log
}

renew() {
  log "尝试续期: $MAIN_DOMAIN (acme.sh 会自动判断是否临近到期)"
  "$ACME" --home "$ACME_HOME" --renew -d "$MAIN_DOMAIN" --log || true
  # 无论是否真正续期，都重新部署最新证书并 reload（幂等）
  install_cert
}

case "${1:-cron}" in
  issue)  issue && install_cert ;;
  install) install_cert ;;
  renew)  renew ;;
  cron)
    if [ "${SSL_AUTO_RENEW:-false}" = "true" ]; then
      renew
    else
      log "SSL_AUTO_RENEW 未开启，跳过自动续期"
    fi
    ;;
  *) echo "usage: $0 {issue|install|renew|cron}"; exit 1 ;;
esac
