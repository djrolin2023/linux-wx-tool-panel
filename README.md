# 乾明Linux微信运维管理面板

<p align="center">
  <img src="www/logo.svg" width="120" alt="Logo">
</p>

<p align="center">
  <strong>乾明Linux微信运维管理面板（Qmlwxp）</strong><br>
  <sub>Qianming Linux WeChat Operation and Maintenance Management Panel</sub>
</p>

<p align="center">
  <strong>在 Linux 服务器上 7×24 小时运行微信，浏览器远程桌面 + Web 运维面板一站式管理</strong>
</p>

<p align="center">
  <a href="https://github.com/djrolin2023/linux-wx-tool-panel" target="_blank" rel="noopener noreferrer">
    <img src="https://img.shields.io/badge/GitHub-linux--wx--tool--panel-07C160?logo=github&style=flat-square" alt="GitHub">
  </a>
  <a href="https://wanglin.gd.cn" target="_blank" rel="noopener noreferrer">
    <img src="https://img.shields.io/badge/官网-wanglin.gd.cn-07C160?style=flat-square" alt="官网">
  </a>
</p>

<p align="center">
  <a href="#功能总览">功能总览</a> •
  <a href="#核心特性">核心特性</a> •
  <a href="#系统架构">系统架构</a> •
  <a href="#安全机制与登录">安全机制与登录</a> •
  <a href="#快速开始">快速开始</a> •
  <a href="#配置面板">配置面板</a> •
  <a href="#部署方式">部署方式</a>
</p>

---

## 功能总览

| 模块 | 说明 |
|------|------|
| 🖥️ **仪表盘** | 实时监控 CPU / 内存 / 磁盘 / 进程等资源，ECharts 可视化图表，刷新频率 2s~60s 可调节；系统服务卡片展示 PID / 进程 / 启动时间 / 运行时间 |
| 📋 **系统概况** | 集中展示 VNC / noVNC / Caddy / DDNS-Go / OpenClaw 等后台服务运行状态，支持一键启动 / 停止 / 重启 |
| ⚙️ **基础配置** | VNC 分辨率、日志保留天数、心跳检测间隔、面板管理密码修改、RDP 远程桌面密码 |
| 🌐 **网络端口** | 端口转发管理，局域网 / 公网 / IPv6 地址展示，一键防火墙放行 |
| 🔗 **域名反代** | 基于 Caddy 的多域名反向代理，独立子域名、路径映射、请求头自定义，自动生成配置并热重载 |
| 🔒 **SSL 证书** | 由 Caddy 自动申请 / 续期 Let's Encrypt 证书，证书信息只读展示与到期提醒 |
| 📢 **通知配置** | 邮件(SMTP) / Bark / Server 酱 / 钉钉机器人 / 飞书 Webhook / Telegram Bot / 爱语飞飞 / 短信宝 多渠道告警，模板变量 + 频率限制 |
| 🌍 **DDNS** | 集成 DDNS-Go，支持腾讯云 / 阿里云 / Cloudflare 等，自动同步 IPv4 / IPv6 |
| 🦞 **小龙虾 AI** | OpenClaw 智能体，为微信接入 AI 对话；支持 DeepSeek / 通义千问 / OpenAI / OpenRouter 等模型，微信 / QQ 机器人集成 |
| 🛠️ **诊断工具** | 输入法安装、防火墙 / 端口 / 进程 / 磁盘 / 内存检查、各服务日志查看、一键重启所有服务（共 14 个诊断命令）|
| 💬 **留痕** | MemoTrace 微信聊天记录分析：好友 / 群聊分析、年度报告、词云、统计图表、数据导出、多账号切换、加密库解密（含 4.x 图片/视频 wxgf 解密） |
| 💾 **备份管理** | AES 加密全量备份恢复：面板配置 / 通知渠道 / API Key / SSL 证书 / AI 密钥 / 微信聊天记录 / Caddy 反代配置 |
| 🖥️ **浏览器远程桌面** | 基于 x11vnc + noVNC + websockify，浏览器直接访问 Linux 桌面，支持中文输入法；另支持 xrdp（RDP）远程登录 |
| 💬 **微信 7×24 在线** | 原生 Linux 微信 + 心跳守护，掉线自动重启 |
| 🎨 **主题切换** | 深色 / 浅色 / 跟随系统，服务端持久化，跨域名与刷新保持 |
| 📚 **法律维权助手** | 劳动纠纷自测向导（仲裁/法援资格判定、社保公积金投诉渠道、欠薪线索反映平台入口、文书生成与证据梳理）|

