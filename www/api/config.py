# -*- coding: utf-8 -*-
"""
路径常量 + 环境变量加载/保存
"""
import os
import re
import json

WECHAT_ROOT = "/wechat"
CONFIG_DIR = f"{WECHAT_ROOT}/www/config"
ENV_FILE = f"{CONFIG_DIR}/env.sh"
LOG_DIR = f"{WECHAT_ROOT}/logs"
SSL_DIR = f"{WECHAT_ROOT}/ssl"
PANEL_PASS_FILE = f"{CONFIG_DIR}/.panel_passwd"
UI_PREFS_FILE = f"{CONFIG_DIR}/ui_prefs.json"
TEMPLATE_FILE = f"{CONFIG_DIR}/notify_templates.json"
NOTIFY_TAGS_FILE = f"{CONFIG_DIR}/notify_tags.json"
THROTTLE_FILE = f"{CONFIG_DIR}/.notify_throttle.json"
CHANNELS_FILE = f"{CONFIG_DIR}/notify_channels.json"
LOGIN_SECURITY_FILE = f"{CONFIG_DIR}/login_security.json"
MONITOR_FILE = f"{LOG_DIR}/monitor.json"
PROXY_FILE = f"{CONFIG_DIR}/proxy.json"
BACKUP_DIR = f"{CONFIG_DIR}/backups"
CHAT_BACKUP_DIR = f"{WECHAT_ROOT}/backup"
CHAT_FILES_DIR = f"{WECHAT_ROOT}/files"
DDNS_CONFIG = '/wechat/ddns-go/.ddns_go_config.yaml'

SESSION_TIMEOUT = 28800  # 登录有效期8小时（未勾选"记住我"时），避免频繁掉线导致页面空白
SESSION_LONG_TIMEOUT = 2592000  # 记住我：30天


def load_env():
    config = {}
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, 'r', encoding='utf-8') as f:
            for line in f:
                m = re.match(r'^(\w+)\s*=\s*["\']?(.*?)["\']?\s*$', line.strip())
                if m:
                    val = m.group(2).strip('"').strip("'")
                    config[m.group(1)] = val
    return config


