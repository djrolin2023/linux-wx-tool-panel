#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""异步批量导出任务管理（内存态，服务重启后任务清空但文件保留）。"""
import os
import threading
import time
import uuid
import traceback

from flask import Blueprint, jsonify, request, send_file

from app.web_ui.config import EXPORT_DIR
from app.web_ui.routes_export import build_batch_zip

export_tasks_bp = Blueprint('export_tasks', __name__)
_TASKS = {}
_LOCK = threading.RLock()


def _set(task_id, **kwargs):
    with _LOCK:
        _TASKS[task_id].update(kwargs)
        _TASKS[task_id]['updated_at'] = time.time()


def _worker(task_id, wxids, fmt, enabled, time_range):
    try:
        _set(task_id, status='running', label='开始导出', percent=0)
        os.makedirs(EXPORT_DIR, exist_ok=True)
        out = os.path.join(EXPORT_DIR, f'batch_{task_id}.zip')

        def progress(current, total, label):
            pct = int(current * 100 / total) if total else 0
            _set(task_id, percent=pct, label=label, current=current, total=total)

        path, results = build_batch_zip(wxids, fmt, enabled,
                                        time_range=time_range,
                                        progress=progress, out_path=out)
        ok = sum(1 for r in results if r['status'] == 'ok')
        fail = len(results) - ok
        _set(task_id, status='done', percent=100, label='导出完成',
             file=path, ok=ok, fail=fail, total=len(results),
             results=results, finished_at=time.time())
    except Exception as e:
        traceback.print_exc()
        _set(task_id, status='failed', error=str(e), label='导出失败',
             finished_at=time.time())


def _cleanup():
    """清理 24 小时前的任务与文件。"""
    cutoff = time.time() - 86400
    with _LOCK:
        for tid in [k for k, v in _TASKS.items() if v.get('created_at', 0) < cutoff]:
            task = _TASKS.pop(tid, {})
            path = task.get('file')
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass


@export_tasks_bp.route('/api/export/tasks', methods=['POST'])
def create_task():
    data = request.json or {}
    wxids = data.get('wxids', [])
    fmt = data.get('format', 'csv')
    enabled = data.get('types', ['text','image','voice','video','emoji','system','refer_msg',
                                 'file','music','share_card','transfer','call'])
    start = (data.get('start') or '').strip()
    end = (data.get('end') or '').strip()
    time_range = (start, end) if (start or end) else None
    if not isinstance(wxids, list):
        return jsonify({'error': 'wxids 必须是数组'}), 400

    _cleanup()
    task_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _TASKS[task_id] = {
            'id': task_id, 'status': 'pending', 'percent': 0, 'label': '排队中',
            'wxids': wxids, 'format': fmt, 'created_at': time.time(),
            'updated_at': time.time(), 'current': 0, 'total': len(wxids),
        }
    t = threading.Thread(target=_worker, args=(task_id, wxids, fmt, enabled, time_range),
                         daemon=True, name=f'export-{task_id}')
    t.start()
    return jsonify({'task_id': task_id, 'status': 'pending'})


@export_tasks_bp.route('/api/export/tasks')
def list_tasks():
    _cleanup()
    with _LOCK:
        tasks = []
        for t in sorted(_TASKS.values(), key=lambda x: x.get('created_at', 0), reverse=True):
            tasks.append({k: v for k, v in t.items() if k != 'results'})
        return jsonify({'tasks': tasks, 'total': len(tasks)})


@export_tasks_bp.route('/api/export/tasks/<task_id>')
def get_task(task_id):
    with _LOCK:
        task = _TASKS.get(task_id)
        if not task:
            return jsonify({'error': '任务不存在'}), 404
        return jsonify(dict(task))


@export_tasks_bp.route('/api/export/tasks/<task_id>/download')
def download_task(task_id):
    with _LOCK:
        task = _TASKS.get(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404
    if task.get('status') != 'done' or not os.path.exists(task.get('file', '')):
        return jsonify({'error': '导出尚未完成'}), 409
    return send_file(task['file'], as_attachment=True,
                     download_name=f"聊天记录批量导出_{task.get('format', 'csv')}.zip",
                     mimetype='application/zip')
