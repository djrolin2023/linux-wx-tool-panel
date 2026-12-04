#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图片 AES 密钥自动守护：优先离线推导，失败再回退微信内存抓取。

由 wechat-heart.service 每轮调用（或 systemd timer 每 2 分钟调用）。
离线推导不依赖「用户先在微信里看过图片」，因此微信重启后可自动恢复。
只有离线推导失败时才回退到扫 /proc/<pid>/mem。
"""
import os
import re
import subprocess
import sys
import time

KEY_FILE = '/wechat/image_aes_key.txt'
LOG_FILE = '/wechat/logs/image_key_guard.log'
MEMOTRACE_ROOT = '/wechat/www/memotrace'
DERIVE_FILE = os.path.join(MEMOTRACE_ROOT, 'app', 'util', 'image_key_derive.py')
FINDER = os.path.join(MEMOTRACE_ROOT, 'app', 'util', 'find_image_key.py')
TIMEOUT = 90


def log(msg):
    line = f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg}\n'
    try:
        with open(LOG_FILE, 'a') as f:
            f.write(line)
    except Exception:
        pass
    print(line, end='')


def _derive_module_code():
    """以独立脚本方式加载推导模块，绕开 app.util.__init__ 的 PyQt5 依赖。"""
    return (
        'import sys, importlib.util\n'
        f'sys.path.insert(0, {MEMOTRACE_ROOT!r})\n'
        'spec = importlib.util.spec_from_file_location("image_key_derive", '
        f'{DERIVE_FILE!r})\n'
        'k = importlib.util.module_from_spec(spec)\n'
        'spec.loader.exec_module(k)\n'
    )


def _run_probe(extra_code):
    code = _derive_module_code() + extra_code
    try:
        result = subprocess.run([sys.executable, '-c', code],
                                capture_output=True, text=True, timeout=TIMEOUT)
        return result.stdout or ''
    except subprocess.TimeoutExpired:
        log('[Guard] 探测超时')
    except Exception as e:
        log(f'[Guard] 探测异常: {e}')
    return ''


def key_format_valid():
    """仅校验密钥文件格式（不证明可用）。"""
    if not os.path.exists(KEY_FILE):
        return False
    try:
        with open(KEY_FILE) as f:
            lines = [l.strip() for l in f if l.strip() and not l.startswith('#')]
        return any(re.fullmatch(r'[A-Za-z0-9]{16}|[A-Za-z0-9]{32}', l) for l in lines)
    except Exception:
        return False


def current_key_valid():
    """用磁盘 V2 样本校验当前密钥是否仍能解密。"""
    out = _run_probe(
        'cur, _, _ = k.read_current_key()\n'
        'samples = k.collect_samples()\n'
        "print('VALID' if cur and samples and k.verify_keys(cur, samples) else 'INVALID')\n"
    )
    return out.strip() == 'VALID'


def derive_offline():
    """离线推导并原子写入密钥文件。"""
    out = _run_probe(
        'r = k.derive_and_verify()\n'
        "print('OK' if r and k.write_key_file(r[0], r[1]) else 'FAIL')\n"
    )
    if out.strip() == 'OK':
        os.chmod(KEY_FILE, 0o600)
        return True
    return False


def _save_xor_line():
    if not os.path.exists(KEY_FILE):
        return ''
    try:
        with open(KEY_FILE) as f:
            for line in f:
                if line.strip().startswith('XOR_KEY='):
                    return line.strip() + '\n'
    except Exception:
        pass
    return ''


def _scan_memory():
    """回退路径：从微信进程内存抓取密钥。"""
    xor_line = _save_xor_line()
    try:
        result = subprocess.run([sys.executable, FINDER],
                                capture_output=True, text=True, timeout=TIMEOUT)
        if result.returncode == 0 and key_format_valid():
            if xor_line:
                try:
                    with open(KEY_FILE) as f:
                        aes = f.read().strip()
                    with open(KEY_FILE, 'w') as f:
                        f.write(aes + '\n' + xor_line)
                except Exception:
                    pass
            log('[Guard] 内存抓取成功并已更新')
            return True
        tail = (result.stderr or result.stdout or '').strip().splitlines()[-3:]
        log('[Guard] 内存抓取失败: ' + ' | '.join(tail))
    except subprocess.TimeoutExpired:
        log('[Guard] 内存抓取超时（微信内存中暂无密钥）')
    except Exception as e:
        log(f'[Guard] 内存抓取异常: {e}')
    return False


def main():
    if key_format_valid() and current_key_valid():
        return 0

    log('[Guard] 密钥缺失或已失效，尝试离线推导...')
    if derive_offline():
        log('[Guard] 离线推导成功并已更新密钥')
        return 0

    log('[Guard] 离线推导失败，回退从微信内存抓取...')
    return 0 if _scan_memory() else 1


if __name__ == '__main__':
    sys.exit(main())
