# 会话交接说明（旧账号 → 新账号）

- 生成时间：2026-12-05
- 项目目录：`/wechat`
- 用途：供换新账号后的 AI 助手快速读取本账号此前的对话结论、完成事项、仓库状态和注意事项。
- 说明：本文件是结构化交接摘要，不是逐字聊天日志；不包含私钥、Token、邮箱授权码或任何真实密钥明文。

---

## 1. 本会话完成的主要工作

| 阶段 | 用户需求 | 完成结果 | 提交 |
|------|----------|----------|------|
| 备份管理改造 | 异地恢复与配置迁到“备份管理”，本地/异地双 TAB | 备份管理页改为本地备份、异地备份两个 TAB；工具箱中的“异地备份配置”和“自动备份时间”迁入异地 TAB | 工作区改造，后续统一提交 |
| 云盘 CLI | 安装失败、国内源、网页授权、卸载 | aliyunpan 修正为 `tickstep/aliyunpan` 并加国内代理；bypy 用清华 pip 源；支持网页授权、授权后自动关闭、网页卸载；PEP 668 卸载兼容 | 后续统一提交 |
| 远程目录 | 自动获取、新建目录、下拉选择 | 支持 SCP/rclone/WebDAV/aliyunpan/bypy 列目录和新建目录；五种目录字段改为下拉框；授权/连接成功后自动填充 | `fc9e72b`、`1a2c8a8`、`5e72261` |
| 多选删除 | 本地配置、聊天记录、异地备份都要复选框批量删除 | 三个列表均支持全选和批量删除；异地后端支持 `names` 批量参数 | 后续统一提交 |
| 全盘检查 | 检查错误、冗余、BUG，并同步 Git | 修复 JSON POST 解析、CORS、静态路径穿越、WebDAV 密码暴露、恢复令牌回显、MemoTrace 备份不可见/误恢复、Zip Slip、配置恢复无快照等问题 | `23abff0` |
| README | 根据项目重写 README 并推送 | 重写架构、功能、备份、运维、安全、目录结构和常见问题章节 | `61f0584` |
| GitHub 同步 | 更新 GitHub 凭据 | 使用 SSH key 完成授权；GitHub 推送成功；未修改 Git remote 配置 | 已同步 |
| 阿里云盘浏览 | 授权后无法浏览远程目录 | 授权后立即刷新浏览入口并自动拉取根目录；阿里云盘只返回真实目录 | `1a2c8a8`、`5e72261` |
| 其他传输方式 | 其他也一样 | SCP/rclone/WebDAV 切换、读取配置、测试连接成功后自动填充目录；WebDAV 过滤文件项 | `5e72261` |

---

## 2. 当前仓库状态

工作区干净，三端 `main` 分支一致：

```text
5e72261d93cc800b8bff435a9b9bddf89e278065
```

最近提交：

```text
5e72261 fix: 所有远程目录下拉框自动填充并过滤文件项
1a2c8a8 fix: 授权后自动填充阿里云盘目录下拉框
61f0584 docs: 重写 README 并同步当前功能与架构
fc9e72b feat: 远程目录下拉选择并在授权后显示浏览入口
23abff0 feat: 完善备份管理并修复面板安全与链路问题
cd6a356 feat: 扩充维权限威法条匹配规则与法规库
```

远端配置：

```text
origin  git@gitee.com:dj_rolin/linux-wx-tool-panel.git
github  https://github.com/djrolin2023/linux-wx-tool-panel.git
```

注意：GitHub remote 仍是 HTTPS，但本机已用 SSH key 授权。此前推送使用显式 SSH 地址完成，没有修改 Git remote 配置。新账号如需继续推送 GitHub，可使用：

```bash
git -C /wechat push git@github.com:djrolin2023/linux-wx-tool-panel.git main
```

如需同步本地 `github/main` 跟踪引用：

```bash
git -C /wechat fetch git@github.com:djrolin2023/linux-wx-tool-panel.git +refs/heads/main:refs/remotes/github/main
```

SSH 公钥指纹：

```text
SHA256:zKeS/4cvALIMyRDZlt6hvTJ0vUgJc0WNWqlzkVHizrA
```

