# 安卓客户端（WxPanel）设计与使用说明

面向「乾明 Linux 微信运维管理面板」的原生 Android 客户端。工程位于 `android/`，
包名 `com.qianming.wxpanel`，最低支持 Android 7.0（API 24），技术栈 Kotlin + Jetpack Compose + OkHttp。

## 一、交付物

| 内容 | 位置 |
| --- | --- |
| Android 工程（可直接命令行/Android Studio 打开） | `android/` |
| 可安装 APK（debug 签名） | `files/wxpanel-1.0.0-debug.apk` |
| 面板内下载入口（登录后） | 关于系统 → 系统简介 → 「安卓客户端：下载 APK」，或直接访问 `/api/app_download` |
| 面板「APP 打包」页（勾选功能模块 + 一键出包） | 左侧菜单「移动端 → APP 打包」，路径 `/appbuild` |
| 云端构建工作流（无需本机 SDK） | `.github/workflows/android.yml` |
| 面板移动端响应式样式 | `www/config/css/admin.css` 末尾「移动端适配」 |

## 二、首次启动：配置服务器地址

APP 首次打开进入「服务器配置」页，必须填写面板地址后才能登录：

- 支持 **域名**、**IPv4**、**IPv6（带方括号）**，可带端口：`wx.wl.gd.cn`、`192.168.1.10:8090`、`[fd00::1]:8090`
- 协议开关：**HTTPS**（默认，推荐）/ **HTTP**（内网明文，页面有风险提示）
- 输入无需写 `http://`，只填主机与端口即可；点「测试连接并保存」会先请求
  `GET /api/public_status` 探活，成功才落盘（DataStore），失败保留页面给出原因
- 地址保存在应用私有目录，可随时在「设置 → 更换服务器」修改

> 面板 API 只监听 `127.0.0.1:8090`，公网必须经 Caddy 反代（如 `https://wx.wl.gd.cn`）；
> 局域网直连需先把 8090 做端口转发/放行，否则 APP 会提示「无法连接服务器」。

## 三、页面与流程

```
启动 → 读取本地服务器地址
      ├─ 未配置 → 服务器配置页（填地址 + 探活 + 保存）
      └─ 已配置 → 登录页（密码 → 可选 TOTP 二次验证）
                    └─ 登录成功 → 主界面（底部导航，按打包勾选裁剪）
                                    ├─ 仪表盘：CPU/内存/磁盘进度、运行时长、负载、流量、服务状态、快捷入口
                                    ├─ 服务：运行环境各服务 启动/停止/重启/部署
                                    ├─ 更多：留痕、AI、备份、维权、Memos 等外链页（按勾选出现）
                                    └─ 设置：服务器、noVNC、RDP 信息、退出登录、版本信息
```

- 登录页密码框支持显隐切换，「保持登录」对应服务端长会话 Cookie
- 服务端返回 `mfa_triggered` 时切换到 6 位动态验证码（TOTP）页面，`phase1_token` 5 分钟有效
- 停止服务有二次确认弹窗；操作结果通过底部 Snackbar 提示，随后自动刷新服务列表

## 四、客户端调用的接口

| 方法 | 路径 | 用途 | 鉴权 |
| --- | --- | --- | --- |
| POST | `/login` | `phase=1`+`password`；`phase=2`+`phase1_token`+`totp_code` | 公开，限流与 5 次/5 分钟封禁 |
| GET | `/api/public_status` | 服务器探活（脱敏状态，仅布尔与名称） | 公开 |
| GET | `/api/monitor` | CPU / 内存 / 磁盘 / 负载 / 进程数 / 网络流量 | 会话 |
| GET | `/api/status` | 各系统服务运行状态 | 会话 |
| GET | `/api/runtime` | 运行环境服务列表（id/状态/端口/是否部署） | 会话 |
| POST | `/api/runtime` | `id` + `action=start\|stop\|restart\|deploy` | 会话 + CSRF |
| GET | `/api/rdp_info` | RDP 端口、登录用户、域名、IPv6 | 会话 |
| GET | `/vnc.html` | noVNC 桌面（由 Caddy 反代 8060） | 公开 |

请求约定：

- 会话：`Cookie: wxpanel_auth=...`（HttpOnly、SameSite=Strict，由 APP 手动保存与回放）
- CSRF：写请求必须带 `X-CSRF-Token`，值与 `csrf_token` Cookie 一致（double-submit）
- 错误码：`401 need_login`（会话失效）、`403 csrf_failed`、`429 rate_limited`（每 IP 120 次/分钟），
  APP 分别提示「登录已过期」「重新登录」「稍后再试」

## 五、安全设计

1. **不落库密码**：只持久化 Cookie 字符串，退出登录即清除；`/logout` 主动失效会话。
2. **CSRF 双提交**：客户端从 Cookie 提取令牌并注入请求头，满足服务端校验，不绕过任何后端策略。
3. **证书**：`network_security_config.xml` 同时信任系统 CA 与用户 CA，支持自建/自签证书；
   允许 http 明文仅为内网场景，公网务必用 HTTPS 域名。
