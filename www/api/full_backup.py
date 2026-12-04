# -*- coding: utf-8 -*-
"""整机分层异地备份：后台启动与状态查询。

密码仅通过子进程环境变量传递，不写入命令行、不落盘；
本地包上传成功后按保留天数清理，不立即删除。
"""
import json
import os
import re
import subprocess

STATUS = '/wechat/backup/full_backup_status.json'
SCRIPT = '/wechat/lib/full_backup.sh'

# 与 full_backup.sh 中 pack_a/pack_b 的打包范围保持一致
A_PATHS = [
    '/wechat/config/env.sh', '/wechat/www/config',
    '/wechat/program/openclaw/openclaw.json',
    '/wechat/program/openclaw/auth-profiles.json',
    '/wechat/program/openclaw/exec-approvals.json',
    '/wechat/program/openclaw/state/openclaw.sqlite',
    '/wechat/www/memotrace/db_key.txt',
    '/wechat/www/memotrace/all_keys.json',
    '/wechat/image_aes_key.txt', '/etc/caddy/Caddyfile',
]
B_PATHS = ['/wechat/files']


def _human(n):
    for unit in ('B', 'K', 'M', 'G', 'T'):
        if n < 1024:
            return '%.1f%s' % (n, unit) if unit != 'B' else '%dB' % n
        n /= 1024.0
    return '%.1fP' % n


def sizes():
    """按当前磁盘实际内容计算 A/B 层源数据体积，不写死数字。"""
    def total(paths):
        n = 0
        for p in paths:
            if os.path.isfile(p):
                n += os.path.getsize(p)
            elif os.path.isdir(p):
                try:
                    out = subprocess.check_output(
                        ['du', '-sb', p], stderr=subprocess.DEVNULL, text=True)
                    n += int(out.split()[0])
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
        return n

    a, b = total(A_PATHS), total(B_PATHS)
    return {'success': True,
            'A': a, 'B': b,
            'A_text': _human(a), 'B_text': _human(b)}


def status():
    if not os.path.exists(STATUS):
        return {'success': True, 'running': False, 'phase': 'idle', 'result': ''}
    try:
        with open(STATUS) as f:
            d = json.load(f)
        d['success'] = True
        return d
    except Exception as e:
        return {'success': False, 'output': '读取状态失败: %s' % e}


def start(layers='', password='', retention=''):
    layers = ''.join(sorted(set(re.sub(r'[^AB]', '', (layers or '').upper()))))
    if not layers:
        return {'success': False, 'output': '请至少选择一层（A 配置密钥 / B 微信数据）'}
    try:
        days = int(retention) if str(retention).strip() else 30
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(3650, days))

    env = os.environ.copy()
    if password:
        env['FULL_BACKUP_PASS'] = password

    try:
        if os.path.exists(STATUS):
            os.remove(STATUS)
    except OSError:
        pass

    try:
        subprocess.Popen(
            ['bash', SCRIPT, layers, str(days)],
            env=env, cwd='/wechat',
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception as e:
        return {'success': False, 'output': '启动备份失败: %s' % e}

    return {'success': True, 'layers': layers,
            'output': '已启动 %s 层整机备份，备份期间请勿关闭面板；可在下方查看进度。' % layers}
