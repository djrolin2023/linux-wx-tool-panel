#!/usr/bin/env python3
"""从运行中的微信进程内存提取图片 AES 密钥 (Linux)

用法: sudo python3 find_image_key.py [wechat_pid]
输出: 找到的 AES_KEY (32位十六进制字符串)

原理:
1. 读取 /proc/<pid>/maps 找到可读写(rw)内存区域
2. 从 /proc/<pid>/mem 读取内存
3. 搜索 32 位十六进制字符串作为 AES-128 密钥候选
4. 用候选密钥解密 V2 文件的前 16 字节密文
5. 检查解密结果是否为已知图片格式头(JPEG/PNG/GIF/WEBP/WXGF)
"""

import os
import re
import sys
import struct
import glob

# 尝试导入 pycryptodome
try:
    from Crypto.Cipher import AES
    HAS_AES = True
except ImportError:
    HAS_AES = False
    print("[ERROR] 需要安装 pycryptodome: pip install pycryptodome")
    sys.exit(1)

# ============ 配置 ============
# 图片魔术头
KNOWN_MAGICS = {
    b'\xff\xd8\xff': 'JPEG',
    b'\x89PNG': 'PNG',
    b'GIF8': 'GIF',
    b'RIFF': 'WEBP',
    b'wxgf': 'WXGF',  # 微信自有 HEVC 格式
}

# V2 文件魔数
V2_MAGIC = b'\x07\x08V2\x08\x07'

# 正则: 32 位十六进制字符串
RE_KEY32 = re.compile(rb'(?=([0-9a-fA-F]{32}))')


def find_wechat_pid():
    """查找微信进程 PID"""
    try:
        for line in os.popen('ps -eo pid,comm').readlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and parts[1] in ('wechat', 'WeChat', 'wechat.exe', 'WeChat.exe'):
                return int(parts[0])
        # 尝试 pgrep
        for name in ('wechat', 'WeChat', 'WeChat.exe', 'wechat.exe'):
            r = os.popen(f'pgrep -f "{name}" 2>/dev/null').read().strip()
            if r:
                return int(r.split('\n')[0])
    except Exception:
        pass
    return None


def _default_xwechat_dir():
    """自动探测微信数据目录（运行时从进程/环境变量/约定路径获取，不写死）"""
    try:
        # 本文件位于 app/util/find_image_key.py，需上溯 3 级到留痕根目录
        _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        sys.path.insert(0, _root)
        from app.locate_wechat import locate_xwechat_dir
        d = locate_xwechat_dir()
        if d:
            return d
    except Exception:
        pass
    return None


def get_ciphertext_sample(base_dir=None):
    """从最新的 V2 文件中提取 16 字节密文样本 (用于验证密钥)"""
    if base_dir is None:
        # 自动查找：优先运行时探测微信数据目录，再回退约定/用户目录
        xw = _default_xwechat_dir()
        if xw:
            candidates = glob.glob(os.path.join(
                xw, '*', 'msg', 'attach', '*', '*', 'Img', '*_t.dat'))
        else:
            try:
                sys.path.insert(0, os.path.dirname(os.path.dirname(
                    os.path.dirname(os.path.abspath(__file__)))))
                from app.locate_wechat import locate_xwechat_parent
                _parent = locate_xwechat_parent()
            except Exception:
                _parent = '/wechat/files'
            candidates = glob.glob(os.path.join(
                _parent, 'xwechat_files', '*', 'msg', 'attach', '*', '*', 'Img', '*_t.dat'))
        candidates += glob.glob(os.path.expanduser(
            '~/xwechat_files/*/msg/attach/*/*/Img/*_t.dat'))
        candidates += glob.glob(os.path.expanduser(
            '~/WeChat Files/*/Msg/Attach/*/Img/*_t.dat'))
    else:
        candidates = glob.glob(f'{base_dir}/*/msg/attach/*/*/Img/*_t.dat')

    if not candidates:
        return None, None

    # 按修改时间排序，取最新的
    candidates.sort(key=lambda f: os.path.getmtime(f), reverse=True)

    for f in candidates[:20]:
        try:
            with open(f, 'rb') as fh:
                header = fh.read(15)
            if header[:6] != V2_MAGIC:
                continue
            # 读取密文: 跳过 15 字节头, 取 16 字节 AES 块
            with open(f, 'rb') as fh:
                fh.seek(15)
                ciphertext = fh.read(16)
            if len(ciphertext) == 16:
                return f, ciphertext
        except Exception:
            continue
    return None, None


