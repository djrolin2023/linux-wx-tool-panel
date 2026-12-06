"""SQLCipher 数据库解密 - 自动兼容 WeChat 3.x 与 4.x

WeChat 4.x (SQLCipher 4):
    key 为 raw 32 字节 enc_key, 直接作为 AES-256-CBC 密钥 (不再做 PBKDF2)
    mac_key = PBKDF2(sha512, enc_key, salt^0x3a, 2, 32)
    HMAC    = HMAC-SHA512(mac_key, db[16:4032])  存储于 db[4032:4096]  (64 字节)
    IV      = db[4016:4032]  加密数据 = db[16:4016]  reserve = 80
    page1 首 16 字节为随机盐(明文), 输出时替换为 "SQLite format 3\x00"

WeChat 3.x (SQLCipher 3):
    key 为 passphrase, byteKey = PBKDF2(sha1, key, salt, 64000, 32)
    mac_key = PBKDF2(sha1, byteKey, salt^0x3a, 2, 32)
    HMAC    = HMAC-SHA1(mac_key, db[16:4064])  存储于 db[4064:4084]  (20 字节)
    IV      = db[4048:4064]  加密数据 = db[16:4048]  reserve = 48
"""
import os
import hashlib
import hmac
import struct
from Crypto.Cipher import AES

DEFAULT_PAGESIZE = 4096
DEFAULT_ITER = 64000
KEY_SIZE = 32
SALT_SIZE = 16
SQLITE_HDR = b"SQLite format 3\x00"


def _is_hex(s):
    try:
        int(s, 16)
        return len(s) % 2 == 0
    except (ValueError, TypeError):
        return False


def _verify_v4(enc_key, blist):
    if len(enc_key) != KEY_SIZE:
        return False
    salt = blist[:SALT_SIZE]
    mac_salt = bytes((b ^ 0x3a) for b in salt)
    mac_key = hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, KEY_SIZE)
    mac_data = blist[SALT_SIZE: DEFAULT_PAGESIZE - 80 + 16]   # db[16:4032]
    stored = blist[DEFAULT_PAGESIZE - 64: DEFAULT_PAGESIZE]   # db[4032:4096]
    h = hmac.new(mac_key, mac_data, hashlib.sha512)
    h.update(struct.pack('<I', 1))
    return h.digest() == stored


def _verify_v3(password, blist):
    salt = blist[:SALT_SIZE]
    try:
        byteKey = hashlib.pbkdf2_hmac("sha1", password, salt, DEFAULT_ITER, KEY_SIZE)
    except Exception:
        return False
    mac_salt = bytes((salt[i] ^ 58) for i in range(16))
    mac_key = hashlib.pbkdf2_hmac("sha1", byteKey, mac_salt, 2, KEY_SIZE)
    first = blist[16:DEFAULT_PAGESIZE]
    if len(first) < 32:
        return False
    h = hmac.new(mac_key, first[:-32], hashlib.sha1)
    h.update(b'\x01\x00\x00\x00')
    return h.digest() == first[-32:-12]


def _decrypt_pages(key_bytes, blist, reserve):
    n = len(blist) // DEFAULT_PAGESIZE
    out = bytearray()
    for i in range(n):
        p = blist[i * DEFAULT_PAGESIZE:(i + 1) * DEFAULT_PAGESIZE]
        iv = p[DEFAULT_PAGESIZE - reserve: DEFAULT_PAGESIZE - reserve + 16]
        if i == 0:
            dec = AES.new(key_bytes, AES.MODE_CBC, iv).decrypt(p[SALT_SIZE:DEFAULT_PAGESIZE - reserve])
            de = bytearray(SQLITE_HDR) + dec + p[DEFAULT_PAGESIZE - reserve:]
        else:
            dec = AES.new(key_bytes, AES.MODE_CBC, iv).decrypt(p[:DEFAULT_PAGESIZE - reserve])
            de = dec + p[DEFAULT_PAGESIZE - reserve:]
        out.extend(de)
    return bytes(out)


def decrypt(key, src, dst_path):
    """解密单个 SQLCipher 数据库。自动识别 4.x / 3.x 加密方案。

    key: 64 位十六进制字符串
         - 4.x: 直接作为 raw 32 字节 enc_key
         - 3.x: 作为 passphrase 经 PBKDF2(sha1, 64000) 派生
    成功返回 True, 失败抛出 Exception('Key Error: ...')。
    """
    if not os.path.exists(src):
        raise FileNotFoundError("数据库不存在: %s" % src)
    with open(src, 'rb') as f:
        blist = f.read()
    if len(blist) % DEFAULT_PAGESIZE != 0:
        raise Exception("数据库大小异常(非页大小整数倍): %s" % src)
    if len(blist) < DEFAULT_PAGESIZE:
        raise Exception("数据库过小: %s" % src)

    key_bytes = bytes.fromhex(key) if _is_hex(key) else key.encode('utf-8', 'ignore')

    # 优先尝试 WeChat 4.x (raw key + SHA512 + reserve80)
    if _verify_v4(key_bytes, blist):
        out = _decrypt_pages(key_bytes, blist, 80)
    elif _verify_v3(key_bytes, blist):
        out = _decrypt_pages(key_bytes, blist, 48)
    elif len(key_bytes) == KEY_SIZE and _verify_v4(key_bytes, blist):
        out = _decrypt_pages(key_bytes, blist, 80)
    else:
        raise Exception("Key Error: 无法用该密钥解密数据库 (已尝试 4.x/3.x)")

    with open(dst_path, 'wb') as f:
        f.write(out)
    return True
