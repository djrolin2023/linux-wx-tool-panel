"""微信 4.0 (xwechat) V2 格式图片解密模块。

V2 文件结构（共 15 字节头 + AES-ECB 加密区 + 明文数据 + XOR 加密区）：
  offset 0-5:   魔数 b'\\x07\\x08V2\\x08\\x07'
  offset 6-9:   aes_size (uint32 LE) - AES-ECB 加密数据长度
  offset 10-13:  xor_size (uint32 LE) - XOR 加密数据长度
  offset 14:     标志字节
  offset 15:     AES-ECB 密文开始（aes_size 字节对齐到 16）
  之后:          未加密的明文数据
  末尾:          XOR 加密数据（xor_size 字节）

AES 密钥需从微信进程内存中提取（find_image_key.py），
XOR 密钥从文件尾部反推（JPEG 尾 0xFFD9 与末字节异或得到）。
"""

import os
import re
import struct
import logging
from Crypto.Cipher import AES
from Crypto.Util import Padding

logger = logging.getLogger(__name__)

V2_MAGIC = b'\x07\x08V2\x08\x07'

# ---- 密钥管理 ----

_KEY_CACHE = {
    'aes_key': None,  # bytes, 16 bytes
    'xor_key': None,  # int, single byte or None
    'loaded': False,
    'source': None,        # 'file' | 'derived' | 'manual'
    '_verified_at': 0.0,   # 上次魔数校验时间戳
}

# 默认密钥文件路径
KEY_FILE_SEARCH_PATHS = [
    '/wechat/image_aes_key.txt',
    os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', 'image_aes_key.txt'),
]


def _load_key_file():
    """从配置文件中加载 AES 和 XOR 密钥。"""
    if _KEY_CACHE['loaded']:
        return _KEY_CACHE['aes_key'] is not None

    for path in KEY_FILE_SEARCH_PATHS:
        path = os.path.abspath(path)
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r') as f:
                lines = [l.strip() for l in f if l.strip() and not l.startswith('#')]
            for line in lines:
                if line.startswith('XOR_KEY='):
                    try:
                        _KEY_CACHE['xor_key'] = int(line.split('=', 1)[1], 0)
                    except ValueError:
                        pass
                elif re.fullmatch(r'[A-Za-z0-9]{16}', line):
                    # 微信 4.x 真实密钥：16 位字母数字 ASCII 字符串，直接作为 16 字节 AES-128 密钥
                    try:
                        _KEY_CACHE['aes_key'] = line.encode('ascii')
                        logger.info(f"[ImageDecrypt] AES key(16-char) loaded from {path}")
                    except Exception:
                        pass
                elif re.fullmatch(r'[A-Za-z0-9]{32}', line):
                    # 32 位：优先 hex 解码(旧格式)，否则取前 16 位字母数字作密钥
                    try:
                        _KEY_CACHE['aes_key'] = bytes.fromhex(line)
                        logger.info(f"[ImageDecrypt] AES key(hex32) loaded from {path}")
                    except Exception:
                        _KEY_CACHE['aes_key'] = line[:16].encode('ascii')
            if _KEY_CACHE['aes_key']:
                break
        except Exception as e:
            logger.warning(f"[ImageDecrypt] Failed to read key file {path}: {e}")

    _KEY_CACHE['loaded'] = True
    if _KEY_CACHE['aes_key']:
        _KEY_CACHE['source'] = 'file'
    else:
        logger.warning("[ImageDecrypt] No AES key found — image decryption disabled")
    return _KEY_CACHE['aes_key'] is not None


def set_aes_key(key_bytes: bytes, source='manual'):
    """外部设置 AES 密钥（16 bytes）"""
    if len(key_bytes) == 16:
        _KEY_CACHE['aes_key'] = key_bytes
        _KEY_CACHE['loaded'] = True
        _KEY_CACHE['source'] = source
        logger.info("[ImageDecrypt] AES key set (%s)", source)


def set_xor_key(key_int: int):
    """外部设置 XOR 密钥（单字节 int）"""
    _KEY_CACHE['xor_key'] = key_int


def get_xor_key():
    """获取 XOR 密钥，未加载则尝试自动推导"""
    if _KEY_CACHE['xor_key'] is not None:
        return _KEY_CACHE['xor_key']
    if not _KEY_CACHE['loaded']:
        _load_key_file()
    return _KEY_CACHE['xor_key']


