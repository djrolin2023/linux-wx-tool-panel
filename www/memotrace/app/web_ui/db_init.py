#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 数据库初始化
提供：密钥加载、路径扫描、连接池、init_databases、PyQt5 mock 注入
"""
import os
import re
import sys
import time
import json
import types
import shutil

from app.web_ui.config import MEMOTRACE_DIR, WECHAT_FILES, DATA_DIR, DB_KEY_FILE, get_decrypted_dir
from app.locate_wechat import locate_xwechat_dir, locate_xwechat_parent
import app.web_ui.gv as gv

# ---- 确保 app 模块可被导入 ----
sys.path.insert(0, MEMOTRACE_DIR)
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(os.path.join(MEMOTRACE_DIR, 'app', 'data'), exist_ok=True)


# =========================== 密钥管理 ===========================

def _get_db_key_for_path(db_path):
    """根据数据库路径返回对应的加密密钥"""
    if not db_path or not gv.DB_KEYS:
        return ''
    basename = os.path.basename(db_path)
    if basename in gv.DB_KEYS:
        return gv.DB_KEYS[basename]
    for known_name, key in gv.DB_KEYS.items():
        if known_name != '*' and (known_name in basename or basename in known_name):
            return key
    return gv.DB_KEYS.get('*', '')


def load_db_key():
    """加载数据库密钥（多密钥模式 / 单密钥兼容）"""
    all_keys_path = os.path.join(MEMOTRACE_DIR, 'all_keys.json')
    if os.path.exists(all_keys_path):
        try:
            with open(all_keys_path) as f:
                data = json.load(f)
            for rel_path, info in data.items():
                if rel_path.startswith('_'):
                    continue
                basename = os.path.basename(rel_path)
                gv.DB_KEYS[basename] = info.get('enc_key', '')
            if gv.DB_KEYS:
                print(f"[MemoTrace] 从 all_keys.json 加载了 {len(gv.DB_KEYS)} 个密钥")
                return list(gv.DB_KEYS.values())[0]
        except Exception as e:
            print(f"[MemoTrace] all_keys.json 加载失败: {e}")

    if os.path.exists(DB_KEY_FILE):
        with open(DB_KEY_FILE, 'r') as f:
            single_key = f.read().strip()
        if single_key:
            gv.DB_KEYS['*'] = single_key
            return single_key
    return None


# =========================== 目录结构工具 ===========================

def _extract_display_name_from_dir(wxid_dir_name):
    """从 wxid_xxxxxxxxxxxxxx_xxxx 目录名中提取干净 wxid（去掉实例后缀）"""
    name = wxid_dir_name
    if name.startswith('wxid_'):
        inner = name[5:]
        m = re.match(r'^(.+)_([0-9a-fA-F]{4})$', inner)
        if m:
            return 'wxid_' + m.group(1)
    return name


# =========================== 路径扫描 ===========================

def _scan_source_db_paths():
    """自动搜索 xwechat_files 下 wxid_* 目录，返回数据库路径列表"""
    result = {
        'msg': '', 'micro_msg': '', 'hard_link': '', 'media_msg': '',
        'wxid': '', 'wx_dir': '',
    }

    xwechat_dir = locate_xwechat_dir()
    search_roots = []
    if xwechat_dir:
        search_roots.append(os.path.dirname(xwechat_dir))
    for d in [locate_xwechat_parent(), '/wechat', '/home', '/root']:
        if d and d not in search_roots:
            search_roots.append(d)

    for search_root in search_roots:
        if not os.path.isdir(search_root):
            continue
        candidate = os.path.join(search_root, 'xwechat_files')
        if os.path.isdir(candidate):
            xwechat_dir = candidate
            break
        try:
            for item in os.listdir(search_root):
                sub = os.path.join(search_root, item)
                if os.path.isdir(sub):
                    cand = os.path.join(sub, 'xwechat_files')
                    if os.path.isdir(cand):
                        xwechat_dir = cand
                        break
        except PermissionError:
            continue
        if xwechat_dir:
            break

    if not xwechat_dir:
        print("[MemoTrace] 未找到 xwechat_files 目录")
        return result

    print(f"[MemoTrace] 找到 xwechat_files: {xwechat_dir}")
    gv.WX_INFO['xwechat_dir'] = xwechat_dir

    wxid_dirs = []
    try:
        for item in os.listdir(xwechat_dir):
            if item.startswith('wxid_') and os.path.isdir(os.path.join(xwechat_dir, item)):
                wxid_dirs.append(item)
    except PermissionError:
        pass

    if not wxid_dirs:
        print("[MemoTrace] xwechat_files 下未找到 wxid_* 目录")
        return result

    wxid_dirs.sort(key=lambda d: (d.startswith('all_'), d))

    all_accounts = []
    for wxid_name in wxid_dirs:
        wx_dir = os.path.join(xwechat_dir, wxid_name)
        db_storage = os.path.join(wx_dir, 'db_storage')
        if not os.path.isdir(db_storage):
            continue

        msg_dir = os.path.join(db_storage, 'message')
        contact_dir = os.path.join(db_storage, 'contact')
        hardlink_dir = os.path.join(db_storage, 'hardlink')

        db_paths = {'msg': '', 'micro_msg': '', 'hard_link': '', 'media_msg': ''}
        found_any = False

        if os.path.isdir(msg_dir):
            for f in os.listdir(msg_dir):
                if f.startswith('message_') and f.endswith('.db') and 'fts' not in f:
                    db_paths['msg'] = os.path.join(msg_dir, f)
                    found_any = True
                if f.startswith('media_') and f.endswith('.db'):
                    db_paths['media_msg'] = os.path.join(msg_dir, f)

        if os.path.isdir(contact_dir):
            for f in os.listdir(contact_dir):
                if f == 'contact.db':
                    db_paths['micro_msg'] = os.path.join(contact_dir, f)
                    found_any = True

        if os.path.isdir(hardlink_dir):
            for f in os.listdir(hardlink_dir):
                if f == 'hardlink.db':
                    db_paths['hard_link'] = os.path.join(hardlink_dir, f)

        if found_any:
            display_name = _extract_display_name_from_dir(wxid_name)
            account_info = {
                'wxid': wxid_name,
                'display_name': display_name,
                'nickname': '',
                'avatar_path': '',
                'wx_dir': wx_dir,
                'xwechat_dir': xwechat_dir,
                'db_paths': db_paths,
                'db_encrypted': False,
            }
            all_accounts.append(account_info)
            print(f"[MemoTrace] 发现账号 [{len(all_accounts)}]: wxid={wxid_name}, 目录={wx_dir}")

    if not all_accounts:
        print("[MemoTrace] 未找到有效账号数据目录")
        return result

    gv.WX_ACCOUNTS = all_accounts

    first = all_accounts[0]
    result['msg'] = first['db_paths']['msg']
    result['micro_msg'] = first['db_paths']['micro_msg']
    result['hard_link'] = first['db_paths']['hard_link']
    result['media_msg'] = first['db_paths']['media_msg']
    result['wxid'] = first['wxid']
    result['wx_dir'] = first['wx_dir']

    gv.WX_INFO['wxid'] = first['wxid']
    gv.WX_INFO['db_dir'] = first['wx_dir']
    gv.WX_INFO['xwechat_dir'] = xwechat_dir

    print(f"[MemoTrace] 共发现 {len(all_accounts)} 个微信账号，当前使用: {first['wxid']}")

    _load_all_account_nicknames()
    return result


# =========================== 账号信息读取 ===========================

def _load_wx_user_info_for_account(account):
    """为指定账号从 contact.db 读取微信用户信息（仅查询，不修改）"""
    info = {'nickname': '', 'avatar_path': '', 'alias': '', 'wxid': ''}
    mic_path = account.get('db_paths', {}).get('micro_msg', '')
    if not mic_path or not os.path.exists(mic_path):
        return info

    conn = None
    try:
        connection_ok = False
        db_key = _get_db_key_for_path(mic_path)
        if db_key:
            try:
                from pysqlcipher3 import dbapi2 as sqlcipher
                conn = sqlcipher.connect(mic_path)
                conn.execute(f"PRAGMA key = \"x'{db_key}'\";")
                conn.execute("SELECT count(*) FROM sqlite_master;")
                connection_ok = True
            except Exception:
                if conn:
                    try: conn.close()
                    except: pass
                conn = None

        if not connection_ok and conn is None:
            import sqlite3
            try:
                conn = sqlite3.connect(f"file:{mic_path}?mode=ro", uri=True)
                conn.execute("SELECT count(*) FROM sqlite_master;")
                connection_ok = True
            except Exception:
                if conn:
                    try: conn.close()
                    except: pass
                conn = None
                account['db_encrypted'] = True

        if not connection_ok or conn is None:
            return info

        account['db_encrypted'] = False

        is_xwechat = False
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(Contact)").fetchall()]
            cols_lower = [c.lower() for c in cols]
            # xwechat: 有 nick_name（带下划线小写）或 local_type（Windows 无此列）
            if 'nick_name' in cols_lower or 'local_type' in cols_lower:
                is_xwechat = True
        except Exception:
            pass

        col_user = 'username' if is_xwechat else 'UserName'
        col_nick = 'nick_name' if is_xwechat else 'NickName'
        col_alias = 'alias' if is_xwechat else 'Alias'
        col_remark = 'remark' if is_xwechat else 'Remark'

        account_wxid_clean = _extract_display_name_from_dir(account['wxid'])

        # 策略1: 精确匹配
        try:
            cur = conn.execute(
                f"SELECT {col_user}, {col_nick}, {col_alias}, {col_remark} FROM Contact WHERE {col_user} = ?",
                (account_wxid_clean,))
            row = cur.fetchone()
            if row:
                info['wxid'] = row[0] or ''
                info['nickname'] = row[1] or row[2] or ''
                info['alias'] = row[2] or ''
        except Exception:
            pass

        # 策略2: 模糊搜索 wxid_ 用户
        if not info['nickname']:
            try:
                cur = conn.execute(
                    f"SELECT {col_user}, {col_nick}, {col_alias} FROM Contact "
                    f"WHERE {col_nick} != '' AND {col_user} NOT LIKE '%@chatroom' "
                    f"AND {col_user} LIKE 'wxid_%' LIMIT 10")
                rows = cur.fetchall()
                for row in rows:
                    username = row[0] or ''
                    nickname = row[1] or ''
                    clean = _extract_display_name_from_dir(account['wxid'])
                    if username == clean or username in clean or clean in username:
                        info['nickname'] = nickname
                        break
                if not info['nickname'] and rows:
                    info['nickname'] = rows[0][1] or ''
            except Exception:
                pass

        # 策略3: account 表
        if not info['nickname']:
            try:
                cur = conn.execute("SELECT name FROM account LIMIT 1")
                row = cur.fetchone()
                if row and row[0]:
                    info['nickname'] = row[0]
            except Exception:
                pass

        # 策略4: 任意非 chatroom 用户
        if not info['nickname']:
            try:
                cur = conn.execute(
                    f"SELECT {col_nick} FROM Contact "
                    f"WHERE {col_nick} != '' AND {col_user} NOT LIKE '%@chatroom' LIMIT 1")
                row = cur.fetchone()
                if row and row[0]:
                    info['nickname'] = row[0]
            except Exception:
                pass

        # 获取头像
        wx_dir = account.get('wx_dir', '')
        if wx_dir:
            avatar_dir = os.path.join(wx_dir, 'avatar')
            if os.path.isdir(avatar_dir):
                for f in sorted(os.listdir(avatar_dir)):
                    if f.lower().endswith(('.png', '.jpg', '.jpeg')):
                        info['avatar_path'] = os.path.join(avatar_dir, f)
                        break
            if not info['avatar_path']:
                for root, dirs, files in os.walk(wx_dir, followlinks=False):
                    for f in files:
                        fl = f.lower()
                        if ('_hd' in f or 'head' in f) and fl.endswith(('.png', '.jpg', '.jpeg')):
                            info['avatar_path'] = os.path.join(root, f)
                            break
                    if info['avatar_path']:
                        break
            if not info['avatar_path']:
                for root, dirs, files in os.walk(wx_dir, followlinks=False):
                    for f in files:
                        if f.lower().endswith(('.png', '.jpg', '.jpeg')):
                            info['avatar_path'] = os.path.join(root, f)
                            break
                    if info['avatar_path']:
                        break

    except Exception as e:
        print(f"[MemoTrace] 读取账号 {account['wxid']} 昵称失败: {e}")
    finally:
        if conn:
            try: conn.close()
            except: pass

    return info


_PHONE_CACHE = {'key': None, 'value': '', 'time': 0}


def _extract_phone_from_profile(wxid, alias):
    """从当前账号的微信进程内存 profile 提取绑定手机号。

    xwechat 的 Contact 表没有 Phone 列，配置/登录文件里的手机号也是加密的。
    可靠的来源是运行中的微信进程内存：账号 profile 中 wxid 与微信号(alias)
    相邻出现，alias 之后约 40 字节是绑定手机号，紧随其后是国家码 CN 和设备信息。
    聊天记录里的联系人号码不具备这个结构（它们附近不会有本账号 alias），
    因此不会再把联系人手机号误当成自己的。

    wxid / alias 都取自当前账号的数据库，切换账号后自动跟随当前账号。
    找不到该结构时返回空串——宁可不显示，也不展示猜测的号码。
    """
    if not wxid or not alias:
        return ''
    base_wxid = wxid
    if '_' in wxid:
        tail = wxid.rsplit('_', 1)[-1]
        if 4 <= len(tail) <= 8 and tail.isalnum():
            base_wxid = wxid.rsplit('_', 1)[0]
    wxid_b = base_wxid.encode('utf-8')
    alias_b = alias.encode('utf-8')
    phone_re = re.compile(rb'1(?:3\d|4[5-9]|5[0-35-9]|6[5-7]|7[0-8]|8\d|9\d)\d{8}')
    found = {}
    try:
        import glob
        for comm in glob.glob('/proc/[0-9]*/comm'):
            try:
                if open(comm).read().strip() not in ('wechat', 'WeChat'):
                    continue
                pid = int(comm.split('/')[2])
            except Exception:
                continue
            regions = []
            try:
                with open('/proc/%d/maps' % pid) as f:
                    for line in f:
                        p = line.split()
                        if len(p) < 2 or 'r' not in p[1]:
                            continue
                        a, b = p[0].split('-')
                        regions.append((int(a, 16), int(b, 16), '[heap]' in line))
            except Exception:
                continue
            try:
                mem = open('/proc/%d/mem' % pid, 'rb', buffering=0)
            except Exception:
                continue
            with mem:
                for start, end, is_heap in regions:
                    size = end - start
                    if size <= 0 or size > 200 * 1024 * 1024:
                        continue
                    try:
                        mem.seek(start)
                        data = mem.read(size)
                    except Exception:
                        continue
                    idx = 0
                    while True:
                        pos = data.find(alias_b, idx)
                        if pos == -1:
                            break
                        idx = pos + 1
                        lo = max(0, pos - 100)
                        hi = min(len(data), pos + 160)
                        window = data[lo:hi]
                        # profile 结构必须同时出现本账号 wxid，聊天/网络数据不满足
                        if window.find(wxid_b) == -1:
                            continue
                        after = window[pos - lo + len(alias_b):]
                        m = phone_re.search(after)
                        if not m or m.start() > 80:
                            continue
                        ph = m.group().decode()
                        score = (2 if is_heap else 1, 80 - m.start())
                        if ph not in found or score > found[ph]:
                            found[ph] = score
        if not found:
            return ''
        # 只认 heap 中的 profile 命中；非 heap 的零散匹配一律不采信
        heap_hits = {ph: s for ph, s in found.items() if s[0] == 2}
        if not heap_hits:
            return ''
        return max(heap_hits, key=lambda p: heap_hits[p])
    except Exception:
        return ''


def _get_self_phone():
    """动态获取当前账号绑定手机号（按 wxid+alias 缓存，换号自动失效）。"""
    wxid = gv.WX_INFO.get('wxid', '') or ''
    alias = gv.WX_INFO.get('alias', '') or ''
    key = (wxid, alias)
    now = time.time()
    if _PHONE_CACHE['key'] == key and now - _PHONE_CACHE['time'] < 300:
        return _PHONE_CACHE['value']
    value = _extract_phone_from_profile(wxid, alias)
    _PHONE_CACHE.update({'key': key, 'value': value, 'time': now})
    return value


def _contact_phone_set():
    """联系人资料里出现的手机号（他人号码），用于排除内存扫描误命中。"""
    import sqlite3
    phones = set()
    path = gv.DB_PATHS.get('micro_msg') or gv.SOURCE_DB_PATHS.get('micro_msg') or ''
    if not path or not os.path.isfile(path):
        return phones
    try:
        conn = sqlite3.connect('file:%s?mode=ro' % path, uri=True)
        for row in conn.execute('SELECT remark, nick_name, alias, description, extra_buffer FROM contact'):
            blob = b''
            for v in row:
                if isinstance(v, bytes):
                    blob += v
                elif v:
                    blob += str(v).encode('utf-8', errors='replace')
            phones.update(m.group().decode() for m in re.finditer(rb'1[3-9]\d{9}', blob))
        conn.close()
    except Exception:
        pass
    return phones


def _extract_phone_from_wechat_memory(wxid):
    """从运行中的微信进程内存提取绑定手机号（不依赖数据库解密）

    以 wxid 为锚点在进程内存中定位账号 profile 区域（xwechat 的 Contact 表无 Phone 列，
    且 alias 可能出现在聊天记录中命中他人手机号，故直接用 wxid 作为更可靠的锚点）。

    目录名格式为 wxid_xxx_HASH，但进程内存中存储的是 wxid_xxx（无 hash 后缀），
    因此以去后缀的 base wxid 作为搜索锚点，取其附近的中国大陆手机号；
    低地址(heap)匹配优先、多数投票兜底。微信未运行时返回空串。
    """
    if not wxid:
        return ''
    try:
        import glob, re, os, sqlite3
        # 目录名 wxid_<id>_<hash>，内存中是 wxid_<id>，剥离尾部 hash 后缀
        base_wxid = wxid
        if '_' in wxid:
            last_seg = wxid.rsplit('_', 1)[-1]
            if len(last_seg) >= 4 and len(last_seg) <= 8 and last_seg.isalnum():
                base_wxid = wxid.rsplit('_', 1)[0]
        target = base_wxid.encode()
        phone_re = re.compile(rb'1(?:3\d|4[5-9]|5[0-35-9]|6[5-7]|7[0-8]|8\d|9\d)\d{8}')
        # 简体中文 UTF-8 范围：E4-E9 开头
        chinese_re = re.compile(rb'[\xe4-\xe9][\x80-\xbf]{2,}')
        # 加权投票：距离越近权重越高（profile protobuf 中手机号距 wxid 约 50-80 字节）
        weighted = {}
        min_dist = {}
        for comm in glob.glob('/proc/[0-9]*/comm'):
            try:
                if open(comm).read().strip() not in ('wechat', 'WeChat'):
                    continue
                pid = int(comm.split('/')[2])
            except Exception:
                continue
            regs = []
            try:
                with open(f'/proc/{pid}/maps') as f:
                    for line in f:
                        parts = line.split()
                        if len(parts) < 2 or 'r' not in parts[1]:
                            continue
                        a, b = parts[0].split('-')
                        regs.append((int(a, 16), int(b, 16)))
            except Exception:
                continue
            try:
                with open(f'/proc/{pid}/mem', 'rb', buffering=0) as mem:
                    for s, e in regs:
                        sz = e - s
                        if sz <= 0 or sz > 200 * 1024 * 1024:
                            continue
                        try:
                            mem.seek(s)
                            data = mem.read(sz)
                        except Exception:
                            continue
                        idx = 0
                        while True:
                            pos = data.find(target, idx)
                            if pos == -1:
                                break
                            idx = pos + 1
                            # 窄窗口匹配 profile protobuf，排除聊天列表噪音
                            lo = max(0, pos - 32)
                            hi = min(len(data), pos + 128)
                            window = data[lo:hi]
                            phones = phone_re.findall(window)
                            if not phones:
                                continue
                            # 取距离 wxid 最近的手机号，且要求 wxid 与手机号之间有中文名
                            best_ph = None
                            best_dist = 99999
                            for m in phone_re.finditer(window):
                                ph = m.group().decode()
                                ph_start = m.start()
                                dist = abs(ph_start - (pos - lo))
                                # 检查 wxid 到手机号之间是否有中文名（过滤纯数字聊天数据）
                                gap = window[min(pos - lo + len(target), ph_start):max(pos - lo + len(target), ph_start)]
                                has_name = bool(chinese_re.search(gap))
                                if has_name and dist < best_dist:
                                    best_ph = ph
                                    best_dist = dist
                            if best_ph:
                                weight = max(1, 200 - best_dist)
                                weighted[best_ph] = weighted.get(best_ph, 0) + weight
                                # 同时记录最小距离，用于后续近距离优先过滤
                                if best_ph not in min_dist or best_dist < min_dist[best_ph]:
                                    min_dist[best_ph] = best_dist
            except Exception:
                continue
        if weighted:
            # 排除联系人资料里出现的号码（如备注/昵称里的他人手机号），避免把别人号码当成自己的
            known_contact_phones = _contact_phone_set()
            weighted = {ph: w for ph, w in weighted.items() if ph not in known_contact_phones}
            if not weighted:
                return ''
            # 优先近距离候选（profile 区域中手机号距 wxid 约 50-80 字节，
            # 聊天记录中的手机号通常更远或出现次数多但距离分散）
            close_candidates = {ph: w for ph, w in weighted.items() if min_dist.get(ph, 999) <= 65}
            if close_candidates:
                return max(close_candidates, key=close_candidates.get)
            return max(weighted, key=weighted.get)
    except Exception:
        pass
    return ''


def _load_all_account_nicknames():
    """为所有已发现的账号尝试读取昵称"""
    for acc in gv.WX_ACCOUNTS:
        info = _load_wx_user_info_for_account(acc)
        acc['nickname'] = info['nickname'] or ''
        acc['avatar_path'] = info['avatar_path'] or ''
        acc['alias'] = info['alias'] or ''
        acc['wxid_raw'] = info['wxid'] or ''

    if gv.WX_ACCOUNTS:
        first = gv.WX_ACCOUNTS[0]
        gv.WX_INFO['nickname'] = first['nickname'] or _extract_display_name_from_dir(first['wxid'])
        gv.WX_INFO['avatar_path'] = first['avatar_path']
        gv.WX_INFO['alias'] = first.get('alias') or ''

    # xwechat Contact 表无 Phone 列，从当前账号的进程内存 profile 提取
    gv.WX_INFO['phone'] = _get_self_phone()


def _load_wx_user_info():
    """从原始数据库读取微信用户信息（仅查询，不修改）"""
    info = {'nickname': '', 'avatar_path': '', 'alias': '', 'wxid': ''}

    mic_path = gv.SOURCE_DB_PATHS.get('micro_msg', '')
    if not mic_path or not os.path.exists(mic_path):
        return info

    conn = None
    try:
        connection_ok = False
        db_key = _get_db_key_for_path(mic_path)
        if db_key:
            try:
                from pysqlcipher3 import dbapi2 as sqlcipher
                conn = sqlcipher.connect(mic_path)
                conn.execute(f"PRAGMA key = \"x'{db_key}'\";")
                conn.execute("SELECT count(*) FROM sqlite_master;")
                connection_ok = True
            except Exception:
                if conn:
                    try: conn.close()
                    except: pass
                conn = None

        if not connection_ok and conn is None:
            import sqlite3
            try:
                conn = sqlite3.connect(f"file:{mic_path}?mode=ro", uri=True)
                conn.execute("SELECT count(*) FROM sqlite_master;")
                connection_ok = True
            except Exception:
                if conn:
                    try: conn.close()
                    except: pass
                conn = None

        if not connection_ok or conn is None:
            return info

        is_xwechat = False
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(Contact)").fetchall()]
            cols_lower = [c.lower() for c in cols]
            # xwechat: 有 nick_name（带下划线小写）或 local_type（Windows 无此列）
            if 'nick_name' in cols_lower or 'local_type' in cols_lower:
                is_xwechat = True
        except Exception:
            pass
        col_user = 'username' if is_xwechat else 'UserName'
        col_nick = 'nick_name' if is_xwechat else 'NickName'
        col_alias = 'alias' if is_xwechat else 'Alias'

        my_wxid = _extract_display_name_from_dir(gv.SOURCE_DB_PATHS.get('wxid', ''))

        # 策略1: 精确匹配
        if my_wxid:
            try:
                cur = conn.execute(
                    f"SELECT {col_user}, {col_nick}, {col_alias} FROM Contact WHERE {col_user} = ?",
                    (my_wxid,))
                row = cur.fetchone()
                if row:
                    info['wxid'] = row[0] or ''
                    info['nickname'] = row[1] or row[2] or ''
                    info['alias'] = row[2] or ''
            except Exception:
                pass

        # 策略2: 搜索 wxid_ 用户
        if not info['nickname']:
            try:
                cur = conn.execute(
                    f"SELECT {col_user}, {col_nick}, {col_alias} FROM Contact "
                    f"WHERE {col_nick} != '' AND {col_user} LIKE 'wxid_%' "
                    f"ORDER BY {col_user} LIMIT 10")
                rows = cur.fetchall()
                for row in rows:
                    username = row[0] or ''
                    if my_wxid and my_wxid in username:
                        info['nickname'] = row[1] or row[2] or ''
                        break
                if not info['nickname'] and rows:
                    info['nickname'] = rows[0][1] or rows[0][2] or ''
            except Exception:
                pass

        # fallback: account 表
        if not info['nickname']:
            try:
                cur = conn.execute("SELECT name FROM account LIMIT 1")
                row = cur.fetchone()
                if row and row[0]:
                    info['nickname'] = row[0]
            except Exception:
                pass

        # 获取头像
        wx_dir = gv.SOURCE_DB_PATHS.get('wx_dir', '')
        if wx_dir:
            avatar_dir = os.path.join(wx_dir, 'avatar')
            if os.path.isdir(avatar_dir):
                for f in sorted(os.listdir(avatar_dir)):
                    if f.endswith('.png') or f.endswith('.jpg'):
                        info['avatar_path'] = os.path.join(avatar_dir, f)
                        break
        if not info['avatar_path'] and wx_dir:
            for root, dirs, files in os.walk(wx_dir, followlinks=False):
                for f in files:
                    if '_hd' in f and (f.endswith('.png') or f.endswith('.jpg')):
                        info['avatar_path'] = os.path.join(root, f)
                        break
                if info['avatar_path']:
                    break

    except Exception as e:
        print(f"[MemoTrace] 读取用户信息失败: {e}")
    finally:
        if conn:
            try: conn.close()
            except: pass

    gv.WX_INFO['nickname'] = info['nickname'] or gv.WX_INFO['wxid']
    gv.WX_INFO['avatar_path'] = info['avatar_path']
    gv.WX_INFO['alias'] = info.get('alias') or ''
    return info


def find_db_paths():
    """始终返回微信原始数据库路径（直读，不复制）"""
    paths = {'msg': '', 'micro_msg': '', 'hard_link': '', 'media_msg': '', 'misc': ''}
    for key in ['msg', 'micro_msg', 'hard_link', 'media_msg']:
        if gv.SOURCE_DB_PATHS.get(key):
            paths[key] = gv.SOURCE_DB_PATHS[key]
    return paths


# =========================== 数据库连接 ===========================

def connect_db(path_key, db_path):
    """连接数据库，支持 SQLCipher 加密数据库

    线程安全：连接字典的读写在 db_lock 保护下进行，避免多线程并发
    创建/复用同一 C 连接对象（底层 SQLite/SQLCipher 非线程安全）。
    """
    with gv.db_lock:
        if db_path in gv.db_connections:
            return gv.db_connections[db_path]

        conn = None
        db_key = _get_db_key_for_path(db_path)
        if db_key and os.path.exists(db_path):
            try:
                from pysqlcipher3 import dbapi2 as sqlcipher
                conn = sqlcipher.connect(db_path)
                conn.execute(f"PRAGMA key = \"x'{db_key}'\";")
                try:
                    conn.execute("SELECT count(*) FROM sqlite_master;")
                    print(f"[MemoTrace] SQLCipher 解密成功: {os.path.basename(db_path)}")
                except Exception:
                    conn.close()
                    conn = None
            except Exception as e:
                print(f"[MemoTrace] pysqlcipher3 连接失败: {e}")

        if conn is None and os.path.exists(db_path):
            import sqlite3
            try:
                conn = sqlite3.connect(db_path, check_same_thread=False)
                conn.execute("SELECT count(*) FROM sqlite_master;")
                print(f"[MemoTrace] SQLite 连接成功: {os.path.basename(db_path)}")
            except sqlite3.DatabaseError:
                print(f"[MemoTrace] 数据库加密，需要解密密钥: {os.path.basename(db_path)}")
                if conn:
                    try: conn.close()
                    except: pass
                conn = None

        gv.db_connections[db_path] = conn
        return conn


# =========================== 数据库初始化 ===========================

def _db_reload_serialized(fn):
    """管理操作串行化：并发 close/init 时禁止其他线程踩到半替换的连接。"""
    import functools

    @functools.wraps(fn)
    def _wrapped(*args, **kwargs):
        with gv.db_reload_lock:
            return fn(*args, **kwargs)

    return _wrapped


@_db_reload_serialized
def init_databases():
    """初始化所有数据库连接"""
    from app.DataBase import msg_db, micro_msg_db, hard_link_db, media_msg_db, misc_db
    # 锁定义在各自模块顶层，不是 DB 实例属性
    from app.DataBase.msg import lock as msg_lock
    from app.DataBase.micro_msg import lock as mic_lock
    from app.DataBase.media_msg import lock as mm_lock
    from app.DataBase.misc import lock as ms_lock

    # ---- msg 数据库 ----
    old_msg_flag = msg_db.open_flag
    with msg_lock:
        msg_db.open_flag = False
        msg_path = gv.DB_PATHS.get('msg')
        if msg_path and os.path.exists(msg_path):
            msg_db.init_database(msg_path)
            if not msg_db.open_flag:
                conn = connect_db('msg', msg_path)
                if conn:
                    msg_db.DB = conn
                    msg_db.cursor = conn.cursor()
                    msg_db.open_flag = True
        else:
            from app.DataBase.msg import db_path as msg_default_path
            if os.path.exists(msg_default_path):
                msg_db.init_database(msg_default_path)
                if not msg_db.open_flag:
                    conn = connect_db('msg_default', msg_default_path)
                    if conn:
                        msg_db.DB = conn
                        msg_db.cursor = conn.cursor()
                        msg_db.open_flag = True

    # ---- micro_msg 数据库 ----
    with mic_lock:
        micro_msg_db.open_flag = False
        mic_path = gv.DB_PATHS.get('micro_msg')
        if mic_path and os.path.exists(mic_path):
            conn = connect_db('mic', mic_path)
            if conn:
                micro_msg_db.DB = conn
                micro_msg_db.cursor = conn.cursor()
                micro_msg_db.open_flag = True
                try:
                    cols = [r[1] for r in conn.execute("PRAGMA table_info(contact)").fetchall()]
                    micro_msg_db.is_xwechat = ('nick_name' in cols and 'NickName' not in cols)
                except Exception:
                    micro_msg_db.is_xwechat = False
                print(f"[MemoTrace] micro_msg is_xwechat={micro_msg_db.is_xwechat}")
        else:
            from app.DataBase.micro_msg import db_path as mic_default_path
            if os.path.exists(mic_default_path):
                conn = connect_db('mic_default', mic_default_path)
                if conn:
                    micro_msg_db.DB = conn
                    micro_msg_db.cursor = conn.cursor()
                    micro_msg_db.open_flag = True
                    try:
                        cols = [r[1] for r in conn.execute("PRAGMA table_info(contact)").fetchall()]
                        micro_msg_db.is_xwechat = ('nick_name' in cols and 'NickName' not in cols)
                    except Exception:
                        micro_msg_db.is_xwechat = False
                    print(f"[MemoTrace] micro_msg (default) is_xwechat={micro_msg_db.is_xwechat}")

    # ---- 名称缓存 ----
    if micro_msg_db.open_flag:
        try:
            from app.DataBase.name_cache import populate_from_contact_db
            cached_count = populate_from_contact_db(micro_msg_db)
            if cached_count > 0:
                print(f"[MemoTrace] 名称缓存已填充 {cached_count} 条记录")
        except Exception:
            pass

    # ---- hard_link ----
    hl_path = gv.DB_PATHS.get('hard_link')
    if hl_path and os.path.exists(hl_path):
        conn = connect_db('hl', hl_path)
        if conn:
            # 媒体根目录：原始 xwechat 目录（含真实 .dat/.mp4 文件）
            media_root = gv.MEDIA_ROOT or gv.SOURCE_DB_PATHS.get('wx_dir', '') \
                or gv.WX_INFO.get('db_dir', '')
            hard_link_db.attach_connection(conn, kind='both', media_root=media_root)

    # ---- media_msg ----
    with mm_lock:
        media_msg_db.open_flag = False
        mm_path = gv.DB_PATHS.get('media_msg')
        if mm_path and os.path.exists(mm_path):
            conn = connect_db('mm', mm_path)
            if conn:
                media_msg_db.DB = conn
                media_msg_db.cursor = conn.cursor()
                media_msg_db.open_flag = True
                media_msg_db._detect_schema()

    # ---- misc ----
    with ms_lock:
        misc_db.open_flag = False
        ms_path = gv.DB_PATHS.get('misc')
        if ms_path and os.path.exists(ms_path):
            conn = connect_db('ms', ms_path)
            if conn:
                misc_db.DB = conn
                misc_db.cursor = conn.cursor()
                misc_db.open_flag = True

    # ---- 图片解密密钥 ----
    try:
        from app.util import image_decrypt
        image_decrypt.ensure_keys_valid(force=True)
        if image_decrypt._KEY_CACHE['aes_key']:
            print(f"[MemoTrace] 图片 AES 密钥已加载 (source={image_decrypt._KEY_CACHE.get('source')})")
        else:
            print(f"[MemoTrace] 图片 AES 密钥未就绪（离线推导与内存抓取均失败）")
        # 自动推导 XOR 密钥
        if image_decrypt._KEY_CACHE['xor_key'] is None:
            media_root = gv.MEDIA_ROOT or gv.SOURCE_DB_PATHS.get('wx_dir', '')
            if media_root:
                attach_dir = os.path.join(media_root, 'msg', 'attach')
                if os.path.isdir(attach_dir):
                    xor = image_decrypt.auto_derive_xor_key(attach_dir)
                    if xor is not None:
                        image_decrypt.set_xor_key(xor)
        xor_k = image_decrypt.get_xor_key()
        if xor_k is not None:
            print(f"[MemoTrace] 图片 XOR 密钥: 0x{xor_k:02x}")
    except Exception as e:
        print(f"[MemoTrace] 图片密钥加载失败: {e}")

    status = {
        'msg': msg_db.open_flag,
        'micro_msg': micro_msg_db.open_flag,
        'hard_link': hard_link_db.open_flag,
    }
    print(f"[MemoTrace] 数据库状态: {status}")
    return status


# =========================== PyQt5 Mock 注入 ===========================

class QPixmapMock:
    def __init__(self, path=None):
        self.path = path or ""
    def load(self, path): self.path = path
    def loadFromData(self, data, format=None): self.data = data
    def save(self, path): pass


class IconMock:
    Default_avatar_path = ""


class QThreadMock:
    def __init__(self, parent=None):
        self.parent = parent
    def start(self): self.run()
    def run(self): pass
    def requestInterruption(self): pass
    def quit(self): pass
    def wait(self): pass
    def isRunning(self): return False
    def finished(self): return type('Signal', (), {'connect': lambda *a, **kw: None})()


def _inject_mocks():
    """注入 PyQt5 / winreg mock，使导出类可在无 Qt 环境运行"""
    mock_icon = types.ModuleType('app.ui.Icon')
    mock_icon.Icon = IconMock

    mock_qt = types.ModuleType('PyQt5.QtGui')
    mock_qt.QPixmap = QPixmapMock

    mock_qt2 = types.ModuleType('PyQt5.QtWidgets')
    mock_qt2.QWidget = type('QWidget', (), {})
    mock_qt2.QFileDialog = type('QFileDialog', (), {
        'getExistingDirectory': staticmethod(lambda *a, **k: ''),
        'getSaveFileName': staticmethod(lambda *a, **k: ('', '')),
        'getOpenFileName': staticmethod(lambda *a, **k: ('', '')),
        'getOpenFileNames': staticmethod(lambda *a, **k: ([], '')),
    })

    mock_qt3 = types.ModuleType('PyQt5.QtCore')
    mock_qt3.Qt = type('Qt', (), {'AA_EnableHighDpiScaling': True, 'AA_UseHighDpiPixmaps': True})()
    mock_qt3.pyqtSignal = lambda *a, **kw: type('Signal', (), {
        'emit': lambda *a, **kw: None, 'connect': lambda *a, **kw: None
    })()
    mock_qt3.QThread = QThreadMock
    mock_qt3.QObject = type('QObject', (), {})
    mock_qt3.QUrl = type('QUrl', (), {})

    sys.modules['PyQt5.QtGui'] = mock_qt
    sys.modules['PyQt5.QtWidgets'] = mock_qt2
    sys.modules['PyQt5.QtCore'] = mock_qt3
    sys.modules['app.ui.Icon'] = mock_icon

    # Mock winreg (Windows 注册表)
    mock_winreg = types.ModuleType('winreg')
    mock_winreg.HKEY_CURRENT_USER = 0
    mock_winreg.KEY_READ = 0
    mock_winreg.OpenKey = lambda *a, **kw: None
    mock_winreg.QueryValueEx = lambda *a, **kw: ('', 0)
    mock_winreg.CloseKey = lambda *a: None
    sys.modules['winreg'] = mock_winreg


# =========================== 统一启动入口 ===========================

def _integrity_ok(path):
    """轻量校验：解密库是否可正常打开且 PRAGMA integrity_check 通过。

    使用 immutable 模式(忽略锁与 WAL), 只反映磁盘已提交状态,
    避免与正在运行的连接共享 -wal/-shm 时产生“伪损坏”误报。"""
    if not path or not os.path.exists(path):
        return False
    try:
        import sqlite3
        c = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        cur = c.cursor()
        cur.execute('PRAGMA integrity_check')
        rows = cur.fetchall()
        c.close()
        return bool(rows) and all(r[0] == 'ok' for r in rows)
    except Exception:
        return False


def ensure_decrypted_db_healthy():
    """启动自愈：若解密库损坏，尝试从 <db>.lastgood 备份恢复。

    防止历史回退 bug 留下的损坏解密库导致总览“全部数据消失”。
    仅做只读校验 + 备份恢复，绝不接触加密源。"""
    mapping = [
        ('msg', 'message', 'message_0.db'),
        ('micro_msg', 'contact', 'contact.db'),
        ('hard_link', 'hardlink', 'hardlink.db'),
        ('media_msg', 'message', 'media_0.db'),
    ]
    wx_dir = gv.SOURCE_DB_PATHS.get('wx_dir', '')
    if not wx_dir:
        return
    dec_dir = get_decrypted_dir(wx_dir)
    if not dec_dir or not os.path.isdir(dec_dir):
        return
    for key, sub, fname in mapping:
        p = gv.SOURCE_DB_PATHS.get(key) or os.path.join(dec_dir, sub, fname)
        if not p or not os.path.exists(p):
            continue
        if _integrity_ok(p):
            continue
        lastgood = p + '.lastgood'
        print(f"[MemoTrace] 解密库疑似损坏，尝试启动自愈: {fname}")
        if os.path.exists(lastgood) and _integrity_ok(lastgood):
            try:
                shutil.copyfile(lastgood, p)
                # 清掉可能残留的 -wal/-shm, 避免陈旧 WAL 被 checkpoint 回主库再次损坏
                for suf in ('-wal', '-shm'):
                    try:
                        os.remove(p + suf)
                    except OSError:
                        pass
                print(f"[MemoTrace] 已从 .lastgood 启动自愈恢复: {fname}")
            except Exception as e:
                print(f"[MemoTrace] 启动自愈恢复失败 {fname}: {e}")
        else:
            print(f"[MemoTrace] 无可用 .lastgood 备份: {fname}（将在解密后自动修复）")


def bootstrap():
    """完整的数据库初始化流程：扫描 → 加载 → Mock → 连接 → Me 配置
    返回 (Me 实例, init_databases 状态)
    """
    # Step 1: 加载密钥
    gv.DB_KEY = load_db_key()

    # Step 2: 扫描原始数据库路径
    gv.SOURCE_DB_PATHS = _scan_source_db_paths()

    # Step 3: 处理 wxid_ 目录内的解密数据库（就地解密，避免跨目录拷贝）
    wx_dir = gv.SOURCE_DB_PATHS.get('wx_dir', '')
    if wx_dir:
        dec_dir = get_decrypted_dir(wx_dir)
        if os.path.isdir(dec_dir):
            path_mapping = {
                'msg': ('message', 'message_0.db'),
                'micro_msg': ('contact', 'contact.db'),
                'hard_link': ('hardlink', 'hardlink.db'),
                'media_msg': ('message', 'media_0.db'),
            }
            for key, (subdir, filename) in path_mapping.items():
                dec_path = os.path.join(dec_dir, subdir, filename)
                if os.path.exists(dec_path):
                    gv.SOURCE_DB_PATHS[key] = dec_path
                    print(f"[MemoTrace] 使用解密数据库: {key} -> {dec_path}")
            # 关键：wx_dir 必须保留为【原始 xwechat 目录】，因为真实媒体文件
            # (.dat / .mp4 / 缩略图) 仍在该目录下，decrypted 仅含数据库。
            # 仅将数据库路径替换为解密版本，媒体根目录用 MEDIA_ROOT 单独记录。
            gv.SOURCE_DB_PATHS['db_encrypted'] = False
            gv.MEDIA_ROOT = gv.SOURCE_DB_PATHS.get('wx_dir', '')

            for acc in gv.WX_ACCOUNTS:
                # 每个账号的解密库在各自 wx_dir/db_storage/decrypted 下，不能共用当前账号目录
                acc_dec_dir = get_decrypted_dir(acc.get('wx_dir', ''))
                for key, (subdir, filename) in path_mapping.items():
                    dec_path = os.path.join(acc_dec_dir, subdir, filename)
                    if os.path.exists(dec_path) and key in acc.get('db_paths', {}):
                        acc['db_paths'][key] = dec_path
            print(f"[MemoTrace] 已将 {len(gv.WX_ACCOUNTS)} 个账号的数据库路径更新为解密版本")
            _load_all_account_nicknames()
            print(f"[MemoTrace] 重新加载昵称: {gv.WX_INFO.get('nickname', 'N/A')}")

    # Step 3.5: 启动自愈——若解密库被历史回退 bug 损坏，尝试从 .lastgood 恢复
    ensure_decrypted_db_healthy()

    # Step 4: 读取微信用户信息
    _load_wx_user_info()

    # Step 5: 计算数据库路径
    gv.DB_PATHS = find_db_paths()

    # Step 6: 注入 Mock (PyQt5 / winreg)
    _inject_mocks()

    # Step 7: 初始化数据库连接
    gv.db_status = init_databases()

    # Step 8: 设置 Me 单例
    import app.person as person_mod
    person_mod.QPixmap = QPixmapMock
    person_mod.Icon = IconMock

    from app.person import Me
    _me = Me()
    _wx_dir = gv.SOURCE_DB_PATHS.get('wx_dir', '')
    _wxid = gv.SOURCE_DB_PATHS.get('wxid', '')
    _nickname = gv.WX_INFO.get('nickname', '')
    if _wx_dir:
        _me.wx_dir = _wx_dir
        print(f"[MemoTrace] wx_dir = {_me.wx_dir}")
    _me.name = _nickname or '我'
    _me.wxid = _wxid or ''
    _me.alias = gv.WX_INFO.get('alias', '')
    print(f"[MemoTrace] 用户: wxid={_me.wxid}, 微信号={_me.alias}, nickname={_me.name}")
    gv._me = _me

    return _me, gv.db_status
