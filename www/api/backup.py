# -*- coding: utf-8 -*-
"""
配置备份 + 微信聊天记录备份管理
"""
import json
import os
import base64
import shutil
import subprocess
from datetime import datetime
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from .config import (
    ENV_FILE, PROXY_FILE, TEMPLATE_FILE, DDNS_CONFIG,
    BACKUP_DIR, CHAT_BACKUP_DIR, CHAT_FILES_DIR,
    SSL_DIR, WECHAT_ROOT, CONFIG_DIR, load_env,
    CHANNELS_FILE, PANEL_PASS_FILE
)

# OpenClaw 配置路径
OPENCLAW_JSON = os.path.expanduser("~/.openclaw/openclaw.json")
OPENCLAW_AUTH = os.path.expanduser("~/.openclaw/auth-profiles.json")
IMAGE_KEY_FILE = "/wechat/image_aes_key.txt"
# 反向代理 Caddy 配置（nginx 已迁 Caddy）
CADDY_FILE = "/etc/caddy/Caddyfile"


def _safe_extract(zf, root, prefix=None, max_ratio=50, max_total=2*1024*1024*1024):
    """安全解压：逐条校验目标路径，可选只解压指定前缀下的成员。

    同时防御 Zip Bomb：
    - max_ratio：解压后体积 / 原包体积，超过即拒绝（默认 50x）
    - max_total：总解压体积硬上限（默认 2GB）
    """
    root_abs = os.path.abspath(root)
    # 先预扫一遍：计算总压缩比 + 路径校验
    total_uncompressed = 0
    total_compressed = 0
    for info in zf.infolist():
        if prefix and not (info.filename.startswith(prefix) or info.filename == 'image_aes_key.txt'):
            continue
        total_uncompressed += info.file_size
        total_compressed += info.compress_size or info.file_size
        dest = os.path.abspath(os.path.join(root, info.filename))
        if not (dest == root_abs or dest.startswith(root_abs + os.sep)):
            raise ValueError('备份包含非法路径: %s' % info.filename)
    if total_uncompressed > max_total:
        raise ValueError('备份解压后体积 %.1fGB 超过上限 2GB' % (total_uncompressed / (1024**3)))
    if total_compressed > 0 and total_uncompressed / total_compressed > max_ratio:
        raise ValueError('备份压缩比 %.1fx 超过上限 %dx（疑似 Zip Bomb）' % (total_uncompressed / total_compressed, max_ratio))
    for info in zf.infolist():
        if prefix and not (info.filename.startswith(prefix) or info.filename == 'image_aes_key.txt'):
            continue
        member = info.filename
        if member.endswith('/'):
            os.makedirs(os.path.abspath(os.path.join(root, member)), exist_ok=True)
            continue
        dest = os.path.abspath(os.path.join(root, member))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with zf.open(member) as src, open(dest, 'wb') as out:
            out.write(src.read())


def _snapshot_memotrace(zf):
    if os.path.isdir(MEMOTRACE_DATA):
        for root, _, files in os.walk(MEMOTRACE_DATA):
            if 'decrypted_cache' in root:
                continue
            for file in files:
                full = os.path.join(root, file)
                zf.write(full, os.path.relpath(full, WECHAT_ROOT))
    for key_name in MEMOTRACE_KEY_FILES:
        key_path = os.path.join(MEMOTRACE_DIR, key_name)
        if os.path.exists(key_path):
            zf.write(key_path, os.path.relpath(key_path, WECHAT_ROOT))
    if os.path.exists(IMAGE_KEY_FILE):
        zf.write(IMAGE_KEY_FILE, os.path.relpath(IMAGE_KEY_FILE, WECHAT_ROOT))


def _snapshot_config_files(file_map):
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    root = os.path.join(BACKUP_DIR, f'config_restore_before_{ts}')
    targets = set(file_map.values())
    targets.update(os.path.join(SSL_DIR, n) for n in ('full.crt', 'private.key'))
    for target in targets:
        if not os.path.isfile(target):
            continue
        dest = os.path.join(root, os.path.relpath(target, WECHAT_ROOT))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(target, dest)
    return root