def invalidate():
    """清空密钥缓存，供微信重启换密钥后强制重新加载。"""
    _KEY_CACHE['aes_key'] = None
    _KEY_CACHE['xor_key'] = None
    _KEY_CACHE['loaded'] = False
    _KEY_CACHE['source'] = None
    _KEY_CACHE['_verified_at'] = 0.0
    _KEY_CACHE.pop('_warned', None)


def ensure_keys_valid(force=False):
    """确保当前密钥能解开磁盘 V2 样本；失效时离线推导并写回。

    返回 True 表示已有可用密钥。校验结果缓存 300 秒，
    避免媒体请求频繁扫盘。
    """
    import time

    now = time.time()
    if (not force and _KEY_CACHE['aes_key'] and _KEY_CACHE['loaded']
            and now - _KEY_CACHE.get('_verified_at', 0.0) < 300):
        return True

    try:
        from app.util import image_key_derive
    except Exception:
        _load_key_file()
        return _KEY_CACHE['aes_key'] is not None

    samples = image_key_derive.collect_samples()
    if samples and _KEY_CACHE['aes_key'] and not force:
        if image_key_derive.verify_keys(_KEY_CACHE['aes_key'], samples):
            _KEY_CACHE['_verified_at'] = now
            return True
        logger.warning('[ImageDecrypt] 当前密钥无法解密 V2 样本，尝试离线推导')

    invalidate()
    _load_key_file()
    if samples and _KEY_CACHE['aes_key']:
        if image_key_derive.verify_keys(_KEY_CACHE['aes_key'], samples):
            _KEY_CACHE['_verified_at'] = now
            return True

    try:
        result = image_key_derive.derive_and_verify()
    except Exception as e:
        logger.warning('[ImageDecrypt] 离线推导失败: %s', e)
        result = None
    if result:
        aes_key, xor_key, info = result
        set_aes_key(aes_key, source='derived')
        set_xor_key(xor_key)
        image_key_derive.write_key_file(aes_key, xor_key)
        _KEY_CACHE['_verified_at'] = now
        logger.info('[ImageDecrypt] 离线推导密钥已启用 (code=%s)', info.get('code'))
        return True

    if not _KEY_CACHE['aes_key']:
        logger.warning('[ImageDecrypt] 无可用图片密钥')
    return False


# ---- 解密核心 ----


def is_v2(data: bytes) -> bool:
    """检查是否为 V2 格式的加密数据"""
    return len(data) >= 6 and data[:6] == V2_MAGIC


def _derive_xor_key_from_file(filepath: str) -> int:
    """从单个 V2 文件尾部推导 XOR 密钥（JPEG 尾 FF D9 假设）"""
    try:
        sz = os.path.getsize(filepath)
        if sz < 17:
            return None
        with open(filepath, 'rb') as f:
            f.seek(sz - 2)
            tail = f.read(2)
            f.seek(0)
            head = f.read(6)
        if head == V2_MAGIC:
            return tail[0] ^ 0xFF
    except Exception:
        pass
    return None


def auto_derive_xor_key(attach_dir: str) -> int:
    """从附件目录中的多个 V2 文件统计推导 XOR 密钥。"""
    import glob
    from collections import Counter
    pattern = os.path.join(attach_dir, '*', '*', 'Img', '*_t.dat')
    files = sorted(glob.glob(pattern), key=os.path.getmtime, reverse=True)
    counts = Counter()
    for f in files[:32]:
        try:
            sz = os.path.getsize(f)
            with open(f, 'rb') as fp:
                fp.seek(0)
                h = fp.read(6)
                fp.seek(sz - 2)
                t = fp.read(2)
            if h == V2_MAGIC and len(t) == 2:
                key = t[0] ^ 0xFF
                counts[key] += 1
        except Exception:
            continue
    if counts:
        most_common = counts.most_common(1)[0][0]
        logger.info(f"[ImageDecrypt] Derived XOR key: 0x{most_common:02x} (count={counts[most_common]})")
        return most_common
    return None


