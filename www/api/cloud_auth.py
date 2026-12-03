# -*- coding: utf-8 -*-
"""云盘 CLI 网页授权：启动 login 进程、捕获输出、接收授权码。"""
import os
import subprocess
import threading
import time
import uuid

SESSIONS = {}
TTL = 600

PROVIDERS = {
    'aliyunpan': ['aliyunpan', 'login'],
    'bypy': ['bypy', 'info'],
}


def _authorized(provider):
    if provider == 'aliyunpan':
        try:
            p = subprocess.run(['aliyunpan', 'who'], capture_output=True, text=True, timeout=10)
            out = (p.stdout or '') + (p.stderr or '')
            return p.returncode == 0 and '未登录' not in out and bool(out.strip())
        except Exception:
            return False
    if provider == 'bypy':
        path = os.path.expanduser('~/.bypy/bypy.setting.json')
        try:
            with open(path, 'r', encoding='utf-8') as f:
                txt = f.read()
            return 'access_token' in txt or 'refresh_token' in txt
        except Exception:
            return False
    return False


def auth_status(provider):
    if provider not in PROVIDERS:
        return {'success': False, 'output': '未知云盘'}
    ok = _authorized(provider)
    return {'success': True, 'authorized': ok,
            'output': '已授权' if ok else '未授权（点「网页授权」开始）'}


def _clean():
    now = time.time()
    for sid in list(SESSIONS):
        s = SESSIONS[sid]
        if now - s['ts'] > TTL or (s['proc'].poll() is not None and now - s['ts'] > 180):
            try:
                s['proc'].terminate()
            except Exception:
                pass
            SESSIONS.pop(sid, None)


def start(provider):
    _clean()
    cmd = PROVIDERS.get(provider)
    if not cmd:
        return {'success': False, 'output': '未知云盘'}
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)
    except FileNotFoundError:
        return {'success': False, 'output': 'CLI 未安装，请先安装'}
    sid = uuid.uuid4().hex[:12]
    sess = {'proc': proc, 'output': '', 'ts': time.time(), 'provider': provider, 'done': False}
    SESSIONS[sid] = sess

    def reader():
        try:
            for line in proc.stdout:
                sess['output'] = (sess['output'] + line)[-20000:]
        except Exception:
            pass
        sess['done'] = True

    threading.Thread(target=reader, daemon=True).start()
    for _ in range(25):
        if sess['output'] or sess['done']:
            break
        time.sleep(0.2)
    return {'success': True, 'sid': sid, 'output': sess['output'],
            'need_code': provider == 'bypy'}


def poll(sid):
    _clean()
    sess = SESSIONS.get(sid)
    if not sess:
        return {'success': False, 'output': '授权会话已过期，请重新开始'}
    rc = sess['proc'].poll()
    done = sess['done'] or rc is not None
    return {'success': True, 'output': sess['output'], 'done': done,
            'authorized': _authorized(sess['provider']) if done else False}


def submit(sid, code):
    _clean()
    sess = SESSIONS.get(sid)
    if not sess:
        return {'success': False, 'output': '授权会话已过期，请重新开始'}
    code = (code or '').strip()
    if not code and sess['provider'] != 'aliyunpan':
        return {'success': False, 'output': '授权码不能为空'}
    try:
        sess['proc'].stdin.write(code + '\n')
        sess['proc'].stdin.flush()
    except Exception as e:
        return {'success': False, 'output': '提交授权码失败: %s' % e}
    return {'success': True, 'output': '授权码已提交，等待验证...'}


def cancel(sid):
    sess = SESSIONS.pop(sid, None)
    if sess:
        try:
            sess['proc'].terminate()
        except Exception:
            pass
    return {'success': True, 'output': '已取消授权'}