## 核心特性

- **浏览器远程桌面**：基于 x11vnc + noVNC + websockify，浏览器直接访问 Linux 桌面，无需客户端；另提供 xrdp（RDP 3389）登录通道，可选独立密码。
- **微信 7×24 在线**：原生 Linux 微信 + 心跳守护（30 秒轮询），掉线自动拉起。
- **Web 配置面板**：移动端适配的响应式面板，密码登录 + 签名 Cookie 会话（默认 8 小时，勾选「记住我」可延长至 30 天），一站式管理所有配置。
- **安全登录机制**：面板密码以 PBKDF2-HMAC-SHA256 单向哈希存储（不存明文）；登录会话 Cookie 经 HMAC 签名并标记为 `HttpOnly; SameSite=Strict; Secure`；同一 IP 连续 5 次失败锁定 5 分钟，防御暴力破解。
- **实时系统监控**：CPU / 内存 / 磁盘 / 进程图表，最高 1 秒级刷新，近 60 个采样点趋势曲线；系统服务卡片展示 PID / 进程 / 启动时间 / 运行时间。
- **智能通知推送**：8 大类事件（微信掉线、自动重启、CPU / 内存 / 磁盘告警、SSL 到期、密码修改），20+ 模板变量，独立频率限制防刷屏。
- **多域名反向代理**：每个服务可绑定独立域名，由 Caddy 自动生成配置并热重载（已替代 Nginx）。
- **SSL 证书管理**：由 Caddy 自动申请 / 续期 Let's Encrypt 证书，面板只读展示与到期提醒。
- **DDNS 动态域名**：集成 DDNS-Go，支持 IPv4 / IPv6。
- **中文输入法**：一键安装 Fcitx5 / 搜狗拼音。
- **AI 智能体（小龙虾）**：为微信 / QQ 接入大模型对话能力，支持多家模型后端与免费模型。
- **聊天记录分析（留痕）**：MemoTrace 深度分析微信聊天数据，生成词云、年度报告与统计图表；支持微信 4.x 加密库与图片/视频（含 wxgf 封装）解密。
- **配置备份**：AES（Fernet）加密备份，支持导出 / 导入恢复，含聊天记录与 Caddy 反代配置。

## 系统架构

面板由统一的 **Caddy 反向代理** 入口对外提供服务，按路径将请求分发到不同的内部服务。所有 Web 管理流量均经 Caddy 终止 SSL（ACME 自动证书）后转发至后端 API（Python3 `http.server`，监听 8090）。

```
┌─────────────────────────────────────────────────┐
│                    浏览器                        │
│  ┌──────────┐  ┌──────────┐  ┌──────────────┐  │
│  │ 入口首页  │  │ 配置面板  │  │ noVNC 远程桌面 │  │
│  │ :80/     │  │ :8090    │  │ :8060/vnc    │  │
│  └────┬─────┘  └────┬─────┘  └──────┬───────┘  │
└───────┼─────────────┼───────────────┼───────────┘
        │             │               │
   ┌────▼─────────────▼───────────────▼───────────┐
   │              Caddy 反向代理                    │
   │   自动生成多域名 server 块（替代 Nginx）      │
   │   SSL 终止（ACME 自动）/ WebSocket 代理       │
   └────┬─────────────┬───────────────┬───────────┘
        │             │               │
   ┌────▼────┐  ┌─────▼──────┐  ┌────▼──────────┐
   │ 入口页  │  │ API 后端   │  │  noVNC 代理    │
   │ (静态)  │  │ Python3    │  │ websockify    │
   │         │  │ :8090      │  │ :8060         │
   └─────────┘  └─────┬──────┘  └────┬──────────┘
                      │               │
          ┌───────────┼───────────────┼───────────┐
          │           │               │           │
     ┌────▼────┐ ┌───▼────┐  ┌────▼──────────┐ │
     │ 心跳监控 │ │配置存储 │  │ x11vnc        │ │
     │ wechat   │ │env.sh  │  │ :5991         │ │
     │ -heart   │ │proxy.  │  │  ┌────────┐  │ │
     │ 30s轮询  │ │json    │  │  │ XFCE桌面│  │ │
     └─────────┘ └────────┘  │  │ 微信客户端│  │ │
          │                   │  └────────┘  │ │
          │  掉线自动重启     │              │ │
          └──────────────────►└──────────────┘ │
                              ┌──────▼──────┐   │
                              │ OpenClaw AI │   │
                              │ :18789      │   │
                              └─────────────┘   │
                              ┌──────▼──────┐   │
                              │ DDNS-Go     │   │
                              │ :9876       │   │
                              └─────────────┘   │
          ┌─────────────────────────────────────┘
          │
     ┌────▼─────┐
     │ 多渠道通知 │  微信掉线 / CPU爆满 / 磁盘告警 /
     │ 邮件/Bark/ │  SSL到期 / 密码修改 等事件推送
     │ 钉钉/飞书/ │
     │ TG/爱语飞飞│
     └──────────┘
```

