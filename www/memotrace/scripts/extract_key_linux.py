#!/usr/bin/env python3
"""Linux 微信4.x 数据库密钥提取工具

通过读取 /proc/PID/mem 从微信进程内存提取 SQLCipher4/WCDB 加密密钥。
WeChat 4.x 在每个 DB 的缓存中保存 raw key 为文本串: x'<64hex_enc_key><32hex_salt>'
salt 嵌在字符串中, 可直接匹配 DB 文件的 salt。验证采用 SHA512 KDF / reserve=80 方案
(这是 WeChat 4.x 的真实加密方案, 与旧版 3.x 的 SHA1/reserve=48 不同)。

用法:
    python3 extract_key_linux.py
    python3 extract_key_linux.py --save   # 提取后自动保存 all_keys.json 与 db_key.txt
"""
import os
import sys
import re
import json
import hashlib
import hmac
import struct

KEY_SZ = 32
SALT_SZ = 16
PAGE_SZ = 4096
RESERVE = 80
IV_SZ = 16
HMAC_SZ = 64

# 微信数据根目录 (xwechat_files)：运行时动态探测，不写死具体路径
import os as _os
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from app.locate_wechat import locate_xwechat_dir, locate_db_key_file, locate_all_keys_file

DATA_ROOT = locate_xwechat_dir() or '/wechat/files/xwechat_files'
DB_KEY_FILE = locate_db_key_file()
ALL_KEYS_FILE = locate_all_keys_file()


def find_wechat_pids():
    """查找所有微信主进程 PID（多开时每个账号可能对应一个进程）"""
    pids = []
    for pid_dir in os.listdir('/proc'):
        if not pid_dir.isdigit():
            continue
        try:
            with open('/proc/%s/comm' % pid_dir) as f:
                comm = f.read().strip()
            if comm in ('wechat', 'WeChat', 'xwechat'):
                pids.append(int(pid_dir))
        except (IOError, PermissionError):
            continue
    return sorted(pids)


def find_wechat_pid():
    """查找微信进程 PID"""
    pids = find_wechat_pids()
    return pids[0] if pids else None


def find_db_storages():
    """列出所有账号的 (账号目录名, db_storage 路径)"""
    out = []
    if not os.path.isdir(DATA_ROOT):
        return out
    for acc in sorted(os.listdir(DATA_ROOT)):
        d = os.path.join(DATA_ROOT, acc, 'db_storage')
        if os.path.isdir(d):
            out.append((acc, d))
    return out


def find_db_storage():
    """自动定位 db_storage 目录 (遍历账号)"""
    dirs = find_db_storages()
    return dirs[0][1] if dirs else None


def read_process_memory(pid, addr, size):
    try:
        with open('/proc/%d/mem' % pid, 'rb') as f:
            f.seek(addr)
            return f.read(size)
    except (OSError, IOError):
        return None


def get_memory_regions(pid):
    regions = []
    try:
        with open('/proc/%d/maps' % pid) as f:
            for line in f:
                parts = line.split()
                if len(parts) < 5:
                    continue
                perms = parts[1]
                if 'r' not in perms:
                    continue
                start, end = parts[0].split('-')
                start = int(start, 16)
                end = int(end, 16)
                size = end - start
                if size < 1024:
                    continue
                regions.append((start, end))
    except (IOError, PermissionError):
        pass
    return regions


def verify_key_for_db(enc_key, page1):
    """验证 enc_key (32字节 raw) 能否解密该 DB 的 page1 (SHA512/reserve=80)"""
    if len(page1) < PAGE_SZ:
        return False
    salt = page1[:SALT_SZ]
    mac_salt = bytes((b ^ 0x3a) for b in salt)
    mac_key = hashlib.pbkdf2_hmac('sha512', enc_key, mac_salt, 2, KEY_SZ)
    hmac_data = page1[SALT_SZ: PAGE_SZ - RESERVE + IV_SZ]   # db[16:4032]
    stored = page1[PAGE_SZ - HMAC_SZ: PAGE_SZ]              # db[4032:4096]
    h = hmac.new(mac_key, hmac_data, hashlib.sha512)
    h.update(struct.pack('<I', 1))
    return h.digest() == stored


