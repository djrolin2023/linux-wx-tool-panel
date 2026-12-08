# -*- coding: utf-8 -*-
"""
通知系统：多渠道发送（小龙虾/邮箱/爱语飞飞/短信宝/Server酱/Bark/钉钉/飞书/
Telegram/plusplus推送加/Discord/自定义Webhook）
支持模板管理 + 频率限制 + 通知队列 + 多渠道并发推送
"""
import json
import os
import re
import socket
import subprocess
import shutil
import smtplib
import ssl as ssl_mod
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from urllib import request as urlrequest
from urllib.parse import urlparse
from urllib.error import URLError
from .config import TEMPLATE_FILE, THROTTLE_FILE, CHANNELS_FILE, CONFIG_DIR, load_env

NOTIFY_QUEUE = "/wechat/config/.notify_queue.json"
CADDYFILE = "/etc/caddy/Caddyfile"


def get_lan_ip():
    """获取本机局域网 IPv4（不依赖外网，UDP 探测本地出口，失败回退 127.0.0.1）"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def get_proxy_domain():
    """从 Caddyfile 解析主站点域名（取第一个非 :80 / 含点的站点块名）。
    反代已迁 Caddy，域名以 Caddyfile 为准；解析失败回退空串。"""
    try:
        with open(CADDYFILE, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('{') or line.startswith('#'):
                    continue
                if line.endswith('{'):
                    name = line[:-1].strip()
                    if name and name != ":80" and '.' in name:
                        return name
    except Exception:
        pass
    return ""

# OpenClaw 微信通道配置
OPENCLAW_CHANNEL = "openclaw-weixin"
OPENCLAW_ACCOUNT = "33222847c599-im-bot"
OPENCLAW_TARGET = "o9cq80xzmOXImfZWp08XROc0SSQk@im.wechat"
OPENCLAW_BIN = "/root/.nvm/versions/node/v22.23.1/bin/openclaw"

# ──────────────── 渠道定义 ────────────────
CHANNEL_DEFS = {
    "openclaw": {
        "name": "小龙虾 OpenClaw",
        "icon": "🦞",
        "tutorial": "",
        "has_config": True,
        "fields": [
            {"key": "target", "name": "接收人微信 ID（@im.wechat 结尾）", "type": "text",
             "placeholder": "你的微信 ID，必须以 @im.wechat 结尾（如 o9cq80xzmOXImfZWp08XROc0SSQk@im.wechat）；这是你与 ClawBot 对话时它看到的发送者 ID，不是原始 wxid_xxx"},
            {"key": "account", "name": "OpenClaw 账号ID（可选）", "type": "text",
             "placeholder": "留空使用默认 openclaw-gateway 账号"}
        ],
        "desc": "连接 OpenClaw 与微信。发消息后，微信 ClawBot 仅接收 OpenClaw 24 小时内的回复。"
    },
    "email": {
        "name": "邮箱",
        "icon": "📧",
        "tutorial": "",
        "has_config": True,
        "fields": [
            {"key": "provider", "name": "邮箱服务商", "type": "select",
             "options": [
                 {"value": "qq", "label": "QQ邮箱"},
                 {"value": "163", "label": "163网易邮箱"},
                 {"value": "gmail", "label": "Gmail"},
                 {"value": "outlook", "label": "Outlook/Hotmail"},
                 {"value": "126", "label": "126网易邮箱"},
                 {"value": "custom", "label": "自定义 SMTP"}
             ]},
            {"key": "smtp_host", "name": "SMTP服务器", "type": "text", "placeholder": "（选邮箱服务商后自动填充）"},
            {"key": "smtp_port", "name": "SMTP端口", "type": "number", "placeholder": "如 465"},
            {"key": "smtp_user", "name": "发送邮箱账号", "type": "text", "placeholder": "you@example.com"},
            {"key": "smtp_pass", "name": "SMTP密码/授权码", "type": "password", "placeholder": "邮箱SMTP授权码"},
            {"key": "to_email", "name": "接收通知的邮箱", "type": "text", "placeholder": "admin@example.com"},
        ],
        "desc": "通过 SMTP 发送邮件通知",
        "provider_presets": {
            "qq": {"smtp_host": "smtp.qq.com", "smtp_port": 465, "tutorial": "https://service.mail.qq.com/detail/0/427"},
            "163": {"smtp_host": "smtp.163.com", "smtp_port": 465, "tutorial": "https://help.mail.163.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374a0a5f1a5e9e5f3a5f5a5f5a5f5a5f"},
            "126": {"smtp_host": "smtp.126.com", "smtp_port": 465, "tutorial": "https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374a0a5f1a5e9e5f3a5f5a5f5a5f5a5f"},
            "gmail": {"smtp_host": "smtp.gmail.com", "smtp_port": 587, "tutorial": "https://support.google.com/mail/answer/185833"},
            "outlook": {"smtp_host": "smtp-mail.outlook.com", "smtp_port": 587, "tutorial": "https://support.microsoft.com/zh-cn/office/在-outlook-com-中添加您的其他电子邮件帐户-c5224df4-e832-40cd-b18f-50b6f7a7c2e4"},
            "custom": {"smtp_host": "", "smtp_port": 465, "tutorial": ""}
        }
    },
    "iyuu": {
        "name": "爱语飞飞",
        "icon": "✈️",
        "tutorial": "https://iyuu.cn/",
        "has_config": True,
        "fields": [
            {"key": "token", "name": "IYUU Token", "type": "password", "placeholder": "在 iyuu.cn 获取你的个人 Token"},
        ],
        "desc": "通过爱语飞飞(IYUU)微信推送服务发送通知"
    },
    "smsbao": {
        "name": "短信宝",
        "icon": "📱",
        "tutorial": "https://www.smsbao.com/",
        "has_config": True,
        "fields": [
            {"key": "user", "name": "短信宝用户名", "type": "text", "placeholder": "短信宝注册用户名"},
            {"key": "pass", "name": "短信宝密码（明文）", "type": "password", "placeholder": "短信宝登录密码（明文，系统自动 MD5）"},
            {"key": "phone", "name": "接收手机号", "type": "text", "placeholder": "如 13800138000"},
            {"key": "sign", "name": "短信签名", "type": "text", "placeholder": "只需填写签名文字，如 乾明Nas 或 乾明工作室（3～14字），系统自动加【】"},
            {"key": "template", "name": "短信内容模板（仅短信宝生效，可留空）", "type": "textarea",
             "placeholder": "留空则与其他渠道使用同一份正文。\n可用标签：{机器名} {当前时间} {标题} {级别} {服务名} {事项} {结果} {内容}\n例：[{机器名}] {级别}·{服务名} {事项}：{内容}"},
        ],
        "desc": "通过短信宝(SmsBao)发送短信通知（需充值）"
    },
    "serverchan": {
        "name": "Server酱",
        "icon": "🔔",
        "tutorial": "https://sct.ftqq.com/",
        "has_config": True,
        "fields": [
            {"key": "sendkey", "name": "SendKey", "type": "password", "placeholder": "在 sct.ftqq.com 获取 SendKey"},
        ],
        "desc": "通过 Server酱（Turbo版）推送微信消息"
    },
    "bark": {
        "name": "Bark",
        "icon": "🍎",
        "tutorial": "https://apps.apple.com/cn/app/bark-customed-notifications/id1403753865",
        "has_config": True,
        "fields": [
            {"key": "server", "name": "Bark 服务器地址", "type": "text", "placeholder": "如 https://api.day.app"},
            {"key": "key", "name": "设备 Key", "type": "password", "placeholder": "Bark APP 中获取的设备 Key"},
            {"key": "sound", "name": "推送铃声（可选）", "type": "text", "placeholder": "如 alarm, birdsong 等，留空用默认"},
        ],
        "desc": "通过 Bark APP 推送 iOS 通知（需 iPhone + Bark App）"
    },
    "dingtalk": {
        "name": "钉钉",
        "icon": "📌",
        "tutorial": "https://open.dingtalk.com/document/orgapp/custom-robot-access",
        "has_config": True,
        "fields": [
            {"key": "webhook", "name": "机器人 Webhook 地址", "type": "password", "placeholder": "https://oapi.dingtalk.com/robot/send?access_token=..."},
            {"key": "secret", "name": "加签密钥（可选）", "type": "password", "placeholder": "若设置了安全设置-加签，请填写"},
        ],
        "desc": "通过钉钉群机器人 Webhook 发送通知"
    },
    "feishu": {
        "name": "飞书",
        "icon": "🐦",
        "tutorial": "https://www.feishu.cn/hc/zh-CN/articles/360024984973",
        "has_config": True,
        "fields": [
            {"key": "webhook", "name": "机器人 Webhook 地址", "type": "password", "placeholder": "https://open.feishu.cn/open-apis/bot/v2/hook/..."},
        ],
        "desc": "通过飞书群机器人 Webhook 发送通知"
    },
    "telegram": {
        "name": "Telegram",
        "icon": "💬",
        "tutorial": "https://core.telegram.org/bots#creating-a-new-bot",
        "has_config": True,
        "fields": [
            {"key": "bot_token", "name": "Bot Token", "type": "password", "placeholder": "@BotFather 获取的 Token"},
            {"key": "chat_id", "name": "Chat ID", "type": "text", "placeholder": "接收消息的 Chat ID（用户/群组/频道）"},
        ],
        "desc": "通过 Telegram Bot API 发送通知"
    },
    "pushplus": {
        "name": "plusplus 推送加",
        "icon": "➕",
        "tutorial": "https://www.pushplus.plus/",
        "has_config": True,
        "fields": [
            {"key": "token", "name": "PushPlus Token", "type": "password", "placeholder": "在 pushplus.plus 获取 Token"},
            {"key": "topic", "name": "群组编码（可选）", "type": "text", "placeholder": "一对一推送可不填"},
        ],
        "desc": "通过 PushPlus(推送加) 发送微信通知"
    },
    "discord": {
        "name": "Discord",
        "icon": "🎮",
        "tutorial": "https://support.discord.com/hc/zh-cn/articles/228383668-使用Webhook将消息发送到Discord",
        "has_config": True,
        "fields": [
            {"key": "webhook", "name": "Webhook 地址", "type": "password", "placeholder": "https://discord.com/api/webhooks/..."},
        ],
        "desc": "通过 Discord Webhook 发送频道通知"
    },
    "webhook": {
        "name": "自定义 Webhook",
        "icon": "🔗",
        "tutorial": "",
        "has_config": True,
        "fields": [
            {"key": "url", "name": "Webhook URL", "type": "password", "placeholder": "https://your-webhook-url.com/notify"},
            {"key": "method", "name": "请求方法", "type": "select",
             "options": [{"value": "POST", "label": "POST"}, {"value": "GET", "label": "GET"}]},
            {"key": "headers", "name": "自定义 Header（JSON格式，可选）", "type": "textarea", "placeholder": '{"Authorization": "Bearer xxx"}'},
            {"key": "body_template", "name": "请求体模板", "type": "textarea",
             "placeholder": '{"title": "{title}", "content": "{content}"}'},
        ],
        "desc": "自定义 Webhook 推送，支持任意 HTTP 接口"
    },
}


def load_templates():
    defaults = {
        "wechat_offline": {"name": "微信掉线通知", "enabled": True, "title": "[{机器名}]微信掉线通知",
                           "content": "微信已掉线，系统已尝试重启。\n时间:{当前时间}", "throttle_minutes": 10},
        "wechat_online": {"name": "微信恢复通知", "enabled": True, "title": "[{机器名}]微信已恢复",
                          "content": "微信已恢复在线，客户端正常工作。\n时间:{当前时间}", "throttle_minutes": 10},
        "wechat_restart": {"name": "微信重启通知", "enabled": True, "title": "{机器名}微信已重启",
                           "content": "微信已成功重启。\n时间:{当前时间}", "throttle_minutes": 30},
        "password_change": {"name": "密码修改通知", "enabled": True, "title": "{机器名}面板密码已修改",
                            "content": "面板密码已于{当前时间}被修改", "throttle_minutes": 5},
        "rdp_vnc_password_change": {"name": "RDP/VNC 密码修改通知", "enabled": True, "title": "{机器名}远程桌面密码已修改",
                            "content": "{pwd_type}密码已于{当前时间}被修改", "throttle_minutes": 5},
        "openclaw_offline": {"name": "小龙虾AI掉线通知", "enabled": True, "title": "{机器名}小龙虾AI网关掉线",
                             "content": "小龙虾(OpenClaw)Gateway 已掉线。\n时间:{当前时间}\n请检查服务状态。", "throttle_minutes": 15},
        "openclaw_online": {"name": "小龙虾AI恢复通知", "enabled": True, "title": "{机器名}小龙虾AI网关已恢复",
                             "content": "小龙虾(OpenClaw)Gateway 已恢复正常。\n时间:{当前时间}", "throttle_minutes": 15},
        "config_saved": {"name": "配置保存回执", "enabled": True, "title": "{机器名}配置已保存",
                          "content": "面板配置已于{当前时间}保存成功。\n本次保存:{保存内容}\n微信状态:{微信状态}", "throttle_minutes": 1},
        "memotrace_offline": {"name": "留痕服务掉线通知", "enabled": True, "title": "{机器名}留痕分析服务掉线",
                              "content": "留痕分析(MemoTrace)服务已掉线。\n时间:{当前时间}\n请检查服务状态。", "throttle_minutes": 15},
        "memotrace_online": {"name": "留痕服务恢复通知", "enabled": True, "title": "{机器名}留痕分析服务已恢复",
                             "content": "留痕分析(MemoTrace)服务已恢复正常。\n时间:{当前时间}", "throttle_minutes": 15},
        "cpu_high": {"name": "CPU使用率过高", "enabled": True, "title": "{机器名}CPU告警",
                     "content": "CPU:{cpu_percent}%\n时间:{当前时间}", "throttle_minutes": 30, "threshold": 90},
        "memory_high": {"name": "内存使用率过高", "enabled": True, "title": "{机器名}内存告警",
                        "content": "内存:{memory_percent}% 总量:{memory_total} 已用:{memory_used}\n时间:{当前时间}",
                        "throttle_minutes": 30, "threshold": 90},
        "disk_high": {"name": "磁盘使用率过高", "enabled": True, "title": "[紧急]{机器名}磁盘告警",
                      "content": "磁盘:{disk_percent}% 总量:{disk_total} 剩余:{disk_available}\n时间:{当前时间}",
                      "throttle_minutes": 60, "threshold": 90},
        "ssl_expiring": {"name": "SSL证书即将过期", "enabled": True, "title": "{机器名}SSL证书即将过期",
                         "content": "证书将在{ssl_days_left}天后过期\n域名:{ssl_domain}\n到期:{ssl_expire_date}",
                         "throttle_minutes": 1440},
        "ddns_offline": {"name": "DDNS服务异常", "enabled": True, "title": "{机器名}DDNS服务异常",
                          "content": "DDNS-GO 服务异常！\n时间:{当前时间}\n域名解析可能受影响。",
                          "throttle_minutes": 30},
        "ddns_online": {"name": "DDNS服务恢复通知", "enabled": True, "title": "{机器名}DDNS服务已恢复",
                        "content": "DDNS-GO 服务已恢复正常。\n时间:{当前时间}",
                        "throttle_minutes": 30},
        "openclaw_model_changed": {"name": "小龙虾模型更换通知", "enabled": True,
                                    "title": "{机器名}小龙虾AI模型已更换",
                                    "content": "小龙虾(OpenClaw)AI 模型配置已更新。\n原模型:{old_model}\n新模型:{new_model}\n时间:{当前时间}",
                                    "throttle_minutes": 10},
        "memotrace_decrypted": {"name": "留痕解密完成通知", "enabled": True,
                                 "title": "{机器名}留痕解密完成",
                                 "content": "留痕分析(MemoTrace)已完成解密导出。\n对象:{contact_name}\n消息:{msg_count}条 媒体:{media_count}个\n时间:{当前时间}",
                                 "throttle_minutes": 30},
        "backup_done": {"name": "备份完成通知", "enabled": True,
                        "title": "{机器名}备份完成",
                        "content": "备份类型:{backup_type}\n文件:{backup_file} ({backup_size})\n网盘上传:{upload_summary}\n渠道明细:\n{upload_details}\n时间:{当前时间}",
                        "throttle_minutes": 5},
        "backup_uploaded": {"name": "网盘上传完成通知", "enabled": True,
                            "title": "{机器名}网盘上传完成",
                            "content": "文件:{backup_file} ({backup_size})\n上传结果:{upload_summary}\n渠道明细:\n{upload_details}\n时间:{当前时间}",
                            "throttle_minutes": 5},
        "backup_failed": {"name": "备份失败通知", "enabled": True,
                          "title": "[警告]{机器名}备份失败",
                          "content": "备份类型:{backup_type}\n文件:{backup_file} ({backup_size})\n错误:{error}\n时间:{当前时间}",
                          "throttle_minutes": 5}
    }
    if os.path.exists(TEMPLATE_FILE):
        try:
            with open(TEMPLATE_FILE, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            for k, v in defaults.items():
                if k not in saved:
                    saved[k] = v
            return _migrate_templates(saved, defaults)
        except Exception:
            import traceback; traceback.print_exc()
            pass
    return defaults


def _migrate_templates(saved, defaults):
    """模板结构升级。

    旧版 backup_done 模板只描述「配置备份」（内容含 {backup_items}/{file_count}），
    与现在的统一备份/网盘上传通知（{backup_type}/{upload_summary}）对不上，
    检测到旧特征时改用新默认，避免「模板内容 ≠ 实际收到内容」。
    """
    old = saved.get('backup_done')
    if isinstance(old, dict):
        content = old.get('content', '') or ''
        if '{backup_items}' in content or '{file_count}' in content:
            saved['backup_done'] = dict(defaults['backup_done'])
    return saved


def save_templates(templates_data):
    # 合并写入：只更新传入的 key，避免单模板保存时覆盖掉其他模板
    existing = {}
    if os.path.exists(TEMPLATE_FILE):
        try:
            with open(TEMPLATE_FILE, 'r', encoding='utf-8') as f:
                existing = json.load(f) or {}
        except Exception:
            import traceback; traceback.print_exc()
            existing = {}
    if isinstance(templates_data, dict) and templates_data:
        for k, v in templates_data.items():
            existing[k] = v
    else:
        existing = templates_data
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(TEMPLATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)


# ──────────────── 多渠道配置 ────────────────

def _default_channels():
    """返回渠道默认配置"""
    ch = {}
    for cid, cdef in CHANNEL_DEFS.items():
        if not cdef["has_config"]:
            ch[cid] = {"enabled": True, "config": {}}
        else:
            ch[cid] = {"enabled": False, "config": {}}
            # 邮箱预设默认值
            if cid == "email":
                ch[cid]["config"] = {"provider": "qq"}
            elif cid == "bark":
                ch[cid]["config"] = {"server": "https://api.day.app"}
            elif cid == "webhook":
                ch[cid]["config"] = {"method": "POST"}
            elif cid == "openclaw":
                # OpenClaw 默认启用，接收人预填已与 ClawBot 建立会话的 @im.wechat ID（用户可改）
                ch[cid]["enabled"] = True
                ch[cid]["config"] = {"target": OPENCLAW_TARGET, "account": OPENCLAW_ACCOUNT}
    return ch


def load_channels():
    """加载渠道配置"""
    if os.path.exists(CHANNELS_FILE):
        try:
            with open(CHANNELS_FILE, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            # 合并新增渠道
            defaults = _default_channels()
            for cid in defaults:
                if cid not in saved:
                    saved[cid] = defaults[cid]
            return saved
        except Exception:
            import traceback; traceback.print_exc()
            pass
    return _default_channels()


def save_channels(channels_data):
    """保存渠道配置"""
    # 短信宝密码以明文上传，统一在此转 MD5（已是 32 位 hex 则保留，避免重复 MD5）
    smsbao = channels_data.get("smsbao", {})
    if isinstance(smsbao, dict) and smsbao.get("config"):
        smsbao["config"] = ensure_smsbao_pass_md5(smsbao["config"])
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CHANNELS_FILE, 'w', encoding='utf-8') as f:
        json.dump(channels_data, f, ensure_ascii=False, indent=2)


def channel_configured(channel_id, channel_data):
    """检查渠道是否已完成配置"""
    cdef = CHANNEL_DEFS.get(channel_id)
    if not cdef:
        return False
    if not cdef["has_config"]:
        return True  # openclaw 内置无需配置
    cfg = channel_data.get("config", {})
    fields = cdef.get("fields", [])
    if not fields:
        return True
    # 检查所有必填字段（不含可选字段和placeholder字段）
    # template = 短信宝自定义模板，留空表示沿用统一正文，故不算必填
    required = [f for f in fields
                if f.get("key") not in ("topic", "sound", "headers", "account", "template")]
    for f in required:
        v = cfg.get(f["key"], "")
        val = v.strip() if isinstance(v, str) else str(v)
        if not val:
            return False
    return True


def apply_email_presets(config):
    """根据选择的邮箱服务商自动填充 SMTP 配置"""
    provider = config.get("provider", "qq")
    presets = CHANNEL_DEFS["email"]["provider_presets"]
    if provider in presets and provider != "custom":
        preset = presets[provider]
        config["smtp_host"] = preset["smtp_host"]
        config["smtp_port"] = preset["smtp_port"]
    return config


def ensure_smsbao_pass_md5(config):
    """确保短信宝密码以 MD5 形式存储（前端已做，此处兜底）"""
    import re as _re
    passwd = config.get("pass", "").strip()
    if passwd and not _re.match(r'^[a-f0-9]{32}$', passwd):
        # 不是 32 位 hex，说明是明文密码，需要 MD5
        import hashlib as _hl
        config["pass"] = _hl.md5(passwd.encode()).hexdigest()
    return config


# ──────────────── 各渠道发送函数 ────────────────

def _http_post(url, data=None, headers=None, timeout=10):
    """简单 HTTP POST/GET（带 SSRF 防护：仅允许 http/https，禁止内网与云元数据地址）"""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https'):
            return False, f'不支持的协议: {parsed.scheme}'
        host = (parsed.hostname or '').lower()
        if not host:
            return False, '缺少主机名'
        # 禁止解析到内网 / 回环 / 链路本地 / 云元数据
        import socket
        try:
            infos = socket.getaddrinfo(host, None)
        except Exception:
            return False, '无法解析主机'
        for info in infos:
            ip = info[4][0]
            blocked = False
            if ip.startswith('127.') or ip == '::1' or ip.startswith('0.'):
                blocked = True
            elif ip.startswith('10.'):
                blocked = True
            elif ip.startswith('192.168.'):
                blocked = True
            elif ip.startswith('169.254.'):
                blocked = True
            elif ip.startswith('172.'):
                # 仅拦截私网 172.16.0.0/12（172.16-172.31），其余 172.x 为公网
                try:
                    second = int(ip.split('.')[1])
                    if 16 <= second <= 31:
                        blocked = True
                except (ValueError, IndexError):
                    blocked = True
            elif ip.startswith('fe80:') or ip.startswith('fc') or ip.startswith('fd'):
                blocked = True
            if blocked:
                return False, f'禁止访问内网/保留地址: {ip}'
        # 同时拒绝字面内网主机名
        if host in ('localhost', '0.0.0.0', '::1') or host.endswith('.local') or host.endswith('.internal'):
            return False, f'禁止访问内网主机: {host}'

        if headers is None:
            headers = {}
        if data is not None:
            if isinstance(data, dict):
                data = json.dumps(data)
                headers.setdefault("Content-Type", "application/json")
            data_bytes = data.encode('utf-8') if isinstance(data, str) else data
        else:
            data_bytes = None
        req = urlrequest.Request(url, data=data_bytes, headers=headers)
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            return True, resp.read().decode('utf-8', errors='replace')
    except URLError as e:
        return False, str(e)
    except Exception as e:
        return False, str(e)


def _send_openclaw(cfg, title, content, event_id=None, struct=None):
    """小龙虾 OpenClaw 微信通知（cfg 为兼容接口，实际使用内置配置）"""
    if not shutil.which(OPENCLAW_BIN) and not os.path.exists(OPENCLAW_BIN):
        openclaw_cmd = shutil.which("openclaw") or OPENCLAW_BIN
    else:
        openclaw_cmd = OPENCLAW_BIN
    if not os.path.exists(openclaw_cmd):
        return False, "openclaw 命令不存在"
    # 分字段纯文本（标题/类别/内容/机器名/IP/时间）
    message = struct["body"] if struct else (
        f"{title}\n" + content.replace('<br>', '\n').replace('<br/>', '\n').replace('<br />', '\n')
    )
    node_bin = os.path.dirname(OPENCLAW_BIN)
    # 收件人从渠道配置读取，缺失时回退环境变量，再回退内置默认（已与 ClawBot 建立会话的 @im.wechat ID）
    target = (cfg.get("target") or os.environ.get("NOTIFY_OPENCLAW_TARGET") or OPENCLAW_TARGET).strip()
    account = (cfg.get("account") or OPENCLAW_ACCOUNT).strip()
    if not target:
        return False, "未配置接收人微信 ID"
    # openclaw-weixin 通道要求微信 ID 必须以 @im.wechat 结尾（见通道 targetResolver.looksLikeId）
    if not target.endswith("@im.wechat"):
        return False, "接收人微信 ID 格式不正确：必须以 @im.wechat 结尾（当前为「%s」）" % target
    try:
        env = os.environ.copy()
        env['PATH'] = f"{node_bin}:{env.get('PATH', '')}"
        # 注意：openclaw message send 不加 --verbose 时会卡在等待确认（openclaw 已知 bug），
        # 导致子进程一直挂起；加 --verbose 可正常返回并输出真实结果/错误。
        cmd = [openclaw_cmd, "message", "send", "--channel", OPENCLAW_CHANNEL,
               "--account", account, "--target", target, "--message", message, "--verbose"]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
        out = (result.stdout or "") + (result.stderr or "")
        if result.returncode == 0 or "Sent via" in out or "delivered" in out.lower():
            return True, "已发送"
        # CLI 的 Config warnings 只是配置提示，不能当作真实错误展示给用户。
        clean = re.sub(r'\x1b\[[0-9;]*m', '', out)
        if "prepare failed" in clean or "sendMessage ret=-2" in clean or "contextToken missing" in clean:
            return False, "微信暂时无法主动发消息。请先在微信里给 ClawBot 发送任意一条消息，再重新扫码。"
        if "Unknown target" in clean:
            return False, "接收人微信 ID 无法识别，请检查通知配置中的接收人。"
        error_lines = []
        for line in clean.splitlines():
            text = line.strip().strip('│').strip()
            if re.search(r'OutboundDeliveryError|sendMessage|Unknown target|failed|timeout', text, re.I):
                error_lines.append(text)
        if error_lines:
            return False, error_lines[-1][:240]
        return False, "微信消息发送失败，请检查微信连接后重试。"
    except subprocess.TimeoutExpired:
        return False, "发送超时（openclaw 命令无响应，请检查 openclaw-gateway 服务与网络）"
    except Exception as e:
        return False, str(e)[:120]


def _send_email(cfg, title, content, event_id=None, struct=None):
    """邮箱通知。

    本机 IPv4 公网出口不可用，强制走 IPv6(AAAA)；用原生 socket 完成 SSL+SMTP，
    因为实测 smtplib.SMTP_SSL 在本环境 IPv6 下会被 QQ 直接重置连接、掩盖真实的
    535 登录错误，原生流程能露出 QQ 返回的真实报错（如授权码失效/服务未开启）。
    """
    import base64 as _b64
    smtp_host = cfg.get("smtp_host", "")
    smtp_port = int(cfg.get("smtp_port", 465))
    smtp_user = cfg.get("smtp_user", "")
    smtp_pass = cfg.get("smtp_pass", "")
    to_email = cfg.get("to_email", "")
    if not all([smtp_host, smtp_user, smtp_pass, to_email]):
        return False, "邮箱配置不完整"
    # 优先使用 struct 提供的分字段纯文本 + HTML 卡片；兼容旧签名
    if struct:
        # 纯文本部分：把内容里的 <br> 还原为换行、去除 HTML 标签，避免原样显示标签
        plain_content = re.sub(r'<br\s*/?>', '\n',
                               struct["body"].replace('<br/>', '<br>'))
        plain_content = re.sub(r'<[^>]*>', '', plain_content)
        html_content = struct.get("email") or _email_html(title, content, event_id, struct)
    else:
        plain_content = re.sub(r'<[^>]*>', '', content).replace('<br>', '\n').replace('<br/>', '\n')
        html_content = _email_html(title, plain_content, event_id)

    _orig_getaddrinfo = socket.getaddrinfo
    def _ipv6_only(h, p, *a, **k):
        return [x for x in _orig_getaddrinfo(h, p, socket.AF_INET6, socket.SOCK_STREAM)]
    socket.getaddrinfo = _ipv6_only
    try:
        sock = socket.create_connection((smtp_host, smtp_port), timeout=10)
        if smtp_port == 465:
            sock = ssl_mod.create_default_context().wrap_socket(sock, server_hostname=smtp_host)
        else:
            sock = ssl_mod.create_default_context().wrap_socket(sock, server_hostname=smtp_host)
            sock.write(b"STARTTLS\r\n")  # 端口非 465 时简单兼容，实际 QQ 统一走 465

        def _readline():
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = sock.recv(1)
                if not chunk:
                    raise ConnectionError("SMTP 连接被服务器关闭")
                buf += chunk
            return buf

        def _cmd(line):
            sock.sendall(line if line.endswith(b"\r\n") else line + b"\r\n")
            resp = _readline()
            # 多行回复以 "NNN-" 续行，需读到最后一行 "NNN "（空格）才结束
            while len(resp) >= 4 and resp[3:4] == b"-":
                resp = _readline()
            return resp

        _readline()  # 欢迎 220
        _cmd(b"EHLO ipv6.local\r\n")
        r = _cmd(b"AUTH LOGIN\r\n")
        if not r.startswith(b"334"):
            return False, f"SMTP 鉴权未就绪: {r.decode(errors='replace').strip()}"
        _cmd(_b64.b64encode(smtp_user.encode()) + b"\r\n")
        r = _cmd(_b64.b64encode(smtp_pass.encode()) + b"\r\n")
        if not r.startswith(b"235"):
            return False, f"登录失败: {r.decode(errors='replace').strip()}"
        _cmd(b"MAIL FROM:<" + smtp_user.encode() + b">\r\n")
        _cmd(b"RCPT TO:<" + to_email.encode() + b">\r\n")
        _cmd(b"DATA\r\n")
        # 组装邮件正文
        boundary = "boundary123456"
        body = (
            f"From: {smtp_user}\r\n"
            f"To: {to_email}\r\n"
            f"Subject: =?utf-8?b?{_b64.b64encode(title.encode()).decode()}?=\r\n"
            f"MIME-Version: 1.0\r\n"
            f"Content-Type: multipart/alternative; boundary=\"{boundary}\"\r\n"
            f"\r\n"
            f"--{boundary}\r\n"
            f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
            f"{plain_content}\r\n"
            f"--{boundary}\r\n"
            f"Content-Type: text/html; charset=utf-8\r\n\r\n"
            f"{html_content}\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        sock.sendall(body + b"\r\n.\r\n")
        _readline()
        _cmd(b"QUIT\r\n")
        return True, "已发送"
    except Exception as e:
        return False, str(e)[:200]
    finally:
        socket.getaddrinfo = _orig_getaddrinfo


def _send_iyuu(cfg, title, content, event_id=None, struct=None):
    """爱语飞飞（遵循官方 text/desp 接口，仅支持 <b>/<br>/<hr> 标签）"""
    token = cfg.get("token", "")
    if not token:
        return False, "Token 未配置"
    # 使用 format_message 预生成的 iyuu 排版（text=标题, desp=内容），绝无 <font> 等带色标签
    hostname = ""
    if struct and isinstance(struct, dict):
        hostname = (struct.get("hostname") or "").strip()
    if not hostname:
        hostname = (cfg.get("hostname") or "").strip()
    if not hostname:
        try:
            import socket as _socket
            hostname = _socket.gethostname() or ""
        except Exception:
            hostname = ""
    if struct:
        iyuu = struct["iyuu"]
        iyuu_text = iyuu["text"] if isinstance(iyuu, dict) else iyuu
        iyuu_desp = iyuu["desp"] if isinstance(iyuu, dict) else ""
    else:
        # 兼容旧签名：未传 struct 时退化为 text 单参数（设备名 + 标题）
        clean_title = (title or "").strip()
        prefix = f"[{hostname}]" if hostname else ""
        if prefix and clean_title.startswith(prefix):
            tail = clean_title[len(prefix):].lstrip(" :：-—")
            iyuu_text = f"{prefix}{tail}" if tail else prefix
        elif hostname and clean_title.startswith(hostname):
            tail = clean_title[len(hostname):].lstrip(" :：-—")
            iyuu_text = f"[{hostname}]{tail}" if tail else f"[{hostname}]"
        else:
            iyuu_text = f"{prefix}{clean_title}" if (prefix and clean_title) else (prefix or clean_title or "微信服务器")
        iyuu_desp = "<br>".join(
            ln.strip() for ln in content.split("\n")
            if ln.strip() and not ln.startswith("─") and not ln.startswith("📡")
        )
    try:
        url = f"https://iyuu.cn/{token}.send"
        # 官方文档要求 POST + x-www-form-urlencoded（text/desp 均必填）
        body = ("text=%s&desp=%s" % (
            urlrequest.quote(iyuu_text), urlrequest.quote(iyuu_desp)
        )).encode("utf-8")
        req = urlrequest.Request(
            url, data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            method="POST",
        )
        import urllib.error as _ue
        try:
            with urlrequest.urlopen(req, timeout=10) as r:
                resp = r.read().decode("utf-8", "replace")
                ok = True
        except _ue.HTTPError as he:
            resp = he.read().decode("utf-8", "replace")
            ok = (he.code == 200)
        except Exception as e:
            return False, str(e)[:100]
        if ok and ("ok" in str(resp).lower() or "success" in str(resp).lower() or resp.strip() == ""):
            return True, "已发送"
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _normalize_sms_sign(sign):
    """规范化短信签名为全角【】包裹、内文3~14字的形式，非法返回空串"""
    s = (sign or "").strip()
    if not s:
        return ""
    # 去掉已有的半角/全角括号（兼容用户已输入或漏输入括号的情况）
    if s.startswith("【") and s.endswith("】"):
        inner = s[1:-1]
    elif s.startswith("[") and s.endswith("]"):
        inner = s[1:-1]
    elif s.startswith("【"):
        inner = s[1:]
    elif s.endswith("】"):
        inner = s[:-1]
    else:
        inner = s
    inner = inner.strip()
    if not (3 <= len(inner) <= 14):
        return ""
    return f"【{inner}】"


def _smsbao_render_template(tpl, struct, title, content):
    """按用户自定义模板渲染短信内容。

    可用标签：{机器名} {当前时间} {标题} {级别} {服务名} {事项} {结果} {内容}
    「内容」取本次事件实际带出的内容项（多行时用空格连接，符合短信单行限制）。
    """
    parts = (struct or {}).get('parts') or {}
    hostname = (struct or {}).get('hostname') or socket.gethostname()
    now = (struct or {}).get('time') or datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    content_lines = parts.get('content') or []
    content_text = ' '.join(l.strip() for l in content_lines if l.strip())
    if not content_text:
        # 没有结构化内容时，退回正文（去掉格式行的「标签：」前缀，仅留值）
        vals = []
        for ln in (content or '').split('\n'):
            ln = ln.strip()
            if not ln:
                continue
            vals.append(ln.split('：', 1)[1].strip() if '：' in ln else ln)
        content_text = ' '.join(vals)
    mapping = {
        '机器名': hostname,
        '当前时间': now,
        '标题': title or '',
        '级别': parts.get('severity') or (struct or {}).get('sev_label', ''),
        '服务名': parts.get('service', ''),
        '事项': parts.get('item', ''),
        '结果': parts.get('result', ''),
        '内容': content_text,
        # 时间：优先用本次通知的时间戳，回退到发送时刻
        '时间': parts.get('time') or (struct or {}).get('time', ''),
    }
    out = tpl
    for k, v in mapping.items():
        out = out.replace('{%s}' % k, str(v if v is not None else ''))
    return out


def _send_smsbao(cfg, title, content, event_id=None, struct=None):
    """短信宝"""
    user = cfg.get("user", "")
    pwd = cfg.get("pass", "")
    phone = cfg.get("phone", "")
    raw_sign = cfg.get("sign", "")
    if not all([user, pwd, phone]):
        return False, "短信宝配置不完整"
    sign = _normalize_sms_sign(raw_sign)
    if not sign:
        return False, "短信签名未配置或格式不正确（只需填写签名文字，3～14字，系统自动加【】）"
    # 短信宝内容可独立定制：填了模板就用模板，否则用与其他渠道一致的正文
    tpl = (cfg.get("template") or "").strip()
    if tpl:
        raw_text = _smsbao_render_template(tpl, struct, title, content)
    else:
        # 优先用分字段纯文本（剥掉 HTML 标签）
        raw_text = re.sub(r'<[^>]*>', '', struct["body"] if struct else content)
    # 短信去装饰：剥掉分隔线(───)行，只留实质内容
    raw_lines = [ln for ln in raw_text.split("\n") if not ln.startswith("─")]
    text = f"{' '.join(l.strip() for l in raw_lines if l.strip())}{sign}"
    text = text[:300]  # 短信长度限制
    try:
        url = f"https://api.smsbao.com/sms?u={urlrequest.quote(user)}&p={urlrequest.quote(pwd)}&m={urlrequest.quote(phone)}&c={urlrequest.quote(text)}"
        ok, resp = _http_post(url)
        if ok and resp.strip() == "0":
            return True, "已发送"
        err_map = {"30": "密码错误", "40": "账户不存在", "41": "余额不足", "42": "账户过期",
                    "43": "IP 限制", "50": "内容敏感", "51": "手机号码不正确"}
        return False, err_map.get(resp.strip(), resp)
    except Exception as e:
        return False, str(e)[:100]


def _send_serverchan(cfg, title, content, event_id=None, struct=None):
    """Server酱"""
    sendkey = cfg.get("sendkey", "")
    if not sendkey:
        return False, "SendKey 未配置"
    try:
        url = f"https://sctapi.ftqq.com/{sendkey}.send"
        desp = struct["body"].replace('<br>', '\n').replace('<br/>', '\n') if struct else content.replace('<br>', '\n')
        data = {"title": title, "desp": desp}
        ok, resp = _http_post(url, data)
        if ok:
            try:
                r = json.loads(resp)
                if r.get("code") == 0:
                    return True, "已发送"
                return False, r.get("message", resp)
            except Exception:
                import traceback; traceback.print_exc()
                return True, "已发送" if "success" in resp.lower() else resp
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _send_bark(cfg, title, content, event_id=None, struct=None):
    """Bark"""
    key = cfg.get("key", "")
    server = cfg.get("server", "https://api.day.app").rstrip('/')
    sound = cfg.get("sound", "")
    if not key:
        return False, "Bark Key 未配置"
    try:
        body_text = struct["body"][:500] if struct else content[:500]
        url = f"{server}/{key}/{urlrequest.quote(title)}/{urlrequest.quote(body_text)}"
        if sound:
            url += f"?sound={urlrequest.quote(sound)}"
        ok, resp = _http_post(url)
        if ok:
            try:
                r = json.loads(resp)
                if r.get("code") == 200:
                    return True, "已发送"
                return False, r.get("message", resp)
            except Exception:
                import traceback; traceback.print_exc()
                return True, "已发送"
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _send_dingtalk(cfg, title, content, event_id=None, struct=None):
    """钉钉机器人"""
    webhook = cfg.get("webhook", "")
    secret = cfg.get("secret", "")
    if not webhook:
        return False, "Webhook 未配置"
    try:
        text = struct["body"].replace('<br>', '\n') if struct else content.replace('<br>', '\n')
        data = {"msgtype": "text", "text": {"content": f"{title}\n{text}"}}
        # 签名处理（简化）
        if secret:
            import hashlib
            import hmac
            import base64
            import time
            ts = str(round(time.time() * 1000))
            sign_str = f"{ts}\n{secret}"
            sign = base64.b64encode(hmac.new(secret.encode(), sign_str.encode(), hashlib.sha256).digest()).decode()
            webhook_url = f"{webhook}&timestamp={ts}&sign={sign}"
        else:
            webhook_url = webhook
        ok, resp = _http_post(webhook_url, data)
        if ok:
            try:
                r = json.loads(resp)
                if r.get("errcode") == 0:
                    return True, "已发送"
                return False, r.get("errmsg", resp)
            except Exception:
                import traceback; traceback.print_exc()
                return True, "已发送"
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _send_feishu(cfg, title, content, event_id=None, struct=None):
    """飞书机器人"""
    webhook = cfg.get("webhook", "")
    if not webhook:
        return False, "Webhook 未配置"
    try:
        text = struct["body"].replace('<br>', '\n') if struct else content.replace('<br>', '\n')
        data = {"msg_type": "text", "content": {"text": f"{title}\n{text}"}}
        ok, resp = _http_post(webhook, data)
        if ok:
            try:
                r = json.loads(resp)
                if r.get("code") == 0:
                    return True, "已发送"
                return False, r.get("msg", resp)
            except Exception:
                import traceback; traceback.print_exc()
                return True, "已发送"
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _send_telegram(cfg, title, content, event_id=None, struct=None):
    """Telegram Bot"""
    bot_token = cfg.get("bot_token", "")
    chat_id = cfg.get("chat_id", "")
    if not bot_token or not chat_id:
        return False, "Bot Token 或 Chat ID 未配置"
    try:
        text = (struct["body"].replace('<br>', '\n') if struct else
                re.sub(r'<[^>]*>', '', content).replace('<br>', '\n'))
        message = f"*{title}*\n{text}"
        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        data = {"chat_id": chat_id, "text": message[:4000], "parse_mode": "Markdown"}
        ok, resp = _http_post(url, data)
        if ok:
            try:
                r = json.loads(resp)
                if r.get("ok"):
                    return True, "已发送"
                return False, r.get("description", resp)
            except Exception:
                import traceback; traceback.print_exc()
                return True, "已发送"
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _send_pushplus(cfg, title, content, event_id=None, struct=None):
    """plusplus 推送加"""
    token = cfg.get("token", "")
    topic = cfg.get("topic", "")
    if not token:
        return False, "Token 未配置"
    try:
        text = struct["body"].replace('<br>', '\n') if struct else content.replace('<br>', '\n')
        data = {"token": token, "title": title, "content": f"<pre>{text}</pre>", "template": "html"}
        if topic:
            data["topic"] = topic
        ok, resp = _http_post("http://www.pushplus.plus/send", data)
        if ok:
            try:
                r = json.loads(resp)
                if r.get("code") == 200:
                    return True, "已发送"
                return False, r.get("msg", resp)
            except Exception:
                import traceback; traceback.print_exc()
                return True, "已发送"
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _send_discord(cfg, title, content, event_id=None, struct=None):
    """Discord Webhook"""
    webhook = cfg.get("webhook", "")
    if not webhook:
        return False, "Webhook 未配置"
    try:
        text = (struct["body"].replace('<br>', '\n') if struct else
                re.sub(r'<[^>]*>', '', content).replace('<br>', '\n'))
        # Discord embed 消息更美观，颜色跟随告警严重程度
        sev_level = _EVENT_META.get(event_id, ("", "warning"))[1]
        color = {"critical": 0xD93025, "warning": 0xF9AB00, "info": 0x188038}.get(sev_level, 0xF9AB00)
        data = {
            "embeds": [{
                "title": title,
                "description": text[:2000],
                "color": color,
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }]
        }
        ok, resp = _http_post(webhook, data)
        if ok:
            return True, "已发送" if resp.strip() == "" or "ok" in resp.lower() else resp
        return False, resp
    except Exception as e:
        return False, str(e)[:100]


def _send_webhook(cfg, title, content, event_id=None, struct=None):
    """自定义 Webhook"""
    url = cfg.get("url", "")
    method = cfg.get("method", "POST")
    headers_str = cfg.get("headers", "")
    body_tpl = cfg.get("body_template", '{"title": "{title}", "content": "{content}"}')
    if not url:
        return False, "Webhook URL 未配置"
    try:
        # 模板替换：默认用分字段 body，兼容 {title}/{content} 占位
        body_text = struct["body"] if struct else content
        body = body_tpl.replace("{title}", title).replace("{content}", body_text)
        # 解析 headers
        headers = {}
        if headers_str.strip():
            try:
                headers = json.loads(headers_str)
            except Exception:
                import traceback; traceback.print_exc()
                headers = {}
        if method.upper() == "GET":
            ok, resp = _http_post(url, headers=headers)
        else:
            ok, resp = _http_post(url, data=body, headers=headers)
        return ok, "已发送" if ok else resp
    except Exception as e:
        return False, str(e)[:100]


# ──────────────── 消息统一格式化（类型 emoji + 严重程度 + 排版）────────────────
# 所有通道在分发前都经过 format_message，保证微信/邮件/钉钉/飞书等格式一致。
# 微信普通文本消息不支持彩色字体，故用 emoji + 符号排版代替颜色。

# 严重程度级别 -> (严重程度 emoji, 严重程度标签/通知类别)
# 类别中文词映射：critical→严重🔴 / warning→警告🟡 / info→一般提醒🟢
_SEV_LABEL = {
    "critical": ("🔴", "严重"),
    "warning":  ("🟡", "警告"),
    "info":     ("🟢", "一般提醒"),
}

# event_id -> (类型 emoji, 严重程度级别)
_EVENT_META = {
    "wechat_offline":     ("📴", "critical"),
    "wechat_online":      ("📲", "info"),
    "openclaw_offline":   ("🦞", "critical"),
    "openclaw_online":    ("🦞", "info"),
    "memotrace_offline":  ("🔍", "critical"),
    "memotrace_online":   ("🔍", "info"),
    "ddns_offline":       ("🌐", "critical"),
    "ddns_online":        ("🌐", "info"),
    "disk_high":          ("💾", "critical"),
    "wechat_restart":     ("🔄", "info"),
    "password_change":    ("🔑", "info"),
    "rdp_vnc_password_change": ("🖥️", "info"),
    "cpu_high":           ("💻", "warning"),
    "memory_high":        ("🧠", "warning"),
    "ssl_expiring":       ("🔒", "warning"),
    "openclaw_model_changed": ("🦞", "info"),
    "memotrace_decrypted": ("🔍", "info"),
    "backup_done": ("📦", "info"),
    "backup_uploaded": ("☁", "info"),
    "backup_failed": ("❌", "critical"),
    "config_saved": ("💾", "info"),
}

# 严重程度 -> 邮件 HTML 颜色
_SEV_COLOR = {
    "critical": "#d93025",
    "warning":  "#f9ab00",
    "info":     "#188038",
}


# 新格式标题形如 "[wechat]面板系统通知" —— 这类标题不再叠加类型/级别 emoji，
# 级别已在正文头部「级别：」行里给出，避免重复。（测试通知带 [测试] 前缀）
_NEW_TITLE_RE = re.compile(r'^(?:\[测试\]\s*)?\[[^\]]+\](?:操作系统|面板系统|服务配置)通知$')

# 新格式正文由 notify_catalog.compose_content() 拼装，含「级别/服务名/事项/结果/内容/时间」格式行。
# 不能靠「首行是不是级别行」来判定——用户可在「通知格式」卡片里自由拖拽行顺序，
# 「级别」行完全可能被拖到后面甚至最末。因此改为由调用方显式传入 new_format 标志。
def _detect_new_format(content, explicit=None):
    """判定正文是否为新版结构化格式。

    explicit 为 True/False 时直接采用；为 None 时退回旧口径（首行是「级别：」）。
    """
    if explicit is not None:
        return bool(explicit)
    return bool(content) and content.startswith('级别：')


def format_message(event_id, title, content, is_test=False, meta=None, new_format=None):
    """统一美化标题与正文，所有通道共用。

    返回结构化字典，各通道按需渲染：
      display_title: 类型emoji + 严重程度emoji + 原title（纯文本通道用）
      body:          纯文本排版（纯文本通道用：标题/类别/内容）
      iyuu:          HTML 标签排版（爱语飞飞用，仅 <b>/<br>，≤200字）
      email:         HTML 卡片排版（邮件用，彩色色条 + 分字段）
    其余字段供富文本通道取用。
    """
    meta = meta or {}
    m = _EVENT_META.get(event_id, ("🔔", "warning"))
    type_emoji, sev_level = m
    sev_emoji, sev_label = _SEV_LABEL.get(sev_level, ("🟡", "警告"))
    sev_color = _SEV_COLOR.get(sev_level, "#f9ab00")
    if _NEW_TITLE_RE.match(title or ''):
        display_title = title
    else:
        display_title = f"{type_emoji}{sev_emoji} {title}"

    # 新版正文自带格式行，此时不再套旧的「通知标题/通知类别/通知内容」外壳，避免重复。
    is_new = _detect_new_format(content, new_format)
    body_lines = []
    if is_new:
        # 新格式：正文即最终排版，原样输出
        body_lines.append(content.rstrip())
    else:
        if "标题名：" not in content:
            body_lines.append(f"通知标题：{title}")
        body_lines.append(f"通知类别：{sev_emoji}{sev_label}")
        body_lines.append("通知内容：")
        for ln in content.split("\n"):
            if ln.strip():
                body_lines.append(ln.rstrip())
    body = "\n".join(body_lines)

    struct = {
        "event_id": event_id,
        "type_emoji": type_emoji,
        "sev_emoji": sev_emoji,
        "sev_label": sev_label,
        "sev_level": sev_level,
        "sev_color": sev_color,
        "title": title,
        "content": content,
        "display_title": display_title,
        "body": body,
        "hostname": meta.get("hostname", ""),
        "ip": meta.get("ip", ""),
        "time": meta.get("time", ""),
        "new_format": is_new,
        # 结构化字段（短信宝自定义模板按标签取值）
        "parts": meta.get("parts") or {},
    }
    # 爱语飞飞专用 HTML 排版（仅 <b>/<br>，≤200 字）
    struct["iyuu"] = _render_iyuu(struct)
    # 邮件专用 HTML 卡片
    emeta = dict(meta)
    emeta['new_format'] = is_new
    struct["email"] = _email_html(title, content, event_id, emeta)
    return struct


def _render_iyuu(s):
    """爱语飞飞排版（遵循官方 text/desp 双参数接口）：
    - text（设备名称 + 通知标题）：形如 "[wechat]微信已恢复"，App 把整段显示在「设备名称 / 消息标题」
    - desp（通知内容）：<hr> 分隔线 + <b> 通知类别/正文</b>，各块之间用 <br><hr> 分隔
    仅允许 <b>/<br>/<hr> 三类标签。text 较短不会触发 413；desp 过长时按 quote 后长度截断。
    返回 dict: {"text": ..., "desp": ...}
    """
    import re as _re
    # 先把完整标题保存：模板里 [机器名]xxx 或 {机器名}xxx 都已经被替换过 hostname
    full_title = s["title"].strip() if s.get("title") else ""
    # 为了 desp 不重复，下面的 cat_html/正文里不必再放标题一次
    # text：拼成 [机器名]通知标题（如 "[wechat]微信已恢复"）。若模板已自带 [机器名] 前缀则不重复
    hostname = s.get("hostname") or ""
    if hostname and full_title.startswith(f"[{hostname}]"):
        tail = full_title[len(f"[{hostname}]"):].lstrip(" :：-—")
        text = f"[{hostname}]{tail}" if tail else f"[{hostname}]"
    elif hostname and full_title.startswith(hostname):
        tail = full_title[len(hostname):].lstrip(" :：-—")
        text = f"[{hostname}]{tail}" if tail else f"[{hostname}]"
    else:
        text = f"[{hostname}]{full_title}" if hostname else (full_title or "微信服务器")
    # 通知类别：<b> 加粗 + emoji，纯文字
    cat_html = f'<b>{s["sev_emoji"]} 通知类别：{s["sev_label"]}</b>'
    # 通知内容：逐行 strip 掉装饰行
    content_lines = [ln.strip() for ln in s["content"].split("\n")
                     if ln.strip() and not ln.startswith("─") and not ln.startswith("📡")]
    # desp 只放「通知类别」+「正文」，标题已包含在 text 里避免重复
    # 新正文自带格式行（级别/服务名/…），不再重复输出类别外壳
    blocks = ([] if s.get("new_format") else [cat_html]) + content_lines
    desp = "<hr>" + "<br><hr>".join(blocks)
    # desp 过长时按 quote 后长度截断（上限取 1900 留余量，避免 413）
    if len(urlrequest.quote(desp)) > 1900:
        while desp and len(urlrequest.quote(desp)) > 1900:
            desp = desp[:-1]
    return {"text": text, "desp": desp}


def _email_html(title, content, event_id=None, meta=None):
    """根据纯文本正文生成带严重程度色条的邮件 HTML（分字段排版）。"""
    meta = meta or {}
    sev_level = _EVENT_META.get(event_id, ("", "warning"))[1]
    sev_emoji, sev_label = _SEV_LABEL.get(sev_level, ("🟡", "警告"))
    color = _SEV_COLOR.get(sev_level, "#f9ab00")
    esc = content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    esc = esc.replace("\n", "<br>\n")
    # 模板内容里可能自带 <br> 作为换行，转义前已变成 &lt;br&gt;，这里还原为真实换行
    esc = esc.replace("&lt;br&gt;", "<br>")
    # 新正文自带格式行（级别/服务名/…），不再重复输出「通知类别」外壳
    cat_block = ('' if meta.get('new_format')
                 else f'<div style="margin-bottom:10px"><b style="color:{color}">{sev_emoji} 通知类别：{sev_label}</b></div>')
    return f"""<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:560px;margin:0 auto;border:1px solid #e0e0e0;border-radius:10px;overflow:hidden">
  <div style="background:{color};color:#fff;padding:10px 16px;font-size:15px;font-weight:600">{title}</div>
  <div style="padding:16px;line-height:1.7;font-size:14px;color:#222">
    {cat_block}
    <div style="margin-bottom:10px">{esc}</div>
  </div>
