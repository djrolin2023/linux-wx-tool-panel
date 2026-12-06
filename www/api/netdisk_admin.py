# -*- coding: utf-8 -*-
"""OpenAList Lite：基于 rclone 的多网盘可视化管理。

面板和终端共用同一份 ~/.config/rclone/rclone.conf：
  - 面板调 rclone config create / delete / show / lsf（只走 CLI）
  - 用户也可以直接终端 rclone config
两套入口互不干扰，最终效果一致。

支持 8 种常用云盘 + 自定义 type。每种 type 需填的字段由 TYPE_SCHEMA 定义。
"""
import json
import re
import subprocess

from . import config as cfg


# ── 云盘类型 schema（面板动态渲染表单用） ──
# key 是 rclone type 名，value 是面板展示 + 字段定义
# 字段 type: text / password（输入框类型） / select（下拉）
TYPE_SCHEMA = {
    'aliyundrive': {
        'label': '阿里云盘', 'icon': '☁️',
        'desc': '国内主流，需阿里云开放平台 App ID/Secret',
        'fields': [
            {'key': 'client_id', 'label': 'App ID', 'type': 'text', 'required': True},
            {'key': 'client_secret', 'label': 'App Secret', 'type': 'password', 'required': True},
            {'key': 'refresh_token', 'label': 'Refresh Token', 'type': 'text', 'required': True,
             'hint': '首次授权后通过 aliyunpan login 获取，或 rclone 引导自动获取'},
        ],
    },
    'baidunetdisk': {
        'label': '百度网盘', 'icon': '🟦',
        'desc': '百度云盘官方支持，需 OAuth 授权',
        'fields': [
            {'key': 'app_id', 'label': 'App ID', 'type': 'text', 'required': True},
            {'key': 'app_secret', 'label': 'App Secret', 'type': 'password', 'required': True},
            {'key': 'refresh_token', 'label': 'Refresh Token', 'type': 'text', 'required': True},
        ],
    },
    'onedrive': {
        'label': 'OneDrive', 'icon': '📄',
        'desc': '微软云盘（需科学上网）',
        'fields': [
            {'key': 'client_id', 'label': 'Client ID', 'type': 'text', 'required': True},
            {'key': 'client_secret', 'label': 'Client Secret', 'type': 'password', 'required': True},
            {'key': 'refresh_token', 'label': 'Refresh Token', 'type': 'text', 'required': True},
        ],
    },
    'webdav': {
        'label': 'WebDAV（通用）', 'icon': '🔗',
        'desc': '坚果云 / 天翼云 / 群晖 / 自建 WebDAV 都用这个',
        'fields': [
            {'key': 'url', 'label': 'WebDAV URL', 'type': 'text', 'required': True,
             'placeholder': 'https://dav.jianguoyun.com/dav/'},
            {'key': 'user', 'label': '用户名', 'type': 'text', 'required': True},
            {'key': 'pass', 'label': '密码', 'type': 'password', 'required': True},
        ],
    },
    's3': {
        'label': 'S3 兼容（腾讯云 COS / 阿里云 OSS / MinIO）', 'icon': '🪣',
        'desc': '对象存储类云盘，支持所有 S3 兼容服务',
        'fields': [
            {'key': 'provider', 'label': '供应商', 'type': 'select', 'required': True,
             'options': ['Alibaba', 'Tencent', 'Minio', 'Other']},
            {'key': 'endpoint', 'label': 'Endpoint', 'type': 'text', 'required': True,
             'placeholder': 'oss-cn-hangzhou.aliyuncs.com'},
            {'key': 'access_key_id', 'label': 'Access Key', 'type': 'text', 'required': True},
            {'key': 'secret_access_key', 'label': 'Secret Key', 'type': 'password', 'required': True},
        ],
    },
    'b2': {
        'label': 'Backblaze B2（海外便宜）', 'icon': '💾',
        'desc': '海外性价比高的对象存储',
        'fields': [
            {'key': 'account', 'label': 'Account ID', 'type': 'text', 'required': True},
            {'key': 'key', 'label': 'Application Key', 'type': 'password', 'required': True},
        ],
    },
    'dropbox': {
        'label': 'Dropbox', 'icon': '📦',
        'desc': '国际主流云盘（需科学上网）',
        'fields': [
            {'key': 'client_id', 'label': 'App Key', 'type': 'text', 'required': True},
            {'key': 'client_secret', 'label': 'App Secret', 'type': 'password', 'required': True},
            {'key': 'refresh_token', 'label': 'Refresh Token', 'type': 'text', 'required': True},
        ],
    },
}


# ── 底层工具 ──
def _run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, 'rclone 未安装'
    except subprocess.TimeoutExpired:
        return False, '命令超时'
    out = ((p.stdout or '') + (p.stderr or '')).strip()
    return p.returncode == 0, out


def _rclone_installed():
    try:
        subprocess.run(['rclone', 'version'], capture_output=True, text=True, timeout=10)
        return True
    except Exception:
        return False