### 系统服务总览

| 服务 | 端口 | 作用 |
|------|------|------|
| `wechat-api` | 8090 | 面板后端 API（Python3 `http.server`，处理所有 `/api/*` 请求） |
| `wechat-vnc` | 5991 | x11vnc 虚拟桌面服务（显示 :91） |
| `wechat-novnc` | 8060 | noVNC + websockify Web 远程桌面入口 |
| `wechat-heart` | — | 心跳守护（30s 轮询微信在线状态，掉线自动拉起） |
| `wechat-memotrace` | 8091 | MemoTrace 留痕聊天分析服务 |
| `caddy` | 80/443 | 反向代理 + 自动 HTTPS（替代 Nginx） |
| `ddns-go` | 9876 | 动态域名解析 |
| `openclaw-gateway` | 18789 | 小龙虾 AI 智能体网关 |
| `xrdp`（可选） | 3389 | RDP 远程桌面登录通道 |

### 数据存储

| 路径 | 内容 |
|------|------|
| `/wechat/config/env.sh` | 运行时环境变量（VNC 端口、面板密码哈希、各服务开关等），面板配置源 |
| `/wechat/config/proxy.json` | 反向代理规则 |
| `/wechat/config/config.json` | 主配置文件 |
| `/wechat/config/backups/` | 加密配置备份 |
| `/wechat/program/` | 微信客户端、noVNC、搜狗拼音、OpenClaw 数据目录 |
| `/wechat/ssl/` | SSL 证书存储 |
| `/wechat/logs/` | 各服务运行日志 |

## 安全机制与登录

### 登录页面

配置面板（`config.html` 单页应用）受密码保护。访问面板任意页面时，若会话无效会跳转至登录页：

- **账号固定为 `admin`**，仅需输入面板管理密码。
- 提供 **「记住我」** 勾选项：勾选后会话有效期延长至 30 天，否则为 8 小时。
- 登录成功后通过 Cookie 维持会话，浏览器关闭或超时后需重新登录；点击「退出登录」即时失效。
- 安装完成后**默认面板密码为 `admin123`**，系统会提示首次登录后立即修改（基础配置 → 面板密码修改）。

### 安全设计要点

| 机制 | 说明 |
|------|------|
| **密码哈希存储** | 面板密码以 `PBKDF2-HMAC-SHA256`（48 万次迭代）单向哈希存储，文件权限 `0600`，磁盘上**不保存明文**；旧明文存储会在首次登录成功后自动升级为哈希 |
| **签名会话 Cookie** | 会话 Cookie `wxpanel_auth` 含 HMAC-SHA256 签名（基于密码哈希与时间戳），服务器校验签名与有效期，**无法伪造** |
| **HttpOnly + Secure + SameSite** | Cookie 标记为 `HttpOnly`（防 JS 读取）、`Secure`（仅 HTTPS 传输）、`SameSite=Strict`（防御 CSRF） |
| **暴力破解防护** | 同一 IP 连续 **5 次**登录失败后锁定 **5 分钟**（HTTP 429），有效遏制密码爆破 |
| **HTTPS 全程加密** | 经 Caddy 自动签发 Let's Encrypt 证书，所有管理流量强制 HTTPS，密码与 Cookie 不裸奔 |
| **独立 RDP 密码** | 若启用 xrdp 远程桌面，其登录密码与面板密码、VNC 直连密码相互独立，可分别设置 |

