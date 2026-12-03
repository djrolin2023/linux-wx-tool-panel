# -*- coding: utf-8 -*-
"""异地备份管理：列出网盘备份包、拉取到本地、校验后恢复白名单配置。"""
import os
import re
import shlex
import shutil
import subprocess
import tarfile
from datetime import datetime

from . import config as cfg
from . import curl_auth

INBOX_DIR = '/wechat/backup/remote_inbox'
BACKUP_RE = re.compile(r'^wechat-config-(\d{8})-(\d{6})\.tar\.gz(\.gpg)?$')
FIND_RE = re.compile(r'wechat-config-\d{8}-\d{6}\.tar\.gz(?:\.gpg)?')

# 只允许恢复这些文件；不恢复 scripts/，避免覆盖正在运行的面板脚本
RESTORE_MAP = {
    'config/env.sh': '/wechat/config/env.sh',
    'config/memotrace.json': '/wechat/config/memotrace.json',
    'www/config/notify_channels.json': '/wechat/www/config/notify_channels.json',
    'www/config/proxy.json': '/wechat/www/config/proxy.json',
    'www/config/data/panel_snapshot.db': '/wechat/www/config/data/panel_snapshot.db',
    'etc/caddy/Caddyfile': '/etc/caddy/Caddyfile',
    'openclaw/openclaw.json': '/wechat/program/openclaw/openclaw.json',
    'openclaw/auth-profiles.json': '/wechat/program/openclaw/auth-profiles.json',
    'openclaw/exec-approvals.json': '/wechat/program/openclaw/exec-approvals.json',
    'openclaw/state/openclaw.sqlite': '/wechat/program/openclaw/state/openclaw.sqlite',
    'memotrace/db_key.txt': '/wechat/www/memotrace/db_key.txt',
    'memotrace/all_keys.json': '/wechat/www/memotrace/all_keys.json',
}


def _target(rel):
    if rel in RESTORE_MAP:
        return RESTORE_MAP[rel]
    if rel.startswith('etc/systemd/system/') and rel.endswith('.service'):
        base = os.path.basename(rel)
        if re.match(r'^(wechat-|openclaw-gateway|ddns-go)', base):
            return '/etc/systemd/system/' + base
    return None


def _name_info(name):
    m = BACKUP_RE.match(name or '')
    if not m:
        return None
    try:
        ts = datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M%S')
        t = ts.strftime('%Y-%m-%d %H:%M:%S')
    except ValueError:
        t = m.group(1) + ' ' + m.group(2)
    return {'name': name, 'time': t, 'encrypted': bool(m.group(3))}


def _run(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, '所需命令未安装: %s' % cmd[0]
    except subprocess.TimeoutExpired:
        return False, '命令超时（%d 秒）' % timeout
    out = (p.stdout or '') + (p.stderr or '')
    return p.returncode == 0, out.strip()


def _remote_parts(env):
    t = env.get('BACKUP_TRANSPORT', 'scp')
    remote = env.get('BACKUP_REMOTE', '')
    path = remote.split(':', 1)[1].rstrip('/') if ':' in remote else ''
    host = remote.split('@')[-1].split(':')[0] if remote else ''
    return t, host, path


def list_remote():
    env = cfg.load_env()
    t, host, path = _remote_parts(env)
    if t == 'scp':
        if not host or not path:
            return {'success': False, 'output': '未配置有效的 SCP 目标'}
        cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', host,
               'ls -1 ' + shlex.quote(path or '.')]
    elif t == 'rclone':
        remote = env.get('BACKUP_RCLONE_REMOTE', '')
        if not remote:
            return {'success': False, 'output': '未配置 rclone 远程目标'}
        cmd = ['rclone', 'lsf', '--files-only', remote]
    elif t == 'webdav':
        url = env.get('BACKUP_WEBDAV_URL', '')
        if not url:
            return {'success': False, 'output': '未配置 WebDAV 地址'}
        ok, out = curl_auth.run(['--max-time', '20', '-X', 'PROPFIND', '-H', 'Depth: 1', url],
                                env.get('BACKUP_WEBDAV_USER', ''),
                                env.get('BACKUP_WEBDAV_PASS', ''), timeout=25)
        if not ok:
            return {'success': False, 'output': out or '列出远程备份失败'}
        names = sorted(set(FIND_RE.findall(out)), reverse=True)
        items = [x for x in (_name_info(n) for n in names) if x]
        return {'success': True, 'items': items, 'transport': t,
                'output': '共 %d 个异地备份' % len(items)}
    elif t == 'aliyunpan':
        cmd = ['aliyunpan', 'ls', env.get('BACKUP_ALIYUNPAN_PATH', '/wechat-backup')]
    elif t == 'bypy':
        cmd = ['bypy', 'list', env.get('BACKUP_BAIDU_PATH', '/wechat-backup')]
    else:
        return {'success': False, 'output': '未知的备份方式: %s' % t}
    ok, out = _run(cmd)
    if not ok:
        return {'success': False, 'output': out or '列出远程备份失败'}
    names = sorted(set(FIND_RE.findall(out)), reverse=True)
    items = [x for x in (_name_info(n) for n in names) if x]
    return {'success': True, 'items': items, 'transport': t,
            'output': '共 %d 个异地备份' % len(items)}


