# -*- coding: utf-8 -*-
"""账号绑定信息：邮箱验证码绑定与解绑。"""
import json
import os
import re
import secrets
import time

from . import notification

EMAIL_BIND_FILE = '/wechat/www/config/.email_binding.json'
EMAIL_CODE_TTL = 600
EMAIL_RATE_SEC = 60
EMAIL_IP_RATE_WINDOW = 600
EMAIL_IP_RATE_MAX = 5

_pending_codes = {}
_email_cooldown = {}
_ip_count = {}


def _valid_email(email):
    return bool(re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', email or ''))


def _load_binding():
    try:
        with open(EMAIL_BIND_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _save_binding(email):
    os.makedirs(os.path.dirname(EMAIL_BIND_FILE), exist_ok=True)
    with open(EMAIL_BIND_FILE, 'w', encoding='utf-8') as f:
        json.dump({'email': email, 'bound_at': int(time.time())}, f, ensure_ascii=False, indent=2)
    os.chmod(EMAIL_BIND_FILE, 0o600)


def _mask_email(email):
    local, domain = email.rsplit('@', 1)
    visible = local[:2] if len(local) > 1 else local[:1]
    return visible + '***@' + domain


def status():
    binding = _load_binding()
    channel = notification.load_channels().get('email') or {}
    config = channel.get('config') or {}
    configured = all(str(config.get(k, '')).strip() for k in ('smtp_host', 'smtp_user', 'smtp_pass'))
    email = binding.get('email', '') if binding else ''
    return {
        'success': True,
        'configured': configured,
        'email_bound': bool(email),
        'email': email,
        'email_masked': _mask_email(email) if email else '',
        'code_ttl': EMAIL_CODE_TTL,
    }


def bind_start(email, ip):
    email = (email or '').strip()
    if not _valid_email(email):
        return {'success': False, 'msg': '邮箱格式不正确'}
    current = status()
    if not current['configured']:
        return {'success': False, 'msg': '请先在通知配置中完整设置邮箱发送服务'}
    now = time.time()
    if now - _email_cooldown.get(email, 0) < EMAIL_RATE_SEC:
        return {'success': False, 'msg': '发送过于频繁，请稍后再试'}
    attempts = [t for t in _ip_count.get(ip, []) if now - t < EMAIL_IP_RATE_WINDOW]
    if len(attempts) >= EMAIL_IP_RATE_MAX:
        return {'success': False, 'msg': '请求次数过多，请稍后再试'}
    code = ''.join(str(secrets.randbelow(10)) for _ in range(6))
    channel = notification.load_channels().get('email') or {}
    config = notification.apply_email_presets(dict(channel.get('config') or {}))
    config['to_email'] = email
    ok, detail = notification._send_email(
        config, '账号邮箱绑定验证码',
        '您正在绑定运维面板账号邮箱。\n验证码：%s\n验证码 10 分钟内有效，请勿转发给他人。' % code)
    if not ok:
        return {'success': False, 'msg': '邮件发送失败：' + str(detail)}
    _email_cooldown[email] = now
    attempts.append(now)
    _ip_count[ip] = attempts
    _pending_codes[email] = {'code': code, 'expires': now + EMAIL_CODE_TTL}
    return {'success': True, 'msg': '验证码已发送，10 分钟内有效'}


def bind_confirm(email, code):
    email = (email or '').strip()
    pending = _pending_codes.pop(email, None)
    if not pending:
        return {'success': False, 'msg': '请先获取验证码'}
    if time.time() > pending['expires']:
        return {'success': False, 'msg': '验证码已过期，请重新获取'}
    if str(pending['code']) != str(code or '').strip():
        return {'success': False, 'msg': '验证码不正确'}
    _save_binding(email)
    return {'success': True, 'msg': '邮箱已绑定'}


def unbind():
    binding = _load_binding()
    if binding and binding.get('email'):
        _pending_codes.pop(binding['email'], None)
    try:
        os.remove(EMAIL_BIND_FILE)
    except FileNotFoundError:
        pass
    return {'success': True, 'msg': '邮箱已解绑'}
