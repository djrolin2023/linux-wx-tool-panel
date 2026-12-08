# -*- coding: utf-8 -*-
"""TOTP (Time-based One-Time Password) — 两步验证。

纯 Python 标准库实现，零 pip 依赖。

协议参考 RFC 6238 / RFC 4226：
  - HMAC-SHA1(key, counter) → offset = last nibble → 31-bit big-endian
  - code = HMAC(...) % 1000000 → 补零到 6 位
  - counter = int(time.time()) // 30（30 秒窗口）

持久化：
  - ~/.config/linux-wx-panel/totp.json（secret、issuer、label、绑定状态、绑定时间）
  - chmod 600，跟 .panel_passwd 同级
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.parse

TOTP_FILE = '/wechat/www/config/.totp.json'
_TOTP_WINDOW = 1  # ±1 个时间步（30 秒），抗时钟漂移 + 手输延迟
_TOTP_SECRET_LEN = 20  # 160 bit → base32 编码后 32 字符


def _ensure_dir():
    os.makedirs(os.path.dirname(TOTP_FILE), exist_ok=True)


def _load():
    if not os.path.exists(TOTP_FILE):
        return None
    try:
        with open(TOTP_FILE, 'r') as f:
            return json.load(f)
    except Exception:
        return None


def _save(data):
    _ensure_dir()
    with open(TOTP_FILE, 'w') as f:
        json.dump(data, f, indent=2)
    try:
        os.chmod(TOTP_FILE, 0o600)
    except Exception:
        pass


def is_bound():
    """是否已绑定 TOTP。"""
    d = _load()
    return bool(d and d.get('secret') and d.get('enabled', True))


def generate_secret():
    """生成新的 TOTP secret（base32 编码，标准 160 bit）。"""
    raw = os.urandom(_TOTP_SECRET_LEN)
    # base32 编码，去掉 padding
    return base64.b32encode(raw).decode().rstrip('=')


def build_uri(secret, label='Linux-WX-Panel', issuer='乾明运维面板'):
    """生成 otpauth:// URI，给 Authenticator App 扫码用。"""
    params = {
        'secret': secret,
        'issuer': issuer,
        'algorithm': 'SHA1',
        'digits': '6',
        'period': '30',
    }
    # label 格式：issuer:name（Authenticator App 显示用）
    full_label = f"{issuer}:{label}"
    return (
        'otpauth://totp/'
        + urllib.parse.quote(full_label, safe='')
        + '?' + urllib.parse.urlencode(params)
    )


def _hotp(secret, counter):
    """HOTP: HMAC-SHA1(secret, counter) → 6 位数字。"""
    # base32 secret → bytes
    padding = '=' * ((8 - len(secret) % 8) % 8)
    try:
        key = base64.b32decode(secret + padding, casefold=True)
    except Exception:
        return None
    msg = struct.pack('>Q', counter)  # counter = 8 字节大端整数
    h = hmac.new(key, msg, hashlib.sha1).digest()
    offset = h[-1] & 0x0F
    code = (
        ((h[offset] & 0x7F) << 24)
        | ((h[offset + 1] & 0xFF) << 16)
        | ((h[offset + 2] & 0xFF) << 8)
        | (h[offset + 3] & 0xFF)
    )
    return f"{code % 1000000:06d}"


