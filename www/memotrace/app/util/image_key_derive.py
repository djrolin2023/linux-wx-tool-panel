#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信 4.x (xwechat) 图片密钥离线推导。

不读取微信进程内存：从 kvcomm 缓存文件名推导 AES/XOR 密钥，
再用磁盘上的 V2 密文样本做魔数校验。

推导规则（经本机 xwechat 实测验证）：
  code    = kvcomm 下 key_<code>_*_input.statistic 文件名中的十进制段
  suffix  = xwechat_files 账号目录名的末 4 位十六进制
  wxid    = 账号目录名去掉 suffix
  判据    = md5(str(code)).hexdigest()[:4] == suffix
  aes_key = md5(f"{code}{wxid}").hexdigest()[:16].encode('ascii')  # 16 字节，直接用作 AES-128
  xor_key = code & 0xff

本模块不 import app.util.image_decrypt，避免循环依赖；校验逻辑独立实现。
"""

import os
import re
import sys
import glob
import hashlib
import logging
from Crypto.Cipher import AES

logger = logging.getLogger(__name__)

V2_MAGIC = b'\x07\x08V2\x08\x07'
KNOWN_MAGICS = (
    b'\xff\xd8\xff',  # JPEG
    b'\x89PNG',       # PNG
    b'GIF8',          # GIF
    b'RIFF',          # WEBP
    b'wxgf',          # 微信自有 HEVC 封装
)

DEFAULT_KEY_FILE = '/wechat/image_aes_key.txt'

_RE_ACCOUNT = re.compile(r'^(.+)_([0-9a-fA-F]{4})$')
_RE_DIGITS = re.compile(r'\d+')


def _memotrace_root():
    """本文件位于 app/util/，上溯两级为留痕根目录。"""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _xwechat_dir():
    """运行时探测 xwechat_files 目录，不硬编码账号或路径。"""
    try:
        if _memotrace_root() not in sys.path:
            sys.path.insert(0, _memotrace_root())
        from app.locate_wechat import locate_xwechat_dir
        return locate_xwechat_dir()
    except Exception:
        return None


def discover_accounts():
    """返回 [(wxid, suffix, account_dir), ...]，按目录修改时间倒序。"""
    base = _xwechat_dir()
    if not base or not os.path.isdir(base):
        return []
    accounts = []
    for entry in os.listdir(base):
        if entry == 'all_users':
            continue
        path = os.path.join(base, entry)
        if not os.path.isdir(path):
            continue
        m = _RE_ACCOUNT.match(entry)
        if m:
            accounts.append((m.group(1), m.group(2).lower(), path))
        else:
            accounts.append((entry, None, path))
    accounts.sort(key=lambda a: os.path.getmtime(a[2]), reverse=True)
    return accounts


def find_stat_files():
    """查找 kvcomm 下含数字段的 key_* / *_input.* 缓存文件。

    微信会在 .statistic 与 .monitor 之间轮换文件名（本机实测），
    因此不能只匹配某一种扩展名。
    """
    home = os.path.expanduser('~')
    found = []
    for sub in ('net', 'ilink'):
        base = os.path.join(home, '.xwechat', sub, 'kvcomm')
        for name in ('key_*', '*_input.*'):
            for path in glob.glob(os.path.join(base, name)):
                if (os.path.isfile(path) and _RE_DIGITS.search(os.path.basename(path))
                        and path not in found):
                    found.append(path)
    return found


def _code_segments(stat_files):
    """提取所有候选 code 段（去重，保持顺序）。"""
    seen = set()
    result = []
    for path in stat_files:
        name = os.path.basename(path)
        for seg in _RE_DIGITS.findall(name):
            if seg in seen:
                continue
            seen.add(seg)
            result.append(seg)
    return result


def collect_samples(limit=3):
    """从磁盘取 V2 加密图片的首个 16 字节密文块，用于校验密钥。"""
    base = _xwechat_dir()
    if not base:
        return []
    candidates = glob.glob(os.path.join(base, '*', 'msg', 'attach', '*', '*', 'Img', '*_t.dat'))
    candidates += glob.glob(os.path.join(base, '*', 'msg', 'attach', '*', '*', 'Img', '*.dat'))
    candidates.sort(key=lambda f: os.path.getmtime(f), reverse=True)

    samples = []
    seen_files = set()
    for path in candidates:
        if path in seen_files:
            continue
        seen_files.add(path)
        try:
            with open(path, 'rb') as f:
                head = f.read(31)
            if len(head) < 31 or head[:6] != V2_MAGIC:
                continue
            if len(samples) >= limit:
                break
            with open(path, 'rb') as f:
                f.seek(15)
                block = f.read(16)
            if len(block) == 16:
                samples.append(block)
        except Exception:
            continue
    return samples


def verify_keys(aes_key, samples=None):
    """用 V2 密文样本校验 AES 密钥：解密首块后出现已知图片魔数即通过。

    无样本时返回 False（无法证明有效），调用方应保留现有密钥而不覆盖。
    """
    if not aes_key or len(aes_key) != 16:
        return False
    if samples is None:
        samples = collect_samples()
    if not samples:
        return False
    try:
        cipher = AES.new(aes_key, AES.MODE_ECB)
    except Exception:
        return False
    for block in samples:
        try:
            plain = cipher.decrypt(block)
        except Exception:
            continue
        for magic in KNOWN_MAGICS:
            if plain.startswith(magic):
                return True
    return False


def derive_candidates():
    """生成候选 (aes_key: bytes, xor_key: int, info: dict)。"""
    stat_files = find_stat_files()
    segments = _code_segments(stat_files)
    if not segments:
        return []

    result = []
    seen = set()
    for wxid, suffix, account_dir in discover_accounts():
        for seg in segments:
            if suffix and hashlib.md5(seg.encode()).hexdigest()[:4].lower() != suffix:
                continue
            code = int(seg)
            aes_hex = hashlib.md5(f'{seg}{wxid}'.encode()).hexdigest()
            aes_key = aes_hex[:16].encode('ascii')
            xor_key = code & 0xff
            ident = (aes_key, xor_key)
            if ident in seen:
                continue
            seen.add(ident)
            result.append((aes_key, xor_key, {
                'code': code,
                'wxid': wxid,
                'suffix': suffix,
                'account_dir': account_dir,
                'stat_file': os.path.basename(stat_files[0]) if stat_files else '',
            }))
    return result


def derive_and_verify():
    """返回首个通过密文校验的 (aes_key, xor_key, info)，失败返回 None。"""
    samples = collect_samples()
    if not samples:
        logger.warning('[ImageKeyDerive] 无 V2 样本，无法校验推导结果')
        return None
    for aes_key, xor_key, info in derive_candidates():
        if verify_keys(aes_key, samples):
            info['samples'] = len(samples)
            return aes_key, xor_key, info
    return None


def read_current_key(path=DEFAULT_KEY_FILE):
    """读取当前密钥文件，返回 (aes_key: bytes|None, xor_key: int|None, raw_lines: list)。"""
    aes_key = None
    xor_key = None
    lines = []
    if not os.path.exists(path):
        return None, None, lines
    try:
        with open(path, 'r') as f:
            raw = [l.strip() for l in f if l.strip() and not l.startswith('#')]
        lines = raw
        for line in raw:
            if line.startswith('XOR_KEY='):
                try:
                    xor_key = int(line.split('=', 1)[1], 0)
                except ValueError:
                    pass
            elif re.fullmatch(r'[A-Za-z0-9]{16}', line):
                aes_key = line.encode('ascii')
            elif re.fullmatch(r'[A-Za-z0-9]{32}', line):
                try:
                    aes_key = bytes.fromhex(line)
                except ValueError:
                    aes_key = line[:16].encode('ascii')
    except Exception:
        pass
    return aes_key, xor_key, lines


def write_key_file(aes_key, xor_key, path=DEFAULT_KEY_FILE):
    """原子写入密钥文件：16 位 ASCII AES 行 + XOR_KEY 行，权限 600。"""
    if not aes_key or len(aes_key) != 16 or xor_key is None:
        return False
    try:
        content = f'{aes_key.decode("ascii")}\nXOR_KEY=0x{xor_key:02x}\n'
        tmp = path + '.tmp'
        with open(tmp, 'w') as f:
            f.write(content)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return True
    except Exception as e:
        logger.warning('[ImageKeyDerive] 写入密钥文件失败: %s', e)
        return False


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    samples = collect_samples()
    accounts = discover_accounts()
    stat_files = find_stat_files()
    segments = _code_segments(stat_files)

    print(f'accounts={len(accounts)} stat_files={len(stat_files)} segments={len(segments)} samples={len(samples)}')
    cur_aes, cur_xor, _ = read_current_key()
    print(f'current_aes_format={"16ascii" if cur_aes and len(cur_aes)==16 else "other"} current_xor={"0x%02x" % cur_xor if cur_xor is not None else "missing"}')

    matched = False
    for aes_key, xor_key, info in derive_candidates():
        ok = verify_keys(aes_key, samples) if samples else False
        print(f'code={info["code"]} wxid={info["wxid"]} suffix={info["suffix"]} '
              f'suffix_match=True aes_match_current={aes_key == cur_aes} '
              f'xor_match_current={xor_key == cur_xor} verify={ok}')
        if ok:
            matched = True
    if not matched:
        print('未找到通过校验的候选')
        return 1
    print('离线推导可用')
    return 0


if __name__ == '__main__':
    sys.exit(main())
