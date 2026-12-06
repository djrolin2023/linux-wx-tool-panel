# -*- coding: utf-8 -*-
"""轻量防撤回快照：记录增量接口见过的原文，出现撤回提示时保留原文。"""
import json
import os
import threading

from app.web_ui.config import DATA_DIR

SNAPSHOT_PATH = os.path.join(DATA_DIR, 'revoke_snapshot.json')
_LOCK = threading.Lock()
_RECALL_WORDS = ('撤回', 'recalled', 'revokemsg')


def _coerce(value):
    if isinstance(value, bytes):
        try:
            return value.decode('utf-8')
        except UnicodeDecodeError:
            return value.decode('utf-8', errors='replace')
    return '' if value is None else str(value)


def _is_recall(text):
    low = text.lower()
    return any(word in low for word in _RECALL_WORDS)


def _load():
    try:
        with open(SNAPSHOT_PATH, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data):
    os.makedirs(os.path.dirname(SNAPSHOT_PATH), exist_ok=True)
    tmp = SNAPSHOT_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, SNAPSHOT_PATH)


def record(wxid, messages):
    """记录消息原文；返回本次识别到的撤回列表。messages 为增量查询的行。"""
    if not wxid or not messages:
        return []
    data = _load()
    bucket = data.setdefault(wxid, {})
    recalled = []
    changed = False
    with _LOCK:
        for row in messages:
            try:
                local_id = str(row[0])
                msg_type = int(row[2] or 0)
                text = _coerce(row[7])
                str_time = _coerce(row[8])
            except Exception:
                continue
            if not local_id:
                continue
            hit = bucket.get(local_id)
            is_recall = _is_recall(text) or (msg_type == 10000 and '撤回' in text)
            if hit is None:
                bucket[local_id] = {'text': text, 'time': str_time, 'type': msg_type, 'recalled': is_recall}
                changed = True
                continue
            if is_recall and hit.get('text') and not hit.get('recalled'):
                recalled.append({
                    'wxid': wxid,
                    'local_id': local_id,
                    'original_text': hit.get('text', ''),
                    'original_time': hit.get('time', ''),
                    'recall_text': text,
                    'recall_time': str_time,
                })
                hit['recalled'] = True
                changed = True
            elif not is_recall and not hit.get('recalled') and text != hit.get('text'):
                hit['text'] = text
                hit['time'] = str_time
                changed = True
    if changed:
        try:
            _save(data)
        except Exception:
            pass
    return recalled


def list_recalled():
    """列出所有已识别撤回及其保留的原文。"""
    data = _load()
    out = []
    for wxid, bucket in data.items():
        if not isinstance(bucket, dict):
            continue
        for local_id, item in bucket.items():
            if not isinstance(item, dict) or not item.get('recalled'):
                continue
            out.append({
                'wxid': wxid,
                'local_id': local_id,
                'original_text': item.get('text', ''),
                'original_time': item.get('time', ''),
                'type': item.get('type', 0),
            })
    out.sort(key=lambda x: (x.get('original_time', ''), x.get('local_id', '')))
    return out
