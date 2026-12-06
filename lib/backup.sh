#!/bin/bash
# ============================================
# /wechat 关键配置与状态自动备份（不含微信原始数据库与 47G 导出数据）
# 保留 30 天；可选 GPG 加密与异地 scp（在 /wechat/config/env.sh 配 BACKUP_GPG_PASSPHRASE / BACKUP_REMOTE）
# ============================================
set -euo pipefail

ROOT="/wechat"
ENV_FILE="$ROOT/config/env.sh"
BACKUP_DIR="$ROOT/backup/auto"
LOG="$ROOT/logs/backup.log"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
TS="$(date +%Y%m%d-%H%M%S)"
ARCHIVE="$BACKUP_DIR/wechat-config-$TS.tar.gz"
[ -f "$ENV_FILE" ] && source "$ENV_FILE" 2>/dev/null || true

# 面板把异地备份配置写入 www/config/env.sh，而本脚本原本只读 config/env.sh，
# 导致 BACKUP_TRANSPORT 等键读不到、静默退回 scp。这里面板值优先，
# 且只提取 BACKUP_* 键，避免两处 env 的 VNC_PORT 等同名项相互覆盖。
PANEL_ENV="$ROOT/www/config/env.sh"
if [ -f "$PANEL_ENV" ]; then
    while IFS= read -r key; do
        val=$(bash -c 'source "$1" >/dev/null 2>&1; printf "%s" "${!2:-}"' _ "$PANEL_ENV" "$key")
        export "$key=$val"
    done < <(grep -oE '^BACKUP_[A-Z0-9_]+=' "$PANEL_ENV" | tr -d '=')
fi

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

mkdir -p "$BACKUP_DIR" "$(dirname "$LOG")"
STAGE="$(mktemp -d "$BACKUP_DIR/.stage.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

copy_file() {
    local src="$1" dst="$2"
    if [ -e "$src" ]; then
        mkdir -p "$STAGE/$(dirname "$dst")"
        cp -a "$src" "$STAGE/$dst" 2>/dev/null || log "WARN 备份失败: $src"
    else
        log "SKIP 不存在: $src"
    fi
}

log "开始备份关键配置与状态..."

# 面板与系统配置
copy_file "$ROOT/config/env.sh" "config/env.sh"
copy_file "$ROOT/config/memotrace.json" "config/memotrace.json"
copy_file "$ROOT/www/config/notify_channels.json" "www/config/notify_channels.json"
copy_file "$ROOT/www/config/proxy.json" "www/config/proxy.json"
copy_file "$ROOT/www/config/data/panel_snapshot.db" "www/config/data/panel_snapshot.db"
copy_file "/etc/caddy/Caddyfile" "etc/caddy/Caddyfile"
for f in /etc/systemd/system/wechat-*.service /etc/systemd/system/openclaw-gateway.service /etc/systemd/system/ddns-go.service; do
    [ -f "$f" ] && copy_file "$f" "etc/systemd/system/$(basename "$f")"
done

# OpenClaw 配置、凭据与状态库（sqlite 用在线备份 API，避免 WAL 不一致）
copy_file "$ROOT/program/openclaw/openclaw.json" "openclaw/openclaw.json"
copy_file "$ROOT/program/openclaw/auth-profiles.json" "openclaw/auth-profiles.json"
copy_file "$ROOT/program/openclaw/exec-approvals.json" "openclaw/exec-approvals.json"
[ -d "$ROOT/program/openclaw/credentials" ] && cp -a "$ROOT/program/openclaw/credentials" "$STAGE/openclaw/credentials"
mkdir -p "$STAGE/openclaw/state"
if [ -f "$ROOT/program/openclaw/state/openclaw.sqlite" ]; then
    python3 - "$ROOT/program/openclaw/state/openclaw.sqlite" "$STAGE/openclaw/state/openclaw.sqlite" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
