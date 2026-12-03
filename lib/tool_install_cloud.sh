#!/bin/bash
# 云盘 CLI 一键安装器：status | aliyunpan | bypy
# 由面板 /api/sys_tool?tool=installer 经白名单调用，仅允许这三个模式。
set -uo pipefail
LOG="/wechat/logs/cloud-install.log"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

status() {
  echo "=== 云盘 CLI 安装状态 ==="
  local a b
  a=$(command -v aliyunpan 2>/dev/null || true)
  b=$(command -v bypy 2>/dev/null || true)
  if [ -n "$a" ]; then
    echo "阿里云盘 CLI：已安装 ($a)"
    aliyunpan --version 2>/dev/null | head -1 || true
  else
    echo "阿里云盘 CLI：未安装（点页面上的「安装阿里云盘 CLI」文字）"
  fi
  if [ -n "$b" ]; then
    echo "百度网盘 CLI(bypy)：已安装 ($b)"
    bypy --version 2>/dev/null | head -1 || true
  else
    echo "百度网盘 CLI(bypy)：未安装（点页面上的「安装百度网盘 CLI」文字）"
  fi
}

aliyunpan_install() {
  if command -v aliyunpan >/dev/null 2>&1; then
    echo "阿里云盘 CLI 已安装：$(command -v aliyunpan)，无需重复安装。"
    return 0
  fi
  log "开始安装 aliyunpan CLI"
  local tmp="/tmp/aliyunpan-pkg.zip" dir="/tmp/aliyunpan-pkg"
  # 原 tickfh/aliyunpan 已迁移，正确仓库为 tickstep/aliyunpan；资产名带版本号。
  local asset="aliyunpan-v0.4.0-linux-amd64.zip"
  local base="https://github.com/tickstep/aliyunpan/releases/download/v0.4.0/$asset"
  echo "正在获取 aliyunpan 最新版本信息..."
  local latest
  latest=$(curl -fsSL --connect-timeout 8 --max-time 15 \
    https://api.github.com/repos/tickstep/aliyunpan/releases/latest 2>/dev/null \
    | python3 -c "import sys,json;d=json.load(sys.stdin);a=next((x for x in d.get('assets',[]) if x['name'].endswith('-linux-amd64.zip')),None);print(a['name']+' '+a['browser_download_url']) if a else ''" 2>/dev/null)
  if [ -n "$latest" ]; then
    asset=$(echo "$latest" | awk '{print $1}')
    base=$(echo "$latest" | awk '{print $2}')
    echo "最新版本：$asset"
  else
    echo "版本接口不可用，使用已知稳定版 v0.4.0"
  fi
  # 国内加速代理优先，最后回退 GitHub 直连
  local ok=0 p url label
  echo "正在下载 $asset（国内加速优先，最长 3 分钟）..."
  for p in https://gh-proxy.com/ https://ghfast.top/ https://ghproxy.net/ __DIRECT__; do
    if [ "$p" = "__DIRECT__" ]; then url="$base"; label="GitHub 直连";
    else url="${p}${base}"; label="$p"; fi
    echo "尝试下载源：$label"
    if curl -fSL --connect-timeout 10 --max-time 180 -o "$tmp" "$url" >>"$LOG" 2>&1 && [ -s "$tmp" ]; then
      ok=1; echo "下载成功：$label"; break
    fi
  done
  if [ "$ok" -ne 1 ]; then
    echo "❌ 所有下载源均失败。请手动下载 $base 中的 linux-amd64 包，取出 aliyunpan 放到 /usr/local/bin/aliyunpan 并 chmod +x。"
    log "aliyunpan 下载失败"
    return 1
  fi
  rm -rf "$dir"; mkdir -p "$dir"
  if command -v unzip >/dev/null 2>&1; then
    unzip -o "$tmp" -d "$dir" >>"$LOG" 2>&1
  else
    python3 -c "import zipfile;zipfile.ZipFile('$tmp').extractall('$dir')" >>"$LOG" 2>&1
  fi
  local bin
  bin=$(find "$dir" -type f -name 'aliyunpan*' -perm -u+x 2>/dev/null | head -1)
  [ -n "$bin" ] || bin=$(find "$dir" -type f -name 'aliyunpan' 2>/dev/null | head -1)
  if [ -z "$bin" ]; then
    echo "❌ 压缩包中未找到 aliyunpan 可执行文件，详见 $LOG"; log "aliyunpan 解压失败"; return 1
  fi
  install -m 755 "$bin" /usr/local/bin/aliyunpan || { echo "❌ 安装到 /usr/local/bin 失败（需 root）"; return 1; }
  rm -f "$tmp"; rm -rf "$dir"
  echo "✅ 阿里云盘 CLI 已安装：/usr/local/bin/aliyunpan"
  echo "下一步：SSH 执行 aliyunpan login，用手机阿里云盘 App 扫码登录；登录后回到本页点「测试连接」。"
  log "aliyunpan 安装成功"
  return 0
}

bypy_install() {
  if command -v bypy >/dev/null 2>&1; then
    echo "百度网盘 CLI(bypy) 已安装：$(command -v bypy)，无需重复安装。"
    return 0
  fi
  log "开始安装 bypy"
  echo "正在通过 pip3 安装 bypy..."
  if pip3 install -q -i https://pypi.tuna.tsinghua.edu.cn/simple bypy >>"$LOG" 2>&1 \
    || pip3 install -q -i https://pypi.tuna.tsinghua.edu.cn/simple --break-system-packages bypy >>"$LOG" 2>&1 \
    || pip3 install -q bypy >>"$LOG" 2>&1 \
    || pip3 install -q --break-system-packages bypy >>"$LOG" 2>&1; then
    echo "✅ 百度网盘 CLI(bypy) 已安装"
    echo "下一步：SSH 执行 bypy info，按提示打开链接用百度账号授权；授权后回到本页点「测试连接」。"
    log "bypy 安装成功"
    return 0
  fi
  echo "❌ 安装失败，详见 $LOG。可手动执行：pip3 install bypy --break-system-packages"
  log "bypy 安装失败"
  return 1
}

uninstall_cloud() {
  case "$1" in
    aliyunpan)
      rm -f /usr/local/bin/aliyunpan
      echo "✅ 阿里云盘 CLI 已卸载"
      log "aliyunpan 已卸载"
      ;;
    bypy)
      pip3 uninstall -y --break-system-packages bypy >>"$LOG" 2>&1 || true
      rm -f /usr/local/bin/bypy
      rm -rf /root/.bypy
      py_purelib=$(python3 -c 'import sysconfig;print(sysconfig.get_path("purelib"))' 2>/dev/null || true)
      if [ -n "$py_purelib" ]; then
        rm -rf "$py_purelib"/bypy "$py_purelib"/bypy-*.dist-info
      fi
      echo "✅ 百度网盘 CLI(bypy) 已卸载（含授权配置）"
      log "bypy 已卸载"
      ;;
  esac
}

case "${1:-status}" in
  status) status ;;
  aliyunpan) aliyunpan_install ;;
  bypy) bypy_install ;;
  uninstall_aliyunpan) uninstall_cloud aliyunpan ;;
  uninstall_bypy) uninstall_cloud bypy ;;
  *) echo "用法: $0 status | aliyunpan | bypy | uninstall_aliyunpan | uninstall_bypy"; exit 2 ;;
esac