AUTO_DIR = '/wechat/backup/auto'
REQUIRED_ENV = {
    'scp': 'BACKUP_REMOTE', 'rclone': 'BACKUP_RCLONE_REMOTE',
    'webdav': 'BACKUP_WEBDAV_URL', 'aliyunpan': 'BACKUP_ALIYUNPAN_PATH',
    'bypy': 'BACKUP_BAIDU_PATH',
}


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
    """创建本地自动备份并立即上传异地；成功以脚本日志中的异地完成标记为准。"""
    env = cfg.load_env()
    transport = env.get('BACKUP_TRANSPORT', 'scp')
    need = REQUIRED_ENV.get(transport)
    if need and not (env.get(need) or '').strip():
        return {'success': False, 'output': '未配置 %s，无法异地备份' % need}
    os.makedirs(AUTO_DIR, exist_ok=True)
    before = set(os.listdir(AUTO_DIR))
    ok, out = _run(['bash', '/wechat/lib/backup.sh'], timeout=600)
    after = set(os.listdir(AUTO_DIR))
    fresh = sorted(after - before, reverse=True)
    name = fresh[0] if fresh else ''
    uploaded = '异地备份完成' in out
    msg = out[-4000:] or '备份脚本无输出'
    if not uploaded:
        msg += '\n\n本地备份已生成，但异地上传未成功；请检查配置、授权后重试。'
    return {'success': bool(ok and uploaded), 'output': msg.strip(),
            'name': name, 'local': local_auto_list().get('items', [])}


def fetch(name):
    info = _name_info(name)
    if not info:
        return {'success': False, 'output': '备份文件名不合法'}
    env = cfg.load_env()
    t, host, path = _remote_parts(env)
    os.makedirs(INBOX_DIR, exist_ok=True)
    dst = os.path.join(INBOX_DIR, name)
    if os.path.exists(dst):
        return {'success': True, 'path': dst, 'output': '已存在本地副本: %s' % dst}
    if t == 'scp':
        if not host or not path:
            return {'success': False, 'output': '未配置有效的 SCP 目标'}
        cmd = ['scp', '-q', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
               '%s:%s/%s' % (host, path, name), dst]
    elif t == 'rclone':
        cmd = ['rclone', 'copyto', env.get('BACKUP_RCLONE_REMOTE', '').rstrip('/') + '/' + name, dst]
    elif t == 'webdav':
        url = env.get('BACKUP_WEBDAV_URL', '').rstrip('/') + '/' + name
        ok, out = curl_auth.run(['-fSL', '--max-time', '180', '-o', dst, url],
                                env.get('BACKUP_WEBDAV_USER', ''),
                                env.get('BACKUP_WEBDAV_PASS', ''), timeout=240)
        if not ok or not os.path.exists(dst):
            return {'success': False, 'output': out or '拉取失败'}
        return {'success': True, 'path': dst, 'output': '已拉取到本地: %s' % dst}
    elif t == 'aliyunpan':
        cmd = ['aliyunpan', 'download',
               env.get('BACKUP_ALIYUNPAN_PATH', '/wechat-backup').rstrip('/') + '/' + name,
               INBOX_DIR]
    elif t == 'bypy':
        cmd = ['bypy', 'downfile',
               env.get('BACKUP_BAIDU_PATH', '/wechat-backup').rstrip('/') + '/' + name, dst]
    else:
        return {'success': False, 'output': '未知的备份方式'}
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
        src_text = '异地网盘'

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
        for m, target in members.values():
            if os.path.exists(target):
                d = os.path.join(snap, re.sub(r'^\./', '', m.name))
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(target, d)
        with tarfile.open(tar_path, 'r:gz') as tf:
            for rel, (m, target) in members.items():
                data = tf.extractfile(m).read()
                os.makedirs(os.path.dirname(target), exist_ok=True)
                tmp = target + '.restore_tmp'
                with open(tmp, 'wb') as f:
                    f.write(data)
                os.replace(tmp, target)
                restored.append(rel)
    except Exception as e:
        return {'success': False,
                'output': '恢复失败（当前文件已快照到 %s）: %s' % (snap, e)}
    return {'success': True,
            'output': '来源：%s\n已恢复 %d 个文件：\n%s\n\n恢复前快照：%s\n建议重启相关服务使配置生效。'
                      % (src_text, len(restored), '\n'.join('· ' + r for r in restored), snap)}


