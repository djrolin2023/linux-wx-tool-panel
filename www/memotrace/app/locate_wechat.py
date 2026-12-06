#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
运行时探测模块：从微信进程 / 环境变量 / 约定路径 动态定位关键目录。

设计原则：
- 账号相关值（微信号 / 手机号 / 微信ID / 具体数据库目录）一律在运行时
  从目录、数据库或进程内存获取，绝不在代码中硬编码。
- 存储根目录 /wechat/files 仅作为兜底“约定值”，优先从微信进程探测真实
  数据目录；因此即便以后在微信“设置→文件管理”里改了存储位置，探测逻辑
  仍能自动跟随，无需改代码。

本模块仅依赖标准库，无任何 app 内部依赖（刻意放在 app/ 根下，避免触发
app.util 包内的 PyQt5 导入），可被 standalone 脚本安全导入。
"""
import os
import re

# 兜底约定值：存储根目录（xwechat_files 的父目录）
CONVENTION_FILES_ROOT = '/wechat/files'

# 微信进程名（comm）候选
_WECHAT_COMMS = ('wechat', 'WeChat', 'xwechat')


def find_wechat_pids():
    """扫描 /proc 查找微信进程 PID（兼容 wechat/WeChat/xwechat）"""
    pids = []
    try:
        for pid_dir in os.listdir('/proc'):
            if not pid_dir.isdigit():
                continue
            try:
                with open('/proc/%s/comm' % pid_dir) as f:
                    comm = f.read().strip()
            except (IOError, PermissionError):
                comm = ''
            if comm in _WECHAT_COMMS:
                pids.append(int(pid_dir))
    except (IOError, PermissionError):
        pass
    return pids


def _parent_named(path, name):
    """沿 path 向上回溯，返回 basename == name 的那一级目录；找不到返回 None"""
    path = path.rstrip('/')
    while path and path != '/':
        if os.path.basename(path) == name:
            return path
        path = os.path.dirname(path)
    return None


def _xwechat_from_maps(pid):
    """从 /proc/PID/maps 解析出含 xwechat_files 的真实数据目录"""
    try:
        with open('/proc/%d/maps' % pid) as f:
            for line in f:
                m = re.search(r'(\S*xwechat_files\S*)', line)
                if m:
                    d = _parent_named(m.group(1), 'xwechat_files')
                    if d:
                        return d
    except (IOError, PermissionError):
        return None
    return None


def _xwechat_from_cwd(pid):
    """从 /proc/PID/cwd 软链推导 xwechat_files 目录"""
    try:
        cwd = os.readlink('/proc/%d/cwd' % pid)
    except OSError:
        return None
    return _parent_named(cwd, 'xwechat_files')


def locate_xwechat_dir():
    """探测微信数据目录（xwechat_files）。返回其绝对路径或 None。

    优先级：微信进程 maps/cwd 探测 -> 环境变量 WECHAT_FILES_DIR ->
    约定值 /wechat/files/xwechat_files -> ~/xwechat_files
    """
    # 1. 从运行中的微信进程探测（最可靠，自动跟随用户在设置里改的路径）
    for pid in find_wechat_pids():
        d = _xwechat_from_maps(pid) or _xwechat_from_cwd(pid)
        if d and os.path.isdir(d):
            return d

    # 2. 环境变量（运维可显式指定，便于容器/迁移场景）
    env = os.environ.get('WECHAT_FILES_DIR', '').strip()
    if env:
        cand = env if os.path.basename(env) == 'xwechat_files' else os.path.join(env, 'xwechat_files')
        if os.path.isdir(cand):
            return cand

    # 3. 约定值兜底
    cand = os.path.join(CONVENTION_FILES_ROOT, 'xwechat_files')
    if os.path.isdir(cand):
        return cand

    # 4. 用户主目录兜底
    home = os.path.expanduser('~/xwechat_files')
    if os.path.isdir(home):
        return home

    return None


def locate_xwechat_parent():
    """探测 xwechat_files 的父目录（存储根目录）。用于拼接其他子目录。"""
    d = locate_xwechat_dir()
    if d:
        return os.path.dirname(d)
    env = os.environ.get('WECHAT_FILES_DIR', '').strip()
    if env:
        return env if os.path.basename(env) == 'xwechat_files' else env
    return CONVENTION_FILES_ROOT


def locate_memotrace_dir():
    """基于本文件位置推导留痕根目录（app/locate_wechat.py -> app -> memotrace）"""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(here)


def locate_log_dir():
    """推导日志目录：留痕目录的上两级 logs（约定 /wechat/logs）"""
    d = locate_memotrace_dir()                     # .../memotrace
    grandparent = os.path.dirname(os.path.dirname(d))  # 留痕根的上两级
    return os.path.join(grandparent, 'logs')


def locate_db_key_file():
    """数据库密钥文件路径（依据留痕目录推导）"""
    return os.path.join(locate_memotrace_dir(), 'db_key.txt')


def locate_all_keys_file():
    """所有密钥 json 路径（依据留痕目录推导）"""
    return os.path.join(locate_memotrace_dir(), 'all_keys.json')
