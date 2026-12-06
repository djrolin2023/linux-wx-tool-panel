# -*- coding: utf-8 -*-
"""异地备份拉取/列出：统一走 rclone（支持 70+ 云盘）。

用户用 rclone config 配好 remote 后，面板只需要填 BACKUP_RCLONE_REMOTE="my_remote:备份路径"。
"""
import os
import re
import shlex
import subprocess
import tarfile
from datetime import datetime

from . import config as cfg


FIND_RE = re.compile(r'wechat(?:_full|_backup|_config|_chat|_sys|_data)?(?:_auto)?(?:_\d{8})?(?:_\d{6})?\.(?:tar\.gz|tgz|zip|bin)')
INBOX_DIR = '/wechat/backup/remote_inbox'


def _run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, '所需命令未安装: %s' % cmd[0]
    except subprocess.TimeoutExpired:
        return False, '命令超时（%d 秒）' % timeout
    out = (p.stdout or '') + (p.stderr or '')
    return p.returncode == 0, out.strip()


def _name_info(name):
    if not FIND_RE.match(name):
        return None
    encrypted = name.endswith('.bin')
    return {'name': name, 'encrypted': encrypted}


def list_remote():
    env = cfg.load_env()
    remote = env.get('BACKUP_RCLONE_REMOTE', '').rstrip('/')
    if not remote:
        return {'success': False, 'output': '未配置 rclone 远程目标，请在终端运行 rclone config 配置 remote 后在面板填写'}
    ok, out = _run(['rclone', 'lsf', '--files-only', remote])
    if not ok:
        return {'success': False, 'output': out or '列出远程备份失败'}
    names = sorted(set(FIND_RE.findall(out)), reverse=True)
    items = [x for x in (_name_info(n) for n in names) if x]
    return {'success': True, 'items': items, 'transport': 'rclone',
            'output': '共 %d 个异地备份' % len(items)}


AUTO_DIR = '/wechat/backup/auto'


def local_auto_list():
    os.makedirs(AUTO_DIR, exist_ok=True)
    items = []
    for n in os.listdir(AUTO_DIR):
        info = _name_info(n)
        if info:
            info['size'] = os.path.getsize(os.path.join(AUTO_DIR, n))
            items.append(info)
    items.sort(key=lambda x: x['name'], reverse=True)
    return {'success': True, 'items': items}


def create():
    """创建本地自动备份并立即上传 rclone；成功以脚本日志中的异地完成标记为准。"""
    env = cfg.load_env()
    if not (env.get('BACKUP_RCLONE_REMOTE') or '').strip():
        return {'success': False, 'output': '未配置 BACKUP_RCLONE_REMOTE，无法异地备份'}
    os.makedirs(AUTO_DIR, exist_ok=True)
    before = set(os.listdir(AUTO_DIR))
    ok, out = _run(['bash', '/wechat/lib/backup.sh'], timeout=600)
    after = set(os.listdir(AUTO_DIR))
    fresh = sorted(after - before, reverse=True)
    name = fresh[0] if fresh else ''
    uploaded = '异地备份完成' in out or 'rclone' in out.lower()
    msg = out[-4000:] or '备份脚本无输出'
    if not uploaded:
        msg += '\n\n本地备份已生成，但异地上传未成功；请检查 rclone 配置后重试。'
    return {'success': bool(ok and uploaded), 'output': msg.strip(),
            'name': name, 'local': local_auto_list().get('items', [])}


def fetch(name):
    info = _name_info(name)
    if not info:
        return {'success': False, 'output': '备份文件名不合法'}
    env = cfg.load_env()
    remote = (env.get('BACKUP_RCLONE_REMOTE') or '').rstrip('/')
    if not remote:
        return {'success': False, 'output': '未配置 rclone 远程目标'}
    os.makedirs(INBOX_DIR, exist_ok=True)
    dst = os.path.join(INBOX_DIR, name)
    if os.path.exists(dst):
        return {'success': True, 'path': dst, 'output': '已存在本地副本: %s' % dst}
    cmd = ['rclone', 'copyto', remote + '/' + name, dst]
    ok, out = _run(cmd, timeout=240)
    if not ok or not os.path.exists(dst):
        return {'success': False, 'output': out or '拉取失败'}
    return {'success': True, 'path': dst, 'output': '已拉取到本地: %s' % dst}