def delete(name):
    """删除备份：优先清理本机副本，再按当前方式删除网盘上的同名文件。"""
    if not _name_info(name):
        return {'success': False, 'output': '备份文件名不合法'}
    env = cfg.load_env()
    t, host, path = _remote_parts(env)
    removed = []

    for directory in ('/wechat/backup/auto', INBOX_DIR):
        fpath = os.path.join(directory, name)
        if os.path.exists(fpath):
            try:
                os.remove(fpath)
                removed.append('本机副本：' + fpath)
            except Exception as e:
                pass

    ok = False
    out = ''
    if t == 'scp' and host and path:
        ok, out = _run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', host,
                        'rm -f ' + shlex.quote(path.rstrip('/') + '/' + name)])
    elif t == 'rclone' and env.get('BACKUP_RCLONE_REMOTE'):
        ok, out = _run(['rclone', 'deletefile',
                        env.get('BACKUP_RCLONE_REMOTE').rstrip('/') + '/' + name])
    elif t == 'webdav' and env.get('BACKUP_WEBDAV_URL'):
        url = env.get('BACKUP_WEBDAV_URL').rstrip('/') + '/' + name
        ok, out = curl_auth.run(['--max-time', '20', '-X', 'DELETE', url],
                                env.get('BACKUP_WEBDAV_USER', ''),
                                env.get('BACKUP_WEBDAV_PASS', ''), timeout=25)
    elif t == 'aliyunpan' and env.get('BACKUP_ALIYUNPAN_PATH'):
        ok, out = _run(['aliyunpan', 'delete',
                        env.get('BACKUP_ALIYUNPAN_PATH').rstrip('/') + '/' + name])
    elif t == 'bypy' and env.get('BACKUP_BAIDU_PATH'):
        ok, out = _run(['bypy', 'delete',
                        env.get('BACKUP_BAIDU_PATH').rstrip('/') + '/' + name])

    if ok:
        removed.append('网盘备份：' + name)
    if not removed:
        return {'success': False, 'output': out or '删除失败（未找到对应备份）'}
    msg = '已删除：\n' + '\n'.join('· ' + x for x in removed)
    if not ok and t != 'scp':
        msg += '\n\n网盘删除未成功：' + (out or '请检查远程配置')
    return {'success': True, 'output': msg}


def delete_many(names):
    done, failed = [], []
    for name in names:
        r = delete(name)
        (done if r.get('success') else failed).append((name, r.get('output', '')))
    msg = ''
    if done:
        msg += '已删除 %d 个备份：\n' % len(done)
        for name, out in done:
            msg += '· %s\n%s\n' % (name, out)
    if failed:
        msg += '\n删除失败 %d 个：\n' % len(failed)
        for name, out in failed:
            msg += '· %s：%s\n' % (name, out)
    return {'success': bool(done), 'output': msg.strip()}
