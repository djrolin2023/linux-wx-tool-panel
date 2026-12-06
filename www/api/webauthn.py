# -*- coding: utf-8 -*-
"""WebAuthn (FIDO2) — Passkey / 安全密钥 / 指纹登录。

⚠️ 前置条件：
  1. pip install webauthn（或 pip install "webauthn[cryptography]"）
  2. 面板部署在 HTTPS 域名（http://localhost 也允许）
  3. 浏览器支持：Chrome / Edge / Safari / Firefox 近年版本

持久化：
  /wechat/www/config/.webauthn.json
    [
      {
        "credential_id": "base64",
        "public_key": "base64",      # COSE 公钥
        "alg": -7,                   # -7=ES256, -257=RS256
        "counter": 42,               # 防止克隆
        "aaguid": "...",             # 设备型号（可选）
        "nickname": "我的 Mac Touch ID",  # 用户起的名
        "created_at": 1733663000
      }
    ]

API 流程（每个阶段都由前端调一个后端端点）：

  ┌──────────┐    registration_options    ┌──────────┐
  │  后端     │  ──────────────────────►  │  前端     │
  │           │                           │           │
  │           │  navigator.credentials.  │           │
  │           │  create({publicKey:...})  │           │
  │           │                           │           │
  │           │  verify_registration      │           │
  │           │  ◄──────────────────────  │           │
  └──────────┘                           └──────────┘

  ┌──────────┐    authentication_options  ┌──────────┐
  │  后端     │  ──────────────────────►  │  前端     │
  │           │                           │           │
  │           │  navigator.credentials.  │           │
  │           │  get({publicKey:...})     │           │
  │           │                           │           │
  │           │  verify_authentication   │           │
  │           │  ◄──────────────────────  │           │
  └──────────┘                           └──────────┘
"""
import base64
import hashlib
import json
import os
import secrets
import time

WEBAUTHN_FILE = '/wechat/www/config/.webauthn.json'
CHALLENGE_TTL = 120   # 挑战有效期 2 分钟
CHALLENGE_MAX = 32    # 内存最多保留 32 个活跃挑战

# ── 内存挑战表：challenge base64 → {action, expires} ──
_active_challenges = {}


def _load():
    if not os.path.exists(WEBAUTHN_FILE):
        return []
    try:
        with open(WEBAUTHN_FILE, 'r') as f:
            return json.load(f)
    except Exception:
        return []


def _save(items):
    os.makedirs(os.path.dirname(WEBAUTHN_FILE), exist_ok=True)
    with open(WEBAUTHN_FILE, 'w') as f:
        json.dump(items, f, indent=2)
    try:
        os.chmod(WEBAUTHN_FILE, 0o600)
    except Exception:
        pass


def _challenge(action):
    """生成一次性 base64url challenge + 注册到内存表。"""
    raw = secrets.token_bytes(32)
    # base64url 编码（RFC 4648 §5）
    challenge = base64.urlsafe_b64encode(raw).rstrip(b'=').decode()
    _active_challenges[challenge] = {
        'action': action,   # 'register' | 'authenticate'
        'expires': time.time() + CHALLENGE_TTL,
    }
    # 惰性清理过期挑战
    if len(_active_challenges) > CHALLENGE_MAX:
        now = time.time()
        for k in list(_active_challenges.keys()):
            if _active_challenges[k]['expires'] < now:
                _active_challenges.pop(k, None)
    return challenge


def _consume_challenge(challenge, action):
    """验证并一次性消耗 challenge。"""
    entry = _active_challenges.pop(challenge, None)
    if not entry:
        return False
    if time.time() > entry['expires']:
        return False
    if entry['action'] != action:
        return False
    return True


def _rp_id():
    """依赖 handler 注入；这里返回默认占位，handler 层可覆盖。"""
    return os.environ.get('WEBAUTHN_RP_ID', '')


# ═══════════════════════════════════════════════════════════════
# ║                    注册阶段（绑定 Passkey）                    ║
# ═══════════════════════════════════════════════════════════════

def registration_options(rp_id=None, user_name='admin', user_display='面板管理员',
                        exclude_credential_ids=None):
    """生成 WebAuthn 注册 challenge。返回前端 navigator.credentials.create 的参数。"""
    try:
        from webauthn.helpers import bytes_to_base64url as _b64u
        from webauthn import GenerateRegistrationOptions
        from webauthn.lib.options import PublicKeyCredentialRpEntity
    except ImportError:
        return {'success': False, 'msg': 'webauthn 包未安装，请 pip install "webauthn[cryptography]"'}

    rp_id = rp_id or _rp_id() or os.environ.get('HOSTNAME', 'localhost')
    challenge = _challenge('register')

    options = GenerateRegistrationOptions(
        rp=PublicKeyCredentialRpEntity(
            id=rp_id, name='Linux 微信运维管理面板'),
        user={
            'id': _b64u(hashlib.sha256(user_name.encode()).digest()),
            'name': user_name,
            'displayName': user_display,
        },
        pub_key_cred_params=[
            {'alg': -7,   # ES256
             'type': 'public-key'},
            {'alg': -257, # RS256
             'type': 'public-key'},
            {'alg': -37,  # PS256
             'type': 'public-key'},
        ],
        challenge=challenge,
        timeout=60000,
        attestation='none',
        resident_key='preferred',       # 允许设备内置多凭证
        authenticator_selection={
            'userVerification': 'preferred',
        },
        exclude_credentials=exclude_credential_ids or [],
    )
    return {'success': True, 'options': options, 'challenge': challenge}


