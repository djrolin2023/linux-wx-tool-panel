# 乾明 Linux 微信运维管理面板

<p align="center">
  <img src="www/logo.svg" width="120" alt="Logo">
</p>

<p align="center">
  <strong>乾明 Linux 微信运维管理面板（Qmlwxp）</strong><br>
  <sub>在 Linux 服务器上 7×24 运行微信，并提供浏览器远程桌面与 Web 运维面板</sub>
</p>

<p align="center">
  <a href="https://github.com/djrolin2023/linux-wx-tool-panel">GitHub</a> ·
  <a href="https://gitee.com/dj_rolin/linux-wx-tool-panel">Gitee</a>
</p>

本项目的目标是把微信客户端、虚拟桌面、远程访问、AI 网关、聊天记录分析和日常运维能力集中到一台 Linux 主机上，通过浏览器完成大部分管理操作，减少直接 SSH 维护的频率。

---

## 功能总览

| 模块 | 说明 |
|------|------|
| 仪表盘 | CPU、内存、磁盘、进程实时监控；服务状态卡片；可切换刷新频率 |
| 系统概况 | 展示系统、网络、微信版本、输入法、服务端点和后台服务状态 |
| 基础配置 | VNC 分辨率、日志保留、心跳间隔、面板密码、RDP 密码 |
| 安全中心 | 登录安全策略、二次验证（TOTP + 一次性恢复码）、短信 / 扫码 / Passkey 登录、找回密码 |
| 网络端口 | 查看局域网 / 公网 / IPv6 地址，管理 VNC、noVNC、DDNS 等端口 |
| 域名反代 | 基于 Caddy 的多域名反向代理与路径映射，自动生成配置并热重载 |
| SSL 证书 | 由 Caddy 自动申请和续期证书，面板只读展示证书信息 |
| 通知配置 | SMTP、Bark、Server 酱、钉钉、飞书、Telegram、爱语飞飞、短信宝 |
| DDNS | 集成 DDNS-Go，支持腾讯云、阿里云、Cloudflare 等服务商 |
| 小龙虾 AI | OpenClaw AI 网关，可为微信 / QQ 接入大模型对话 |
| 诊断工具 | 端口、进程、磁盘、内存、网络、日志、服务重启与输入法安装 |
| 留痕 | MemoTrace 聊天记录分析、词云、年度报告、多账号、微信 4.x 解密、按需启动 |
| 法律维权助手 | 劳动纠纷自测、渠道指引、证据梳理与常用文书生成 |
| Memos 笔记 | 轻量笔记与 AI 内容同步 |
| 备份管理 | 本地 / 异地双 TAB，配置备份、聊天记录备份、MemoTrace 备份、异地恢复 |
| 远程桌面 | x11vnc + noVNC + websockify，另可选 xrdp / RDP |
| 微信守护 | 心跳检测微信进程，掉线自动拉起 |

## 核心特性

- 微信原生客户端运行在 XFCE 虚拟桌面中，由 `wechat-heart` 定时检测并自动恢复。
- 浏览器通过 noVNC 操作桌面，无需额外客户端；也可启用 xrdp 走 3389。
- Web 面板为单页应用，除公开状态接口外，`/api/*` 均需登录。
- 登录安全支持密码 + 二次验证（TOTP）、一次性恢复码、短信验证码、微信扫码和 Passkey；登录入口按后台开关与账号绑定情况动态显示。
- 所有已登录写接口启用 CSRF 双提交校验，Cookie 在 HTTPS 下自动带 `Secure`。
- MemoTrace、OpenClaw 控制面统一经过面板登录鉴权；HTTP 访问强制 308 跳转 HTTPS。
- 对外入口统一由 Caddy 反向代理，自动 HTTPS；项目已不再使用 Nginx 作为主代理。
- OpenClaw 通过 `/chat` 暴露控制界面和 WebSocket，面板自身的 `/api/*` 不会被转发到 AI 网关。
- MemoTrace 仅支持微信 4.x 数据分析（SQLCipher 4 / 图片 V2），包括 protobuf 消息、图片 AES 解密和 wxgf 转 PNG；服务按需启动，进入留痕页自动拉起。
- 备份体系区分配置、聊天记录、MemoTrace 数据和异地包，恢复时按白名单覆盖，避免误伤运维脚本。

---

## 系统架构