def save_env_batch(data):
    existing = {}
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, 'r', encoding='utf-8') as f:
            for line in f:
                m = re.match(r'^(\w+)\s*=\s*["\']?(.*?)["\']?\s*$', line.strip())
                if m:
                    existing[m.group(1)] = m.group(2).strip('"').strip("'")

    known = [
        'VNC_PORT', 'NOVNC_PORT', 'VNC_RESOLUTION', 'DOMAIN_NAME', 'DOMAIN_ENABLED',
        'NGINX_ENABLED', 'NGINX_CONF', 'SSL_ENABLED', 'SSL_CERT_FILE', 'SSL_KEY_FILE', 'SSL_AUTO_RENEW',
        'DDNS_ENABLED', 'DDNS_PORT', 'NOTIFY_ENABLED', 'NOTIFY_TITLE',
        'NOTIFY_CONTENT', 'SHURUFA_ENABLED', 'VNC_PASSWORD_SET', 'RDP_PASSWORD_SET', 'HEARTBEAT_INTERVAL',
        'LOG_RETENTION_DAYS', 'WECHAT_VERSION', 'PANEL_PASSWORD',
        'NOTIFY_OFFLINE_ENABLED', 'NOTIFY_RESTART_ENABLED', 'NOTIFY_PASSWD_ENABLED',
        'NOTIFY_CPU_ENABLED', 'NOTIFY_MEM_ENABLED', 'NOTIFY_DISK_ENABLED', 'NOTIFY_SSL_ENABLED',
        'NOTIFY_CPU_THRESHOLD', 'NOTIFY_MEM_THRESHOLD', 'NOTIFY_DISK_THRESHOLD',
        'NOTIFY_DISK_FREE_LEVELS', 'NOTIFY_SSL_WARN_DAYS',
        'NOTIFY_THROTTLE_OFFLINE', 'NOTIFY_THROTTLE_RESTART', 'NOTIFY_THROTTLE_PASSWD',
        'NOTIFY_THROTTLE_CPU', 'NOTIFY_THROTTLE_MEM', 'NOTIFY_THROTTLE_DISK',
        'OPENCLAW_PORT', 'MEMOTRACE_PORT', 'API_PORT',
        'NOTIFY_OPENCLAW_ENABLED', 'NOTIFY_MEMOTRACE_ENABLED',
        'NOTIFY_THROTTLE_OPENCLAW', 'NOTIFY_THROTTLE_MEMOTRACE',
        'RDP_USER',
        # 备份/模型保护等扩展配置：面板保存时必须保留
        'BACKUP_TRANSPORT', 'BACKUP_REMOTE', 'BACKUP_RCLONE_REMOTE',
        'BACKUP_WEBDAV_URL', 'BACKUP_WEBDAV_USER', 'BACKUP_WEBDAV_PASS',
        'BACKUP_GPG_PASSPHRASE', 'BACKUP_ALIYUNPAN_PATH', 'BACKUP_BAIDU_PATH',
        'BACKUP_RETENTION_DAYS', 'BACKUP_HOUR', 'BACKUP_MINUTE',
        'BACKUP_ENABLE_SCP', 'BACKUP_ENABLE_RCLONE', 'BACKUP_ENABLE_WEBDAV',
        'BACKUP_ENABLE_ALIYUNPAN', 'BACKUP_ENABLE_BAIDU',
        'MODEL_GUARD_DISABLE',
    ]
    for k, v in data.items():
        if k in known or k.startswith('VNC_') or k.startswith('NOVNC_'):
            existing[k] = v

    with open(ENV_FILE, 'w', encoding='utf-8') as f:
        f.write('#!/bin/bash\n')
        f.write('# ============================================\n')
        f.write('# 环境变量配置 - 乾明Linux微信运维管理面板\n')
        f.write('# 作者：乾明工作室 \n')
        f.write('# ============================================\n\n')
        f.write('# ---- 端口配置 ----\n')
        f.write(f'VNC_PORT="{existing.get("VNC_PORT", "5901")}"\n')
        f.write(f'NOVNC_PORT="{existing.get("NOVNC_PORT", "6080")}"\n\n')
        f.write('# ---- 应用服务端口 ----\n')
        f.write(f'OPENCLAW_PORT="{existing.get("OPENCLAW_PORT", "18789")}"\n')
        f.write(f'MEMOTRACE_PORT="{existing.get("MEMOTRACE_PORT", "8091")}"\n\n')
        f.write('# ---- 显示配置 ----\n')
        f.write(f'VNC_RESOLUTION="{existing.get("VNC_RESOLUTION", "1920x1080")}"\n\n')
        f.write('# ---- 域名配置 ----\n')
        f.write(f'DOMAIN_NAME="{existing.get("DOMAIN_NAME", "")}"\n')
        f.write(f'DOMAIN_ENABLED="{existing.get("DOMAIN_ENABLED", "false")}"\n\n')
        f.write('# ---- 反向代理配置 ----\n')
        f.write(f'NGINX_ENABLED="{existing.get("NGINX_ENABLED", "false")}"\n')
        f.write(f'NGINX_CONF="{existing.get("NGINX_CONF", "/etc/caddy/Caddyfile")}"\n\n')
        f.write('# ---- SSL配置 ----\n')
        f.write(f'SSL_ENABLED="{existing.get("SSL_ENABLED", "false")}"\n')
        f.write(f'SSL_CERT_FILE="{existing.get("SSL_CERT_FILE", "/wechat/ssl/full.crt")}"\n')
        f.write(f'SSL_KEY_FILE="{existing.get("SSL_KEY_FILE", "/wechat/ssl/private.key")}"\n')
        f.write(f'SSL_AUTO_RENEW="{existing.get("SSL_AUTO_RENEW", "false")}"\n\n')
        f.write('# ---- DDNS-GO配置 ----\n')
        f.write(f'DDNS_ENABLED="{existing.get("DDNS_ENABLED", "false")}"\n')
        f.write(f'DDNS_PORT="{existing.get("DDNS_PORT", "9876")}"\n\n')
        f.write('# ---- 通知配置 ----\n')
        f.write(f'NOTIFY_ENABLED="{existing.get("NOTIFY_ENABLED", "false")}"\n')
        f.write(f'NOTIFY_TITLE="{existing.get("NOTIFY_TITLE", "{机器名}微信掉线通知")}"\n')
        f.write(f'NOTIFY_CONTENT="{existing.get("NOTIFY_CONTENT", "您的Linux微信已掉线。<br>{当前时间}")}"\n\n')
        f.write('# ---- 输入法配置 ----\n')
        f.write(f'SHURUFA_ENABLED="{existing.get("SHURUFA_ENABLED", "false")}"\n\n')
        f.write('# ---- VNC密码 ----\n')
        f.write(f'VNC_PASSWORD_SET="{existing.get("VNC_PASSWORD_SET", "false")}"\n\n')
        f.write('# ---- RDP登录密码 ----\n')
        f.write(f'RDP_PASSWORD_SET="{existing.get("RDP_PASSWORD_SET", "false")}"\n')
        f.write(f'RDP_USER="{existing.get("RDP_USER", "Administrator")}"\n\n')
        f.write('# ---- 心跳间隔(秒) ----\n')
        f.write(f'HEARTBEAT_INTERVAL="{existing.get("HEARTBEAT_INTERVAL", "30")}"\n\n')
        f.write('# ---- 日志保留天数 ----\n')
        f.write(f'LOG_RETENTION_DAYS="{existing.get("LOG_RETENTION_DAYS", "30")}"\n\n')
        f.write('# ---- 微信安装版本 ----\n')
        f.write(f'WECHAT_VERSION="{existing.get("WECHAT_VERSION", "")}"\n')
        # 保留上面未显式写入的扩展键（BACKUP_* / 端口等），避免面板保存时丢失
        core_keys = {
            'VNC_PORT', 'NOVNC_PORT', 'OPENCLAW_PORT', 'MEMOTRACE_PORT', 'VNC_RESOLUTION',
            'DOMAIN_NAME', 'DOMAIN_ENABLED', 'NGINX_ENABLED', 'NGINX_CONF',
            'SSL_ENABLED', 'SSL_CERT_FILE', 'SSL_KEY_FILE', 'SSL_AUTO_RENEW',
            'DDNS_ENABLED', 'DDNS_PORT', 'NOTIFY_ENABLED', 'NOTIFY_TITLE',
            'NOTIFY_TITLE', 'NOTIFY_CONTENT', 'SHURUFA_ENABLED', 'VNC_PASSWORD_SET',
            'RDP_PASSWORD_SET', 'RDP_USER', 'HEARTBEAT_INTERVAL', 'LOG_RETENTION_DAYS',
            'WECHAT_VERSION',
        }
        extra = [(k, v) for k, v in existing.items() if k not in core_keys]
        if extra:
            f.write('\n# ---- 扩展配置（面板保留）----\n')
            for k, v in extra:
                f.write(f'{k}="{v}"\n')
    os.chmod(ENV_FILE, 0o600)
    return True


