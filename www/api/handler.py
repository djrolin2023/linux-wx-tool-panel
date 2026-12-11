# -*- coding: utf-8 -*-
"""
APIHandler - 配置面板 HTTP 请求路由处理
"""
import base64
import cgi
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
from collections import deque
from datetime import datetime

from . import config as cfg
from . import utils
from . import monitor
from . import notification
from . import notify_catalog
from . import ssl
from . import proxy
from . import system_tools
from . import task_progress
from . import backup_config
from . import ddns
from . import backup
from . import local_backup
from . import netdisk
from . import remote_backup
from . import cloud_auth
from . import remote_dir
from . import full_backup
from . import openclaw_mgr
from . import legal_law_match
from . import memos
from . import app_build


# ── 只读慢接口的进程内短缓存（30s）──
# network_info（多次 subprocess + 公网检测）与 memotrace_overview（转发 8091）
# 是前端多页面轮询的慢接口，加 30s 缓存避免每页面每次轮询都重复执行。
_API_CACHE = {}
_API_CACHE_TTL = 30


# ── 常驻后台：统一仪表盘快照定时聚合（数据库为主、JSON为辅）──
# 所有面板页面的状态读取型数据统一在此聚合写入数据库，前端只读 /api/dashboard_snapshot。
def _dashboard_snapshot_loop():
    import time as _t
    while True:
        try:
            monitor.build_dashboard_snapshot(force=True)
        except Exception:
            import traceback; traceback.print_exc()
        _t.sleep(monitor.DASHBOARD_SNAPSHOT_INTERVAL)


try:
    _snap_thread = __import__('threading').Thread(target=_dashboard_snapshot_loop, daemon=True)
    _snap_thread.start()
except Exception:
    import traceback; traceback.print_exc()
    pass


def _real_metric_kwargs():
    """读取服务器真实资源读数，供测试/手动推送填充监控类模板占位符。

    彻底替代原先写死的 82%/50G 假数据，避免测试推送被误判为真实磁盘告警。
    """
    try:
        m = monitor.get_system_monitor()
    except Exception:
        import traceback; traceback.print_exc()
        return {}
    return {
        'cpu_percent': str(m.get('cpu', 0)),
        'memory_percent': str(m.get('mem', 0)),
        'memory_total': str(m.get('mem_total', '')),
        'memory_used': str(m.get('mem_used', '')),
        'disk_percent': str(m.get('disk', 0)),
        'disk_total': str(m.get('disk_total', '')),
        'disk_used': str(m.get('disk_used', '')),
        'disk_available': str(m.get('disk_avail', '')),
        'disk_mount': str(m.get('disk_mount', '/')),
    }


def _build_test_kwargs(event_id):
    """手动推送/测试通知的统一占位符映射：监控类用服务器真实读数，
    其它模板用固定示例值。三处测试端点（notify/test_notify/notify action）共用，避免重复。"""
    if event_id in ('cpu_high', 'memory_high', 'disk_high'):
        return _real_metric_kwargs()
    if event_id == 'ssl_expiring':
        return {'ssl_days_left': '15', 'ssl_domain': 'wx.wl.gd.cn', 'ssl_expire_date': '2026-08-01'}
    if event_id == 'openclaw_model_changed':
        return {'old_model': 'openrouter/旧模型',
                'new_model': 'openrouter/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free'}
    if event_id == 'memotrace_decrypted':
        return {'contact_name': '文件传输助手', 'msg_count': '1280', 'media_count': '42'}
    if event_id in ('backup_done', 'backup_uploaded', 'backup_failed'):
        return {'backup_type': '系统配置备份',
                'backup_file': 'wechat_backup_20260809_120000.bin',
                'backup_size': '12.3 KB',
                'upload_summary': '2/2 成功',
                'upload_details': '• 阿里云盘: 成功 — 上传完成\n• 百度网盘: 成功 — 上传完成',
                'error': '示例错误信息',
                'file_count': '12',
                'backup_items': '• env.sh\n• proxy.json\n• templates.json\n• full.crt\n• private.key\n• ddns.toml\n• notify_channels.json\n• openclaw.json'}
    return {}


def _notify_config_saved(changes, extra=None):
    """配置类变更回执通知（后台线程，不阻塞保存响应）。

    changes: {'change_panel_password': '已修改', ...} —— 对应通知页
    「配置变更明细」卡片里的内容项，用户勾选哪几项就只发哪几项。
    """
    from threading import Thread

    def _bg():
        try:
            wx_state = '未知'
            try:
                import subprocess as _sp
                _down = _sp.run(['pgrep', '-f', '/wechat/program/wechat/wechat'],
                                timeout=3, stdout=_sp.DEVNULL,
                                stderr=_sp.DEVNULL).returncode != 0
                wx_state = '未运行' if _down else '在线'
            except Exception:
                import traceback; traceback.print_exc()
            kwargs = dict(changes or {})
            if extra:
                kwargs.update(extra)
            kwargs['微信状态'] = wx_state
            notification.send_notification_v2('config_saved', **kwargs)
        except Exception:
            import traceback; traceback.print_exc()

    Thread(target=_bg, daemon=True).start()


def _notify_netdisk_config_saved(post_data):
    """网盘配置保存后的变更回执（走 config_saved 事件的「网盘配置」内容项）。"""
    labels = {'scp': 'SSH/SCP', 'rclone': 'rclone', 'webdav': 'WebDAV',
              'aliyunpan': '阿里云盘', 'bypy': '百度网盘'}
    path_keys = {'BACKUP_REMOTE': 'scp', 'BACKUP_RCLONE_REMOTE': 'rclone',
                 'BACKUP_WEBDAV_URL': 'webdav', 'BACKUP_ALIYUNPAN_PATH': 'aliyunpan',
                 'BACKUP_BAIDU_PATH': 'bypy'}
    parts = []
    for key, t in path_keys.items():
        if key in post_data:
            parts.append('%s路径' % labels[t])
    for t, label in labels.items():
        if 'enable_' + t in post_data:
            on = str(post_data.get('enable_' + t)).lower() in ('1', 'true', 'yes', 'on')
            parts.append('%s%s' % (label, '启用' if on else '停用'))
    if not parts:
        return
    _notify_config_saved({'change_netdisk': '、'.join(parts)})


# ── 运行环境卡片：服务白名单 ──
# 前端只传 id，unit 由后端映射，避免任意 systemctl 调用。
RUNTIME_SERVICES = [
    {'id': 'api', 'name': 'wechat-api', 'desc': '配置面板 API 与前端', 'port': ':8090', 'units': ['wechat-api']},
    {'id': 'wechat', 'name': 'wechat-heart', 'desc': '微信客户端主进程（心跳守护）', 'port': '', 'units': ['wechat-heart']},
    {'id': 'vnc', 'name': 'wechat-vnc / wechat-novnc', 'desc': '远程桌面', 'port': ':5991 / :8060', 'units': ['wechat-vnc', 'wechat-novnc']},
    {'id': 'memotrace', 'name': 'wechat-memotrace', 'desc': '留痕分析与解密服务（按需启动）', 'port': ':8091', 'units': ['wechat-memotrace']},
    {'id': 'openclaw', 'name': 'openclaw-gateway', 'desc': '小龙虾 AI 网关与微信通道', 'port': ':18789', 'units': ['openclaw-gateway']},
    {'id': 'caddy', 'name': 'caddy', 'desc': '反向代理与 ACME 自动证书', 'port': ':80 / :443', 'units': ['caddy']},
    {'id': 'ddns', 'name': 'ddns-go', 'desc': 'DDNS 动态解析', 'port': ':9876', 'units': ['ddns-go']},
]


# 项目代码类服务：更新检查基于 /wechat 仓库的 git 提交
PROJECT_SERVICE_IDS = {'api', 'wechat', 'vnc', 'memotrace', 'openclaw'}
SYSTEM_UNIT_DIRS = ('/etc/systemd/system', '/run/systemd/system',
                    '/lib/systemd/system', '/usr/lib/systemd/system')


def _unit_deployed(units):
    """unit 文件是否存在（存在 .service 即视为已部署）。"""
    return all(any(os.path.exists(os.path.join(d, u + '.service')) for d in SYSTEM_UNIT_DIRS)
               for u in units)


def _git_update_check():
    """对比 /wechat 仓库与 origin/main，返回 (behind, local, remote)；失败返回 (None, err, '')。"""
    def g(*args, timeout=20):
        return subprocess.run(['git', '-C', '/wechat'] + list(args),
                              capture_output=True, text=True, timeout=timeout)
    try:
        g('fetch', '--depth', '1', 'origin', 'main', timeout=25)
        local = g('rev-parse', '--short', 'HEAD').stdout.strip()
        remote = g('rev-parse', '--short', 'origin/main').stdout.strip()
        behind = int((g('rev-list', '--count', 'HEAD..origin/main').stdout or '0').strip() or 0)
        return behind, local, remote
    except Exception as e:
        return None, str(e), ''


def _runtime_probe(units):
    """探测一组 unit 的整体状态与 enabled 情况。"""
    states = []
    for u in units:
        try:
            r = subprocess.run(['systemctl', 'is-active', u],
                               capture_output=True, text=True, timeout=4)
            states.append((r.stdout or '').strip() or 'unknown')
        except Exception:
            states.append('unknown')
    if states and all(s == 'active' for s in states):
        state = 'active'
    elif any(s in ('activating', 'reloading') for s in states):
        state = 'activating'
    elif any(s == 'failed' for s in states):
        state = 'failed'
    else:
        state = states[0] if states else 'unknown'
    enabled = ''
    try:
        r = subprocess.run(['systemctl', 'is-enabled', units[0]],
                           capture_output=True, text=True, timeout=4)
        enabled = (r.stdout or '').strip()
    except Exception:
        pass
    return state, enabled


def runtime_status():
    """返回运行环境卡片所需的全部服务状态。"""
    out = []
    for svc in RUNTIME_SERVICES:
        state, enabled = _runtime_probe(svc['units'])
        out.append({
            'id': svc['id'], 'name': svc['name'], 'desc': svc['desc'],
            'port': svc['port'], 'units': svc['units'],
            'state': state, 'enabled': enabled,
            'deployed': _unit_deployed(svc['units']),
        })
    return out


def _systemctl(verb, unit, timeout=20):
    """执行单个 systemctl 动作，返回 (ok, 输出摘要)。"""
    try:
        r = subprocess.run(['systemctl', verb, unit],
                           capture_output=True, text=True, timeout=timeout)
        out = ((r.stdout or '') + (r.stderr or '')).strip().splitlines()
        return r.returncode == 0, (out[-1] if out else '')
    except Exception as e:
        return False, str(e)


def runtime_action(post_data):
    """启停/重启/部署（deploy = daemon-reload + enable + restart）。

    仅接受白名单 id；wechat-api 不允许在面板内停止，重启用 --no-block 避免中断响应。
    """
    sid = str(post_data.get('id') or '').strip()
    action = str(post_data.get('action') or '').strip()
    if action not in ('start', 'stop', 'restart', 'deploy', 'check_update'):
        return {'success': False, 'msg': '不支持的操作: %s' % action}
    if action == 'check_update':
        if sid == 'all':
            targets = RUNTIME_SERVICES
        else:
            targets = [s for s in RUNTIME_SERVICES if s['id'] == sid]
            if not targets:
                return {'success': False, 'msg': '未知服务: %s' % sid}
        if not any(s['id'] in PROJECT_SERVICE_IDS for s in targets):
            names = '、'.join(s['name'] for s in targets)
            return {'success': True,
                    'msg': '%s 属于系统组件，请通过 apt-get upgrade 或官方渠道更新' % names,
                    'services': runtime_status()}
        behind, local, remote = _git_update_check()
        if behind is None:
            msg = '检查更新失败：%s' % local
        elif behind == 0:
            msg = '已是最新版本（%s）' % (local or 'unknown')
        else:
            msg = '发现 %d 个新提交：%s → %s，请通过运维菜单或重新执行 install.sh 更新' % (behind, local, remote)
        return {'success': True, 'msg': msg, 'services': runtime_status()}
    if sid == 'all':
        if action != 'deploy':
            return {'success': False, 'msg': '批量操作仅支持部署'}
        targets = RUNTIME_SERVICES
    else:
        targets = [s for s in RUNTIME_SERVICES if s['id'] == sid]
        if not targets:
            return {'success': False, 'msg': '未知服务: %s' % sid}

    ok = True
    details = []
    for svc in targets:
        for u in svc['units']:
            if u == 'wechat-api' and action == 'stop':
                details.append('%s 跳过：面板服务不允许在面板内停止' % u)
                continue
            if action == 'deploy':
                try:
                    cat = subprocess.run(['systemctl', 'cat', u],
                                         capture_output=True, text=True, timeout=8)
                    missing = cat.returncode != 0
                except Exception:
                    missing = True
                if missing:
                    ok = False
                    details.append('%s 部署失败：服务单元不存在，请先在服务器执行 install.sh' % u)
                    continue
                try:
                    subprocess.run(['systemctl', 'daemon-reload'],
                                   capture_output=True, text=True, timeout=10)
                except Exception:
                    pass
                en_ok, en_msg = _systemctl('enable', u, timeout=15)
                if not en_ok:
                    ok = False
                    details.append('%s 启用失败：%s' % (u, en_msg))
                    continue
                if u == 'wechat-api':
                    details.append('%s 已设为开机自启（面板服务不自动重启，避免当前会话中断）' % u)
                    continue
                r_ok, r_msg = _systemctl('restart', u)
                if r_ok:
                    details.append('%s 部署完成并已重启' % u)
                else:
                    ok = False
                    details.append('%s 重启失败：%s' % (u, r_msg))
                continue
            if u == 'wechat-api' and action == 'restart':
                try:
                    subprocess.run(['systemctl', 'restart', '--no-block', u],
                                   capture_output=True, text=True, timeout=8)
                    details.append('%s 已提交重启（会话会在数秒后恢复）' % u)
                except Exception as e:
                    ok = False
                    details.append('%s 重启失败：%s' % (u, e))
                continue
            verb_ok, verb_msg = _systemctl(action, u)
            if verb_ok:
                label = {'start': '已启动', 'stop': '已停止', 'restart': '已重启'}[action]
                details.append('%s %s' % (u, label))
            else:
                ok = False
                details.append('%s 操作失败：%s' % (u, verb_msg))
    time.sleep(0.5)
    return {'success': ok, 'msg': '；'.join(details), 'services': runtime_status()}


def _secure_sensitive_files():
    """§3.2 确保敏感文件仅属主可读写（600），避免凭据/令牌泄漏"""
    for p in (cfg.PANEL_PASS_FILE, cfg.CHANNELS_FILE, cfg.THROTTLE_FILE):
        try:
            if os.path.exists(p):
                os.chmod(p, 0o600)
        except Exception:
            import traceback; traceback.print_exc()


_secure_sensitive_files()


