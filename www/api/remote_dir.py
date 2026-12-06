# -*- coding: utf-8 -*-
"""远程目录浏览与新建：统一走 rclone（支持 70+ 云盘）。"""
import os
import subprocess

from . import config as cfg


def _run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, '命令未安装: %s' % cmd[0]
    except subprocess.TimeoutExpired:
        return False, '命令超时（%d 秒）' % timeout
    return p.returncode == 0, ((p.stdout or '') + (p.stderr or '')).strip()


def _target(path):
    env = cfg.load_env()
    remote = (env.get('BACKUP_RCLONE_REMOTE') or '').rstrip('/')
    if not remote:
        return None
    path = (path or '').strip().lstrip('/')
    if path:
        if ':' in remote:
            name, _ = remote.split(':', 1)
            return name + ':' + path
        return remote + ':' + path
    return remote


def root_path():
    env = cfg.load_env()
    remote = (env.get('BACKUP_RCLONE_REMOTE') or '').rstrip('/')
    return {'success': True, 'path': remote, 'transport': 'rclone'}


def list_dir(path=''):
    full = _target(path)
    if not full:
        return {'success': False, 'output': '未配置 rclone remote'}
    ok, out = _run(['rclone', 'lsd', full], timeout=30)
    if not ok:
        return {'success': False, 'output': out or '列出目录失败'}
    dirs = []
    for line in out.splitlines():
        parts = line.split(None, 1)
        if len(parts) >= 2 and ' directory' in parts[0]:
            dirs.append(parts[1].strip())
    # rclone lsd 只列子目录，再 lsf 列文件
    ok2, out2 = _run(['rclone', 'lsf', full], timeout=30)
    files = []
    if ok2 and out2:
        for line in out2.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.endswith('/'):
                continue
            files.append(line)
    return {'success': True, 'dirs': dirs, 'files': files,
            'full_path': full, 'transport': 'rclone'}


def mkdir(path):
    full = _target(path)
    if not full:
        return {'success': False, 'output': '未配置 rclone remote'}
    ok, out = _run(['rclone', 'mkdir', full], timeout=15)
    if ok:
        return {'success': True, 'output': f'已创建目录: {full}'}
    return {'success': False, 'output': out or '创建目录失败'}