con = sqlite3.connect('file:%s?mode=ro' % src, uri=True)
out = sqlite3.connect(dst)
with out:
    con.backup(out)
out.close()
con.close()
PY
fi

# MemoTrace 解密密钥（极小，但丢失需重新抓密钥）
copy_file "$ROOT/www/memotrace/db_key.txt" "memotrace/db_key.txt"
copy_file "$ROOT/www/memotrace/all_keys.json" "memotrace/all_keys.json"

# 运维脚本自身
for f in "$ROOT/install.sh" "$ROOT/build_iso.sh" "$ROOT/lib/"*.sh "$ROOT/templates/"*; do
    [ -f "$f" ] && copy_file "$f" "scripts/$(basename "$f")"
done

tar -czf "$ARCHIVE" -C "$STAGE" .
chmod 600 "$ARCHIVE"

# 可选 AES256 加密（配了口令才启用，加密后删除明文包）
if [ -n "${BACKUP_GPG_PASSPHRASE:-}" ] && command -v gpg &>/dev/null; then
    printf '%s' "$BACKUP_GPG_PASSPHRASE" | gpg --batch --yes --pinentry-mode loopback \
        --passphrase-fd 0 --symmetric --cipher-algo AES256 --output "$ARCHIVE.gpg" "$ARCHIVE" 2>>"$LOG"
    rm -f "$ARCHIVE"
    ARCHIVE="$ARCHIVE.gpg"
    chmod 600 "$ARCHIVE"
    log "已用 AES256 加密备份包"
else
    log "未配置 BACKUP_GPG_PASSPHRASE，备份包仅 root 可读(600)"
fi

# ── 异地上传（统一走 rclone，支持 70+ 云盘） ──
# 用户用 rclone config 配好 remote 后，面板里填 BACKUP_RCLONE_REMOTE="my_remote:备份路径"
_upload_ok=0
if [ -n "${BACKUP_RCLONE_REMOTE:-}" ] && command -v rclone &>/dev/null; then
    rclone copyto "$ARCHIVE" "${BACKUP_RCLONE_REMOTE%/}/$(basename "$ARCHIVE")" 2>>"$LOG" && _upload_ok=1
else
    log "WARN 未配置 BACKUP_RCLONE_REMOTE 或 rclone 未安装，跳过异地上传"
fi
if [ "$_upload_ok" -eq 1 ]; then
    log "异地备份完成（rclone）"
elif [ -n "${BACKUP_RCLONE_REMOTE:-}" ]; then
    log "WARN rclone 异地上传失败，本地备份仍保留"
fi

# ── 结果通知（走面板通知系统的模板与频率限制；参数经环境变量传入避免转义问题）──
_backup_size="$(du -h "$ARCHIVE" 2>/dev/null | cut -f1)"
_backup_name="$(basename "$ARCHIVE")"
if [ "$_upload_ok" -eq 1 ]; then
    _backup_summary="异地备份成功（方式: $_transport）"
else
    _backup_summary="未上传异地备份"
fi
BK_TYPE="自动备份" BK_NAME="$_backup_name" BK_SIZE="$_backup_size" \
BK_SUMMARY="$_backup_summary" BK_DETAIL="" \
python3 -c "
import os, sys
sys.path.insert(0,'/wechat/www')
try:
    from api.notification import send_event
    send_event('backup_done',
        backup_type=os.environ.get('BK_TYPE',''),
        backup_file=os.environ.get('BK_NAME',''),
        backup_size=os.environ.get('BK_SIZE',''),
        upload_summary=os.environ.get('BK_SUMMARY',''),
        upload_details=os.environ.get('BK_DETAIL',''))
except Exception as e:
    sys.stderr.write('notify failed: %s\n' % e)
" >>"$LOG" 2>&1 || true

find "$BACKUP_DIR" -maxdepth 1 -type f -name 'wechat-config-*' -mtime +"$RETENTION_DAYS" -delete
log "备份完成: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
