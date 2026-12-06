#!/bin/bash
# ============================================================
# 跨机恢复备份：A 配置与密钥 / B 微信原始数据
# 留痕媒体可从微信原始数据+密钥重建，程序环境由 install.sh 安装，均不备份。
# 用法: FULL_BACKUP_PASS='口令' bash full_backup.sh AB [保留天数]
# 口令也可来自配置 BACKUP_GPG_PASSPHRASE；不写入命令行参数。
# 上传成功后本地包不立即删除，仅按保留天数清理。
# ============================================================
set -uo pipefail

ROOT="/wechat"
LOG="$ROOT/logs/full_backup.log"
AUTO="$ROOT/backup/auto"
STATUS="$ROOT/backup/full_backup_status.json"
SHELL_ENV="$ROOT/config/env.sh"
PANEL_ENV="$ROOT/www/config/env.sh"

mkdir -p "$AUTO" "$(dirname "$LOG")"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

status() {
  python3 -c '
import json, os, sys
p = sys.argv[1]
d = {}
if os.path.exists(p):
    try: d = json.load(open(p))
    except Exception: d = {}
for kv in sys.argv[2:]:
    if "=" in kv:
        k, v = kv.split("=", 1)
        d[k] = v
d["updated"] = __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S")
tmp = p + ".tmp"
json.dump(d, open(tmp, "w"), ensure_ascii=False)
os.replace(tmp, p)
' "$STATUS" "$@"
}

# ── 读取面板备份配置（只取 BACKUP_*，避免覆盖 VNC_PORT 等）──
[ -f "$SHELL_ENV" ] && source "$SHELL_ENV" 2>/dev/null || true
if [ -f "$PANEL_ENV" ]; then
  while IFS= read -r key; do
    val=$(bash -c 'source "$1" >/dev/null 2>&1; printf "%s" "${!2:-}"' _ "$PANEL_ENV" "$key")
    export "$key=$val"
  done < <(grep -oE '^BACKUP_[A-Z0-9_]+=' "$PANEL_ENV" | tr -d '=')
fi

LAYERS="${1:-AB}"
RETENTION="${2:-${FULL_BACKUP_RETENTION_DAYS:-${BACKUP_RETENTION_DAYS:-30}}}"
PASS="${FULL_BACKUP_PASS:-${BACKUP_GPG_PASSPHRASE:-}}"
TS="$(date +%Y%m%d-%H%M%S)"
TRANSPORT="${BACKUP_TRANSPORT:-scp}"

stop_wechat() {
  if [[ "$LAYERS" == *B* ]]; then
    systemctl stop wechat-heart.service >/dev/null 2>&1 || true
    pkill -TERM -f '/wechat/program/wechat/wechat' >/dev/null 2>&1 || true
    log '已暂停微信与心跳（保证数据一致性）'
  fi
}
start_wechat() {
  if [[ "$LAYERS" == *B* ]]; then
    systemctl start wechat-heart.service >/dev/null 2>&1 || true
    log '已恢复微信心跳守护'
  fi
}
trap start_wechat EXIT

pack_a() {
  local stage archive
  stage=$(mktemp -d)
  archive="$AUTO/wechat-full-A-$TS.tar.gz"
  mkdir -p "$stage/etc/caddy" "$stage/etc/systemd/system" "$stage/openclaw"
  cp -a "$ROOT/config/env.sh" "$stage/config-env.sh" 2>/dev/null || true
  cp -a "$ROOT/www/config" "$stage/www-config" 2>/dev/null || true
  cp -a "$ROOT/program/openclaw/openclaw.json" "$stage/openclaw/" 2>/dev/null || true
  cp -a "$ROOT/program/openclaw/auth-profiles.json" "$stage/openclaw/" 2>/dev/null || true
  cp -a "$ROOT/program/openclaw/exec-approvals.json" "$stage/openclaw/" 2>/dev/null || true
  cp -a "$ROOT/program/openclaw/state/openclaw.sqlite" "$stage/openclaw/" 2>/dev/null || true
  cp -a "$ROOT/www/memotrace/db_key.txt" "$stage/" 2>/dev/null || true
  cp -a "$ROOT/www/memotrace/all_keys.json" "$stage/" 2>/dev/null || true
  cp -a "$ROOT/image_aes_key.txt" "$stage/" 2>/dev/null || true
  cp -a /etc/caddy/Caddyfile "$stage/etc/caddy/" 2>/dev/null || true
  cp -a /etc/systemd/system/wechat-*.service /etc/systemd/system/openclaw-gateway.service /etc/systemd/system/ddns-go.service "$stage/etc/systemd/system/" 2>/dev/null || true
  tar -czf "$archive" -C "$stage" . 2>>"$LOG"
  rm -rf "$stage"
  echo "$archive"
}

