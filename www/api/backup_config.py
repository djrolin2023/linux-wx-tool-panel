# -*- coding: utf-8 -*-
"""异地备份配置：面板读取/保存/连通性测试。密钥类字段读回时打码。"""
import subprocess

from . import config as cfg
from . import curl_auth

KEYS = [
    'BACKUP_TRANSPORT', 'BACKUP_REMOTE', 'BACKUP_RCLONE_REMOTE',
    'BACKUP_WEBDAV_URL', 'BACKUP_WEBDAV_USER', 'BACKUP_WEBDAV_PASS',
    'BACKUP_GPG_PASSPHRASE', 'BACKUP_ALIYUNPAN_PATH', 'BACKUP_BAIDU_PATH',
    'BACKUP_RETENTION_DAYS', 'BACKUP_HOUR', 'BACKUP_MINUTE',
    'BACKUP_ENABLE_SCP', 'BACKUP_ENABLE_RCLONE', 'BACKUP_ENABLE_WEBDAV',
    'BACKUP_ENABLE_ALIYUNPAN', 'BACKUP_ENABLE_BAIDU',
]
SECRET_KEYS = {'BACKUP_WEBDAV_PASS', 'BACKUP_GPG_PASSPHRASE'}
TRANSPORTS = ('scp', 'rclone', 'webdav', 'aliyunpan', 'bypy')
MASK = '••••••'


def get():
    env = cfg.load_env()
    out = {k: env.get(k, '') for k in KEYS}
    for k in SECRET_KEYS:
        if out[k]:
            out[k] = MASK
    return {'success': True, 'config': out}


def save(data):
    env = cfg.load_env()
    for k in KEYS:
        if k not in data:
            continue
        value = str(data.get(k) or '').strip()
        if k in SECRET_KEYS and (value == MASK or value.startswith('•')):
            continue  # 打码值代表"保持原样"
        if k == 'BACKUP_TRANSPORT' and value and value not in TRANSPORTS:
            return {'success': False, 'msg': '传输方式不合法'}
        # 网盘路径格式校验（域名/IP 不是路径）
        if k == 'BACKUP_ALIYUNPAN_PATH' and value:
            if not value.startswith('/') or '.' in value and not value.startswith('/'):
                # 阿里云盘路径必须以 / 开头，不能是域名
                return {'success': False, 'msg': '阿里云盘路径必须以 / 开头（如 /wechat-backup），不能填域名'}
        if k == 'BACKUP_BAIDU_PATH' and value:
            if not value.startswith('/'):
                return {'success': False, 'msg': '百度网盘路径必须以 / 开头'}
        if k == 'BACKUP_WEBDAV_URL' and value:
            if not value.startswith(('http://', 'https://')):
                return {'success': False, 'msg': 'WebDAV 地址必须以 http:// 或 https:// 开头'}
        if k in ('BACKUP_HOUR', 'BACKUP_MINUTE') and value:
            try:
                n = int(value)
            except ValueError:
                return {'success': False, 'msg': '备份时间必须是数字'}
            if k == 'BACKUP_HOUR' and not 0 <= n <= 23:
                return {'success': False, 'msg': '小时必须是 0-23'}
            if k == 'BACKUP_MINUTE' and not 0 <= n <= 59:
                return {'success': False, 'msg': '分钟必须是 0-59'}
            value = str(n)
        env[k] = value
    cfg.save_env_batch(env)
    # 同步 cron（时间可能被改）
    try:
        subprocess.run(['/bin/bash', '/wechat/lib/backup_schedule.sh', 'set',
                        env.get('BACKUP_HOUR', '3'), env.get('BACKUP_MINUTE', '30')],
                       capture_output=True, text=True, timeout=10)
    except (subprocess.SubprocessError, OSError):
        pass
    return {'success': True, 'msg': '备份配置已保存（密钥文件权限 600）'}


def test(transport=None):
    env = cfg.load_env()
    t = (transport or env.get('BACKUP_TRANSPORT', 'scp')).strip()
    if t == 'rclone':
        remote = env.get('BACKUP_RCLONE_REMOTE', '')
        if not remote:
            return {'success': False, 'output': '未配置 rclone 远程目标'}
        cmd = ['rclone', 'lsd', remote]
    elif t == 'webdav':
        url = env.get('BACKUP_WEBDAV_URL', '')
        if not url:
            return {'success': False, 'output': '未配置 WebDAV 地址'}
        ok, out = curl_auth.run(['-I', '--max-time', '15', url],
                                env.get('BACKUP_WEBDAV_USER', ''),
                                env.get('BACKUP_WEBDAV_PASS', ''), timeout=20)
        return {'success': ok, 'output': out[:2000] or '连接成功'}
    elif t == 'scp':
        remote = env.get('BACKUP_REMOTE', '')
        if not remote:
            return {'success': False, 'output': '未配置 scp 目标'}
        host = remote.split('@')[-1].split(':')[0]
        cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', host, 'true']
    elif t == 'aliyunpan':
        cmd = ['aliyunpan', 'who']
    elif t == 'bypy':
        cmd = ['bypy', 'info']
    else:
        return {'success': False, 'output': '未配置有效的传输方式'}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return {'success': False, 'output': '所需命令行工具未安装（rclone/aliyunpan/bypy/ssh）'}
    except subprocess.TimeoutExpired:
        return {'success': False, 'output': '连接超时（30 秒）'}
    out = (p.stdout or '') + (p.stderr or '')
    return {'success': p.returncode == 0, 'output': out.strip()[:2000] or '连接成功'}