def restore(name, token):
    info = _name_info(name)
    if not info:
        return {'success': False, 'output': '备份文件名不合法'}
    expect = 'RESTORE:' + name
    if token != expect:
        return {'success': False, 'output': '令牌不匹配，请按弹窗中预填的 RESTORE:文件名 格式确认'}

    # 优先使用本地自动备份目录里的同名包，免去网盘重复下载
    local = os.path.join('/wechat/backup/auto', name)
    if os.path.exists(local):
        path = local
        src_text = '本地自动备份'
    else:
        got = fetch(name)
        if not got.get('success'):
            return got
        path = got['path']
        src_text = '异地 rclone 网盘'

    tar_path = path
    if info['encrypted']:
        pwd = cfg.load_env().get('BACKUP_GPG_PASSPHRASE', '')
        if not pwd:
            return {'success': False, 'output': '备份已加密，但未配置 BACKUP_GPG_PASSPHRASE'}
        tar_path = path[:-4]
        p = subprocess.run(
            ['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback',
             '--passphrase-fd', '0', '-o', tar_path, '-d', path],
            input=(pwd + '\n').encode(), capture_output=True, timeout=60)
        if p.returncode != 0 or not os.path.exists(tar_path):
            return {'success': False, 'output': '解密失败（口令错误或文件损坏）'}

    try:
        with tarfile.open(tar_path, 'r:gz') as tf:
            members = {}
            for m in tf.getmembers():
                if not m.isfile():
                    continue
                rel = re.sub(r'^\./', '', m.name)
                target = _target(rel)
                if target:
                    members[rel] = (m, target)
    except Exception as e:
        return {'success': False, 'output': '备份包无效: %s' % e}
    if not members:
        return {'success': False, 'output': '备份包内没有可恢复的白名单文件'}

    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    snap = os.path.join('/wechat/backup', 'remote_restore_before_' + ts)
    restored = []
    try:
        # 先快照要覆盖的文件
        for rel, (m, target) in members.items():
            if os.path.exists(target):
                os.makedirs(snap, exist_ok=True)
                try:
                    os.makedirs(os.path.join(snap, os.path.dirname(rel)), exist_ok=True)
                    os.rename(target, os.path.join(snap, rel))
                except Exception:
                    pass
        with tarfile.open(tar_path, 'r:gz') as tf:
            for rel, (m, target) in members.items():
                tf.extract(m, path=os.path.dirname(target))
                restored.append(rel)
    except Exception as e:
        # 回滚快照
        try:
            for rel, (m, target) in members.items():
                snap_path = os.path.join(snap, rel)
                if os.path.exists(snap_path):
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    os.rename(snap_path, target)
        except Exception:
            pass
        return {'success': False, 'output': '恢复失败: %s' % e}
    return {'success': True, 'output': '从 %s 恢复完成（已自动快照到 %s）：%s' % (
        src_text, os.path.basename(snap), ', '.join(restored))}


def _target(rel):
    """白名单：只恢复这些文件，其他一律忽略。"""
    M = {
        'config/env.sh': '/wechat/config/env.sh',
        'www/config/env.sh': '/wechat/www/config/env.sh',
        'www/config/proxy.json': '/wechat/www/config/proxy.json',
        'www/config/blocked_domains.json': '/wechat/www/config/blocked_domains.json',
        'www/config/dnsmasq_custom.conf': '/wechat/www/config/dnsmasq_custom.conf',
        'www/config/ddns.json': '/wechat/www/config/ddns.json',
        'ssl/full.crt': '/wechat/ssl/full.crt',
        'ssl/private.key': '/wechat/ssl/private.key',
        'ssl_nginx/full.crt': '/wechat/ssl_nginx/full.crt',
        'ssl_nginx/private.key': '/wechat/ssl_nginx/private.key',
        'nginx/conf.d/wechat.conf': '/wechat/nginx/conf.d/wechat.conf',
        'channels.json': '/wechat/www/config/channels.json',
        'wechat_notify_channels.json': '/wechat/www/config/wechat_notify_channels.json',
        'image_aes_key.txt': '/wechat/image_aes_key.txt',
    }
    return M.get(rel)