> ⚠️ 安全建议：部署后务必修改默认密码 `admin123`；若通过公网访问，请确认 Caddy 已正确签发 HTTPS 证书；不要将 OpenClaw 数据目录或含密钥的文件暴露于静态 Web 根目录。

## 快速开始

### 环境要求

| 项目 | 最低配置 | 推荐配置 |
|------|----------|----------|
| CPU | 2 核 | 4 核 |
| 内存 | 2 GB | 4 GB+ |
| 磁盘 | 10 GB | 20 GB+ |
| 系统 | Debian 12 | Debian 12 |

### 一键安装

```bash
git clone https://github.com/djrolin2023/linux-wx-panel.git /wechat
cd /wechat
sudo bash install.sh
```

安装流程将引导你完成：
1. 系统依赖安装（x11vnc, XFCE, Python3, Caddy 等）
2. 微信客户端安装
3. VNC / noVNC 配置
4. 域名与反向代理设置
5. SSL 证书管理（Caddy 自动）
6. DDNS-Go 动态域名
7. 输入法配置
8. 通知系统配置
9. OpenClaw 小龙虾 AI 智能体
10. 心跳监控与开机自启

### 访问地址

安装完成后：

| 服务 | 地址 | 说明 |
|------|------|------|
| 入口首页 | `https://你的域名` | 快捷入口导航（Caddy 自动 HTTPS） |
| 远程桌面 | `https://你的域名/vnc.html` | noVNC 浏览器桌面 |
| 配置面板 | `https://你的域名/` | Web 管理面板（:8090，需密码登录） |
| 留痕 | `https://你的域名/memotrace/` | MemoTrace 聊天分析（:8091） |
| AI 管理面板 | `https://你的域名/chat` | OpenClaw 小龙虾对话管理（:18789） |
| DDNS 管理 | `https://你的域名/ddns/` | DDNS-Go 域名管理（:9876） |

默认面板密码：`admin123`（首次登录后请立即修改）

## 配置面板

### 仪表盘（Dashboard）

- **CPU / 内存 / 磁盘 / 进程** 实时使用率，仪表卡片 + 历史曲线图（ECharts）
- 支持 2 秒 / 5 秒 / 10 秒 / 30 秒 / 1 分钟 多档刷新频率
- 折线图展示近 60 个采样点的资源变化趋势
- 点击指标卡片可查看详细统计信息
- **系统服务卡片**：展示每个后台服务的运行状态，并附带 PID / 进程名 / 启动时间 / 运行时间；点击「详情」弹出详情面板
- 留痕总览：实时展示总消息数、联系人数量、活跃联系人 TOP5（竖向柱状图）等，数据来自后台

### 系统概况（Overview）

- 操作系统、架构、微信版本、桌面环境、远程桌面、输入法等基础信息
- 域名 & 网络、通知配置、服务端点、后台服务运行状态一览
- 支持对 VNC / noVNC / Caddy / DDNS-Go / OpenClaw 等服务一键启停重启

### 基础配置（Basic）

- VNC 分辨率设置（1080P / 768P / 自适应）
- 心跳检测间隔调整
- 日志保留天数
- 面板密码修改（修改后立即生效，旧会话需重新登录）
- RDP（xrdp）远程桌面密码设置

### 网络端口（Network）

- VNC 服务端口（默认 5991）
- noVNC Web 端口（默认 8060）
- RDP 端口（默认 3389，可选启用）
- 实时显示局域网 IP、公网 IP、IPv6
- 一键防火墙放行

### 域名反代（Domain）

- 支持**多域名**绑定（逗号分隔）
- 每个服务可分配**独立子域名**
- 可视化代理规则表格，启用/禁用即时生效
- 自动生成 **Caddy** 配置并热重载（已替代 Nginx）

### SSL 证书（SSL）

- 由 **Caddy** 通过 ACME 自动申请 / 续期 Let's Encrypt 证书（双栈 IPv6 优先）
- 面板只读展示证书信息：域名、颁发者、到期时间、指纹
- SSL 到期自动提醒（已由 Caddy 接管，不再需要手动签发/上传）

### 通知配置（Notify）

支持以下推送渠道（可多选并独立配置）：

