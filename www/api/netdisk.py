# -*- coding: utf-8 -*-
"""网盘启用配置与通用上传：供本地备份勾选「保存到网盘」后使用。

一个网盘一张卡片、独立启用开关；上传时并发无关地逐个执行，
返回每个渠道的成功/失败详情，并发送通知（成功与失败都发）。
"""
import os
import subprocess

from . import config as cfg
from . import curl_auth

ENABLE_KEYS = {
    'scp': 'BACKUP_ENABLE_SCP',
    'rclone': 'BACKUP_ENABLE_RCLONE',
    'webdav': 'BACKUP_ENABLE_WEBDAV',
    'aliyunpan': 'BACKUP_ENABLE_ALIYUNPAN',
    'bypy': 'BACKUP_ENABLE_BAIDU',
}
REQUIRED_KEYS = {
    'scp': 'BACKUP_REMOTE',
    'rclone': 'BACKUP_RCLONE_REMOTE',
    'webdav': 'BACKUP_WEBDAV_URL',
    'aliyunpan': 'BACKUP_ALIYUNPAN_PATH',
    'bypy': 'BACKUP_BAIDU_PATH',
}
NAMES = {
    'scp': 'SSH/SCP', 'rclone': 'rclone', 'webdav': 'WebDAV',
    'aliyunpan': '阿里云盘', 'bypy': '百度网盘',
}


def _run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, '命令未安装: %s' % cmd[0]
    except subprocess.TimeoutExpired:
        return False, '命令超时（%d 秒）' % timeout
    return p.returncode == 0, ((p.stdout or '') + (p.stderr or '')).strip()


def enabled():
    """返回已启用且已配置好的网盘列表。"""
    env = cfg.load_env()
    out = []
    for t, key in ENABLE_KEYS.items():
        if str(env.get(key, '')).lower() not in ('1', 'true', 'yes', 'on'):
            continue
        if not (env.get(REQUIRED_KEYS[t]) or '').strip():
            continue
        out.append(t)
    return out


def upload_one(transport, filepath, env=None):
    env = env or cfg.load_env()
    name = os.path.basename(filepath)
    if transport == 'scp':
        ok, out = _run(['scp', '-q', '-o', 'BatchMode=yes', filepath,
                        (env.get('BACKUP_REMOTE', '') or '').rstrip('/') + '/'])
    elif transport == 'rclone':
        remote = env.get('BACKUP_RCLONE_REMOTE', '').rstrip('/')
        ok, out = _run(['rclone', 'copyto', filepath, remote + '/' + name])
    elif transport == 'webdav':
        url = env.get('BACKUP_WEBDAV_URL', '').rstrip('/')
        ok, out = curl_auth.run(['--max-time', '600', '-T', filepath, url + '/' + name],
                                env.get('BACKUP_WEBDAV_USER', ''),
                                env.get('BACKUP_WEBDAV_PASS', ''), timeout=620)
    elif transport == 'aliyunpan':
        ok, out = _run(['aliyunpan', 'upload', filepath,
                        env.get('BACKUP_ALIYUNPAN_PATH', '/')], timeout=1800)
    elif transport == 'bypy':
        ok, out = _run(['bypy', 'upload', filepath,
                        env.get('BACKUP_BAIDU_PATH', '/')], timeout=1800)
    else:
        return False, '未知网盘: %s' % transport
    detail = (out or '').strip().splitlines()
    return ok, (detail[-1] if detail else ('上传成功' if ok else '上传失败'))[:300]


def upload_to_all(filepath):
    """上传到所有已启用网盘，返回逐渠道结果。"""
    env = cfg.load_env()
    targets = enabled()
    if not targets:
        return {'count': 0, 'results': [], 'ok': 0}
    results = []
    for t in targets:
        ok, detail = upload_one(t, filepath, env)
        results.append({'transport': t, 'name': NAMES[t],
                        'success': bool(ok), 'detail': detail})
    return {'count': len(results), 'results': results,
            'ok': sum(1 for r in results if r['success'])}


def upload_local(name):
    """把本地已有备份包上传到所有启用网盘。"""
    import re as _re
    if not name or not _re.match(r'^[A-Za-z0-9_\-.]+$', name):
        return {'success': False, 'output': '文件名不合法'}
    paths = [os.path.join('/wechat/backup', name),
             os.path.join('/wechat/backup/auto', name)]
    filepath = None
    for p in paths:
        if os.path.isfile(p):
            filepath = p
            break
    if not filepath:
        return {'success': False, 'output': '未找到本地备份: %s' % name}
    result = upload_to_all(filepath)
    notify_backup_result('网盘上传', filepath, result, event_id='backup_uploaded')
    if not result['count']:
        return {'success': False, 'output': '未配置启用网盘，无法上传'}
    out = '上传至云盘: %d/%d 成功\n' % (result['ok'], result['count'])
    for r in result['results']:
        out += '• %s: %s — %s\n' % (r['name'], '成功' if r['success'] else '失败', r.get('detail', ''))
    return {'success': result['ok'] > 0, 'output': out.strip(), 'upload': result}


def notify_backup_result(kind, filepath, upload=None, error=None, event_id=None):
    """备份/上传结果通知：成功失败都发，含文件名、大小、渠道。

    走面板配置的模板（send_event → send_notification_v2），因此：
    受 NOTIFY_ENABLED 总开关、模板 enabled 与 throttle_minutes 频率限制约束，
    模板里的 {backup_type}/{backup_file}/{backup_size}/{upload_summary}/{upload_details}
    与实际收到的内容一一对应。
    """
    try:
        from . import notification
    except Exception:
        return None
    try:
        fname = os.path.basename(filepath) if filepath else '（未生成文件）'
        size = ''
        if filepath and os.path.exists(filepath):
            n = os.path.getsize(filepath)
            size = ('%.1f MB' % (n / 1024 / 1024)) if n >= 1024 * 1024 else ('%.1f KB' % (n / 1024))
        summary = '未上传'
        details = ''
        if upload:
            summary = '%d/%d 成功' % (upload.get('ok', 0), upload.get('count', 0))
            for r in upload.get('results', []):
                details += '• %s: %s — %s\n' % (
                    r['name'], '成功' if r['success'] else '失败', r.get('detail', ''))
            details = details.strip()
        if not event_id:
            event_id = 'backup_failed' if error else 'backup_done'
        kwargs = {
            'backup_type': kind,
            'backup_file': fname,
            'backup_size': size or '未知',
            'upload_summary': summary,
            'upload_details': details,
            'error': error or '',
        }
        return notification.send_event(event_id, **kwargs)
    except Exception:
        return None