def extract(pid, db_dir):
    # 收集所有 db 的 salt -> (path, page1)
    salt_to = {}
    for root, _, files in os.walk(db_dir):
        for fn in files:
            if not fn.endswith('.db') or fn.endswith('-wal') or fn.endswith('-shm'):
                continue
            p = os.path.join(root, fn)
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue
            if sz < PAGE_SZ:
                continue
            with open(p, 'rb') as f:
                page1 = f.read(PAGE_SZ)
            salt_to[page1[:SALT_SZ].hex()] = (p, page1)

    hex_re = re.compile(rb"x'([0-9a-fA-F]{64})([0-9a-fA-F]{32})'")
    key_map = {}  # salt_hex -> enc_key_hex

    regions = get_memory_regions(pid)
    for s, e in regions:
        size = e - s
        if size > 50 * 1024 * 1024:
            chunks = [(s + i * 50 * 1024 * 1024, min(s + (i + 1) * 50 * 1024 * 1024, e))
                      for i in range(size // (50 * 1024 * 1024) + 1)]
        else:
            chunks = [(s, e)]
        done = False
        for cs, ce in chunks:
            mem = read_process_memory(pid, cs, ce - cs)
            if not mem:
                continue
            for m in hex_re.finditer(mem):
                enc = m.group(1).decode().lower()
                salt = m.group(2).decode().lower()
                if salt in salt_to and salt not in key_map:
                    if verify_key_for_db(bytes.fromhex(enc), salt_to[salt][1]):
                        key_map[salt] = enc
            if len(key_map) == len(salt_to):
                done = True
                break
        if done:
            break

    # 组装结果 (按 db 相对路径)
    result = {}
    for salt_hex, (p, page1) in salt_to.items():
        if salt_hex in key_map:
            rel = os.path.relpath(p, db_dir)
            result[rel] = {
                'enc_key': key_map[salt_hex],
                'salt': salt_hex,
                'size_mb': round(os.path.getsize(p) / 1024 / 1024, 1),
            }
    return result


def main():
    save = '--save' in sys.argv or '-s' in sys.argv
    accounts = find_db_storages()
    if not accounts:
        print('[错误] 未找到 db_storage 目录')
        sys.exit(1)
    pids = find_wechat_pids()
    if not pids:
        print('[错误] 未找到微信进程')
        sys.exit(1)
    print('微信 PID: %s  账号数: %d' % (','.join(str(p) for p in pids), len(accounts)))
    result = {}
    msg_key = None
    for acc, db_dir in accounts:
        acc_result = {}
        for pid in pids:
            acc_result = extract(pid, db_dir)
            if acc_result:
                break
        print('[%s] 提取到 %d 个数据库密钥' % (acc, len(acc_result)))
        for rel, info in acc_result.items():
            result['%s/%s' % (acc, rel)] = info
            if msg_key is None and rel.endswith('message/message_0.db'):
                msg_key = info['enc_key']
    if not result:
        print('未能提取到任何密钥')
        sys.exit(1)
    print('共提取到 %d 个数据库密钥' % len(result))
    if save:
        # 与已有密钥表合并：本次扫描不到的库（如某账号暂未登录）保留旧密钥，避免回退
        merged = {}
        try:
            old = json.load(open(ALL_KEYS_FILE, 'r', encoding='utf-8'))
            if isinstance(old, dict):
                merged.update(old)
        except Exception:
            pass
        merged.update(result)
        with open(ALL_KEYS_FILE, 'w') as f:
            json.dump(merged, f, indent=2)
        print('已保存 all_keys.json -> %s (%d 个库)' % (ALL_KEYS_FILE, len(merged)))
        if msg_key:
            with open(DB_KEY_FILE, 'w') as f:
                f.write(msg_key)
            print('已保存 db_key.txt (message key) -> %s' % DB_KEY_FILE)
    else:
        print('(未 --save, 未写文件)')


if __name__ == '__main__':
    main()