def _hash_password(new_pass):
    """返回 pbkdf2_hmac 单向哈希存储串 pbkdf2:<salt_hex>:<hash_hex>"""
    import hashlib, os as _os
    salt = _os.urandom(16)
    dk = hashlib.pbkdf2_hmac('sha256', new_pass.encode('utf-8'), salt, 200000)
    return 'pbkdf2:' + salt.hex() + ':' + dk.hex()


def load_panel_password():
    """读取存储串（哈希或旧明文）。文件不存在时不返回弱默认密码。"""
    if os.path.exists(PANEL_PASS_FILE):
        with open(PANEL_PASS_FILE, 'r', errors='ignore') as f:
            return f.read().strip()
    return ''  # 无默认弱密码，必须由安装流程设置


def _safe_compare(a, b):
    """兼容 compare_digest 不存在的 Python 环境（部分精简版 hashlib 无该属性）"""
    try:
        import hmac
        return hmac.compare_digest(a, b)
    except Exception:
        return a == b


def verify_panel_password(input_pass):
    """校验密码：兼容旧明文存储，校验成功时自动升级为哈希存储。"""
    import hashlib, os as _os
    if not os.path.exists(PANEL_PASS_FILE):
        return False
    with open(PANEL_PASS_FILE, 'r', errors='ignore') as f:
        stored = f.read().strip()
    if not stored:
        return False
    if stored.startswith('pbkdf2:'):
        try:
            _, salt_hex, hash_hex = stored.split(':', 2)
            salt = bytes.fromhex(salt_hex)
            dk = hashlib.pbkdf2_hmac('sha256', input_pass.encode('utf-8'), salt, 200000)
            return _safe_compare(dk.hex(), hash_hex)
        except Exception:
            return False
    else:
        # 旧明文存储：兼容比对，成功后升级为哈希
        ok = (input_pass == stored)
        if ok:
            try:
                with open(PANEL_PASS_FILE, 'w') as f:
                    f.write(_hash_password(input_pass))
            except Exception:
                pass
        return ok


