# -*- coding: utf-8 -*-
"""WebAuthn (FIDO2 / Passkey) — webauthn v3.x 函数式 API。

前置条件：
  pip install --break-system-packages "webauthn[cryptography]"
  面板部署在 HTTPS（或 http://localhost）域名

存储：
  /wechat/www/config/.webauthn.json
"""
import base64
import hashlib
import json
import os
import secrets
import time

try:
    import webauthn as _wa
    from webauthn import (
        generate_registration_options, verify_registration_response,
        generate_authentication_options, verify_authentication_response,
        options_to_json,
    )
    from webauthn.helpers import base64url_to_bytes as _b64d, bytes_to_base64url as _b64e
    _WA_OK = True
except ImportError:
    _WA_OK = False


WEBAUTHN_FILE = '/wechat/www/config/.webauthn.json'
CHALLENGE_TTL = 120
CHALLENGE_MAX = 32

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


def _challenge_token(action):
    raw = secrets.token_bytes(32)
    token = base64.urlsafe_b64encode(raw).rstrip(b'=').decode()
    _active_challenges[token] = {'action': action, 'expires': time.time() + CHALLENGE_TTL}
    if len(_active_challenges) > CHALLENGE_MAX:
        now = time.time()
        for k in list(_active_challenges.keys()):
            if _active_challenges[k]['expires'] < now:
                _active_challenges.pop(k, None)
    return token


def _consume_challenge(token, action):
    entry = _active_challenges.pop(token, None)
    if not entry:
        return False
    if time.time() > entry['expires']:
        return False
    if entry['action'] != action:
        return False
    return True


def _rp_id(rp_id=None):
    if rp_id:
        return rp_id
    return os.environ.get('WEBAUTHN_RP_ID') or os.environ.get('HOSTNAME', 'localhost')


# ═══════════════════════════════════════════════════════════════
# ║                    注册阶段                                   ║
# ═══════════════════════════════════════════════════════════════

def registration_options(rp_id=None, user_name='admin', user_display='面板管理员'):
    if not _WA_OK:
        return {'success': False, 'msg': 'webauthn 包未安装。请执行：pip install --break-system-packages "webauthn[cryptography]"'}

    rp_id = _rp_id(rp_id)
    token = _challenge_token('register')
    # token 同时作为 webauthn 原生 bytes challenge 和返回给前端的 base64url 字符串
    challenge_bytes = _b64d(token)

    opts = generate_registration_options(
        rp_id=rp_id,
        rp_name='Linux 微信运维管理面板',
        user_name=user_name,
        user_id=hashlib.sha256(user_name.encode()).digest(),
        user_display_name=user_display,
        challenge=challenge_bytes,
        timeout=60000,
        # 传枚举实例（webauthn 3.x 需要，不能传字符串）
    )
    # options_to_json 返回 JSON 字符串，再 parse 成 dict 给 handler 返回
    opts_dict = json.loads(options_to_json(opts))
    return {'success': True, 'options': opts_dict, 'challenge': token}


def verify_registration(credential, challenge_token, nickname='', rp_id=None, expected_origin=None):
    if not _WA_OK:
        return {'success': False, 'msg': 'webauthn 包未安装'}

    if not _consume_challenge(challenge_token, 'register'):
        return {'success': False, 'msg': 'challenge 无效或已过期'}

    try:
        verification = verify_registration_response(
            credential=credential,           # handler 已 json.loads 成 dict 或直接传 str
            expected_challenge=_b64d(challenge_token),
            expected_rp_id=_rp_id(rp_id),
            expected_origin=expected_origin or ('https://' + _rp_id(rp_id)),
            require_user_verification=False,
        )
    except Exception as e:
        return {'success': False, 'msg': f'验证失败: {e}'}

    from webauthn.helpers import decode_credential_public_key
    public_key = verification.credential_public_key
    alg = int(decode_credential_public_key(public_key).alg)
    items = _load()
    items.append({
        'credential_id': _b64e(verification.credential_id),
        'public_key': _b64e(public_key),
        'alg': alg,
        'counter': verification.sign_count,
        'aaguid': verification.aaguid,
        'nickname': nickname or 'Passkey',
        'created_at': int(time.time()),
    })
    _save(items)
    return {'success': True, 'msg': 'Passkey 绑定成功'}


# ═══════════════════════════════════════════════════════════════
# ║                    认证阶段                                   ║
# ═══════════════════════════════════════════════════════════════

def authentication_options(rp_id=None):
    if not _WA_OK:
        return {'success': False, 'msg': 'webauthn 包未安装'}

    rp_id = _rp_id(rp_id)
    token = _challenge_token('authenticate')
    challenge_bytes = _b64d(token)

    items = _load()
    from webauthn.helpers.structs import PublicKeyCredentialDescriptor, PublicKeyCredentialType
    allowed = [PublicKeyCredentialDescriptor(
        id=_b64d(it['credential_id']), type=PublicKeyCredentialType.PUBLIC_KEY)
               for it in items]

    opts = generate_authentication_options(
        rp_id=rp_id,
        challenge=challenge_bytes,
        timeout=60000,
        allow_credentials=allowed or None,
        # user_verification 默认 preferred（webauthn 3.x 要求枚举实例）
    )
    opts_dict = json.loads(options_to_json(opts))
    return {'success': True, 'options': opts_dict, 'challenge': token}


def verify_authentication(credential, challenge_token, rp_id=None, expected_origin=None):
    if not _WA_OK:
        return {'success': False, 'msg': 'webauthn 包未安装'}

    if not _consume_challenge(challenge_token, 'authenticate'):
        return {'success': False, 'msg': 'challenge 无效或已过期'}

    items = _load()
    credential_id_b64 = credential.get('id', '') if isinstance(credential, dict) else ''
    found = None
    for it in items:
        if it['credential_id'] == credential_id_b64:
            found = it
            break
    if not found:
        return {'success': False, 'msg': '未找到匹配的 Passkey'}

    try:
        verification = verify_authentication_response(
            credential=credential,
            expected_challenge=_b64d(challenge_token),
            expected_rp_id=_rp_id(rp_id),
            expected_origin=expected_origin or ('https://' + _rp_id(rp_id)),
            credential_public_key=_b64d(found['public_key']),
            credential_current_sign_count=int(found.get('counter', 0)),
            require_user_verification=False,
        )
    except Exception as e:
        return {'success': False, 'msg': f'验签失败: {e}'}

    found['counter'] = int(verification.new_sign_count)
    _save(items)
    return {'success': True, 'msg': 'Passkey 验证通过'}


# ═══════════════════════════════════════════════════════════════
# ║                       管理接口                                 ║
# ═══════════════════════════════════════════════════════════════

def list_credentials():
    if not _WA_OK:
        return {'success': False, 'msg': 'webauthn 包未安装',
                'hint': 'pip install --break-system-packages "webauthn[cryptography]"'}
    items = _load()
    return {'success': True, 'credentials': [
        {
            'nickname': it.get('nickname', 'Passkey'),
            'aaguid': it.get('aaguid'),
            'alg': it.get('alg'),
            'created_at': it.get('created_at'),
            'last_used': it.get('last_used'),
        } for it in items
    ]}


def delete_credential(nickname=None, credential_id=None):
    items = _load()
    new_items = [it for it in items
                 if not ((nickname and it.get('nickname') == nickname)
                          or (credential_id and it.get('credential_id') == credential_id))]
    _save(new_items)
    return {'success': True, 'removed': len(items) - len(new_items)}


def is_bound():
    return len(_load()) > 0
