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
        'desc': '国内主流，需阿里云开放平台 App ID/Secret + Refresh Token',
        'auth_url': 'https://www.aliyun.com/product/drive',
        'guide': [
            '① 打开阿里云开放平台 → 「应用管理」→「创建应用」（类型选「其他」）',
            '② 创建后拿到 Client ID 和 Client Secret',
            '③ 在服务器终端跑: rclone config reconnect <name>（会引导 OAuth 授权自动拿 Refresh Token）',
            '④ 或者在 https://yungo.365.me/ 等第三方 Refresh Token 工具获取',
        ],
        'fields': [
            {'key': 'client_id', 'label': 'App ID', 'type': 'text', 'required': True},
            {'key': 'client_secret', 'label': 'App Secret', 'type': 'password', 'required': True},
            {'key': 'refresh_token', 'label': 'Refresh Token', 'type': 'text', 'required': True,
             'hint': 'rclone config reconnect 自动获取，或用第三方工具手动拿'},
        ],
    },
    'baidunetdisk': {
        'label': '百度网盘', 'icon': '🟦',
        'desc': '百度云盘官方支持，需 OAuth 授权',
        'auth_url': 'https://pan.baidu.com/union/develop',
        'guide': [
            '① 打开百度网盘开放平台 → 创建「个人开发者应用」',
            '② 拿到 App Key 和 Secret Key',
            '③ 在服务器终端跑: rclone config reconnect <name>（浏览器扫码授权自动拿 Refresh Token）',
        ],
        'fields': [
            {'key': 'app_id', 'label': 'App ID', 'type': 'text', 'required': True},
            {'key': 'app_secret', 'label': 'App Secret', 'type': 'password', 'required': True},
            {'key': 'refresh_token', 'label': 'Refresh Token', 'type': 'text', 'required': True},
        ],
    },
    'onedrive': {
        'label': 'OneDrive', 'icon': '📄',
        'desc': '微软云盘（需科学上网）',
        'auth_url': 'https://portal.azure.com/ → App Registrations',
        'guide': [
            '① 打开 Azure Portal → App Registrations → New Registration',
            '② Redirect URL 填: http://localhost:53682/（rclone 默认回调地址）',
            '③ 拿到 Client ID 和 Client Secret',
            '④ 在服务器终端跑: rclone config reconnect <name>（浏览器 OAuth 自动拿 Refresh Token）',
        ],
        'fields': [
            {'key': 'client_id', 'label': 'Client ID', 'type': 'text', 'required': True},
            {'key': 'client_secret', 'label': 'Client Secret', 'type': 'password', 'required': True},
            {'key': 'refresh_token', 'label': 'Refresh Token', 'type': 'text', 'required': True},
        ],
    },
    'webdav': {
        'label': 'WebDAV（通用）', 'icon': '🔗',
        'desc': '坚果云 / 天翼云 / 群晖 / 自建 WebDAV 都用这个',
        'auth_url': '',
        'guide': [
            '① 坚果云：账户 → 安全中心 → 添加应用密码（这个密码就是下面的 pass）',
            '② 天翼云盘：网页版 → 设置 → 同步盘/远程下载 → 开启 WebDAV',
            '③ 群晖 NAS：DSM → File Station → 工具 → WebDAV 设置',
            '④ 自建：只要有支持 WebDAV 的服务器就能直接填 URL',
        ],
        'fields': [
            {'key': 'url', 'label': 'WebDAV URL', 'type': 'text', 'required': True,
             'placeholder': 'https://dav.jianguoyun.com/dav/'},
            {'key': 'user', 'label': '用户名', 'type': 'text', 'required': True},
            {'key': 'pass', 'label': '密码 / 应用专用密码', 'type': 'password', 'required': True},
        ],
    },
    's3': {
        'label': 'S3 兼容（腾讯云 COS / 阿里云 OSS / MinIO）', 'icon': '🪣',
        'desc': '对象存储类云盘，支持所有 S3 兼容服务',
        'auth_url': '',
        'guide': [
            '① 腾讯云 COS：控制台 → 访问管理 → API 密钥管理 → 新建密钥',
            '② 阿里云 OSS：控制台 → RAM 访问控制 → 用户 → 创建 AccessKey',
            '③ MinIO（自建）: mc admin user create 拿到 access key',
            '④ Endpoint 格式：腾讯云 COS → cos.ap-guangzhou.myqcloud.com',
            '                  阿里云 OSS → oss-cn-hangzhou.aliyuncs.com',
        ],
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
        'desc': '海外性价比高的对象存储（每 TB 月费 $6）',
        'auth_url': 'https://www.backblaze.com/b2/cloud-storage.html',
        'guide': [
            '① 注册 Backblaze B2 账号',
            '② 控制台 → Keys → 添加「Application Key」（选一个 Bucket 或全权限）',
            '③ 拿到 Account ID 和 Application Key',
        ],
        'fields': [
            {'key': 'account', 'label': 'Account ID', 'type': 'text', 'required': True},
            {'key': 'key', 'label': 'Application Key', 'type': 'password', 'required': True},
        ],
    },
    'dropbox': {
        'label': 'Dropbox', 'icon': '📦',
        'desc': '国际主流云盘（需科学上网）',
        'auth_url': 'https://www.dropbox.com/developers/apps',
        'guide': [
            '① 打开 Dropbox Developers → 创建 App（选「Full Dropbox」权限）',
            '② 拿到 App Key 和 App Secret',
            '③ 在服务器终端跑: rclone config reconnect <name>（浏览器 OAuth 自动拿 Refresh Token）',
        ],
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


def _rclone_backend_supported(rclone_type):
    """检查当前 rclone 版本是否认识这个 backend（rclone 1.62+ 才有 aliyundrive 等国内云盘）。"""
    try:
        result = subprocess.run(
            ['rclone', 'help', 'backends'],
            capture_output=True, text=True, timeout=15)
        if rclone_type in result.stdout:
            return True
        # 再试一次：直接跑 authorize 看是否 Fatal（更可靠）
        result2 = subprocess.run(
            ['rclone', 'authorize', rclone_type],
            capture_output=True, text=True, timeout=2)
        return 'Fatal' not in result2.stderr and 'Fatal' not in result2.stdout \
            and "didn't find backend" not in result2.stderr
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


# ── 一键 OAuth 授权（异步：前端轮询结果） ──
# 用进程级 dict 存 authorize 结果（单机用不用上线程安全，但加个锁）
_authorize_state = {}


def authorize_start(rclone_type, token_key='refresh_token', **extra):
    """启动 rclone authorize，异步跑（不阻塞）。返回 {poll_id, auth_url}。

    extra 会被追加到 authorize 命令后面，常见字段：
      client_id / client_secret — AliyunDrive / OneDrive / Dropbox
      app_id / app_secret       — BaiduNetdisk
    """
    import re as _re
    import threading
    import time as _time
    from . import config as cfg
    if not _rclone_installed():
        return {'success': False, 'msg': 'rclone 未安装'}
    if rclone_type not in TYPE_SCHEMA:
        return {'success': False, 'msg': '不支持的网盘类型'}
    # 预检查：当前 rclone 版本是否真的认识这个 backend
    if not _rclone_backend_supported(rclone_type):
        return {
            'success': False,
            'msg': f'当前 rclone 版本不支持「{TYPE_SCHEMA[rclone_type]["label"]}」（backend={rclone_type}）。'
                   f'请升级 rclone 到最新版，或跳过一键授权，直接在服务器终端运行：rclone config',
        }
    # 预检查：这个 backend 是否真的支持 rclone authorize 命令
    # （webdav / s3 等只填账号密码，不需要 OAuth authorize）
    try:
        _auth_test = subprocess.run(
            ['rclone', 'authorize', '--help'], capture_output=True, text=True, timeout=10)
        # rclone authorize 对 webdav/s3 这类 backend 会直接报 "can't authorize fs"
        _quick = subprocess.run(
            ['timeout', '2', 'rclone', 'authorize', rclone_type],
            capture_output=True, text=True, timeout=5)
        _quick_out = (_quick.stdout or '') + (_quick.stderr or '')
        if "can't authorize fs" in _quick_out:
            return {
                'success': False,
                'msg': f'「{TYPE_SCHEMA[rclone_type]["label"]}」不需要 OAuth 授权，'
                       f'请直接填写字段即可。',
            }
    except Exception:
        pass

    # 构造 rclone authorize 命令：rclone authorize <type> [client_id] [client_secret] ...
    _auth_cmd = ['rclone', 'authorize', rclone_type]
    # 不同 backend 字段名不一样——我们全追加，有值就加进去
    # rclone authorize 的 backend 特定参数顺序通常是：client_id, client_secret
    for _k in ('client_id', 'client_secret', 'app_id', 'app_secret', 'client'):
        _v = (extra.get(_k) or '').strip()
        if _v:
            _auth_cmd.append(_v)
    import uuid
    poll_id = uuid.uuid4().hex[:16]
    _authorize_state[poll_id] = {'status': 'waiting', 'auth_url': None,
                                 'tokens': None, 'msg': None}

    def _worker():
        state = _authorize_state[poll_id]
        try:
            proc = subprocess.Popen(
                _auth_cmd,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1)
            collected = []
            start = _time.time()
            auth_url = None
            # 逐行读输出，最多等 3 分钟
            while _time.time() - start < 180:
                line = proc.stdout.readline()
                if not line and proc.poll() is not None:
                    break
                if line:
                    collected.append(line.rstrip())
                    if auth_url is None:
                        m = _re.search(r'(https?://[^\s\)\>]+)', line)
                        if m:
                            auth_url = m.group(1)
                            state['auth_url'] = auth_url
                if proc.poll() is not None:
                    break
                _time.sleep(0.5)
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            out = '\n'.join(collected)
            m = _re.search(r'\{[^{}]*refresh_token[^{}]*\}', out)
            if not m:
                m = _re.search(r'\{.+\}', out, _re.DOTALL)
            if m:
                try:
                    import json as _json
                    data = _json.loads(m.group(0))
                    state['tokens'] = data
                    state['status'] = 'done'
                    state['msg'] = '授权成功'
                    return
                except Exception:
                    pass
            state['status'] = 'failed'
            state['msg'] = (out[-300:] or '授权超时或失败').strip()
        except Exception as e:
            state['status'] = 'failed'
            state['msg'] = f'启动失败: {e}'

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    # 等 1.5 秒让 authorize 输出 URL
    _time.sleep(1.5)
    state = _authorize_state[poll_id]
    # 如果 worker 已经 Fatal 退出（rclone 不认识 backend / 版本太老），直接返回后端错误
    if state.get('status') == 'failed':
        return {
            'success': False,
            'msg': f'启动授权失败：{state.get("msg", "未知错误")}',
        }
    auth_url = state.get('auth_url') or ''
    # URL 格式校验：必须 http(s):// 开头
    if auth_url and not _re.match(r'^https?://', auth_url):
        auth_url = None
    import socket as _socket
    hostname = _socket.gethostname()
    # 检测：如果 auth_url 是 localhost / 127.0.0.1 / 0.0.0.0 / [::1]
    # 说明服务器是 headless 环境，用户自己浏览器访问不到
    _LOCAL_HINTS = ('127.0.0.1', 'localhost', '0.0.0.0', '[::1]', '::1')
    if auth_url and any(h in auth_url for h in _LOCAL_HINTS):
        return {
            'success': True,
            'poll_id': poll_id,
            'headless': True,
            'msg': f'服务器 {hostname} 无桌面环境，授权网址在服务器本机起，您的浏览器访问不到。',
            'cmd': f'rclone authorize {rclone_type}',
        }
    if auth_url:
        return {'success': True, 'poll_id': poll_id, 'auth_url': auth_url}
    # 兜底
    return {
        'success': True,
        'poll_id': poll_id,
        'headless': True,
        'msg': '未获取到授权地址，请在服务器终端手动执行：',
        'cmd': f'rclone authorize {rclone_type}',
    }


def authorize_get(poll_id):
    """前端轮询授权结果。"""
    state = _authorize_state.get(poll_id)
    if not state:
        return {'success': False, 'msg': 'poll_id 无效或已过期'}
    out = {'success': True, 'status': state['status'], 'auth_url': state.get('auth_url')}
    if state['status'] == 'done':
        out['tokens'] = state['tokens']
    elif state['status'] == 'failed':
        out['msg'] = state.get('msg', '授权失败')
    return out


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