def set_panel_password(new_pass):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(PANEL_PASS_FILE, 'w') as f:
        f.write(_hash_password(new_pass))
    try:
        os.chmod(PANEL_PASS_FILE, 0o600)
    except Exception:
        pass
    return True


# ── UI 主题偏好（服务端持久化，跨域名/刷新共享）──
_VALID_THEMES = ('dark', 'light', 'auto')

def load_ui_theme():
    """读取已保存的界面主题，默认深色。"""
    try:
        if os.path.exists(UI_PREFS_FILE):
            with open(UI_PREFS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            t = data.get('theme')
            if t in _VALID_THEMES:
                return t
    except Exception:
        pass
    return 'dark'


def save_ui_theme(theme):
    """保存界面主题，成功返回 True。"""
    if theme not in _VALID_THEMES:
        return False
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(UI_PREFS_FILE, 'w', encoding='utf-8') as f:
            json.dump({'theme': theme}, f, ensure_ascii=False)
        return True
    except Exception:
        return False


# ── 登录安全策略（MFA 触发阈值 / 短信登录 / 扫码登录开关）──
_LOGIN_SECURITY_DEFAULTS = {
    'mfa_fail_threshold': 3,   # 0=每次登录都验证；N>0=同一 IP 连续输错密码 N 次后才强制二次验证
    'enable_sms_login': True,  # 是否允许「短信登录」（无密码，仅绑定手机可用）
    'enable_scan_login': True, # 是否允许「扫码登录」（微信消息确认）
}

def load_login_security():
    """读取登录安全策略，缺失字段用默认值兜底，永远返回 dict。"""
    try:
        if os.path.exists(LOGIN_SECURITY_FILE):
            with open(LOGIN_SECURITY_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged = dict(_LOGIN_SECURITY_DEFAULTS)
                merged.update(data)
                return _normalize_login_security(merged)
    except Exception:
        pass
    return dict(_LOGIN_SECURITY_DEFAULTS)

def _normalize_login_security(data):
    out = dict(_LOGIN_SECURITY_DEFAULTS)
    try:
        out['mfa_fail_threshold'] = max(0, min(5, int(data.get('mfa_fail_threshold', 3))))
    except Exception:
        out['mfa_fail_threshold'] = 3
    out['enable_sms_login'] = bool(data.get('enable_sms_login', True))
    out['enable_scan_login'] = bool(data.get('enable_scan_login', True))
    return out

def save_login_security(data):
    """保存登录安全策略（只接受已知字段），返回归一化后的完整配置。"""
    if not isinstance(data, dict):
        return load_login_security()
    merged = load_login_security()
    for k in _LOGIN_SECURITY_DEFAULTS:
        if k in data:
            merged[k] = data[k]
    merged = _normalize_login_security(merged)
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(LOGIN_SECURITY_FILE, 'w', encoding='utf-8') as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return merged


import subprocess

XRDP_INI = "/etc/xrdp/xrdp.ini"
VNC_PASSWD_FILE = "/root/.vnc/passwd"
RDP_PORT = "3389"
RDP_USER = "Administrator"


def set_vnc_password(new_pass):
    """设置 VNC 直连密码：写入 tightvnc 的 passwd 文件、固定到 xrdp [wechat-vnc] 段的
    password 字段（xrdp 连后端 VNC 用）。与 RDP 登录密码相互独立。返回 (ok, msg)。"""
    pw = (new_pass or '').strip()
    if not pw:
        return False, '密码不能为空'
    if len(pw.encode('utf-8')) != 8:
        # VNC 认证（RFB DES）只取前 8 字节，不足会补零，超出会被 vncpasswd 静默截断，
        # 因此这里强制 8 位，避免用户以为更长的密码生效。
        return False, 'VNC 密码必须为 8 位（VNC 协议按 8 字节校验，超出部分会被丢弃）'
    try:
        # 1. 写 tightvnc passwd 文件（vncpasswd -f 从 stdin 读明文，输出二进制加密内容）
        proc = subprocess.run(['vncpasswd', '-f'], input=pw.encode('utf-8'),
                              capture_output=True, timeout=15)
        if proc.returncode != 0 or not proc.stdout:
            return False, '生成 VNC 密码文件失败: ' + (proc.stderr or b'').decode('utf-8', 'ignore')
        os.makedirs(os.path.dirname(VNC_PASSWD_FILE), exist_ok=True)
        with open(VNC_PASSWD_FILE, 'wb') as f:
            f.write(proc.stdout)
        os.chmod(VNC_PASSWD_FILE, 0o600)
        # 同步到 wechat-start 启动时使用的副本，否则下次启动会被旧密码覆盖
        alt = '/wechat/vnc/.vnc/passwd'
        os.makedirs(os.path.dirname(alt), exist_ok=True)
        with open(alt, 'wb') as f:
            f.write(proc.stdout)
        os.chmod(alt, 0o600)

        # 2. 固定到 xrdp [wechat-vnc] 段的 password 字段（xrdp 连后端 VNC:91 用）
        if os.path.exists(XRDP_INI):
            lines = open(XRDP_INI, 'r', encoding='utf-8').read().split('\n')
            in_sec = False
            fixed = False
            for i, l in enumerate(lines):
                if l.strip() == '[wechat-vnc]':
                    in_sec = True
                    continue
                if in_sec and l.startswith('[') and l.strip() != '[wechat-vnc]':
                    break
                if in_sec and l.strip().startswith('password='):
                    lines[i] = f'password={pw}'
                    fixed = True
                    break
            if fixed:
                open(XRDP_INI, 'w', encoding='utf-8').write('\n'.join(lines))

        # 3. 更新 env.sh 标记
        try:
            env = load_env()
            env['VNC_PASSWORD_SET'] = 'true'
            save_env_batch(env)
        except Exception:
            pass

        # 4. 重启 xrdp
        subprocess.run(['systemctl', 'restart', 'xrdp'], timeout=20)

        return True, 'VNC 密码已保存（需重启微信桌面后生效，会重启微信客户端）'
    except Exception as e:
        return False, '设置失败: ' + str(e)


def set_rdp_password(new_pass):
    """设置 RDP（Windows 远程桌面）登录密码：仅修改系统 PAM 用户 Administrator 的密码，
    与 VNC 直连密码完全独立。返回 (ok, msg)。"""
    pw = (new_pass or '').strip()
    if not pw:
        return False, '密码不能为空'
    if len(pw) > 64:
        return False, 'RDP 密码过长'
    try:
        # 写系统用户 Administrator 的密码（PAM 校验，RDP 客户端登录用）
        proc = subprocess.run(['chpasswd'], input=f'{RDP_USER}:{pw}',
                              capture_output=True, timeout=15, text=True)
        if proc.returncode != 0:
            return False, '设置 RDP 密码失败: ' + proc.stderr.strip()

        # 更新 env.sh 标记
        try:
            env = load_env()
            env['RDP_PASSWORD_SET'] = 'true'
            save_env_batch(env)
        except Exception:
            pass

        # 重启 xrdp 使 PAM 配置生效
        subprocess.run(['systemctl', 'restart', 'xrdp'], timeout=20)

        return True, 'RDP 登录密码已设置（VNC 直连密码不受影响）'
    except Exception as e:
        return False, '设置失败: ' + str(e)


def set_rdp_user(new_user):
    """修改 RDP 登录用户名：创建新系统用户、迁移旧用户密码、更新 xrdp.ini 的 pamusername，
    并删除旧用户。返回 (ok, msg)。"""
    nu = (new_user or '').strip()
    if not nu:
        return False, '用户名不能为空'
    if not re.match(r'^[A-Za-z0-9_][A-Za-z0-9_-]{0,31}$', nu):
        return False, '用户名仅允许字母/数字/下划线/连字符，且长度 1-32'

    old_user = _get_xrdp_pamuser() or get_rdp_user()
    if nu == old_user:
        return True, '登录用户名未变化（无需修改）'

    try:
        # 1. 取旧用户密码 hash（/etc/shadow 第2字段）
        old_hash = None
        try:
            import spwd
            sp = spwd.getspnam(old_user)
            if sp and sp.sp_pwdp and sp.sp_pwdp not in ('!', '*', 'x'):
                old_hash = sp.sp_pwdp
        except Exception:
            old_hash = None

        # 2. 创建新用户（若不存在）
        if not os.path.exists(f'/home/.nonexistent_{nu}'):
            pass
        try:
            import pwd as _pwd
            _pwd.getpwnam(nu)
            user_exists = True
        except KeyError:
            user_exists = False

        if not user_exists:
            subprocess.run(['useradd', '-r', '-s', '/usr/sbin/nologin', nu],
                           capture_output=True, timeout=15)

        # 3. 迁移密码 hash 到新用户
        if old_hash:
            try:
                import spwd as _spwd
                _spwd.lock()
                try:
                    _spwd.putspnam(nu, _spwd.getspnam(nu)._replace(sp_pwdp=old_hash))
                finally:
                    _spwd.unlock()
            except Exception:
                # 回退：用 chpasswd 不行（需要明文），直接改 shadow 文件
                _set_shadow_hash(nu, old_hash)
        else:
            # 旧用户无密码（禁用），新用户也禁用登录密码
            _set_shadow_hash(nu, '!')

        # 4. 更新 xrdp.ini 的 pamusername
        if os.path.exists(XRDP_INI):
            lines = open(XRDP_INI, 'r', encoding='utf-8').read().split('\n')
            in_sec = False
            fixed = False
            for i, l in enumerate(lines):
                if l.strip() == '[wechat-vnc]':
                    in_sec = True
                    continue
                if in_sec and l.startswith('[') and l.strip() != '[wechat-vnc]':
                    break
                if in_sec and l.strip().startswith('pamusername='):
                    lines[i] = f'pamusername={nu}'
                    fixed = True
                    break
            if fixed:
                open(XRDP_INI, 'w', encoding='utf-8').write('\n'.join(lines))

        # 5. 删除旧用户（若旧≠Administrator 且旧≠新）
        if old_user and old_user != nu:
            try:
                subprocess.run(['userdel', old_user], capture_output=True, timeout=15)
            except Exception:
                pass

        # 6. 写 env.sh
        try:
            env = load_env()
            env['RDP_USER'] = nu
            save_env_batch(env)
        except Exception:
            pass

        # 7. 重启 xrdp 使 PAM 配置生效
        subprocess.run(['systemctl', 'restart', 'xrdp'], timeout=20)

        return True, f'RDP 登录用户名已改为 {nu}（密码保持不变）'
    except Exception as e:
        return False, '设置失败: ' + str(e)


def _set_shadow_hash(user, hash_str):
    """直接修改 /etc/shadow 中指定用户的密码字段（无 spwd 模块时回退）。"""
    try:
        lines = open('/etc/shadow', 'r', encoding='utf-8').read().split('\n')
        for i, l in enumerate(lines):
            if l.startswith(user + ':'):
                parts = l.split(':')
                parts[1] = hash_str
                lines[i] = ':'.join(parts)
                break
        open('/etc/shadow', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    except Exception:
        pass


def get_rdp_user():
    """返回当前 RDP 登录用户名（从 env.sh 读取，默认 Administrator）。"""
    return load_env().get('RDP_USER', RDP_USER).strip() or RDP_USER


def _get_xrdp_pamuser():
    """读取 xrdp.ini [wechat-vnc] 段的 pamusername（真正的当前 RDP 登录用户）。"""
    try:
        if not os.path.exists(XRDP_INI):
            return None
        lines = open(XRDP_INI, 'r', encoding='utf-8').read().split('\n')
        in_sec = False
        for l in lines:
            s = l.strip()
            if s == '[wechat-vnc]':
                in_sec = True
                continue
            if in_sec and s.startswith('['):
                break
            if in_sec and s.startswith('pamusername='):
                return s.split('=', 1)[1].strip() or None
    except Exception:
        pass
    return None


def get_rdp_info():
    """返回 RDP 连接信息（供前端展示）。"""
    env = load_env()
    domain = env.get('DOMAIN_NAME', '').split(',')[0].strip()
    info = {
        'rdp_port': RDP_PORT,
        'rdp_user': get_rdp_user(),
        'domain': domain,
        'ipv6': '',
        'vnc_password_set': env.get('VNC_PASSWORD_SET', 'false') == 'true',
        'rdp_password_set': env.get('RDP_PASSWORD_SET', 'false') == 'true',
    }
    try:
        # 取第一个非链路本地 IPv6
        out = subprocess.run(['ip', '-6', 'addr', 'show'], capture_output=True, timeout=10)
        for line in out.stdout.decode('utf-8', 'ignore').splitlines():
            m = re.search(r'inet6 ([0-9a-fA-F:]+)', line)
            if m:
                addr = m.group(1)
                if not addr.startswith(('fe80', '::1')):
                    info['ipv6'] = addr
                    break
    except Exception:
        pass
    return info