```text
浏览器
  │
  ├─ https://域名/            配置面板与入口首页
  ├─ https://域名/vnc.html    noVNC 远程桌面
  ├─ https://域名/memotrace/  MemoTrace 留痕
  ├─ https://域名/chat        OpenClaw 控制界面与 WebSocket
  └─ https://域名/ddns/       DDNS-Go 管理
             │
             ▼
        Caddy 反向代理
        ├─ 自动 HTTPS / ACME 证书
        ├─ 路径分发
        └─ WebSocket 透传
             │
     ┌───────┼────────┬──────────┬──────────┐
     ▼       ▼        ▼          ▼          ▼
  面板 API  noVNC   MemoTrace  OpenClaw   DDNS-Go
   8090     8060      8091       18789     9876
     │
     ├─ 心跳守护 wechat-heart
     ├─ XFCE + x11vnc + 微信客户端
     ├─ 配置与状态文件
     └─ 多渠道通知
```

### 服务与端口

端口以 `/wechat/config/env.sh` 与 `/wechat/www/config/env.sh` 中的实际值为准；安装脚本默认值可能与当前部署不同。

| 服务 | 常见端口 | 作用 |
|------|----------|------|
| `wechat-api` | 8090 | 面板后端 API，仅监听本机，经 Caddy 对外暴露 |
| `wechat-vnc` | 5901 / 5991 | x11vnc 虚拟桌面 |
| `wechat-novnc` | 6080 / 8060 | noVNC + websockify |
| `wechat-heart` | — | 微信心跳守护 |
| `wechat-memotrace` | 8091 | MemoTrace 留痕服务（按需启动，不随开机自启） |
| `caddy` | 80 / 443 | 反向代理与自动 HTTPS |
| `ddns-go` | 9876 | 动态域名解析 |
| `openclaw-gateway` | 18789 | 小龙虾 AI 网关 |
| `xrdp` | 3389 | 可选 RDP 通道 |

### 常用命令

```bash
wechat          # 打开安装后运维菜单，wx 为简写

systemctl status wechat-api wechat-heart wechat-vnc wechat-novnc wechat-memotrace
systemctl status caddy openclaw-gateway ddns-go

systemctl restart wechat-api.service
systemctl restart wechat-memotrace.service
systemctl restart openclaw-gateway.service
systemctl reload caddy
```

修改后端 Python 文件后必须重启 `wechat-api.service`；修改前端 JS 后浏览器需要 `Ctrl+F5` 强刷缓存。

留痕服务默认不随开机启动：进入「留痕」页面会自动拉起，也可手动执行 `systemctl start/stop wechat-memotrace`。

### 质量检查

仓库内置 GitHub Actions（`.github/workflows/ci.yml`），在推送和 PR 时自动执行 Python 编译、JavaScript 语法、Shell 语法和敏感文件入库检查。本地可执行同样检查：

```bash
python3 -m compileall -q www/api www/memotrace/app www/memotrace/scripts
bash -n install.sh && for f in lib/*.sh; do bash -n "$f"; done
```

---

## 快速开始

### 环境要求

| 项目 | 最低 | 推荐 |
|------|------|------|
| 系统 | Debian 12 | Debian 12 |
| CPU | 2 核 | 4 核 |
| 内存 | 2 GB | 4 GB 以上 |
| 磁盘 | 10 GB | 20 GB 以上 |

### 一键部署（推荐）

无需先克隆仓库，在 Debian 12 上以 root 直接执行：

```bash
# GitHub（推荐）
bash <(curl -sSL https://raw.githubusercontent.com/djrolin2023/linux-wx-tool-panel/main/install.sh)

# Gitee 镜像（GitHub 访问不畅时）
bash <(curl -sSL https://gitee.com/dj_rolin/linux-wx-tool-panel/raw/main/install.sh)
```

或先下载再执行：

```bash
wget -O install.sh https://raw.githubusercontent.com/djrolin2023/linux-wx-tool-panel/main/install.sh && sudo bash install.sh
```

脚本会自动检测系统与包管理器，把源码拉取到 `/wechat`（GitHub 失败时自动切换 Gitee 镜像），随后进入交互式安装向导，完成依赖、微信客户端、虚拟桌面、VNC/noVNC、Caddy、DDNS、输入法、通知、OpenClaw 与 systemd 开机自启配置。

### 安装

```bash
git clone https://github.com/djrolin2023/linux-wx-tool-panel.git /wechat
cd /wechat
sudo bash install.sh
```

安装脚本会引导完成依赖安装、微信客户端、虚拟桌面、VNC/noVNC、Caddy、DDNS、输入法、通知、OpenClaw 和开机自启配置。

安装后输入 `wechat` 或 `wx` 可再次进入运维菜单。

### 访问地址

| 服务 | 地址 |
|------|------|
| 配置面板 | `https://你的域名/` |
| 远程桌面 | `https://你的域名/vnc.html` |
| 留痕 | `https://你的域名/memotrace/` |
| AI 管理 | `https://你的域名/chat` |
| DDNS 管理 | `https://你的域名/ddns/` |

