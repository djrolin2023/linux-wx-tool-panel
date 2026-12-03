#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Memos 笔记服务 API 代理。

配置存于 /wechat/config/memos.json（chmod 600）：
  base_url    服务地址，如 https://b.wl.gd.cn
  enabled     是否启用
  auth_type   'token'（访问令牌）或 'password'（账号密码）
  token       Personal Access Token（令牌模式）
  username / password  账号密码（密码模式，现场登录换取会话）

兼容迁移：旧 /wechat/config/secrets/memos_token 若存在则自动并入新配置。
前端只访问本模块暴露的 /api/memos* 接口，令牌/密码不出后端。
"""
import json
import os
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE = ''   # 不设默认地址，由用户在面板中填写
CONFIG_FILE = '/wechat/config/memos.json'
LEGACY_TOKEN_FILE = '/wechat/config/secrets/memos_token'
_TIMEOUT = 20

_SESSION = {'cookie': '', 'time': 0}   # 密码模式内存会话缓存
_SESSION_TTL = 30 * 60


def _load_config():
    cfg = {'base_url': DEFAULT_BASE, 'enabled': True,
           'auth_type': 'token', 'token': '', 'username': '', 'password': ''}
    if os.path.exists(CONFIG_FILE):
        try:
            cfg.update(json.load(open(CONFIG_FILE, encoding='utf-8')))
        except Exception:
            pass
    # 迁移旧令牌文件
    if not cfg.get('token') and os.path.exists(LEGACY_TOKEN_FILE):
        try:
            tok = open(LEGACY_TOKEN_FILE, encoding='utf-8').read().strip()
            if tok:
                cfg['token'] = tok
                _save_config(cfg)
        except Exception:
            pass
    return cfg


def _save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(CONFIG_FILE, 0o600)
    except Exception:
        pass


def _signin(username, password):
    """账号密码登录，返回会话 Cookie（或 JSON 中的 token）。"""
    cfg = _load_config()
    base = (cfg.get('base_url') or '').rstrip('/')
    if not base:
        raise RuntimeError('Memos 服务地址未配置，请在「服务配置 → Memos笔记」中填写')
    url = base + '/api/auth/signin'
    body = json.dumps({'username': username, 'password': password,
                       'neverExpire': True}).encode('utf-8')
    req = urllib.request.Request(url, data=body, method='POST')
    req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            set_cookie = resp.headers.get('Set-Cookie', '') or ''
            cookie = ''
            for part in set_cookie.split(','):
                part = part.strip()
                if part.startswith('memos_access_token='):
                    cookie = part.split(';')[0]
                    break
            if not cookie:
                try:
                    data = json.loads(resp.read().decode('utf-8', 'replace'))
                    tok = data.get('accessToken') or data.get('token') or ''
                    if tok:
                        cookie = 'memos_access_token=' + tok
                except Exception:
                    pass
            if not cookie:
                raise RuntimeError('登录成功但未获取到会话令牌')
            return cookie
    except urllib.error.HTTPError as e:
        raw = e.read().decode('utf-8', 'replace')
        try:
            detail = json.loads(raw).get('message', raw[:200])
        except Exception:
            detail = raw[:200]
        raise RuntimeError(f'Memos 登录失败（{e.code}）: {detail}')


def _auth_headers(force_refresh=False):
    """按配置的认证方式构造请求头。"""
    cfg = _load_config()
    if cfg.get('auth_type') == 'password':
        now = time.time()
        if not force_refresh and _SESSION['cookie'] and now - _SESSION['time'] < _SESSION_TTL:
            return {'Cookie': _SESSION['cookie']}
        cookie = _signin(cfg.get('username', ''), cfg.get('password', ''))
        _SESSION['cookie'] = cookie
        _SESSION['time'] = now
        return {'Cookie': cookie}
    token = cfg.get('token', '')
    if not token:
        raise RuntimeError('Memos 访问令牌未配置')
    return {'Authorization': 'Bearer ' + token}


def _request(method, path, body=None, params=None):
    cfg = _load_config()
    base = (cfg.get('base_url') or '').rstrip('/')
    if not base:
        raise RuntimeError('Memos 服务地址未配置，请在「服务配置 → Memos笔记」中填写')
    url = base + path
    if params:
        url += '?' + urllib.parse.urlencode(params)
    data = json.dumps(body).encode('utf-8') if body is not None else None
    headers = _auth_headers()
    if data:
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            raw = resp.read().decode('utf-8', 'replace')
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        # 会话过期时重登一次再试
        if e.code == 401 and cfg.get('auth_type') == 'password':
            headers = _auth_headers(force_refresh=True)
            req2 = urllib.request.Request(url, data=data, method=method)
            for k, v in headers.items():
                req2.add_header(k, v)
            with urllib.request.urlopen(req2, timeout=_TIMEOUT) as resp:
                raw = resp.read().decode('utf-8', 'replace')
                return json.loads(raw) if raw else {}
        raw = e.read().decode('utf-8', 'replace')
        try:
            detail = json.loads(raw)
        except Exception:
            detail = raw[:300]
        raise RuntimeError(f'Memos API {e.code}: {detail}')
    except Exception as e:
        raise RuntimeError(f'Memos 请求失败: {e}')


def _mask_secret(s):
    """令牌脱敏：保留前缀与末尾，中间以 … 代替（'…' 同时是回显标记）。"""
    s = str(s or '')
    if not s:
        return ''
    if len(s) <= 14:
        return s[:2] + '****'
    return s[:10] + '…' + s[-4:]


def get_config():
    """脱敏配置，供前端回显。"""
    cfg = _load_config()
    return {
        'base_url': cfg.get('base_url', ''),
        'enabled': bool(cfg.get('enabled', True)),
        'auth_type': cfg.get('auth_type', 'token'),
        'username': cfg.get('username', ''),
        'has_token': bool(cfg.get('token')),
        'has_password': bool(cfg.get('password')),
        'token_masked': _mask_secret(cfg.get('token')),
    }


def save_config(data):
    cfg = _load_config()
    base = (data.get('base_url') or '').strip()
    if base:
        if not base.startswith('http://') and not base.startswith('https://'):
            base = 'https://' + base
        cfg['base_url'] = base.rstrip('/')
    cfg['enabled'] = bool(data.get('enabled', True))
    auth = data.get('auth_type')
    if auth in ('token', 'password'):
        cfg['auth_type'] = auth
    # 凭据：传新值覆盖；传空/脱敏回显值保留旧值；传 'clear' 清除
    token = data.get('token')
    if token == 'clear':
        cfg['token'] = ''
    elif token and str(token).strip():
        t = str(token).strip()
        if '…' not in t and '*' not in t:   # 脱敏回显值不作为新令牌
            cfg['token'] = t
    username = data.get('username')
    if username is not None:
        cfg['username'] = str(username).strip()
    password = data.get('password')
    if password == 'clear':
        cfg['password'] = ''
    elif password and str(password).strip():
        cfg['password'] = str(password).strip()
    # 一致性校验
    if cfg.get('enabled', True) and not cfg.get('base_url'):
        return {'success': False, 'error': '请填写 Memos 服务地址'}
    if cfg['auth_type'] == 'token' and not cfg.get('token'):
        return {'success': False, 'error': '令牌模式下请填写访问令牌（PAT）'}
    if cfg['auth_type'] == 'password' and (not cfg.get('username') or not cfg.get('password')):
        return {'success': False, 'error': '账号密码模式下请填写用户名和密码'}
    _save_config(cfg)
    return {'success': True, 'config': get_config()}


def test_connection():
    try:
        users = _request('GET', '/api/users')
        return {'success': True, 'user_count': len(users.get('users', [])),
                'base_url': _load_config().get('base_url')}
    except Exception as e:
        return {'success': False, 'error': str(e)}


def status():
    cfg = _load_config()
    if not cfg.get('enabled', True):
        return {'success': False, 'error': 'Memos 接入未启用'}
    try:
        users = _request('GET', '/api/users')
        return {'success': True, 'base_url': cfg.get('base_url'),
                'user_count': len(users.get('users', [])),
                'auth_type': cfg.get('auth_type'), 'token_configured': True}
    except Exception as e:
        return {'success': False, 'error': str(e)}


def list_memos(page_size=200, keyword='', limit=50):
    """列出笔记，关键词在本地内容/摘要中过滤。"""
    try:
        params = {'pageSize': min(max(int(page_size), 1), 1000)}
        data = _request('GET', '/api/memos', params=params)
        memos_list = data.get('memos', [])
        kw = (keyword or '').strip().lower()
        if kw:
            memos_list = [m for m in memos_list
                          if kw in (m.get('content') or '').lower()
                          or kw in (m.get('snippet') or '').lower()]
        result = []
        for m in memos_list[:int(limit)]:
            result.append({
                'name': m.get('name', ''),
                'content': m.get('content', ''),
                'snippet': m.get('snippet', ''),
                'create_time': m.get('createTime', ''),
                'update_time': m.get('updateTime', ''),
                'tags': m.get('tags', []),
            })
        return {'success': True, 'memos': result, 'total': len(memos_list),
                'returned': len(result)}
    except Exception as e:
        traceback.print_exc()
        return {'success': False, 'error': str(e), 'memos': []}


def create_memo(content, visibility='PRIVATE'):
    content = (content or '').strip()
    if not content:
        return {'success': False, 'error': '内容不能为空'}
    if len(content) > 100000:
        return {'success': False, 'error': '内容过长（上限 10 万字符）'}
    try:
        data = _request('POST', '/api/memos',
                        body={'content': content, 'visibility': visibility})
        return {'success': True, 'memo': data}
    except Exception as e:
        traceback.print_exc()
        return {'success': False, 'error': str(e)}


def delete_memo(name):
    name = (name or '').strip()
    if not name.startswith('memos/'):
        return {'success': False, 'error': '无效的笔记标识'}
    try:
        _request('DELETE', '/api/' + urllib.parse.quote(name))
        return {'success': True}
    except Exception as e:
        return {'success': False, 'error': str(e)}


_STATS_CACHE = {'data': None, 'time': 0}


def stats():
    """笔记统计（总数/今日/本月），60 秒缓存，供仪表盘与首页。"""
    now = time.time()
    if _STATS_CACHE['data'] and now - _STATS_CACHE['time'] < 60:
        return _STATS_CACHE['data']
    try:
        import datetime
        data = _request('GET', '/api/memos', params={'pageSize': 1000})
        memos_list = data.get('memos', [])
        today = time.strftime('%Y-%m-%d')
        month = time.strftime('%Y-%m')
        today_n = month_n = 0
        for m in memos_list:
            try:
                dt = datetime.datetime.fromisoformat(
                    str(m.get('createTime') or '').replace('Z', '+00:00'))
                if dt.tzinfo:
                    dt = dt.astimezone()
                d = dt.strftime('%Y-%m-%d')
            except Exception:
                continue
            if d == today:
                today_n += 1
            if d[:7] == month:
                month_n += 1
        result = {'success': True, 'total': len(memos_list), 'today': today_n,
                  'month': month_n, 'base_url': _load_config().get('base_url')}
        _STATS_CACHE['data'] = result
        _STATS_CACHE['time'] = now
        return result
    except Exception as e:
        return {'success': False, 'error': str(e), 'total': 0, 'today': 0, 'month': 0}