- **邮件（SMTP）**
- **Bark**
- **Server 酱**
- **钉钉机器人**
- **飞书 Webhook**
- **Telegram Bot**
- **爱语飞飞（微信公众号）**
- **短信宝**

- 8 种事件类型，每种独立模板
- 频率限制防刷屏（每类独立可调）
- 支持 `{机器名}` `{当前时间}` `{cpu_percent}` `{memory_total}` 等 20+ 个模板变量

### DDNS 管理（DDNS）

- 一键开启 DDNS-Go
- 内嵌 DDNS-Go 管理面板入口
- 域名自动同步到 DDNS IPv4 / IPv6 地址列表
- 支持腾讯云 / 阿里云 / Cloudflare 等多家 DNS 服务商

### 小龙虾 AI（OpenClaw）

- AI 智能体管理，为微信 / QQ 接入智能对话能力
- 模型服务商：DeepSeek（推荐·便宜）/ 通义千问 / OpenAI / OpenRouter / OpenRouter 免费模型
- 微信 ClawBot 绑定、QQ 机器人集成
- 免费 AI 模型列表获取、API Key 可见性切换、配置重置
- AI 管理面板入口：`/chat`

### 诊断工具（Tools）

内置 14 个诊断命令：
- 防火墙放行、端口检查、进程检查
- 磁盘检查、内存检查、网络连通性
- VNC / 微信 / 心跳 / noVNC 日志查看
- 中文输入法安装（Fcitx5 / 搜狗拼音）
- 一键重启所有服务

### 留痕（MemoTrace）

- 微信聊天记录深度分析（基于 MemoTrace）
- 好友级 / 群聊级数据分析、年度报告生成
- 词云可视化、消息统计图表
- 数据导出（含媒体文件离线打包）
- 多账号切换、加密数据库密钥解密
- 支持 **微信 4.x（xwechat）**：消息 protobuf 解析、图片 AES 解密、视频明文提取、wxgf 封装照片转 PNG 预览

### 法律维权助手（Legal）

- 劳动纠纷自测向导：按「与单位关系 + 争议类型 + 申请人身份」自动判定能否申请**劳动仲裁**与**法律援助**
- 法援资格依据《法律援助法》第31/42条自动区分：进城务工人员讨薪 / 工伤等免核查经济困难，其余需经济困难审查
- 社保 / 公积金未缴投诉渠道指引（税务 / 社保中心 / 公积金中心 / 劳动监察）
- **全国根治欠薪线索反映平台**入口（人社部微信公众号 → 人社服务 → 根治欠薪）
- 一键生成劳动仲裁申请书、被迫解除劳动合同通知书、劳动保障监察投诉书、法律援助申请表等文书
- 微信聊天记录证据梳理（接入小龙虾 AI）

### 备份管理（Backup）

- AES（Fernet）加密备份，密码保护
- 备份范围：基础配置、代理规则、通知模板、SSL 证书、DDNS 配置、AI 密钥、微信聊天记录、**Caddy 反代配置**
- 支持 **创建 / 下载 / 导入恢复 / 删除** 操作
- 导入恢复时自动解密并覆盖所有配置

## 输入法

内置中文输入法管理，支持：

- **Fcitx5 拼音** — 轻量开源，Google 拼音引擎，支持模糊音
- **搜狗拼音** — 词库丰富，智能联想

安装后需重启 VNC 服务生效。在远程桌面中按 `Ctrl+空格` 切换中文输入。

## 心跳监控

`wechat-heart` 服务 30 秒轮询：

| 监控项 | 机制 |
|--------|------|
| 微信在线 | `pgrep` 检测 → 掉线自动拉起 |
| CPU 使用率 | 超过阈值（默认 90%）→ 推送告警 |
| 内存使用率 | 超过阈值（默认 90%）→ 推送告警 |
| 磁盘使用率 | 超过阈值（默认 90%）→ 推送告警 |
| SSL 证书 | 由 Caddy 每日检查 → 30 天内到期推送提醒 |

## 部署方式

### 方式一：在现有 Debian 12 上安装

```bash
sudo bash install.sh
```

### 方式二：构建 Live ISO

将当前运行的系统打包为可启动 ISO，烧录到 U 盘或用于虚拟机：

```bash
bash build_iso.sh
```

