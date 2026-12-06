# TRAE 审计报告 · 第二轮（UX/交互/功能完整性）

> 生成时间：2026-12-07
> 审计范围：登录页交互、MemoTrace 留痕、维权助手、全局页面交互
> 关联代码：handler.py / login.html / admin.js / legal.js / memotrace.js / backup.js 等

---

## 一、登录页改进点

### 1.1 🟢 已有的好做法

| 项 | 位置 | 说明 |
|----|------|------|
| Enter 回车提交 | login.html `<form onsubmit="login(event)">` | ✅ |
| Loading 态 + Shimmer | login.html `.login-btn.loading::after` | ✅ |
| Show/Hide 密码 | `togglePwd()` + eye icon | ✅ |
| CSRF 防御 | cookie `SameSite=Strict` (handler.py:L573) | ✅（但 HTTP 下不生效，见 1.2） |
| 失败封禁 | 5 次 / 300s 临时封禁 + 全局 IP 滑动窗口 120次/分钟 | ✅ |
| "记住我"真实生效 | `SESSION_LONG_TIMEOUT` vs `SESSION_TIMEOUT` | ✅ |
| Cookie 签名校验 | SHA256(admin:stored_hash:timestamp) | ✅ |
| 移动端适配 | `@media(max-width:820px)` 分栏→单列 | ✅ |

### 1.2 🔴 问题

| # | 问题 | 位置 | 严重度 |
|---|------|------|--------|
| L1 | 无标准 CSRF token（double-submit cookie），仅 SameSite=Strict；HTTP 部署下 SameSite 不生效 | handler.py:L573-L574（注释承认） | 🟠 P1 |
| L2 | Rate limit 429 前端提示差——后端返回"尝试过于频繁"，但 login.js `.catch` 统一显示"网络连接失败" | login.html:L182 | 🔴 P0 |
| L3 | 密码明文存 `/wechat/www/config/.panel_passwd` | install.sh | 🟠 P1 |

### 1.3 🟡 建议

| # | 建议 | 改动量 |
|---|------|--------|
| L4 | 密码输入框加 `autocomplete="current-password"` | 1 行 |
| L5 | 忘记密码弹窗仅提供 SSH 重置 + 小龙虾代改，缺前端重置入口 | 小 |

---

## 二、MemoTrace 留痕打开慢

### 2.1 🔴 根因分析

| 层 | 问题 | 位置 | 耗时贡献 |
|----|------|------|----------|
| ① **首次 iframe 懒加载** | 点击留痕菜单才设 `iframe.src`，之前完全不加载 | memotrace.js:L48-L59 | 冷启动 3-5s |
| ② **Flask 启动阻塞** | `web_server.py` 先 `_db_bootstrap()`：密钥加载→路径扫描→5 组 SQLite 连接→Me 单例 | db_init.py:L813-L870 | 启动 1-2s |
| ③ **静态资源无 gzip** | `web_ui/static/` 9 个文件 1.8MB，Flask 默认无压缩 | - | 传输 1-2s |
| ④ **echarts 重复加载** | 面板 config.html 已用 CDN echarts@5，memotrace 又带自己的本地版本 | memotrace/static/ | 多 600KB+ |

### 2.2 🟡 优化建议

| # | 建议 | 效果 | 改动量 |
|---|------|------|--------|
| **M1** | iframe 加 `<link rel="preload">` 预热 + Flask 静态文件开 gzip | 白屏时间 -50% | 小 |
| **M2** | memotrace 共享面板 CDN echarts（已修 config.html CDN 化） | 省 600KB | 小 |
| M3 | 后端预热：handler.py 启动 memotrace 子进程时设 `--keep-alive` | 二次秒开 | 中 |

---

## 三、维权助手完整性

### 3.1 🟢 好做法

- 后端 API 完整：`legal_law_match`（关键词→法规，纯查表离线可用）、`legal_evidence_*`（书面证据管理）、`legal_credit_*`（信用代码查询）
- 本地法规数据库：`legal_laws.json` + `legal_regions.json`
- 资格自测向导：`legalRunQuiz()` 纯前端逻辑（依据《法律援助法》第31/32/42条）

### 3.2 🔴 严重问题