默认面板账号为 `admin`，默认密码为 `admin123`。首次登录后请立即在“基础配置”中修改密码。

---

## 配置面板

### 仪表盘与系统概况

- 实时资源曲线与服务状态卡片。
- 展示系统、网络、微信版本、桌面环境和服务端点。
- 支持常用服务的启动、停止和重启。

### 服务配置

- 基础配置：VNC 分辨率、日志保留、心跳间隔、面板密码、RDP 密码。
- 安全中心：登录安全策略、二次验证（TOTP + 一次性恢复码）、短信 / 扫码 / Passkey 登录、找回密码。
- 网络端口：查看地址、调整服务端口、防火墙放行。
- 域名反代：维护 Caddy 路径映射，支持多域名。
- SSL 证书：证书信息只读展示，签发与续期由 Caddy 管理。
- 通知配置：渠道开关、模板变量和测试推送。
- DDNS：启停 DDNS-Go 并进入其管理界面。
- 输入法：安装 Fcitx5 或搜狗拼音，切换后需重启 VNC。

### 小龙虾 AI

- 管理 OpenClaw 网关、模型与微信 / QQ 机器人绑定。
- AI 控制界面通过 `/chat` 访问。
- 面板 API `/api/openclaw/*` 由 8090 自己处理，不会转发到 18789。

### 诊断工具

提供端口、进程、磁盘、内存、网络、服务日志检查和一键重启等工具。诊断结果以卡片化方式展示，便于快速判断状态。

### 留痕

- 好友 / 群聊统计、年度报告、词云、消息趋势。
- 多账号切换与数据导出。
- 仅支持微信 4.x（SQLCipher 4）数据库，图片按 V2 格式解密，支持 wxgf 预览。
- 按需启动：进入留痕页自动拉起服务，页面内可一键停止；平时不占用 CPU / 内存。
- 生成文件可在工具箱中执行清理。

### 法律维权助手与 Memos

- 法律维权助手提供劳动纠纷自测、投诉渠道指引和常用文书生成。
- Memos 页面用于笔记配置和 AI 内容同步。

---

## 备份管理

备份管理页分为“本地备份”和“异地备份”两个 TAB。

### 本地备份

- 配置备份：Fernet/AES 加密 `.bin` 包，密码至少 4 位，支持创建、下载、导入恢复、删除。
- 聊天记录备份：打包 `/wechat/files/` 为 `.zip`，支持下载、导入、恢复、删除；恢复前自动快照当前记录。
- MemoTrace 备份：打包留痕数据、数据库密钥和图片密钥，跳过可重建的解密缓存；使用专用恢复入口，不会清空聊天记录。
- 三个列表均支持复选框多选和批量删除。

配置备份包含面板配置、通知渠道、代理规则、SSL 证书、DDNS、OpenClaw 配置和密钥、图片密钥、Caddy 配置等；不包含面板密码哈希文件、微信原始数据库和大型导出数据。

### 异地备份

- 支持 `scp`、`rclone`、`WebDAV`、`阿里云盘`、`百度网盘`。
- 五种远程目录字段均为下拉框，浏览远程目录后自动填充可选项。
- 阿里云盘 / 百度网盘需先在网页端完成 CLI 安装与授权，授权成功后才显示“浏览远程目录”。
- 异地备份 TAB 提供“立即异地备份”：先保存配置，再生成本地自动备份并上传远程。
- 自动备份由 `/etc/cron.d/wechat-backup` 按配置时间执行。
- 异地备份包位于 `/wechat/backup/auto/`，命名形如 `wechat-config-YYYYMMDD-HHMMSS.tar.gz(.gpg)`。
- 异地恢复需输入 `RESTORE:文件名` 令牌；恢复前快照到 `/wechat/backup/remote_restore_before_*`，只按白名单覆盖配置与状态文件。
- 异地列表支持刷新、拉取到本机、恢复、多选删除。

限制：

- 异地包不包含微信原始数据库和大型 MemoTrace 导出媒体。
- 恢复不会覆盖运维脚本，恢复后建议重启相关服务。
- 聊天记录 `.zip` 备份不加密，请妥善保管下载文件。
- WebDAV 密码、GPG 口令等字段在面板中掩码显示，保存后仅 root 可读。

---

## 安全说明

- 面板密码使用 PBKDF2-HMAC-SHA256 单向哈希存储。
- 会话 Cookie 使用签名校验，带 `HttpOnly` 和 `SameSite=Strict`；在 HTTPS 部署中应确保浏览器仅通过 HTTPS 访问。
- 同一 IP 连续登录失败会触发临时锁定。
- 对外流量由 Caddy 处理 HTTPS，ACME 自动签发和续期证书。
- 以下文件包含密钥或运行态数据，不应提交或对外暴露：`config/env.sh`、`www/config/env.sh`、`www/config/.panel_passwd`、`www/config/notify_channels.json`、`www/memotrace/db_key.txt`、`www/memotrace/all_keys.json`、`image_aes_key.txt`、`ssl/`、`backup/`、`logs/`、`program/openclaw/`。
- OpenClaw 数据目录不要放在静态 Web 根目录下。

