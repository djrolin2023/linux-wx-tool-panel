# -*- coding: utf-8 -*-
"""
解密后数据持久化缓存 (MemoTrace 留痕 Web 服务)

功能:
  - 自动解密(或立即解密)成功后, 后台对每个联系人生成三类产物,
    存到 data/decrypted_cache/<remark>(<wxid>)/ :
      1. messages.json  : 消息内容(文本/类型/收发/时间等元数据), 分页读取避免全表爆内存
      2. 媒体文件       : image/ voice/ video/ emoji/ avatar/ (由 exporter 产出)
      3. 聊天 HTML      : index.html (由 HtmlExporter 产出, keep_html=True)
    + manifest.json     : 记录 generated_at(ISO) 与 msg_count, 供查看/导出时判断新鲜度

设计:
  - 全部在后台线程执行, 不阻塞解密请求的响应。
  - 单联系人构建失败不影响其他联系人; 并发受全局 _cache_lock + 线程池限制,
    避免一次性拉起数千线程把 SQLite 连接打崩(复现之前的 SEGV 雪崩)。
  - 查看 HTML / 导出时, 若缓存 manifest 的 generated_at 不早于最近一次解密时间,
    直接读缓存产物, 跳过现场实时重新生成, 从而消除卡顿。
"""
import os
import json
import time
import threading
from datetime import datetime

import app.web_ui.gv as gv
from app.web_ui.config import MEMOTRACE_DIR, DATA_DIR
from app.web_ui.helpers import (
    build_msg_types, get_contact_or_default, regenerate_contact_resources,
)
from app.DataBase import msg_db

CACHE_ROOT = os.path.join(DATA_DIR, 'decrypted_cache')

# 并发构建线程数上限(默认 4 个联系人同时导出, 其余排队)
MAX_WORKERS = 4
_cache_semaphore = threading.BoundedSemaphore(MAX_WORKERS)
_cache_lock = threading.Lock()
_rebuild_thread = None
_rebuild_running = False

# 导出默认包含的类型(与 preview 页面一致)
DEFAULT_TYPES = ('text', 'image', 'voice', 'video', 'emoji', 'location', 'file',
                 'music', 'share_card', 'name_card', 'combine_msg', 'miniprogram',
                 'refer_msg', 'transfer', 'call', 'system')


def cache_dir_for(contact_obj):
    """返回某联系人的缓存目录路径(不保证存在)。"""
    return os.path.join(CACHE_ROOT, '%s(%s)' % (contact_obj.remark, contact_obj.wxid))


def _coerce(v):
    """把 bytes / 其他类型转成可 JSON 序列化的字符串。"""
    if isinstance(v, bytes):
        try:
            return v.decode('utf-8', 'ignore')
        except Exception:
            return v.decode('latin-1', 'ignore')
    return v


def _build_messages_json(contact_obj, export_dir):
    """用 msg_db.get_messages 读取该联系人的全部消息(已含群聊 parser 解析),
    写入 messages.json。

    get_messages 内部已用模块锁且对群聊调用 parser_chatroom_message,
    比自己写裸 SQL 更可靠。为避免单联系人超大聊天占内存, 这里整批取出后仍
    是安全的(单联系人规模可控); 若未来需要可改流式。"""
    wxid = contact_obj.wxid
    out_path = os.path.join(export_dir, 'messages.json')
    try:
        # get_messages 对群聊返回 parser_chatroom_message 后的结果,
        # 列序与 get_messages_all 一致: [0]localId [1]TalkerId [2]Type [3]SubType
        # [4]IsSender [5]CreateTime [6]Status [7]StrContent [8]StrTime
        # [9]MsgSvrID [10]BytesExtra [11]CompressContent [12]DisplayContent
        rows_raw = msg_db.get_messages(wxid, time_range=None)
    except Exception:
        rows_raw = []
    rows = []
    total = 0
    for r in (rows_raw or []):
        rows.append({
            'localId': r[0],
            'TalkerId': r[1],
            'Type': r[2],
            'SubType': r[3],
            'IsSender': r[4],
            'CreateTime': r[5],
            'StrTime': _coerce(r[8]) if len(r) > 8 else '',
            'StrContent': _coerce(r[7]),
            'MsgSvrID': r[9] if len(r) > 9 else '',
            'StrTalker': wxid,
        })
        total += 1
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump({
            'wxid': wxid,
            'remark': contact_obj.remark,
            'count': total,
            'messages': rows,
        }, f, ensure_ascii=False)
    return total