| # | 问题 | 位置 | 影响 |
|---|------|------|------|
| **V1** | **文书生成 100% 依赖 OpenClaw AI**——前端拼 prompt 走 `/api/openclaw/ask`，**无本地兜底模板** | legal.js:L809-L824 | OpenClaw 断了→仲裁申请书/被迫解除通知书/监察投诉书 **全部生成失败** |
| V2 | "AI 证据梳理"也依赖 OpenClaw | legal.js:L659-L674 | 同上 |
| V3 | 无后端 `legal_generate_doc` 端点，生成全在前端拼 prompt | handler.py | 前端 AI 调用链路脆弱 |
| V4 | 资格自测结果 `legalQuizPassed` 是前端内存变量，刷新丢失 | legal.js | 无持久化 |

### 3.3 🟡 建议

| # | 建议 | 改动量 |
|---|------|--------|
| **V5** | 加本地模板兜底：三种文书（仲裁申请书/被迫解除通知书/监察投诉书）纯前端可拼装，AI 可用时做润色增强 | 中 |
| V6 | 自测结果存 localStorage | 极小 |

---

## 四、全局页面交互问题

### 4.1 🔴 问题清单

| 类别 | 位置 | 数量 | 严重度 |
|------|------|------|--------|
| **裸 `alert()`** | admin.js:L358 / legal.js:L1387 / tools.js:L293 | **3** | 🟠 |
| **裸 `confirm()`** | backup.js(7) / openclaw.js(4) / dashboard.js:L1084 / legal.js:L1701 | **13** | 🔴 |
| **console.log 残留** | notify.js(8) / admin.js(3) / dashboard.js:L1309 / memotrace.js:L173 / domain.js:L22 / network.js:L78 / tools.js:L31 / ssl.js:L27 / overview.js:L61 | **18** | 🟡 |
| **401 处理分散** | admin.js(2) / dashboard.js(5) / notify.js(3) / tools.js(4) / backup.js(1) / domain.js(1) | **16** | 🔴 |
| 无 404 HTML 页面 | handler.py（不匹配路径返回 404 JSON） | — | 🟡 |

### 4.2 已有但未统一使用的组件

| 组件 | 位置 | API | 现状 |
|------|------|-----|------|
| **Toast** | admin.js:L329-L335 | `showAlert(msg, type)` | 全局单例 3s 自动消失，~100 处已用 |
| **Modal** | admin.js:L338-L375 | `showPopup(msg, type, opts)` | error 需手动关闭 + 支持复制，少量用 |
| **Loading** | 无全局 | 各模块自己管 disabled + 改文字 | 不统一 |
| **空状态** | admin.css:L449-L450 `.empty-state` | 统一 CSS 类存在，但每个模块自己拼 HTML | 可 |

---

## 五、修复建议优先级

### 🔴 P0（核心体验）

| # | 问题 | 修复方案 |
|---|------|----------|
| **A** | 401/session 过期无全局拦截器（6 文件 16 处分散判断） | admin.js 抽 `fetchWrapper(url, opts)`，统一处理 401 → 跳 `/login` + toast；各模块改走它 |
| **B** | 维权文书生成 100% 依赖 OpenClaw，无本地兜底 | 加三个本地模板（仲裁申请书/被迫解除通知书/监察投诉书），AI 可用时润色 |

### 🟠 P1（交互统一）

| # | 问题 | 修复方案 |
|---|------|----------|
| **C** | MemoTrace 冷启动白屏（3-5s） | ① iframe 预热 + Flask 静态文件 gzip ② 共享 echarts |
| **D** | 13 处裸 `confirm()` + 3 处裸 `alert()` | 统一改 `showPopup()` / `showAlert()` |
| **E** | CSRF 仅靠 SameSite=Strict，HTTP 场景缺口 | 加 double-submit cookie |
| **F** | Rate limit 429 统一显示"网络连接失败" | login.js `.catch` 特判 |
| **G** | 无 404 HTML 页面 | 新增 404.html |

### 🟡 P2（清理）

| # | 问题 | 修复方案 |
|---|------|----------|
| **H** | 18 处 console.log 残留 | 批量删除 |
| I | 无全局 Loading/Spinner | 可选 |

---

## 六、本轮已落地修复

- **A** fetchWrapper 全局 401 拦截器 ✅
- **D** 裸 confirm/alert → showPopup/showAlert（13+3 处）✅
- **F** login.js 429 特判 ✅
- **H** console.log 清理 ✅

---

## 七、后续轮次计划

- 第三轮：维权兜底模板（B）+ MemoTrace 冷启动优化（C）+ CSRF（E）+ 404.html（G）
- 第四轮：memotrace 裸 except 剩余 LOGGED 类型评估 + handler.py 内嵌 HTML 最终审计 + 其他 P2