Gitee 推送时提示仓库体积超过 819MB、配额使用超过 80%，这是远端仓库配额告警，不是推送失败。

---

## 3. 关键实现位置

### 备份管理页面

- `www/config/backup.html`
  - 备份管理页包含“本地备份”和“异地备份”两个 TAB。
  - 异地配置卡片包含五种传输方式、自动备份时间、CLI 安装授权、远程目录下拉框。
  - 异地恢复卡片包含“立即异地备份”“刷新备份列表”“删除所选”。
  - 五个目录字段 ID：`bkScp`、`bkRclone`、`bkWdavUrl`、`bkAliyun`、`bkBaidu`。
  - 浏览按钮 ID：`bkRemoteDirBtn`。

- `www/config/js/backup.js`
  - `loadBackups()` / `loadWechatBackups()` 改为读取实时 API，不再依赖 60 秒快照。
  - `remoteBackupCreate()`：先保存配置，再调用 `/api/remote_backup?action=create`。
  - 三个列表都支持复选框批量删除。
  - 异地恢复使用 `RESTORE:文件名` 令牌。

- `www/config/js/tools.js`
  - `bkUpdateRemoteDirBtn(t)`：阿里云盘/百度网盘授权成功后才显示浏览按钮；其他方式始终可用。
  - `bkAutoFillDirs(t)`：授权、连接测试、切换方式后自动拉取目录填充下拉框。
  - `bkFillDirSelect()`：把远程目录列表写入对应下拉框。
  - `bkCloudAuthFlow()`：网页授权流程，授权成功后自动刷新状态并关闭模态框。
  - `bkCloudModal()`：安装、网页授权、卸载 CLI。
  - `bkDirQuery()`：把页面当前未保存的远程字段传给后端。
  - 当前版本：`tools.js?v=20261204t`、`backup.js?v=20261204g`。

### 后端

- `www/api/handler.py`
  - `/api/backup*`、`/api/chat_backup*`、`/api/memotrace_backup*` 管理本地备份。
  - `/api/backup_config` 保存和异地连接测试。
  - `/api/remote_backup` 支持 `create/fetch/delete/restore/list`。
  - `/api/remote_dir` 支持 `list/create/root`，并接受页面当前配置覆盖。
  - `/api/cloud_auth` 支持 `start/poll/submit/cancel/status`。
  - `/api/sys_tool` 管理工具安装/卸载/状态。
  - 已修复 JSON POST 解析、CORS 白名单和静态路径穿越。

- `www/api/backup.py`
  - 配置备份、聊天记录备份、MemoTrace 备份和恢复。
  - MemoTrace 备份已能出现在聊天备份列表中，且有专用恢复入口，不会清空聊天记录。
  - 配置恢复前会生成快照。
  - 解压全部走 Zip Slip 防护。

- `www/api/remote_backup.py`
  - 异地列表、拉取、恢复、单项/批量删除、立即创建上传。
  - 恢复只覆盖白名单配置，不覆盖运维脚本。
  - 恢复前快照到 `/wechat/backup/remote_restore_before_*`。
  - 令牌错误不再回显正确答案。

- `www/api/remote_dir.py`
  - 五种传输方式的目录浏览和新建。
  - WebDAV 密码通过 stdin 传给 curl，不出现在命令行。
  - WebDAV 只返回目录，过滤文件项。
  - 阿里云盘只返回真实目录，过滤表头和文件。

- `www/api/curl_auth.py`
  - 统一的 curl Basic Auth 辅助，避免 WebDAV 密码暴露在进程命令行。

- `www/api/cloud_auth.py`
  - 网页授权会话、轮询、提交授权码、过期清理。

- `www/api/system_tools.py`
  - CLI 安装、状态、卸载白名单。

- `lib/tool_install_cloud.sh`
  - aliyunpan / bypy 安装、状态、卸载。
  - aliyunpan 使用国内 GitHub 加速代理。
  - bypy 使用清华 pip 源。
  - 卸载兼容 PEP 668 和不同 Python 版本路径。

