# -*- coding: utf-8 -*-
"""备份配置：面板读取/保存。已精简为只支持 rclone（统一覆盖 70+ 云盘）。"""
import subprocess

from . import config as cfg

KEYS = [
    'BACKUP_RCLONE_REMOTE',      # rclone remote 名称，如 "aliyun:wechat-backup"
    'BACKUP_ENABLE_RCLONE',      # 启用开关（保留以兼容旧面板逻辑）
    'BACKUP_GPG_PASSPHRASE',     # GPG 加密口令
    'BACKUP_RETENTION_DAYS',    # 自动备份保留天数
    'BACKUP_HOUR',              # 定时备份小时
    'BACKUP_MINUTE',            # 定时备份分钟
]
SECRET_KEYS = {'BACKUP_GPG_PASSPHRASE'}
MASK = '••••••'


def get():
    env = cfg.load_env()
    out = {k: env.get(k, '') for k in KEYS}
    # 附加 rclone 诊断信息
    try:
        from . import netdisk
        ok, msg, remotes = netdisk.rclone_check_cls()
        out['_rclone_ok'] = ok
        out['_rclone_msg'] = msg
        out['_rclone_remotes'] = remotes
    except Exception:
        out['_rclone_ok'] = False
        out['_rclone_msg'] = 'rclone 状态不可检查'
        out['_rclone_remotes'] = []
    for k in SECRET_KEYS:
        if out.get(k):
            out[k] = MASK
    return {'success': True, 'config': out}


def save(data):
    env = cfg.load_env()
    for k in KEYS:
        if k not in data:
            continue
        value = str(data.get(k) or '').strip()
        if k in SECRET_KEYS and (value == MASK or value.startswith('•')):
            continue
        if k == 'BACKUP_RCLONE_REMOTE' and value:
            if ':' not in value:
                return {'success': False, 'msg': 'rclone remote 格式应为 "名称:路径"，如 aliyun:wechat-backup'}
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
    # 同步 cron
    try:
        subprocess.run(['/bin/bash', '/wechat/lib/backup_schedule.sh', 'set',
                        env.get('BACKUP_HOUR', '3'), env.get('BACKUP_MINUTE', '30')],
                       capture_output=True, text=True, timeout=10)
    except (subprocess.SubprocessError, OSError):
        pass
    return {'success': True, 'msg': '备份配置已保存（密钥文件权限 600）'}