# ========== 加密工具 ==========
def backup_derive_key(password, salt=None):
    if salt is None:
        salt = os.urandom(16)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=480000)
    key = base64.urlsafe_b64encode(kdf.derive(password.encode('utf-8')))
    return Fernet(key), salt


def backup_encrypt(plaintext, password):
    fernet, salt = backup_derive_key(password)
    ciphertext = fernet.encrypt(plaintext.encode('utf-8'))
    return salt + ciphertext


def backup_decrypt(data, password):
    salt = data[:16]
    ciphertext = data[16:]
    fernet, _ = backup_derive_key(password, salt)
    return fernet.decrypt(ciphertext).decode('utf-8')


# ========== 配置备份 ==========
AUTO_BACKUP_DIR = os.path.join(CHAT_BACKUP_DIR, 'auto')


def auto_backup_list():
    """自动备份（cron 生成的 wechat-config-*.tar.gz）列表，带来源标记。"""
    os.makedirs(AUTO_BACKUP_DIR, exist_ok=True)
    files = []
    for f in sorted(os.listdir(AUTO_BACKUP_DIR), reverse=True):
        if f.startswith('wechat-config-') and f.endswith('.tar.gz'):
            fpath = os.path.join(AUTO_BACKUP_DIR, f)
            stat = os.stat(fpath)
            files.append({
                'name': f, 'label': f[:-7], 'source': 'auto', 'kind': 'config',
                'size': stat.st_size,
                'size_str': f'{stat.st_size / 1024 / 1024:.1f} MB',
                'time': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            })
    return files


def backup_list():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    files = []
    for f in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if f.endswith('.bin'):
            fpath = os.path.join(BACKUP_DIR, f)
            stat = os.stat(fpath)
            files.append({
                'name': f,
                'label': f[:-4],
                'source': 'manual',
                'size': stat.st_size,
                'size_str': f'{stat.st_size / 1024:.1f} KB' if stat.st_size < 1024 * 1024
                else f'{stat.st_size / 1024 / 1024:.1f} MB',
                'time': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            })
    return files


def backup_create(password, notify=True):
    """创建系统配置备份。

    notify=False 时不自行发通知（由 local_backup 统一在上传完成后发，
    避免同一次备份收到两条消息）。
    """
    if not password or len(password.strip()) < 4:
        return False, '', '密码至少4位'
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    fname = f'wechat_backup_{ts}.bin'
    fpath = os.path.join(BACKUP_DIR, fname)

    configs = {}
    file_count = 0
    # 基础配置文件
    for src in [ENV_FILE, PROXY_FILE, TEMPLATE_FILE]:
        if os.path.exists(src):
            with open(src, 'r') as rf:
                configs[os.path.basename(src)] = rf.read()
            file_count += 1
    # SSL 证书
    for ssl_f in ['full.crt', 'private.key']:
        sp = os.path.join(SSL_DIR, ssl_f)
        if os.path.exists(sp):
            with open(sp, 'r') as rf:
                configs['ssl_' + ssl_f] = rf.read()
            file_count += 1
    # DDNS 配置
    if os.path.exists(DDNS_CONFIG):
        with open(DDNS_CONFIG, 'r') as rf:
            configs[os.path.basename(DDNS_CONFIG)] = rf.read()
        file_count += 1
    # ── 新增：运维面板敏感配置 ──
    # 通知渠道配置（含 API Key、Token、密码等）
    if os.path.exists(CHANNELS_FILE):
        with open(CHANNELS_FILE, 'r', encoding='utf-8') as rf:
            configs[os.path.basename(CHANNELS_FILE)] = rf.read()
        file_count += 1
    # 注意：面板管理密码（.panel_passwd）已改为 pbkdf2 哈希单向存储，
    # 不再纳入备份导出，避免备份持有者离线爆破；恢复时也跳过该文件。
    # 微信图片解密密钥
    if os.path.exists(IMAGE_KEY_FILE):
        with open(IMAGE_KEY_FILE, 'r') as rf:
            configs[os.path.basename(IMAGE_KEY_FILE)] = rf.read()
        file_count += 1
    # OpenClaw 模型/AI 配置（含 API Key）
    if os.path.exists(OPENCLAW_JSON):
        with open(OPENCLAW_JSON, 'r') as rf:
            configs['openclaw.json'] = rf.read()
        file_count += 1
    # OpenClaw 认证配置
    if os.path.exists(OPENCLAW_AUTH):
        with open(OPENCLAW_AUTH, 'r') as rf:
            configs['openclaw_auth.json'] = rf.read()
        file_count += 1
    # 反向代理 Caddy 配置（站点/反代规则）
    if os.path.exists(CADDY_FILE):
        with open(CADDY_FILE, 'r', encoding='utf-8') as rf:
            configs['Caddyfile'] = rf.read()
        file_count += 1

    if file_count == 0:
        return False, '', '没有可备份的配置文件'

    backup = {'version': 3, 'created_at': datetime.now().isoformat(), 'file_count': file_count, 'configs': configs}
    plaintext = json.dumps(backup, ensure_ascii=False)
    encrypted = backup_encrypt(plaintext, password.strip())

    with open(fpath, 'wb') as wf:
        wf.write(encrypted)

    size = os.path.getsize(fpath)
    size_str = f'{size / 1024:.1f} KB'
    # 备份包含的内容清单（兼容旧模板变量 {backup_items}）
    item_names = list(configs.keys())
    items_text = '\n'.join('• ' + n for n in item_names) if item_names else '（无）'
    if notify:
        try:
            from . import notification
            notification.send_event(
                'backup_done',
                backup_type='系统配置备份',
                backup_file=fname,
                backup_size=size_str,
                upload_summary='未上传',
                upload_details='',
                file_count=str(file_count),
                backup_items=items_text,
            )
        except Exception:
            import traceback; traceback.print_exc()
            pass
    return True, fpath, f'备份成功: {fname} ({size_str}, {file_count} 个文件)'