class APIHandler(http.server.BaseHTTPRequestHandler):
    # P1-4：每 IP 滑动窗口限流（默认 120 次/分钟），防前端死循环或恶意刷接口。
    # 后端只绑 127.0.0.1，X-Forwarded-For 由 Caddy 追加，无法被公网客户端伪造。
    _rate_bucket = {}
    _rate_lock = threading.Lock()
    _RATE_MAX = int(os.environ.get('PANEL_RATE_MAX', '120'))
    _RATE_WINDOW = 60

    def _rate_client_ip(self):
        xff = self.headers.get('X-Forwarded-For', '')
        # Caddy 在末尾追加真实客户端 IP；取最后一跳，避免客户端伪造首个值绕过限流
        candidate = xff.split(',')[-1].strip() if xff else self.client_address[0]
        try:
            return str(ipaddress.ip_address(candidate))
        except Exception:
            return (candidate or 'unknown')[:64]

    def _rate_limit_ok(self):
        now = time.time()
        client = self._rate_client_ip()
        with self._rate_lock:
            bucket = self._rate_bucket.setdefault(client, deque())
            while bucket and now - bucket[0] > self._RATE_WINDOW:
                bucket.popleft()
            if len(bucket) >= self._RATE_MAX:
                return False
            bucket.append(now)
            if len(self._rate_bucket) > 2000:
                for ip in list(self._rate_bucket)[:500]:
                    if not self._rate_bucket[ip]:
                        del self._rate_bucket[ip]
        return True

    def log_message(self, format, *args):
        pass

    def _gzip_body(self, data_bytes, content_type=''):
        """若客户端接受 gzip 且压缩有收益，返回 (body, 是否已压缩)。
        静态 JS/CSS/HTML 是首屏体积大头，gzip 后通常缩小 60-80%。"""
        if 'gzip' not in self.headers.get('Accept-Encoding', ''):
            return data_bytes, False
        if len(data_bytes) < 1024:
            return data_bytes, False
        try:
            import gzip
            compressed = gzip.compress(data_bytes, 6)
            if len(compressed) >= len(data_bytes):
                return data_bytes, False
            return compressed, True
        except Exception:
            import traceback; traceback.print_exc()
            return data_bytes, False

    def _cors_allowed(self, origin):
        """仅允许同源或本机回环来源，避免任意 HTTPS 站点被误放行。"""
        if not origin:
            return False
        try:
            parsed = urllib.parse.urlparse(origin)
        except Exception:
            import traceback; traceback.print_exc()
            return False
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return False
        raw_host = self.headers.get('Host', '').strip()
        if raw_host.startswith('[') and ']' in raw_host:
            host = raw_host[1:raw_host.index(']')]
        else:
            host = raw_host.split(':', 1)[0]
        allow = {'localhost', '127.0.0.1', '::1', host}
        return parsed.hostname in allow

    def _cookie_secure(self):
        """经 Caddy HTTPS 反代时给 Cookie 追加 Secure。"""
        return '; Secure' if (self.headers.get('X-Forwarded-Proto') or '').lower() == 'https' else ''

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        body, gzipped = self._gzip_body(body, 'application/json')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        # §3.5 CORS 收窄：仅同源/本地回环来源，避免任意站点跨域读取
        origin = self.headers.get('Origin')
        if self._cors_allowed(origin):
            self.send_header('Access-Control-Allow-Origin', origin)
        if gzipped:
            self.send_header('Content-Encoding', 'gzip')
        # CSRF double-submit：已认证请求自动注入 csrf_token cookie
        if getattr(self, '_csrf_token', None):
            self.send_header('Set-Cookie',
                             f'csrf_token={self._csrf_token}; Path=/; SameSite=Strict{self._cookie_secure()}')
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, html, code=200):
        body = html.encode('utf-8')
        body, gzipped = self._gzip_body(body, 'text/html')
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store, max-age=0')
        if gzipped:
            self.send_header('Content-Encoding', 'gzip')
        # CSRF double-submit：已认证请求自动注入 csrf_token cookie
        if getattr(self, '_csrf_token', None):
            self.send_header('Set-Cookie',
                             f'csrf_token={self._csrf_token}; Path=/; SameSite=Strict{self._cookie_secure()}')
        self.end_headers()
        self.wfile.write(body)

    def send_auth_required_page(self, reason):
        """未登录时展示「页面打开失败」页：注明原因，10 秒后自动跳转到登录页。"""
        try:
            with open(os.path.join(cfg.CONFIG_DIR, 'denied.html'), 'r', encoding='utf-8') as f:
                html = f.read()
        except Exception:
            import traceback; traceback.print_exc()
            html = f'<!DOCTYPE html><html><head><meta charset="UTF-8"><meta http-equiv="refresh" content="10;url=/login"><title>需要登录</title></head><body><p>{reason}</p><a href="/login">前往登录</a></body></html>'
        html = html.replace('{{REASON}}', reason)
        self.send_html(html)

    def _safe_config_file(self, url_path):
        """把 /js/xxx 映射到配置目录，并拒绝 ../ 逃逸。失败返回空串。"""
        try:
            base = os.path.realpath(cfg.CONFIG_DIR)
            target = os.path.realpath(os.path.join(base, urllib.parse.unquote(url_path).lstrip('/')))
            if target == base or target.startswith(base + os.sep):
                return target
        except Exception:
            import traceback; traceback.print_exc()
            pass
        return ''

    def send_file(self, filepath, content_type):
        import shutil as _shutil
        if filepath and os.path.isfile(filepath):
            fsize = os.path.getsize(filepath)
            textish = (content_type.startswith('text/')
                       or 'javascript' in content_type
                       or 'json' in content_type
                       or 'svg' in content_type
                       or 'xml' in content_type)
            # 大二进制文件（如 .zip/.tar.gz）走流式直接返回，避免 OOM
            # 小文件或文本类继续走压缩逻辑（gzip 需要全量）
            if not textish and fsize > 1 * 1024 * 1024:
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(fsize))
                self.end_headers()
                with open(filepath, 'rb') as f:
                    _shutil.copyfileobj(f, self.wfile, length=65536)
                return
            with open(filepath, 'rb') as f:
                body = f.read()
            gzipped = False
            if textish:
                body, gzipped = self._gzip_body(body, content_type)
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            if gzipped:
                self.send_header('Content-Encoding', 'gzip')
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_json({'error': 'File not found'}, 404)

    MAX_REQUEST_SIZE = 50 * 1024 * 1024   # 50MB

    def read_body(self):
        # 幂等：首次读取后缓存，避免 handle_api_post 中多处重复读取
        # 导致第二次 read(length) 在已消费完的连接上永久阻塞
        if getattr(self, '_body_cache', None) is not None:
            return self._body_cache
        try:
            length = int(self.headers.get('Content-Length', 0))
        except (ValueError, TypeError):
            length = 0
        if length > self.MAX_REQUEST_SIZE:
            self.send_json({'error': '请求体过大（>50MB），已拒绝'}, 413)
            return b''
        if length > 0:
            self._body_cache = self.rfile.read(length)
        else:
            # 无 Content-Length 时，做一次小量探测（最多 1MB）防止无限 read
            self._body_cache = b''
        return self._body_cache

    def check_auth(self):
        cookie = self.headers.get('Cookie', '')
        m = re.search(r'wxpanel_auth=([^;]+)', cookie)
        if not m:
            return False
        auth_data = m.group(1)
        try:
            data = json.loads(base64.b64decode(auth_data).decode())
            elapsed = datetime.now().timestamp() - data['time']
            timeout = cfg.SESSION_LONG_TIMEOUT if data.get('long') else cfg.SESSION_TIMEOUT
            if elapsed < timeout:
                # cookie 签名基于当前存储串（哈希化后即为哈希串本身），无需明文密码
                stored = cfg.load_panel_password()
                expected = hashlib.sha256(
                    (data['user'] + ':' + stored + ':' + str(data['time'])).encode()
                ).hexdigest()
                if data['hash'] == expected:
                    return True
        except Exception:
            import traceback; traceback.print_exc()
        return False

    def _csrf_ok(self):
        """双重提交 Cookie 校验：请求头令牌必须与 csrf_token Cookie 一致。"""
        cookie = self.headers.get('Cookie', '')
        m = re.search(r'(?:^|;\s*)csrf_token=([^;]+)', cookie)
        token = (self.headers.get('X-CSRF-Token') or '').strip()
        if not m or not token:
            return False
        cookie_token = urllib.parse.unquote(m.group(1).strip())
        return hmac.compare_digest(cookie_token, token)

    def get_query(self):
        parsed = urllib.parse.urlparse(self.path)
        return urllib.parse.parse_qs(parsed.query)

    def route(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip('/')
        params = self.get_query()
        action = params.get('action', [''])[0]

        # Caddy forward_auth 专用：仅校验面板会话，供 /memotrace、/chat 等反代路径使用
        # 放在限流之前，避免每个被保护请求额外消耗一次 IP 配额
        if path == '/api/auth_check' and method in ('GET', 'POST'):
            if self.check_auth():
                return self.send_json({'ok': True})
            return self.send_json({'error': '未登录', 'need_login': True}, 401)

        # P1-4：所有请求统一限流（含登录页/静态资源/API），超限返回 429
        if not self._rate_limit_ok():
            self.send_json({'error': '请求过于频繁，请稍后再试', 'rate_limited': True}, 429)
            return

        # ── 公开路径 (无需登录) ──
        # 入口：未登录跳登录页，已登录显示仪表盘（/）
        if path in ['', '/', '/index.html'] and method == 'GET':
            if not self.check_auth():
                self.send_response(302)
                self.send_header('Location', '/login')
                self.end_headers()
                return
            # 已登录：继续往下，由主页面分支返回仪表盘 config 页

        # Logo 静态文件
        if path == '/logo.svg' and method == 'GET':
            logo_path = f'{cfg.WECHAT_ROOT}/www/logo.svg'
            if os.path.exists(logo_path):
                return self.send_file(logo_path, 'image/svg+xml')
            return self.send_json({'error': 'Not found'}, 404)

        # 管理员后台静态资源（规范化后必须仍在配置目录内，防路径遍历）
        if path.startswith('/css/') and method == 'GET':
            return self.send_file(self._safe_config_file(path), 'text/css; charset=utf-8')
        if path.startswith('/js/') and method == 'GET':
            return self.send_file(self._safe_config_file(path), 'application/javascript; charset=utf-8')

        # VNC 远程桌面 - 重定向到 noVNC 服务端口
        if path in ['/vnc.html', '/vnc_lite.html'] and method == 'GET':
            novnc_port = '6080'
            try:
                with open(cfg.ENV_FILE, 'r') as f:
                    for line in f:
                        m = re.match(r'^NOVNC_PORT="(\d+)"', line)
                        if m:
                            novnc_port = m.group(1)
                            break
            except Exception:
                import traceback; traceback.print_exc()
            host = self.headers.get('Host', 'localhost').split(':')[0]
            target = f'http://{host}:{novnc_port}{path}'
            self.send_response(302)
            self.send_header('Location', target)
            self.end_headers()
            return

        # 公开API（脱敏：仅暴露布尔/中文状态，杜绝指纹与路径泄露，§2.1/§2.2）
        if path == '/api/public_status' and method == 'GET':
            raw = monitor.get_service_status()
            safe = {}
            for k, v in raw.items():
                if isinstance(v, dict):
                    safe[k] = {
                        'running': bool(v.get('running')),
                        'installed': bool(v.get('installed')),
                        'name': v.get('name', k),
                    }
                else:
                    safe[k] = v
            return self.send_json(safe)
        if path == '/api/public_memotrace' and method == 'GET':
            raw = monitor.get_memotrace_detail() or {}
            return self.send_json({
                'running': bool(raw.get('running')),
                'mode': raw.get('mode'),
                'msg_count': (raw.get('msg_stats') or {}).get('total_messages'),
                'contact_count': (raw.get('msg_stats') or {}).get('total_contacts'),
                'group_count': (raw.get('msg_stats') or {}).get('total_groups'),
            })

        # 登录页面无需验证
        if path == '/login':
            if method == 'GET':
                return self._handle_login_page()
            if method == 'POST':
                return self._handle_login_post()
            return self.send_json({'error': 'Method not allowed'}, 405)

        # 扫码登录：手机打开 /scan，未登录时复用完整登录流程；确认必须已登录且通过 POST 提交。
        if path == '/scan' and method == 'GET':
            return self._handle_scan_page(path, params)
        if path == '/scan_confirm' and method in ('GET', 'POST'):
            return self._handle_scan_page(path, params)

        # 退出登录
        if path == '/logout':
            self.send_response(302)
            self.send_header('Set-Cookie', 'wxpanel_auth=; Path=/; Max-Age=0')
            self.send_header('Location', '/login')
            self.end_headers()
            return

        # /config 旧入口：无论登录与否都重定向到仪表盘 /
        if path in ['/config', '/config.html', '/wechat/config/config.html']:
            self.send_response(302)
            self.send_header('Location', '/')
            self.end_headers()
            return

        # ── 登录专用公开 API（无需 cookie） ──
        # 这些端点位于 /api/ 下但属于登录流程的一部分，不能被 check_auth 拦截
        public_api_endpoints = {
            'webauthn_login_options',    # Passkey 独立登录：先拿 challenge
            'webauthn_login_verify',     # Passkey 独立登录：验签
            'sms_login_send',             # 短信登录发码（需输入与绑定一致的手机号）
            'recovery_send',              # 找回密码：身份匹配后发码（手机/邮箱/微信）
            'recovery_reset',             # 找回密码：验证码通过后重置密码
            'password_recovery_send',     # 兼容旧名 → recovery_send
            'password_recovery_reset',    # 兼容旧名 → recovery_reset
            'scan_start',                 # 扫码登录：生成二维码 token
            'scan_status',                # 扫码登录：浏览器轮询确认状态
            'scan_login',                 # 扫码登录：确认后换取登录 cookie
        }
        endpoint = path[5:] if path.startswith('/api/') else (params.get('action', [''])[0] or '').strip()

        # 登录页面 /login 路径不走 check_auth，已在上面处理
        # 公开 API 白名单：先跳过 check_auth
        _is_public_api = False
        if path.startswith('/api/'):
            # login_security：GET 公开（登录页探测可用登录方式），POST 需登录后保存
            _is_public_api = endpoint in public_api_endpoints or (
                endpoint == 'login_security' and method == 'GET')
            if not _is_public_api:
                # 非公开 API：必须已登录
                if not self.check_auth():
                    return self.send_json({'error': '未登录', 'need_login': True}, 401)
        else:
            # 非 API 路径正常走 check_auth（上面登录页面已经 return 了）
            if not self.check_auth():
                return self.send_auth_required_page(
                    '您尚未登录或登录会话已过期，无权访问该页面。请先登录运维面板。')

        # CSRF：登录专用公开端点豁免，其余写请求必须携带双提交令牌
        if method in ('POST', 'PUT', 'PATCH', 'DELETE') and not _is_public_api:
            if not self._csrf_ok():
                return self.send_json({'error': 'CSRF 校验失败，请刷新页面后重试',
                                       'code': 'csrf_failed'}, 403)

        # 仅在缺失 csrf_token Cookie 时生成，避免并发请求因令牌轮换互相失效
        if not re.search(r'(?:^|;\s*)csrf_token=', self.headers.get('Cookie', '')):
            import secrets as _secrets
            self._csrf_token = _secrets.token_urlsafe(32)

        # 主页面（扁平化一级路径路由）
        # 已知 section 列表：每个左侧菜单项对应一个一级路径
        CONFIG_SECTIONS = {
            'services', 'basic', 'network', 'domain', 'ssl', 'notify', 'ddns',
            'openclaw', 'diagnostic', 'memotrace', 'backup', 'about', 'legal', 'memos',
            'appbuild',
        }
        # /<section> 一级路径：均返回配置页面（由前端 JS 按 pathname 渲染对应 section）
        if method == 'GET' and (path in ['', '/', '/index.html'] or (path.startswith('/') and path[1:] in CONFIG_SECTIONS)):
            return self.handle_config_page()

        # 静态配置文件
        if path in ['/env.sh', '/wechat/config/env.sh', '/config/env.sh']:
            return self.send_file(cfg.ENV_FILE, 'text/plain; charset=utf-8')

        # API路由
        if path.startswith('/api/'):
            endpoint = path[5:]
            if method == 'GET':
                return self.handle_api_get(endpoint, params)
            if method == 'POST':
                return self.handle_api_post(endpoint, params)

        # 兼容旧版 /wechat/config/save.php?action=xxx
        if path.endswith('/save.php'):
            if method == 'GET':
                return self.handle_api_get(action, params)
            if method == 'POST':
                return self.handle_api_post(action, params)

        # 路径不匹配：返回自定义 404 HTML
        try:
            with open(os.path.join(cfg.CONFIG_DIR, '404.html'), 'r', encoding='utf-8') as f:
                html = f.read()
        except Exception:
            import traceback; traceback.print_exc()
            html = '<!DOCTYPE html><html><head><meta charset="UTF-8"><title>404</title></head><body><h1>404</h1></body></html>'
        self.send_html(html, 404)

    def do_GET(self):
        self.route('GET')

    def do_POST(self):
        self.route('POST')

    def do_OPTIONS(self):
        self.send_response(200)
        origin = self.headers.get('Origin')
        if self._cors_allowed(origin):
            self.send_header('Access-Control-Allow-Origin', origin)
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type,Authorization,Cookie,X-CSRF-Token')
        self.end_headers()

    # ========== 登录相关 ==========
    def _handle_login_page(self):
        try:
            with open(os.path.join(cfg.CONFIG_DIR, 'login.html'), 'r', encoding='utf-8') as f:
                html = f.read()
        except Exception:
            import traceback; traceback.print_exc()
            html = '<!DOCTYPE html><html><head><meta charset="UTF-8"><title>登录</title></head><body><h2>登录</h2></body></html>'
        self.send_html(html)

    _login_fail = {}
    _LOGIN_MAX_FAIL = 5
    _LOGIN_BAN_SECONDS = 300
    _phase1_sessions = {}  # 一次性 phase1 token → 时间戳，5 分钟过期
    _phase1_MAX_AGE = 300
    _scan_sessions = {}    # 扫码登录 token → {status, created, ip}，5 分钟过期
    _SCAN_MAX_AGE = 300
    _SCAN_RATE = 3         # 单 IP 每分钟最多发起 3 次扫码登录
    _scan_rate_log = {}    # ip → [ts,...] 频控

    def _make_phase1_token(self):
        """密码正确但还需要 TOTP → 生成一次性 phase1 token（签名 + 5 分钟过期）。"""
        import secrets as _secrets
        now = datetime.now().timestamp()
        payload = {'at': now, 'exp': now + APIHandler._phase1_MAX_AGE,
                   'nonce': _secrets.token_hex(16)}
        stored = cfg.load_panel_password()
        sig = hashlib.sha256(
            (json.dumps({'at': payload['at'], 'exp': payload['exp'],
                         'nonce': payload['nonce']}, sort_keys=True)
             + ':' + stored).encode()).hexdigest()
        token = base64.b64encode(json.dumps({**payload, 'sig': sig}).encode()).decode()
        APIHandler._phase1_sessions[token[:16]] = now
        # 惰性清理
        if len(APIHandler._phase1_sessions) > 1000:
            APIHandler._phase1_sessions = {k: v for k, v in APIHandler._phase1_sessions.items()
                                           if now - v < APIHandler._phase1_MAX_AGE}
        return token

    def _verify_phase1_token(self, token):
        try:
            data = json.loads(base64.b64decode(token).decode())
            if datetime.now().timestamp() > data.get('exp', 0):
                return False
            stored = cfg.load_panel_password()
            expected = hashlib.sha256(
                (json.dumps({'at': data['at'], 'exp': data['exp'], 'nonce': data['nonce']}, sort_keys=True)
                 + ':' + stored).encode()).hexdigest()
            if data.get('sig') != expected:
                return False
            if token[:16] not in APIHandler._phase1_sessions:
                return False  # 一次性，用过就失效
            APIHandler._phase1_sessions.pop(token[:16], None)
            return True
        except Exception:
            return False

    def _finish_login(self, remember, warn=None):
        """发送登录 cookie + CSRF cookie。warn 为可选的登录后提醒文案。"""
        now = datetime.now().timestamp()
        timeout = cfg.SESSION_LONG_TIMEOUT if remember else cfg.SESSION_TIMEOUT
        stored = cfg.load_panel_password()
        hash_val = hashlib.sha256(('admin:' + stored + ':' + str(now)).encode()).hexdigest()
        auth = base64.b64encode(
            json.dumps({'user': 'admin', 'time': now, 'long': 1 if remember else 0,
                        'hash': hash_val}).encode()).decode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        secure = self._cookie_secure()
        self.send_header('Set-Cookie',
                         f'wxpanel_auth={auth}; Path=/; Max-Age={timeout}; HttpOnly; SameSite=Strict{secure}')
        import secrets as _secrets
        self.send_header('Set-Cookie',
                         f'csrf_token={_secrets.token_urlsafe(32)}; Path=/; SameSite=Strict{secure}')
        self.end_headers()
        resp = {'success': True, 'msg': '登录成功'}
        if warn:
            resp['warn'] = warn
        self.wfile.write(json.dumps(resp).encode())

    def _handle_login_post(self):
        body = self.read_body().decode('utf-8', 'ignore')
        post_data = {}
        for pair in body.split('&'):
            if '=' in pair:
                k, v = pair.split('=', 1)
                post_data[urllib.parse.unquote(k)] = urllib.parse.unquote(v)
        client_ip = self._rate_client_ip()
        now_ts = datetime.now().timestamp()

        rec = APIHandler._login_fail.get(client_ip)
        if rec and rec[0] >= APIHandler._LOGIN_MAX_FAIL:
            if now_ts - rec[1] < APIHandler._LOGIN_BAN_SECONDS:
                remaining = max(1, int(APIHandler._LOGIN_BAN_SECONDS - (now_ts - rec[1])))
                self.send_json({'success': False, 'error': '尝试过于频繁，请稍后再试', 'retry_after': remaining}, 429)
                return
            APIHandler._login_fail.pop(client_ip, None)

        phase = post_data.get('phase', '1')

        # ── Phase 1：密码阶段 → 自适应 MFA 触发 ──
        # mfa_fail_threshold: 0=每次登录都验证；N>0=同一 IP 连续输错 N 次后才强制验证
        if phase == '1':
            password = post_data.get('password', '')
            # 先记录本次尝试前已累计的失败次数（注意：限流段已在 rec[0]>=MAX 时 return）
            pre_fail = APIHandler._login_fail.get(client_ip, [0, 0])[0]
            ls = cfg.load_login_security()
            threshold = int(ls.get('mfa_fail_threshold', 3) or 0)
            if cfg.verify_panel_password(password):
                APIHandler._login_fail.pop(client_ip, None)
                # 探测所有已绑定因子
                factors = {}
                try:
                    from . import totp as _totp
                    if _totp.is_bound():
                        factors['totp'] = True
                except Exception:
                    pass
                try:
                    from . import webauthn as _wa
                    if _wa._WA_OK and _wa.is_bound():
                        factors['webauthn'] = True  # 也可做独立 Passkey 登录
                except Exception:
                    pass
                try:
                    from . import sms as _sms
                    if _sms.is_phone_bound():
                        binding = _sms._get_binding()
                        factors['sms'] = {
                            'phone': (binding or {}).get('phone', ''),
                            'phone_masked': _sms.status().get('phone_masked', ''),
                        }
                except Exception:
                    pass

                # 判断是否需要强制二次验证
                need_mfa = False
                if threshold == 0:
                    # 0 = 每次登录都验证（最高安全）
                    need_mfa = bool(factors)
                elif pre_fail >= threshold:
                    # 连续输错已达阈值 → 触发 MFA
                    need_mfa = True

                if not need_mfa:
                    # 未达阈值或无因子 → 直接登录（即使已绑因子也跳过，降低日常打扰）
                    return self._finish_login(
                        post_data.get('remember', '') in ('1', 'on', 'true'))

                # 需要验证：有因子 → 下发因子列表
                if factors:
                    token = self._make_phase1_token()
                    return self.send_json({
                        'success': True,
                        'phase1_token': token,
                        'factors': factors,
                        'need_totp': factors.get('totp', False),
                        'need_sms_send': bool(factors.get('sms')),
                        'mfa_triggered': True,
                    })

                # 触发了 MFA 但未绑定任何因子：拒绝登录，要求先绑定
                # 防锁死：仅当存在兜底登录入口（短信已绑且开启 / 扫码可用）时才拒绝，
                # 否则放行并强提醒，避免把管理员关在外面。
                fallback = False
                try:
                    from . import sms as _sms2
                    if ls.get('enable_sms_login') and _sms2.is_phone_bound():
                        fallback = True
                except Exception:
                    pass
                if not fallback:
                    sc = self._scan_capabilities()
                    if sc.get('available') and ls.get('enable_scan_login'):
                        fallback = True
                if fallback:
                    return self.send_json({
                        'success': False,
                        'error': '已触发安全验证，但尚未绑定任何验证因子。'
                                 '请使用短信登录或扫码登录进入后台后，在安全中心绑定验证方式。',
                        'need_bind_mfa': True,
                    }, 403)
                # 无任何兜底入口 → 放行 + 强提醒（防锁死）
                return self._finish_login(
                    post_data.get('remember', '') in ('1', 'on', 'true'),
                    warn='检测到连续密码错误，但未绑定验证因子且无其他登录入口，已放行。'
                         '强烈建议尽快在安全中心绑定二次验证。')

            # 密码错误
            rec = APIHandler._login_fail.get(client_ip, [0, 0])
            rec[0] += 1
            rec[1] = now_ts
            APIHandler._login_fail[client_ip] = rec
            self.send_json({
                'success': False,
                'error': '密码错误，请重试',
                'fail_count': rec[0],
                'mfa_threshold': threshold,
            }, 401)
            return

        # ── Phase 2：TOTP ──
        if phase == '2':
            return self._phase2_totp(post_data, client_ip, now_ts)

        # ── Phase 3：SMS 验证码 ──
        if phase == '3':
            return self._phase3_sms(post_data, client_ip, now_ts)

        # ── Phase webauthn：Passkey 作为第二因子 ──
        if phase == 'webauthn_mfa':
            return self._phase_webauthn_mfa(post_data, client_ip, now_ts)

        # ── Phase sms_login：短信登录（无密码，仅绑定手机可用） ──
        if phase == 'sms_login':
            return self._phase_sms_login(post_data, client_ip, now_ts)

        self.send_json({'success': False, 'error': '非法的登录阶段'}, 400)

    def _phase2_totp(self, post_data, client_ip, now_ts):
        p1token = post_data.get('phase1_token', '')
        code = post_data.get('totp_code', '').strip()
        if not self._verify_phase1_token(p1token):
            return self.send_json({'success': False,
                                   'error': '登录会话已过期（超过 5 分钟），请重新输入密码'}, 401)
        try:
            from . import totp as _totp
            r = _totp.verify_login(code)
        except Exception as e:
            return self.send_json({'success': False, 'error': f'两步验证服务异常: {e}'}, 500)
        if not r.get('success'):
            rec = APIHandler._login_fail.get(client_ip, [0, 0])
            rec[0] += 1; rec[1] = now_ts
            APIHandler._login_fail[client_ip] = rec
            return self.send_json({'success': False, 'error': r.get('msg', '验证码错误，请重试')}, 401)
        APIHandler._login_fail.pop(client_ip, None)
        return self._finish_login(post_data.get('remember', '') in ('1', 'on', 'true'))

    def _phase3_sms(self, post_data, client_ip, now_ts):
        p1token = post_data.get('phase1_token', '')
        code = post_data.get('sms_code', '').strip()
        if not self._verify_phase1_token(p1token):
            return self.send_json({'success': False,
                                   'error': '登录会话已过期（超过 5 分钟），请重新输入密码'}, 401)
        try:
            from . import sms as _sms
            binding = _sms._get_binding()
            if not binding or not binding.get('phone'):
                return self.send_json({'success': False, 'error': '未绑定手机号'}, 400)
            r = _sms.verify_code(binding['phone'], code)
        except Exception as e:
            return self.send_json({'success': False, 'error': f'短信验证服务异常: {e}'}, 500)
        if not r.get('success'):
            rec = APIHandler._login_fail.get(client_ip, [0, 0])
            rec[0] += 1; rec[1] = now_ts
            APIHandler._login_fail[client_ip] = rec
            return self.send_json({'success': False, 'error': r.get('msg', '验证码错误，请重试')}, 401)
        APIHandler._login_fail.pop(client_ip, None)
        return self._finish_login(post_data.get('remember', '') in ('1', 'on', 'true'))

    # ── Phase sms_login：短信登录（无密码，仅绑定手机可用） ──
    def _phase_sms_login(self, post_data, client_ip, now_ts):
        ls = cfg.load_login_security()
        if not ls.get('enable_sms_login'):
            return self.send_json({'success': False, 'error': '短信登录未启用'}, 403)
        code = post_data.get('sms_code', '').strip()
        if not code:
            return self.send_json({'success': False, 'error': '请输入验证码'}, 400)
        try:
            from . import sms as _sms
            binding = _sms._get_binding()
            if not binding or not binding.get('phone'):
                return self.send_json({'success': False, 'error': '尚未绑定手机号，无法使用短信登录'}, 400)
            r = _sms.verify_code(binding['phone'], code)
        except Exception as e:
            return self.send_json({'success': False, 'error': f'短信验证服务异常: {e}'}, 500)
        if not r.get('success'):
            rec = APIHandler._login_fail.get(client_ip, [0, 0])
            rec[0] += 1; rec[1] = now_ts
            APIHandler._login_fail[client_ip] = rec
            return self.send_json({'success': False, 'error': r.get('msg', '验证码错误，请重试')}, 401)
        APIHandler._login_fail.pop(client_ip, None)
        return self._finish_login(post_data.get('remember', '') in ('1', 'on', 'true'))

    # ───────────────── 扫码登录（微信消息确认） ─────────────────
    def _scan_prune(self):
        now = datetime.now().timestamp()
        dead = [t for t, s in APIHandler._scan_sessions.items()
                if now - s.get('created', 0) > APIHandler._SCAN_MAX_AGE]
        for t in dead:
            APIHandler._scan_sessions.pop(t, None)

    def _scan_get(self, token):
        if not token:
            return None
        self._scan_prune()
        s = APIHandler._scan_sessions.get(token)
        if not s:
            return None
        if datetime.now().timestamp() - s.get('created', 0) > APIHandler._SCAN_MAX_AGE:
            APIHandler._scan_sessions.pop(token, None)
            return None
        return s

    def _scan_panel_domain(self):
        try:
            env = cfg.load_env()
            if env.get('DOMAIN_ENABLED') == 'true' and env.get('DOMAIN_NAME'):
                return env['DOMAIN_NAME']
        except Exception:
            pass
        return self.headers.get('Host', '') or ''

    def _webauthn_request_origin(self):
        """返回 WebAuthn 所需的 RP 域名和完整来源（含协议及非默认端口）。"""
        host = self.headers.get('Host', '') or 'localhost'
        hostname = urllib.parse.urlsplit('//' + host).hostname or 'localhost'
        forwarded = self.headers.get('X-Forwarded-Proto', '').split(',')[0].strip().lower()
        scheme = forwarded if forwarded in ('http', 'https') else (
            'http' if hostname in ('localhost', '127.0.0.1') else 'https')
        return hostname, f'{scheme}://{host}'

    def _scan_capabilities(self):
        """扫码登录只依赖手机可访问的公网域名，确认时复用面板登录态。"""
        domain = self._scan_panel_domain()
        if not domain:
            return {'available': False, 'reason': '未配置面板域名，手机无法访问确认页'}
        return {'available': True, 'reason': ''}

    def _handle_scan_page(self, path, params):
        """手机扫码后复用面板登录态；只有已登录手机的 POST 请求才能确认。"""
        token = (params.get('token', [''])[0] or '').strip()
        s = self._scan_get(token)
        now = datetime.now().timestamp()
        if not s:
            return self._scan_html_page('二维码已失效', '该登录二维码已过期或不存在，请在电脑端重新获取。')
        if s.get('status') == 'confirmed':
            return self._scan_html_page('已确认', '本次登录已确认，请在电脑端继续。')
        if s.get('status') == 'used':
            return self._scan_html_page('已失效', '该二维码已使用，请重新获取。')

        scan_target = '/scan?token=' + urllib.parse.quote(token)
        if not self.check_auth():
            login_url = '/login?next=' + urllib.parse.quote(scan_target, safe='')
            return self._scan_html_page(
                '手机验证身份',
                '首次使用请先登录面板。勾选「记住我」后，30 天内扫码只需点击确认，无需给 ClawBot 发消息。',
                login_url, '登录并继续')

        if path == '/scan' or self.command != 'POST':
            ip = s.get('ip', '未知')
            ts = datetime.fromtimestamp(s.get('created', now)).strftime('%Y-%m-%d %H:%M:%S')
            confirm_url = '/scan_confirm?token=' + urllib.parse.quote(token)
            return self._scan_html_page(
                '确认本次登录？',
                f'请求来源：{ip}；时间：{ts}。请确认这是你本人的操作。',
                confirm_url, '确认登录', 'POST')

        s['status'] = 'confirmed'
        s['confirmed_at'] = now
        return self._scan_html_page(
            '登录已确认',
            '已确认本次登录，请返回电脑端，页面将自动进入系统。')

    def _scan_html_page(self, title, msg, action_url='', action_text='', action_method='GET'):
        import html as _html
        safe_title = _html.escape(title)
        safe_msg = _html.escape(msg)
        action_html = ''
        if action_url:
            url = _html.escape(action_url, quote=True)
            label = _html.escape(action_text)
            if action_method == 'POST':
                action_html = f'<form method="post" action="{url}"><button class="action" type="submit">{label}</button></form>'
            else:
                action_html = f'<a class="action" href="{url}">{label}</a>'
        page = ('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{safe_title}</title>'
                '<style>body{font-family:-apple-system,system-ui,sans-serif;margin:0;'
                'display:flex;align-items:center;justify-content:center;min-height:100vh;'
                'background:#f5f6f8}.card{background:#fff;border-radius:14px;padding:28px 24px;'
                'max-width:340px;width:86%;box-shadow:0 8px 28px rgba(0,0,0,.12);text-align:center}'
                'h2{margin:0 0 12px;font-size:18px;color:#111}p{margin:0;font-size:14px;'
                'color:#555;line-height:1.7}.action{display:block;width:100%;margin-top:22px;padding:13px;'
                'border:0;border-radius:10px;background:#07c160;color:#fff;font-size:16px;font-weight:700;'
                'text-decoration:none;cursor:pointer}</style></head><body>'
                f'<div class="card"><h2>{safe_title}</h2><p>{safe_msg}</p>{action_html}</div></body></html>')
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(page.encode())
        except (BrokenPipeError, ConnectionError):
            pass

    # ── 登录安全配置读取：GET 公开（登录页探测），已登录返回完整含阈值 ──
    def _api_login_security_get(self):
        ls = cfg.load_login_security()
        authed = self.check_auth()
        if ls.get('enable_scan_login'):
            sc = self._scan_capabilities()
        else:
            sc = {'available': False, 'reason': '扫码登录未启用'}
        # 匿名：只暴露功能开关 + 可用找回渠道列表，绝不返回任何绑定身份值（防泄漏/枚举）
        data = {
            'success': True,
            'enable_sms_login': bool(ls.get('enable_sms_login')),
            'enable_scan_login': bool(ls.get('enable_scan_login')),
            'scan_available': bool(sc.get('available')),
            'scan_reason': sc.get('reason', ''),
        }
        try:
            from . import recovery as _rec
            avail = _rec.available_channels()
            data['recovery_channels'] = [ch for ch in ('phone', 'email', 'wechat') if avail.get(ch)]
        except Exception:
            data['recovery_channels'] = []
        if authed:
            # 已登录：返回完整信息（后台展示用）
            try:
                from . import sms as _sms
                sms_status = _sms.status()
                sms_bound = bool(sms_status.get('phone_bound'))
                data['sms_phone_bound'] = sms_bound
                data['sms_phone_masked'] = sms_status.get('phone_masked', '') if sms_bound else ''
                data['password_recovery_available'] = bool(data['recovery_channels'])
            except Exception:
                pass
            data['mfa_fail_threshold'] = ls.get('mfa_fail_threshold', 3)
        return self.send_json(data)

    # ── 登录安全配置保存（需登录，路由层已鉴权） ──
    def _api_login_security_save(self, post_data):
        data = {
            'mfa_fail_threshold': post_data.get('mfa_fail_threshold'),
            'enable_sms_login': post_data.get('enable_sms_login'),
            'enable_scan_login': post_data.get('enable_scan_login'),
        }
        for k in ('enable_sms_login', 'enable_scan_login'):
            if isinstance(data[k], str):
                data[k] = data[k].lower() in ('1', 'true', 'on', 'yes')
        merged = cfg.save_login_security(data)
        return self.send_json({'success': True, 'config': merged})

    # ── 登录密码修改：已登录 + 当前密码校验 ──
    def _api_panel_password_change(self, post_data):
        current = post_data.get('current_password', '')
        new_password = post_data.get('new_password', '')
        confirm = post_data.get('confirm_password', '')
        if not current or not cfg.verify_panel_password(current):
            return self.send_json({'success': False, 'error': '当前密码不正确'}, 400)
        if len(new_password) < 8:
            return self.send_json({'success': False, 'error': '新密码至少需要 8 位'}, 400)
        if new_password != confirm:
            return self.send_json({'success': False, 'error': '两次输入的新密码不一致'}, 400)
        cfg.set_panel_password(new_password)
        APIHandler._phase1_sessions.clear()
        APIHandler._scan_sessions.clear()
        APIHandler._login_fail.pop(self._rate_client_ip(), None)
        threading.Thread(target=notification.send_notification_v2,
                         args=('password_change',), daemon=True).start()
        return self.send_json({'success': True, 'msg': '登录密码已修改，请重新登录', 'relogin': True})

    # ── 找回密码：身份匹配后才发码，支持手机/邮箱/微信 ──
    def _api_recovery_send(self, post_data):
        channel = (post_data.get('channel', '') or '').strip() or 'phone'
        identifier = (post_data.get('identifier', '') or '').strip()
        try:
            from . import recovery as _rec
            return self.send_json(_rec.send(channel, identifier, self._rate_client_ip()))
        except Exception as e:
            return self.send_json({'success': False, 'msg': str(e)[:120]}, 500)

    def _api_recovery_reset(self, post_data):
        channel = (post_data.get('channel', '') or '').strip() or 'phone'
        identifier = (post_data.get('identifier', '') or '').strip()
        code = post_data.get('code', '').strip()
        new_password = post_data.get('new_password', '')
        confirm = post_data.get('confirm_password', '')
        if not re.fullmatch(r'\d{6}', code):
            return self.send_json({'success': False, 'msg': '请输入 6 位数字验证码'}, 400)
        if len(new_password) < 8:
            return self.send_json({'success': False, 'msg': '新密码至少需要 8 位'}, 400)
        if new_password != confirm:
            return self.send_json({'success': False, 'msg': '两次输入的新密码不一致'}, 400)
        try:
            from . import recovery as _rec
            result = _rec.verify(channel, identifier, code)
            if not result.get('success'):
                return self.send_json({'success': False, 'msg': result.get('msg', '验证失败')}, 400)
        except Exception as e:
            return self.send_json({'success': False, 'msg': str(e)[:120]}, 500)
        cfg.set_panel_password(new_password)
        APIHandler._phase1_sessions.clear()
        APIHandler._scan_sessions.clear()
        APIHandler._login_fail.pop(self._rate_client_ip(), None)
        threading.Thread(target=notification.send_notification_v2,
                         args=('password_change',), daemon=True).start()
        return self.send_json({'success': True, 'msg': '密码已重置，请使用新密码登录'})

    # ── 扫码登录：生成二维码 token ──
    def _api_scan_start(self, post_data):
        ls = cfg.load_login_security()
        if not ls.get('enable_scan_login'):
            return self.send_json({'success': False, 'error': '扫码登录未启用'}, 403)
        sc = self._scan_capabilities()
        if not sc.get('available'):
            return self.send_json({'success': False, 'error': sc.get('reason') or '扫码登录暂不可用'}, 403)
        ip = self._rate_client_ip()
        now = datetime.now().timestamp()
        log = [t for t in APIHandler._scan_rate_log.get(ip, []) if now - t < 60]
        if len(log) >= APIHandler._SCAN_RATE:
            return self.send_json({'success': False, 'error': '操作过于频繁，请稍后再试'}, 429)
        log.append(now)
        APIHandler._scan_rate_log[ip] = log
        import secrets as _secrets
        token = _secrets.token_urlsafe(24)
        APIHandler._scan_sessions[token] = {'status': 'pending', 'created': now, 'ip': ip}
        domain = self._scan_panel_domain()
        scan_url = f'https://{domain}/scan?token={token}'
        return self.send_json({'success': True, 'token': token, 'scan_url': scan_url})

    # ── 扫码登录：确认后换取登录 cookie ──
    def _api_scan_login(self, post_data):
        token = (post_data.get('token', '') or '').strip()
        s = self._scan_get(token)
        if not s:
            return self.send_json({'success': False, 'error': '二维码已过期，请重新获取'}, 401)
        if s.get('status') != 'confirmed':
            return self.send_json({'success': False, 'error': '尚未确认，请在手机页面点击确认登录'}, 401)
        s['status'] = 'used'  # 防重放：确认链接/二维码一次性
        APIHandler._login_fail.pop(self._rate_client_ip(), None)
        return self._finish_login(False)

    def _phase_webauthn_mfa(self, post_data, client_ip, now_ts):
        """Passkey 作为第二因子：phase1_token 已过密码阶段，再用 WebAuthn 认证。"""
        p1token = post_data.get('phase1_token', '')
        challenge = post_data.get('challenge', '')
        if not self._verify_phase1_token(p1token):
            return self.send_json({'success': False,
                                   'error': '登录会话已过期（超过 5 分钟），请重新输入密码'}, 401)
        try:
            from . import webauthn as _wa
            _host, _origin = self._webauthn_request_origin()
            cred = json.loads(post_data.get('credential', 'null') or 'null')
            r = _wa.verify_authentication(cred, challenge, rp_id=_host, expected_origin=_origin)
        except Exception as e:
            return self.send_json({'success': False, 'error': f'Passkey 验证异常: {e}'}, 500)
        if not r.get('success'):
            rec = APIHandler._login_fail.get(client_ip, [0, 0])
            rec[0] += 1; rec[1] = now_ts
            APIHandler._login_fail[client_ip] = rec
            return self.send_json({'success': False, 'error': r.get('msg', 'Passkey 验证失败')}, 401)
        APIHandler._login_fail.pop(client_ip, None)
        return self._finish_login(post_data.get('remember', '') in ('1', 'on', 'true'))

    # ========== 配置页面 ==========
    def handle_config_page(self):
        """动态组装配置页面：读取 config.html 模板，替换 <!-- INCLUDE:name --> 为对应 fragment 文件内容"""
        template_path = f'{cfg.CONFIG_DIR}/config.html'
        with open(template_path, 'r', encoding='utf-8') as f:
            html = f.read()
        # 替换所有 <!-- INCLUDE:xxx --> 标记（支持嵌套：fragment 内若还有 INCLUDE 一并展开）
        _seen = set()
        def replace_include(m):
            name = m.group(1)
            if name in _seen:
                return f'<!-- circular include: {name} -->'
            _seen.add(name)
            frag_path = f'{cfg.CONFIG_DIR}/{name}.html'
            if os.path.exists(frag_path):
                with open(frag_path, 'r', encoding='utf-8') as ff:
                    content = ff.read()
                # 递归展开 fragment 内部可能存在的 INCLUDE（如 services.html 内嵌 basic/network...）
                content = re.sub(r'<!--\s*INCLUDE:(\w+)\s*-->', replace_include, content)
                _seen.discard(name)
                return content
            return f'<!-- fragment not found: {name}.html -->'
        html = re.sub(r'<!--\s*INCLUDE:(\w+)\s*-->', replace_include, html)
        # 首屏渲染前注入服务端保存的主题，避免闪烁，且跨域名共享
        theme = cfg.load_ui_theme()
        # 首帧即按地址栏路径显示正确 section，避免先闪仪表盘再跳回当前页
        _initial_section_js = (
            '<script>'
            'try{'
            'var _map={"/basic":"basic","/network":"network","/domain":"domain","/ssl":"ssl",'
            '"/notify":"notify","/ddns":"ddns","/openclaw":"openclaw","/diagnostic":"tools",'
            '"/memotrace":"memotrace","/backup":"backup","/about":"about","/legal":"legal",'
            '"/memos":"memos","/appbuild":"appbuild","/tools":"tools","/memotrace-page":"memotrace"};'
            'var _p=location.pathname||"/";if(_p.length>1&&_p.charAt(_p.length-1)==="/")_p=_p.slice(0,-1);'
            'var _sec=_map[_p]||"dashboard";'
            # 同步打到 <html>，CSS 首帧即据此隐藏非当前 section，避免先闪仪表盘
            'document.documentElement.setAttribute("data-section",_sec);'
            # 兜底：DOMContentLoaded 再纠正一次（应对首帧 JS 被禁用等极端情况）
            'document.addEventListener("DOMContentLoaded",function(){'
            'var _dash=document.getElementById("dashboard");'
            'if(_dash)_dash.style.display=(_sec==="dashboard")?"block":"none";'
            'document.querySelectorAll(".content-section").forEach(function(s){s.style.display="none";});'
            'var _el=document.getElementById("section-"+_sec);'
            'if(_el)_el.style.display=(_sec==="memotrace")?"flex":"block";'
            '});'
            '}catch(e){}'
            '</script>'
        )
        # 首帧 CSS：基于 <html data-section> 隐藏非当前区块，消除「先跳仪表盘再跳回」的闪烁
        _initial_section_css = (
            '<style>'
            'html[data-section] #dashboard{display:none!important}'
            'html[data-section] .content-section{display:none!important}'
            'html[data-section="dashboard"] #dashboard{display:block!important}'
            'html[data-section="overview"] #dashboard{display:block!important}'
            'html[data-section="basic"] #section-basic{display:block!important}'
            'html[data-section="network"] #section-network{display:block!important}'
            'html[data-section="domain"] #section-domain{display:block!important}'
            'html[data-section="ssl"] #section-ssl{display:block!important}'
            'html[data-section="notify"] #section-notify{display:block!important}'
            'html[data-section="ddns"] #section-ddns{display:block!important}'
            'html[data-section="services"] #section-services{display:block!important}'
            'html[data-section="tools"] #section-tools{display:block!important}'
            'html[data-section="openclaw"] #section-openclaw{display:block!important}'
            'html[data-section="memotrace"] #section-memotrace{display:flex!important}'
            'html[data-section="backup"] #section-backup{display:block!important}'
            'html[data-section="about"] #section-about{display:block!important}'
            'html[data-section="legal"] #section-legal{display:block!important}'
            'html[data-section="memos"] #section-memos{display:block!important}'
            'html[data-section="appbuild"] #section-appbuild{display:block!important}'
            '</style>'
        )
        html = html.replace('</head>',
            '<script>try{document.documentElement.setAttribute("data-theme","%s")}catch(e){}</script>\n%s\n%s\n</head>' % (theme, _initial_section_css, _initial_section_js), 1)
        # 给本地静态资源引用追加基于文件修改时间的版本号，确保"清除缓存"后能真正重新加载最新 JS/CSS
        def _bust_static(m):
            attr = m.group(1)          # 完整属性如 src="..." 或 href="..."
            url = m.group(2)           # 引号内的 URL
            if url.startswith(('http://', 'https://', '//', 'data:')):
                return m.group(0)
            base = url.split('?')[0].split('#')[0]
            full = base if base.startswith('/') else os.path.join(cfg.CONFIG_DIR, base)
            if os.path.exists(full):
                ts = int(os.path.getmtime(full))
            else:
                ts = int(os.path.getmtime(template_path))
            new_url = base + '?v=' + str(ts)
            return attr.split('="', 1)[0] + '="' + new_url + '"'
        html = re.sub(r'((?:src|href)=")([^"]+\.(?:js|css)(?:\?[^"]*)?)"', _bust_static, html)
        self.send_html(html)

    # ========== API GET 处理 ==========
    # 单模块快照的 1 秒响应缓存：前端任何失控轮询（如死循环调用）
    # 在这里被吸收，每模块每秒最多真正查询一次，其余毫秒级返回缓存
    _module_resp_cache = {}

    def handle_api_get(self, endpoint, params):
        # MFA 的 GET/POST 端点集中实现于 handle_api_post，按 self.command 判断方法
        if endpoint in ('webauthn_login_options', 'totp_status', 'totp_recovery_status',
                        'mfa_capabilities', 'webauthn_status', 'sms_status', 'email_status'):
            return self.handle_api_post(endpoint, params)
        # 扫码登录：浏览器轮询确认状态（公开）
        if endpoint == 'scan_status':
            token = (params.get('token', [''])[0] or '').strip()
            s = self._scan_get(token)
            if not s:
                return self.send_json({'success': True, 'status': 'expired'})
            _age = datetime.now().timestamp() - s.get('created', 0)
            return self.send_json({'success': True, 'status': s.get('status', 'pending'),
                                   'expires_in': max(0, int(APIHandler._SCAN_MAX_AGE - _age))})
        # 登录安全配置：GET 公开（登录页探测可用登录方式），已登录返回含阈值的完整配置
        if endpoint == 'login_security':
            return self._api_login_security_get()
        if endpoint == 'dashboard_snapshot':
            # 统一仪表盘快照（数据库为主、JSON为辅）；所有页面状态读取型数据统一来源
            force = params.get('refresh', ['0'])[0] in ('1', 'true', 'yes')
            module = params.get('module', [''])[0] or None
            if module and not force:
                now = time.time()
                key = 'm_' + module
                cached = self._module_resp_cache.get(key)
                if cached and now - cached[0] < 1.0:
                    return self.send_json(cached[1])
                snap = monitor.get_dashboard_snapshot(force=False, module=module)
                self._module_resp_cache[key] = (now, snap)
                return self.send_json(snap)
            return self.send_json(monitor.get_dashboard_snapshot(force=force, module=module))
        if endpoint == 'status':
            # 30s 进程内缓存：服务状态涉及多次 subprocess(systemctl/ps)，
            # 前端多页面轮询，无需每次都重查
            if params.get('refresh', ['0'])[0] not in ('1', 'true', 'yes'):
                _now = time.time()
                _c = _API_CACHE.get('status')
                if _c and (_now - _c[0]) < _API_CACHE_TTL:
                    return self.send_json(_c[1])
                data = monitor.get_service_status()
                _API_CACHE['status'] = (_now, data)
                return self.send_json(data)
        # ── UI 主题偏好（服务端持久化）──
        if endpoint == 'theme':
            return self.send_json({'theme': cfg.load_ui_theme()})
        if endpoint == 'memos_status':
            return self.send_json(memos.status())
        if endpoint == 'memos_config':
            return self.send_json(memos.get_config())
        if endpoint == 'memos_stats':
            return self.send_json(memos.stats())
        if endpoint == 'memos_list':
            keyword = params.get('keyword', [''])[0]
            limit = params.get('limit', ['50'])[0]
            return self.send_json(memos.list_memos(keyword=keyword, limit=limit))
        if endpoint == 'memotrace_info':
            return self.send_json(monitor.get_memotrace_detail())
        if endpoint == 'memotrace_overview':
            # 转发到 memotrace 后端(8091)的全局总览聚合接口（30s 缓存，避免高频轮询）
            _now = time.time()
            _c = _API_CACHE.get('memotrace_overview')
            if _c and (_now - _c[0]) < _API_CACHE_TTL:
                return self.send_json(_c[1])
            try:
                import urllib.request
                req = urllib.request.Request('http://127.0.0.1:8091/api/overview')
                with urllib.request.urlopen(req, timeout=5) as resp:
                    result = json.loads(resp.read().decode('utf-8'))
                _API_CACHE['memotrace_overview'] = (_now, result)
                return self.send_json(result)
            except Exception as e:
                return self.send_json({'error': str(e)}, 500)
        if endpoint == 'memotrace_proxy':
            # 通用转发：把 /api/memotrace_proxy?path=/api/xxx 转给 memotrace(8091)。
            # 面板直接访问 8090 时没有 /memotrace/* 的反代（Caddy 才做），
            # 留痕清理等跨服务接口统一走这里，本地与生产都能用。
            import urllib.request as _ur
            _path = params.get('path', [''])[0]
            if not re.match(r'^/api/[A-Za-z0-9_/-]{1,80}$', _path):
                return self.send_json({'error': '非法路径'}, 400)
            _method = params.get('method', ['GET'])[0].upper()
            _body = None
            if _method == 'POST':
                try:
                    _len = int(self.headers.get('Content-Length') or 0)
                except (TypeError, ValueError):
                    _len = 0
                if _len:
                    try:
                        _body = self.rfile.read(_len)
                    except Exception:
                        import traceback; traceback.print_exc()
                        _body = None
            try:
                _req = _ur.Request('http://127.0.0.1:8091' + _path, data=_body, method=_method)
                if _body is not None:
                    _req.add_header('Content-Type', 'application/json')
                # 声明接受 gzip，让 memotrace 后端走压缩路径
                _req.add_header('Accept-Encoding', 'gzip')
                with _ur.urlopen(_req, timeout=310) as _resp:
                    _raw_bytes = _resp.read()
                    # 后端返回 gzip 时手动解压（urllib 默认不自动解 Content-Encoding）
                    if _resp.headers.get('Content-Encoding') == 'gzip':
                        import gzip as _gz
                        _raw_bytes = _gz.decompress(_raw_bytes)
                    _raw = _raw_bytes.decode('utf-8', 'replace')
                try:
                    return self.send_json(json.loads(_raw))
                except ValueError:
                    return self.send_json({'success': True, 'output': _raw})
            except Exception as e:
                return self.send_json({'error': str(e)}, 500)
        # ── OpenClaw 小龙虾 ──
        if endpoint == 'openclaw/status':
            # 30s 缓存：get_status 会发起网关 HTTP 调用，前端轮询频繁
            if params.get('refresh', ['0'])[0] not in ('1', 'true', 'yes'):
                _now = time.time()
                _c = _API_CACHE.get('openclaw_status')
                if _c and (_now - _c[0]) < _API_CACHE_TTL:
                    return self.send_json(_c[1])
                request_host = self.headers.get('Host', '')
                data = openclaw_mgr.get_status(host=request_host)
                _API_CACHE['openclaw_status'] = (_now, data)
                return self.send_json(data)
        if endpoint == 'openclaw/wechat_status':
            return self.send_json(openclaw_mgr.get_wechat_status())
        if endpoint == 'openclaw/model_config':
            return self.send_json(openclaw_mgr.get_model_config())
        if endpoint == 'openclaw/bind':
            return self.send_json(openclaw_mgr.get_qr_code())
        if endpoint == 'openclaw/logs':
            return self.send_json({'logs': openclaw_mgr.get_install_log()})
        if endpoint == 'openclaw/deps':
            return self.send_json(openclaw_mgr.install_deps_check())
        if endpoint == 'openclaw/free_models':
            return self.send_json(openclaw_mgr.get_free_models())
        if endpoint == 'openclaw/qqbot_status':
            return self.send_json(openclaw_mgr.get_qqbot_status())
        if endpoint == 'network':
            return self.send_json({
                'lan': utils.get_local_ip(),
                'public': utils.get_public_ip(),
                'public_ipv6': utils.get_public_ipv6(),
                'ipv6': utils.get_ipv6(),
            })

        # RDP 连接信息（Windows 远程桌面连服务器桌面）
        if endpoint == 'rdp_info':
            return self.send_json(cfg.get_rdp_info())
        if endpoint == 'monitor':
            try:
                monitor.save_monitor_history(monitor.get_system_monitor())
            except Exception:
                import traceback; traceback.print_exc()
            return self.send_json(monitor.build_monitor_payload())
        if endpoint == 'monitor/app_disk':
            try:
                return self.send_json({'apps': monitor.get_app_disk_usage()})
            except Exception as e:
                return self.send_json({'apps': [], 'error': str(e)}, 200)
        if endpoint == 'monitor/cpu_detail':
            return self.send_json(monitor.get_cpu_detail())
        if endpoint == 'monitor/mem_detail':
            return self.send_json(monitor.get_mem_detail())
        if endpoint == 'monitor/disk_detail':
            return self.send_json(monitor.get_disk_detail())
        if endpoint == 'monitor/processes':
            page = int(params.get('page', [1])[0])
            per_page = int(params.get('per_page', [50])[0])
            sort_by = params.get('sort_by', ['cpu'])[0]
            sort_dir = params.get('sort_dir', ['desc'])[0]
            search = params.get('search', [''])[0]
            return self.send_json(monitor.get_processes(page, per_page, sort_by, sort_dir, search))
        if endpoint == 'monitor_history':
            return self.send_json(monitor.get_monitor_history())
        if endpoint == 'ssl_info':
            return self.send_json(ssl.get_ssl_info())

        # /api/ssl_issue 首次签发 ; /api/ssl_renew 续期
        if endpoint == 'ssl_issue' or endpoint == 'ssl_renew':
            action = 'issue' if endpoint == 'ssl_issue' else 'renew'
            try:
                r = subprocess.run(['bash', '/wechat/lib/ssl_renew.sh', action],
                                   capture_output=True, text=True, timeout=240)
                out = (r.stdout + r.stderr).strip()
                msg = out[-600:] if out else ('操作成功' if r.returncode == 0 else '操作失败')
                return self.send_json({'success': r.returncode == 0, 'msg': msg})
            except Exception as e:
                return self.send_json({'success': False, 'msg': '执行异常: ' + str(e)})
        if endpoint == 'config_overview':
            import os as _os
            channels = notification.load_channels()
            enabled_channels = []
            for cid, cdata in channels.items():
                if cdata.get('enabled') and cdata.get('config'):
                    cfg_data = cdata['config']
                    # 提取渠道中配置的关键字段（掩码显示）
                    summary = {}
                    for fk, fv in cfg_data.items():
                        if fk in ('token', 'pass', 'sendkey', 'api_key', 'secret', 'password', 'app_id', 'client_secret', 'smtp_pass', 'bot_token'):
                            sv = str(fv)
                            summary[fk] = (sv[:4] + '****') if len(sv) > 4 else '****'
                        elif fk in ('smtp_user', 'to_email', 'user', 'phone', 'webhook_url', 'channel_id'):
                            summary[fk] = str(fv)
                    cdef = notification.CHANNEL_DEFS.get(cid, {})
                    enabled_channels.append({
                        'id': cid,
                        'name': cdef.get('name', cid),
                        'icon': cdef.get('icon', ''),
                        'fields': summary
                    })
            openclaw_cfg = _os.path.expanduser("~/.openclaw/openclaw.json")
            openclaw_auth = _os.path.expanduser("~/.openclaw/auth-profiles.json")
            image_key = "/wechat/image_aes_key.txt"
            panel_passwd = cfg.PANEL_PASS_FILE
            return self.send_json({
                'channels': enabled_channels,
                'has_image_key': _os.path.exists(image_key),
                'has_openclaw_config': _os.path.exists(openclaw_cfg),
                'has_openclaw_auth': _os.path.exists(openclaw_auth),
                'has_panel_password': _os.path.exists(panel_passwd),
                'panel_password_set': bool(cfg.load_panel_password()),
            })
        if endpoint == 'templates':
            return self.send_json(notification.load_templates())
        if endpoint == 'notify_tags':
            payload = notify_catalog.catalog_payload()
            tpls = notification.load_templates()
            for ev in payload['events']:
                tpl = tpls.get(ev['id'], {}) or {}
                ev['enabled'] = bool(tpl.get('enabled', True))
                ev['throttle_minutes'] = tpl.get('throttle_minutes', 10)
                # 事件开关与静默分钟以模板为准（模板是发送时的实际依据），
                # 同步回 event_cfg，避免前端保存时用旧值覆盖模板。
                evcfg = payload['event_cfg'].setdefault(ev['id'], {})
                evcfg['enabled'] = ev['enabled']
                evcfg['throttle_minutes'] = ev['throttle_minutes']
            return self.send_json(payload)
        if endpoint == 'notify_preview':
            event_id = params.get('event', ['wechat_offline'])[0]
            sel = notify_catalog.load_tags()['selection']
            title, content = notify_catalog.build_message(
                event_id, _build_test_kwargs(event_id), sel)
            return self.send_json({'success': True, 'title': title, 'content': content})
        if endpoint == 'channels':
            return self.send_json(notification.load_channels())
        if endpoint == 'channel_defs':
            return self.send_json(notification.CHANNEL_DEFS)
        # 仪表盘告警时间线：最近 N 条通知事件（倒序，字段裁剪）
        if endpoint == 'notify_queue':
            try:
                limit = int(params.get('limit', ['20'])[0])
            except Exception:
                import traceback; traceback.print_exc()
                limit = 20
            limit = max(1, min(limit, 50))
            with_content = params.get('with_content', ['0'])[0] in ('1', 'true', 'yes', 'on')
            return self.send_json({'items': notification.get_notify_queue(
                limit=limit, with_content=with_content)})
        if endpoint == 'test_channel':
            channel_id = params.get('channel', ['openclaw'])[0]
            ok, msg = notification.test_channel(channel_id)
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'ssl_check' or params.get('action', [''])[0] == 'ssl_check':
            cert = f'{cfg.SSL_DIR}/full.crt'
            key = f'{cfg.SSL_DIR}/private.key'
            msgs = []
            if os.path.exists(cert):
                msgs.append(f'证书文件: {cert} ({os.path.getsize(cert)} bytes)')
            else:
                msgs.append(f'证书文件不存在: {cert}')
            if os.path.exists(key):
                msgs.append(f'私钥文件: {key} ({os.path.getsize(key)} bytes)')
            else:
                msgs.append(f'私钥文件不存在: {key}')
            return self.send_json({'success': True, 'msg': '\n'.join(msgs)})
        if endpoint == 'test_notify' or params.get('action', [''])[0] == 'test_notify':
            ok, msg = notification.send_notification('test')
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'notify' or params.get('action', [''])[0] == 'notify':
            event_id = params.get('event', ['wechat_offline'])[0]
            # 手动推送统一走 _build_test_kwargs，避免与 POST 测试端点不一致
            ok, msg = notification.send_notification_v2(event_id, is_test=True,
                                                        **_build_test_kwargs(event_id))
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'proxy':
            return self.send_json(proxy.load_proxy_rules())
        if endpoint == 'ddns_config':
            return self.send_json(ddns.load_ddns_config())
        if endpoint == 'network_info':
            # 30s 进程内缓存：network.html 切页/重载会连续拉取，无需每次都做公网检测
            _now = time.time()
            _c = _API_CACHE.get('network_info')
            if _c and (_now - _c[0]) < _API_CACHE_TTL:
                return self.send_json(_c[1])
            # ── 并行化 4 个网络检测（以前串行可达 10s+）──
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=4) as executor:
                f_ip = executor.submit(utils.get_local_ip)
                f_pub = executor.submit(utils.get_public_ip)
                f_ip6 = executor.submit(utils.get_ipv6)
                f_pub6 = executor.submit(utils.get_public_ipv6)
                ip = f_ip.result()
                pub = f_pub.result()
                ip6 = f_ip6.result()
                pub6 = f_pub6.result()

            config = cfg.load_env()
            proxy_rules = proxy.load_proxy_rules()
            proto = 'https' if proxy_rules.get('ssl_enabled', False) and config.get('SSL_ENABLED', 'false') == 'true' else 'http'
            main_domain = proxy_rules.get('main_domain', '') or config.get('DOMAIN_NAME', '')
            servers_info = []
            ports_seen = set()
            for s in proxy_rules.get('servers', []):
                p = s.get('port', '')
                if p and p not in ports_seen:
                    ports_seen.add(p)
                    servers_info.append({'port': p, 'name': s.get('name', ''), 'domain': s.get('domain', ''), 'enabled': s.get('enabled', False)})
            # 默认网关（几乎零耗时，取 ip route 的 default 行）
            gateway = '—'
            try:
                r = subprocess.run("ip route 2>/dev/null | awk '/^default/ {print $3; exit}'",
                                   shell=True, capture_output=True, text=True, timeout=5)
                gw = r.stdout.strip()
                if gw:
                    gateway = gw
            except Exception:
                import traceback; traceback.print_exc()
                pass
            payload = {
                'lan': ip, 'public': pub, 'public_ipv6': pub6, 'ipv6': ip6,
                'ports': servers_info,
                'main_domain': main_domain,
                'proto': proto,
                'gateway': gateway,
                'ssl': proxy_rules.get('ssl_enabled', False),
            }
            _API_CACHE['network_info'] = (time.time(), payload)
            return self.send_json(payload)
        if endpoint == 'runtime':
            return self.send_json({'success': True, 'services': runtime_status()})
        if endpoint == 'action':
            action = params.get('action', [''])[0]
            return self.handle_cmd(action, params)
        if endpoint == 'sys_tool':
            tool = params.get('tool', [''])[0]
            mode = params.get('mode', [''])[0]
            args = params.get('args', [''])[0]
            return self.send_json(system_tools.run(tool, mode, args))
        if endpoint == 'sys_tool_async':
            # 缓存/日志清理：启动后台任务，前端轮询 task_progress 显示进度
            if not self.check_auth():
                return self.send_json({'error': '未登录', 'need_login': True}, 401)
            args = params.get('args', [''])[0]
            items = [x for x in args.split(',') if x]
            return self.send_json(system_tools.start_clean_async(items))
        if endpoint == 'task_progress':
            if not self.check_auth():
                return self.send_json({'error': '未登录', 'need_login': True}, 401)
            return self.send_json(task_progress.get(params.get('id', [''])[0]))
        if endpoint == 'netdisk':
            if params.get('action', [''])[0] == 'upload':
                return self.send_json(netdisk.upload_local(params.get('name', [''])[0]))
            return self.send_json({
                'success': True,
                'enabled': netdisk.enabled(),
                'count': len(netdisk.enabled()),
            })
        # ── OpenAList Lite: 多网盘可视化管理（统一走 rclone） ──
        if endpoint == 'rclone_remotes':
            from . import netdisk_admin
            return self.send_json(netdisk_admin.list_remotes())
        if endpoint == 'rclone_schema':
            from . import netdisk_admin
            return self.send_json(netdisk_admin.get_schema())
        if endpoint == 'rclone_test':
            from . import netdisk_admin
            return self.send_json(netdisk_admin.test_remote(params.get('name', [''])[0]))
        if endpoint == 'rclone_authorize':
            from . import netdisk_admin
            _extra = {}
            for _k in ('client_id', 'client_secret', 'app_id', 'app_secret'):
                _v = params.get(_k, [''])[0].strip()
                if _v:
                    _extra[_k] = _v
            return self.send_json(netdisk_admin.authorize_start(
                params.get('type', [''])[0], **_extra))
        if endpoint == 'rclone_authorize_result':
            from . import netdisk_admin
            return self.send_json(netdisk_admin.authorize_get(params.get('poll_id', [''])[0]))
        if endpoint == 'backup_config':
            if params.get('action', [''])[0] == 'test':
                return self.send_json(backup_config.test(params.get('transport', [''])[0]))
            return self.send_json(backup_config.get())
        if endpoint == 'full_backup':
            if params.get('action', [''])[0] == 'sizes':
                return self.send_json(full_backup.sizes())
            return self.send_json(full_backup.status())
        if endpoint == 'remote_backup':
            action = params.get('action', [''])[0]
            if action == 'create':
                return self.send_json(remote_backup.create())
            if action == 'fetch':
                return self.send_json(remote_backup.fetch(params.get('name', [''])[0]))
            if action == 'delete':
                names = params.get('names', [''])[0]
                if names:
                    return self.send_json(remote_backup.delete_many(
                        [n for n in names.split(',') if n]))
                return self.send_json(remote_backup.delete(params.get('name', [''])[0]))
            res = remote_backup.list_remote()
            res['local'] = remote_backup.local_auto_list().get('items', [])
            return self.send_json(res)
        if endpoint == 'remote_dir':
            action = params.get('action', [''])[0]
            path = params.get('path', [''])[0]
            override_map = {
                'BACKUP_TRANSPORT': 'transport', 'BACKUP_REMOTE': 'remote',
                'BACKUP_RCLONE_REMOTE': 'rclone', 'BACKUP_WEBDAV_URL': 'webdav_url',
                'BACKUP_WEBDAV_USER': 'webdav_user', 'BACKUP_ALIYUNPAN_PATH': 'aliyun',
                'BACKUP_BAIDU_PATH': 'baidu',
            }
            overrides = {}
            for key, qname in override_map.items():
                val = params.get(qname, [''])[0]
                if val:
                    overrides[key] = val
            if action == 'list':
                return self.send_json(remote_dir.list_dirs(path, overrides))
            if action == 'create':
                return self.send_json(remote_dir.create_dir(path, params.get('name', [''])[0], overrides))
            return self.send_json(remote_dir.root_path(overrides))
        if endpoint == 'cloud_auth':
            action = params.get('action', [''])[0]
            provider = params.get('provider', [''])[0]
            sid = params.get('sid', [''])[0]
            if action == 'start':
                return self.send_json(cloud_auth.start(provider))
            if action == 'poll':
                return self.send_json(cloud_auth.poll(sid))
            if action == 'cancel':
                return self.send_json(cloud_auth.cancel(sid))
            return self.send_json(cloud_auth.auth_status(provider))
        if endpoint == 'backup_list':
            return self.send_json({'success': True, 'backups': backup.backup_list()})
        if endpoint == 'backup_create':
            pwd = params.get('pwd', [''])[0]
            ok, _fpath, msg = backup.backup_create(pwd)
            return self.send_json({'success': ok, 'msg': msg, 'backups': backup.backup_list() if ok else []})
        if endpoint == 'backup_delete':
            name = params.get('name', [''])[0]
            ok, msg = backup.backup_delete(name)
            return self.send_json({'success': ok, 'msg': msg, 'backups': backup.backup_list() if ok else []})
        if endpoint == 'auto_backup_list':
            return self.send_json({'success': True, 'backups': backup.auto_backup_list()})
        if endpoint == 'auto_backup_delete':
            name = params.get('name', [''])[0]
            fname = os.path.basename(name)
            fpath = os.path.join(cfg.CHAT_BACKUP_DIR, 'auto', fname)
            ok = False
            if fname.startswith('wechat-config-') and fname.endswith('.tar.gz') and os.path.exists(fpath):
                try:
                    os.remove(fpath); ok = True
                except OSError:
                    pass
            return self.send_json({'success': ok, 'msg': '已删除' if ok else '删除失败',
                                   'backups': backup.auto_backup_list() if ok else []})
        if endpoint == 'auto_backup_download':
            name = params.get('name', [''])[0]
            fname = os.path.basename(name)
            fpath = os.path.join(cfg.CHAT_BACKUP_DIR, 'auto', fname)
            if not os.path.exists(fpath) or not fname.endswith('.tar.gz'):
                return self.send_json({'error': '文件不存在'}, 404)
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
            self.send_header('Content-Length', str(os.path.getsize(fpath)))
            self.end_headers()
            with open(fpath, 'rb') as f:
                _shutil.copyfileobj(f, self.wfile, length=65536)
            return
        # 安卓客户端 APK 下载：登录后可直接在手机浏览器下载安装
        if endpoint == 'app_download':
            import glob
            cands = glob.glob('/wechat/files/wxpanel-*.apk')
            if not cands:
                return self.send_json({'error': '安装包尚未生成'}, 404)
            apk = max(cands, key=os.path.getmtime)
            apk_name = os.path.basename(apk)
            self.send_response(200)
            self.send_header('Content-Type', 'application/vnd.android.package-archive')
            self.send_header('Content-Disposition', f'attachment; filename="{apk_name}"')
            self.send_header('Content-Length', str(os.path.getsize(apk)))
            self.end_headers()
            import shutil as _sh
            with open(apk, 'rb') as f:
                _sh.copyfileobj(f, self.wfile, length=65536)
            return
        # APP 打包：模块清单 / 已选功能 / 构建状态与日志
        if endpoint == 'app_build':
            return self.send_json(app_build.status())
        if endpoint == 'backup_download':
            name = params.get('name', [''])[0]
            fname = os.path.basename(name)
            fpath = os.path.join(cfg.BACKUP_DIR, fname)
            if not os.path.exists(fpath) or not fname.endswith('.bin'):
                return self.send_json({'error': '文件不存在'}, 404)
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
            self.send_header('Content-Length', str(os.path.getsize(fpath)))
            self.end_headers()
            with open(fpath, 'rb') as f:
                _shutil.copyfileobj(f, self.wfile, length=65536)
            return
        # 微信聊天记录备份
        if endpoint == 'chat_backup_list':
            return self.send_json({'success': True, 'backups': backup.chat_backup_list()})
        if endpoint == 'chat_backup_create':
            ok, _fpath, msg = backup.chat_backup_create()
            return self.send_json({'success': ok, 'msg': msg, 'backups': backup.chat_backup_list() if ok else []})
        if endpoint == 'memotrace_backup_create':
            ok, _fpath, msg = backup.memotrace_backup_create()
            return self.send_json({'success': ok, 'msg': msg, 'backups': backup.chat_backup_list() if ok else []})
        if endpoint == 'chat_backup_delete':
            name = params.get('name', [''])[0]
            ok, msg = backup.chat_backup_delete(name)
            return self.send_json({'success': ok, 'msg': msg, 'backups': backup.chat_backup_list() if ok else []})
        if endpoint == 'chat_backup_restore':
            name = params.get('name', [''])[0]
            if os.path.basename(name).startswith('memotrace_backup_'):
                ok, msg = backup.memotrace_backup_restore(name)
            else:
                ok, msg = backup.chat_backup_restore(name)
            return self.send_json({'success': ok, 'msg': msg, 'backups': backup.chat_backup_list() if ok else []})
        if endpoint == 'chat_backup_download':
            name = params.get('name', [''])[0]
            fname = os.path.basename(name)
            fpath = os.path.join(cfg.CHAT_BACKUP_DIR, fname)
            if not os.path.exists(fpath) or not fname.endswith('.zip'):
                return self.send_json({'error': '文件不存在'}, 404)
            self.send_response(200)
            self.send_header('Content-Type', 'application/zip')
            self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
            self.send_header('Content-Length', str(os.path.getsize(fpath)))
            self.end_headers()
            with open(fpath, 'rb') as f:
                _shutil.copyfileobj(f, self.wfile, length=65536)
            return
        # 旧版 action 参数兼容
        old_action = params.get('action', [''])[0]
        if old_action:
            return self.handle_cmd(old_action, params)
        return self.handle_cmd(endpoint, params)

    # ========== 命令执行 ==========
    def handle_cmd(self, cmd, params):
        cmds = {
            'firewall': 'bash /usr/local/bin/wechat firewall',
            'log_vnc': f'tail -50 {cfg.LOG_DIR}/install-*.log 2>/dev/null; journalctl -u wechat-vnc --no-pager -n 30',
            'log_wechat': f'tail -50 {cfg.LOG_DIR}/wechat.log 2>/dev/null',
            'log_heartbeat': f'tail -50 {cfg.LOG_DIR}/heartbeat.log 2>/dev/null',
            'log_novnc': f'tail -50 {cfg.LOG_DIR}/novnc.log 2>/dev/null',
            'systemctl_status': 'systemctl status wechat-vnc wechat-heart ddns-go --no-pager 2>&1 | head -60',
            'port_check': 'DYNAMIC_PORT_CHECK',
            'process_check': 'ps aux | grep -E "wechat|Xvnc|tightvnc|websockify|novnc|ddns-go" | grep -v grep',
            'disk_check': 'df -h /; du -sh /wechat/*/ 2>/dev/null',
            'memory_check': 'free -h; top -bn1 | head -5',
            'network_check': 'ip addr show 2>/dev/null | grep -E "inet "; curl -s --connect-timeout 3 https://linux.weixin.qq.com/ >/dev/null 2>&1 && echo "微信官网可达" || echo "微信官网不可达"',
            'restart_all': 'systemctl restart wechat-vnc wechat-heart 2>&1',
            'caddy_restart': 'systemctl reload caddy 2>&1',
            'caddy_test': 'caddy validate --config /etc/caddy/Caddyfile 2>&1',
            'ddns_restart': 'systemctl restart ddns-go 2>&1',
            'ddns_start': 'systemctl start ddns-go 2>&1 && systemctl is-active ddns-go',
            'shurufa_status': 'bash /wechat/shurufa/install.sh status',
            'shurufa_install': 'bash /wechat/shurufa/install.sh install_bg',
            'shurufa_install_sogou': 'bash /wechat/shurufa/install.sh install_sogou_bg',
            'shurufa_start': 'bash /wechat/shurufa/install.sh start',
            'shurufa_remove': 'bash /wechat/shurufa/install.sh remove_bg',
            'shurufa_log': 'bash /wechat/shurufa/install.sh log',
            'shurufa_restart_vnc': 'systemctl restart wechat-vnc 2>&1; sleep 2; systemctl is-active wechat-vnc',
            'ssl_check': f'test -f {cfg.SSL_DIR}/full.crt && echo "证书: OK ($(wc -c < {cfg.SSL_DIR}/full.crt) bytes)" || echo "证书: 未上传"; test -f {cfg.SSL_DIR}/private.key && echo "私钥: OK" || echo "私钥: 未上传"',
            'test_notify': 'python3 -c "import sys;sys.path.insert(0,\"/wechat/www\");from api.notification import broadcast_to_channels;print(broadcast_to_channels(\'测试通知\',\'这是一条来自面板的测试告警\'))"',
            'apply_domain': 'echo "请通过保存配置来应用域名设置"',
            # ── 服务管理 ──
            'svc_start_vnc': 'systemctl start wechat-vnc 2>&1',
            'svc_stop_vnc': 'systemctl stop wechat-vnc 2>&1',
            'svc_restart_vnc': 'systemctl restart wechat-vnc 2>&1',
            'svc_detail_vnc': 'systemctl status wechat-vnc --no-pager -l 2>&1',
            'svc_start_novnc': 'systemctl start wechat-novnc 2>&1',
            'svc_stop_novnc': 'systemctl stop wechat-novnc 2>&1',
            'svc_restart_novnc': 'systemctl restart wechat-novnc 2>&1',
            'svc_detail_novnc': 'systemctl status wechat-novnc --no-pager -l 2>&1',
            'svc_start_api': 'systemctl start wechat-api 2>&1',
            'svc_stop_api': 'systemctl stop wechat-api 2>&1',
            'svc_restart_api': 'systemctl restart wechat-api 2>&1',
            'svc_detail_api': 'systemctl status wechat-api --no-pager -l 2>&1',
            'svc_start_heart': 'systemctl start wechat-heart 2>&1',
            'svc_stop_heart': 'systemctl stop wechat-heart 2>&1',
            'svc_restart_heart': 'systemctl restart wechat-heart 2>&1',
            'svc_detail_heart': 'systemctl status wechat-heart --no-pager -l 2>&1',
            'svc_start_caddy': 'systemctl start caddy 2>&1',
            'svc_stop_caddy': 'systemctl stop caddy 2>&1',
            'svc_restart_caddy': 'systemctl restart caddy 2>&1',
            'svc_detail_caddy': 'systemctl status caddy --no-pager -l 2>&1',
            'svc_start_ddns': 'systemctl start ddns-go 2>&1',
            'svc_stop_ddns': 'systemctl stop ddns-go 2>&1',
            'svc_restart_ddns': 'systemctl restart ddns-go 2>&1',
            'svc_detail_ddns': 'systemctl status ddns-go --no-pager -l 2>&1',
            'svc_start_wechat': 'bash -c "source /wechat/www/config/env.sh 2>/dev/null; d=\\$((\\${VNC_PORT:-5901}-5900)); DISPLAY=:\\$d nohup /wechat/program/wechat/wechat >> /wechat/logs/wechat.log 2>&1 &; sleep 2; pgrep -x wechat >/dev/null 2>&1 && echo \\"微信进程已启动\\" || echo \\"微信进程启动失败\\"" 2>&1',
            'svc_stop_wechat': 'pkill -f "/wechat/program/wechat/wechat" 2>/dev/null; sleep 1; pgrep -x wechat >/dev/null 2>&1 && echo "警告: 微信进程可能仍在运行" || echo "微信进程已停止"',
            'svc_restart_wechat': 'bash -c "pkill -f \\"/wechat/program/wechat/wechat\\" 2>/dev/null; sleep 1; source /wechat/www/config/env.sh 2>/dev/null; d=\\$((\\${VNC_PORT:-5901}-5900)); DISPLAY=:\\$d nohup /wechat/program/wechat/wechat >> /wechat/logs/wechat.log 2>&1 &; sleep 2; pgrep -x wechat >/dev/null 2>&1 && echo \\"微信进程已重启\\" || echo \\"微信进程重启失败\\"" 2>&1',
            'svc_detail_wechat': 'ps aux 2>/dev/null | grep -i wechat | grep -v grep; echo "==="; pgrep -x wechat >/dev/null 2>&1 && echo "微信进程状态: 运行中" || echo "微信进程状态: 未运行"',
            'svc_detail_vnc_port': 'ss -tlnp 2>/dev/null; echo "==="; grep -E "VNC_PORT|NOVNC_PORT|API_PORT" /wechat/www/config/env.sh 2>/dev/null || echo "配置文件未找到"',
            # ── MemoTrace ──
            'svc_start_memotrace': 'systemctl start wechat-memotrace 2>&1',
            'svc_stop_memotrace': 'systemctl stop wechat-memotrace 2>&1',
            'svc_restart_memotrace': 'systemctl restart wechat-memotrace 2>&1',
            'svc_detail_memotrace': 'systemctl status wechat-memotrace --no-pager -l 2>&1',
            # ── OpenClaw 小龙虾 ──
            'svc_start_openclaw': 'source ~/.nvm/nvm.sh 2>/dev/null; openclaw gateway start 2>&1',
            'svc_stop_openclaw': 'source ~/.nvm/nvm.sh 2>/dev/null; openclaw gateway stop 2>&1',
            'svc_restart_openclaw': 'source ~/.nvm/nvm.sh 2>/dev/null; openclaw gateway restart 2>&1',
            'svc_detail_openclaw': 'source ~/.nvm/nvm.sh 2>/dev/null; openclaw gateway status 2>&1; echo "==="; openclaw models status 2>&1',
            # ── RDP/xrdp ──
            'svc_start_rdp': 'systemctl start xrdp 2>&1',
            'svc_stop_rdp': 'systemctl stop xrdp 2>&1',
            'svc_restart_rdp': 'systemctl restart xrdp 2>&1',
            'svc_detail_rdp': 'systemctl status xrdp --no-pager -l 2>&1',
            'rdp_check': 'echo "=== xrdp 服务状态 ==="; systemctl is-active xrdp 2>&1; echo; echo "=== RDP 端口监听 ==="; ss -tln 2>/dev/null | grep -E ":3389|:13389"; echo; echo "=== 防火墙 3389 重定向规则 ==="; iptables -t nat -C PREROUTING -p tcp --dport 3389 -j REDIRECT --to-port 13389 2>/dev/null && echo "IPv4 PREROUTING 重定向: 3389 -> 13389" || echo "IPv4 PREROUTING 无 3389 规则"; ip6tables -t nat -C PREROUTING -p tcp --dport 3389 -j REDIRECT --to-port 13389 2>/dev/null && echo "IPv6 PREROUTING 重定向: 3389 -> 13389" || echo "IPv6 PREROUTING 无 3389 规则"',
            'openclaw_check': 'echo "=== OpenClaw 小龙虾网关 ==="; source ~/.nvm/nvm.sh 2>/dev/null; openclaw gateway status 2>&1; echo; echo "=== 监听端口 ==="; ss -tlnp 2>/dev/null | grep ":18789" || echo "18789 未监听"; echo; echo "=== 微信绑定状态 ==="; source ~/.nvm/nvm.sh 2>/dev/null; openclaw wechat status 2>&1 || echo "无法获取绑定状态"',
            'memotrace_check': 'echo "=== MemoTrace 服务状态 ==="; systemctl is-active wechat-memotrace 2>&1; echo; echo "=== 监听端口 ==="; ss -tlnp 2>/dev/null | grep ":8091" || echo "8091 未监听"; echo; echo "=== /api/status ==="; curl -s --connect-timeout 3 http://127.0.0.1:8091/api/status 2>/dev/null | python3 -m json.tool 2>/dev/null || echo "Memotrace 服务不可达"',
            'memotrace_status': 'curl -s --connect-timeout 3 http://127.0.0.1:8091/api/status 2>/dev/null | python3 -m json.tool 2>/dev/null || echo "Memotrace 服务不可达"',
            'memotrace_prepare': 'python3 -c "'
                + 'import sys; sys.path.insert(0,\"/wechat/www/memotrace\"); '
                + 'from web_server import prepare_workspace_data; '
                + 'ok, msg = prepare_workspace_data(); '
                + 'print(msg)" 2>&1',
        }
        if cmd in cmds:
            command = cmds[cmd]
            if cmd == 'port_check':
                env = cfg.load_env()
                vnc_p = env.get('VNC_PORT', '5901')
                novnc_p = env.get('NOVNC_PORT', '6080')
                ddns_p = env.get('DDNS_PORT', '9876')
                oc_p = env.get('OPENCLAW_PORT', '18789')
                mt_p = env.get('MEMOTRACE_PORT', '8091')
                command = f'netstat -tlnp 2>/dev/null | grep -E "(:{vnc_p}|:{novnc_p}|:{ddns_p}|:{oc_p}|:{mt_p}|80|443) "'
            output = utils.run_command(command)
            diag_cmds = {'port_check', 'process_check', 'disk_check', 'memory_check', 'network_check', 'systemctl_status', 'firewall', 'restart_all', 'log_vnc', 'log_wechat', 'log_heartbeat', 'log_novnc', 'rdp_check', 'openclaw_check', 'memotrace_check'}
            if cmd in diag_cmds and params.get('raw', [''])[0] != '1':
                output = utils.format_to_table(cmd, output)
            return self.send_json({'success': True, 'output': output, 'msg': '命令执行完成'})
        return self.send_json({'success': False, 'msg': f'未知命令: {cmd}', 'output': ''})

    # ========== API POST 处理 ==========
    def handle_api_post(self, endpoint, params):
        method = self.command
        content_type = self.headers.get('Content-Type', '')
        post_data = {}
        file_data = None
        files_list = []

        if 'multipart/form-data' in content_type:
            form = cgi.FieldStorage(fp=self.rfile, headers=self.headers,
                                    environ={'REQUEST_METHOD': 'POST', 'CONTENT_TYPE': content_type})
            items = getattr(form, 'list', None) or list(form.values())
            for item in items:
                if item is None:
                    continue
                if getattr(item, 'filename', None):
                    raw = item.file.read() if item.file else b''
                    if len(raw) > self.MAX_REQUEST_SIZE:
                        self.send_json({'error': '上传文件过大（>50MB），已拒绝'}, 413)
                        return
                    file_data = raw
                    post_data[item.name] = item.filename
                    files_list.append({'name': item.name, 'filename': item.filename, 'data': raw})
                else:
                    post_data[item.name] = item.value
        else:
            body = self.read_body().decode('utf-8', 'ignore')
            if 'application/json' in content_type and body.strip().startswith('{'):
                try:
                    incoming = json.loads(body)
                    if isinstance(incoming, dict):
                        post_data.update(incoming)
                except Exception:
                    pass
            else:
                for pair in body.split('&'):
                    if '=' in pair:
                        k, v = pair.split('=', 1)
                        post_data[urllib.parse.unquote_plus(k)] = urllib.parse.unquote_plus(v)

        # ── APP 打包：保存勾选 / 开始构建 / 终止构建 ──
        if endpoint == 'app_build':
            action = str(post_data.get('action') or '').strip()
            feats = post_data.get('features')
            if isinstance(feats, str):
                feats = [x.strip() for x in feats.split(',') if x.strip()]
            elif not isinstance(feats, list):
                feats = None
            if action == 'save':
                saved = app_build.save_config(feats)
                return self.send_json({'success': True, 'msg': '已保存打包选项',
                                       'features': saved})
            if action == 'start':
                ok, msg = app_build.start_build(feats)
                return self.send_json({'success': ok, 'msg': msg, 'data': app_build.status()})
            if action == 'cancel':
                ok, msg = app_build.cancel_build()
                return self.send_json({'success': ok, 'msg': msg})
            return self.send_json({'success': False, 'msg': '不支持的操作: %s' % action})

        # ── 运行环境卡片：启动/停止/重启/部署 ──
        if endpoint == 'runtime':
            return self.send_json(runtime_action(post_data))

        # ── 扫码登录 / 登录安全配置 ──
        if endpoint == 'scan_start':
            return self._api_scan_start(post_data)
        if endpoint == 'scan_login':
            return self._api_scan_login(post_data)
        if endpoint == 'login_security':
            return self._api_login_security_save(post_data)
        if endpoint == 'panel_password_change':
            return self._api_panel_password_change(post_data)
        if endpoint in ('recovery_send', 'password_recovery_send'):
            return self._api_recovery_send(post_data)
        if endpoint in ('recovery_reset', 'password_recovery_reset'):
            return self._api_recovery_reset(post_data)
        if endpoint in ('email_bind_start', 'email_bind_confirm', 'email_unbind'):
            try:
                from . import account
                if endpoint == 'email_bind_start':
                    return self.send_json(account.bind_start(post_data.get('email', ''), self._rate_client_ip()))
                if endpoint == 'email_bind_confirm':
                    return self.send_json(account.bind_confirm(post_data.get('email', ''), post_data.get('code', '')))
                return self.send_json(account.unbind())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        # /api/notify_preview —— 预览消息（可带未保存的勾选与顺序，不落盘）
        if endpoint == 'notify_preview':
            event_id = post_data.get('event') or params.get('event', ['wechat_offline'])[0]
            tags = notify_catalog.load_tags()
            sel = post_data.get('selection')
            if not isinstance(sel, (list, dict)):
                sel = tags['selection']
            order = post_data.get('order')
            if not isinstance(order, dict):
                order = tags.get('order')
            title, content = notify_catalog.build_message(
                event_id, _build_test_kwargs(event_id), sel, order)
            return self.send_json({'success': True, 'title': title, 'content': content})

        # /api/legal_law_match —— 关键词 → 法律法规确定性匹配（不依赖大模型）
        if endpoint == 'legal_law_match':
            kws = post_data.get('keywords', '')
            if isinstance(kws, str):
                kws = [k.strip() for k in re.split(r'[,，\s]+', kws) if k.strip()]
            province = post_data.get('province', '').strip() or None
            city = post_data.get('city', '').strip() or None
            town = post_data.get('town', '').strip() or None
            return self.send_json(legal_law_match.match(kws, province, city, town))

        # /api/memos_config_save —— 保存 Memos 接入配置
        if endpoint == 'memos_config_save':
            return self.send_json(memos.save_config(post_data))
        # /api/memos_test —— 测试 Memos 连接
        if endpoint == 'memos_test':
            return self.send_json(memos.test_connection())
        # /api/memos_create —— 保存笔记到 Memos
        if endpoint == 'memos_create':
            content = post_data.get('content', '')
            visibility = post_data.get('visibility', 'PRIVATE')
            return self.send_json(memos.create_memo(content, visibility))
        # /api/memos_delete —— 删除 Memos 笔记
        if endpoint == 'memos_delete':
            return self.send_json(memos.delete_memo(post_data.get('name', '')))

        # /api/legal_evidence_list —— 列出已上传的书面证据
        if endpoint == 'legal_evidence_list':
            return self.send_json(legal_list_evidence())

        # /api/legal_evidence_delete —— 删除某条书面证据
        if endpoint == 'legal_evidence_delete':
            fid = post_data.get('id', '')
            return self.send_json(legal_delete_evidence(fid))

        # /api/legal_upload —— 上传书面证据（支持多文件 + 备注）
        if endpoint == 'legal_upload':
            note = post_data.get('note', '')
            saved = legal_save_evidence(files_list, note)
            return self.send_json({'success': True, 'saved': saved, 'list': legal_list_evidence()['files']})

        # /api/legal_credit_get —— 查询单位全称对应的统一社会信用代码
        if endpoint == 'legal_credit_get':
            name = post_data.get('name', '').strip()
            return self.send_json({'success': True, 'name': name, 'code': legal_get_credit(name)})

        # /api/legal_credit_save —— 记住「单位全称→信用代码」映射
        if endpoint == 'legal_credit_save':
            name = post_data.get('name', '').strip()
            code = post_data.get('code', '').strip().upper()
            if not name or not code:
                return self.send_json({'success': False, 'error': '单位名称与信用代码均不能为空'}, 400)
            legal_save_credit(name, code)
            return self.send_json({'success': True, 'name': name, 'code': code})

        # /api/theme —— 保存界面主题（服务端持久化）
        if endpoint == 'theme':
            theme = post_data.get('theme', '')
            if cfg.save_ui_theme(theme):
                return self.send_json({'success': True, 'theme': theme})
            return self.send_json({'success': False, 'error': '无效的主题值'}, 400)

        # /api/templates
        if endpoint == 'templates':
            try:
                body = self.read_body().decode('utf-8', 'ignore')
                if body.strip().startswith('{'):
                    templates_data = json.loads(body)
                    notification.save_templates(templates_data)
                    return self.send_json({'success': True, 'msg': '通知模板已保存'})
            except Exception:
                import traceback; traceback.print_exc()
                pass
            return self.send_json({'success': False, 'msg': '模板数据格式错误'}, 400)

        # /api/notify_tags —— 通知内容项（复选框）选择 + 事件开关/静默分钟
        if endpoint == 'notify_tags':
            try:
                body = self.read_body().decode('utf-8', 'ignore')
                if body.strip().startswith('{'):
                    payload = json.loads(body)
                    # 保存前快照：用于生成「到底改了哪一项」的通知明细
                    old_tags = notify_catalog.load_tags()
                    old_templates = notification.load_templates()
                    result = notify_catalog.save_tags(payload)
                    if result.get('success'):
                        # 事件开关与静默分钟写回模板（模板只承担这两项职责）
                        events = payload.get('events')
                        if isinstance(events, dict):
                            templates = notification.load_templates()
                            changed = False
                            for eid, ecfg in events.items():
                                if eid not in templates or not isinstance(ecfg, dict):
                                    continue
                                tpl = templates[eid]
                                if 'enabled' in ecfg:
                                    tpl['enabled'] = bool(ecfg['enabled'])
                                if 'throttle_minutes' in ecfg:
                                    try:
                                        tpl['throttle_minutes'] = max(0, int(ecfg['throttle_minutes']))
                                    except (TypeError, ValueError):
                                        pass
                                changed = True
                            if changed:
                                notification.save_templates(templates)

                        # 对比新旧配置，生成具体变更项；无实际改动不打扰
                        parts = []
                        new_tags = notify_catalog.load_tags()
                        old_sel = set(old_tags.get('selection') or [])
                        new_sel = set(new_tags.get('selection') or [])
                        added = [i for i in (new_tags.get('selection') or []) if i not in old_sel]
                        removed = [i for i in (old_tags.get('selection') or []) if i not in new_sel]
                        if added:
                            parts.append('新增内容：' + '、'.join(
                                notify_catalog.ITEM_MAP.get(i, {}).get('label', i) for i in added))
                        if removed:
                            parts.append('取消内容：' + '、'.join(
                                notify_catalog.ITEM_MAP.get(i, {}).get('label', i) for i in removed))
                        new_templates = notification.load_templates()
                        for eid in sorted(set(old_templates) | set(new_templates)):
                            if eid not in notify_catalog.EVENT_MAP:
                                continue
                            o = old_templates.get(eid) or {}
                            n = new_templates.get(eid) or {}
                            name = notify_catalog.EVENT_MAP[eid].get('name', eid)
                            if bool(o.get('enabled', True)) != bool(n.get('enabled', True)):
                                parts.append(name + ('：开启发送' if n.get('enabled', True) else '：停止发送'))
                            ot = o.get('throttle_minutes', 10)
                            nt = n.get('throttle_minutes', 10)
                            if ot != nt:
                                parts.append('%s：静默 %s→%s 分钟' % (name, ot, nt))
                        if old_tags.get('order') != new_tags.get('order'):
                            parts.append('正文顺序已调整')
                        if parts:
                            detail = '；'.join(parts)
                            if len(parts) > 8:
                                detail = '；'.join(parts[:8]) + ' 等 %d 处' % len(parts)
                            _notify_config_saved({'change_notify': detail})
                    return self.send_json(result)
            except Exception:
                import traceback; traceback.print_exc()
            return self.send_json({'success': False, 'msg': '内容项数据格式错误'}, 400)

        # /api/channels (?channel=xxx 为单渠道保存，不带参数为全量保存)
        if endpoint == 'channels':
            try:
                body = self.read_body().decode('utf-8', 'ignore')
                if body.strip().startswith('{'):
                    incoming = json.loads(body)
                    query_channel = params.get('channel', [''])[0].strip()
                    if query_channel:
                        # 单渠道保存：加载现有数据，只更新指定的渠道
                        channels_data = notification.load_channels()
                        if query_channel not in channels_data:
                            channels_data[query_channel] = incoming
                        else:
                            # 深度合并：保留未传的字段
                            ch = channels_data[query_channel]
                            ch['enabled'] = incoming.get('enabled', ch.get('enabled', False))
                            if 'config' in incoming:
                                ch['config'] = {**ch.get('config', {}), **incoming['config']}
                            channels_data[query_channel] = ch
                        channel_id = query_channel
                    else:
                        channels_data = incoming
                        channel_id = None
                    # 自动应用邮箱预设
                    email_cfg = channels_data.get("email", {}).get("config", {})
                    if email_cfg:
                        channels_data["email"]["config"] = notification.apply_email_presets(email_cfg)
                    # 短信宝密码保证以 MD5 存储
                    smsbao_cfg = channels_data.get("smsbao", {}).get("config", {})
                    if smsbao_cfg:
                        smsbao_cfg = notification.ensure_smsbao_pass_md5(smsbao_cfg)
                        channels_data["smsbao"]["config"] = smsbao_cfg
                    notification.save_channels(channels_data)
                    if channel_id:
                        return self.send_json({'success': True, 'msg': '渠道配置已保存', 'channel': channel_id})
                    return self.send_json({'success': True, 'msg': '通知渠道已保存'})
            except Exception as e:
                import traceback; traceback.print_exc()
                return self.send_json({'success': False, 'msg': '渠道保存失败，请检查配置后重试'}, 400)

        # /api/notify_save - 仅保存通知相关配置（渠道+模板+启用开关），不触碰域名/服务，响应快
        if endpoint == 'notify_save':
            try:
                body = self.read_body().decode('utf-8', 'ignore')
                data = json.loads(body) if body.strip().startswith('{') else {}
                # 启用开关（仅当显式传入时才覆盖，避免单模板保存误关总开关）
                if 'NOTIFY_ENABLED' in data:
                    ne = data.get('NOTIFY_ENABLED', 'false')
                    if ne not in ('true', 'false'):
                        ne = 'false'
                    cfg.save_env_batch({'NOTIFY_ENABLED': ne})
                # 渠道
                ch = data.get('channels')
                if isinstance(ch, dict):
                    notification.save_channels(ch)
                # 模板
                tp = data.get('templates')
                if isinstance(tp, dict):
                    notification.save_templates(tp)
                return self.send_json({'success': True, 'msg': '通知配置已保存'})
            except Exception:
                import traceback as _tb
                _tb.print_exc()
            return self.send_json({'success': False, 'msg': '通知保存失败'}, 400)

        # /api/notify - 测试通知（前端"测试此通知"按钮），与 test_notify 共用真实读数逻辑
        if endpoint == 'notify':
            event_id = params.get('event', ['wechat_offline'])[0]
            test_kwargs = _build_test_kwargs(event_id)
            ok, msg = notification.send_notification_v2(event_id, is_test=True, **test_kwargs)
            return self.send_json({'success': ok, 'msg': msg})

        # /api/test_notify
        if endpoint == 'test_notify':
            event_id = params.get('event', ['wechat_offline'])[0]
            # 监控类模板用服务器真实读数填充，替代原先写死的 82%/50G 假数据
            test_kwargs = _build_test_kwargs(event_id)
            ok, msg = notification.send_notification_v2(event_id, is_test=True, **test_kwargs)
            return self.send_json({'success': ok, 'msg': msg})

        # /api/proxy - 保存代理规则
        if endpoint == 'proxy':
            try:
                body = self.read_body().decode('utf-8', 'ignore')
                if body.strip().startswith('{'):
                    proxy_data = json.loads(body)
                    env = cfg.load_env()
                    novnc_port = env.get('NOVNC_PORT', '6080')
                    api_port = env.get('API_PORT', '8090')
                    ddns_port = env.get('DDNS_PORT', '9876')
                    memotrace_port = env.get('MEMOTRACE_PORT', '8091')
                    openclaw_port = env.get('OPENCLAW_PORT', '18789')
                    port_map = {
                        's0': novnc_port, 's1': novnc_port, 's2': novnc_port,
                        's3': novnc_port, 's4': novnc_port, 's5': novnc_port,
                        's6': api_port, 's7': ddns_port,
                        's8': memotrace_port, 's9': openclaw_port,
                    }
                    for s in proxy_data.get('servers', []):
                        if s.get('id') in port_map:
                            s['port'] = port_map[s['id']]
                    proxy.save_proxy_rules(proxy_data)
                    config = cfg.load_env()
                    if config.get('DOMAIN_ENABLED', 'false') == 'true':
                        ok, dm = proxy.apply_domain_config(config)
                        return self.send_json({'success': ok, 'msg': '代理规则已保存 | ' + dm})
                    return self.send_json({'success': True, 'msg': '代理规则已保存'})
            except Exception:
                import traceback; traceback.print_exc()
                pass
            return self.send_json({'success': False, 'msg': '代理数据格式错误'}, 400)

        # /api/ddns_config - 面板内直接编辑 DDNS-GO 核心配置（不打开 9876）
        if endpoint == 'ddns_config':
            try:
                body = self.read_body().decode('utf-8', 'ignore')
                data = json.loads(body) if body.strip().startswith('{') else {}
                result = ddns.save_ddns_config(data)
                return self.send_json(result, 200 if result.get('success') else 400)
            except Exception as e:
                return self.send_json({'success': False, 'msg': '保存失败: ' + str(e)}, 400)

        # /api/save - 保存配置
        if endpoint == 'save' or (endpoint == '' and post_data):
            if post_data.get('panel_password'):
                return self.send_json({'success': False, 'error': '请前往安全中心验证当前密码后修改登录密码'}, 400)
            post_data.pop('panel_password', None)
            if 'DOMAIN_NAME' in post_data:
                post_data['DOMAIN_NAME'] = re.sub(r'^https?://', '', post_data['DOMAIN_NAME']).strip()

            proxy_msg = ''
            if 'proxy_data' in post_data:
                try:
                    pd = json.loads(post_data['proxy_data'])
                    env_tmp = cfg.load_env()
                    nvp = env_tmp.get('NOVNC_PORT', '6080')
                    avp = env_tmp.get('API_PORT', '8090')
                    ddp = env_tmp.get('DDNS_PORT', '9876')
                    mtp = env_tmp.get('MEMOTRACE_PORT', '8091')
                    ocp = env_tmp.get('OPENCLAW_PORT', '18789')
                    pm = {'s0': nvp, 's1': nvp, 's2': nvp, 's3': nvp, 's4': nvp, 's5': nvp, 's6': avp, 's7': ddp, 's8': mtp, 's9': ocp}
                    for s in pd.get('servers', []):
                        if s.get('id') in pm:
                            s['port'] = pm[s['id']]
                    proxy.save_proxy_rules(pd)
                    proxy_msg = ' | 代理规则已保存'
                except Exception:
                    import traceback; traceback.print_exc()
                    proxy_msg = ' | 代理规则解析失败'

            for k in list(post_data.keys()):
                if k in ['DOMAIN_ENABLED', 'NGINX_ENABLED', 'SSL_ENABLED', 'DDNS_ENABLED', 'NOTIFY_ENABLED', 'SHURUFA_ENABLED']:
                    v = post_data[k]
                    if v in ['on', 'true', '1', 'yes']:
                        post_data[k] = 'true'
                    else:
                        post_data[k] = 'false'

            # 保存前的 env 快照：用于计算本次真正改动的字段（必须在 save_env_batch 之前读取）
            _prev_env = cfg.load_env()

            cfg.save_env_batch(post_data)

            # VNC / RDP 密码设置（两者独立）
            vnc_ok = False
            vnc_msg = ''
            if 'VNC_PASSWORD' in post_data and post_data['VNC_PASSWORD']:
                vnc_ok, msg = cfg.set_vnc_password(post_data['VNC_PASSWORD'])
                vnc_msg = ' | ' + msg if vnc_ok else ' | VNC密码设置失败: ' + msg
                if vnc_ok:
                    del post_data['VNC_PASSWORD']  # 不把明文密码写进 env.sh

            rdp_ok = False
            rdp_msg = ''
            if 'RDP_PASSWORD' in post_data and post_data['RDP_PASSWORD']:
                rdp_ok, msg = cfg.set_rdp_password(post_data['RDP_PASSWORD'])
                rdp_msg = ' | ' + msg if rdp_ok else ' | RDP密码设置失败: ' + msg
                if rdp_ok:
                    del post_data['RDP_PASSWORD']  # 不把明文密码写进 env.sh

            rdp_user_msg = ''
            rdp_user_ok = False
            if 'RDP_USER' in post_data and post_data['RDP_USER']:
                ok, msg = cfg.set_rdp_user(post_data['RDP_USER'])
                rdp_user_ok = ok
                rdp_user_msg = ' | ' + msg if ok else ' | 登录用户设置失败: ' + msg
                if ok:
                    del post_data['RDP_USER']  # 已由 set_rdp_user 写入 env.sh

            domain_msg = ''
            config = cfg.load_env()
            if config.get('DOMAIN_ENABLED', 'false') == 'true':
                ok, dm = proxy.apply_domain_config(config)
                domain_msg = f' | {dm}'

            # 组装保存摘要（必须在启动后台线程之前完成，消除竞态）：
            # 对比保存前的 env 快照，得出本次真正改动的字段，避免无信息量的「全部配置」回执
            _saved_parts = []
            # 结构化变更项：对应通知页「配置变更明细」卡片里的复选框，用户勾哪几项就发哪几项
            _changes = {}
            if 'proxy_data' in post_data:
                _saved_parts.append('代理规则' if proxy_msg == ' | 代理规则已保存' else '代理规则(失败)')
                _changes['change_domain'] = ('代理规则已更新'
                                            if proxy_msg == ' | 代理规则已保存' else '代理规则保存失败')
            if vnc_ok:
                _saved_parts.append('VNC 密码')
                _changes['change_vnc_password'] = '已修改'
            if rdp_ok:
                _saved_parts.append('RDP 密码')
                _changes['change_rdp_password'] = '已修改'
            if rdp_user_ok:
                _saved_parts.append('RDP 用户')
                _changes['change_rdp_user'] = '已修改'
            # 其余业务字段（域名/开关/端口等）：与保存前快照对比，值真正变化的才计入
            _special_keys = {'proxy_data', 'VNC_PASSWORD', 'RDP_PASSWORD', 'RDP_USER'}
            _biz_cn = {
                'DOMAIN_NAME': '域名', 'DOMAIN_ENABLED': '域名开关', 'SSL_ENABLED': 'SSL',
                'DDNS_ENABLED': 'DDNS', 'NOTIFY_ENABLED': '通知', 'SHURUFA_ENABLED': '输入法',
                'NGINX_ENABLED': '反代', 'CADDY_ENABLED': 'Caddy',
                'VNC_PORT': 'VNC端口', 'RDP_PORT': 'RDP端口', 'API_PORT': '面板端口',
                'DDNS_PORT': 'DDNS端口', 'MEMOTRACE_PORT': '留痕端口', 'OPENCLAW_PORT': 'OpenClaw端口',
                'NOVNC_PORT': 'noVNC端口', 'VNC_RESOLUTION': 'VNC分辨率',
                'RDP_ENABLE': 'RDP开关', 'VNC_ENABLE': 'VNC开关', 'WEB_PORT': 'Web端口',
            }
            _biz_saved = []
            for k, v in post_data.items():
                if k in _special_keys or k in ('endpoint', 'action'):
                    continue
                _old_v = _prev_env.get(k)
                if _old_v == v or (not _old_v and not v):
                    continue
                _name = _biz_cn.get(k, k)
                # 敏感字段只提示「已修改」，不回显新旧值
                if any(s in k.upper() for s in ('PASSWORD', 'SECRET', 'TOKEN', 'KEY')):
                    _biz_saved.append(_name + '(已修改)')
                else:
                    _biz_saved.append('%s: %s→%s' % (_name, _old_v if _old_v else '空', v if v else '空'))
            if _biz_saved:
                _saved_parts.append('基础设置(' + '、'.join(_biz_saved) + ')')
                _changes['change_env'] = '、'.join(_biz_saved)
            # 域名配置：仅当本次真正重新应用了域名且值有变化才提示
            if domain_msg and ('DOMAIN_NAME' in post_data or 'DOMAIN_ENABLED' in post_data):
                _domain_changed = (
                    post_data.get('DOMAIN_NAME', _prev_env.get('DOMAIN_NAME', '')) != _prev_env.get('DOMAIN_NAME', '')
                    or post_data.get('DOMAIN_ENABLED', _prev_env.get('DOMAIN_ENABLED', '')) != _prev_env.get('DOMAIN_ENABLED', '')
                )
                if _domain_changed:
                    _saved_parts.append('域名配置')
                    _changes['change_domain'] = '域名配置已更新'
            _summary = '（' + '、'.join(_saved_parts) + '）' if _saved_parts else ''

            # 后台异步任务：DDNS启动、通知发送（不阻塞保存响应）
            from threading import Thread
            ddns_enabled = config.get('DDNS_ENABLED', 'false') == 'true'
            domain_name = config.get('DOMAIN_NAME', '')

            def _bg_tasks():
                if ddns_enabled:
                    subprocess.run(['systemctl', 'start', 'ddns-go'], timeout=5)
                    subprocess.run(['systemctl', 'enable', 'ddns-go'], timeout=5)
                    # 注：域名列表不再由通用保存同步覆盖，避免冲掉用户在「DDNS 配置」页填写的域名。
                    # DDNS 域名以专用 /api/ddns_config 保存为准（单一数据源）。
                    # 微信掉线通知统一由 heartbeat.sh 的状态机基于真实进程判定发出。
                if vnc_ok:
                    notification.send_notification_v2('rdp_vnc_password_change', pwd_type='VNC 直连')
                if rdp_ok:
                    notification.send_notification_v2('rdp_vnc_password_change', pwd_type='RDP 登录')
                # 配置保存回执：只在有实际改动时发送；无改动不打扰。
                # 正文由用户在通知页勾选的「配置变更明细」内容项拼装。
                if not _summary:
                    return
                _notify_config_saved(_changes, {'保存内容': _summary})
            Thread(target=_bg_tasks, daemon=True).start()

            return self.send_json({'success': True,
                                   'msg': ('配置已保存' + _summary) if _summary
                                   else '配置已保存（本次无实际变更，未发送通知回执）'})

        # 证书改由 Caddy 自动管理，不再接收手动上传
        if endpoint == 'upload' and params.get('action', [''])[0] == 'upload_ssl':
            return self.send_json({'success': False,
                                   'msg': 'SSL 已由 Caddy 自动管理，无需手动上传证书'})

        # /api/backup_import
        if endpoint == 'backup_import':
            if file_data:
                pwd = post_data.get('pwd', '')
                ok, msg = backup.backup_import_restore(file_data, pwd)
                return self.send_json({'success': ok, 'msg': msg})
            return self.send_json({'success': False, 'msg': '未收到文件'})

        # /api/chat_backup_import
        if endpoint == 'chat_backup_import':
            if file_data:
                ok, msg = backup.chat_backup_import(file_data)
                return self.send_json({'success': ok, 'msg': msg, 'backups': backup.chat_backup_list() if ok else []})
            return self.send_json({'success': False, 'msg': '未收到文件'})

        # /api/monitor/process/kill
        if endpoint == 'monitor/process/kill':
            body = self.read_body().decode('utf-8', 'ignore')
            try:
                data = json.loads(body)
            except Exception:
                import traceback; traceback.print_exc()
                data = {}
            pid = data.get('pid', 0)
            sig = data.get('signal', '9')
            try:
                pid = int(pid)
            except (ValueError, TypeError):
                return self.send_json({'success': False, 'msg': 'PID 必须为整数'}, 400)
            if not pid or pid <= 0:
                return self.send_json({'success': False, 'msg': '缺少 PID 参数'}, 400)
            if sig not in ('9', '15', '2'):
                return self.send_json({'success': False, 'msg': '信号不合法'}, 400)
            return self.send_json(monitor.kill_process(pid, sig))

        if endpoint == 'backup_config':
            result = backup_config.save(post_data)
            return self.send_json(result)

        # ── OpenAList Lite POST ──
        if endpoint == 'rclone_create':
            from . import netdisk_admin
            name = post_data.get('name', '')
            rtype = post_data.get('type', '')
            fields = {k: v for k, v in post_data.items()
                      if k not in ('name', 'type', 'endpoint', 'upload')}
            return self.send_json(netdisk_admin.create_remote(name, rtype, fields))

        if endpoint == 'rclone_delete':
            from . import netdisk_admin
            return self.send_json(netdisk_admin.delete_remote(post_data.get('name', '')))

        if endpoint == 'rclone_set_default':
            from . import netdisk_admin
            return self.send_json(netdisk_admin.set_backup_remote(post_data.get('remote', '')))

        # ── 两步验证 TOTP 管理（均需已登录） ──
        # ── 登录专用 WebAuthn / SMS 端点（无需登录态） ──
        if endpoint == 'webauthn_login_options' and method == 'GET':
            """登录页「🔑 Passkey 直接登录」按钮 → 先拿 challenge。"""
            try:
                from . import webauthn as _wa
                _host, _origin = self._webauthn_request_origin()
                return self.send_json(_wa.authentication_options(rp_id=_host))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'webauthn_login_verify' and method == 'POST':
            """Passkey 独立登录（no password → 验签 → 发 cookie）。"""
            try:
                from . import webauthn as _wa
                challenge = post_data.get('challenge', '')
                _host, _origin = self._webauthn_request_origin()
                cred = json.loads(post_data.get('credential', 'null') or 'null')
                r = _wa.verify_authentication(cred, challenge, rp_id=_host, expected_origin=_origin)
                if not r.get('success'):
                    return self.send_json(r, 401)
                return self._finish_login(
                    post_data.get('remember', '') in ('1', 'on', 'true'))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'sms_login_send' and method == 'POST':
            """短信登录 / 密码后二次验证：必须输入与绑定一致的手机号才发码，防匿名轰炸。"""
            phone = (post_data.get('phone', '') or '').strip()
            try:
                from . import recovery as _rec
                return self.send_json(_rec.send('phone', phone, self._rate_client_ip()))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)[:120]}, 500)

        # ── 已登录：手机号绑定管理 ──
        if endpoint == 'sms_bind_start' and method == 'POST':
            try:
                from . import sms as _sms
                phone = post_data.get('phone', '').strip()
                return self.send_json(_sms.bind_phone_start(phone, self._rate_client_ip()))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'sms_bind_confirm' and method == 'POST':
            try:
                from . import sms as _sms
                phone = post_data.get('phone', '').strip()
                code = post_data.get('code', '').strip()
                return self.send_json(_sms.bind_phone_confirm(phone, code))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'sms_unbind' and method == 'POST':
            try:
                from . import sms as _sms
                return self.send_json(_sms.unbind_phone())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'totp_status' and method == 'GET':
            try:
                from . import totp as _totp
                return self.send_json(_totp.status())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'totp_bind_start' and method == 'POST':
            try:
                from . import totp as _totp
                return self.send_json(_totp.bind_start())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'totp_bind_confirm' and method == 'POST':
            try:
                from . import totp as _totp
                return self.send_json(_totp.bind_confirm(post_data.get('code', '').strip()))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'totp_unbind' and method == 'POST':
            try:
                from . import totp as _totp
                return self.send_json(_totp.unbind())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'totp_recovery_status' and method == 'GET':
            try:
                from . import totp as _totp
                return self.send_json(_totp.recovery_status())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'totp_recovery_generate' and method == 'POST':
            try:
                from . import totp as _totp
                if not _totp.verify_current(post_data.get('code', '').strip()):
                    return self.send_json({'success': False, 'msg': '请输入当前 6 位验证码'}, 400)
                return self.send_json(_totp.generate_recovery_codes(post_data.get('count') or 10))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        # ── MFA 统一能力探测 ──
        if endpoint == 'mfa_capabilities' and method == 'GET':
            try:
                from . import mfa as _mfa
                return self.send_json(_mfa.capabilities())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        # ── WebAuthn / Passkey ──
        if endpoint == 'install_webauthn' and method == 'POST':
            """后台安装 WebAuthn 依赖，前端轮询真实阶段与安装输出。"""
            import subprocess as _sp
            import importlib as _importlib
            import uuid as _uuid
            from . import webauthn as _wa
            if _wa._WA_OK:
                return self.send_json({'success': True, 'already': True,
                                       'msg': 'Passkey 依赖已安装'})
            task_id = 'webauthn_%s' % _uuid.uuid4().hex[:12]
            if not task_progress.start(task_id, '安装 Passkey 依赖', 3,
                                       stage='准备安装...', detail='正在检查安装环境'):
                return self.send_json({'success': False, 'msg': '无法创建安装进度任务'}, 500)

            def _install_worker():
                output_lines = []
                try:
                    task_progress.update(task_id, 1, '正在下载并安装依赖', '正在连接软件源...')
                    proc = _sp.Popen(
                        ['pip', 'install', '--break-system-packages', 'webauthn[cryptography]'],
                        stdout=_sp.PIPE, stderr=_sp.STDOUT, text=True, bufsize=1)
                    timed_out = [False]

                    def _kill_on_timeout():
                        timed_out[0] = True
                        try:
                            proc.kill()
                        except Exception:
                            pass

                    timer = threading.Timer(120, _kill_on_timeout)
                    timer.start()
                    try:
                        for raw_line in proc.stdout:
                            line = raw_line.strip()
                            if line:
                                output_lines.append(line)
                                output_lines[:] = output_lines[-12:]
                                task_progress.update(task_id, 1, '正在下载并安装依赖', line[-180:])
                        return_code = proc.wait()
                    finally:
                        timer.cancel()
                        proc.stdout.close()
                    if timed_out[0]:
                        task_progress.finish(task_id, False, {
                            'error': '安装超时，请检查网络后重试',
                            'tail': '\n'.join(output_lines)[-600:]}, stage='安装失败')
                        return
                    if return_code != 0:
                        task_progress.finish(task_id, False, {
                            'error': '依赖安装失败，请检查网络或软件源后重试',
                            'tail': '\n'.join(output_lines)[-600:]}, stage='安装失败')
                        return
                    task_progress.update(task_id, 2, '正在验证安装', '依赖已安装，正在检查是否可用')
                    _importlib.invalidate_caches()
                    _importlib.reload(_wa)
                    if not _wa._WA_OK:
                        task_progress.finish(task_id, False, {
                            'error': '依赖已下载，但仍无法加载，请重启面板后重试',
                            'tail': '\n'.join(output_lines)[-600:]}, stage='安装失败')
                        return
                    task_progress.finish(task_id, True, {
                        'msg': 'Passkey 依赖安装成功'}, stage='安装完成')
                except Exception as exc:
                    task_progress.finish(task_id, False, {
                        'error': '安装异常：%s' % exc,
                        'tail': '\n'.join(output_lines)[-600:]}, stage='安装失败')

            threading.Thread(target=_install_worker, daemon=True).start()
            return self.send_json({'success': True, 'task': task_id, 'async': True})

        if endpoint == 'webauthn_status' and method == 'GET':
            try:
                from . import webauthn as _wa
                return self.send_json(_wa.list_credentials())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'webauthn_reg_options' and method == 'POST':
            try:
                from . import webauthn as _wa
                _host, _origin = self._webauthn_request_origin()
                return self.send_json(_wa.registration_options(rp_id=_host))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'webauthn_reg_verify' and method == 'POST':
            try:
                from . import webauthn as _wa
                nickname = post_data.get('nickname', '').strip() or 'Passkey'
                challenge = post_data.get('challenge', '')
                _host, _origin = self._webauthn_request_origin()
                credential = json.loads(post_data.get('credential', 'null') or 'null')
                return self.send_json(_wa.verify_registration(credential, challenge, nickname, rp_id=_host, expected_origin=_origin))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 400)

        if endpoint == 'webauthn_auth_options' and method == 'POST':
            try:
                from . import webauthn as _wa
                _host, _origin = self._webauthn_request_origin()
                return self.send_json(_wa.authentication_options(rp_id=_host))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'webauthn_auth_verify' and method == 'POST':
            try:
                from . import webauthn as _wa
                _host, _origin = self._webauthn_request_origin()
                challenge = post_data.get('challenge', '')
                credential = json.loads(post_data.get('credential', 'null') or 'null')
                return self.send_json(_wa.verify_authentication(credential, challenge, rp_id=_host, expected_origin=_origin))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 400)

        if endpoint == 'webauthn_delete' and method == 'POST':
            try:
                from . import webauthn as _wa
                return self.send_json(_wa.delete_credential(
                    nickname=post_data.get('nickname', '').strip() or None,
                    credential_id=post_data.get('credential_id', '').strip() or None))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        # ── 账号绑定与短信验证码 ──
        if endpoint == 'email_status' and method == 'GET':
            try:
                from . import account
                return self.send_json(account.status())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'sms_status' and method == 'GET':
            try:
                from . import sms as _sms
                return self.send_json(_sms.status())
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'sms_send' and method == 'POST':
            try:
                from . import sms as _sms
                client_ip = self._rate_client_ip()
                phone = post_data.get('phone', '').strip()
                if not re.match(r'^1[3-9]\d{9}$', phone):
                    return self.send_json({'success': False, 'msg': '手机号格式不正确'}, 400)
                return self.send_json(_sms.send_code(phone, client_ip))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'sms_verify' and method == 'POST':
            try:
                from . import sms as _sms
                phone = post_data.get('phone', '').strip()
                code = post_data.get('code', '').strip()
                return self.send_json(_sms.verify_code(phone, code))
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'sms_save' and method == 'POST':
            """保存短信服务商配置；密钥留空时保留原值，不回传密钥明文。"""
            try:
                from pathlib import Path
                from . import sms as _sms
                _file = Path('/wechat/www/config/.sms.json')
                sms_cfg = {k: v.strip() if isinstance(v, str) else v for k, v in post_data.items()
                           if k in ('provider', 'access_key', 'secret', 'sign_name',
                                    'template_code', 'sdk_app_id', 'endpoint', 'password_is_md5',
                                    'method', 'request_type', 'params', 'headers',
                                    'success_field', 'success_value') and v is not None}
                provider = sms_cfg.get('provider', '')
                if provider not in ('aliyun', 'qcloud', 'dxbao', 'custom'):
                    return self.send_json({'success': False, 'msg': '请选择有效的短信服务商'}, 400)
                old = {}
                if _file.exists():
                    try:
                        old = json.loads(_file.read_text(encoding='utf-8'))
                    except Exception:
                        pass
                if old.get('provider') == provider:
                    for key in ('access_key', 'secret'):
                        if key in sms_cfg and not sms_cfg[key] and old.get(key):
                            sms_cfg[key] = old[key]
                merged = {**old, **sms_cfg}
                if provider == 'custom':
                    parsed_url = urllib.parse.urlparse(merged.get('endpoint', ''))
                    if parsed_url.scheme not in ('http', 'https') or not parsed_url.netloc:
                        return self.send_json({'success': False, 'msg': '自定义接口地址必须是有效的 HTTP/HTTPS URL'}, 400)
                    if merged.get('method', 'POST') not in ('GET', 'POST'):
                        return self.send_json({'success': False, 'msg': '请求方式仅支持 GET 或 POST'}, 400)
                    if merged.get('request_type', 'json') not in ('json', 'form'):
                        return self.send_json({'success': False, 'msg': '请求数据格式仅支持 JSON 或表单'}, 400)
                    for field, label in (('params', '请求参数'), ('headers', '请求头')):
                        raw = merged.get(field, '')
                        if not raw:
                            continue
                        try:
                            parsed = json.loads(raw)
                        except (TypeError, ValueError):
                            return self.send_json({'success': False, 'msg': f'{label}必须是有效的 JSON 对象'}, 400)
                        if not isinstance(parsed, dict):
                            return self.send_json({'success': False, 'msg': f'{label}必须是 JSON 对象'}, 400)
                    if bool(merged.get('success_field')) != bool(merged.get('success_value')):
                        return self.send_json({'success': False, 'msg': '成功字段和成功值需同时填写，或同时留空'}, 400)
                elif not _sms._config_complete(merged):
                    return self.send_json({'success': False, 'msg': '请完整填写当前服务商的必填项'}, 400)
                _file.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding='utf-8')
                os.chmod(str(_file), 0o600)
                return self.send_json({'success': True, 'msg': '短信服务商配置已保存'})
            except Exception as e:
                return self.send_json({'success': False, 'error': str(e)}, 500)

        if endpoint == 'local_backup':
            return self.send_json(local_backup.create(
                post_data.get('kind', ''),
                post_data.get('password', ''),
                str(post_data.get('upload', '')).lower() in ('1', 'true', 'yes', 'on')))

        if endpoint == 'full_backup':
            return self.send_json(full_backup.start(
                post_data.get('layers', ''),
                post_data.get('password', ''),
                post_data.get('retention', '')))

        if endpoint == 'remote_backup/restore':
            return self.send_json(remote_backup.restore(post_data.get('name', ''),
                                                        post_data.get('token', '')))

        if endpoint == 'cloud_auth/submit':
            return self.send_json(cloud_auth.submit(post_data.get('sid', ''),
                                                    post_data.get('code', '')))

        # ── OpenClaw 小龙虾 POST ──
        if endpoint == 'openclaw/model':
            provider = post_data.get('provider', '')
            api_key = post_data.get('api_key', '')
            model_id = post_data.get('model_id', None)
            base_url = post_data.get('base_url', None)
            ok, msg = openclaw_mgr.configure_model(provider, api_key, model_id, base_url)
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/gateway':
            action = post_data.get('action', 'start')
            ok, msg = openclaw_mgr.gateway_control(action)
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/unbind':
            return self.send_json(openclaw_mgr.unbind_wechat())
        if endpoint == 'openclaw/test':
            msg = post_data.get('message', 'Hello from OpenClaw!')
            return self.send_json(openclaw_mgr.send_test(msg))
        if endpoint == 'openclaw/ask':
            prompt = post_data.get('prompt', '')
            if not prompt.strip():
                return self.send_json({'success': False, 'text': '', 'error': 'prompt 为空'})
            st = openclaw_mgr.get_status()
            if not st.get('gateway_running'):
                return self.send_json({'success': False, 'text': '', 'error': '小龙虾网关未运行，请先在「小龙虾」面板启动网关并配置模型'})
            try:
                timeout = int(post_data.get('timeout', 180))
            except Exception:
                timeout = 180
            return self.send_json(openclaw_mgr.ask_ai(prompt, timeout=timeout))
        if endpoint == 'openclaw/reset':
            ok, msg = openclaw_mgr.reset_config()
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/free_model':
            provider = post_data.get('provider', 'openrouter')
            model_id = post_data.get('model_id', 'tencent/hy3:free')
            api_key = post_data.get('api_key', '')
            ok, msg = openclaw_mgr.configure_free_model(provider, model_id, api_key)
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/free_model_add':
            provider = post_data.get('provider', '')
            try:
                model = json.loads(post_data.get('model', '{}'))
            except Exception:
                model = {}
            ok, msg = openclaw_mgr.add_free_model(provider, model)
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/free_model_del':
            provider = post_data.get('provider', '')
            model_id = post_data.get('model_id', '')
            ok, msg = openclaw_mgr.delete_free_model(provider, model_id)
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/free_model_sync':
            ok, msg = openclaw_mgr.sync_openrouter_free_models()
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/qqbot':
            app_id = post_data.get('app_id', '')
            client_secret = post_data.get('client_secret', '')
            ok, msg = openclaw_mgr.configure_qqbot(app_id, client_secret)
            return self.send_json({'success': ok, 'msg': msg})
        if endpoint == 'openclaw/unbind_qqbot':
            return self.send_json(openclaw_mgr.unbind_qqbot())

        return self.send_json({'error': 'Unknown POST action', 'endpoint': endpoint}, 404)