注意：项目存在新旧两处 env 口径。Shell 脚本主要读取 `/wechat/config/env.sh`，面板 Python 模块读取 `/wechat/www/config/env.sh`。迁移或恢复时请检查两处配置是否一致，并务必保留 `/wechat/config/env.sh`。

---

## 项目结构

```text
/wechat/
├── install.sh                一键安装脚本
├── build_iso.sh              Live ISO 构建
├── convert_to_vm.sh          ISO 转虚拟机磁盘
├── config/                   Shell 侧配置，env.sh 为关键文件
├── lib/                      运维脚本：心跳、备份、工具安装、清理等
├── templates/                systemd 服务模板
├── www/
│   ├── api/                  面板后端 API 模块
│   ├── config/               面板前端单页应用与静态资源
│   ├── memotrace/            MemoTrace 服务运行目录
│   ├── index.html            入口首页
│   └── logo.svg              Logo
├── app/                      MemoTrace 数据分析与数据库模块
├── program/                  第三方运行环境：微信、noVNC、搜狗拼音、OpenClaw
├── ddns-go/                  DDNS-Go 配置
├── plugins/                  扩展插件目录
├── tools/                    辅助工具
├── vm-images/                虚拟机镜像产物
├── vnc/                      VNC 配置
├── shurufa/                  输入法安装资源
├── package/                  安装包缓存
├── backup/                   本地备份产物
├── files/                    微信聊天数据文件
├── logs/                     运行日志
├── ssl/                      SSL 证书
└── image_aes_key.txt         微信 4.x 图片 AES 密钥（运行时生成）
```

## 技术栈

| 层次 | 技术 |
|------|------|
| Web 后端 | Python 3 标准库 `http.server` |
| Web 前端 | 原生 HTML / CSS / JavaScript，ECharts |
| 反向代理 | Caddy，自动 HTTPS |
| 远程桌面 | x11vnc + noVNC + websockify，可选 xrdp |
| 桌面环境 | XFCE4 |
| 微信客户端 | WeChat Linux x86_64 |
| AI 网关 | OpenClaw |
| 聊天分析 | MemoTrace |
| 动态域名 | DDNS-Go |
| 配置加密 | Fernet / PBKDF2-HMAC-SHA256 |
| 打包 | SquashFS + GRUB2 + xorriso |

---

## 接口说明

- 面板接口统一为 `/api/*`，除公开状态接口外均需登录。
- OpenClaw 网关只暴露 `/chat` 和健康检查，不提供面板业务 API。
- 常用后端模块位于 `www/api/`，前端通过 `www/config/js/` 调用。
- 页面 section 路由包括 `services`、`network`、`domain`、`ssl`、`notify`、`ddns`、`openclaw`、`diagnostic`、`memotrace`、`backup`、`legal`、`memos`、`about`。

## 常见问题

### 面板打开后看到旧页面

前端资源带版本参数，升级后执行浏览器 `Ctrl+F5`，并确认 `www/config/config.html` 中的 JS 版本号已更新。

### noVNC 显示空白或窗口消失

检查 `VNC_PORT` 是否一致。`wechat-novnc.service`、`wechat-heart.service` 都依赖 `/wechat/config/env.sh`；若端口和显示号不一致，微信可能被拉起到 `:1` 而 noVNC 仍连接 `:91`。恢复 `env.sh` 后统一重启 VNC、noVNC 和心跳服务。

### 后端改了但页面行为没变

修改 `www/api/*.py` 后需要执行：

```bash
systemctl restart wechat-api.service
```

修改 MemoTrace 后端后需要：

```bash
systemctl restart wechat-memotrace.service
```

### 异地备份授权后仍看不到浏览按钮

确认网页授权确实完成。阿里云盘可通过 `aliyunpan who` 验证，百度网盘授权信息位于 `~/.bypy/bypy.setting.json`。授权成功后重新打开备份管理页。

### 证书或域名不生效

证书由 Caddy 自动管理，请确认公网 80/443 可达，尤其是 IPv6 环境下的 AAAA 解析和入站放行。不要在面板中恢复使用 Nginx 的旧代理配置。

---

## 许可与作者

MIT License

乾明工作室 — 

GitHub：https://github.com/djrolin2023/linux-wx-tool-panel

Gitee：https://gitee.com/dj_rolin/linux-wx-tool-panel