def backup_delete(name):
    fname = os.path.basename(name)
    fpath = os.path.join(BACKUP_DIR, fname)
    if os.path.exists(fpath) and fname.endswith('.bin'):
        os.remove(fpath)
        return True, f'已删除: {fname}'
    return False, '备份文件不存在'


def backup_import_restore(file_data, password):
    if not password or len(password.strip()) < 4:
        return False, '密码至少4位'
    file_map = {
        'env.sh': ENV_FILE,
        'proxy.json': PROXY_FILE,
        'notify_templates.json': TEMPLATE_FILE,
        '.ddns_go_config.yaml': DDNS_CONFIG,
        # ── 新增：面板敏感配置 ──
        'notify_channels.json': CHANNELS_FILE,
        'image_aes_key.txt': IMAGE_KEY_FILE,
        'openclaw.json': OPENCLAW_JSON,
        'openclaw_auth.json': OPENCLAW_AUTH,
        'Caddyfile': CADDY_FILE,
    }
    try:
        plaintext = backup_decrypt(file_data, password.strip())
    except Exception:
        import traceback; traceback.print_exc()
        return False, '密码错误或备份文件损坏'

    try:
        data = json.loads(plaintext)
        configs = data.get('configs', {})
        if not configs:
            return False, '备份中没有配置数据'
        try:
            snapshot_root = _snapshot_config_files(file_map)
        except Exception:
            snapshot_root = ''
        restored = []
        for key, content in configs.items():
            if key in file_map:
                target = file_map[key]
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, 'w', encoding='utf-8') as f:
                    f.write(content)
                restored.append(key)
            elif key.startswith('ssl_'):
                ssl_name = key[4:]
                # 防路径穿越：剥离任何目录成分，仅允许白名单文件名
                ssl_name = os.path.basename(ssl_name)
                if ssl_name not in ('full.crt', 'private.key'):
                    continue
                target = os.path.join(SSL_DIR, ssl_name)
                os.makedirs(SSL_DIR, exist_ok=True)
                with open(target, 'w', encoding='utf-8') as f:
                    f.write(content)
                restored.append(ssl_name)
        if not restored:
            return False, '备份中没有可恢复的配置文件'
        msg = f'已恢复 {len(restored)} 个文件: {", ".join(restored)}'
        if snapshot_root:
            msg += f'；恢复前快照: {snapshot_root}'
        msg += '；请重启相关服务使配置生效'
        return True, msg
    except json.JSONDecodeError:
        return False, '备份数据格式错误'
    except Exception as e:
        return False, f'恢复失败: {str(e)}'