def decrypt_v2_file(filepath: str, aes_key: bytes = None, xor_key: int = None) -> bytes:
    """解密 V2 格式的 .dat 文件，返回原始图片数据。

    如果 aes_key 为 None，则只解密 XOR 部分（头部 AES 部分保持密文），
    适用于在密钥可用前进行最大努力恢复。
    """
    with open(filepath, 'rb') as f:
        data = f.read()

    if len(data) < 15 or data[:6] != V2_MAGIC:
        # 不是 V2 格式，返回原始数据
        return data

    sig, aes_size, xor_size = struct.unpack_from('<6sLL', data)
    # flag_byte = data[14]

    # 畸形头可能声明超大长度，先做边界校验，避免负索引与超大分配
    if aes_size > len(data) - 15 or xor_size > len(data) - 15:
        logger.warning(f"[ImageDecrypt] 非法 V2 头: size={len(data)} aes={aes_size} xor={xor_size}")
        return data

    # 对齐到 16 字节边界
    aligned = aes_size
    aligned -= ~(~aes_size % 16)  # ceil to 16
    aligned = max(0, min(aligned, len(data) - 15 - xor_size))

    result_parts = []

    # 1. AES 部分
    if aes_key and aes_size > 0:
        offset = 15
        aes_data = data[offset:offset + aligned]
        try:
            cipher = AES.new(aes_key, AES.MODE_ECB)
            decrypted = cipher.decrypt(aes_data)
            # 去除 PKCS7 填充
            try:
                decrypted = Padding.unpad(decrypted, AES.block_size)
            except ValueError:
                # 如果无法 unpad（可能在 aes_size != aligned 时有额外数据），
                # 尝试只保留原始 aes_size 长度
                pass
            result_parts.append(decrypted)
        except Exception as e:
            logger.warning(f"[ImageDecrypt] AES decrypt failed: {e}")
            result_parts.append(data[15:15 + aligned])
    else:
        # 无密钥：保留密文
        result_parts.append(data[15:15 + aligned])

    # 2. 明文部分
    raw_start = 15 + aligned
    raw_end = len(data) - xor_size
    if raw_start < raw_end:
        result_parts.append(data[raw_start:raw_end])

    # 3. XOR 部分
    if xor_key is not None and xor_size > 0:
        xor_start = len(data) - xor_size
        xor_data = data[xor_start:]
        result_parts.append(bytes(b ^ xor_key for b in xor_data))
    elif xor_size > 0:
        xor_start = len(data) - xor_size
        result_parts.append(data[xor_start:])

    return b''.join(result_parts)


def decrypt_v2_data(data: bytes, aes_key: bytes = None, xor_key: int = None) -> bytes:
    """同 decrypt_v2_file，但接受内存中的数据。"""
    if len(data) < 15 or data[:6] != V2_MAGIC:
        return data

    sig, aes_size, xor_size = struct.unpack_from('<6sLL', data)
    if aes_size > len(data) - 15 or xor_size > len(data) - 15:
        logger.warning(f"[ImageDecrypt] 非法 V2 头(data): size={len(data)} aes={aes_size} xor={xor_size}")
        return data
    aligned = aes_size
    aligned -= ~(~aes_size % 16)
    aligned = max(0, min(aligned, len(data) - 15 - xor_size))

    result_parts = []

    if aes_key and aes_size > 0:
        offset = 15
        aes_data = data[offset:offset + aligned]
        try:
            cipher = AES.new(aes_key, AES.MODE_ECB)
            decrypted = cipher.decrypt(aes_data)
            try:
                decrypted = Padding.unpad(decrypted, AES.block_size)
            except ValueError:
                pass
            result_parts.append(decrypted)
        except Exception:
            result_parts.append(data[15:15 + aligned])
    else:
        result_parts.append(data[15:15 + aligned])

    raw_start = 15 + aligned
    raw_end = len(data) - xor_size
    if raw_start < raw_end:
        result_parts.append(data[raw_start:raw_end])

    if xor_key is not None and xor_size > 0:
        xor_start = len(data) - xor_size
        xor_data = data[xor_start:]
        result_parts.append(bytes(b ^ xor_key for b in xor_data))
    elif xor_size > 0:
        xor_start = len(data) - xor_size
        result_parts.append(data[xor_start:])

    return b''.join(result_parts)


def get_image_info(filepath: str) -> dict:
    """返回图片文件的元信息。"""
    try:
        with open(filepath, 'rb') as f:
            head = f.read(31)
    except Exception:
        return {'error': 'unreadable'}

    if len(head) < 6:
        return {'error': 'too_short'}

    if head[:6] != V2_MAGIC:
        # 检查是否是已知图片格式
        for magic, fmt in [(b'\xff\xd8\xff', 'JPEG'), (b'\x89PNG', 'PNG'),
                           (b'GIF8', 'GIF'), (b'RIFF', 'WEBP'), (b'BM', 'BMP')]:
            if head[:len(magic)] == magic:
                return {'format': fmt, 'encrypted': False}
        return {'format': 'unknown', 'encrypted': False}

    sig, aes_size, xor_size = struct.unpack_from('<6sLL', head)
    return {
        'format': 'V2',
        'encrypted': True,
        'aes_size': aes_size,
        'xor_size': xor_size,
        'file_size': os.path.getsize(filepath),
    }
