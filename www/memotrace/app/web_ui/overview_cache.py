# -*- coding: utf-8 -*-
"""
总览页统计/词云持久化缓存 (MemoTrace 留痕 Web 服务)

设计意图：
  - 解密时本来就要跑重活（CPU 高），趁这个时机把 my_message_counter
    (with_wordcloud=True) 的完整结果算好并存盘，一次计算供首页和词云共用。
  - 未解密（数据没变）时，首页与词云 API 直接读盘，零重算、秒开。
  - 缓存指纹 = 当前账号 wxid + 消息库 mtime + 完整时间范围；任一变化即失效。
  - 后台线程构建，不阻塞解密响应；构建期间读请求走旧的现场计算兜底。

缓存文件：data/overview_cache.json
"""
import os
import json
import time
import threading

import app.web_ui.gv as gv
from app.web_ui.config import DATA_DIR
from app.DataBase import msg_db

CACHE_FILE = os.path.join(DATA_DIR, 'overview_cache.json')
STATUS_FILE = os.path.join(DATA_DIR, 'overview_cache_status.json')

# 默认全量时间范围（首页不带 start/end 参数时）
FULL_RANGE = ('2000-01-01 00:00:00', '2099-12-31 23:59:59')

_build_lock = threading.Lock()
_building = False


def _fingerprint(time_range=FULL_RANGE):
    """缓存指纹：账号 + 解密库版本 + 时间范围。"""
    wxid = gv.WX_INFO.get('wxid', '') or ''
    db_path = gv.DB_PATHS.get('msg') or ''
    try:
        mtime = int(os.path.getmtime(db_path)) if db_path and os.path.isfile(db_path) else 0
    except Exception:
        mtime = 0
    tr = list(time_range) if time_range else []
    return {'wxid': wxid, 'db_mtime': mtime, 'time_range': tr}


def _set_status(state, **kw):
    try:
        d = {'state': state, 'updated': time.strftime('%Y-%m-%d %H:%M:%S')}
        d.update(kw)
        with open(STATUS_FILE, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def get_status():
    try:
        with open(STATUS_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {'state': 'none'}


def load(time_range=FULL_RANGE):
    """命中返回缓存数据 dict，否则 None。"""
    try:
        with open(CACHE_FILE, encoding='utf-8') as f:
            d = json.load(f)
        if d.get('fingerprint') != _fingerprint(time_range):
            return None
        return d.get('data')
    except Exception:
        return None


def save(data, time_range=FULL_RANGE):
    """写盘（原子替换）。"""
    try:
        payload = {
            'fingerprint': _fingerprint(time_range),
            'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'data': data,
        }
        tmp = CACHE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, CACHE_FILE)
        return True
    except Exception:
        return False


def invalidate():
    """解密/切号后使缓存失效。"""
    global _building
    for p in (CACHE_FILE, CACHE_FILE + '.tmp'):
        try:
            os.remove(p)
        except Exception:
            pass
    _set_status('invalidated')


def _build(time_range):
    global _building
    try:
        from app.analysis import analysis
        _set_status('building')
        data = analysis.my_message_counter(time_range=time_range, with_wordcloud=True)
        # word_sender_hints 可能很大（数万词），只保留词云 top100 用到的词，
        # 避免缓存文件过大；按词名精确取，不能简单截前 2000 个（顺序是切词顺序非频率）。
        hints = data.get('word_sender_hints') or {}
        top_words = []
        wc = data.get('chart_data_wordcloud')
        if wc:
            try:
                opt = json.loads(wc) if isinstance(wc, str) else wc
                top_words = [p['name'] if isinstance(p, dict) else p[0]
                             for p in opt['series'][0]['data']]
            except Exception:
                pass
        if top_words:
            data['word_sender_hints'] = {w: hints[w] for w in top_words if w in hints}
        elif len(hints) > 2000:
            data['word_sender_hints'] = dict(list(hints.items())[:2000])
        ok = save(data, time_range)
        _set_status('ready' if ok else 'save_failed',
                    generated_at=time.strftime('%Y-%m-%d %H:%M:%S'))
        return ok
    except Exception as e:
        _set_status('failed', error=str(e)[:200])
        return False
    finally:
        _building = False


def build_async(time_range=FULL_RANGE):
    """后台构建缓存；已在构建中返回 False。"""
    global _building
    with _build_lock:
        if _building:
            return False
        _building = True
    t = threading.Thread(target=_build, args=(time_range,), daemon=True)
    t.start()
    return True


def build_sync(time_range=FULL_RANGE):
    """同步构建（供首次手动触发用）。"""
    with _build_lock:
        if _building:
            return False
        _building = True
    return _build(time_range)