def verify_registration(credential, challenge, nickname=''):
    """前端把 credentials.create() 的 JSON 传回来，后端验证 + 持久化公钥。

    credential JSON 结构（浏览器原生返回）：
      {
        "type": "public-key",
        "id": "base64",
        "rawId": "base64",
        "response": {
          "attestationObject": "base64",
          "clientDataJSON": "base64"
        }
      }
    """
    try:
        from webauthn import verify_registration_response
        from webauthn.helpers import base64url_to_bytes as _b64d
    except ImportError:
        return {'success': False, 'msg': 'webauthn 包未安装'}

    if not _consume_challenge(challenge, 'register'):
        return {'success': False, 'msg': 'challenge 无效或已过期'}

    try:
        rp_id = _rp_id() or os.environ.get('HOSTNAME', 'localhost')
        verification = verify_registration_response(
            credential=credential,
            expected_challenge=_b64d(challenge),
            expected_rp_id=rp_id,
            expected_origin=None,  # 由 handler 层填充真实 origin 更稳妥
            require_user_verification=False,
        )
    except Exception as e:
        return {'success': False, 'msg': f'验证失败: {e}'}

    items = _load()
    items.append({
        'credential_id': verification.credential_id,
        'public_key': verification.public_key,
        'alg': verification.credential_type,  # 如 -7
        'counter': verification.sign_count,
        'aaguid': verification.aaguid,
        'nickname': nickname or 'Passkey',
        'created_at': int(time.time()),
    })
    _save(items)
    return {'success': True, 'msg': 'Passkey 绑定成功'}


# ═══════════════════════════════════════════════════════════════
# ║                  认证阶段（登录）                              ║
# ═══════════════════════════════════════════════════════════════

def authentication_options(rp_id=None):
    """生成 WebAuthn 登录 challenge（列出所有已注册的 credential_id 让设备选）。"""
    try:
        from webauthn import GenerateAuthenticationOptions
    except ImportError:
        return {'success': False, 'msg': 'webauthn 包未安装'}

    rp_id = rp_id or _rp_id() or os.environ.get('HOSTNAME', 'localhost')
    challenge = _challenge('authenticate')
    items = _load()
    allowed = [{'type': 'public-key', 'id': it['credential_id']} for it in items]
    options = GenerateAuthenticationOptions(
        rp_id=rp_id,
        challenge=challenge,
        timeout=60000,
        allow_credentials=allowed,
        user_verification='preferred',
    )
    return {'success': True, 'options': options, 'challenge': challenge}


def verify_authentication(credential, challenge):
    """前端 navigator.credentials.get() 结果 → 后端验签 + 更新 counter。"""
    try:
        from webauthn import verify_authentication_response
        from webauthn.helpers import base64url_to_bytes as _b64d
    except ImportError:
        return {'success': False, 'msg': 'webauthn 包未安装'}

    if not _consume_challenge(challenge, 'authenticate'):
        return {'success': False, 'msg': 'challenge 无效或已过期'}

    items = _load()
    credential_id_b64 = credential.get('id', '')
    # 找到对应已注册的 credential
    found = None
    for it in items:
        if it['credential_id'] == credential_id_b64:
            found = it
            break
    if not found:
        return {'success': False, 'msg': '未找到匹配的 Passkey（可能已被禁用或在另一台设备上）'}

    try:
        rp_id = _rp_id() or os.environ.get('HOSTNAME', 'localhost')
        verification = verify_authentication_response(
            credential=credential,
            expected_challenge=_b64d(challenge),
            expected_rp_id=rp_id,
            expected_origin=None,
            credential_public_key=found['public_key'],
            credential_current_sign_count=found.get('counter', 0),
            require_user_verification=False,
        )
    except Exception as e:
        return {'success': False, 'msg': f'验签失败: {e}'}

    # 成功 → 更新 counter（防克隆攻击，counter 只增不减）
    found['counter'] = verification.new_sign_count
    _save(items)
    return {'success': True, 'msg': 'Passkey 验证通过'}


# ═══════════════════════════════════════════════════════════════
# ║                       管理接口                                 ║
# ═══════════════════════════════════════════════════════════════

def list_credentials():
    """列出所有已绑定的 Passkey（给面板设置页展示用）。"""
    items = _load()
    return {
        'success': True,
        'credentials': [
            {
                'nickname': it.get('nickname', 'Passkey'),
                'aaguid': it.get('aaguid'),
                'alg': it.get('alg'),
                'created_at': it.get('created_at'),
                'last_used': it.get('last_used'),
            }
            for it in items
        ],
    }


def delete_credential(nickname=None, credential_id=None):
    """解绑一个 Passkey。nickname 或 credential_id 二选一。"""
    items = _load()
    new_items = [it for it in items
                 if (nickname and it.get('nickname') != nickname)
                 or (credential_id and it.get('credential_id') != credential_id)]
    _save(new_items)
    return {'success': True, 'removed': len(items) - len(new_items)}


def is_bound():
    return len(_load()) > 0
