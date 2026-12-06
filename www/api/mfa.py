# -*- coding: utf-8 -*-
"""多因子认证（MFA）统一注册中心。

对外暴露统一 API，内部按 provider 分发到具体实现：
  totp     → www/api/totp.py  ✅ 已完整实现（零 pip 依赖）
  webauthn → www/api/webauthn.py  🔜 骨架完整，pip install webauthn 后可直接启用
  sms      → www/api/sms.py       🔜 骨架完整，填入 .sms.json 后可直接启用
"""
import importlib
import json
import os

_REGISTRY = {
    'totp':     {'module': 'www.api.totp',      'ready': True,  'dep': None},
    'webauthn': {'module': 'www.api.webauthn',  'ready': False, 'dep': 'webauthn'},
    'sms':      {'module': 'www.api.sms',       'ready': False, 'dep': None},
}


def is_provider_available(name):
    """返回该 provider 此刻是否可调用。"""
    meta = _REGISTRY.get(name)
    if not meta:
        return False
    if name == 'totp':
        return True
    if name == 'webauthn':
        try:
            import webauthn  # noqa: F401
            return True
        except ImportError:
            return False
    if name == 'sms':
        return os.path.exists('/wechat/www/config/.sms.json')
    return False


def get_provider(name):
    """动态加载 provider 模块（首次调用才 import，避免 import 时就炸）。"""
    if not is_provider_available(name):
        return None
    meta = _REGISTRY[name]
    mod = importlib.import_module(meta['module'])
    return mod


def capabilities():
    """返回所有 provider 及其当前可用性。"""
    out = {}
    for name, meta in _REGISTRY.items():
        out[name] = {
            'available': is_provider_available(name),
            'dep': meta['dep'],
        }
    return out