4. **最小权限**：仅申请 `INTERNET` 与 `ACCESS_NETWORK_STATE`，不读相册/通讯录/定位。
5. **操作边界**：只调用面板白名单接口，服务启停由后端 `RUNTIME_SERVICES` 映射 unit，
   `wechat-api` 自身不允许在面板内停止。

## 六、安卓端如何用 VNC / RDP

| 方案 | 实现 | 优点 | 限制 |
| --- | --- | --- | --- |
| noVNC + 系统浏览器（当前默认） | APP 打开 `https://域名/vnc.html`，Caddy 把 `/vnc.html`、`/app/*`、`/websockify*` 反代到 8060 | 免装插件、复用面板现有证书与登录态、可多窗口 | 需要 WebSocket 端口经反代，公网带宽要求较高 |
| noVNC + 内嵌 WebView | 需开启 WebView 的 WebSocket/混合内容权限，易踩坑 | 无跳转 | 触摸/键盘映射差，不建议 |
| RDP 客户端 | 手机装「Microsoft Remote Desktop」，新建连接主机填 `域名:3389`（xrdp 已做 3389→13389 重定向；所在网络封 3389 时改用 `域名:8443`，两者都重定向到 xrdp） | 原生体验、剪贴板/多显示器 | 需放行 3389/8443；Linux 桌面 xrdp 不支持音频重定向 |
| Tailscale/WireGuard + 内网地址 | 手机加入同一虚拟内网，直连 `内网IP:8090 / 5901 / 3389` | 不暴露公网端口，最安全 | 需在手机与服务器同时安装组网工具 |

APP 中对应入口：「仪表盘 → 快捷入口」与「设置 → 远程桌面」，RDP 还提供地址复制与一键拉起远程桌面 APP。

## 七、如何构建 APK

### 0. 面板一键打包（推荐，无需本机工具链）

登录面板 → 左侧「移动端 → APP 打包」，勾选需要包含的内容模块，点「开始打包 APK」：

- 构建在服务器本机执行（便携 JDK 17 / Android SDK / Gradle 均在 `.toolchain/` 下），
  页面实时回显 Gradle 日志，完成后自动复制为 `files/wxpanel-<版本>-<时间>.apk`
- 产物可在该页或「关于系统 → 安卓客户端」下载（`/api/app_download` 取最新一个安装包）
- 勾选结果保存在 `config/app_build.json`，打包时以 `-PappFeatures=dashboard,services,...`
  传给 Gradle，生成 `BuildConfig.FEATURE_XXX` 开关；未勾选的模块不会出现在底部导航、
  「更多」与设置页（仪表盘为必选）
- 命令行等价写法：

```bash
gradle assembleDebug -PappFeatures=dashboard,services,novnc,memotrace
```

### 1. 本机命令行（无需 Android Studio）

依赖：JDK 17、Android SDK（platform 34 + build-tools 34.0.0）、Gradle 8.7。

```bash
export JAVA_HOME=/path/to/jdk-17
export ANDROID_HOME=/path/to/android-sdk
cd android
# 首次需写 local.properties：sdk.dir=/path/to/android-sdk
gradle assembleDebug          # 或 ./gradlew assembleDebug
# 产物：app/build/outputs/apk/debug/app-debug.apk
```

### 2. GitHub Actions 云构建

推送仓库后，在 Actions 里手动触发 `Build Android APK`（或向 `android/` 提交代码自动触发），
构建完成后在 Artifact 下载 `wxpanel-debug-apk`，无需本机安装任何 Android 工具链。

### 3. 正式签名

当前产物为 debug 签名，可直接安装自用。若要长期分发：

```bash
keytool -genkey -v -keystore wxpanel.jks -keyalg RSA -keysize 2048 -validity 36500 -alias wxpanel
```

在 `android/app/build.gradle.kts` 增加 `signingConfigs` 并在 `buildTypes.release` 引用后执行
`assembleRelease`；keystore 与密码务必不要提交到仓库。

## 八、常见问题

| 现象 | 处理 |
| --- | --- |
| 提示「无法连接服务器」 | 确认地址/端口可访问；公网需经 Caddy；内网确认端口转发；确认协议选对 |
| 提示「服务器要求跳转」 | 面板对 http 强制跳 https，把地址改为 `https://域名` |
| 登录返回「尝试过于频繁」 | 同一 IP 5 次失败封禁 5 分钟，等待提示的剩余秒数 |
| 提示 CSRF 校验失败 | 重新登录获取新的 `csrf_token`（APP 会自动重取，无需手动清缓存） |
| 自签证书连接失败 | 把 CA 证书装到系统「用户证书」，或在设置里改用受信任域名 |
| 服务列表为空 | 面板 `/api/runtime` 需要登录态，确认会话未过期后下拉刷新 |
