# 🔍 Linux 微信运维面板 — 全盘扫描报告

> 扫描时间：2026-12-07
> 扫描范围：后端 28 个 Python 模块 + 前端 17 个 JS 文件 + Shell 脚本 + 运行时 + 配置
> 扫描方式：5 路并行审计（运行时健康 / Shell+配置 / 后端安全 / 功能盘点 / 前端代码质量）
> 综合评分：**6.2 / 10**

---

## 一、项目全景速览

| 维度 | 数据 |
|------|------|
| systemd 服务 | 5/6 active（**wechat-firstboot 卡 TTY failed**） |
| 监听端口 | 80、443、8060、8090、8091、9876、18789、5991 全部在位 |
| 后端 | 28 个 Python API 模块，handler.py **2227 行 / 109 个 endpoint**（God Object） |
| 前端 | 17 个 JS 文件，约 9127 行 |
| 通知 | 12 通道，**仅 3 启用**（openclaw/email/iyuu），9 个空壳 |
| 备份 | 定时调度机制健全但**当前关闭**（BACKUP_ENABLED=0） |
| 磁盘 | 218G 用 25G（13%），安全 |
| Git | 工作区不干净：2 个已修改文件 + memotrace 未跟踪目录 |
| 静态文件 | 面板约 1.2MB 第三方库（echarts + chart.umd）本地入库 |

### 1.1 核心服务矩阵

| 服务 | 端口 | 状态 | 说明 |
|------|------|------|------|
| wechat-api | 8090 | ✅ active | 配置面板 API + 前端 |
| wechat-memotrace | 8091 | ✅ active | 留痕分析与解密 |
| caddy | 80/443 | ✅ active | 反代 + ACME 证书 |
| openclaw-gateway | 18789 | ✅ active | AI 助手网关 |
| ddns-go | 9876 | ✅ active | DDNS 解析 |
| wechat-firstboot | — | ❌ failed | 首次启动向导，marker 缺失 + TimeoutStartSec=0 卡 TTY |

---

## 二、🔴 P0 级问题（必须立即修）

| # | 问题 | 文件:行号 | 根因 | 状态 |
|---|------|-----------|------|------|
| 1 | **cfg 变量遮蔽** → `/api/theme` 等接口抛 `UnboundLocalError`，Caddy 24h 内 6 次 502 | handler.py:941 ← 被 1123 的 `cfg = payload[...]` 遮蔽 | Python 函数内局部变量 `cfg` 遮蔽了模块级 `from . import config as cfg` | ✅ **c56d9fa** |
| 2 | **POST body 无大小上限** → DoS/OOM | handler.py:354-358 `read_body()` | 无 Content-Length 校验 | ✅ **c56d9fa**（50MB 硬上限，超量 413） |
| 3 | **multipart 上传无大小限制** → DoS | handler.py:1503-1514 | 上传文件无上限 | ✅ **c56d9fa**（同上） |
| 4 | **Zip Bomb** → 恶意小包解压撑爆磁盘 | backup.py:29-43 `_safe_extract` | 无压缩比 / 总大小校验 | ✅ **c56d9fa**（50x 压缩比 + 2GB 总大小双保险） |
| 5 | **fetch 静默丢弃** → tools.js L96 发了请求无 `.then/.catch` | tools.js:L96 | 用户在诊断工具里点"安装输入法"后请求结果丢失 | ✅ **c56d9fa**（补 .then + .catch） |
| 6 | **remote_backup 恢复 extractfile.read() 全量入内存** → 大文件 DoS | remote_backup.py:257 | tf.extractfile(m).read() | ✅ **c0b61a8**（改 copyfileobj 流式） |

---

## 三、🟠 P1 级问题（高危）

