# -*- coding: utf-8 -*-
"""远程备份目录浏览与新建：按当前备份方式列出目录、创建子目录。"""
import os
import re
import shlex
import subprocess
from urllib.parse import urlparse

from . import config as cfg
from . import curl_auth

PATH_FIELD = {'aliyunpan': 'BACKUP_ALIYUNPAN_PATH', 'bypy': 'BACKUP_BAIDU_PATH'}


def _run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, '命令未安装: %s' % cmd[0]
    except subprocess.TimeoutExpired:
        return False, '命令超时（%d 秒）' % timeout
    return p.returncode == 0, ((p.stdout or '') + (p.stderr or '')).strip()


def _env(overrides=None):
    env = cfg.load_env()
    if overrides:
        env.update({k: v for k, v in overrides.items() if v})
    return env


def _target(env, path):
    t = env.get('BACKUP_TRANSPORT', 'scp')
    path = (path or '').strip()
    if t == 'scp':
        remote = env.get('BACKUP_REMOTE', '')
        host = remote.split('@')[-1].split(':')[0]
        base = remote.split(':', 1)[1].rstrip('/') if ':' in remote else ''
        return t, host, (path or base or '~')
    if t == 'rclone':
        remote = env.get('BACKUP_RCLONE_REMOTE', '')
        if path:
            if ':' in remote:
                name, _ = remote.split(':', 1)
                full = name + ':' + path.lstrip('/')
            else:
                full = remote + ':' + path.lstrip('/')
        else:
            full = remote
        return t, None, full
    if t == 'webdav':
        base = env.get('BACKUP_WEBDAV_URL', '').rstrip('/')
        base_path = urlparse(base).path.rstrip('/')
        rel = path.strip('/')
        if base_path:
            bp = base_path.strip('/')
            if rel == bp or rel.startswith(bp + '/'):
                rel = rel[len(bp):].strip('/')
        return t, None, base + ('/' + rel if rel else '')
    if t in PATH_FIELD:
        return t, None, (path or env.get(PATH_FIELD[t], '/') or '/')
    return t, None, path


def root_path(overrides=None):
    env = _env(overrides)
    _, _, full = _target(env, '')
    return {'success': True, 'path': full, 'transport': env.get('BACKUP_TRANSPORT', 'scp')}


def list_dirs(path='', overrides=None):
    env = _env(overrides)
    t, host, full = _target(env, path)
    if t == 'scp':
        if not host:
            return {'success': False, 'output': '未配置 SCP 目标'}
        ok, out = _run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', host,
                        'find ' + shlex.quote(full) + ' -mindepth 1 -maxdepth 1 -type d -printf "%f\\n" 2>/dev/null'])
        dirs = [x.strip() for x in out.splitlines() if x.strip()]
    elif t == 'rclone':
        if not full:
            return {'success': False, 'output': '未配置 rclone 远程目标'}
        ok, out = _run(['rclone', 'lsd', full])
        dirs = [line.split()[-1] for line in out.splitlines() if line.strip()]
    elif t == 'webdav':
        if not full:
            return {'success': False, 'output': '未配置 WebDAV 地址'}
        # 先尝试 Depth: infinity 递归；部分 WebDAV 服务端不支持，fallback 到 1
        ok, out = curl_auth.run(['--max-time', '20', '-X', 'PROPFIND', '-H', 'Depth: infinity', full],
                                env.get('BACKUP_WEBDAV_USER', ''),
                                env.get('BACKUP_WEBDAV_PASS', ''), timeout=25)
        if not ok and ('400' in out or '403' in out or 'not support' in out.lower()):
            ok, out = curl_auth.run(['--max-time', '20', '-X', 'PROPFIND', '-H', 'Depth: 1', full],
                                    env.get('BACKUP_WEBDAV_USER', ''),
                                    env.get('BACKUP_WEBDAV_PASS', ''), timeout=25)
        dirs = []
        responses = re.findall(r'<[dD]:response\b.*?</[dD]:response>', out, re.S)
        for resp in responses or [out]:
            hm = re.search(r'<[dD]:href>([^<]+)</[dD]:href>', resp)
            if not hm:
                continue
            href = hm.group(1)
            is_dir = bool(re.search(r'<[dD]:resourcetype>\s*<[dD]:collection\s*/>', resp)) or href.endswith('/')
            if not is_dir:
                continue
            name = os.path.basename(href.rstrip('/'))
            if name and not name.startswith('?'):
                dirs.append(name)
        dirs = list(dict.fromkeys(dirs))
    elif t == 'aliyunpan':
        ok, out = _run(['aliyunpan', 'ls', full])
        dirs = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 4 or not parts[0].isdigit():
                continue
            name = parts[-1]
            if name.endswith('/'):
                dirs.append(name.rstrip('/'))
    elif t == 'bypy':
        ok, out = _run(['bypy', 'list', full])
        dirs = [os.path.basename(line.strip()) for line in out.splitlines() if line.strip()]
    else:
        return {'success': False, 'output': '未知的备份方式: %s' % t}
    if not ok and not dirs:
        return {'success': False, 'output': out or '列目录失败', 'path': full}
    result_path = full
    if t == 'webdav':
        base = env.get('BACKUP_WEBDAV_URL', '').rstrip('/')
        if full.startswith(base):
            result_path = full[len(base):] or '/'
    return {'success': True, 'path': result_path, 'dirs': dirs, 'transport': t}


def create_dir(path, name, overrides=None):
    name = (name or '').strip()
    if not re.match(r'^[A-Za-z0-9_-]+$', name):
        return {'success': False, 'output': '目录名只允许字母、数字、下划线、短横线'}
    env = _env(overrides)
    t, host, full = _target(env, path)
    newpath = full.rstrip('/') + '/' + name
    if t == 'scp':
        if not host:
            return {'success': False, 'output': '未配置 SCP 目标'}
        ok, out = _run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', host,
                        'mkdir -p ' + shlex.quote(newpath)])
    elif t == 'rclone':
        ok, out = _run(['rclone', 'mkdir', newpath])
    elif t == 'webdav':
        ok, out = curl_auth.run(['--max-time', '20', '-X', 'MKCOL', newpath],
                                env.get('BACKUP_WEBDAV_USER', ''),
                                env.get('BACKUP_WEBDAV_PASS', ''), timeout=25)
    elif t == 'aliyunpan':
        ok, out = _run(['aliyunpan', 'mkdir', newpath])
    elif t == 'bypy':
        ok, out = _run(['bypy', 'mkdir', newpath])
    else:
        return {'success': False, 'output': '未知的备份方式'}
    result_path = newpath
    if t == 'webdav':
        base = env.get('BACKUP_WEBDAV_URL', '').rstrip('/')
        if newpath.startswith(base):
            result_path = newpath[len(base):] or '/'
    return {'success': ok, 'path': result_path,
            'output': out or ('已创建目录: %s' % newpath if ok else '创建失败')}
