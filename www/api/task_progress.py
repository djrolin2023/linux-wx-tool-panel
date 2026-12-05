# -*- coding: utf-8 -*-
"""跨进程任务进度：面板(8090) 与 MemoTrace(8091) 共用。

进度文件落在 /tmp/wechat_task_<id>.json，两个进程以同一用户(nobody)运行，
可直接读写。前端轮询 GET /api/task_progress?id=xxx（面板）或
/memotrace/api/task_progress?id=xxx（MemoTrace）拿到当前进度。

状态字段：
    task      任务 id
    title     显示标题
    total     总步骤数
    current   当前步骤（0..total）
    percent   0..100
    stage     当前阶段文字，如「正在清理 APT 安装包缓存」
    detail    补充说明
    done      是否结束
    success   结束时成功与否
    result    结束时的结果对象
"""
import json
import os
import re
import time

_DIR = '/tmp'
_PREFIX = 'wechat_task_'
_TTL = 3600  # 1 小时后视为过期
_SAFE_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')


def _path(task_id):
    if not _SAFE_ID.match(task_id or ''):
        return None
    return os.path.join(_DIR, '%s%s.json' % (_PREFIX, task_id))


def start(task_id, title, total=1, stage='准备中...', detail=''):
    p = _path(task_id)
    if not p:
        return False
    data = {
        'task': task_id, 'title': title, 'total': max(1, int(total)),
        'current': 0, 'percent': 0, 'stage': stage, 'detail': detail,
        'done': False, 'success': False, 'result': None,
        'started': time.time(), 'updated': time.time(),
    }
    try:
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        return True
    except OSError:
        return False


def update(task_id, current, stage, detail=''):
    p = _path(task_id)
    if not p:
        return False
    try:
        with open(p, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    total = max(1, int(data.get('total') or 1))
    cur = max(0, min(int(current), total))
    data.update({
        'current': cur,
        'percent': int(cur * 100 / total),
        'stage': stage, 'detail': detail, 'updated': time.time(),
    })
    try:
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        return True
    except OSError:
        return False


def finish(task_id, success, result=None, stage=None):
    p = _path(task_id)
    if not p:
        return False
    try:
        with open(p, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    data.update({
        'current': data.get('total', 1),
        'percent': 100,
        'stage': stage or ('已完成' if success else '执行失败'),
        'done': True, 'success': bool(success), 'result': result,
        'updated': time.time(),
    })
    try:
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        return True
    except OSError:
        return False


def get(task_id):
    p = _path(task_id)
    if not p:
        return {'error': '无效的任务 ID'}
    try:
        with open(p, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {'error': '任务不存在或已过期', 'done': True}
    if time.time() - float(data.get('updated') or 0) > _TTL:
        return {'error': '任务已过期', 'done': True}
    return data