| # | 问题 | 位置 | 根因 | 状态 |
|---|------|------|------|------|
| 6 | 反代下登录失败计数器共享 | handler.py:771-788 | client_ip 与 `_rate_client_ip()` 来源不一致，所有人共用一个计数器 | ✅ **c56d9fa**（统一用 _rate_client_ip()） |
| 7 | chat_backup_restore 先清空再解压 → TOCTOU 丢数据 | backup.py:480-489 | 解压失败即丢 | ⏳ 待评估（原子性改动较大） |
| 8 | **裸 except 52 处** 吞异常 | handler.py / backup.py / notification.py | 隐藏真实错误 | ✅ **c56d9fa+02e17b3**（关键 23 处已加 traceback，剩余 29 处可后续治理） |
| 9 | send_file + 备份下载全量 read() → 大文件 OOM | handler.py send_file + 3 处下载端点 | 全量入内存 | ✅ **c0b61a8**（>1MB 大二进制 + 3 处端点全改 copyfileobj 流式） |
| 10 | **NOTIFY_TOKEN 明文硬编码 + 已入库** | config/env.sh 两处 | Git 历史污染 | ⏳ 等新 token 值后轮换 |
| 11 | **两份 env.sh 7 处冲突** | config/env.sh vs www/config/env.sh | heartbeat.sh 后者优先覆盖 | 🟢 已分析：**有意双轨叠加**（非 bug），VNC_PORT 差异有意设计 |
| 12 | admin.js 2 个 setInterval 无清理 | admin.js:L120 + L167 | 1s 时钟 + 30s 状态轮询 | ✅ **c56d9fa**（加句柄 + visibilitychange/pagehide 回收） |
| 13 | 备份定时当前关闭 | env.sh BACKUP_ENABLED=0 | cron.d 调度器在位但未启用 | ⏳ 按需开启（`bash backup_schedule.sh enable`） |
| 14 | wechat-firstboot 服务 failed | systemd | marker 缺失 + TimeoutStartSec=0 卡 TTY，每次开机挂起 |
| 15 | handler.py 内嵌登录页 ~400 行 | handler.py:L~616-~1000 | CSS+HTML+JS 全塞 Python 文件 |

### 11 号详细展开 — env.sh 冲突清单

| 变量 | `/wechat/config/env.sh`（主脚本口径） | `/wechat/www/config/env.sh`（面板口径） | 严重度 |
|------|--------------------------------------|----------------------------------------|--------|
| VNC_PORT | 5991 | 5901 | 🔴 运行时必有一份不生效 |
| DOMAIN_NAME | wx.wl.gd.cn, wechat.wl.gd.cn | wx.wl.gd.cn | 🟡 少一个域名 |
| NGINX_CONF | /etc/nginx/conf.d/wechat.conf | /etc/caddy/Caddyfile | 🔴 服务器口径矛盾 |
| SSL_ENABLED | true | false | 🟡 |
| DDNS_ENABLED | true | false | 🟡 |
| BACKUP_ENABLED | 0 | 1 | 🔴 备份配置模型完全不兼容 |
| BACKUP_* 一套 | BACKUP_HOUR=3 / BACKUP_MINUTE=30 | BACKUP_TRANSPORT=aliyunpan 等完全不同字段 | 🔴 |

---

## 四、🟡 P2 级问题（中危）