# ========== 微信聊天记录备份 ==========
def chat_backup_list():
    os.makedirs(CHAT_BACKUP_DIR, exist_ok=True)
    files = []
    for f in sorted(os.listdir(CHAT_BACKUP_DIR), reverse=True):
        if f.endswith('.zip') and (f.startswith('wechat_backup_') or f.startswith('memotrace_backup_')):
            fpath = os.path.join(CHAT_BACKUP_DIR, f)
            stat = os.stat(fpath)
            files.append({
                'name': f,
                'label': f[:-4],
                'kind': 'memotrace' if f.startswith('memotrace_backup_') else 'chat',
                'source': 'manual',
                'size': stat.st_size,
                'size_str': f'{stat.st_size / 1024:.1f} KB' if stat.st_size < 1024 * 1024 * 1024
                else f'{stat.st_size / (1024 * 1024 * 1024):.1f} GB',
                'time': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            })
    return files


def chat_backup_create():
    os.makedirs(CHAT_BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    fname = f'wechat_backup_{ts}.zip'
    fpath = os.path.join(CHAT_BACKUP_DIR, fname)

    if not os.path.isdir(CHAT_FILES_DIR):
        return False, '', '聊天记录目录不存在'

    file_count = 0
    for item in os.listdir(CHAT_FILES_DIR):
        if os.path.isfile(os.path.join(CHAT_FILES_DIR, item)):
            file_count += 1

    if file_count == 0:
        return False, '', '没有可备份的聊天记录文件'

    try:
        import zipfile
        with zipfile.ZipFile(fpath, 'w', zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(CHAT_FILES_DIR):
                for file in files:
                    full_path = os.path.join(root, file)
                    arcname = os.path.relpath(full_path, WECHAT_ROOT)
                    zf.write(full_path, arcname)
        size = os.path.getsize(fpath)
        return True, fpath, f'备份成功: {fname} ({size / 1024:.1f} KB, {file_count} 个文件)'
    except Exception as e:
        return False, '', f'备份失败: {str(e)}'


def full_backup_create(password):
    """全盘备份 = 系统配置(A) + 微信原始数据(B)，tar → GPG AES256 加密生成 .bin。

    注意：不能用 tar 管道 gpg --passphrase-fd 0 —— 管道里 gpg 的 stdin 被 tar 输出吃掉，
    Python subprocess.input 进的是 bash 自己的 stdin，gpg 收到的是加密数据本身当密码，
    导致加密成功但解密 Bad session key。必须先 tar 到临时文件，再单独加密。
    """
    if not password or len(password.strip()) < 4:
        return False, '', '密码至少4位'
    import tempfile
    os.makedirs(CHAT_BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    fname = f'wechat_full_{ts}.bin'
    fpath = os.path.join(CHAT_BACKUP_DIR, fname)
    tmp = os.path.join(tempfile.gettempdir(), f'wechat_full_{ts}.tar')
    tar_cmd = "tar -cf '%s' -C /wechat config/env.sh www/config program/openclaw " \
              "www/memotrace/db_key.txt www/memotrace/all_keys.json image_aes_key.txt files 2>/dev/null" % tmp
    gpg_cmd = ("printf %%s '%s' | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 "
               "--symmetric --cipher-algo AES256 -o '%s' '%s' && rm -f '%s'") % (
        password.strip().replace("'", "'\\''"), fpath, tmp, tmp)
    try:
        p1 = subprocess.run(['/bin/bash', '-c', tar_cmd], capture_output=True, timeout=3600)
        if p1.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
            return False, '', '全盘备份失败(tar): ' + ((p1.stderr or p1.stdout or b'').decode(errors='ignore')[-200:] or '未知错误')
        p2 = subprocess.run(['/bin/bash', '-c', gpg_cmd], capture_output=True, timeout=7200)
        # 清理临时文件（无论成败）
        if os.path.exists(tmp): os.remove(tmp)
        if p2.returncode != 0 or not os.path.exists(fpath) or os.path.getsize(fpath) == 0:
            return False, '', '全盘备份失败(gpg): ' + ((p2.stderr or p2.stdout or b'').decode(errors='ignore')[-200:] or '未知错误')
        os.chmod(fpath, 0o600)
        size = os.path.getsize(fpath)
        return True, fpath, f'全盘备份成功: {fname} ({size / 1024 / 1024 / 1024:.2f} GB)'
    except Exception as e:
        if os.path.exists(tmp):
            try: os.remove(tmp)
            except: pass
        return False, '', f'全盘备份失败: {e}'


MEMOTRACE_DIR = '/wechat/www/memotrace'
MEMOTRACE_DATA = os.path.join(MEMOTRACE_DIR, 'data')
MEMOTRACE_KEY_FILES = ['db_key.txt', 'all_keys.json']


def memotrace_backup_create():
    """备份 MemoTrace 分析结果、密钥与导出数据（不含原始微信数据库）。"""
    os.makedirs(CHAT_BACKUP_DIR, exist_ok=True)
    if not os.path.isdir(MEMOTRACE_DATA):
        return False, '', 'MemoTrace 数据目录不存在'
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    fname = f'memotrace_backup_{ts}.zip'
    fpath = os.path.join(CHAT_BACKUP_DIR, fname)
    count = 0
    try:
        import zipfile
        with zipfile.ZipFile(fpath, 'w', zipfile.ZIP_DEFLATED) as zf:
            for root, _, files in os.walk(MEMOTRACE_DATA):
                # 跳过解密缓存（体积大且可重建）
                if 'decrypted_cache' in root:
                    continue
                for file in files:
                    full = os.path.join(root, file)
                    zf.write(full, os.path.relpath(full, WECHAT_ROOT))
                    count += 1
            for key_name in MEMOTRACE_KEY_FILES:
                key_path = os.path.join(MEMOTRACE_DIR, key_name)
                if os.path.exists(key_path):
                    zf.write(key_path, os.path.relpath(key_path, WECHAT_ROOT))
                    count += 1
            if os.path.exists(IMAGE_KEY_FILE):
                zf.write(IMAGE_KEY_FILE, os.path.relpath(IMAGE_KEY_FILE, WECHAT_ROOT))
                count += 1
        size = os.path.getsize(fpath)
        return True, fpath, f'备份成功: {fname} ({size / 1024 / 1024:.1f} MB, {count} 个文件)'
    except Exception as e:
        if os.path.exists(fpath):
            try: os.remove(fpath)
            except Exception: pass
        return False, '', f'备份失败: {str(e)}'


def chat_backup_delete(name):
    fname = os.path.basename(name)
    fpath = os.path.join(CHAT_BACKUP_DIR, fname)
    if os.path.exists(fpath) and fname.endswith('.zip'):
        os.remove(fpath)
        return True, f'已删除: {fname}'
    return False, '备份文件不存在'


def memotrace_backup_restore(name):
    """只恢复 MemoTrace 数据与密钥，不清空微信聊天记录。"""
    import zipfile
    fname = os.path.basename(name)
    if not fname.startswith('memotrace_backup_') or not fname.endswith('.zip'):
        return False, '不是 MemoTrace 备份包'
    fpath = os.path.join(CHAT_BACKUP_DIR, fname)
    if not os.path.isfile(fpath):
        return False, '备份文件不存在'
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    auto_bk = os.path.join(CHAT_BACKUP_DIR, f'memotrace_backup_before_restore_{ts}.zip')
    try:
        with zipfile.ZipFile(auto_bk, 'w', zipfile.ZIP_DEFLATED) as zf:
            _snapshot_memotrace(zf)
    except Exception as e:
        return False, f'自动备份当前 MemoTrace 数据失败: {str(e)}'
    try:
        with zipfile.ZipFile(fpath, 'r') as zf:
            _safe_extract(zf, WECHAT_ROOT, prefix='www/memotrace/')
        return True, f'MemoTrace 恢复完成（已快照到 {os.path.basename(auto_bk)}）'
    except Exception as e:
        return False, f'恢复失败: {str(e)}'


def chat_backup_restore(name):
    fname = os.path.basename(name)
    if fname.startswith('memotrace_backup_'):
        return False, 'MemoTrace 备份需使用专用恢复入口，避免清空聊天记录'
    fpath = os.path.join(CHAT_BACKUP_DIR, fname)
    if not os.path.exists(fpath) or not fname.endswith('.zip'):
        return False, '备份文件不存在'

    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    auto_bk = os.path.join(CHAT_BACKUP_DIR, f'wechat_backup_before_restore_{ts}.zip')
    try:
        import zipfile
        with zipfile.ZipFile(auto_bk, 'w', zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(CHAT_FILES_DIR):
                for file in files:
                    full_path = os.path.join(root, file)
                    zf.write(full_path, os.path.relpath(full_path, WECHAT_ROOT))
    except Exception as e:
        return False, f'自动备份当前记录失败: {str(e)}'

    try:
        # 先解压到临时目录，成功后再清空原目录，避免解压失败导致数据丢失（TOCTOU 原子性）
        tmp_root = os.path.join(CHAT_BACKUP_DIR, f'.restore_tmp_{ts}')
        os.makedirs(tmp_root, exist_ok=True)
        with zipfile.ZipFile(fpath, 'r') as zf:
            _safe_extract(zf, tmp_root)

        # 解压成功，清空原目录
        for item in os.listdir(CHAT_FILES_DIR):
            item_path = os.path.join(CHAT_FILES_DIR, item)
            if os.path.isfile(item_path):
                os.remove(item_path)
            elif os.path.isdir(item_path):
                shutil.rmtree(item_path)

        # 原子替换：把 tmp_root 下解压出来的文件移回 CHAT_FILES_DIR
        for item in os.listdir(tmp_root):
            shutil.move(os.path.join(tmp_root, item), os.path.join(CHAT_FILES_DIR, item))
        os.rmdir(tmp_root)

        return True, f'恢复完成 (已自动备份当前记录到 {auto_bk})'
    except Exception as e:
        # 解压失败：清理临时目录，原目录保持不动
        try:
            if os.path.exists(tmp_root):
                shutil.rmtree(tmp_root)
        except Exception:
            import traceback; traceback.print_exc()
        return False, f'恢复失败: {str(e)}（原目录未清空，数据安全）'


def chat_backup_import(file_data):
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    auto_bk = os.path.join(CHAT_BACKUP_DIR, f'wechat_backup_before_import_{ts}.zip')
    try:
        import zipfile
        with zipfile.ZipFile(auto_bk, 'w', zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(CHAT_FILES_DIR):
                for file in files:
                    full_path = os.path.join(root, file)
                    zf.write(full_path, os.path.relpath(full_path, WECHAT_ROOT))
    except Exception:
        import traceback; traceback.print_exc()
        pass

    import_bk = os.path.join(CHAT_BACKUP_DIR, f'wechat_backup_imported_{ts}.zip')
    try:
        import zipfile
        with open(import_bk, 'wb') as f:
            f.write(file_data)

        with zipfile.ZipFile(import_bk, 'r') as zf:
            pass

        for item in os.listdir(CHAT_FILES_DIR):
            item_path = os.path.join(CHAT_FILES_DIR, item)
            if os.path.isfile(item_path):
                os.remove(item_path)
            elif os.path.isdir(item_path):
                shutil.rmtree(item_path)

        with zipfile.ZipFile(import_bk, 'r') as zf:
            _safe_extract(zf, WECHAT_ROOT)

        return True, f'导入成功: {os.path.basename(import_bk)}'
    except zipfile.BadZipFile:
        if os.path.exists(import_bk):
            os.remove(import_bk)
        return False, '文件不是有效的zip格式'
    except Exception as e:
        return False, f'导入失败: {str(e)}'
