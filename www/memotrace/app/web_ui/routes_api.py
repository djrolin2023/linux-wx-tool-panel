#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — API 路由
状态、账号管理、联系人、分析统计、搜索、表情
"""
import os
import re
import time
import traceback

from flask import Blueprint, jsonify, request, send_file

# 跨进程任务进度：复用面板侧的 /wechat/www/api/task_progress.py（同用户、同 /tmp 文件）
import importlib.util as _ilu
_TASK_PROGRESS = None
try:
    _here = os.path.dirname(os.path.abspath(__file__))          # .../web_ui
    _memotrace = os.path.dirname(os.path.dirname(os.path.dirname(_here)))  # .../www
    _tp_path = os.path.join(_memotrace, 'api', 'task_progress.py')
    if os.path.isfile(_tp_path):
        _spec = _ilu.spec_from_file_location('wechat_task_progress', _tp_path)
        _TASK_PROGRESS = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_TASK_PROGRESS)
except Exception:
    _TASK_PROGRESS = None

import app.web_ui.gv as gv
from app.web_ui.config import MEMOTRACE_DIR, DATA_DIR, PORT, DB_KEY_FILE
from app.web_ui.helpers import MESSAGE_TYPES_CONFIG, get_contact_or_default
from app.web_ui import revoke_snapshot
from app.web_ui.db_init import _load_wx_user_info_for_account, _extract_display_name_from_dir, _get_self_phone, find_db_paths, init_databases
from app.DataBase import msg_db, micro_msg_db
from app.person import ContactDefault, Contact
from app.analysis import analysis

api_bp = Blueprint('api', __name__)

# /api/status 会在仪表盘被高频轮询，且内部要跑多次全表 COUNT；加短 TTL 缓存防止 CPU 打满。
_STATUS_CACHE = {'data': None, 'time': 0, 'ttl': 60}
_OVERVIEW_CACHE = {'data': None, 'time': 0, 'ttl': 300}


# =========================== 服务状态 ===========================

@api_bp.route('/api/status')
def api_status():
    now = time.time()
    if (request.args.get('force') != '1' and _STATUS_CACHE['data'] is not None and
            now - _STATUS_CACHE['time'] < _STATUS_CACHE['ttl']):
        return jsonify(_STATUS_CACHE['data'])

    xwechat_info = {}
    try:
        from app.DataBase.msg import Msg
        msg_inst = msg_db if msg_db and hasattr(msg_db, 'is_xwechat') else None
        if msg_inst:
            xwechat_info = {
                'is_xwechat': msg_inst.is_xwechat,
                'msg_table_count': len(msg_inst.xwechat_reverse_map) if msg_inst.is_xwechat else 0,
                'contact_count': len(msg_inst.xwechat_table_map) if msg_inst.is_xwechat else 0,
                'user_rid': msg_inst.xwechat_user_rid if msg_inst.is_xwechat else None,
            }
    except Exception:
        xwechat_info = {'error': 'unavailable'}

    msg_stats = {}
    try:
        if msg_db and msg_db.open_flag:
            # 复用 overview 缓存里已算好的总数，避免每次状态重算都 COUNT(*) 全表
            total = (_OVERVIEW_CACHE.get('data') or {}).get('total_messages')
            if total is None:
                total = msg_db.get_messages_length()
            msg_stats['total_messages'] = total
            # 联系人 / 群聊数量统计
            # 关键：仪表盘「留痕总览」联系人数必须与留痕总览页(/)完全一致。
            # 总览页 contact_num = micro_msg_db.get_contact() 的 len()，该方法在 4.x(xwechat)
            # 下有过滤(nick_name!='' AND local_type=1 AND 排除群/公众号/系统号)，
            # 故 total_contacts 必须用同一函数取 len，绝不能 COUNT(*) 全量(否则 684≠29)。
            try:
                contacts = micro_msg_db.get_contact()
                msg_stats['total_contacts'] = len(contacts) if contacts else 0
            except Exception:
                msg_stats['total_contacts'] = 0
            # 群聊数/好友数单独用 contact.db 统计(总览页不展示，仅供仪表盘/他处使用)
            try:
                cdb = micro_msg_db
                if cdb and getattr(cdb, 'open_flag', False):
                    from app.DataBase.micro_msg import lock as mic_lock
                    mic_lock.acquire(True)
                    try:
                        c = cdb.cursor
                        c.execute("SELECT COUNT(*) FROM contact WHERE username LIKE '%@chatroom'")
                        row2 = c.fetchone()
                        msg_stats['total_groups'] = int(row2[0]) if row2 else 0
                        # 与 total_contacts 同口径，避免同一状态接口出现 38 与 394 两个「好友数」
                        msg_stats['friend_count'] = msg_stats.get('total_contacts', 0)
                    finally:
                        mic_lock.release()
            except Exception:
                pass
    except Exception:
        pass

    # 4.x(xwechat) 的解密库在微信数据目录下 db_storage/decrypted，
    # 旧逻辑只检查 MEMOTRACE_DIR/data/decrypted，导致明明在用解密库却显示 False。
    msg_path = gv.DB_PATHS.get('msg', '') or ''
    if msg_path:
        decrypted_db_available = os.path.isfile(msg_path) and 'decrypted' in msg_path.replace('\\', '/').split('/')
    else:
        decrypted_db_available = os.path.isdir(os.path.join(MEMOTRACE_DIR, 'data', 'decrypted'))

    from app.config import version as memotrace_version
    payload = {
        'running': True,
        'service': 'MemoTrace',
        'version': memotrace_version,
        'mode': 'xwechat' if xwechat_info.get('is_xwechat') else 'windows',
        'db_status': gv.db_status,
        'port': PORT,
        'memotrace_dir': MEMOTRACE_DIR,
        'db_paths': {k: v for k, v in gv.DB_PATHS.items() if v},
        'has_key': bool(gv.DB_KEYS),
        'key_count': len(gv.DB_KEYS),
        'xwechat': xwechat_info,
        'msg_stats': msg_stats,
        'decrypted_db_available': decrypted_db_available,
        'accounts': len(gv.WX_ACCOUNTS),
    }
    _STATUS_CACHE['data'] = payload
    _STATUS_CACHE['time'] = now
    return jsonify(payload)


# =========================== 数据库密钥 ===========================

@api_bp.route('/api/db_key', methods=['GET', 'POST'])
def api_db_key():
    if request.method == 'GET':
        return jsonify({
            'has_key': bool(gv.DB_KEYS),
            'key_length': len(gv.DB_KEY) if gv.DB_KEY else 0,
            'db_connected': gv.db_status.get('msg', False),
        })

    data = request.json or {}
    new_key = (data.get('key') or '').strip()
    if not new_key:
        return jsonify({'error': '密钥不能为空'}), 400

    try:
        with open(DB_KEY_FILE, 'w') as f:
            f.write(new_key)
    except Exception as e:
        return jsonify({'error': f'无法保存密钥: {e}'}), 500

    gv.DB_KEY = new_key
    gv.DB_KEYS['*'] = new_key

    # 整体串行化：关闭旧连接与重建新连接之间不能插入其他线程的查询
    with gv.db_reload_lock:
        from app.DataBase import close_db
        close_db()
        with gv.db_lock:
            for key in list(gv.db_connections.keys()):
                try: gv.db_connections[key].close()
                except: pass
                del gv.db_connections[key]

        gv.db_status = init_databases()
    connected = gv.db_status.get('msg', False)

    nickname = gv.WX_INFO.get('nickname', '')
    if connected and (not nickname or nickname.startswith('wxid_')) and gv.WX_ACCOUNTS:
        info = _load_wx_user_info_for_account(gv.WX_ACCOUNTS[gv.ACTIVE_ACCOUNT_INDEX])
        if info.get('nickname'):
            gv.WX_INFO['nickname'] = info['nickname']
            nickname = info['nickname']
            gv.WX_ACCOUNTS[gv.ACTIVE_ACCOUNT_INDEX]['nickname'] = info['nickname']
            if gv._me:
                gv._me.name = nickname
        if info.get('avatar_path'):
            gv.WX_INFO['avatar_path'] = info['avatar_path']
            gv.WX_ACCOUNTS[gv.ACTIVE_ACCOUNT_INDEX]['avatar_path'] = info['avatar_path']

    # xwechat Contact 表无 Phone 列，直接从进程内存提取手机号
    if connected:
        try:
            wxid = gv.WX_INFO.get('wxid', '')
            gv.WX_INFO['phone'] = _get_self_phone()
        except Exception:
            pass

    return jsonify({
        'success': connected,
        'db_connected': connected,
        'db_status': gv.db_status,
        'nickname': nickname or gv.WX_INFO.get('wxid', ''),
        'phone': gv.WX_INFO.get('phone', ''),
        'message': '数据库连接成功' if connected else '密钥可能不正确，数据库仍无法连接',
    })


# =========================== 微信用户信息 ===========================

@api_bp.route('/api/wx_info')
def api_wx_info():
    avatar_url = ''
    if gv.WX_INFO.get('avatar_path') and os.path.exists(gv.WX_INFO['avatar_path']):
        avatar_url = "/memotrace/api/wx_avatar"

    db_files_info = {}
    for key, label in [('msg','msg'), ('micro_msg','micro_msg'), ('media_msg','media_msg'), ('hard_link','hard_link')]:
        path = gv.SOURCE_DB_PATHS.get(key, '')
        if path and os.path.exists(path):
            db_files_info[label] = {
                'name': os.path.basename(path),
                'size': os.path.getsize(path),
                'size_mb': round(os.path.getsize(path) / 1024 / 1024, 1),
            }

    nickname = gv.WX_INFO.get('nickname', '') or gv.WX_INFO.get('wxid', '')

    # 真实「微信号」(用户自定义 alias)，wxid 不是微信号
    wechat_id = ''
    try:
        # 数据库 Contact 表的 username 是「干净 wxid」（不含多账号目录后缀，如 _a0ca）
        # 优先用去掉后缀的 display_name 查询；再兜底剥离 self_wxid 末尾的 _xxxx 后缀
        candidates = []
        acc = gv.WX_ACCOUNTS[gv.ACTIVE_ACCOUNT_INDEX] if gv.WX_ACCOUNTS else None
        if acc and acc.get('display_name'):
            candidates.append(acc['display_name'])
        self_wxid = gv.WX_INFO.get('wxid', '')
        if self_wxid:
            candidates.append(self_wxid)
            base = re.sub(r'_[0-9a-zA-Z]{2,}$', '', self_wxid)
            if base and base != self_wxid:
                candidates.append(base)
        if micro_msg_db.open_flag:
            for cand in candidates:
                try:
                    self_info = micro_msg_db.get_contact_by_username(cand)
                except Exception:
                    self_info = None
                if self_info and len(self_info) > 1:
                    alias = self_info[1]
                    if alias and not alias.startswith('wxid_'):
                        wechat_id = alias
                        break
    except Exception:
        wechat_id = ''

    accounts_out = []
    for i, acc in enumerate(gv.WX_ACCOUNTS):
        name = acc.get('nickname') or acc.get('display_name') or acc.get('wxid', '')
        accounts_out.append({
            'index': i,
            'wxid': acc['wxid'],
            'display_name': acc.get('display_name', ''),
            'nickname': acc.get('nickname', ''),
            'name': name,
            'is_active': (i == gv.ACTIVE_ACCOUNT_INDEX),
            'has_db': bool(acc.get('db_paths', {}).get('msg')),
            'db_encrypted': acc.get('db_encrypted', False),
        })

    return jsonify({
        'wxid': gv.WX_INFO.get('wxid', ''),
        'nickname': nickname,
        'wechat_id': wechat_id,
        'phone': gv.WX_INFO.get('phone', ''),
        'xwechat_dir': gv.WX_INFO.get('xwechat_dir', ''),
        'db_dir': gv.WX_INFO.get('db_dir', ''),
        'avatar_url': avatar_url,
        'has_source_data': bool(gv.SOURCE_DB_PATHS.get('msg')),
        'db_connected': gv.db_status.get('msg', False),
        'need_key': bool(gv.SOURCE_DB_PATHS.get('msg')) and not bool(gv.DB_KEYS) and not gv.db_status.get('msg', False),
        'db_files': db_files_info,
        'accounts': accounts_out,
        'total_accounts': len(accounts_out),
        'active_account_index': gv.ACTIVE_ACCOUNT_INDEX,
    })


@api_bp.route('/api/wx_avatar')
def api_wx_avatar():
    avatar_path = gv.WX_INFO.get('avatar_path', '')
    if avatar_path and os.path.exists(avatar_path):
        ext = os.path.splitext(avatar_path)[1].lower()
        mime = 'image/jpeg' if ext in ('.jpg', '.jpeg') else 'image/png'
        return send_file(avatar_path, mimetype=mime)
    return '', 404


# =========================== 多账号 ===========================

@api_bp.route('/api/accounts')
def api_accounts():
    accounts_out = []
    for i, acc in enumerate(gv.WX_ACCOUNTS):
        name = acc.get('nickname') or acc.get('display_name') or acc.get('wxid', '')
        accounts_out.append({
            'index': i,
            'wxid': acc['wxid'],
            'display_name': acc.get('display_name', ''),
            'nickname': acc.get('nickname', ''),
            'name': name,
            'wx_dir': acc.get('wx_dir', ''),
            'is_active': (i == gv.ACTIVE_ACCOUNT_INDEX),
            'has_db': bool(acc.get('db_paths', {}).get('msg')),
            'db_encrypted': acc.get('db_encrypted', False),
        })
    return jsonify({
        'accounts': accounts_out,
        'total': len(accounts_out),
        'active_index': gv.ACTIVE_ACCOUNT_INDEX,
    })


@api_bp.route('/api/accounts/switch', methods=['POST'])
def api_accounts_switch():
    data = request.json or {}
    target_index = data.get('index', -1)

    if not isinstance(target_index, int) or target_index < 0 or target_index >= len(gv.WX_ACCOUNTS):
        return jsonify({'error': f'无效的账号索引: {target_index}', 'total': len(gv.WX_ACCOUNTS)}), 400

    # 整体串行化：切号期间禁止其他线程访问旧账号连接
    with gv.db_reload_lock:
        from app.DataBase import close_db
        close_db()
        with gv.db_lock:
            for key in list(gv.db_connections.keys()):
                try: gv.db_connections[key].close()
                except: pass
                del gv.db_connections[key]

        gv.ACTIVE_ACCOUNT_INDEX = target_index
        acc = gv.WX_ACCOUNTS[target_index]

        gv.SOURCE_DB_PATHS = {
            'msg': acc['db_paths']['msg'],
            'micro_msg': acc['db_paths']['micro_msg'],
            'hard_link': acc['db_paths']['hard_link'],
            'media_msg': acc['db_paths']['media_msg'],
            'wxid': acc['wxid'],
            'wx_dir': acc['wx_dir'],
        }

        gv.WX_INFO['wxid'] = acc['wxid']
        gv.WX_INFO['db_dir'] = acc['wx_dir']
        gv.WX_INFO['xwechat_dir'] = acc.get('xwechat_dir', gv.WX_INFO.get('xwechat_dir', ''))
        gv.WX_INFO['nickname'] = acc.get('nickname', '') or _extract_display_name_from_dir(acc['wxid'])
        gv.WX_INFO['avatar_path'] = acc.get('avatar_path', '')

        gv.DB_PATHS = find_db_paths()

        if gv._me:
            gv._me.wx_dir = acc['wx_dir']
            gv._me.wxid = acc['wxid']
            gv._me.name = gv.WX_INFO['nickname'] or '我'

        gv.db_status = init_databases()

    print(f"[MemoTrace] 已切换到账号 [{target_index}]: {acc['wxid']} (昵称: {gv.WX_INFO['nickname']})")

    return jsonify({
        'success': True,
        'active_index': target_index,
        'wxid': acc['wxid'],
        'nickname': gv.WX_INFO['nickname'],
        'display_name': acc.get('display_name', ''),
        'db_status': gv.db_status,
    })


@api_bp.route('/api/db_status')
def api_db_status():
    return jsonify(gv.db_status)


# =========================== 联系人 ===========================

@api_bp.route('/api/contacts')
def api_contacts():
    if not micro_msg_db.open_flag:
        return jsonify({'contacts': [], 'error': 'MicroMsg 数据库未连接'})
    try:
        contacts = micro_msg_db.get_contact()
        try:
            limit = max(1, min(int(request.args.get('limit', 100)), 1000))
            offset = max(0, int(request.args.get('offset', 0)))
        except Exception:
            limit, offset = 100, 0
        result = []
        for c in contacts[offset:offset + limit]:
            result.append({
                'wxid': c[0] if len(c) > 0 else '',
                'nickname': c[4] if len(c) > 4 else '',
                'remark': c[3] if len(c) > 3 else '',
                'alias': c[1] if len(c) > 1 else '',
            })
        return jsonify({'contacts': result, 'total': len(contacts)})
    except Exception as e:
        return jsonify({'contacts': [], 'error': str(e)})


@api_bp.route('/api/contact_list')
def api_contact_list():
    if not msg_db.open_flag:
        return jsonify({'contacts': [], 'error': 'MSG 数据库未连接', 'source': 'MSG table'}, 503)
    try:
        from app.DataBase.msg import lock
        try:
            limit = max(1, min(int(request.args.get('limit', 200)), 1000))
            offset = max(0, int(request.args.get('offset', 0)))
        except Exception:
            limit, offset = 200, 0
        sql = """
            SELECT strtalker, Count(MsgSvrID) as cnt
            FROM MSG
            WHERE strtalker != 'filehelper'
              AND strtalker != 'notifymessage'
              AND strtalker NOT LIKE 'gh_%'
              AND strtalker NOT LIKE '%@chatroom'
            GROUP BY strtalker
            ORDER BY cnt DESC
            LIMIT ? OFFSET ?
        """
        lock.acquire(True)
        try:
            msg_db.cursor.execute(sql, (limit, offset))
            rows = msg_db.cursor.fetchall()
        finally:
            lock.release()

        result = []
        from app.DataBase import name_cache
        for row in rows:
            wxid = row[0] if row else ''
            msg_count = row[1] if len(row) > 1 else 0
            name = wxid
            try:
                if micro_msg_db.open_flag:
                    info = micro_msg_db.get_contact_by_username(wxid)
                    if info:
                        remark = info[3] if len(info) > 3 else ''
                        nick = info[4] if len(info) > 4 else ''
                        name = remark or nick or wxid
                        if name and name != wxid:
                            name_cache.set_name(wxid, name)
            except Exception:
                pass
            if name == wxid:
                cached = name_cache.resolve(wxid)
                if cached:
                    name = cached
            result.append({'wxid': wxid, 'name': name, 'msg_count': msg_count})
        return jsonify({
            'contacts': result, 'total': len(result),
            'source': 'MSG table (message_0.db → strtalker)'
        })
    except Exception as e:
        return jsonify({'contacts': [], 'error': str(e), 'source': 'MSG table'}, 500)


# =========================== 未下载视频扫描 ===========================

@api_bp.route('/api/missing_videos')
def api_missing_videos():
    """扫描所有 type:43 视频消息，列出本机未下载原视频（缺 .mp4）的清单。

    返回：会话(wxid) + 会话名 + 时间 + md5 + 发送方。
    """
    if not msg_db.open_flag:
        return jsonify({'items': [], 'error': 'MSG 数据库未连接'}), 503
    try:
        import app.DataBase.hard_link as hard_link_db
        from app.DataBase.msg import lock
        from app.person import Me

        # 媒体根：优先 hard_link_db._media_root，否则 Me().wx_dir
        media_root = getattr(hard_link_db, '_media_root', '') or getattr(Me(), 'wx_dir', '') or ''

        sql = """
            SELECT MsgSvrID, StrTalker, StrContent, BytesExtra, IsSender, CreateTime
            FROM MSG
            WHERE Type = 43
        """
        lock.acquire(True)
        try:
            msg_db.cursor.execute(sql)
            rows = msg_db.cursor.fetchall()
        finally:
            lock.release()

        def _fmt_time(ts):
            try:
                import datetime
                return datetime.datetime.fromtimestamp(int(ts)).strftime('%Y-%m-%d %H:%M:%S')
            except Exception:
                return str(ts)

        items = []
        for r in rows:
            msg_svr_id = r[0]
            talker = r[1] or ''
            str_content = r[2] or ''
            bytes_extra = r[3]
            is_send = r[4]
            create_time = r[5]
            str_time = _fmt_time(create_time)

            # 解析 md5：4.x 的 StrContent 是加密 blob，md5 存在于 BytesExtra 的 protobuf 中，
            # 作为 length-delimited 32 位 hex 字符串存储。直接正则提取即可（已验证每条恰好一个）。
            md5 = ''
            be = bytes_extra
            if isinstance(be, bytes):
                try:
                    cands = re.findall(r'[0-9a-fA-F]{32}', be.decode('latin-1'))
                    if cands:
                        md5 = cands[0]
                except Exception:
                    md5 = ''

            # 判断本机是否有 mp4 原文件
            video_path = None
            try:
                video_path = hard_link_db.get_video(str_content, bytes_extra, thumb=False)
            except Exception:
                video_path = None

            has_mp4 = False
            if video_path:
                if os.path.isabs(video_path):
                    has_mp4 = os.path.exists(video_path)
                elif media_root:
                    has_mp4 = os.path.exists(os.path.join(media_root, video_path.replace('\\', '/')))
                else:
                    has_mp4 = False

            if not has_mp4:
                # 解析会话名
                name = talker
                try:
                    if micro_msg_db.open_flag:
                        info = micro_msg_db.get_contact_by_username(talker)
                        if info:
                            remark = info[3] if len(info) > 3 else ''
                            nick = info[4] if len(info) > 4 else ''
                            name = remark or nick or talker
                except Exception:
                    pass
                items.append({
                    'talker': talker,
                    'name': name,
                    'md5': md5,
                    'time': str_time,
                    'create_time': create_time,
                    'is_send': 1 if is_send else 0,
                    'msg_svr_id': msg_svr_id,
                })

        # 按会话名聚合汇总
        by_contact = {}
        for it in items:
            by_contact.setdefault(it['name'] or it['talker'], 0)
            by_contact[it['name'] or it['talker']] += 1

        return jsonify({
            'items': items,
            'total': len(items),
            'by_contact': by_contact,
            'media_root': media_root,
        })
    except Exception as e:
        return jsonify({'items': [], 'error': str(e)}), 500


# =========================== 全局总览（仪表盘留痕统计） ===========================

@api_bp.route('/api/overview')
def api_overview():
    """全局留痕统计：总消息、收发占比、近30天趋势、24小时分布、Top10 会话。"""
    now = time.time()
    if (request.args.get('force') != '1' and _OVERVIEW_CACHE['data'] is not None and
            now - _OVERVIEW_CACHE['time'] < _OVERVIEW_CACHE['ttl']):
        return jsonify(_OVERVIEW_CACHE['data'])
    if not msg_db or not getattr(msg_db, 'open_flag', False):
        return jsonify({'error': 'MSG 数据库未连接'}), 503
    try:
        from app.DataBase.msg import lock as msg_lock
        msg_lock.acquire(True)
        try:
            # 使用独立私有游标，避免与 msg_db.cursor（被其他方法复用）产生 Recursive cursor 冲突
            cur = msg_db.DB.cursor()
            _top = []
            # 收发占比
            cur.execute("SELECT IsSender, COUNT(*) FROM MSG GROUP BY IsSender")
            send_cnt = recv_cnt = 0
            for is_sender, cnt in cur.fetchall():
                if is_sender == 1:
                    send_cnt += int(cnt)
                else:
                    recv_cnt += int(cnt)
            # 24 小时分布
            cur.execute("SELECT CAST(strftime('%H', CreateTime, 'unixepoch', 'localtime') AS INTEGER) AS h, COUNT(*) "
                        "FROM MSG GROUP BY h ORDER BY h")
            hour_map = {h: c for h, c in cur.fetchall()}
            hour_x = [str(i) for i in range(24)]
            hour_v = [hour_map.get(i, 0) for i in range(24)]
            # 近 30 天趋势（按天分别统计收发）
            import time as _time, datetime as _dt
            since = int(_time.time()) - 30 * 86400
            cur.execute("SELECT date(CreateTime, 'unixepoch', 'localtime') AS d, IsSender, COUNT(*) "
                        "FROM MSG WHERE CreateTime >= ? GROUP BY d, IsSender ORDER BY d", (since,))
            day_stat = {}
            for d, is_sender, cnt in cur.fetchall():
                if d not in day_stat:
                    day_stat[d] = [0, 0]  # [recv, send]
                if is_sender == 1:
                    day_stat[d][1] += int(cnt)
                else:
                    day_stat[d][0] += int(cnt)
            trend_x, send_by_day, recv_by_day = [], [], []
            for i in range(29, -1, -1):
                ts = since + i * 86400
                dt = _dt.datetime.fromtimestamp(ts)
                day_label = dt.strftime('%m-%d')
                day_key = dt.strftime('%Y-%m-%d')
                rec = day_stat.get(day_key, [0, 0])
                trend_x.append(day_label)
                recv_by_day.append(rec[0])
                send_by_day.append(rec[1])
            # Top10 会话（排除公众号/群/文件助手/notify）
            cur.execute("""
                SELECT StrTalker, COUNT(*) AS cnt FROM MSG
                WHERE StrTalker != 'filehelper' AND StrTalker != 'notifymessage'
                  AND StrTalker NOT LIKE 'gh_%' AND StrTalker NOT LIKE '%@chatroom'
                GROUP BY StrTalker ORDER BY cnt DESC LIMIT 10
            """)
            # 先一次性取出 Top10 结果到本地，避免循环内嵌套 cursor 使用导致 Recursive cursor 错误
            _top = cur.fetchall()
        finally:
            try:
                cur.close()
            except Exception:
                pass
            msg_lock.release()
        from app.DataBase import name_cache
        rank = []
        for _row in _top:
            # 兼容：查询返回 (wxid, cnt) 两列；若某行结构异常则跳过
            if not _row or len(_row) < 2:
                continue
            wxid, cnt = _row[0], _row[1]
            name = wxid
            try:
                if micro_msg_db.open_flag:
                    info = micro_msg_db.get_contact_by_username(wxid)
                    if info:
                        remark = info[3] if len(info) > 3 else ''
                        nick = info[4] if len(info) > 4 else ''
                        name = remark or nick or wxid
            except Exception:
                pass
            if name == wxid:
                cached = name_cache.resolve(wxid)
                if cached:
                    name = cached
            rank.append({'wxid': wxid, 'name': name, 'val': int(cnt)})
        rank_names = [r['name'] for r in rank]
        rank_vals = [r['val'] for r in rank]

        payload = {
            'success': True,
            'total_messages': send_cnt + recv_cnt,
            'send': send_cnt,
            'recv': recv_cnt,
            'hour': {'x': hour_x, 'v': hour_v},
            'trend': {'x': trend_x, 'send': send_by_day, 'recv': recv_by_day},
            'rank': {'names': rank_names, 'vals': rank_vals},
        }
        _OVERVIEW_CACHE['data'] = payload
        _OVERVIEW_CACHE['time'] = now
        return jsonify(payload)
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 分析统计 ===========================

@api_bp.route('/month_count', methods=['POST'])
def get_month_count():
    try:
        data = request.json
        wxid = data.get('wxid', '')
        time_range = data.get('time_range', None)
        result = analysis.month_count(wxid, time_range=time_range)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/wordcloud', methods=['POST'])
def get_wordcloud():
    try:
        data = request.json
        wxid = data.get('wxid', '')
        time_range = data.get('time_range', None)
        result = analysis.wordcloud_(wxid, time_range=time_range)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/calendar', methods=['POST'])
def get_calendar():
    try:
        data = request.json
        wxid = data.get('wxid', '')
        time_range = data.get('time_range', None)
        result = analysis.calendar_chart(wxid, time_range=time_range)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/message_counter', methods=['POST'])
def get_counter():
    try:
        data = request.json
        wxid = data.get('wxid', '')
        time_range = data.get('time_range', None)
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
        from app.person import Me
        result = analysis.sender(wxid, time_range=time_range,
                                 my_name=getattr(Me(), 'name', '我'), ta_name=contact_obj.remark)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/hour_count', methods=['POST'])
def get_hour_count():
    try:
        data = request.json or {}
        wxid = data.get('wxid', '')
        result = analysis.hour_count(wxid)
        return jsonify({'chart_data': result['chart_data'].dump_options_with_quotes()})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 搜索 ===========================

@api_bp.route('/api/search_messages', methods=['POST'])
@api_bp.route('/search_messages', methods=['POST'])
def search_messages():
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        data = request.json or {}
        wxid = data.get('wxid', '')
        # 兼容单关键词 keyword 与多关键词 keywords（任一命中，每个词各取 num 条后合并去重）
        keywords = data.get('keywords') or []
        if isinstance(keywords, str):
            keywords = [keywords]
        single = (data.get('keyword', '') or '').strip()
        if single and single not in keywords:
            keywords.append(single)
        keywords = [k.strip() for k in keywords if isinstance(k, str) and k.strip()]
        # 兼容单 wxid 与多 wxids（任一对方命中）
        wxids = data.get('wxids') or []
        if isinstance(wxids, str):
            wxids = [wxids]
        if wxid:
            if wxid not in wxids:
                wxids.append(wxid)
        wxids = [w.strip() for w in wxids if isinstance(w, str) and w.strip()]
        num = data.get('limit', data.get('num', 30))
        max_len = data.get('max_len', 50)
        try:
            num = max(1, min(int(num), 200))
        except Exception:
            num = 30
        try:
            offset = max(0, int(data.get('offset', 0)))
        except Exception:
            offset = 0
        start = (data.get('start') or '').strip()
        end = (data.get('end') or '').strip()
        time_range = (start, end) if (start or end) else None
        if not keywords:
            return jsonify({'error': '参数不全，需要 keyword 或 keywords'}), 400

        # ---- 优先走 FTS5 索引（单关键词场景），避免全表 LIKE 扫描 ----
        use_fts = data.get('fts', True) is not False and len(keywords) == 1
        if use_fts:
            try:
                from app.DataBase import fts_search
                from app.DataBase.name_cache import resolve as cache_resolve
                kw = keywords[0]
                start_ts = end_ts = None
                if time_range:
                    from app.DataBase.msg import convert_to_timestamp
                    start_ts, end_ts = convert_to_timestamp(time_range)
                fts_wxid = wxids[0] if len(wxids) == 1 else ''
                hits, fts_total = fts_search.search(kw, wxid=fts_wxid, limit=num,
                                                     offset=offset,
                                                     start_ts=start_ts, end_ts=end_ts)
                if fts_total or hits:
                    dialogs = []
                    for local_id, hit_wxid, create_time, raw_text in hits:
                        name = cache_resolve(hit_wxid) or hit_wxid
                        text = raw_text or ''
                        if isinstance(text, bytes):
                            text = text.decode('utf-8', 'replace')
                        # 群聊原文带 wxid:\n 前缀，去掉
                        if '\n' in text and text.split('\n', 1)[0].endswith('@chatroom'):
                            text = text.split('\n', 1)[1]
                        try:
                            time_str = time.strftime('%Y-%m-%d %H:%M:%S',
                                                     time.localtime(int(create_time)))
                        except Exception:
                            time_str = str(create_time)
                        dialogs.append({'wxid': hit_wxid, 'contact': name, 'is_send': 0,
                                        'time': time_str, 'text': text[:500],
                                        'local_id': int(local_id),
                                        'matched_keyword': kw})
                    return jsonify({'dialogs': dialogs, 'keywords': keywords, 'wxids': wxids,
                                    'total': fts_total, 'limit': num, 'offset': offset,
                                    'engine': 'fts5', 'multi_contact': len(wxids) > 1})
            except Exception:
                traceback.print_exc()
                # FTS 失败回退原 LIKE

        # 先多取 offset 条再做切片，避免无上限拉取全表
        fetch_num = min(num + offset, 500)
        merged = []
        seen = set()
        for w in (wxids or ['']):
            for kw in keywords:
                if w:
                    raw = msg_db.get_messages_by_keyword(w, kw, num=fetch_num, max_len=max_len,
                                                          time_range=time_range)
                    norm = _normalize_search(raw, w, kw)
                else:
                    raw = msg_db.search_all_contacts_by_keyword(kw, num=fetch_num, max_len=max_len,
                                                                 time_range=time_range)
                    norm = _normalize_search(raw, '', kw)
                for d in norm:
                    key = (d.get('wxid', ''), d.get('time', ''), d.get('text', ''))
                    if key in seen:
                        continue
                    seen.add(key)
                    d['matched_keyword'] = kw
                    merged.append(d)
        merged.sort(key=lambda x: (x.get('time', '') or ''))
        total = len(merged)
        paged = merged[offset:offset + num]
        return jsonify({'dialogs': paged, 'keywords': keywords, 'wxids': wxids,
                        'total': total, 'limit': num, 'offset': offset,
                        'per_keyword_num': num, 'multi_contact': len(wxids) > 1})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@api_bp.route('/api/search/index', methods=['GET', 'POST'])
def api_search_index():
    """FTS5 搜索索引：GET 查看状态，POST 重建/增量同步。"""
    from app.DataBase import fts_search
    if request.method == 'GET':
        return jsonify(fts_search.stats())
    data = request.json or {}
    force = bool(data.get('force', False))
    return jsonify(fts_search.sync(msg_db, force=force))


@api_bp.route('/api/search/context', methods=['POST'])
def api_search_context():
    """查看某条命中消息的前后上下文。"""
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        data = request.json or {}
        wxid = (data.get('wxid') or '').strip()
        local_id = int(data.get('local_id', 0))
        if not wxid or local_id <= 0:
            return jsonify({'error': '需要 wxid 和 local_id'}), 400
        before = int(data.get('before', 10))
        after = int(data.get('after', 10))
        rows = msg_db.get_context_messages(wxid, local_id, before=before, after=after)
        return jsonify({'messages': rows, 'total': len(rows)})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


def _normalize_search(raw, wxid, keyword=''):
    """将搜索结果统一为 {wxid,contact,is_send,time,text,sender} 字典列表。"""
    from app.DataBase import name_cache
    if not raw:
        return []
    contact_name = name_cache.resolve(wxid) if wxid else ''
    out = []
    for item in raw:
        if isinstance(item, dict):
            d = dict(item)
            if not d.get('contact') and d.get('wxid'):
                d['contact'] = name_cache.resolve(d.get('wxid', '')) or d.get('wxid')
            out.append(d)
            continue
        # get_messages_by_keyword 返回的元组:
        # ((is_send, ts, content_split, str_time, sender), reply_tuple)
        # content_split 是按 keyword split 的结果，必须拼回才能保留关键词及后续文本
        try:
            msg = item[0]
            is_send = msg[0]
            str_time = msg[3] if len(msg) > 3 else ''
            content_split = msg[2] if len(msg) > 2 else ['']
            sender = msg[4] if len(msg) > 4 else ''
            if isinstance(content_split, (list, tuple)):
                text = keyword.join(str(x) for x in content_split) if keyword else ''.join(str(x) for x in content_split)
            else:
                text = str(content_split)
        except Exception:
            continue
        out.append({'wxid': wxid, 'contact': contact_name or wxid, 'is_send': is_send,
                    'time': str_time, 'text': text, 'sender': sender})
    return out


# =========================== 增量消息 / 防撤回 ===========================

def _coerce_msg_text(value):
    if isinstance(value, bytes):
        try:
            return value.decode('utf-8')
        except UnicodeDecodeError:
            return value.decode('utf-8', errors='replace')
    return '' if value is None else str(value)


@api_bp.route('/api/messages/incremental', methods=['POST'])
def api_messages_incremental():
    """按 localId 增量拉取消息，并对见过的消息做防撤回快照。"""
    if not msg_db.open_flag:
        return jsonify({'error': '数据库未连接'}), 503
    try:
        data = request.json or {}
        wxid = (data.get('wxid') or '').strip()
        if not wxid:
            return jsonify({'error': '参数不全，需要 wxid'}), 400
        since = data.get('since', 0)
        limit = data.get('limit', 200)
        rows = msg_db.get_messages_since(wxid, since, limit) or []
        messages = []
        next_since = int(since or 0)
        for row in rows:
            try:
                local_id = int(row[0])
            except Exception:
                continue
            next_since = max(next_since, local_id)
            messages.append({
                'local_id': local_id,
                'is_send': row[4],
                'create_time': row[5],
                'time': _coerce_msg_text(row[8]),
                'text': _coerce_msg_text(row[7]),
                'type': row[2],
                'sub_type': row[3],
                'status': row[6],
            })
        recalled = revoke_snapshot.record(wxid, rows)
        return jsonify({'wxid': wxid, 'messages': messages, 'recalled': recalled,
                        'next_since': next_since, 'total': len(messages)})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@api_bp.route('/api/revoke/list')
def api_revoke_list():
    """列出已被撤回但快照中保留原文的消息。"""
    try:
        items = revoke_snapshot.list_recalled()
        return jsonify({'total': len(items), 'items': items})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 表情统计 ===========================

@api_bp.route('/emoji/<wxid>')
def api_emoji(wxid):
    try:
        emoji_msgs = msg_db.get_messages_by_type(wxid, 47, time_range=('2000-01-01 00:00:00', '2099-12-31 23:59:59'))
        from app.util.emoji import get_most_emoji
        url, num = get_most_emoji(emoji_msgs) if emoji_msgs else ('', 0)
        return jsonify({
            'emoji_total_num': len(emoji_msgs) if emoji_msgs else 0,
            'emoji_url': url,
            'emoji_num': num,
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================== 头像 / 消息类型元数据 ===========================

@api_bp.route('/data/avatar/<filename>')
def get_avatar(filename):
    for d in [f'{DATA_DIR}/avatar/', f'{MEMOTRACE_DIR}/data/avatar/',
              f'{MEMOTRACE_DIR}/app/data/avatar/']:
        p = os.path.join(d, filename)
        if os.path.exists(p):
            return send_file(p, mimetype='image/png')
    return '', 404


@api_bp.route('/api/message_types')
def api_message_types():
    return jsonify({'types': list(MESSAGE_TYPES_CONFIG.values())})


# =========================== 生成文件清理（不触碰微信数据库） ===========================
# 只允许清理生成产物：聊天网页/媒体导出 与 解密读取缓存。
# 微信原始 DB、解密 DB、db_key.txt、all_keys.json、search_index.db 均不在白名单内。
_CLEANUP_CATEGORIES = {
    'exports': ('聊天网页与媒体导出', '聊天记录', 'HTML/图片/语音/视频/表情/批量 ZIP'),
    'decrypted': ('解密读取缓存', 'decrypted_cache', 'messages.json / index.html / 媒体缓存（可自动重建）'),
}
_CLEANUP_SKIP_EXT = ('.db', '.db-wal', '.db-shm', '.sqlite', '.sqlite3')


def _cleanup_scan(root, wxid=''):
    """扫描可删除文件，返回 (files, dirs, bytes)。绝不跟随符号链接或越出 root。"""
    files, dirs, total = [], [], 0
    if not os.path.isdir(root):
        return files, dirs, total
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if os.path.islink(path) or name.lower().endswith(_CLEANUP_SKIP_EXT):
            continue
        if wxid and wxid not in name:
            continue
        if os.path.isdir(path):
            for dpath, subdirs, names in os.walk(path, followlinks=False):
                subdirs[:] = [x for x in subdirs if not os.path.islink(os.path.join(dpath, x))]
                for fn in names:
                    fp = os.path.join(dpath, fn)
                    if os.path.islink(fp) or fn.lower().endswith(_CLEANUP_SKIP_EXT):
                        continue
                    if os.path.commonpath([root, os.path.realpath(fp)]) != root:
                        continue
                    try:
                        total += os.path.getsize(fp)
                        files.append(fp)
                    except OSError:
                        pass
            dirs.append(path)
        elif os.path.isfile(path):
            try:
                total += os.path.getsize(path)
                files.append(path)
            except OSError:
                pass
    return files, dirs, total


def _cleanup_delete(files, dirs):
    for fp in files:
        try:
            os.remove(fp)
        except OSError:
            pass
    for path in dirs:
        for dpath, subdirs, names in os.walk(path, topdown=False, followlinks=False):
            for sub in subdirs:
                try:
                    os.rmdir(os.path.join(dpath, sub))
                except OSError:
                    pass
            try:
                os.rmdir(dpath)
            except OSError:
                pass


def _cleanup_fast_scan(root, wxid=''):
    """用 GNU find -printf 统计，避免 Python 遍历 8 万文件耗时 40 秒。"""
    import subprocess
    if not os.path.isdir(root):
        return 0, 0, []
    base = ['find', root, '-mindepth', '1', '-type', 'f']
    if wxid:
        base += ['-path', '*' + wxid + '*']
    for ext in _CLEANUP_SKIP_EXT:
        base += ['!', '-name', '*' + ext]
    try:
        out = subprocess.check_output(base + ['-printf', '%s\n'],
                                      stderr=subprocess.DEVNULL, timeout=120)
    except (subprocess.SubprocessError, OSError):
        f, d, total = _cleanup_scan(root, wxid)
        return len(f), total, [os.path.relpath(p, root) for p in f[:8]]
    sizes = [int(x) for x in out.splitlines() if x.strip().isdigit()]
    preview = []
    try:
        proc = subprocess.Popen(base + ['-print'], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
        for _ in range(8):
            line = proc.stdout.readline()
            if not line:
                break
            preview.append(os.path.relpath(line.rstrip('\n'), root))
        proc.terminate()
        proc.wait(timeout=5)
    except (subprocess.SubprocessError, OSError):
        pass
    return len(sizes), sum(sizes), preview


def _cleanup_fast_delete(root, wxid=''):
    """find -delete 只删普通文件（自动跳过符号链接与数据库），再删空目录。"""
    import subprocess
    if not os.path.isdir(root):
        return
    cmd = ['find', root, '-mindepth', '1', '-type', 'f']
    if wxid:
        cmd += ['-path', '*' + wxid + '*']
    for ext in _CLEANUP_SKIP_EXT:
        cmd += ['!', '-name', '*' + ext]
    cmd += ['-delete']
    try:
        subprocess.run(cmd, stderr=subprocess.DEVNULL, timeout=300)
        subprocess.run(['find', root, '-mindepth', '1', '-depth', '-type', 'd', '-empty', '-delete'],
                       stderr=subprocess.DEVNULL, timeout=300)
    except (subprocess.SubprocessError, OSError):
        pass


@api_bp.route('/api/cleanup/stats')
def api_cleanup_stats():
    """工具箱用：磁盘占用、各类可清理大小。"""
    import shutil
    disk = shutil.disk_usage(DATA_DIR)
    cats = []
    for key, (name, dirname, desc) in _CLEANUP_CATEGORIES.items():
        root = os.path.realpath(os.path.join(DATA_DIR, dirname))
        count, total, _ = _cleanup_fast_scan(root)
        cats.append({'id': key, 'name': name, 'path': 'data/' + dirname,
                     'desc': desc, 'files': count, 'bytes': total})
    return jsonify({'disk': {'total': disk.total, 'used': disk.used, 'free': disk.free},
                    'categories': cats})


def _cleanup_async_worker(task_id, cats, wxid):
    """后台逐分类清理：先扫描统计，再删除，每步写入进度。"""
    tp = _TASK_PROGRESS
    if tp is None:
        return
    valid = [k for k in cats if k in _CLEANUP_CATEGORIES]
    if not valid:
        tp.finish(task_id, False, {'error': '未指定有效清理类别'})
        return
    tp.start(task_id, '留痕生成文件清理', len(valid),
             stage='准备清理...', detail='共 %d 类' % len(valid))
    import shutil
    results, nfiles, nbytes = [], 0, 0
    ok = True
    for idx, key in enumerate(valid, 1):
        meta = _CLEANUP_CATEGORIES[key]
        root = os.path.realpath(os.path.join(DATA_DIR, meta[1]))
        tp.update(task_id, idx - 1, '正在统计：%s' % meta[0],
                  '第 %d / %d 类' % (idx, len(valid)))
        try:
            count, total, sample = _cleanup_fast_scan(root, wxid)
            tp.update(task_id, idx - 1, '正在清理：%s' % meta[0],
                      '第 %d / %d 类 · %d 个文件' % (idx, len(valid), count))
            _cleanup_fast_delete(root, wxid)
            results.append({'id': key, 'name': meta[0], 'files': count, 'bytes': total})
            nfiles += count
            nbytes += total
        except Exception as exc:
            ok = False
            results.append({'id': key, 'name': meta[0], 'files': 0, 'bytes': 0,
                            'error': str(exc)[:120]})
        tp.update(task_id, idx, '已清理：%s' % meta[0],
                  '第 %d / %d 类' % (idx, len(valid)))
    free_now = shutil.disk_usage(DATA_DIR).free
    tp.finish(task_id, ok, {
        'success': ok, 'dry_run': False, 'wxid': wxid or '全部',
        'results': results, 'files': nfiles, 'bytes': nbytes,
        'free_after': free_now, 'preview': [],
    }, stage='清理完成' if ok else '部分清理失败')


@api_bp.route('/api/cleanup/exports_async', methods=['POST'])
def api_cleanup_exports_async():
    """异步版清理：返回 task id，前端轮询 /api/cleanup/progress。"""
    import threading
    import uuid
    data = request.get_json(silent=True) or {}
    wxid = str(data.get('wxid') or '').strip()
    cats = data.get('categories') or ['exports']
    if isinstance(cats, str):
        cats = [cats]
    cats = [str(c) for c in cats if str(c) in _CLEANUP_CATEGORIES]
    if not cats:
        return jsonify({'success': False, 'error': '未指定有效清理类别'}), 400
    if _TASK_PROGRESS is None:
        return jsonify({'success': False, 'error': '进度模块不可用'}), 500
    task_id = 'mtclean_%s' % uuid.uuid4().hex[:12]
    t = threading.Thread(target=_cleanup_async_worker, args=(task_id, cats, wxid), daemon=True)
    t.start()
    return jsonify({'success': True, 'task': task_id, 'total': len(cats)})


@api_bp.route('/api/cleanup/progress')
def api_cleanup_progress():
    if _TASK_PROGRESS is None:
        return jsonify({'error': '进度模块不可用', 'done': True}), 500
    return jsonify(_TASK_PROGRESS.get(request.args.get('id', '')))


@api_bp.route('/api/cleanup/exports', methods=['POST'])
def api_cleanup_exports():
    """categories 可多选；wxid 为空=全部；dry_run=true 只统计不删除。"""
    import shutil
    data = request.get_json(silent=True) or {}
    wxid = str(data.get('wxid') or '').strip()
    dry_run = bool(data.get('dry_run'))
    cats = data.get('categories') or ['exports']
    if isinstance(cats, str):
        cats = [cats]
    results, preview, nfiles, nbytes = [], [], 0, 0
    for key in cats:
        meta = _CLEANUP_CATEGORIES.get(key)
        if not meta:
            continue
        root = os.path.realpath(os.path.join(DATA_DIR, meta[1]))
        count, total, sample = _cleanup_fast_scan(root, wxid)
        if not dry_run:
            _cleanup_fast_delete(root, wxid)
        results.append({'id': key, 'name': meta[0], 'files': count, 'bytes': total})
        nfiles += count
        nbytes += total
        preview.extend(sample)
    free_now = shutil.disk_usage(DATA_DIR).free
    return jsonify({'success': True, 'dry_run': dry_run, 'wxid': wxid or '全部',
                    'results': results, 'files': nfiles, 'bytes': nbytes,
                    'free_after': free_now + nbytes if dry_run else free_now,
                    'preview': preview[:16]})
