#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 路径常量
"""
import os

from app.locate_wechat import (
    locate_memotrace_dir,
    locate_xwechat_parent,
    locate_log_dir,
)

# ---- 基础路径（运行时动态探测，不写死） ----
MEMOTRACE_DIR = locate_memotrace_dir()
WECHAT_FILES = locate_xwechat_parent()
DATA_DIR = os.path.join(MEMOTRACE_DIR, "data")
LOG_DIR = locate_log_dir()
PORT = 8091

# ---- 数据库密钥 ----
DB_KEY_FILE = os.path.join(MEMOTRACE_DIR, "db_key.txt")

# ---- 解密数据库（运行时根据 wx_dir 动态计算，此处仅作旧代码兼容） ----
DECRYPTED_DIR = os.path.join(MEMOTRACE_DIR, "data", "decrypted")
DECRYPTED_SUBDIR = "decrypted"

def get_decrypted_dir(wx_dir):
    """返回 wxid_* 目录下的解密子目录（db_storage/decrypted）"""
    return os.path.join(wx_dir, "db_storage", DECRYPTED_SUBDIR)

# ---- 导出目录 ----
EXPORT_DIR = os.path.join(MEMOTRACE_DIR, "exports")
