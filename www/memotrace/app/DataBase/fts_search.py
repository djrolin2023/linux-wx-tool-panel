#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立 FTS5 全文搜索索引。

不改动微信原始数据库：索引写在 MemoTrace 自己的 data/search_index.db。
中文用 jieba 分词后存入 FTS5(unicode61)，短词也能命中。
"""
import os
import re
import threading
import time

from app.web_ui.config import DATA_DIR
from app.DataBase.msg import lock as _msg_lock

INDEX_DB = os.path.join(DATA_DIR, 'search_index.db')
_LOCK = threading.RLock()
_CONN = None
_LAST_SYNC = 0
_SYNCING = False

_TOKEN_RE = re.compile(r'^[\w\u4e00-\u9fff]+$', re.UNICODE)


def _conn():
    global _CONN
    if _CONN is None:
        os.makedirs(os.path.dirname(INDEX_DB), exist_ok=True)
        _CONN = sqlite3_connect(INDEX_DB)
        _CONN.execute('PRAGMA journal_mode=WAL')
        _CONN.execute('''
            CREATE VIRTUAL TABLE IF NOT EXISTS msgs USING fts5(
                content, raw UNINDEXED, wxid UNINDEXED, localid UNINDEXED,
                createtime UNINDEXED, msgkey UNINDEXED,
                tokenize = 'unicode61'
            )
        ''')
        _CONN.execute('CREATE TABLE IF NOT EXISTS seen (msgkey TEXT PRIMARY KEY)')
        _CONN.execute('CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)')
        _CONN.commit()
    return _CONN


def sqlite3_connect(path):
    import sqlite3
    return sqlite3.connect(path, check_same_thread=False)


def _tokenize(text):
    try:
        import jieba
        words = jieba.cut(str(text or ''))
    except Exception:
        words = re.findall(r'[\u4e00-\u9fff]+|\w+', str(text or ''))
    return ' '.join(w for w in words if w and _TOKEN_RE.match(w))


def _meta_get(key, default=None):
    row = _conn().execute('SELECT v FROM meta WHERE k=?', (key,)).fetchone()
    return row[0] if row else default


def _meta_set(key, value):
    _conn().execute('INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)', (key, str(value)))


def _msg_key(row):
    local_id, wxid, create_time, msg_svr = row[0], row[1], row[2], row[3]
    if msg_svr:
        return 's:' + str(msg_svr)
    return f'l:{local_id}:{wxid}:{create_time}'


def sync(msg_db, force=False, batch_size=2000):
    """从 msg_db 增量同步 Type=1 文本消息到索引。返回统计字典。"""
    global _SYNCING, _LAST_SYNC
    if not getattr(msg_db, 'open_flag', False):
        return {'ok': False, 'error': '数据库未连接'}
    with _LOCK:
        if _SYNCING:
            return {'ok': False, 'error': '索引正在同步中'}
        _SYNCING = True
    started = time.time()
    added = 0
    try:
        conn = _conn()
        if force:
            conn.execute('DELETE FROM msgs')
            conn.execute('DELETE FROM seen')
            conn.commit()
        last_ct = 0 if force else int(_meta_get('last_createtime', '0') or 0)
        with _msg_lock:
            msg_db.cursor.execute('''
                SELECT localId, StrTalker, CreateTime, MsgSvrID, StrContent
                FROM MSG
                WHERE Type=1 AND CreateTime>?
                ORDER BY CreateTime, localId
            ''', (last_ct,))
            rows = msg_db.cursor.fetchall()

        for i in range(0, len(rows), batch_size):
            chunk = rows[i:i + batch_size]
            # 每批提交进度，避免中途中断后从头重来
            batch_max_ct = max(int(r[2] or 0) for r in chunk)
            payload = []
            for r in chunk:
                content = r[4]
                if isinstance(content, bytes):
                    content = content.decode('utf-8', 'replace')
                key = _msg_key((r[0], r[1], r[2], r[3]))
                payload.append((_tokenize(content), content[:2000], r[1] or '',
                                str(r[0]), str(r[2]), key))
            with _LOCK:
                # 用有主键索引的 seen 表批量去重（FTS5 表的 msgkey 无索引，逐条查会退化为全表扫描）
                keys = [p[5] for p in payload]
                existing = set()
                for j in range(0, len(keys), 400):
                    chunk_keys = keys[j:j + 400]
                    ph = ','.join('?' * len(chunk_keys))
                    existing.update(r[0] for r in conn.execute(
                        f'SELECT msgkey FROM seen WHERE msgkey IN ({ph})', chunk_keys))
                to_insert = [p for p in payload if p[5] not in existing]
                if to_insert:
                    conn.executemany('INSERT OR IGNORE INTO seen(msgkey) VALUES(?)',
                                     [(p[5],) for p in to_insert])
                    conn.executemany('''
                        INSERT INTO msgs(content, raw, wxid, localid, createtime, msgkey)
                        VALUES(?,?,?,?,?,?)
                    ''', to_insert)
                # 即使全部去重也推进游标，避免中断后从头再来
                _meta_set('last_createtime', batch_max_ct)
                _meta_set('last_sync', int(time.time()))
                conn.commit()
                added += len(to_insert)

        if rows:
            max_ct = max(int(r[2] or 0) for r in rows)
            with _LOCK:
                _meta_set('last_createtime', max_ct)
                _meta_set('last_sync', int(time.time()))
                conn.commit()
        _LAST_SYNC = time.time()
        return {'ok': True, 'scanned': len(rows), 'added': added,
                'elapsed': round(time.time() - started, 2),
                'total': conn.execute('SELECT count(*) FROM msgs').fetchone()[0]}
    except Exception as e:
        return {'ok': False, 'error': str(e)}
    finally:
        with _LOCK:
            _SYNCING = False


def search(keyword, wxid='', limit=50, offset=0, start_ts=None, end_ts=None):
    """返回命中消息的 (localid, wxid, createtime)。"""
    if not keyword:
        return [], 0
    conn = _conn()
    query = _tokenize(keyword)
    if not query:
        return [], 0
    # 全部词 AND，保证命中完整关键词；用引号避免 FTS 语法注入
    match = ' AND '.join('"{}"'.format(w.replace('"', '')) for w in query.split())
    where = ['msgs MATCH ?']
    params = [match]
    if wxid:
        where.append('wxid=?')
        params.append(wxid)
    if start_ts:
        where.append('CAST(createtime AS INTEGER)>=?')
        params.append(int(start_ts))
    if end_ts:
        where.append('CAST(createtime AS INTEGER)<=?')
        params.append(int(end_ts))
    sql = 'SELECT localid, wxid, createtime, raw FROM msgs WHERE ' + ' AND '.join(where) + \
          ' ORDER BY CAST(createtime AS INTEGER) DESC LIMIT ? OFFSET ?'
    params.extend([limit, offset])
    try:
        rows = conn.execute(sql, params).fetchall()
        count_sql = 'SELECT count(*) FROM msgs WHERE ' + ' AND '.join(where)
        total = conn.execute(count_sql, params[:-2]).fetchone()[0]
        return rows, total
    except Exception:
        return [], 0


def stats():
    try:
        conn = _conn()
        return {
            'total': conn.execute('SELECT count(*) FROM msgs').fetchone()[0],
            'last_sync': _meta_get('last_sync', '0'),
            'last_createtime': _meta_get('last_createtime', '0'),
            'index_db': INDEX_DB,
        }
    except Exception as e:
        return {'error': str(e)}
