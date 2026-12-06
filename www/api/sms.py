# -*- coding: utf-8 -*-
"""手机短信验证码 — 多 Provider 统一接口 + 限流。

配置文件（面板设置页填入后生成，chmod 600）：
  /wechat/www/config/.sms.json
  {
    "provider": "aliyun",      # aliyun | qcloud | dxbao
    "access_key": "...",
    "secret": "...",
    "sign_name": "...",        # 签名名（阿里云/腾讯云必填，短信宝可空）
    "template_code": "...",    # 模板 ID（阿里云/腾讯云）或模板名（短信宝）
    # 以下可选：
    "endpoint": "",            # 覆盖默认 endpoint
    "sdk_app_id": "",          # 腾讯云 SmsSdkAppId
  }

限流策略：
  - 同手机号 60 秒最多 1 条（防刷短信）
  - 同 IP 10 分钟最多 5 条（防爆破）
  - 验证码有效期 10 分钟，一次性

典型用途：
  1. 面板绑定：「绑定手机」→ 发验证码 → 填码通过 → 手机成为可用登录因子
  2. 登录阶段：密码正确 → 检测已绑手机 → 发送验证码 → 输入 → 登录
  3. 找回密码：邮箱找不到 → 短信重置

⚠️ 本文件是接口骨架 + 三种 Provider 完整实现 + 限流。
   provider 对应的 HTTP 调用是真实可跑的，但需要对应的服务商账号和密钥。
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.parse
import urllib.request

SMS_FILE = '/wechat/www/config/.sms.json'
SMS_CODE_TTL = 600        # 验证码有效期 10 分钟
SMS_PHONE_RATE_SEC = 60   # 同手机号 60 秒内 1 条
SMS_IP_RATE_WINDOW = 600  # 同 IP 10 分钟内 5 条
SMS_IP_RATE_MAX = 5
SMS_CODE_LEN = 6

# 内存限流 + 验证码
_phone_cooldown = {}  # phone → 上次发送时间
_ip_count = {}        # ip → [time, time, ...] 滑动窗口
_pending_codes = {}   # phone → {'code': 123456, 'expires': ts, 'ip': '...'}


def _load_config():
    if not os.path.exists(SMS_FILE):
        return None
    try:
        with open(SMS_FILE, 'r') as f:
            return json.load(f)
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════
# ║                    Provider 抽象基类                           ║
# ═══════════════════════════════════════════════════════════════

class SMSProvider:
    """统一接口：send(phone, code) → bool。"""

    def __init__(self, cfg):
        self.cfg = cfg

    def send(self, phone, code, **kwargs):
        """子类实现。kwargs 里可传 template_param 等。"""
        raise NotImplementedError

    @classmethod
    def name(cls):
        raise NotImplementedError


# ── 阿里云 SMS（Aliyun Provider） ──
# 签名 v1.0：AccessKey Secret + 规范化串 HMAC-SHA1
class AliyunProvider(SMSProvider):
    """阿里云短信。endpoint 默认 dysmsapi.aliyuncs.com。"""

    def send(self, phone, code, template_param=None):
        from urllib.parse import urlencode, quote_plus
        from urllib.request import urlopen
        import base64

        endpoint = self.cfg.get('endpoint') or 'dysmsapi.aliyuncs.com'
        ak = self.cfg['access_key']
        sk = self.cfg['secret']
        sign = self.cfg['sign_name']
        tpl = self.cfg['template_code']
        tp = template_param or {'code': code}

        params = {
            'Action': 'SendSms',
            'Format': 'JSON',
            'Version': '2017-05-25',
            'AccessKeyId': ak,
            'SignName': sign,
            'TemplateCode': tpl,
            'TemplateParam': json.dumps(tp),
            'PhoneNumbers': phone,
            'OutId': secrets.token_hex(8),
            'SignatureMethod': 'HMAC-SHA1',
            'SignatureVersion': '1.0',
            'SignatureNonce': secrets.token_hex(16),
            'Timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        }

        def _sign():
            # 规范化：按 key 字典序升序 + encodeURIComponent
            sorted_keys = sorted(params.keys())
            kv = '&'.join(f'{quote_plus(k)}={quote_plus(str(params[k]))}' for k in sorted_keys)
            canonical = f'GET&%2F&{quote_plus(kv)}'
            h = hmac.new((sk + '&').encode(), canonical.encode(), hashlib.sha1)
            return base64.b64encode(h.digest()).decode()

        params['Signature'] = _sign()
        url = f'https://{endpoint}/?{urlencode(params)}'
        try:
            with urlopen(url, timeout=10) as resp:
                data = json.loads(resp.read())
                return data.get('Code') == 'OK'
        except Exception as e:
            return False

    @classmethod
    def name(cls):
        return 'aliyun'


# ── 腾讯云 SMS ──
class TencentProvider(SMSProvider):
    """腾讯云短信 v5 API。"""

    def send(self, phone, code, template_param=None):
        from urllib.request import urlopen, Request

        endpoint = self.cfg.get('endpoint') or 'sms.tencentcloudapi.com'
        ak = self.cfg['access_key']
        sk = self.cfg['secret']
        sdk_app_id = self.cfg.get('sdk_app_id', '')
        sign = self.cfg['sign_name']
        tpl = self.cfg['template_code']
        tp = template_param or [code]  # 腾讯云模板参数是字符串数组

        body = {
            'SmsSdkAppId': sdk_app_id,
            'SignName': sign,
            'TemplateId': tpl,
            'TemplateParamSet': tp if isinstance(tp, list) else [code],
            'PhoneNumberSet': [phone],
            'SessionContext': '',
        }
        body_bytes = json.dumps(body).encode()
        timestamp = int(time.time())
        date = time.strftime('%Y-%m-%d', time.gmtime())
        # TC3-HMAC-SHA256 签名
        service = 'sms'
        payload = hashlib.sha256(body_bytes).hexdigest()
        http_request_method = 'POST'
        canonical_uri = '/'
        canonical_querystring = ''
        canonical_headers = f'content-type:application/json\nhost:{endpoint}\nx-tc-action:sendsms\n'
        signed_headers = 'content-type;host;x-tc-action'
        canonical_request = '\n'.join([
            http_request_method, canonical_uri, canonical_querystring,
            canonical_headers, signed_headers, payload])
        credential_scope = f'{date}/{service}/tc3_request'
        string_to_sign = f'TC3-HMAC-SHA256\n{timestamp}\n{credential_scope}\n{hashlib.sha256(canonical_request.encode()).hexdigest()}'

        def _hmac_sha256(key, msg):
            return hmac.new(key, msg, hashlib.sha256).digest()

        secret_date = _hmac_sha256(('TC3' + sk).encode(), date.encode())
        secret_service = _hmac_sha256(secret_date, service.encode())
        secret_signing = _hmac_sha256(secret_service, b'tc3_request')
        signature = hmac.new(secret_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
        authorization = (f'TC3-HMAC-SHA256 Credential={ak}/{credential_scope}, '
                        f'SignedHeaders={signed_headers}, Signature={signature}')

        headers = {
            'Authorization': authorization,
            'Content-Type': 'application/json',
            'Host': endpoint,
            'X-TC-Action': 'SendSms',
            'X-TC-Timestamp': str(timestamp),
            'X-TC-Version': '2021-01-11',
        }
        req = Request(f'https://{endpoint}/', data=body_bytes, headers=headers, method='POST')
        try:
            with urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
                return 'Response' in data and data['Response'].get('Error') is None
        except Exception as e:
            return False

    @classmethod
    def name(cls):
        return 'qcloud'


# ── 短信宝（dxbao.net） ──
class DxbaoProvider(SMSProvider):
    """短信宝（dxbao.net），个人开发者可选，便宜。"""

    def send(self, phone, code, template_param=None):
        from urllib.parse import urlencode
        from urllib.request import urlopen

        endpoint = self.cfg.get('endpoint') or 'http://api.smsbao.com/sms'
        ak = self.cfg['access_key']  # username
        sk = self.cfg['secret']      # password（MD5 后）或明文
        content = template_param or f'【乾明运维】您的验证码是{code}'
        if '【' not in content:
            content = f'【{self.cfg.get("sign_name", "乾明运维")}】{content}'

        # 密钥处理：短信宝允许 password 为原始密码或 MD5
        pw = sk
        if self.cfg.get('password_is_md5', True):
            pw = hashlib.md5(sk.encode()).hexdigest()

        params = {
            'u': ak,
            'p': pw,
            'm': phone,
            'c': content,
        }
        try:
            with urlopen(f'{endpoint}?{urlencode(params)}', timeout=10) as resp:
                body = resp.read().decode()
                # 短信宝返回纯文本 OK / 数字
                return body.strip() == 'OK' or body.strip() == '0'
        except Exception:
            return False

    @classmethod
    def name(cls):
        return 'dxbao'


_PROVIDERS = {
    'aliyun': AliyunProvider,
    'qcloud': TencentProvider,
    'dxbao':  DxbaoProvider,
}


def _make_provider():
    cfg = _load_config()
    if not cfg:
        return None
    cls = _PROVIDERS.get(cfg.get('provider', '').lower())
    if not cls:
        return None
    return cls(cfg)


# ═══════════════════════════════════════════════════════════════
# ║                    公共 API（限流 + 验证码 + 发送）             ║
# ═══════════════════════════════════════════════════════════════

def _rate_limit_ok(phone, ip):
    """True 表示可发送；False 表示命中限流。"""
    now = time.time()
    # 同手机号 60 秒
    last = _phone_cooldown.get(phone, 0)
    if now - last < SMS_PHONE_RATE_SEC:
        return False, f'手机号请求过于频繁，请 {int(SMS_PHONE_RATE_SEC - (now - last))} 秒后再试'
    # 同 IP 滑动窗口
    window = _ip_count.setdefault(ip, [])
    window[:] = [t for t in window if now - t < SMS_IP_RATE_WINDOW]
    if len(window) >= SMS_IP_RATE_MAX:
        return False, f'IP 今日请求已达上限，请稍后再试'
    return True, None


def send_code(phone, ip=None):
    """生成 6 位码 + 限流 + 调 provider 发送 + 缓存到内存。"""
    provider = _make_provider()
    if not provider:
        return {'success': False,
                'msg': '未配置短信服务商。请在 /wechat/www/config/.sms.json 里填入服务商密钥'}

    ok, reason = _rate_limit_ok(phone, ip or 'unknown')
    if not ok:
        return {'success': False, 'msg': reason}

    code = ''.join(str(secrets.randbelow(10)) for _ in range(SMS_CODE_LEN))
    sent = provider.send(phone, code)
    if not sent:
        return {'success': False, 'msg': '短信发送失败，请检查短信服务商配置'}

    # 记限流 + 缓存验证码（一次有效，verify 后即删）
    _phone_cooldown[phone] = time.time()
    _ip_count.setdefault(ip or 'unknown', []).append(time.time())
    _pending_codes[phone] = {
        'code': code,
        'expires': time.time() + SMS_CODE_TTL,
        'ip': ip or 'unknown',
    }
    # 惰性清理过期
    if len(_pending_codes) > 1000:
        now = time.time()
        _pending_codes = {k: v for k, v in _pending_codes.items() if v['expires'] > now}

    return {'success': True, 'msg': '验证码已发送'}


def verify_code(phone, code):
    """验证 + 一次性消费。"""
    pending = _pending_codes.pop(phone, None)
    if not pending:
        return {'success': False, 'msg': '请先获取验证码'}
    if time.time() > pending['expires']:
        return {'success': False, 'msg': '验证码已过期，请重新获取'}
    if str(pending['code']) != str(code).strip():
        return {'success': False, 'msg': '验证码错误'}
    return {'success': True, 'msg': '验证码正确'}


def status():
    cfg = _load_config()
    binding = _get_binding()
    phone_masked = ''
    if binding and binding.get('phone'):
        p = binding['phone']
        phone_masked = p[:3] + '****' + p[-4:]
    return {
        'configured': bool(cfg and cfg.get('provider')),
        'provider': cfg.get('provider') if cfg else None,
        'providers': list(_PROVIDERS.keys()),
        'rate_phone_seconds': SMS_PHONE_RATE_SEC,
        'rate_ip_max': SMS_IP_RATE_MAX,
        'rate_ip_window': SMS_IP_RATE_WINDOW,
        'code_ttl': SMS_CODE_TTL,
        'phone_bound': bool(binding and binding.get('phone')),
        'phone_masked': phone_masked,
    }


# ═══════════════════════════════════════════════════════════════
# ║                   手机号绑定（用于登录阶段）                    ║
# ═══════════════════════════════════════════════════════════════

_BIND_FILE = '/wechat/www/config/.sms_binding.json'


def _get_binding():
    if not os.path.exists(_BIND_FILE):
        return None
    try:
        with open(_BIND_FILE, 'r') as f:
            return json.load(f)
    except Exception:
        return None


def _save_binding(data):
    os.makedirs(os.path.dirname(_BIND_FILE), exist_ok=True)
    with open(_BIND_FILE, 'w') as f:
        json.dump(data, f, indent=2)
    try:
        os.chmod(_BIND_FILE, 0o600)
    except Exception:
        pass


def bind_phone_start(phone, ip=None):
    """向手机号发送 6 位码用于绑定。"""
    if not re.match(r'^1[3-9]\d{9}$', phone):
        return {'success': False, 'msg': '手机号格式不正确'}
    if not _load_config() or not _make_provider():
        return {'success': False, 'msg': '请先在安全中心配置短信服务商'}
    return send_code(phone, ip)


def bind_phone_confirm(phone, code):
    """验证码通过后，正式绑定手机号。"""
    r = verify_code(phone, code)
    if not r.get('success'):
        return r
    _save_binding({'phone': phone, 'bound_at': int(time.time())})
    return {'success': True, 'msg': '手机号已绑定'}


def unbind_phone():
    if os.path.exists(_BIND_FILE):
        try:
            os.remove(_BIND_FILE)
        except Exception:
            pass
    return {'success': True}


def is_phone_bound():
    b = _get_binding()
    return bool(b and b.get('phone'))
