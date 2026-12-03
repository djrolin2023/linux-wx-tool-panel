# -*- coding: utf-8 -*-
"""curl 认证辅助：通过 stdin --config 传凭据，避免密码出现在命令行。"""
import subprocess


def _escape(value):
    return str(value or '').replace('\\', '\\\\').replace('"', '\\"')


def run(args, user='', password='', timeout=30):
    """执行带 HTTP Basic 认证的 curl，返回 (success, output)。"""
    config = 'user = "%s:%s"\n' % (_escape(user), _escape(password))
    cmd = ['curl', '-sS', '--config', '-'] + list(args)
    try:
        p = subprocess.run(cmd, input=config, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, '命令未安装: curl'
    except subprocess.TimeoutExpired:
        return False, '命令超时（%d 秒）' % timeout
    return p.returncode == 0, ((p.stdout or '') + (p.stderr or '')).strip()
