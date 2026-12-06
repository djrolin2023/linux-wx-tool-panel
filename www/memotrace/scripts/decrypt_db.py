#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WeChat 4.x 数据库一键解密工具 (CLI, 独立于 Web 面板)

流程:
  1. 从运行中的微信(xwechat)进程内存提取各库 raw enc_key  -> all_keys.json / db_key.txt
  2. 用 app.decrypt.decrypt 按 salt 匹配 per-db 密钥解密 db_storage 下全部 .db
     (4.x 每个库独立密钥; 3.x 为单 passphrase 密钥, 自动兼容)

用法:
  python3 decrypt_db.py                  # 提取+解密到 ./decrypted/ (相对工作目录)
  python3 decrypt_db.py --out /tmp/dex   # 指定输出目录
  python3 decrypt_db.py --pid 1140       # 指定微信 PID
  python3 decrypt_db.py --src /path/db_storage --out /tmp/dex   # 离线解密(用已有 all_keys.json)

依赖: pycryptodome (pip install pycryptodome)
"""
import os
import sys
import json
import shutil
import argparse

# 让本脚本既能作为 `python3 scripts/decrypt_db.py` 直接运行,
# 也能让 app/ 包被导入
MEMOTRACE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MEMOTRACE_DIR)

from app.locate_wechat import locate_xwechat_dir, locate_all_keys_file, locate_db_key_file

DATA_ROOT = locate_xwechat_dir() or '/wechat/files/xwechat_files'
ALL_KEYS_JSON = locate_all_keys_file()
DB_KEY_FILE = locate_db_key_file()


def _find_db_storage():
    if not os.path.isdir(DATA_ROOT):
        return None
    for acc in sorted(os.listdir(DATA_ROOT)):
        d = os.path.join(DATA_ROOT, acc, 'db_storage')
        if os.path.isdir(d):
            return d
    return None


def _load_salt_to_key():
    salt_to_key = {}
    try:
        ak = json.load(open(ALL_KEYS_JSON, 'r', encoding='utf-8'))
        for _rel, info in ak.items():
            if isinstance(info, dict) and info.get('salt') and info.get('enc_key'):
                salt_to_key[info['salt']] = info['enc_key']
    except Exception:
        pass
    return salt_to_key


def extract_keys(pid=None, db_dir=None):
    """提取密钥并保存 all_keys.json / db_key.txt。返回 (salt_to_key, msg_key)。"""
    import scripts.extract_key_linux as ek
    db_dir = db_dir or _find_db_storage()
    if not db_dir:
        raise RuntimeError('未找到 db_storage 目录: %s' % DATA_ROOT)
    pid = pid or ek.find_wechat_pid()
    if not pid:
        raise RuntimeError('未找到微信进程 (wechat/WeChat)')
    print('[提取] 微信 PID=%d  db_storage=%s' % (pid, db_dir))
    result = ek.extract(pid, db_dir)
    if not result:
        raise RuntimeError('内存扫描未命中任何密钥')
    with open(ALL_KEYS_JSON, 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    key = next((v['enc_key'] for v in result.values()
                if v.get('rel', '').endswith('message/message_0.db')),
               None)
    key = key or next(iter(result.values()))['enc_key']
    with open(DB_KEY_FILE, 'w', encoding='utf-8') as f:
        f.write(key)
    print('[提取] 命中 %d 个库; 已写 all_keys.json / db_key.txt (message key=%s)'
          % (len(result), key[:16] + '...'))
    return _load_salt_to_key(), key


def decrypt_all(db_dir, out_dir, salt_to_key, fallback_key=None):
    """解密 db_dir 下所有 .db 到 out_dir (保持子目录结构)。返回处理文件数。"""
    from app.decrypt.decrypt import decrypt
    if not db_dir or not os.path.isdir(db_dir):
        raise RuntimeError('源数据库目录不存在: %s' % db_dir)
    os.makedirs(out_dir, exist_ok=True)
    count = 0
    for dirpath, _, files in os.walk(db_dir):
        for fn in files:
            if not fn.endswith('.db'):
                continue
            src = os.path.join(dirpath, fn)
            rel = os.path.relpath(src, db_dir)
            dst = os.path.join(out_dir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            ek = None
            try:
                ek = salt_to_key.get(open(src, 'rb').read(16).hex())
            except Exception:
                ek = None
            if ek:
                try:
                    decrypt(ek, src, dst)
                    count += 1
                    continue
                except Exception:
                    ek = None
            if fallback_key:
                try:
                    decrypt(fallback_key, src, dst)
                    count += 1
                    continue
                except Exception:
                    pass
            # 非 SQLCipher 库 (如 fts 索引) -> 复制原文
            # 安全护栏：仅当源本身是可读的明文 SQLite 时才复制，
            # 避免把解密失败的“加密源”覆盖进 dst、破坏已有的好解密库
            try:
                import sqlite3 as _sq
                _t = _sq.connect(f"file:{src}?mode=ro", uri=True)
                _t.execute("SELECT count(*) FROM sqlite_master")
                _t.close()
                shutil.copyfile(src, dst)
                count += 1
            except Exception:
                # 源非明文（解密失败），绝不写入 dst，保留已有解密库
                print(f"[跳过] 解密失败且非明文库，保留原解密结果: {rel}")
    return count


def main():
    ap = argparse.ArgumentParser(description='WeChat 4.x 数据库一键解密 (CLI)')
    ap.add_argument('--out', default=os.path.join(os.getcwd(), 'decrypted'),
                    help='解密输出目录 (默认 ./decrypted)')
    ap.add_argument('--pid', type=int, default=None, help='微信进程 PID (默认自动发现)')
    ap.add_argument('--src', default=None,
                    help='db_storage 目录 (默认自动定位); 配合已有 all_keys.json 离线解密')
    ap.add_argument('--no-extract', action='store_true',
                    help='跳过内存提取, 仅用已有 all_keys.json 解密')
    args = ap.parse_args()

    db_dir = args.src or _find_db_storage()
    if not db_dir:
        print('[错误] 未找到 db_storage 目录: %s' % DATA_ROOT)
        sys.exit(1)

    salt_to_key, fallback = {}, None
    if args.no_extract:
        salt_to_key = _load_salt_to_key()
        if not salt_to_key:
            print('[错误] 未找到 %s, 请先不带 --no-extract 运行以提取密钥' % ALL_KEYS_JSON)
            sys.exit(1)
        # 取一个有效密钥作为 3.x 回退
        fallback = next(iter(salt_to_key.values()))
        print('[离线] 使用已有 all_keys.json (%d 个库)' % len(salt_to_key))
    else:
        salt_to_key, fallback = extract_keys(args.pid, db_dir)

    n = decrypt_all(db_dir, args.out, salt_to_key, fallback)
    print('[解密] 完成, 共处理 %d 个库 -> %s' % (n, args.out))


if __name__ == '__main__':
    main()