</div>"""


# 渠道发送函数映射
SENDERS = {
    "openclaw": _send_openclaw,
    "email": _send_email,
    "iyuu": _send_iyuu,
    "smsbao": _send_smsbao,
    "serverchan": _send_serverchan,
    "bark": _send_bark,
    "dingtalk": _send_dingtalk,
    "feishu": _send_feishu,
    "telegram": _send_telegram,
    "pushplus": _send_pushplus,
    "discord": _send_discord,
    "webhook": _send_webhook,
}


# ──────────────── 通知核心 ────────────────

def check_throttle(event_id, throttle_minutes):
    """频率限制检查"""
    throttle = {}
    if os.path.exists(THROTTLE_FILE):
        try:
            with open(THROTTLE_FILE, 'r') as f:
                throttle = json.load(f)
        except Exception:
            import traceback; traceback.print_exc()
            pass
    now = datetime.now().timestamp()
    last = throttle.get(event_id, 0)
    if now - last < throttle_minutes * 60:
        return False
    throttle[event_id] = now
    with open(THROTTLE_FILE, 'w') as f:
        json.dump(throttle, f)
    return True


def write_notify_queue(event_id, title, content, hostname, now_str):
    """写入通知队列"""
    queue = []
    if os.path.exists(NOTIFY_QUEUE):
        try:
            with open(NOTIFY_QUEUE, 'r') as f:
                queue = json.load(f)
        except Exception:
            import traceback; traceback.print_exc()
            pass
    queue.append({
        'id': event_id, 'title': title, 'content': content,
        'time': now_str, 'ts': int(datetime.now().timestamp()), 'host': hostname
    })
    if len(queue) > 50:
        queue = queue[-50:]
    with open(NOTIFY_QUEUE, 'w') as f:
        json.dump(queue, f, ensure_ascii=False)


def get_notify_queue(limit=20, with_content=False):
    """读取最近的通知事件队列（供仪表盘告警时间线展示）。

    返回倒序列表（最新在前），默认裁剪掉 content 正文避免响应过大；
    with_content=True 时附带截断后的正文（通知记录页核对用）。
    is_test 标记由 title 的 [测试] 前缀判定，便于前端样式区分。
    """
    queue = []
    if os.path.exists(NOTIFY_QUEUE):
        try:
            with open(NOTIFY_QUEUE, 'r', encoding='utf-8') as f:
                queue = json.load(f) or []
        except Exception:
            queue = []
    items = []
    for q in queue:
        title = q.get('title', '') or ''
        item = {
            'id': q.get('id', ''),
            'title': title,
            'time': q.get('time', ''),
            'ts': q.get('ts', 0),
            'host': q.get('host', ''),
            'is_test': title.startswith('[测试]'),
        }
        if with_content:
            item['content'] = (q.get('content', '') or '')[:1200]
        items.append(item)
    items.reverse()  # 最新在前
    if limit and len(items) > limit:
        items = items[:limit]
    return items


def send_notification_v2(event_id, is_test=False, **kwargs):
    """多渠道通知发送（并发推送到所有启用的渠道）

    正文来源：用户在通知页按「内容大类卡片 → 复选框」勾选的内容项，
    由 notify_catalog.build_message() 拼装；模板只负责事件开关与静默分钟数。
    is_test=True 时，标题加 [测试] 前缀。
    """
    config = load_env()
    if not is_test and config.get('NOTIFY_ENABLED', 'false') != 'true':
        return False, '通知未启用'

    templates = load_templates()
    tpl = templates.get(event_id)
    if not tpl or not tpl.get('enabled', True):
        return False, f'模板 {event_id} 未启用'

    # 阈值告警必须携带触发时的指标值，禁止回退到实时快照，
    # 否则会出现“阈值设为 90% 但正文显示 60%/85%”的数值不一致。
    _threshold_metric = {'cpu_high': 'cpu_percent', 'memory_high': 'memory_percent',
                         'disk_high': 'disk_percent'}.get(event_id)
    if _threshold_metric and kwargs.get(_threshold_metric) in (None, ''):
        return False, f'缺少触发指标 {_threshold_metric}，已阻止发送以避免数值不一致'

    throttle_min = tpl.get('throttle_minutes', 10)
    if not is_test and not check_throttle(event_id, throttle_min):
        return False, f'频率限制中({throttle_min}分钟)'

    hostname = socket.gethostname()
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    # ── 正文：按用户勾选的内容项拼装（模板正文仅作兜底）──
    title = tpl.get('title', '')
    content = tpl.get('content', '')
    parts = {}
    try:
        from . import notify_catalog
        tags = notify_catalog.load_tags()
        selection = tags['selection']
        # 目录里已知的事件：一律用新格式（格式行 + 平铺内容项），
        # 即便本次没勾选任何内容项，也保留格式行并给出提示，不回落到旧模板正文。
        if event_id in notify_catalog.EVENT_MAP:
            t2, p2 = notify_catalog.build_parts(event_id, kwargs, selection,
                                                tags.get('order'))
            if t2:
                title = t2
            parts = p2
            content = notify_catalog.compose_content(p2, tags.get('order'))
        elif notify_catalog.selected_for_event(event_id, selection):
            t2, p2 = notify_catalog.build_parts(event_id, kwargs, selection,
                                                tags.get('order'))
            if t2:
                title = t2
            parts = p2
            content = notify_catalog.compose_content(p2, tags.get('order'))
    except Exception:
        pass

    title = title.replace('{机器名}', hostname).replace('{当前时间}', now)
    content = content.replace('{机器名}', hostname).replace('{当前时间}', now)
    for k, v in kwargs.items():
        title = title.replace(f'{{{k}}}', str(v))
        content = content.replace(f'{{{k}}}', str(v))
    if is_test:
        title = '[测试] ' + title

    # 统一格式化：注入类型 emoji + 严重程度 + 排版（所有通道一致），返回结构化 dict
    # IP/域名：本机局域网 IP + 反代主站点域名（从 Caddyfile 解析）
    lan_ip = get_lan_ip()
    domain = get_proxy_domain()
    ip_field = f"{lan_ip} / https://{domain}" if domain else lan_ip
    struct = format_message(event_id, title, content, is_test,
                            meta={"hostname": hostname, "ip": ip_field, "time": now,
                                  "parts": parts},
                            new_format=bool(parts))

    write_notify_queue(event_id, struct["display_title"], struct["body"], hostname, now)

    # 获取所有已启用且配置完成的渠道
    channels = load_channels()
    results = []
    for cid, cdata in channels.items():
        if not cdata.get("enabled", False):
            continue
        if not channel_configured(cid, cdata):
            continue
        sender = SENDERS.get(cid)
        if not sender:
            continue
        cname = CHANNEL_DEFS.get(cid, {}).get("name", cid)
        try:
            ok, detail = sender(cdata.get("config", {}), struct["display_title"],
                                 struct["body"], event_id, struct)
            tag = "✓" if ok else "✗" + str(detail)
            results.append(f"{cname}: {tag}")
        except Exception as e:
            results.append(f"{cname}: ✗({str(e)[:30]})")

    if results:
        return True, f'{tpl.get("name", event_id)} 已发送 → {" | ".join(results)}'
    return True, f'{tpl.get("name", event_id)} 已写入队列（未启用任何渠道）'


def send_event(event_id, **kwargs):
    """供心跳脚本等外部调用方使用的模板化发送入口。

    与 broadcast_to_channels 的区别：走完整模板系统（标题/内容用用户在面板
    配置的模板，自动替换 {机器名}/{当前时间}/{cpu_percent} 等变量），
    并自带频率限制（模板的 throttle_minutes）。
    kwargs 传入各事件专属变量，例如 cpu_high 传 cpu_percent=95。
    """
    try:
        return send_notification_v2(event_id, is_test=False, **kwargs)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return False, f'send_event 异常: {e}'


def broadcast_to_channels(title, content, event_id=None):
    """广播通知到所有已启用且配置完成的渠道（不经过模板和频率限制）
    供心跳脚本等外部调用方直接推送
    """
    # 统一格式化（event_id 未知时回退默认 emoji）
    lan_ip = get_lan_ip()
    domain = get_proxy_domain()
    ip_field = f"{lan_ip} / https://{domain}" if domain else lan_ip
    struct = format_message(event_id or "custom", title, content,
                             meta={"hostname": socket.gethostname(),
                                   "ip": ip_field,
                                   "time": datetime.now().strftime('%Y-%m-%d %H:%M:%S')})
    channels = load_channels()
    results = []
    for cid, cdata in channels.items():
        if not cdata.get("enabled", False):
            continue
        if not channel_configured(cid, cdata):
            continue
        sender = SENDERS.get(cid)
        if not sender:
            continue
        cname = CHANNEL_DEFS.get(cid, {}).get("name", cid)
        try:
            ok, detail = sender(cdata.get("config", {}), struct["display_title"],
                                 struct["body"], event_id, struct)
            tag = "✓" if ok else "✗" + str(detail)
            results.append(f"{cname}: {tag}")
        except Exception as e:
            results.append(f"{cname}: ✗({str(e)[:30]})")
    return results


def send_notification(event, custom_title=None, custom_content=None):
    """旧版兼容接口"""
    config = load_env()
    if config.get('NOTIFY_ENABLED', 'false') != 'true':
        return False, '通知未启用'
    hostname = socket.gethostname()
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    if custom_title:
        title = custom_title
    else:
        title = config.get('NOTIFY_TITLE', '{机器名}微信掉线通知').replace('{机器名}', hostname)
    if custom_content:
        content = custom_content
    else:
        content = config.get('NOTIFY_CONTENT', '').replace('{当前时间}', now)
        content = content.replace('{机器名}', hostname)
    write_notify_queue(event or 'generic', title, content, hostname, now)
    # 也尝试多渠道发送
    channels = load_channels()
    results = []
    for cid, cdata in channels.items():
        if not cdata.get("enabled", False):
            continue
        if not channel_configured(cid, cdata):
            continue
        sender = SENDERS.get(cid)
        if not sender:
            continue
        cname = CHANNEL_DEFS.get(cid, {}).get("name", cid)
        try:
            ok, _ = sender(cdata.get("config", {}), title, content, event or "custom")
            results.append(f"{cname}: {'✓' if ok else '✗'}")
        except Exception:
            import traceback; traceback.print_exc()
            results.append(f"{cname}: ✗")
    return True, f'已发送 → {" | ".join(results)}' if results else '已写入队列（未启用任何渠道）'


def test_channel(channel_id):
    """测试单个渠道是否配置正确"""
    cdef = CHANNEL_DEFS.get(channel_id)
    if not cdef:
        return False, f"未知渠道: {channel_id}"
    channels = load_channels()
    cdata = channels.get(channel_id, {})
    if not channel_configured(channel_id, cdata):
        return False, f"{cdef['name']} 配置不完整，请先填写必要参数"
    sender = SENDERS.get(channel_id)
    if not sender:
        return False, f"{cdef['name']} 发送器不可用"
    try:
        hostname = socket.gethostname()
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        lan_ip = get_lan_ip()
        domain = get_proxy_domain()
        ip_field = f"{lan_ip} / https://{domain}" if domain else lan_ip
        test_title = f"{cdef['name']} 通知测试"
        test_content = f"这是一条来自 {hostname} 的测试消息。"
        struct = format_message("custom", test_title, test_content, True,
                                meta={"hostname": hostname, "ip": ip_field, "time": now})
        ok, detail = sender(cdata.get("config", {}), struct["display_title"],
                            struct["body"], "custom", struct)
        if ok:
            return True, f"{cdef['name']} 测试成功 — {detail}"
        return False, f"{cdef['name']} 测试失败: {detail}"
    except Exception as e:
        return False, f"{cdef['name']} 测试异常: {str(e)[:100]}"
