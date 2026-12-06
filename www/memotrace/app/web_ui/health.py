#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MemoTrace 数据健康自检：接口 + 页面。"""
import os
import shutil
import time
import traceback

from flask import Blueprint, jsonify, render_template

import app.web_ui.gv as gv
from app.web_ui.config import DATA_DIR, MEMOTRACE_DIR
from app.DataBase import msg_db, micro_msg_db, hard_link_db, media_msg_db
from app.util import image_decrypt

health_bp = Blueprint('health', __name__)


def _dir_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except Exception:
                pass
    return total


def _fmt_size(n):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024:
            return f'{n:.1f} {unit}'
        n /= 1024
    return f'{n:.1f} TB'


def collect():
    checks = []

    def add(name, ok, detail, level='error'):
        checks.append({'name': name, 'ok': bool(ok), 'detail': detail,
                       'level': 'ok' if ok else level})

    # 数据库连通性
    for label, db in [('消息数据库', msg_db), ('联系人数据库', micro_msg_db),
                      ('媒体索引数据库', hard_link_db), ('语音数据库', media_msg_db)]:
        ok = getattr(db, 'open_flag', False)
        add(label, ok, '已连接' if ok else '未连接（检查解密密钥/微信登录）')

    # 密钥状态
    aes_ok = image_decrypt._KEY_CACHE.get('aes_key') is not None
    xor_ok = image_decrypt.get_xor_key() is not None
    add('图片 AES 密钥', aes_ok,
        '已就绪' if aes_ok else '缺失（需在微信中查看图片后由守护进程抓取）', 'warning')
    add('图片 XOR 密钥', xor_ok, '已就绪' if xor_ok else '缺失', 'warning')
    db_key = bool(getattr(gv, 'DB_KEY', None))
    add('数据库密钥', db_key, '已配置' if db_key else '未配置', 'warning')

    # 媒体缺失率（抽查导出目录中的图片）
    export_root = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录')
    img_total = img_missing = 0
    if os.path.isdir(export_root):
        for root, dirs, files in os.walk(export_root):
            if os.path.basename(root) == 'image':
                img_total += len(files)
                for f in files:
                    try:
                        if os.path.getsize(os.path.join(root, f)) < 100:
                            img_missing += 1
                    except Exception:
                        img_missing += 1
                dirs[:] = []
    ratio = (img_missing * 100 / img_total) if img_total else 0
    add('聊天图片完整性', ratio < 10,
        f'共 {img_total} 张，疑似损坏/占位 {img_missing} 张（{ratio:.1f}%）', 'warning')

    # 磁盘
    try:
        usage = shutil.disk_usage(DATA_DIR)
        pct = usage.used * 100 / usage.total
        add('磁盘空间', pct < 90,
            f'已用 {_fmt_size(usage.used)} / {_fmt_size(usage.total)} ({pct:.1f}%)', 'warning')
    except Exception as e:
        add('磁盘空间', False, str(e))

    # 索引 / 缓存
    try:
        from app.DataBase import fts_search
        st = fts_search.stats()
        total = st.get('total', 0)
        last = st.get('last_sync', '0')
        add('全文搜索索引', total > 0,
            f'{total} 条消息，最后同步 {time.strftime("%Y-%m-%d %H:%M", time.localtime(int(last))) if last and last != "0" else "从未"}',
            'warning')
    except Exception as e:
        add('全文搜索索引', False, str(e))

    for name, path in [('导出数据', export_root), ('媒体缓存', os.path.join(DATA_DIR, 'media_cache'))]:
        size = _dir_size(path) if os.path.isdir(path) else 0
        checks.append({'name': name + '占用', 'ok': True, 'level': 'info',
                       'detail': _fmt_size(size)})

    return {'checks': checks, 'ok': sum(1 for c in checks if c['ok']),
            'total': len(checks), 'checked_at': time.strftime('%Y-%m-%d %H:%M:%S')}


@health_bp.route('/api/health')
def api_health():
    try:
        return jsonify(collect())
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@health_bp.route('/health')
def health_page():
    return render_template('health.html')