def _parse_rclone_conf():
    """直接读 ~/.config/rclone/rclone.conf 来拿每个 remote 的 type（rclone listremotes 只有名字）。"""
    from pathlib import Path
    conf_path = Path.home() / '.config' / 'rclone' / 'rclone.conf'
    if not conf_path.exists():
        return {}
    remotes = {}
    current = None
    try:
        for line in conf_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            m = re.match(r'^\[(.+)\]$', line)
            if m:
                current = m.group(1)
                remotes[current] = {'type': 'unknown', 'fields': {}}
                continue
            if current and '=' in line:
                k, v = line.split('=', 1)
                remotes[current]['fields'][k.strip()] = v.strip()
                if k.strip() == 'type':
                    remotes[current]['type'] = v.strip()
    except Exception:
        pass
    return remotes


# ── 面板 API（handler.py 直接调） ──
def list_remotes():
    """返回所有已配置的 remote（带 type 信息）。"""
    if not _rclone_installed():
        return {'success': False, 'msg': 'rclone 未安装', 'remotes': []}
    ok, out = _run(['rclone', 'listremotes', '--short'])
    if not ok or not out.strip():
        return {'success': True, 'remotes': []}
    names = [r.rstrip(':') for r in out.splitlines() if r.strip()]
    conf = _parse_rclone_conf()
    remotes = []
    for name in names:
        info = conf.get(name, {'type': 'unknown'})
        schema = TYPE_SCHEMA.get(info.get('type', 'unknown'), {})
        remotes.append({
            'name': name,
            'type': info.get('type', 'unknown'),
            'label': schema.get('label', info.get('type', 'unknown')),
            'icon': schema.get('icon', '📂'),
            'configured': bool(conf.get(name, {}).get('fields', {})),
        })
    return {'success': True, 'remotes': remotes}


def create_remote(name, rclone_type, fields):
    """创建新 remote：rclone config create <name> <type> key1=val1 key2=val2 ..."""
    if not _rclone_installed():
        return {'success': False, 'msg': 'rclone 未安装'}
    name = (name or '').strip()
    rclone_type = (rclone_type or '').strip()
    if not re.match(r'^[a-zA-Z0-9_\-]+$', name):
        return {'success': False, 'msg': 'Remote 名称只能包含字母/数字/下划线/短横线'}
    if not rclone_type:
        return {'success': False, 'msg': '请选择网盘类型'}
    schema = TYPE_SCHEMA.get(rclone_type)
    if schema:
        # 校验必填
        for f in schema['fields']:
            if f.get('required') and not str(fields.get(f['key'], '')).strip():
                return {'success': False, 'msg': '字段「%s」不能为空' % f['label']}
    # 构造命令
    cmd = ['rclone', 'config', 'create', name, rclone_type]
    for k, v in sorted(fields.items()):
        if str(v).strip():
            cmd.append(f'{k}={v}')
    ok, out = _run(cmd, timeout=30)
    if not ok:
        return {'success': False, 'msg': out or '创建失败'}
    return {'success': True, 'msg': f'Remote「{name}」创建成功', 'name': name}


def delete_remote(name):
    """删除 remote：rclone config delete <name>."""
    if not re.match(r'^[a-zA-Z0-9_\-]+$', name):
        return {'success': False, 'msg': '名称不合法'}
    ok, out = _run(['rclone', 'config', 'delete', name, '--auto'], timeout=15)
    if not ok and 'not found' not in (out or '').lower():
        return {'success': False, 'msg': out or '删除失败'}
    return {'success': True, 'msg': f'Remote「{name}」已删除'}


def test_remote(name):
    """测试 remote：rclone lsf <name>:（列出根目录文件，成功即连通）。"""
    if not re.match(r'^[a-zA-Z0-9_\-]+$', name):
        return {'success': False, 'msg': '名称不合法'}
    ok, out = _run(['rclone', 'lsf', name + ':', '--max-depth', '1', '--files-only'], timeout=20)
    if ok:
        file_count = len([l for l in out.splitlines() if l.strip()])
        return {'success': True, 'msg': f'✅ 连通，根目录有 {file_count} 个文件/目录'}
    # 可能需要先授权（refresh_token 过期）
    if 'token' in (out or '').lower() or 'auth' in (out or '').lower():
        return {'success': False, 'msg': '⚠️ 授权已过期，请在终端运行: rclone config reconnect ' + name}
    return {'success': False, 'msg': out[:200] or '连接失败'}


def get_schema():
    """返回所有支持的云盘类型（面板「添加网盘」表单用）。"""
    return {'success': True, 'types': TYPE_SCHEMA}


def set_backup_remote(name_path):
    """设置面板默认备份目标（写入 env.sh 的 BACKUP_RCLONE_REMOTE）。"""
    env = cfg.load_env()
    value = (name_path or '').strip().rstrip('/')
    if not value:
        return {'success': False, 'msg': '请填写 backup_remote（格式：名称:路径）'}
    if ':' not in value:
        return {'success': False, 'msg': '格式应为 名称:路径，如 aliyun:wechat-backup'}
    env['BACKUP_RCLONE_REMOTE'] = value
    cfg.save_env_batch(env)
    return {'success': True, 'msg': f'默认备份目标已设为 {value}'}
