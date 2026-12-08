# -*- coding: utf-8 -*-
"""密码找回 / 短信登录的验证码统一入口。

安全设计：
  1. 匿名接口不返回任何绑定身份信息（手机号/邮箱/微信的脱敏值、是否绑定）。
  2. 发送验证码前必须由用户输入完整身份信息，与已绑定值常量时比较，
     匹配才发送；不匹配一律返回统一错误且不发送，防止短信轰炸与账号枚举。
  3. 复用已配置的通知渠道，无需新增配置：
       phone  ← sms._get_binding().phone（短信登录绑定）
       email  ← notification 渠道 email 的 to_email
       wechat ← notification 渠道 openclaw 的 target
  4. 同 IP 10 分钟最多 5 次发送尝试（匹配/不匹配均计入），防爆破与轰炸。
"""
import hmac
import re
import secrets
import time

CHANNELS = ('phone', 'email', 'wechat')

_CODE_TTL = 600          # 10 分钟
_IP_WINDOW = 600         # 10 分钟
_IP_MAX = 5              # 同 IP 窗口内最多 5 次
_TARGET_COOLDOWN = 60    # 同目标 60 秒一条

# email/wechat 的验证码缓存（phone 走 sms 模块自带缓存）
_pending = {}            # key = f"{channel}:{target}" → {'code','expires'}
_ip_attempts = {}        # ip → [ts, ...]
_target_cooldown = {}    # f"{channel}:{target}" → 上次成功发送 ts

_UNIFIED_ERROR = '信息不匹配，请确认后重试'


# ──────────────── 绑定目标读取（仅内部，不外泄） ────────────────

def _phone_target():
    try:
        from . import sms
        b = sms._get_binding()
        phone = (b or {}).get('phone', '') or None
        if not phone:
            return None
        # 短信服务商未配置完整时，phone 渠道不可用（发不出码）
        if not sms._config_complete(sms._load_config()):
            return None
        return phone
    except Exception:
        return None


def _channel_target(channel_id):
    """从通知渠道配置读取目标地址，返回 (target, config) 或 (None, None)。"""
    try:
        from . import notification
        channels = notification.load_channels()
    except Exception:
        return None, None
    cdata = channels.get(channel_id) or {}
    if not cdata.get('enabled', False):
        return None, None
    try:
        if not notification.channel_configured(channel_id, cdata):
            return None, None
    except Exception:
        return None, None
    cfg = cdata.get('config', {}) or {}
    if channel_id == 'email':
        target = (cfg.get('to_email') or '').strip()
    elif channel_id == 'openclaw':
        target = (cfg.get('target') or '').strip()
    else:
        target = ''
    return (target or None), cfg


def _resolve_target(channel):
    """返回 (target, sender_callable, sender_cfg) 或 (None, None, None)。"""
    if channel == 'phone':
        t = _phone_target()
        return (t, None, None) if t else (None, None, None)
    if channel == 'email':
        t, cfg = _channel_target('email')
        if not t:
            return None, None, None
        try:
            from . import notification
            return t, notification._send_email, cfg
        except Exception:
            return None, None, None
    if channel == 'wechat':
        t, cfg = _channel_target('openclaw')
        if not t:
            return None, None, None
        try:
            from . import notification
            return t, notification._send_openclaw, cfg
        except Exception:
            return None, None, None
    return None, None, None


def available_channels():
    """仅返回各渠道是否可用的布尔值，不含任何目标内容。"""
    result = {}
    for ch in CHANNELS:
        t, _, _ = _resolve_target(ch)
        result[ch] = bool(t)
    return result


# ──────────────── 脱敏（仅在匹配成功后返回给前端做确认展示） ────────────────

def mask_value(channel, target):
    if not target:
        return ''
    if channel == 'phone':
        return target[:3] + '****' + target[-4:]
    if channel == 'email':
        if '@' in target:
            name, domain = target.split('@', 1)
            head = name[0] if name else ''
            return head + '****@' + domain
        return target[:2] + '****'
    if channel == 'wechat':
        # 形如 o9cq...@im.wechat，保留前 3 与 @im.wechat 后缀
        suffix = '@im.wechat'
        if target.endswith(suffix):
            return target[:3] + '****' + suffix
        return target[:3] + '****'
    return '****'


# ──────────────── 限流 ────────────────

def _ip_attempt_ok(ip):
    """同 IP 10 分钟最多 5 次尝试（匹配/不匹配都计入），防枚举与轰炸。"""
    now = time.time()
    window = _ip_attempts.setdefault(ip or 'unknown', [])
    window[:] = [t for t in window if now - t < _IP_WINDOW]
    if len(window) >= _IP_MAX:
        return False, '尝试过于频繁，请 10 分钟后再试'
    window.append(now)
    return True, None