def _totp(secret, now=None):
    """当前时间对应的 TOTP 码。"""
    counter = int((now or time.time()) // 30)
    return _hotp(secret, counter)


def verify(secret, code, window=None):
    """验码：在 ±window 时间步内算一次，避免时钟漂移导致刚过期就判错。"""
    if not secret or not code:
        return False
    window = window if window is not None else _TOTP_WINDOW
    code = code.strip().zfill(6)
    now = int(time.time() // 30)
    for offset in range(-window, window + 1):
        counter = now + offset
        if _hotp(secret, counter) == code:
            return True
    return False


# ─────────── 绑定/解绑（持久化接口）──────────

def bind_start():
    """生成新 secret + URI + 当前正确的码。前端显示二维码让用户扫。"""
    secret = generate_secret()
    uri = build_uri(secret)
    # 存到临时区，等用户 verify_bind 成功后才真正启用
    _save({
        'pending_secret': secret,
        'pending_uri': uri,
        'pending_since': int(time.time()),
        'bound': False,
        'secret': None,
        'issuer': '乾明运维面板',
        'label': 'Linux-WX-Panel',
    })
    return {'success': True, 'uri': uri, 'secret': secret, 'step': 1}


def bind_confirm(code):
    """用户扫完码输入 6 位码，校验通过后正式启用。"""
    d = _load()
    if not d or not d.get('pending_secret'):
        return {'success': False, 'msg': '没有待完成的绑定，请重新开始'}
    # 超过 10 分钟 → 过期
    if int(time.time()) - d.get('pending_since', 0) > 600:
        return {'success': False, 'msg': '绑定请求已过期（超过 10 分钟），请重新开始'}
    if not verify(d['pending_secret'], code):
        return {'success': False, 'msg': '验证码错误，请确认手机上显示的 6 位数字'}
    # 正式写入
    d.pop('pending_uri', None)
    d.pop('pending_since', None)
    d['secret'] = d['pending_secret']
    d['bound'] = True
    d['enabled'] = True
    d['bound_at'] = int(time.time())
    d.pop('pending_secret', None)
    _save(d)
    return {'success': True, 'msg': '两步验证已启用，下次登录需要手机验证码'}


def unbind():
    """解绑 TOTP。"""
    _save({
        'bound': False,
        'enabled': False,
        'secret': None,
    })
    return {'success': True}


def verify_login(code):
    """登录时验 TOTP（必须已绑定）。"""
    d = _load()
    if not d or not d.get('secret'):
        return {'success': True, 'skipped': True, 'msg': '未绑定'}
    if verify(d['secret'], code):
        return {'success': True}
    return {'success': False, 'msg': '两步验证验证码错误'}


def status():
    """查询当前 TOTP 绑定状态。"""
    d = _load() or {}
    return {
        'bound': bool(d.get('bound') and d.get('secret')),
        'has_pending': bool(d.get('pending_secret')),
        'bound_at': d.get('bound_at'),
        'current_code': _totp(d['secret']) if d.get('secret') else None,  # 调试用，面板不展示
        # ── 多因子认证能力探测 ──
        'providers': {
            'totp': True,                     # ✅ 已就绪：Google Authenticator / 微软 Authenticator / 1Password
            'webauthn': _webauthn_available(), # 🔜 待启用：需要 HTTPS 域名 + pip install webauthn
            'sms': bool(_sms_provider_available()), # 🔜 待配置：阿里云 / 腾讯云 / 短信宝 任一可用即可
        },
        # SMS / WebAuthn 的接口骨架见文件末尾「多因子认证扩展接口」注释区
    }


# ─────────── 多因子认证扩展接口（打底，待启用）──────────
#
# 以下接口骨架预留给 WebAuthn（Passkey）和手机短信验证码。
# 当面板部署到 HTTPS 外网域名（WebAuthn 强制要求）或用户填入
# SMS 服务商密钥后，把下面函数里的 `return None` 替换为真实实现即可。
#
# WebAuthn（FIDO2 / Passkey）：
#   pip install webauthn  # 需要 HTTPS 或 localhost
#   backend 存储公钥到 ~/.config/linux-wx-panel/webauthn.json
#   典型流程：registration_options → navigator.credentials.create → verify_registration
#            authentication_options → navigator.credentials.get → verify_authentication
#
# SMS Provider（抽象 + 四种实现）：
#   统一接口：SMSProvider.send(phone, code) → bool
#   config key  ~/.config/linux-wx-panel/sms.json:
#     {"provider": "aliyun|qcloud|dxbao|custom", "access_key": "...", "secret": "...",
#      "sign_name": "...", "template_code": "..."}
#   限流：同手机号 60 秒 1 条 / 同 IP 10 分钟 5 条
#
# 当前 status() 返回的 providers.webauthn / providers.sms 就是通过下面两个
# 探测函数决定开关的：

def _webauthn_available():
    """探测 WebAuthn 可用条件（必须 HTTPS 或 localhost，且 pip 包已装）。"""
    import os
    # 先看 pip 包
    try:
        import webauthn  # noqa: F401
    except ImportError:
        return False
    # 再看部署条件：HTTPS 或 localhost（后端感知不到，这里返回 True，前端按
    # location.protocol==='https:' || hostname==='localhost' 来决定是否展示）
    return True


def _sms_provider_available():
    """探测是否已配置 SMS 服务商密钥。"""
    sms_file = '/wechat/www/config/.sms.json'
    if not os.path.exists(sms_file):
        return None
    try:
        import json as _json
        with open(sms_file, 'r') as f:
            cfg = _json.load(f)
        return cfg.get('provider') and cfg.get('access_key') and cfg.get('secret')
    except Exception:
        return None
