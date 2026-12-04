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
