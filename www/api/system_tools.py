# -*- coding: utf-8 -*-
"""系统工具白名单执行器：DNS / 缓存清理 / 磁盘扩容。
所有参数以 argv 列表传递，禁止 shell 解析；仅放行白名单模式与安全字符。
"""
import re
import shlex
import subprocess
import threading

from . import task_progress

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


# ── 异步清理（带进度）──────────────────────────────────────────
# 缓存/日志清理原来是一次性同步执行，期间前端无任何反馈。
# 这里改为后台线程逐项执行、每项完成后写进度，前端轮询 task_progress。

_CLEAN_NAMES = {
    'apt': 'APT 安装包缓存', 'autoremove': 'APT 无用依赖',
    'journal': 'systemd 日志', 'logs': '项目旧日志',
    'tmp': '/tmp 旧文件', 'pip': 'pip 下载缓存', 'npm': 'npm 缓存',
}


def clean_async(task_id, items):
    """后台逐项清理；items 为已校验的类别列表。"""
    items = [i for i in items if i in _CLEAN_NAMES]
    if not items:
        task_progress.finish(task_id, False, {'error': '未指定有效清理类别'})
        return
    task_progress.start(task_id, '缓存与日志清理', len(items),
                        stage='准备清理...', detail='共 %d 项' % len(items))
    outputs = []
    ok = True
    for idx, item in enumerate(items, 1):
        name = _CLEAN_NAMES.get(item, item)
        task_progress.update(task_id, idx - 1, '正在清理：%s' % name,
                             '第 %d / %d 项' % (idx, len(items)))
        try:
            res = run('cleanup', 'clean', item)
            if not res.get('success'):
                ok = False
            outputs.append('%s：%s' % (name, '完成' if res.get('success') else (res.get('output') or '失败')[:200]))
        except Exception as exc:
            ok = False
            outputs.append('%s：异常 %s' % (name, str(exc)[:120]))
        task_progress.update(task_id, idx, '已清理：%s' % name,
                             '第 %d / %d 项' % (idx, len(items)))
    task_progress.finish(task_id, ok, {'output': '\n'.join(outputs),
                                       'items': items}, stage='清理完成' if ok else '部分清理失败')


def start_clean_async(items):
    """校验类别并启动后台清理线程，返回任务 ID。"""
    import uuid
    items = [str(i).strip() for i in (items or []) if str(i).strip()]
    items = [i for i in items if i in _CLEAN_NAMES]
    if not items:
        return {'success': False, 'error': '未指定有效清理类别'}
    task_id = 'clean_%s' % uuid.uuid4().hex[:12]
    t = threading.Thread(target=clean_async, args=(task_id, items), daemon=True)
    t.start()
    return {'success': True, 'task': task_id, 'total': len(items)}
