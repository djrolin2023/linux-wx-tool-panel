# -*- coding: utf-8 -*-
"""
自动解密模块 (MemoTrace 留痕 Web 服务)

功能:
  - 从正在运行的微信(xwechat)内存提取主密钥(master key)
  - 解密各加密数据库到 data/decrypted/ 并热重载连接
  - 自动解密设置: 开关 + 间隔(数字 + 分钟/小时/天/月)持久化
  - 后台调度线程: 按间隔周期性重新解密
  - 状态: 上次解密时间 / 下次解密时间 / 失败提示

失败提示约定:
  - 微信未登录/未运行 -> "请前往 noVNC 登录 Linux 微信后重试"
  - 密钥提取失败      -> "密钥提取失败，请重新登录微信或刷新页面"
"""
import os
import sys
import json
import time
import threading
import sqlite3
import subprocess
import tempfile
import traceback
from datetime import datetime, timedelta

# 确保 scripts/ 可被导入 (extract_key_linux.py)
from app.web_ui.config import MEMOTRACE_DIR, DATA_DIR, DB_KEY_FILE, get_decrypted_dir, DECRYPTED_SUBDIR
sys.path.insert(0, MEMOTRACE_DIR)

from app.web_ui import gv
from app.web_ui.db_init import (
    init_databases, _load_wx_user_info_for_account, _get_self_phone
)

CONFIG_FILE = os.path.join(DATA_DIR, 'auto_decrypt.json')
STATE_FILE = os.path.join(DATA_DIR, 'auto_decrypt_state.json')
ALL_KEYS_JSON = os.path.join(MEMOTRACE_DIR, 'all_keys.json')

# 单位 -> 秒 (月按 30 天近似)
UNIT_SECONDS = {'minute': 60, 'hour': 3600, 'day': 86400, 'month': 2592000}
UNIT_LABEL = {'minute': '分钟', 'hour': '小时', 'day': '天', 'month': '月'}
# 各单位的取值边界 (用于前端校验 + 后端兜底)
UNIT_BOUNDS = {
    'minute': (5, 59),
    'hour': (1, 23),
    'day': (1, 30),
    'month': (1, 12),
}
VALID_UNITS = list(UNIT_BOUNDS.keys())

DEFAULT_CONFIG = {'enabled': False, 'value': 30, 'unit': 'minute'}

# 运行时状态
_state = {
    'last_decrypt_time': None,
    'last_status': None,
    'last_message': '',
    'next_decrypt_time': None,
}
_lock = threading.Lock()
_running = False
_run_thread = None
_scheduler_thread = None
_stop = False

# 解密进度（供前端模态框实时轮询）
_progress = {
    'stage': 'idle', 'stage_label': '', 'percent': 0,
    'current': 0, 'total': 0, 'detail': '',
    'started_at': None, 'elapsed': 0, 'eta': 0,
}

EXTRACT_TIMEOUT = 280  # 单次提取超时(秒)


def _set_progress(stage, label, percent=None, current=None, total=None, detail=None):
    """更新解密进度；elapsed/eta 由 get_progress() 动态计算。"""
    with _lock:
        if stage == 'start':
            _progress['started_at'] = time.time()
            _progress['stage'] = 'running'
        else:
            _progress['stage'] = stage
        _progress['stage_label'] = label
        if percent is not None:
            _progress['percent'] = round(percent, 1)
        if current is not None:
            _progress['current'] = current
        if total is not None:
            _progress['total'] = total
        if detail is not None:
            _progress['detail'] = detail


def get_progress():
    """返回当前解密进度快照（含动态计算的耗时/预计剩余）。"""
    with _lock:
        p = dict(_progress)
    st = p.get('started_at')
    if st:
        elapsed = time.time() - st
        p['elapsed'] = round(elapsed, 1)
        percent = p.get('percent') or 0
        if percent > 0 and elapsed > 0:
            p['eta'] = round(elapsed * (100 - percent) / percent, 1)
        else:
            p['eta'] = 0
    else:
        p['elapsed'] = 0
        p['eta'] = 0
    p.pop('started_at', None)
    p['running'] = _running
    # 供前端判断「这次解密是否成功」：只有成功才需要刷新页面（数据已变）
    if not _running:
        st = load_state()
        p['success'] = (st.get('last_status') == 'success')
        p['last_status'] = st.get('last_status')
        p['last_message'] = st.get('last_message')
    return p