pack_b() {
  local archive="$AUTO/wechat-full-B-$TS.tar"
  tar -cf "$archive" -C "$ROOT" files 2>>"$LOG" || true
  echo "$archive"
}

encrypt_one() {
  local archive="$1"
  if [ -z "$PASS" ]; then
    chmod 600 "$archive" 2>/dev/null || true
    echo "$archive"
    return 0
  fi
  printf '%s' "$PASS" | gpg --batch --yes --pinentry-mode loopback \
      --passphrase-fd 0 --symmetric --cipher-algo AES256 \
      --output "$archive.gpg" "$archive" 2>>"$LOG" || return 1
  chmod 600 "$archive.gpg" 2>/dev/null || true
  rm -f "$archive"
  echo "$archive.gpg"
}

upload_one() {
  local file="$1" name base
  name=$(basename "$file")
  base="${file%/*}"
  case "$TRANSPORT" in
    scp)
      [ -n "${BACKUP_REMOTE:-}" ] && scp -q -o BatchMode=yes "$file" "$BACKUP_REMOTE/" 2>>"$LOG"
      ;;
    rclone)
      [ -n "${BACKUP_RCLONE_REMOTE:-}" ] && rclone copyto "$file" "$BACKUP_RCLONE_REMOTE/$name" 2>>"$LOG"
      ;;
    webdav)
      [ -n "${BACKUP_WEBDAV_URL:-}" ] || return 1
      local _parent="${BACKUP_WEBDAV_URL%/}"
      # PUT 前确保远程父目录存在（已存在时 MKCOL 返回 405，忽略）
      curl -s -o /dev/null -X MKCOL "$_parent" \
        -u "${BACKUP_WEBDAV_USER:-}:${BACKUP_WEBDAV_PASS:-}" 2>/dev/null || true
      local code
      code=$(curl -s -o /dev/null -w '%{http_code}' -T "$file" \
        -u "${BACKUP_WEBDAV_USER:-}:${BACKUP_WEBDAV_PASS:-}" \
        "$_parent/$name" 2>>"$LOG")
      case "$code" in 200|201|204) ;; *) return 1 ;; esac
      ;;
    aliyunpan)
      [ -n "${BACKUP_ALIYUNPAN_PATH:-}" ] && aliyunpan upload "$file" "$BACKUP_ALIYUNPAN_PATH" 2>>"$LOG"
      ;;
    bypy)
      [ -n "${BACKUP_BAIDU_PATH:-}" ] && bypy upload "$file" "$BACKUP_BAIDU_PATH" 2>>"$LOG"
      ;;
    *) log "WARN 未知传输方式: $TRANSPORT"; return 1 ;;
  esac
}

status "running=1" "layers=$LAYERS" "phase=start" "started=$TS" "result=" "log="
log "开始整机分层备份: $LAYERS（传输: $TRANSPORT，加密: $([ -n "$PASS" ] && echo 是 || echo 否)）"
stop_wechat

results=""
for layer in $(echo "$LAYERS" | grep -o '[ABCD]'); do
  status "phase=$layer" "current=$layer"
  case "$layer" in
    A) archive=$(pack_a) ;;
    B) archive=$(pack_b) ;;
    *) continue ;;
  esac
  [ -s "$archive" ] || { log "WARN $layer 打包失败或为空"; results+="$layer:FAIL "; continue; }
  log "$layer 打包完成: $archive ($(du -h "$archive" | cut -f1))"
  final=$(encrypt_one "$archive") || { log "WARN $layer 加密失败"; results+="$layer:ENCRYPT_FAIL "; continue; }
  if upload_one "$final"; then
    log "$layer 异地上传成功: $(basename "$final")"
    results+="$layer:OK:$final "
  else
    log "WARN $layer 异地上传失败，本地包保留: $final"
    results+="$layer:UPLOAD_FAIL:$final "
  fi
done

find "$AUTO" -maxdepth 1 -type f -name 'wechat-full-*' -mtime +"$RETENTION" -delete 2>/dev/null || true
status "running=0" "phase=done" "result=$results"
log "整机分层备份结束: $results"