生成的 `wechat-system.iso` 包含完整的运行环境，首次启动有安全配置向导（设置 root / VNC / 面板密码）。

### 方式三：转换为虚拟机磁盘镜像

```bash
bash convert_to_vm.sh
```

生成 raw 格式磁盘镜像，可用于 VMware / VirtualBox / Hyper-V。

## 项目结构

```
/wechat/
├── install.sh              # 一键安装脚本
├── build_iso.sh            # Live ISO 构建
├── convert_to_vm.sh        # ISO → VM 磁盘转换
├── config/
│   ├── api.py              # 配置面板后端 API（Python3 http.server）
│   ├── config.html         # 配置面板前端（单页应用，含登录页）
│   ├── env.sh              # 运行时环境变量（密码哈希、端口、服务开关）
│   ├── proxy.json          # 反向代理规则
│   ├── config.json         # 主配置文件
│   ├── notify_templates.json  # 通知模板
│   └── backups/            # 加密配置备份
├── lib/
│   ├── heartbeat.sh        # 心跳监控守护进程
│   ├── utils.sh            # 工具函数（VNC/noVNC/微信控制）
│   ├── constants.sh        # 常量定义
│   ├── detect_os.sh        # 操作系统检测
│   ├── ui.sh               # 终端 UI 组件
│   └── shurufa.sh          # 输入法安装
├── www/
│   ├── index.html          # 入口导航首页
│   ├── logo.svg            # Logo
│   ├── config/             # 配置面板前端资源（含 legal 法律维权助手）
│   └── memotrace/          # MemoTrace 留痕服务（:8091）
├── program/
│   ├── wechat/             # 微信客户端
│   ├── noVNC/              # noVNC Web 客户端
│   ├── sogoupinyin/        # 搜狗拼音
│   └── openclaw/           # OpenClaw 数据目录
├── noVNC/                  # noVNC 配置
├── vnc/                    # VNC 配置文件
├── shurufa/                # 输入法安装脚本
├── ddns-go/                # DDNS-GO 配置
├── ssl/                    # SSL 证书存储
├── logs/                   # 运行日志
├── files/                  # 微信文件
├── package/                # 微信安装包
├── backups/                # 数据备份
├── downloads/              # 下载目录
└── image_aes_key.txt       # 微信 4.x 图片 AES 密钥（运行时）
```

## 技术栈

| 组件 | 技术 |
|------|------|
| Web 后端 | Python3 `http.server`（标准库，无第三方框架） |
| Web 前端 | 原生 HTML/CSS/JS + ECharts |
| 反向代理 | Caddy（替代 Nginx，ACME 自动证书） |
| 远程桌面 | x11vnc + noVNC + websockify（可选 xrdp/RDP） |
| 桌面环境 | XFCE4 |
| 微信客户端 | WeChat Linux (x86_64) |
| 中文输入法 | Fcitx5 / 搜狗拼音 |
| 消息推送 | 邮件 / Bark / Server酱 / 钉钉 / 飞书 / Telegram / 爱语飞飞 / 短信宝 |
| 动态域名 | DDNS-Go |
| AI 智能体 | OpenClaw |
| 聊天分析 | MemoTrace + PyEcharts |
| 配置加密 | AES (PBKDF2 + Fernet) |
| 密码存储 | PBKDF2-HMAC-SHA256（480k 迭代） |
| 系统监控 | Bash + Python3 |
| 打包部署 | SquashFS + GRUB2 + xorriso |

## License

MIT License

## 项目信息

| 项目 | 内容 |
|------|------|
| 中文名 | 乾明Linux微信运维管理面板 |
| 英文名 | Qianming Linux WeChat Operation and Maintenance Management Panel |
| 英文缩写 | Qmlwxp |
| 作者 | 乾明 |
| 工作室 | 乾明工作室 |
| 网址 | [https://wanglin.gd.cn](https://wanglin.gd.cn) |
| GitHub | [https://github.com/djrolin2023/linux-wx-panel](https://github.com/djrolin2023/linux-wx-panel) |

## 作者

**乾明工作室** — [https://wanglin.gd.cn](https://wanglin.gd.cn)

QQ：139606886

---

<p align="center">
  <sub>让 Linux 微信真正实现 7×24 无人值守运行</sub>
</p>