# --------------------------------------------------------------------------
# 配置 / 状态读写
# --------------------------------------------------------------------------
def load_config():
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
    except Exception:
        cfg = dict(DEFAULT_CONFIG)
    cfg.setdefault('enabled', False)
    cfg.setdefault('value', 30)
    cfg.setdefault('unit', 'minute')
    if cfg['unit'] not in VALID_UNITS:
        cfg['unit'] = 'minute'
    lo, hi = UNIT_BOUNDS[cfg['unit']]
    cfg['value'] = max(lo, min(hi, int(cfg['value'])))
    return cfg


def save_config(cfg):
    cfg = dict(cfg)
    cfg['enabled'] = bool(cfg.get('enabled', False))
    unit = cfg.get('unit', 'minute')
    if unit not in VALID_UNITS:
        unit = 'minute'
    cfg['unit'] = unit
    lo, hi = UNIT_BOUNDS[unit]
    cfg['value'] = max(lo, min(hi, int(cfg.get('value', 30))))
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump({'enabled': cfg['enabled'], 'value': cfg['value'], 'unit': cfg['unit']},
                      f, indent=2, ensure_ascii=False)
    except Exception:
        pass
    return cfg


def load_state():
    global _state
    try:
        with open(STATE_FILE, 'r', encoding='utf-8') as f:
            s = json.load(f)
    except Exception:
        s = {}
    for k in ('last_decrypt_time', 'last_status', 'last_message', 'next_decrypt_time'):
        if k in s:
            _state[k] = s[k]
    return _state