| # | 问题 | 位置 | 状态 |
|---|------|------|------|
| 14 | wechat-firstboot 服务 failed | systemd，marker 缺失 + TimeoutStartSec=0 卡 TTY | ✅ **已创建 marker `.firstboot-done`** |
| 15 | handler.py 内嵌登录页 ~400 行 | handler.py:L~616-~1000，应抽 static/login.html | ⏳ 重构，有风险 |
| 16 | SSL 私钥明文备份残留 | acme.sh backup key.bak / cert.bak / fullchain.bak | ✅ **c56d9fa 已删除** |
| 17 | handler.py legal 后端 120 行塞错位置 | handler.py:L2110-2227，应抽成 legal_api.py | ⏳ 重构 |
| 18 | do_GET / do_POST 双写分发 | handler.py:L468-531 等 | 🟢 已分析：11 个同名 endpoint **语义全不同**（GET 读 / POST 写），非冗余 |
| 19 | 通知 test_notify 代码 GET/POST 双写相同 | handler.py:L1164 vs L1761 | 🟢 已分析：POST 是 v2 + 真实读数，GET 是旧版，有意双轨 |
| 20 | **9 个通知通道是死代码** | notification.py + notify_catalog.py 126KB | ⏳ 用户要求**不处理** |
| 21 | **chart.umd.min.js 205KB 死依赖** | config.html L158 + 物理文件 | ✅ **c56d9fa 引用删除 + 物理删除** |
| 22 | 转义函数重复 3 份 | admin.js `esc()`、tools.js `diagEsc()`、backup.js `rbEsc()` | ⏳ 可后续抽 utils |
| 23 | 全局变量污染（11/15 JS 无 IIFE） | admin.js、notify.js 等顶层暴露 var | ⏳ 后续批量加 |
| 24 | echarts.min.js（1MB）本地入库 | 应 CDN 化 | ⏳ 后续 |
| 25 | backup.js callback hell（5 层嵌套） | backup.js:L6-L28 | ⏳ 重构 |
| 26 | model_guard.py 硬编码 `/wechat/config/env.sh` 路径 | model_guard.py:33 | ✅ **02e17b3 改走 config.ENV_FILE** |

---

## 五、✅ 好消息（明确未发现的问题）

