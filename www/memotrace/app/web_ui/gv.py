#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 全局可变状态
所有模块通过 `import app.web_ui.gv as gv` 访问共享状态
"""

# ---- 数据库密钥 ----
DB_KEYS = {}   # {db_basename: enc_key_hex}
DB_KEY = None  # 主密钥（兼容旧单密钥模式）

# ---- 微信用户信息 ----
WX_INFO = {
    'wxid': '', 'nickname': '', 'alias': '', 'avatar_path': '', 'phone': '',
    'db_dir': '', 'xwechat_dir': '',
}

# ---- 多账号 ----
WX_ACCOUNTS = []          # [{wxid, display_name, nickname, db_paths, ...}, ...]
ACTIVE_ACCOUNT_INDEX = 0

# ---- 原始数据库路径（模块导入时由 db_init 填充）----
SOURCE_DB_PATHS = {
    'msg': '', 'micro_msg': '', 'hard_link': '', 'media_msg': '',
    'wxid': '', 'wx_dir': '',
}

# ---- find_db_paths() 返回值 ----
DB_PATHS = {
    'msg': '', 'micro_msg': '', 'hard_link': '', 'media_msg': '', 'misc': '',
}

# ---- 数据库连接缓存 ----
db_connections = {}  # {db_path: connection}

# ---- 数据库连接全局锁 ----
# 底层 SQLite/SQLCipher 的 C 连接对象不是线程安全的，即使 check_same_thread=False
# 也不能被多个线程同时使用。多线程(Flask threaded=True)下，任意"取连接→执行查询"
# 的临界区都必须串行化，否则会触发原生层 SEGV 崩溃。
# 用一把全局锁让同一时刻只有一个线程能操作数据库，既保证并发请求可并行进入
# (静态资源/计算不阻塞)，又避免共享 C 连接被并发访问。
import threading
db_lock = threading.Lock()

# 管理操作（切号/改密钥/解密热重载）专用重入锁。
# close_db() → 清空连接缓存 → init_databases() 必须整体原子化；否则其他线程的
# 查询会碰到已关闭或半替换的 C 连接，触发 _sqlite3 原生层 SEGV。
# init_databases() 入口也会获取本锁，故调用方嵌套获取是安全的。
db_reload_lock = threading.RLock()

# ---- 媒体文件根目录（原始 xwechat 目录，真实 .dat/.mp4 文件所在）----
# 注意：data/decrypted 仅包含已解密的数据库，真实媒体文件仍在
# 原始 xwechat 目录（如 files/xwechat_files/wxid_xxx/msg/attach/...）。
MEDIA_ROOT = ''

# ---- init_databases() 返回值 ----
db_status = {}

# ---- Me 单例（在 db_init 中设置）----
_me = None
