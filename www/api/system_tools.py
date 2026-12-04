# -*- coding: utf-8 -*-
"""系统工具白名单执行器：DNS / 缓存清理 / 磁盘扩容。
所有参数以 argv 列表传递，禁止 shell 解析；仅放行白名单模式与安全字符。
"""
import re
import shlex
import subprocess

SCRIPTS = {
    'dns': '/wechat/lib/tool_dns.sh',
    'cleanup': '/wechat/lib/tool_cleanup.sh',
    'disk': '/wechat/lib/tool_disk_expand.sh',
    'schedule': '/wechat/lib/backup_schedule.sh',
    'installer': '/wechat/lib/tool_install_cloud.sh',
}
MODES = {
    'dns': {'show', 'set', 'reset', 'test'},
    'cleanup': {'scan', 'clean'},
    'disk': {'scan', 'init', 'plan', 'apply'},
    'schedule': {'show', 'set', 'enable', 'disable'},
    'installer': {'status', 'aliyunpan', 'bypy', 'uninstall_aliyunpan', 'uninstall_bypy'},
}
_SAFE_ARG = re.compile(r'^[A-Za-z0-9_./:,@-]+$')


def run(tool, mode='', args=''):
    tool = (tool or '').strip()
    mode = (mode or '').strip()
    if tool not in SCRIPTS:
        return {'success': False, 'output': '未知系统工具: %s' % tool}
    if mode not in MODES[tool]:
        return {'success': False, 'output': '不允许的操作模式: %s' % mode}
    try:
        argv = shlex.split(args or '')
    except ValueError as exc:
        return {'success': False, 'output': '参数解析失败: %s' % exc}
    for item in argv:
        if not _SAFE_ARG.match(item):
            return {'success': False, 'output': '参数含非法字符: %s' % item}
    if len(argv) > 6:
        return {'success': False, 'output': '参数过多'}
    cmd = ['/bin/bash', SCRIPTS[tool], mode] + argv
    timeout = 600 if tool == 'installer' else 300
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'success': False, 'output': '执行超时（%d 秒）' % timeout}
    except OSError as exc:
        return {'success': False, 'output': '执行失败: %s' % exc}
    output = proc.stdout or ''
    if proc.stderr and proc.stderr.strip() not in output:
        output += '\n' + proc.stderr
    return {'success': proc.returncode == 0, 'output': output.strip()[:20000]}