def _cooldown_ok(channel, target):
    key = f'{channel}:{target}'
    last = _target_cooldown.get(key, 0)
    if time.time() - last < _TARGET_COOLDOWN:
        return False, '发送过于频繁，请稍后再试'
    return True, None


def _touch_cooldown(channel, target):
    _target_cooldown[f'{channel}:{target}'] = time.time()


# ──────────────── 发送 ────────────────

def _valid_identifier(channel, identifier):
    identifier = (identifier or '').strip()
    if channel == 'phone':
        return identifier if re.fullmatch(r'1[3-9]\d{9}', identifier) else ''
    if channel == 'email':
        return identifier if re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', identifier) else ''
    if channel == 'wechat':
        return identifier if identifier.endswith('@im.wechat') else ''
    return ''


def send(channel, identifier, ip=None):
    """匹配身份 → 发送验证码；不匹配不发送。返回 {success, msg, masked?}。"""
    if channel not in CHANNELS:
        return {'success': False, 'msg': '不支持的找回方式'}

    ok, reason = _ip_attempt_ok(ip)
    if not ok:
        return {'success': False, 'msg': reason}

    ident = _valid_identifier(channel, identifier)
    if not ident:
        return {'success': False, 'msg': _UNIFIED_ERROR}

    target, sender, sender_cfg = _resolve_target(channel)
    if not target:
        return {'success': False, 'msg': _UNIFIED_ERROR}

    # 常量时比较，避免时序侧信道
    if not hmac.compare_digest(ident, target):
        return {'success': False, 'msg': _UNIFIED_ERROR}

    ok, reason = _cooldown_ok(channel, target)
    if not ok:
        return {'success': False, 'msg': reason}

    if channel == 'phone':
        # phone 复用 sms 模块的发送 + 限流 + 缓存
        try:
            from . import sms
            r = sms.send_code(target, ip)
        except Exception as e:
            return {'success': False, 'msg': f'发送失败：{str(e)[:80]}'}
        if r.get('success'):
            _touch_cooldown(channel, target)
            return {'success': True, 'msg': r.get('msg', '验证码已发送'),
                    'masked': mask_value(channel, target)}
        return r

    # email / wechat：本模块生成码 + 缓存 + 调用通知 sender
    code = ''.join(str(secrets.randbelow(10)) for _ in range(6))
    title = '管理面板验证码'
    content = f'您的验证码是 {code}，10 分钟内有效，请勿泄露给他人。'
    try:
        sent, detail = sender(sender_cfg, title, content)
    except Exception as e:
        return {'success': False, 'msg': f'发送失败：{str(e)[:80]}'}
    if not sent:
        return {'success': False, 'msg': detail or '验证码发送失败，请稍后重试'}

    _pending[f'{channel}:{target}'] = {'code': code, 'expires': time.time() + _CODE_TTL}
    _touch_cooldown(channel, target)
    _cleanup_expired()
    return {'success': True, 'msg': '验证码已发送', 'masked': mask_value(channel, target)}


def _cleanup_expired():
    if len(_pending) > 1000:
        now = time.time()
        for k in list(_pending):
            if _pending[k]['expires'] <= now:
                _pending.pop(k, None)


# ──────────────── 验证（一次性消费） ────────────────

def verify(channel, identifier, code):
    """匹配身份 + 验证码正确 → 消费并返回成功。每次尝试都一次性消费。"""
    if channel not in CHANNELS:
        return {'success': False, 'msg': '不支持的找回方式'}
    ident = _valid_identifier(channel, identifier)
    if not ident:
        return {'success': False, 'msg': '信息不匹配'}
    code = (code or '').strip()
    if not re.fullmatch(r'\d{6}', code):
        return {'success': False, 'msg': '请输入 6 位数字验证码'}

    target, _, _ = _resolve_target(channel)
    if not target or not hmac.compare_digest(ident, target):
        return {'success': False, 'msg': '信息不匹配'}

    if channel == 'phone':
        try:
            from . import sms
            return sms.verify_code(target, code)
        except Exception as e:
            return {'success': False, 'msg': f'验证失败：{str(e)[:80]}'}

    pending = _pending.pop(f'{channel}:{target}', None)
    if not pending:
        return {'success': False, 'msg': '请先获取验证码'}
    if time.time() > pending['expires']:
        return {'success': False, 'msg': '验证码已过期，请重新获取'}
    if not hmac.compare_digest(str(pending['code']), code):
        return {'success': False, 'msg': '验证码错误'}
    return {'success': True, 'msg': '验证通过'}