def try_key(candidate_hex, ciphertext):
    """用候选密钥解密密文，返回 (format_name, 解密后数据) 或 (None, None)"""
    try:
        key_bytes = bytes.fromhex(candidate_hex[:32])
    except ValueError:
        return None, None

    if len(key_bytes) != 16:
        return None, None

    try:
        cipher = AES.new(key_bytes, AES.MODE_ECB)
        plaintext = cipher.decrypt(ciphertext)
    except Exception:
        return None, None

    # 检查前几个字节是否为已知格式
    for magic, fmt_name in KNOWN_MAGICS.items():
        if plaintext.startswith(magic):
            return fmt_name, plaintext

    return None, None


def scan_process_memory(pid, ciphertext):
    """扫描进程内存，搜索 AES 密钥"""
    maps_file = f'/proc/{pid}/maps'
    mem_file = f'/proc/{pid}/mem'

    if not os.path.exists(maps_file):
        print(f"[ERROR] 进程 {pid} 不存在或无权限访问 /proc/{pid}/maps")
        return None, None

    try:
        mem_fd = os.open(mem_file, os.O_RDONLY)
    except PermissionError:
        print(f"[ERROR] 无权限读取 {mem_file}，请用 sudo 运行")
        print(f"       sudo python3 {sys.argv[0]}")
        return None, None

    found_keys = set()
    results = []

    try:
        with open(maps_file, 'r') as maps:
            for line in maps:
                parts = line.strip().split()
                if len(parts) < 2:
                    continue
                addr_range = parts[0]
                perms = parts[1]
                # 跳过不可读或不可写的区域
                if 'r' not in perms or 'w' not in perms:
                    continue

                try:
                    start_str, end_str = addr_range.split('-')
                    start = int(start_str, 16)
                    end = int(end_str, 16)
                except ValueError:
                    continue

                size = end - start
                # 跳过过大的区域 (加速扫描)
                if size > 200 * 1024 * 1024:  # 200MB
                    continue
                if size < 16:  # 最小 16 字节 (密钥长度)
                    continue

                # 跳过文件映射区域 (通常不包含密钥)
                path = parts[5] if len(parts) > 5 else ''
                if path and (path.endswith('.so') or path.startswith('/usr/lib') or
                           path.startswith('/wechat/program/wechat/') and not 'heap' in line):
                    # 注意: 密钥可能在 heap 中, 不要跳过 heap
                    if 'heap' not in line and 'anon' not in line and path.startswith('/'):
                        continue

                try:
                    chunk = os.pread(mem_fd, size, start)
                except Exception:
                    continue

                if len(chunk) < 32:
                    continue

                # 搜索所有 32 位十六进制候选
                for m in RE_KEY32.finditer(chunk):
                    candidate = m.group(1).decode('ascii', errors='ignore')
                    # 跳过全 0
                    if candidate in found_keys or set(candidate) == {'0'}:
                        continue
                    found_keys.add(candidate)

                    fmt_name, _ = try_key(candidate, ciphertext)
                    if fmt_name:
                        results.append((candidate, fmt_name))
                        if len(results) >= 3:
                            print(f"[+] 找到 AES 密钥: {candidate} (format={fmt_name})")
                            return candidate, fmt_name
    finally:
        os.close(mem_fd)

    if results:
        key, fmt = results[0]
        print(f"[+] 找到 AES 密钥: {key} (format={fmt})")
        return key, fmt

    return None, None


def main():
    pid_str = sys.argv[1] if len(sys.argv) > 1 else None
    if pid_str:
        pid = int(pid_str)
    else:
        pid = find_wechat_pid()
        if not pid:
            print("[ERROR] 找不到微信进程，请手动指定 PID")
            sys.exit(1)

    print(f"[*] 微信进程 PID: {pid}")

    # 获取密文样本
    sample_file, ciphertext = get_ciphertext_sample()
    if not ciphertext:
        print("[ERROR] 找不到 V2 加密文件样本")
        sys.exit(1)

    print(f"[*] 密文样本: {sample_file}")

    # 扫描内存
    key, fmt = scan_process_memory(pid, ciphertext)

    if key:
        print(f"\n{'='*50}")
        print(f"  AES_KEY = {key}")
        print(f"  格式: {fmt}")
        print(f"{'='*50}")
        # 保存到解密模块实际读取的路径
        key_file = '/wechat/image_aes_key.txt'
        with open(key_file, 'w') as f:
            f.write(f'{key}\n')
        os.chmod(key_file, 0o600)
        print(f"[*] 密钥已保存到 {key_file}")
    else:
        print("\n[WARNING] 未找到图片 AES 密钥")
        print("[提示] 请在微信中打开并查看几张聊天图片，然后重新运行此脚本")
        sys.exit(1)


if __name__ == '__main__':
    main()
