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


def find_wechat_pid():
    """查找微信进程 PID"""
    for pid_dir in os.listdir('/proc'):
        if not pid_dir.isdigit():
            continue
        try:
            with open('/proc/%s/comm' % pid_dir) as f:
                comm = f.read().strip()
            if comm in ('wechat', 'WeChat', 'xwechat'):
                return int(pid_dir)
        except (IOError, PermissionError):
            continue
    return None


def find_db_storage():
    """自动定位 db_storage 目录 (遍历账号)"""
    if not os.path.isdir(DATA_ROOT):
        return None
    for acc in os.listdir(DATA_ROOT):
        d = os.path.join(DATA_ROOT, acc, 'db_storage')
        if os.path.isdir(d):
            return d
    return None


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
    db_dir = find_db_storage()
    if not db_dir:
        print('[错误] 未找到 db_storage 目录')
        sys.exit(1)
    pid = find_wechat_pid()
    if not pid:
        print('[错误] 未找到微信进程')
        sys.exit(1)
    print('微信 PID: %d  db_dir: %s' % (pid, db_dir))
    result = extract(pid, db_dir)
    if not result:
        print('未能提取到任何密钥')
        sys.exit(1)
    print('提取到 %d 个数据库密钥:' % len(result))
    msg_key = None
    for rel, info in result.items():
        print('  %s  enc_key=%s' % (rel, info['enc_key']))
        if rel.endswith('message/message_0.db'):
            msg_key = info['enc_key']
    if save:
        with open(ALL_KEYS_FILE, 'w') as f:
            json.dump(result, f, indent=2)
        print('已保存 all_keys.json -> %s' % ALL_KEYS_FILE)
        key = msg_key or next(iter(result.values()))['enc_key']
        with open(DB_KEY_FILE, 'w') as f:
            f.write(key)
        print('已保存 db_key.txt (message key) -> %s' % DB_KEY_FILE)
    else:
        print('(未 --save, 未写文件)')


if __name__ == '__main__':
    main()