# ========== 维权助手：书面证据上传 ==========
def _legal_evidence_dir():
    d = os.path.join(cfg.WECHAT_ROOT, 'www', 'data', 'legal_evidence')
    os.makedirs(d, exist_ok=True)
    return d


def _legal_evidence_index_path():
    return os.path.join(_legal_evidence_dir(), '_index.json')


def legal_list_evidence():
    idx = _legal_evidence_index_path()
    files = []
    try:
        with open(idx, 'r', encoding='utf-8') as f:
            files = json.load(f)
    except Exception:
        files = []
    return {'success': True, 'dir': _legal_evidence_dir(), 'files': files}


def legal_save_evidence(files_list, note=''):
    if not files_list:
        return []
    idx = _legal_evidence_index_path()
    d = _legal_evidence_dir()
    try:
        with open(idx, 'r', encoding='utf-8') as f:
            cur = json.load(f)
    except Exception:
        cur = []
    saved = []
    for item in files_list:
        raw = item.get('data') or b''
        if not raw:
            continue
        fname = item.get('filename', 'evidence.bin')
        # 清洗文件名，避免路径穿越
        base = os.path.basename(fname)
        h = hashlib.sha256(raw).hexdigest()
        ext = ''
        if '.' in base:
            ext = base.rsplit('.', 1)[1].lower()[:10]
        stored = f"{h[:16]}.{ext}" if ext else f"{h[:16]}.bin"
        with open(os.path.join(d, stored), 'wb') as out:
            out.write(raw)
        cur.append({
            'id': h[:16],
            'stored': stored,
            'filename': base,
            'size': len(raw),
            'sha256': h,
            'note': note or '',
            'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        })
        saved.append(base)
    with open(idx, 'w', encoding='utf-8') as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    return saved


def legal_delete_evidence(fid):
    idx = _legal_evidence_index_path()
    d = _legal_evidence_dir()
    try:
        with open(idx, 'r', encoding='utf-8') as f:
            cur = json.load(f)
    except Exception:
        cur = []
    new = [x for x in cur if x.get('id') != fid]
    if len(new) == len(cur):
        return {'success': False, 'error': '未找到该证据'}
    for x in cur:
        if x.get('id') == fid:
            try:
                os.remove(os.path.join(d, x.get('stored', '')))
            except Exception:
                pass
    with open(idx, 'w', encoding='utf-8') as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
    return {'success': True, 'files': new}


# ========== 维权助手：被申请人统一社会信用代码记忆表 ==========
def _legal_credit_path():
    return os.path.join(cfg.WECHAT_ROOT, 'www', 'data', 'legal_credit.json')


def legal_get_credit(name):
    if not name:
        return ''
    p = _legal_credit_path()
    try:
        with open(p, 'r', encoding='utf-8') as f:
            m = json.load(f)
    except Exception:
        return ''
    # 精确匹配优先，其次包含匹配
    if name in m:
        return m[name]
    for k, v in m.items():
        if name in k or k in name:
            return v
    return ''


def legal_save_credit(name, code):
    if not name or not code:
        return
    p = _legal_credit_path()
    try:
        with open(p, 'r', encoding='utf-8') as f:
            m = json.load(f)
    except Exception:
        m = {}
    m[name] = code
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