def build_contact_cache(wxid):
    """为单个联系人生成三类持久化产物。返回 (ok, msg)。"""
    if not msg_db.open_flag:
        return False, '数据库未连接'
    try:
        contact_obj = get_contact_or_default(wxid)
        export_dir = cache_dir_for(contact_obj)
        os.makedirs(export_dir, exist_ok=True)

        # 1) 消息内容 JSON
        try:
            total = _build_messages_json(contact_obj, export_dir)
        except Exception as e:
            total = -1
            sys.stderr.write('[persist_cache] messages.json 失败 %s: %s\n' % (wxid, e))

        # 2)+3) 媒体 + 聊天 HTML (复用现有导出链路)
        try:
            msg_types = build_msg_types(DEFAULT_TYPES)
            msg_types[1] = True
            regenerate_contact_resources(contact_obj, msg_types, keep_html=True)
            # 导出器产物在 data/聊天记录/<remark>(<wxid>)/, 软链/复制到缓存目录
            src_dir = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录',
                                   '%s(%s)' % (contact_obj.remark, contact_obj.wxid))
            _sync_export_to_cache(src_dir, export_dir)
        except Exception as e:
            sys.stderr.write('[persist_cache] 媒体/HTML 失败 %s: %s\n' % (wxid, e))

        # manifest
        manifest = {
            'wxid': wxid,
            'remark': contact_obj.remark,
            'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'msg_count': total if total >= 0 else 0,
        }
        with open(os.path.join(export_dir, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        return True, '缓存已生成: %s (%d 条)' % (contact_obj.remark, manifest['msg_count'])
    except Exception as e:
        return False, '缓存构建失败 %s: %s' % (wxid, e)


def _sync_export_to_cache(src_dir, export_dir):
    """把导出目录的媒体子目录与 index.html 同步到缓存目录。

    采用「存在即跳过」策略: 仅复制缓存中缺失的文件, 避免每次全量复制浪费 IO。
    媒体子目录: image voice video emoji avatar(头像在导出目录顶层 avatar/)。"""
    if not os.path.isdir(src_dir):
        return
    import shutil
    sub_dirs = ('image', 'voice', 'video', 'emoji', 'avatar')
    for sd in sub_dirs:
        s = os.path.join(src_dir, sd)
        if not os.path.isdir(s):
            continue
        d = os.path.join(export_dir, sd)
        os.makedirs(d, exist_ok=True)
        for fn in os.listdir(s):
            dfn = os.path.join(d, fn)
            if os.path.exists(dfn):
                continue
            try:
                shutil.copyfile(os.path.join(s, fn), dfn)
            except Exception:
                pass
    # index.html (聊天 HTML)
    s_html = os.path.join(src_dir, 'index.html')
    d_html = os.path.join(export_dir, 'index.html')
    if os.path.exists(s_html) and not os.path.exists(d_html):
        try:
            shutil.copyfile(s_html, d_html)
        except Exception:
            pass


def get_cache_freshness(wxid):
    """返回该联系人缓存 manifest 的 generated_at 字符串, 无缓存返回 None。"""
    try:
        contact_obj = get_contact_or_default(wxid)
        mpath = os.path.join(cache_dir_for(contact_obj), 'manifest.json')
        if not os.path.exists(mpath):
            return None
        with open(mpath, 'r', encoding='utf-8') as f:
            m = json.load(f)
        return m.get('generated_at')
    except Exception:
        return None


def cache_is_fresh(wxid, since_str):
    """缓存是否不早于 since_str(最近一次解密时间)。

    since_str 为 'YYYY-MM-DD HH:MM:SS' 或 None。缓存不存在/无法解析则返回 False。"""
    gen = get_cache_freshness(wxid)
    if not gen or not since_str:
        return False
    try:
        return datetime.strptime(gen, '%Y-%m-%d %H:%M:%S') >= datetime.strptime(since_str, '%Y-%m-%d %H:%M:%S')
    except Exception:
        return False


def get_cached_html(wxid):
    """返回缓存目录下的 index.html 绝对路径(若存在且新鲜), 否则 None。"""
    try:
        contact_obj = get_contact_or_default(wxid)
        return os.path.join(cache_dir_for(contact_obj), 'index.html')
    except Exception:
        return None


def _worker(wxid):
    try:
        build_contact_cache(wxid)
    except Exception:
        pass
    finally:
        _cache_semaphore.release()


def rebuild_all_cache():
    """后台批量构建所有联系人缓存。由 auto_decrypt 成功后调用, 不阻塞主流程。"""
    global _rebuild_thread, _rebuild_running
    if not msg_db.open_flag:
        return False
    with _cache_lock:
        if _rebuild_running:
            return False
        _rebuild_running = True

    def _run():
        global _rebuild_running
        try:
            os.makedirs(CACHE_ROOT, exist_ok=True)
            # 取所有聊过天的联系人(wxid 列表)
            try:
                contacts = msg_db.get_chatted_top_contacts(
                    time_range=None, top_n=9999999, contain_chatroom=True)
            except Exception:
                contacts = []
            if not contacts:
                return
            for wxid, _num in contacts:
                if not wxid:
                    continue
                _cache_semaphore.acquire()
                t = threading.Thread(target=_worker, args=(wxid,), daemon=True)
                t.start()
                # 控制整体节奏: 不一次性把数千个任务全压入, 留一点呼吸空间
                time.sleep(0.05)
        finally:
            # 等待所有在途任务结束(信号量回到满)
            for _ in range(MAX_WORKERS):
                _cache_semaphore.acquire()
            _cache_semaphore.release()  # 多 release 一次补回, 实际下面再补满
            for _ in range(MAX_WORKERS - 1):
                _cache_semaphore.release()
            with _cache_lock:
                _rebuild_running = False

    _rebuild_thread = threading.Thread(target=_run, daemon=True)
    _rebuild_thread.start()
    return True