def save_state():
    try:
        with open(STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(_state, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def is_running():
    return _running


def compute_next_time(cfg, base=None):
    """根据配置计算下次解密时间字符串(启用时); 未启用返回 None。"""
    if not cfg.get('enabled'):
        return None
    base = base or datetime.now()
    unit = cfg.get('unit', 'minute')
    val = int(cfg.get('value', 30))
    secs = UNIT_SECONDS.get(unit, 60) * val
    return (base + timedelta(seconds=secs)).strftime('%Y-%m-%d %H:%M:%S')


def _now_str():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _record(status, message, last_decrypt_time=None):
    with _lock:
        if last_decrypt_time:
            _state['last_decrypt_time'] = last_decrypt_time
        _state['last_status'] = status
        _state['last_message'] = message
        cfg = load_config()
        if status == 'success':
            _state['next_decrypt_time'] = compute_next_time(cfg)
        else:
            # 失败不改变下次计划(由调度按原间隔继续尝试)
            _state['next_decrypt_time'] = _state.get('next_decrypt_time')
        save_state()
    return {'status': status, 'message': message,
            'last_decrypt_time': _state['last_decrypt_time'],
            'next_decrypt_time': _state['next_decrypt_time'] if cfg.get('enabled') else None}


# --------------------------------------------------------------------------
# 密钥提取 / 解密
# --------------------------------------------------------------------------
def _find_wechat_pid():
    try:
        import scripts.extract_key_linux as ek
        pid = ek.find_wechat_pid()
        if pid:
            return pid
    except Exception:
        pass
    try:
        out = subprocess.check_output("pgrep -f 'wechat' | head -1", shell=True).decode().strip()
        return int(out) if out else None
    except Exception:
        return None


def _read_key():
    try:
        with open(DB_KEY_FILE, 'r', encoding='utf-8') as f:
            k = f.read().strip().lower()
        if k.startswith('0x'):
            k = k[2:]
        return k if k and len(k) == 64 else None
    except Exception:
        return None


def _raw_source_db(subdir, filename):
    """原始加密库路径(wx_dir/db_storage/...)。bootstrap 会把 SOURCE_DB_PATHS
    覆盖为解密后的明文路径, 因此校验/解密必须从原始加密库入手。"""
    wx_dir = gv.SOURCE_DB_PATHS.get('wx_dir') or getattr(gv, 'MEDIA_ROOT', '')
    if not wx_dir:
        return None
    return os.path.join(wx_dir, 'db_storage', subdir, filename)


def _verify_key(key):
    """用 HMAC 校验 master key 是否能解开源加密库(等价于 SQLCipher 校验)。
    仅支持 WeChat 4.x (SHA512/reserve=80, key 为 raw enc_key)。"""
    import hashlib
    import hmac
    import struct
    msg_src = _raw_source_db('message', 'message_0.db')
    if not msg_src or not os.path.exists(msg_src):
        msg_src = _raw_source_db('contact', 'contact.db')
    if not msg_src or not os.path.exists(msg_src):
        return False
    with open(msg_src, 'rb') as f:
        blist = f.read(4096)
    if len(blist) < 4096:
        return False
    salt = blist[:16]
    try:
        enc = bytes.fromhex(key)
    except Exception:
        return False
    # 4.x: raw key + SHA512
    if len(enc) == 32:
        mac_salt = bytes((b ^ 0x3a) for b in salt)
        mac_key = hashlib.pbkdf2_hmac('sha512', enc, mac_salt, 2, 32)
        h = hmac.new(mac_key, blist[16:4032], hashlib.sha512)
        h.update(struct.pack('<I', 1))
        if h.digest() == blist[4032:4096]:
            return True
    return False


def _do_decrypt(key, wx_dir=None, pct_from=10, pct_to=80):
    """用 per-db 密钥解密 db_storage 下所有 .db 到 wxid_ 目录内的 decrypted/
    (保持与 bootstrap 一致的子目录结构, 覆盖明文库)。

    WeChat 4.x 每个库有独立 enc_key, 因此优先从 all_keys.json 按 salt 查表;
    查不到的(如 fts 索引)直接复制原文。key 参数作为兜底。"""
    from app.decrypt.decrypt import decrypt
    import shutil
    if not wx_dir:
        wx_dir = gv.SOURCE_DB_PATHS.get('wx_dir') or getattr(gv, 'MEDIA_ROOT', '')
    if not wx_dir:
        raise Exception('未找到微信目录')
    root = os.path.join(wx_dir, 'db_storage')
    if not os.path.isdir(root):
        raise Exception('源数据库目录不存在: %s' % root)
    dec_dir = get_decrypted_dir(wx_dir)
    os.makedirs(dec_dir, exist_ok=True)

    # 加载 per-db 密钥表: salt_hex -> enc_key
    salt_to_key = {}
    try:
        ak = json.load(open(ALL_KEYS_JSON, 'r', encoding='utf-8'))
        for _rel, info in ak.items():
            if isinstance(info, dict) and info.get('salt') and info.get('enc_key'):
                salt_to_key[info['salt']] = info['enc_key']
    except Exception:
        pass

    def _db_ok(path):
        """解密后校验: 用 PRAGMA integrity_check 检测 schema 损坏(malformed database schema)"""
        try:
            c = sqlite3.connect(path)
            cur = c.cursor()
            cur.execute('PRAGMA integrity_check')
            rows = cur.fetchall()
            c.close()
            if rows and rows[0][0] != 'ok':
                return False
            return True
        except Exception:
            return False

    def _clean_wal_shm(path):
        """删除解密库旁边可能残留的 -wal/-shm(来自上一次运行)。

        否则 SQLite 在打开库时, 会把陈旧的 WAL 内容 checkpoint 回干净的主库,
        导致刚解密好的库再次变成 malformed(这是数据反复“消失”的隐藏推手之一)。"""
        for suf in ('-wal', '-shm'):
            try:
                os.remove(path + suf)
            except OSError:
                pass

    count = 0
    tmp_root = tempfile.mkdtemp(prefix='mt_dec_all_')
    # 先统计待解密 db 总数，用于进度百分比
    total_db = 0
    for _dp, _dn, _fn in os.walk(root):
        if DECRYPTED_SUBDIR in _dn:
            _dn.remove(DECRYPTED_SUBDIR)
        total_db += sum(1 for f in _fn if f.endswith('.db'))
    _set_progress('decrypt', '正在解密数据库', pct_from, 0, total_db, '准备中…')
    done_db = 0
    try:
        for dirpath, dirs, files in os.walk(root):
            # 跳过已解密输出目录，避免 decrypted/decrypted/... 无限嵌套
            if DECRYPTED_SUBDIR in dirs:
                dirs.remove(DECRYPTED_SUBDIR)
            for fn in files:
                if not fn.endswith('.db'):
                    continue
                done_db += 1
                src = os.path.join(dirpath, fn)
                rel = os.path.relpath(src, root)
                _set_progress('decrypt', '正在解密数据库',
                              pct_from + (pct_to - pct_from) * done_db / max(1, total_db),
                              done_db, total_db, rel)
                dst = os.path.join(dec_dir, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                # 关键修复: 解密到临时文件，校验通过后才原子替换 dst；
                # 绝不直接把「加密源」写进解密目录，否则会覆盖原本正常的解密库，
                # 导致点击「立即解密」后数据全部消失(本次事故的根因)。
                ok = False
                last_err = None
                tmp_out = os.path.join(tmp_root, rel.replace(os.sep, '_') + '.dec')
                for _ in range(6):
                    snap_dir = None
                    src_dec = src
                    try:
                        snap_dir = tempfile.mkdtemp(prefix='mt_dec_')
                        snap = os.path.join(snap_dir, fn)
                        # 取“文件族一致”的快照：.db 与 .db-wal/.db-shm 三者大小必须同时稳定。
                        # WAL 模式下主库仅在 checkpoint 时改动, 仅看 .db 大小不稳不足以判断一致性,
                        # 抓到写入中途的半截文件会导致解密库损坏(malformed)。家族同时稳定可大幅降低该概率。
                        snaps = [(src, snap)]
                        for ext in ('.db-wal', '.db-shm'):
                            alt = src[:-3] + ext
                            if os.path.exists(alt):
                                snaps.append((alt, os.path.join(snap_dir, fn + ext)))
                        stable = False
                        for _ in range(5):
                            for sf, sf_snap in snaps:
                                try:
                                    shutil.copyfile(sf, sf_snap)
                                except Exception:
                                    pass
                            time.sleep(0.08)
                            stable = all(
                                (not os.path.exists(sf)) or os.path.getsize(sf) == os.path.getsize(sf_snap)
                                for sf, sf_snap in snaps
                            )
                            if stable:
                                break
                        if not stable:
                            last_err = '源文件持续变化, 跳过本次(避免解密半截文件)'
                            continue
                        src_dec = snap
                    except Exception:
                        src_dec = src
                    ek = None
                    try:
                        with open(src, 'rb') as f:
                            ek_salt = f.read(16).hex()
                        ek = salt_to_key.get(ek_salt)
                    except Exception:
                        ek = None
                    try:
                        if ek:
                            decrypt(ek, src_dec, tmp_out)
                        elif key:
                            decrypt(key, src_dec, tmp_out)
                        else:
                            shutil.copyfile(src_dec, tmp_out)
                        if _db_ok(tmp_out):
                            ok = True
                            break
                        else:
                            last_err = '解密后校验失败(可能为微信写入中的半截文件)'
                    except Exception as e:
                        last_err = e
                    finally:
                        if snap_dir and os.path.isdir(snap_dir):
                            shutil.rmtree(snap_dir, ignore_errors=True)
                if ok:
                    try:
                        # 先把“当前已有的好解密库”备份为 .lastgood, 防止被新解密结果毒化
                        if os.path.exists(dst) and _db_ok(dst):
                            try:
                                shutil.copyfile(dst, dst + '.lastgood')
                                _clean_wal_shm(dst + '.lastgood')
                            except Exception:
                                pass
                        shutil.move(tmp_out, dst)
                        _clean_wal_shm(dst)
                        # 首次解密(无历史 .lastgood)也种下一份好备份
                        if not os.path.exists(dst + '.lastgood'):
                            try:
                                shutil.copyfile(dst, dst + '.lastgood')
                                _clean_wal_shm(dst + '.lastgood')
                            except Exception:
                                pass
                        print('[auto_decrypt] 解密成功: %s' % rel)
                    except Exception as e:
                        last_err = e
                        ok = False
                if not ok:
                    if os.path.exists(dst):
                        # 已有(可能是好的)解密文件，保留，绝不以加密源/坏结果覆盖
                        sys.stderr.write('[auto_decrypt] 保留原解密结果: %s (%s)\n' % (rel, last_err))
                        count += 1
                    elif os.path.exists(dst + '.lastgood') and _db_ok(dst + '.lastgood'):
                        # 没有可保留的解密库，但存在上一次的好备份，优先自愈恢复
                        try:
                            shutil.copyfile(dst + '.lastgood', dst)
                            _clean_wal_shm(dst)
                            sys.stderr.write('[auto_decrypt] 从 .lastgood 自愈恢复: %s\n' % rel)
                            count += 1
                        except Exception:
                            if last_err:
                                raise last_err
                            raise Exception('解密 %s 失败' % rel)
                    else:
                        if last_err:
                            raise last_err
                        raise Exception('解密 %s 失败' % rel)
                else:
                    count += 1
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    if count == 0:
        raise Exception('未发现任何可解密数据库')
    return count


def _do_decrypt_all(key):
    """遍历所有已发现账号，逐个解密各自 db_storage，返回解密成功的库总数。

    每个账号的密钥都来自 all_keys.json（按库 salt 匹配），所以不同账号
    可以使用各自的 enc_key；单个账号失败只记录错误，不影响其他账号。
    """
    wx_dirs = []
    for acc in (getattr(gv, 'WX_ACCOUNTS', None) or []):
        d = acc.get('wx_dir')
        if d and d not in wx_dirs:
            wx_dirs.append(d)
    active = gv.SOURCE_DB_PATHS.get('wx_dir') or getattr(gv, 'MEDIA_ROOT', '')
    if active and active not in wx_dirs:
        wx_dirs.insert(0, active)
    if not wx_dirs:
        raise Exception('未找到微信目录')

    # 预统计各账号待解密库数量，把 10%~80% 进度按库数分摊到每个账号
    counts = []
    for d in wx_dirs:
        n = 0
        root = os.path.join(d, 'db_storage')
        for _dp, _dn, _fn in os.walk(root):
            if DECRYPTED_SUBDIR in _dn:
                _dn.remove(DECRYPTED_SUBDIR)
            n += sum(1 for f in _fn if f.endswith('.db'))
        counts.append(n)
    total_all = sum(counts)
    if total_all == 0:
        raise Exception('未发现任何可解密数据库')

    total = 0
    errors = []
    acc_done = 0
    for d, n in zip(wx_dirs, counts):
        if n == 0:
            continue
        lo = 10 + 70 * acc_done / total_all
        hi = 10 + 70 * (acc_done + n) / total_all
        try:
            total += _do_decrypt(key, wx_dir=d, pct_from=lo, pct_to=hi)
        except Exception as e:
            errors.append('%s: %s' % (os.path.basename(d.rstrip('/')), e))
            sys.stderr.write('[auto_decrypt] 账号解密失败 %s: %s\n' % (d, e))
        acc_done += n
    if total == 0:
        raise Exception(errors[0] if errors else '未发现任何可解密数据库')
    return total


def _reload(key=None):
    """关闭旧连接, 用新解密的明文库热重载全局连接与昵称。"""
    if key:
        gv.DB_KEY = key
        gv.DB_KEYS['*'] = key
    # 与切号/改密钥共用重载锁，避免解密热重载时其他线程踩到半替换连接
    with gv.db_reload_lock:
        try:
            with gv.db_lock:
                for name, conn in list(getattr(gv, 'db_connections', {}).items()):
                    try:
                        conn.close()
                    except Exception:
                        pass
                gv.db_connections = {}
        except Exception:
            pass
        gv.db_status = init_databases()
    # 重载当前账号昵称
    try:
        if gv.WX_ACCOUNTS:
            info = _load_wx_user_info_for_account(gv.WX_ACCOUNTS[gv.ACTIVE_ACCOUNT_INDEX])
            if info.get('nickname'):
                gv.WX_INFO['nickname'] = info['nickname']
                if gv._me:
                    gv._me.name = info['nickname']
    except Exception:
        pass
    # 重载当前账号绑定手机号（按 wxid+alias 从进程内存 profile 动态提取）
    try:
        gv.WX_INFO['phone'] = _get_self_phone()
    except Exception:
        pass
    # 解密后数据库内容变了，首页统计/词云缓存必须失效
    try:
        from app.web_ui.routes_pages import invalidate_overview_caches
        invalidate_overview_caches()
    except Exception:
        pass


def decrypt_now():
    """执行一次完整的解密流程。返回状态字典。"""
    _set_progress('start', '正在查找微信进程', 2)
    pid = _find_wechat_pid()
    if not pid:
        _set_progress('error', '未找到微信进程')
        return _record('not_logged_in', '请前往 noVNC 登录 Linux 微信后重试')

    # 运行仓库自带的内存密钥提取脚本
    _set_progress('key', '正在从微信内存提取密钥', 8, detail='extract_key_linux.py')
    script = os.path.join(MEMOTRACE_DIR, 'scripts', 'extract_key_linux.py')
    ts = _now_str()
    try:
        proc = subprocess.run(
            [sys.executable, script, '--save'],
            capture_output=True, text=True, timeout=EXTRACT_TIMEOUT,
            cwd=MEMOTRACE_DIR)
        out = (proc.stdout or '') + (proc.stderr or '')
    except subprocess.TimeoutExpired:
        _set_progress('error', '密钥提取超时')
        return _record('key_extract_failed', '密钥提取超时，请重新登录微信或刷新页面')
    except Exception as e:
        _set_progress('error', '密钥提取失败')
        return _record('key_extract_failed', '密钥提取失败：%s' % e)

    key = _read_key()
    if not key or not _verify_key(key):
        _set_progress('error', '密钥校验失败')
        return _record('key_extract_failed', '密钥提取失败，请重新登录微信或刷新页面')
    _set_progress('key', '密钥提取完成', 20, detail='密钥校验通过')

    try:
        n = _do_decrypt_all(key)
    except Exception as e:
        _set_progress('error', '解密失败')
        return _record('decrypt_failed', '解密失败：%s' % e)

    _set_progress('reload', '正在重载数据库连接', 85, detail='%d 个数据库已解密' % n)
    try:
        _reload(key)
    except Exception as e:
        _set_progress('error', '连接重载失败')
        return _record('reload_failed', '连接重载失败：%s' % e)

    # 解密成功后, 后台持久化三类产物(消息 JSON / 媒体 / 聊天 HTML),
    # 使后续查看/导出直接读缓存, 不再现场重算。不阻塞本次响应。
    try:
        from app.web_ui.persist_cache import rebuild_all_cache
        rebuild_all_cache()
    except Exception:
        pass

    # 解密时顺带预生成总览统计+词云（本来就在跑重活），存盘供未解密期间秒开读取。
    _set_progress('cache', '正在预生成总览统计与词云（后台）', 92, detail='约需 1 分钟，完成后首页秒开')
    try:
        from app.web_ui import overview_cache
        overview_cache.invalidate()
        overview_cache.build_async()
    except Exception:
        pass

    _set_progress('done', '解密完成', 100, detail='%d 个数据库已更新' % n)
    return _record('success', '解密成功（%d 个数据库已更新）' % n, last_decrypt_time=ts)


# --------------------------------------------------------------------------
# 后台任务 / 调度
# --------------------------------------------------------------------------
def trigger_decrypt():
    """后台触发一次解密(避免阻塞请求线程)。已在运行时返回 False。"""
    global _running, _run_thread
    if _running:
        return False
    _running = True
    _run_thread = threading.Thread(target=_decrypt_worker, daemon=True)
    _run_thread.start()
    return True


def _decrypt_worker():
    global _running
    try:
        decrypt_now()
    except Exception:
        traceback.print_exc()
    finally:
        _running = False


def _scheduler_loop():
    while not _stop:
        time.sleep(15)
        try:
            cfg = load_config()
            if not cfg.get('enabled'):
                continue
            st = load_state()
            nxt = st.get('next_decrypt_time')
            now = datetime.now()
            if nxt:
                try:
                    nxt_dt = datetime.strptime(nxt, '%Y-%m-%d %H:%M:%S')
                except Exception:
                    nxt_dt = None
                if nxt_dt and now < nxt_dt:
                    continue
            # 到点 -> 后台触发(若空闲)
            trigger_decrypt()
        except Exception:
            traceback.print_exc()


def start_scheduler():
    global _scheduler_thread, _stop
    load_state()
    _stop = False
    if _scheduler_thread is None or not _scheduler_thread.is_alive():
        _scheduler_thread = threading.Thread(target=_scheduler_loop, daemon=True)
        _scheduler_thread.start()


# --------------------------------------------------------------------------
# Flask 蓝图 (路由: /api/auto_decrypt, /api/auto_decrypt/decrypt_now)
# --------------------------------------------------------------------------
from flask import Blueprint, jsonify, request

auto_decrypt_bp = Blueprint('auto_decrypt', __name__)


@auto_decrypt_bp.route('/api/auto_decrypt', methods=['GET'])
def get_cfg():
    cfg = load_config()
    st = load_state()
    return jsonify({
        'config': cfg,
        'running': is_running(),
        'last_decrypt_time': st.get('last_decrypt_time'),
        'last_status': st.get('last_status'),
        'last_message': st.get('last_message'),
        'next_decrypt_time': st.get('next_decrypt_time') if cfg.get('enabled') else None,
        'unit_bounds': UNIT_BOUNDS,
        'unit_label': UNIT_LABEL,
    })


@auto_decrypt_bp.route('/api/auto_decrypt', methods=['POST'])
def post_cfg():
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    cfg['enabled'] = bool(data.get('enabled', cfg['enabled']))
    unit = data.get('unit', cfg['unit'])
    if unit not in VALID_UNITS:
        unit = cfg['unit']
    cfg['unit'] = unit
    cfg['value'] = int(data.get('value', cfg['value']))
    cfg = save_config(cfg)

    if cfg['enabled']:
        # 启用后立即可触发一次解密(后台)
        trigger_decrypt()
        st = load_state()
        return jsonify({
            'config': cfg,
            'running': is_running(),
            'last_decrypt_time': st.get('last_decrypt_time'),
            'last_status': st.get('last_status'),
            'last_message': st.get('last_message'),
            'next_decrypt_time': st.get('next_decrypt_time'),
        })
    else:
        with _lock:
            _state['next_decrypt_time'] = None
            save_state()
        return jsonify({
            'config': cfg,
            'running': is_running(),
            'last_decrypt_time': _state.get('last_decrypt_time'),
            'last_status': _state.get('last_status'),
            'last_message': _state.get('last_message'),
            'next_decrypt_time': None,
        })


@auto_decrypt_bp.route('/api/auto_decrypt/progress')
def progress():
    """解密进度（供前端模态框轮询）。"""
    return jsonify(get_progress())


@auto_decrypt_bp.route('/api/auto_decrypt/decrypt_now', methods=['POST'])
def manual():
    started = trigger_decrypt()
    st = load_state()
    cfg = load_config()
    return jsonify({
        'started': started,
        'running': is_running(),
        'last_decrypt_time': st.get('last_decrypt_time'),
        'last_status': st.get('last_status'),
        'last_message': st.get('last_message'),
        'next_decrypt_time': st.get('next_decrypt_time') if cfg.get('enabled') else None,
    })