- `lib/backup.sh`、`lib/backup_schedule.sh`
  - 自动备份与异地上传。
  - 自动备份时间查看会提示 cron 是否真正安装。

---

## 4. 功能使用约定

### 备份管理

1. 进入“备份管理 → 异地备份”。
2. 选择传输方式。
3. 如果需要网页授权，点击状态行完成安装和授权。
4. 授权/连接成功后，远程目录下拉框会自动填充。
5. 可点“浏览远程目录”进入子目录或新建目录。
6. 选择目录后点“保存配置”。
7. 点“测试连接”验证。
8. 点“立即异地备份”创建并上传。
9. 在“异地备份恢复”列表中可拉取、恢复、批量删除。

### 异地恢复

- 恢复会要求输入 `RESTORE:文件名`。
- 恢复前自动生成快照。
- 只恢复配置白名单，不覆盖运维脚本。
- 加密包恢复必须配置 `BACKUP_GPG_PASSPHRASE`。
- 恢复后建议重启相关服务。

### 本地备份

- 配置备份是 Fernet/AES 加密 `.bin`，密码至少 4 位。
- 聊天记录备份是未加密 `.zip`，请妥善保管。
- MemoTrace 备份包含留痕数据和密钥，跳过可重建的解密缓存。
- 三个列表都支持多选删除。

---

## 5. 运维注意事项

- 修改 `www/api/*.py` 后必须执行：

```bash
systemctl restart wechat-api.service
```

- 修改 MemoTrace 后端后必须执行：

```bash
systemctl restart wechat-memotrace.service
```

- 修改前端 JS 后浏览器需 `Ctrl+F5`。
- 当前缓存版本：`tools.js?v=20261204t`、`backup.js?v=20261204g`。
- 面板 API 监听本机 `127.0.0.1:8090`，由 Caddy 对外反代。
- OpenClaw 经 `/chat` 暴露，面板 `/api/*` 不会转发到 18789。
- Caddy 管证书，不要再恢复旧 Nginx 配置。
- noVNC 依赖 `/wechat/config/env.sh` 的 `VNC_PORT`；迁移或恢复时务必保留该文件，避免显示号不一致导致窗口消失。

### 两处 env 口径

- Shell 脚本主要读取 `/wechat/config/env.sh`。
- 面板 Python API 读取 `/wechat/www/config/env.sh`。
- 迁移、恢复或手动改端口时，两处都要检查。

---

## 6. 已知限制与风险

- 异地自动备份包不包含微信原始数据库和大型 MemoTrace 导出媒体。
- WebDAV 密码和 GPG 口令属于敏感信息，面板读回掩码显示。
- 聊天记录 `.zip` 不加密。
- 异地恢复只恢复白名单文件，不会恢复运维脚本。
- GitHub remote 仍是 HTTPS；用 HTTPS 推送会要求 token，SSH 推送可用。
- Gitee 仓库体积已超过配额告警线，后续大文件不要提交。
- 默认面板密码仍按项目文档为 `admin123`，正式部署应首次登录立即修改。

---

## 7. 新账号接手后的快速验证

```bash
cd /wechat
git status --short
git log -1 --oneline
systemctl is-active wechat-api.service wechat-memotrace.service caddy

python3 -c 'import sys;sys.path.insert(0,"/wechat/www");from api import cloud_auth;print(cloud_auth.auth_status("aliyunpan"))'

bash /wechat/lib/backup_schedule.sh show
```

浏览器验证：

1. `Ctrl+F5` 强刷面板。
2. 进入“备份管理 → 异地备份”。
3. 选择阿里云盘，确认授权状态。
4. 确认下拉框自动出现目录。
5. 点“立即异地备份”测试创建并上传。
6. 刷新备份列表，确认新备份出现。

---

## 8. 安全说明

本文件不包含：

- GitHub Token
- SSH 私钥
- 邮箱 SMTP 授权码
- WebDAV 密码
- GPG 口令
- OpenClaw API Key
- Memos Token
- 面板密码哈希

如需向新账号传递真实凭据，请通过安全渠道单独处理，不要写入 README 或提交到 Git。