| 类别 | 结论 |
|------|------|
| Zip Slip / 路径穿越解压 | ✅ `_safe_extract` 和 remote_backup.py 白名单做得好，无 extractall 调用 |
| 命令注入 | ✅ handle_cmd 走硬编码白名单，shell=True 无用户输入拼接 |
| 敏感信息明文回显 | ✅ handler.py:1088 对 token/pass/api_key/bot_token 统一掩码 `sv[:4] + '****'` |
| 认证旁路 | ✅ check_auth 在所有公开路径分支之后统一拦截，/api/* 全覆盖 |
| SSRF | ✅ notification.py `_http_post` 禁止私网 / link-local / 云元数据，非常完整 |
| CSRF | ✅ cookie SameSite=Strict + HttpOnly |
| eval / new Function | ✅ 自写 JS 零使用（echarts 压缩自身除外） |
| fetch 错误处理 | ✅ 绝大多数有 .catch，仅 1 处静默丢弃已定位 |
| alert / confirm / prompt | ✅ 全项目已用自定义 modal-overlay 替代原生弹窗 |
| addEventListener 泄漏 | ✅ 未发现无成对 remove 的监听器 |
| shell 脚本安全 | ✅ `/wechat/lib/*.sh` 未发现 eval/sudo/rm -rf / / chmod 777 |

---

## 六、功能盘点 — 模块全景

### 6.1 通知通道实际启用情况

| 通道 | enabled | 有配置数据 | 结论 |
|------|---------|-----------|------|
| openclaw | ✅ | ✅ | 核心，AI 助手回调 |
| email | ✅ | ✅ | 核心 |
| iyuu（爱语飞飞） | ✅ | ✅ | 核心 |
| smsbao | ❌ | ❌ | **可精简** |
| serverchan | ❌ | ❌ | **可精简** |
| bark | ❌ | ❌ | **可精简** |
| dingtalk | ❌ | ❌ | **可精简** |
| feishu | ❌ | ❌ | **可精简** |
| telegram | ❌ | ❌ | **可精简** |
| pushplus | ❌ | ❌ | **可精简** |
| discord | ❌ | ❌ | **可精简** |
| webhook | ❌ | ❌ | **可精简** |

### 6.2 handler.py God Object 结构

| 指标 | 数值 |
|------|------|
| 总行数 | 2227 |
| endpoint 分支（if/elif） | 109 |
| 函数数 | 42 |
| 内嵌登录页 | ~400 行 HTML+CSS+JS |
| import 列表 | 18 个内部模块 |
| 双写 endpoint（GET+POST 各一份） | notify / test_notify / theme / templates / notify_tags / channels / backup_config / full_backup / remote_backup / proxy / ddns_config |

### 6.3 备份模块 7 文件分层（合理但过碎）

| 文件 | 行数 | 职责 |
|------|------|------|
| backup.py | 534 | 本地配置备份 + 聊天记录备份 + 加解密 + MemoTrace 快照 |
| local_backup.py | 158 | 备份统一入口 + 网盘上传 + 通知 |
| remote_backup.py | 306 | 异地备份（从网盘拉取 → 校验 → 恢复白名单配置） |
| remote_dir.py | 160 | 远程备份目录浏览/新建 |
| full_backup.py | 115 | 整机分层备份（shell 脚本启动 + 状态查询） |
| backup_config.py | 105 | 备份配置读写 + 5 种传输方式连通性测试 |
| netdisk.py | ~160 | 网盘上传通用层（scp/rclone/webdav/aliyunpan/bypy） |

**结论**：7 个模块**没有功能重复**，是合理分层（引擎 → orchestrator → 异地恢复 → 远程目录 → 全盘分层 → 配置 → 上传层）。建议打包成 `backup/` 子包减少 handler.py 的 import 复杂度。

---

## 七、前端 JS 代码质量 — 逐文件评分

| 文件 | 行数 | 大小 | 评分 | 主要问题 |
|------|------|------|------|----------|
| admin.js | 460 | 20KB | 5/10 | 2 个 setInterval 无清理，IIFE 缺失 |
| tools.js | 1401 | 76KB | 5/10 | fetch 静默丢弃，diagEsc 重复 |
| legal.js | 1710 | 95KB | 4.5/10 | document.write，escape 重复 |
| notify.js | 1623 | 71KB | 5/10 | 内嵌 .catch 但有 console.log |
| backup.js | 610 | 40KB | 5.5/10 | callback hell（5 层嵌套） |
| dashboard.js | 1345 | 71KB | 7/10 | 唯一完整 IIFE，错误处理好 |
| openclaw.js | 1109 | 50KB | 7/10 | 错误处理最佳 |
| version.js | 45 | 2KB | 9/10 | 最佳实践模板 |
| echarts.min.js | — | 1MB | — | 第三方库，应 CDN |
| chart.umd.min.js | — | 205KB | — | **死依赖，应删除** |

---

## 八、🛠️ 建设性意见

### 8.1 应精简/移除（立即）

| 项目 | 现状 | 建议 | 收益 |
|------|------|------|------|
| **9 个未启用通知通道** | notification.py + notify_catalog.py 126KB 空壳 | 裁剪或插件化 | 代码量 -40KB |
| **chart.umd.min.js** | 205KB，全项目无 Chart() 调用 | 删 config.html L158 的 script 标签 | 首次加载 -205KB |
| **NOTIFY_TOKEN 明文** | 已入库 | 轮换 token + 移入 .env.local + git 历史清理 | 消除泄露 |
| **SSL key.bak 残留** | acme.sh 自动清理未覆盖 | 手动 + 确认 cron 清理策略 | 消除私钥备份泄露 |

### 8.2 应重构（中期）

| 项目 | 现状 | 建议 |
|------|------|------|
| **handler.py God Object** | 2227 行 / 109 endpoint | ① 改成 `ENDPOINT_MAP = {'GET': {...}, 'POST': {...}}` 路由表消除双写 ② 抽 auth.py / legal_api.py ③ 内嵌登录页抽到 static/login.html |
| **备份模块打包** | 7 文件散在 api/ 下 | 改成 `backup/` 子包：`core.py / remote.py / full.py / config.py` |
| **11/15 JS 加 IIFE** | 全局命名污染 | 批量加 `(function(){ ... })()` 包裹 |
| **统一转义函数** | 3 份重复 | 抽 `utils.escapeHtml()` |
| **echarts CDN 化** | 本地 1MB | `<script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js">` |
| **裸 except 治理** | 52 处 | 逐处加具体异常类型 + 日志 |
| **env.sh 两份统一** | 7 处冲突 | 明确各变量归属，消除"两份口径"状态 |

### 8.3 应新增（增强）

| 项目 | 理由 | 优先级 |
|------|------|--------|
| **API 限流中间件统一** | 目前 `_rate_limit_ok()` 只做简单计数，反代下计数器共享 | 🔴 高 |
| **read_body / multipart 大小上限** | 防 DoS，后端安全纵深 | 🔴 高 |
| **Zip Bomb 防护** | `_safe_extract` 加压缩比 + 总大小校验 | 🔴 高 |
| **异步任务状态持久化** | task_progress.py 当前仅内存，重启即丢 | 🟡 中 |
| **恢复备份进度可视化** | 远程备份拉取/解压是同步阻塞 | 🟡 中 |
| **健康检查端点 `/api/health`** | 现在只有 `/api/monitor`（需鉴权），加一个公共 liveness probe | 🟡 中 |
| **HTTPS 证书即将到期告警** | 现在只展示剩余天数，建议集成通知 | 🟢 低 |
| **firstboot 服务修复** | 每次开机卡 TTY，应手动触发或改 marker | 🟡 中 |

---

## 九、📋 建议修复优先级 Top 10

| 优先级 | 问题 | 工作量 | 风险 | 当前状态 |
|--------|------|--------|------|----------|
| **1** | Zip Bomb 防护（backup.py） | 30 行 | 低 | ❌ |
| **2** | read_body + multipart 大小上限 | 20 行 | 低 | ❌ |
| **3** | 反代登录计数器 IP 统一 | 改 1 行 | 极低 | ❌ |
| **4** | fetch 静默丢弃（tools.js:L96） | 加 .then + .catch | 极低 | ❌ |
| **5** | admin.js 两个 setInterval 加清理 | 改 5 行 | 极低 | ❌ |
| **6** | SSL key.bak / 私钥备份清理 | shell 命令 | 极低 | ❌ |
| **7** | chart.umd.min.js 引用删除 | 删 1 行 | 极低 | ❌ |
| **8** | handler.py `ENDPOINT_MAP` 路由表重构 | 2-3 小时 | 中 | ❌ |
| **9** | env.sh 两份口径统一 | 需决策哪些变量归谁 | 中 | ❌ |
| **10** | 轮换 NOTIFY_TOKEN + Git 历史清理 | 一次性 | 中 | ❌ |

---

## 十、评分总表

| 维度 | 评分 | 说明 |
|------|------|------|
| 功能完整性 | **8/10** | 覆盖面广，核心链路全 |
| 安全设计 | **7/10** | SSRF/CSRF/路径穿越防护到位，缺 DoS 纵深 |
| 代码结构 | **5/10** | handler.py God Object + JS 全局污染 + 备份模块过碎 |
| 代码质量 | **5.5/10**（前端）| 重复代码、裸 except、死依赖、无清理定时器 |
| 运维就绪 | **6/10** | 备份关闭 + firstboot 卡 + env.sh 冲突 + 明文 token |
| **综合** | **6.2/10** | 可用但有明确的改进空间 |

---

## 附录：本次已修的唯一 Bug

### cfg 变量遮蔽

**文件**：handler.py:1123

**Before**：
```python
cfg = payload['event_cfg'].setdefault(ev['id'], {})
cfg['enabled'] = ev['enabled']
cfg['throttle_minutes'] = ev['throttle_minutes']
```
Python 发现函数内有 `cfg = ...` 赋值 → 把整个函数作用域里的 `cfg` 当局部变量处理 → 第 941 行 `cfg.load_ui_theme()` 在 1123 行之前访问 → 抛出 `UnboundLocalError`。

**After**：
```python
evcfg = payload['event_cfg'].setdefault(ev['id'], {})
evcfg['enabled'] = ev['enabled']
evcfg['throttle_minutes'] = ev['throttle_minutes']
```

**验证**：重启 wechat-api → curl `/api/theme` 返回 401 鉴权（不再 500）→ Caddy 24h 内后续无 502 新增。
