#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 页面路由（首页/年度报告/词云/图表/导出中心/工具箱）
"""
import os
import time
import json
import traceback
from datetime import datetime

from flask import Blueprint, render_template, jsonify, request, send_from_directory, redirect, make_response
from urllib.parse import quote

import app.web_ui.gv as gv
from app.web_ui.config import MEMOTRACE_DIR
from app.web_ui.helpers import build_msg_types, get_contact_or_default, regenerate_contact_resources
from app.DataBase import msg_db, micro_msg_db
from app.DataBase.hard_link import decodeExtraBuf
from app.person import Contact, Me, ContactDefault
from app.analysis import analysis

pages_bp = Blueprint('pages', __name__)

# 总览页每次打开都要重算全量聊天统计；对默认时间范围做短 TTL 服务端缓存。
_INDEX_CACHE = {'html': None, 'time': 0, 'ttl': 30}
# 词云改为按需生成：首屏不再跑 jieba。结果按 (账号, 时间范围, 解密库 mtime) 缓存。
_WORDCLOUD_CACHE = {}


def invalidate_overview_caches():
    """解密/切号后使首页统计与词云缓存失效。"""
    _INDEX_CACHE['html'] = None
    _INDEX_CACHE['time'] = 0
    _WORDCLOUD_CACHE.clear()
    try:
        analysis.my_message_counter.cache_clear()
    except Exception:
        pass
    # 仪表盘状态/总览缓存有 60s/120s TTL，切号或改密钥后必须一并失效，
    # 否则仍会显示上一个账号的统计数据。
    try:
        from app.web_ui.routes_api import _STATUS_CACHE, _OVERVIEW_CACHE
        for cache in (_STATUS_CACHE, _OVERVIEW_CACHE):
            cache['data'] = None
            cache['time'] = 0
    except Exception:
        pass


# =========================== 首页 ===========================

@pages_bp.route("/")
def index():
    now = time.time()
    has_query = bool(request.args.get('start') or request.args.get('end'))
    if (not has_query and _INDEX_CACHE['html'] is not None and
            now - _INDEX_CACHE['time'] < _INDEX_CACHE['ttl']):
        resp = make_response(_INDEX_CACHE['html'])
        resp.headers['Cache-Control'] = 'no-store, max-age=0'
        return resp
    if not msg_db.open_flag:
        resp = make_response(render_template("index.html",
            contact_topN=[], contact_num=0, send_msg_num=0, receive_msg_num=0,
            avatar='', woman_contact_num=0, man_contact_num=0,
            contact_region_map=[], chart_data_sender=[], chart_data_types=[],
            chart_data_wordcloud=None, keyword='', keyword_max_num=0, total_text_num=0,
            year=datetime.now().year,
            db_error="数据库未连接，请先在微信中登录并确保数据库已解密"))
        resp.headers['Cache-Control'] = 'no-store, max-age=0'
        return resp

    # 支持总览页全局时间范围筛选（?start=&end=），用于聊天榜单等统计
    _req_start = request.args.get('start')
    _req_end = request.args.get('end')
    if _req_start and _req_end:
        default_time = (_req_start + ' 00:00:00', _req_end + ' 23:59:59')
    else:
        default_time = ('2000-01-01 00:00:00', '2099-12-31 23:59:59')

    # 优先从 get_chatted_top_contacts 获取总消息数，失败则用 get_messages_length 兜底
    total_msg_num = 0
    contact_num = 0
    contact_topN_num = []
    try:
        contact_topN_num = msg_db.get_chatted_top_contacts(time_range=default_time, top_n=9999999, contain_chatroom=True)
        if not contact_topN_num:
            contact_topN_num = []
        total_msg_num = sum(list(map(lambda x: x[1], contact_topN_num)))
    except Exception:
        contact_topN_num = []
    # 兜底：若统计为空，用 get_messages_length 取总消息数，用 get_contact 取联系人总数
    if total_msg_num == 0:
        try:
            total_msg_num = msg_db.get_messages_length() or 0
        except Exception:
            pass
    try:
        contact_num = len(micro_msg_db.get_contact() or [])
    except Exception:
        contact_num = 0
    if contact_num == 0 and contact_topN_num:
        contact_num = len(contact_topN_num)

    # 优化：模板仅展示前 10 个联系人(见 data 中 contact_topN[:10])，
    # 不必对全部联系人(可能数千)逐一调用 get_message_length(每人 2 次查询)，
    # 否则会触发数千次 SQL 导致总览页渲染卡顿十几秒。仅遍历前 10 个即可。
    contact_topN = []
    seen = set()
    for wxid_str, num in contact_topN_num[:10]:
        if wxid_str in seen: continue
        seen.add(wxid_str)
        try:
            info = micro_msg_db.get_contact_by_username(wxid_str)
            if info:
                detail_blob = info[9] if len(info) > 9 else None
                contact_info = {
                    'UserName': info[0], 'Alias': info[1] if len(info) > 1 else '',
                    'Type': info[2] if len(info) > 2 else 0,
                    'Remark': info[3] if len(info) > 3 else '',
                    'NickName': info[4] if len(info) > 4 else wxid_str,
                    'smallHeadImgUrl': info[7] if len(info) > 7 else '',
                    'label_name': info[10] if len(info) > 10 else '',
                    'detail': decodeExtraBuf(detail_blob) if detail_blob else {}
                }
                c = Contact(contact_info)
            else:
                c = ContactDefault(wxid_str)
        except Exception:
            c = ContactDefault(wxid_str)
        try:
            text_length = msg_db.get_message_length(wxid_str, default_time) or 0
        except Exception:
            text_length = 0
        contact_topN.append([c, num, text_length])

    try:
        contacts_data = analysis.contacts_analysis(contact_topN)
    except Exception:
        contacts_data = {}

    # 优先读解密时预生成的磁盘缓存（未解密期间零重算、秒开）；
    # 仅当缓存不存在/指纹不匹配（如自定义时间范围）才现场计算。
    my_message_counter_data = {}
    try:
        from app.web_ui import overview_cache
        my_message_counter_data = overview_cache.load(default_time) or {}
    except Exception:
        pass
    if not my_message_counter_data:
        try:
            my_message_counter_data = analysis.my_message_counter(
                time_range=default_time, with_wordcloud=False)
        except Exception:
            my_message_counter_data = {}

    # 三项统计统一取 my_message_counter 的结果，口径一致：
    # send_num/receive_num 来自同一次全量遍历，total_text_num 基于解压后的真实文本。
    # 不再混用 get_send_messages_number_sum（按 isSender 列）与 get_chatted_top_contacts
    # （排除 filehelper/公众号等），否则发送/接收数会互相矛盾。
    send_msg_num = my_message_counter_data.get('send_num') or 0
    receive_msg_num = my_message_counter_data.get('receive_num') or 0

    default_js = '{}'
    default_num = 0
    default_str = ''
    word_sender_hints = my_message_counter_data.get('word_sender_hints', {})
    # word_sender_hints 较大，只在有数据时传入模板
    if not word_sender_hints or len(word_sender_hints) > 2000:
        word_sender_hints = {}
    data = {
        'avatar': Me().smallHeadImgUrl if hasattr(Me(), 'smallHeadImgUrl') else '',
        'contact_topN': contact_topN[:10],
        'contact_num': contact_num,
        'send_msg_num': send_msg_num,
        'receive_msg_num': receive_msg_num,
        'db_error': '',
        'contact_region_map': contacts_data.get('contact_region_map') or default_js,
        'man_contact_num': contacts_data.get('man_contact_num', default_num),
        'woman_contact_num': contacts_data.get('woman_contact_num', default_num),
        'chart_data_types': my_message_counter_data.get('chart_data_types') or default_js,
        'chart_data_sender': my_message_counter_data.get('chart_data_sender') or default_js,
        'chart_data_wordcloud': my_message_counter_data.get('chart_data_wordcloud') or default_js,
        'keyword': my_message_counter_data.get('keyword') or default_str,
        'keyword_max_num': my_message_counter_data.get('keyword_max_num', default_num),
        'word_sender_hints': word_sender_hints,
        'total_text_num': my_message_counter_data.get('total_text_num', default_num),
        'year': datetime.now().year,
    }
    html = render_template("index.html", **data)
    if not has_query:
        _INDEX_CACHE['html'] = html
        _INDEX_CACHE['time'] = now
    resp = make_response(html)
    resp.headers['Cache-Control'] = 'no-store, max-age=0'
    return resp


# =========================== 首页词云（按需生成） ===========================

def _wordcloud_payload(data, elapsed=0, cached=False):
    """把 my_message_counter 结果转成词云 API 响应。"""
    opt = data.get('chart_data_wordcloud')
    if isinstance(opt, str):
        try:
            opt = json.loads(opt)
        except Exception:
            opt = None
    hints = data.get('word_sender_hints') or {}
    top_words = []
    try:
        for p in opt['series'][0]['data']:
            top_words.append(p['name'] if isinstance(p, dict) else p[0])
    except Exception:
        pass
    hints = {w: hints[w] for w in top_words if w in hints}
    return {
        'chart_data_wordcloud': opt,
        'word_sender_hints': hints,
        'keyword': data.get('keyword') or '',
        'keyword_max_num': data.get('keyword_max_num', 0),
        'elapsed': round(elapsed, 2),
        'cached': cached,
    }


@pages_bp.route("/api/wordcloud/home")
def api_home_wordcloud():
    """词云：优先读解密时预生成的磁盘缓存；未命中才现场生成。"""
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接，请先解密'}), 503

    start = request.args.get('start', '')
    end = request.args.get('end', '')
    if start and end:
        time_range = (start + ' 00:00:00', end + ' 23:59:59')
    else:
        from app.web_ui.overview_cache import FULL_RANGE
        time_range = FULL_RANGE
    force = request.args.get('force') == '1'

    # 1) 磁盘缓存（解密时预生成，未解密期间直接读）
    if not force:
        try:
            from app.web_ui import overview_cache
            cached = overview_cache.load(time_range)
            if cached and cached.get('chart_data_wordcloud'):
                out = _wordcloud_payload(cached, cached=2)  # cached=2 表示来自预生成缓存
                return jsonify(out)
        except Exception:
            pass

    # 2) 内存缓存
    wxid = gv.WX_INFO.get('wxid', '')
    db_path = gv.DB_PATHS.get('msg') or gv.SOURCE_DB_PATHS.get('msg') or ''
    try:
        db_mtime = int(os.path.getmtime(db_path)) if db_path and os.path.isfile(db_path) else 0
    except Exception:
        db_mtime = 0
    key = (wxid, time_range, db_mtime)
    if not force and key in _WORDCLOUD_CACHE:
        out = dict(_WORDCLOUD_CACHE[key])
        out['cached'] = True
        return jsonify(out)

    # 3) 现场生成兜底
    t0 = time.time()
    try:
        data = analysis.my_message_counter(time_range=time_range, with_wordcloud=True)
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500
    result = _wordcloud_payload(data, elapsed=time.time() - t0, cached=False)
    _WORDCLOUD_CACHE.clear()
    _WORDCLOUD_CACHE[key] = result
    return jsonify(result)


@pages_bp.route("/api/overview_cache/rebuild", methods=['POST'])
def api_overview_cache_rebuild():
    """手动触发总览缓存后台预生成（调试/首次补建用）。"""
    try:
        from app.web_ui import overview_cache
        started = overview_cache.build_async()
        return jsonify({'started': started})
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@pages_bp.route("/api/overview_cache/status")
def api_overview_cache_status():
    """查询总览缓存状态（供前端提示“解密后正在预生成”）。"""
    try:
        from app.web_ui import overview_cache
        st = overview_cache.get_status()
    except Exception:
        st = {'state': 'none'}
    st['cache_ready'] = _cache_ready()
    return jsonify(st)


def _cache_ready():
    try:
        from app.web_ui import overview_cache
        return overview_cache.load() is not None
    except Exception:
        return False


# =========================== 首页详情 API（弹窗用） ===========================

@pages_bp.route("/api/overview_detail")
def api_overview_detail():
    """首页统计卡片/图表点击后，按条件返回消息列表供弹窗展示"""
    if not msg_db.open_flag:
        return jsonify({'messages': [], 'total': 0, 'error': '数据库未连接'})

    filter_type = request.args.get('type', '')      # message type number or 'send'/'receive'
    keyword = request.args.get('keyword', '')        # keyword search
    limit = request.args.get('limit', 50, type=int)

    # 时间范围筛选（由总览/快捷分析继承传入）
    time_sql = ''
    time_args = ()
    start = request.args.get('start')
    end = request.args.get('end')
    if start and end:
        import time as _time
        try:
            ts_start = int(_time.mktime(_time.strptime(start + ' 00:00:00', '%Y-%m-%d %H:%M:%S')))
            ts_end = int(_time.mktime(_time.strptime(end + ' 23:59:59', '%Y-%m-%d %H:%M:%S')))
            time_sql = ' AND CreateTime BETWEEN ? AND ?'
            time_args = (ts_start, ts_end)
        except Exception:
            time_sql = ''
            time_args = ()

    messages = []
    total = 0

    try:
        from app.DataBase.msg import lock as msg_lock
        msg_lock.acquire(True)
        try:
            cur = msg_db.cursor
            if filter_type == 'send':
                cur.execute("SELECT COUNT(*) FROM MSG WHERE IsSender=1" + time_sql, time_args)
                total = int(cur.fetchone()[0])
                cur.execute("SELECT * FROM MSG WHERE IsSender=1" + time_sql + " ORDER BY CreateTime DESC LIMIT ?", time_args + (limit,))
                rows = cur.fetchall()
            elif filter_type == 'receive':
                cur.execute("SELECT COUNT(*) FROM MSG WHERE IsSender=0" + time_sql, time_args)
                total = int(cur.fetchone()[0])
                cur.execute("SELECT * FROM MSG WHERE IsSender=0" + time_sql + " ORDER BY CreateTime DESC LIMIT ?", time_args + (limit,))
                rows = cur.fetchall()
            elif filter_type.isdigit():
                type_num = int(filter_type)
                cur.execute("SELECT COUNT(*) FROM MSG WHERE Type=?" + time_sql, (type_num,) + time_args)
                total = int(cur.fetchone()[0])
                cur.execute("SELECT * FROM MSG WHERE Type=?" + time_sql + " ORDER BY CreateTime DESC LIMIT ?", (type_num,) + time_args + (limit,))
                rows = cur.fetchall()
            elif keyword:
                # 全局关键词搜索（遍历所有聊天）：仅在「文本」消息(StrContent 为真实 UTF-8)中匹配，
                # 避免图片/语音等二进制 StrContent 被误判为命中并乱码显示。
                # 先用 SQL 过滤 Type=1(文本)，减少 Python 端遍历量，再在内存里做子串匹配。
                cur.execute("SELECT * FROM MSG WHERE Type=1" + time_sql, time_args)
                rows_all = cur.fetchall()
                filtered = []
                for r in rows_all:
                    text = _coerce_str(r[7]) if len(r) > 7 else ''
                    if text and keyword in text:
                        filtered.append(r)
                total = len(filtered)
                rows = filtered[-limit:] if limit else filtered
            else:
                return jsonify({'messages': [], 'total': 0, 'error': '未知查询类型'})
        finally:
            msg_lock.release()

        for r in rows:
            kw = keyword != ''
            messages.append(_format_msg_row(r, resolve_contact=kw))
        if filter_type == 'send' or filter_type == 'receive' or filter_type.isdigit():
            messages.reverse()  # 按时间正序展示（最新在底部）
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'messages': [], 'total': 0, 'error': str(e)})

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'messages': [], 'total': 0, 'error': str(e)})

    return jsonify({
        'messages': messages,
        'total': total,
        'truncated': total > limit,
    })


@pages_bp.route('/api/contact_topN')
def api_contact_topN():
    """按时间范围返回聊天榜前 10（供总览页时间选择器局部刷新，无需整页跳转）。

    支持 ?sort=msg_num（按消息数，默认）或 ?sort=text_length（按字数）。
    """
    start = request.args.get('start')
    end = request.args.get('end')
    sort = request.args.get('sort', 'msg_num')
    if start and end:
        time_range = (start + ' 00:00:00', end + ' 23:59:59')
    else:
        time_range = ('2000-01-01 00:00:00', '2099-12-31 23:59:59')

    items = []
    try:
        # 取较多候选（按消息数），再按所选维度排序取前 10（避免按字数排序时漏掉高字数低消息数的联系人）
        candidate_top = 30 if sort == 'text_length' else 10
        contact_topN_num = msg_db.get_chatted_top_contacts(time_range=time_range, top_n=candidate_top, contain_chatroom=True) or []
        seen = set()
        for wxid_str, num in contact_topN_num:
            if wxid_str in seen:
                continue
            seen.add(wxid_str)
            try:
                info = micro_msg_db.get_contact_by_username(wxid_str)
                if info:
                    detail_blob = info[9] if len(info) > 9 else None
                    contact_info = {
                        'UserName': info[0], 'Alias': info[1] if len(info) > 1 else '',
                        'Type': info[2] if len(info) > 2 else 0,
                        'Remark': info[3] if len(info) > 3 else '',
                        'NickName': info[4] if len(info) > 4 else wxid_str,
                        'smallHeadImgUrl': info[7] if len(info) > 7 else '',
                        'label_name': info[10] if len(info) > 10 else '',
                        'detail': decodeExtraBuf(detail_blob) if detail_blob else {}
                    }
                    c = Contact(contact_info)
                else:
                    c = ContactDefault(wxid_str)
            except Exception:
                c = ContactDefault(wxid_str)
            try:
                text_length = msg_db.get_message_length(wxid_str, time_range) or 0
            except Exception:
                text_length = 0
            items.append({
                'wxid': c.wxid,
                'remark': c.remark or c.wxid,
                'smallHeadImgUrl': getattr(c, 'smallHeadImgUrl', '') or '',
                'msg_num': num,
                'text_length': text_length,
            })
        if sort == 'text_length':
            items.sort(key=lambda x: x['text_length'], reverse=True)
        items = items[:10]
    except Exception as e:
        traceback.print_exc()
        return jsonify({'items': [], 'error': str(e)})
    return jsonify({'items': items})


def _coerce_str(v):
    """数据库字段可能是 bytes（部分行的 StrContent/StrTime），统一转成字符串。"""
    if isinstance(v, bytes):
        try:
            return v.decode('utf-8', 'ignore')
        except Exception:
            return v.decode('latin-1', 'ignore')
    return '' if v is None else str(v)


# 非文本消息类型的占位展示（避免在弹窗里把二进制 StrContent 当文本乱码显示）
_TYPE_PLACEHOLDER = {
    1: None,                 # 文本：显示真实内容
    3: '[图片]',
    34: '[语音]',
    43: '[视频]',
    47: '[表情]',
    49: '[链接/文件]',
    10000: '[系统消息]',
    -1879048186: '[位置]',
    268435456: '[名片]',
    285212721: '[拍一拍]',
    436207665: '[红包]',
    419430449: '[转账]',
    822083633: '[视频号]',
}


def _resolve_talker_name(talker):
    """根据 StrTalker/wxid 解析联系人显示名（备注优先，其次昵称，再退化 wxid）。"""
    if not talker:
        return ''
    name = talker
    try:
        from app.DataBase import micro_msg_db
        info = micro_msg_db.get_contact_by_username(talker)
        if info:
            remark = info[3] if len(info) > 3 else ''
            nick = info[4] if len(info) > 4 else ''
            if remark:
                name = remark
            elif nick:
                name = nick
    except Exception:
        pass
    if name == talker:
        try:
            from app.DataBase.name_cache import resolve as cache_resolve
            cached = cache_resolve(talker)
            if cached:
                name = cached
        except Exception:
            pass
    return name


def _format_msg_row(r, resolve_contact=False):
    """标准化消息行 → dict
    get_messages_all 的列序：
      0 localId | 1 TalkerId | 2 Type | 3 SubType | 4 IsSender |
      5 CreateTime | 6 Status | 7 StrContent | 8 StrTime(格式化时间) | 11 StrTalker
    """
    mtype = r[2] if len(r) > 2 else 0
    if mtype == 1:
        content = _coerce_str(r[7]) if len(r) > 7 else ''
        if len(content) > 2000:
            content = content[:2000]
    else:
        content = _TYPE_PLACEHOLDER.get(mtype, '[消息]')
    m = {
        'is_sender': r[4] if len(r) > 4 else 0,
        'type': mtype,
        'content': content,
        'time': _coerce_str(r[8]) if len(r) > 8 else _coerce_str(r[5] if len(r) > 5 else ''),
    }
    if resolve_contact:
        m['contact'] = _resolve_talker_name(r[11] if len(r) > 11 else None)
    if len(r) > 3:
        m['sub_type'] = r[3]
    return m


# =========================== 年度报告 ===========================

@pages_bp.route("/christmas/<wxid>")
def christmas(wxid):
    if not msg_db.open_flag:
        return "<h2>数据库未连接</h2>", 503

    contact_obj = ContactDefault(wxid)
    info = micro_msg_db.get_contact_by_username(wxid)
    if info:
        contact_info = {
            'UserName': info[0], 'Alias': info[1] if len(info) > 1 else '',
            'Type': info[2] if len(info) > 2 else 0,
            'Remark': info[3] if len(info) > 3 else '',
            'NickName': info[4] if len(info) > 4 else wxid,
            'smallHeadImgUrl': info[7] if len(info) > 7 else '',
            'detail': {}
        }
        contact_obj = Contact(contact_info)

    # 支持快捷分析传入的时间范围筛选（?start=2024-01-01&end=2024-12-31）
    req_start = request.args.get('start')
    req_end = request.args.get('end')
    if req_start and req_end:
        default_time = (req_start + ' 00:00:00', req_end + ' 23:59:59')
    else:
        default_time = ('2000-01-01 00:00:00', '2099-12-31 23:59:59')

    try:
        first_row = msg_db.get_first_time_of_message(contact_obj.wxid)
        first_time = first_row[1] if first_row and len(first_row) > 1 else '2023-01-01 00:00:00'
    except Exception:
        first_time = '2023-01-01 00:00:00'

    # 报告年份取时间范围起始年（便于标题展示）
    try:
        report_year = int(default_time[0][:4])
    except Exception:
        report_year = datetime.now().year

    data = {
        'ta_avatar_path': contact_obj.smallHeadImgUrl,
        'my_avatar_path': getattr(Me(), 'smallHeadImgUrl', ''),
        'ta_nickname': contact_obj.remark,
        'my_nickname': getattr(Me(), 'name', '我'),
        'first_time': first_time,
        'wxid': wxid,
        'start': req_start or '',
        'end': req_end or '',
    }

    try:
        wordcloud_cloud_data = analysis.wordcloud_christmas(contact_obj.wxid, time_range=default_time)
    except Exception as e:
        print(f"wordcloud error: {e}")
        wordcloud_cloud_data = {'wordcloud_chart_data': [], 'keyword': '', 'keyword_max_num': '0', 'dialogs': [], 'total_num': 0}

    try:
        msg_data = msg_db.get_messages_by_hour(contact_obj.wxid, time_range=default_time)
        if msg_data:
            msg_data.sort(key=lambda x: x[1], reverse=True)
    except Exception:
        msg_data = []

    time_, num = msg_data[0] if msg_data else ('', 0)
    chat_time = f"凌晨{time_}" if time_ in {'00:00','01:00','02:00','03:00','04:00','05:00'} else time_
    label = '夜猫子' if time_ in {'00:00','01:00','02:00','03:00','04:00','05:00',
                                   '22:00','23:00'} else '正常作息'

    latest_dialog = []
    try:
        latest_dialog = msg_db.get_latest_time_of_message(contact_obj.wxid, time_range=default_time)
    except Exception:
        pass
    latest_time = latest_dialog[0][2] if latest_dialog and len(latest_dialog[0]) > 2 else ''

    time_data = {'latest_time': latest_time, 'latest_time_dialog': latest_dialog,
                 'chat_time_label': label, 'chat_time': chat_time, 'chat_time_num': num}

    try:
        month_data = msg_db.get_messages_by_month(contact_obj.wxid, time_range=default_time)
    except Exception:
        month_data = []

    max_month, max_num = ('月份', 0)
    min_month, min_num = ('月份', 0)
    if month_data:
        month_data.sort(key=lambda x: x[1])
        max_month = month_data[-1][0][-2:].lstrip('0') + '月'
        max_num = month_data[-1][1]
        min_month = month_data[0][0][-2:].lstrip('0') + '月'
        min_num = month_data[0][1]

    month_data_out = {
        'year': str(report_year),
        'total_msg_num': msg_db.get_messages_number(contact_obj.wxid, time_range=default_time),
        'max_month': max_month, 'min_month': min_month,
        'max_month_num': max_num, 'min_month_num': min_num,
    }

    try:
        calendar_data = analysis.calendar_chart(contact_obj.wxid, default_time)
    except Exception:
        calendar_data = {'chart_data': [], 'calendar_chart_data': [], 'chat_days': 0}

    emoji_data = {'emoji_total_num': 0, 'emoji_url': '', 'emoji_num': 0}
    try:
        emoji_msgs = msg_db.get_messages_by_type(contact_obj.wxid, 47, time_range=default_time)
        emoji_data['emoji_total_num'] = len(emoji_msgs) if emoji_msgs else 0
    except Exception:
        pass

    return render_template("christmas.html", **data, **wordcloud_cloud_data,
                           **time_data, **month_data_out, **calendar_data, **emoji_data)


# =========================== 图表页 ===========================

@pages_bp.route('/charts/<wxid>')
def charts(wxid):
    from app.DataBase import name_cache
    info = micro_msg_db.get_contact_by_username(wxid)
    remark = wxid
    if info and len(info) > 3:
        remark = info[3] or info[4] or wxid
        if remark and remark != wxid:
            name_cache.set_name(wxid, remark)
    if remark == wxid:
        cached = name_cache.resolve(wxid)
        if cached:
            remark = cached
    try:
        first_row = msg_db.get_first_time_of_message(wxid)
        first_time = first_row[1] if first_row else '2000-01-01 00:00:00'
    except Exception:
        first_time = '2000-01-01 00:00:00'

    return render_template('charts.html', wxid=wxid, my_nickname='我', ta_nickname=remark, first_time=first_time)


# =========================== 词云独立页 ===========================

@pages_bp.route('/wordcloud_page/<wxid>')
def wordcloud_page(wxid):
    contact_obj = get_contact_or_default(wxid)
    # 支持快捷分析传入的时间范围筛选
    req_start = request.args.get('start')
    req_end = request.args.get('end')
    if req_start and req_end:
        time_range = (req_start + ' 00:00:00', req_end + ' 23:59:59')
    else:
        time_range = ('2000-01-01 00:00:00', '2099-12-31 23:59:59')
    try:
        wc_data = analysis.wordcloud_(wxid, time_range=time_range)
    except Exception as e:
        wc_data = {'chart_data': None, 'keyword': '无数据', 'max_num': '0', 'dialogs': []}

    year = datetime.now().year
    try:
        dialogs = wc_data.get('dialogs', [])
        if dialogs:
            for d in dialogs:
                str_time = d[0][3] if d[0] and len(d[0]) > 3 else ''
                if str_time and str_time[:4].isdigit():
                    year = int(str_time[:4])
                    break
    except Exception:
        pass

    chart_data = wc_data.get('chart_data')
    dialogs = wc_data.get('dialogs', [])
    has_data = bool(chart_data) and bool(dialogs)
    return render_template('wordcloud.html',
        chart_data=chart_data,
        has_data=has_data,
        keyword=wc_data.get('keyword', '') if has_data else '',
        max_num=wc_data.get('max_num', '0'),
        who=contact_obj.remark,
        dialogs=dialogs,
        ta_nickname=contact_obj.remark, wxid=wxid,
        year=year)


# =========================== 导出中心 / 工具箱 ===========================

@pages_bp.route('/export')
def export_dashboard():
    return render_template('export.html')


@pages_bp.route('/tools')
def tools_dashboard():
    resp = make_response(render_template('tools.html'))
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0, s-maxage=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['Expires'] = '0'
    resp.headers['Vary'] = '*'
    return resp


# =========================== 预览模式 ===========================

def _ensure_chat_placeholders(export_dir, remark):
    """聊天窗口 HTML 引用的头像/emoji 图片若缺失则生成占位图，避免出现裂图。"""
    try:
        import re as _re
        import hashlib
        from colorsys import hls_to_rgb
        from PIL import Image, ImageDraw
        html_path = os.path.join(export_dir, 'index.html')
        if not os.path.exists(html_path):
            return
        html = open(html_path, encoding='utf-8', errors='ignore').read()
        refs = set(_re.findall(r"\./(avatar|emoji)/([^\s\"'()]+\.png)", html))
        for sub, name in refs:
            d = os.path.join(export_dir, sub)
            os.makedirs(d, exist_ok=True)
            fp = os.path.join(d, name)
            if os.path.exists(fp):
                continue
            size = 96
            seed = int(hashlib.md5(name.encode('utf-8')).hexdigest(), 16)
            hue = seed % 360
            r, g, b = [int(255 * c) for c in hls_to_rgb(hue / 360.0, 0.6, 0.5)]
            img = Image.new('RGB', (size, size), (r, g, b))
            dr = ImageDraw.Draw(img)
            dr.ellipse([size * 0.18, size * 0.18, size * 0.82, size * 0.82], fill=(255, 255, 255))
            dr.ellipse([size * 0.30, size * 0.30, size * 0.70, size * 0.70], fill=(r, g, b))
            img.save(fp)
    except Exception:
        pass


@pages_bp.route('/preview/<wxid>/')
def preview_html(wxid):
    """聊天记录下载中心：每次打开自动重新生成最新资源，直接提供下载（不再内嵌媒体网页）"""
    if not msg_db.open_flag:
        return "<h2 style='text-align:center;margin-top:50px;'>数据库未连接</h2>", 503
    try:
        contact_obj = get_contact_or_default(wxid)
        enabled = request.args.get('types',
            'text,image,voice,video,emoji,location,file,music,share_card,name_card,combine_msg,miniprogram,refer_msg,transfer,call,system').split(',')
        msg_types = build_msg_types(enabled)
        msg_types[1] = True

        # 默认复用已有缓存，避免大群聊每次全量重建卡住；?force=1 才强制实时重建
        force = request.args.get('force') == '1'
        export_dir = regenerate_contact_resources(contact_obj, msg_types, keep_html=True,
                                                   use_cache_if_fresh=not force)
        _ensure_chat_placeholders(export_dir, contact_obj.remark)

        # 统计消息数
        try:
            msg_count = msg_db.get_messages_number(contact_obj.wxid) or 0
        except Exception:
            msg_count = 0

        # 进入聊天窗口时清理上次生成的压缩包，避免旧包残留
        try:
            _exp_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})")
            if os.path.isdir(_exp_dir):
                for _f in os.listdir(_exp_dir):
                    if _f.endswith('.zip'):
                        try:
                            os.remove(os.path.join(_exp_dir, _f))
                        except Exception:
                            pass
        except Exception:
            pass
        generated_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        ts = int(datetime.now().timestamp())
        return render_template('preview.html',
                               remark=contact_obj.remark, wxid=wxid, remark_url=quote(contact_obj.remark, safe=''),
                               generated_at=generated_at, msg_count=msg_count, ts=ts)
    except Exception as e:
        traceback.print_exc()
        return f"<h2 style='text-align:center;margin-top:50px;'>错误: {e}</h2>", 500


@pages_bp.route('/search')
def search_page():
    keyword = request.args.get('keyword', '')
    return render_template('search_result.html', keyword=keyword)


@pages_bp.route('/preview/<wxid>/<path:filename>')
def preview_static(wxid, filename):
    """服务预览页面中的静态资源（图片/语音/头像/文件等）。

    若导出目录中缺少该文件（拷贝失败/媒体未解码），则回退到
    媒体直读路由（/memotrace/media/...）直接从原始 xwechat 目录读取。
    """
    contact_obj = get_contact_or_default(wxid)
    export_dir = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})")
    try:
        return send_from_directory(export_dir, filename)
    except Exception:
        pass

    # ---- 兜底：直读原始媒体文件 ----
    import re
    norm = filename.replace("\\", "/")
    parts = norm.split("/")
    leaf = parts[-1]
    # 语音：voice/{reserved0}.mp3
    m = re.match(r'^voice/(\d+)\.mp3$', norm) or re.match(r'^(\d+)\.mp3$', leaf)
    if m:
        return redirect(f"/memotrace/media/voice/{m.group(1)}", code=302)
    # 视频：video/{md5}_thumb.jpg 或 video/{md5}.mp4
    m = re.match(r'^video/([0-9a-f]+)(?:_thumb)?\.(?:jpg|jpeg|png|mp4)$', norm) \
        or re.match(r'^([0-9a-f]+)(?:_thumb)?\.(?:jpg|jpeg|png|mp4)$', leaf)
    if m:
        return redirect(f"/memotrace/media/video/{m.group(1)}", code=302)
    # 图片：导出目录中的图片文件名就是消息 md5（如 abc123.jpg / abc123_thumb.jpg）
    # 可由文件名反推 md5，回退到媒体直读路由实时解码
    m = re.match(r'^([0-9a-fA-F]{32})(?:_thumb)?\.(?:jpg|jpeg|png|gif|webp)$', leaf)
    if m:
        thumb = 1 if '_thumb' in leaf else 0
        return redirect(f"/memotrace/media/image/{m.group(1)}/{thumb}", code=302)
    return '', 404
