#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
名称缓存 —— 持久化 wxid → 显示名 映射，在 contact.db 不可用时兜底

工作方式:
  - 当 contact.db 可用时，每次成功查询都会同步写入缓存
  - 当 contact.db 不可用时，从缓存文件读取名称
  - 缓存存储为 JSON 文件，简单可靠
"""
import os
import json
import threading

CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'name_cache.json')

_lock = threading.Lock()
_cache = None  # {wxid: display_name}


def _ensure_loaded():
    """确保缓存已从磁盘加载（懒加载）"""
    global _cache
    if _cache is not None:
        return
    with _lock:
        if _cache is not None:
            return
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                    _cache = json.load(f)
            except Exception:
                _cache = {}
        else:
            _cache = {}
        # 确保数据目录存在
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)


def _save():
    """保存到磁盘"""
    if _cache is None:
        return
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(_cache, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def resolve(wxid):
    """查询 wxid 对应的显示名，未命中返回 None"""
    if not wxid:
        return None
    _ensure_loaded()
    with _lock:
        return _cache.get(wxid)


def set_name(wxid, name, save=True):
    """设置 wxid 的显示名（仅当名称有效时更新）"""
    if not wxid or not name or wxid == name:
        return
    _ensure_loaded()
    with _lock:
        # 不覆盖已有的有效名称
        existing = _cache.get(wxid)
        if existing and existing != wxid:
            # 已有更好的名称，不覆盖（除非新名称来自 remark）
            # remark 优先级最高，但这里无法区分，所以用简单逻辑
            pass
        _cache[wxid] = name
    if save:
        _save()


def set_batch(wxid_name_map, save=True):
    """批量设置名称映射"""
    if not wxid_name_map:
        return
    _ensure_loaded()
    updated = False
    with _lock:
        for wxid, name in wxid_name_map.items():
            if not wxid or not name or wxid == name:
                continue
            if _cache.get(wxid) == name:
                continue
            _cache[wxid] = name
            updated = True
    if updated and save:
        _save()


def populate_from_contact_db(micro_msg_db):
    """从 contact.db 批量填充缓存（在 contact.db 可用时调用一次）"""
    if not micro_msg_db or not micro_msg_db.open_flag:
        return 0
    try:
        contacts = micro_msg_db.get_contact()
    except Exception:
        return 0
    if not contacts:
        return 0
    name_map = {}
    for c in contacts:
        wxid = c[0] if len(c) > 0 else ''
        remark = c[3] if len(c) > 3 else ''
        nick = c[4] if len(c) > 4 else ''
        display = remark or nick
        if wxid and display and wxid != display:
            name_map[wxid] = display
    set_batch(name_map, save=True)
    return len(name_map)


def save():
    """强制保存缓存到磁盘"""
    _save()


def get_all():
    """获取全部缓存（用于调试/显示）"""
    _ensure_loaded()
    with _lock:
        return dict(_cache)


def size():
    """缓存条目数"""
    _ensure_loaded()
    with _lock:
        return len(_cache)


def delete(wxid):
    """删除某个 wxid 的缓存"""
    if not wxid:
        return
    _ensure_loaded()
    with _lock:
        if wxid in _cache:
            del _cache[wxid]
            _save()
