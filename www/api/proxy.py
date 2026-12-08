# -*- coding: utf-8 -*-
"""
代理规则 + Nginx 多域名配置生成
"""
import json
import os
import re
import subprocess
from datetime import datetime
from .config import PROXY_FILE, CONFIG_DIR, SSL_DIR, load_env


def load_proxy_rules():
    env = load_env()
    novnc_port = env.get('NOVNC_PORT', '6080')
    api_port = env.get('API_PORT', '8090')
    ddns_port = env.get('DDNS_PORT', '9876')
    memotrace_port = env.get('MEMOTRACE_PORT', '8091')
    openclaw_port = env.get('OPENCLAW_PORT', '18789')

    defaults = {
        "main_domain": "",
        "ssl_enabled": False,
        "servers": [
            {"id": "s0", "name": "noVNC网页", "port": novnc_port, "domain": "", "enabled": False, "location": "/vnc.html"},
            {"id": "s1", "name": "noVNC静态", "port": novnc_port, "domain": "", "enabled": False, "location": "/app/"},
            {"id": "s2", "name": "noVNC核心", "port": novnc_port, "domain": "", "enabled": False, "location": "/core/"},
            {"id": "s3", "name": "noVNC供应商", "port": novnc_port, "domain": "", "enabled": False, "location": "/vendor/"},
            {"id": "s4", "name": "noVNC图片", "port": novnc_port, "domain": "", "enabled": False, "location": "/images/"},
            {"id": "s5", "name": "VNC WebSocket", "port": novnc_port, "domain": "", "enabled": False, "location": "/websockify"},
            {"id": "s6", "name": "配置面板", "port": api_port, "domain": "", "enabled": False, "location": "/"},
            {"id": "s7", "name": "DDNS管理", "port": ddns_port, "domain": "", "enabled": False, "location": "/ddns/"},
            {"id": "s8", "name": "留痕Web", "port": memotrace_port, "domain": "", "enabled": False, "location": "/memotrace/", "strip_path": True},
            {"id": "s9", "name": "小龙虾Gateway", "port": openclaw_port, "domain": "", "enabled": False, "location": "/chat", "ws": True},
        ]
    }
    # 保存原始默认 servers（含 s10 等新增项），避免被 saved 覆盖后丢失
    default_servers = defaults['servers']
    if os.path.exists(PROXY_FILE):
        try:
            with open(PROXY_FILE, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            defaults.update(saved)
            if 'servers' in saved:
                existing_ids = {s['id'] for s in saved['servers']}
                for s in default_servers:
                    if s['id'] not in existing_ids:
                        saved['servers'].append(s)
                port_map = {
                    's0': novnc_port, 's1': novnc_port, 's2': novnc_port,
                    's3': novnc_port, 's4': novnc_port, 's5': novnc_port,
                    's6': api_port, 's7': ddns_port,
                    's8': memotrace_port, 's9': openclaw_port,
                }
                for s in saved['servers']:
                    if s['id'] in port_map:
                        s['port'] = port_map[s['id']]
                defaults = saved
        except Exception:
            pass
    return defaults


def save_proxy_rules(proxy_data):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(PROXY_FILE, 'w', encoding='utf-8') as f:
        json.dump(proxy_data, f, ensure_ascii=False, indent=2)
    return True


def _nginx_location(port, location, name='', extra_opts=None, strip_path=False, ws=False):
    lines = []
    lines.append(f'    # {name} → 127.0.0.1:{port}')
    lines.append(f'    location {location} {{')
    proxy_url = f'http://127.0.0.1:{port}'
    if strip_path:
        proxy_url += '/'
        prefix = location.rstrip('/')
        lines.append(f'        proxy_set_header X-Forwarded-Prefix {prefix};')
    lines.append(f'        proxy_pass {proxy_url};')

    is_ws = ws or 'websockify' in location or 'ws' in location.lower()
    if is_ws:
        lines.append('        proxy_http_version 1.1;')
        lines.append('        proxy_set_header Upgrade $http_upgrade;')
        lines.append('        proxy_set_header Connection "upgrade";')
        lines.append('        proxy_read_timeout 86400;')

    lines.append('        proxy_set_header Host $host;')
    lines.append('        proxy_set_header X-Real-IP $remote_addr;')
    lines.append('        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;')
    lines.append('        proxy_set_header X-Forwarded-Proto $scheme;')
    if extra_opts:
        for opt in extra_opts:
            lines.append(f'        {opt};')
    lines.append('    }')
    lines.append('')
    return lines


def _nginx_server_block(domain, locations, ssl_info, is_default=False, api_port='8090'):
    lines = []
    ssl_enabled = ssl_info.get('enabled', False)
    ssl_cert = ssl_info.get('cert', '/wechat/ssl/full.crt')
    ssl_key = ssl_info.get('key', '/wechat/ssl/private.key')
    server_name = domain if not is_default else '_'
    default_flag = ' default_server' if is_default else ''

    if ssl_enabled:
        lines.append('server {')
        lines.append(f'    listen 80{default_flag};')
        lines.append(f'    listen [::]:80{default_flag};')
        lines.append(f'    server_name {server_name};')
        lines.append('    location ^~ /.well-known/acme-challenge/ {')
        lines.append('        root /wechat/ssl/acme-challenge;')
        lines.append('        default_type "text/plain";')
        lines.append('    }')
        lines.append('    location / {')
        lines.append('        return 301 https://$host$request_uri;')
        lines.append('    }')
        lines.append('}')
        lines.append('')
        lines.append('server {')
        lines.append(f'    listen 443 ssl http2{default_flag};')
        lines.append(f'    listen [::]:443 ssl http2{default_flag};')
        lines.append(f'    server_name {server_name};')
        lines.append(f'    ssl_certificate {ssl_cert};')
        lines.append(f'    ssl_certificate_key {ssl_key};')
    else:
        lines.append('server {')
        lines.append(f'    listen 80{default_flag};')
        lines.append(f'    listen [::]:80{default_flag};')
        lines.append(f'    server_name {server_name};')
        lines.append('    location ^~ /.well-known/acme-challenge/ {')
        lines.append('        root /wechat/ssl/acme-challenge;')
        lines.append('        default_type "text/plain";')
        lines.append('    }')

    lines.append('    access_log /wechat/logs/nginx_access.log;')
    lines.append('    error_log /wechat/logs/nginx_error.log;')
    lines.append('')

    if not is_default:
        lines.append(f'    # 域名: {domain}')

    lines.append('    location = / {')
    lines.append(f'        proxy_pass http://127.0.0.1:{api_port};')
    lines.append('        proxy_set_header Host $host;')
    lines.append('        proxy_set_header X-Real-IP $remote_addr;')
    lines.append('        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;')
    lines.append('        proxy_set_header X-Forwarded-Proto $scheme;')
    lines.append('    }')
    lines.append('')
    lines.append('    location = /logo.svg {')
    lines.append(f'        proxy_pass http://127.0.0.1:{api_port};')
    lines.append('        proxy_set_header Host $host;')
    lines.append('    }')
    lines.append('')

    for loc in locations:
        lpath = loc.get('location', '').strip()
        if not lpath or lpath == '/':
            continue
        lines.extend(_nginx_location(
            loc.get('port', '6080'),
            loc.get('location', '/'),
            loc.get('name', ''),
            loc.get('extra_opts', None),
            loc.get('strip_path', False),
            loc.get('ws', False)
        ))

    lines.append('    location / {')
    lines.append(f'        proxy_pass http://127.0.0.1:{api_port};')
    lines.append('        proxy_set_header Host $host;')
    lines.append('        proxy_set_header X-Real-IP $remote_addr;')
    lines.append('        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;')
    lines.append('        proxy_set_header X-Forwarded-Proto $scheme;')
    lines.append('    }')
    lines.append('}')
    return lines


def _normalize_domains(raw):
    if not raw:
        return []
    clean = raw.replace('\uff0c', ',').replace('\uff0c', ',')
    return [d.strip() for d in re.split(r'[,\s]+', clean) if d.strip()]


def generate_nginx_config(proxy_rules):
    cfg = []
    cfg.append(f'# 乾明Linux微信运维管理面板 Nginx 配置 - 生成于 {datetime.now()}')

    env = load_env()
    api_port = env.get('API_PORT', '8090')

    main_domain_raw = proxy_rules.get('main_domain', '')
    main_domains = _normalize_domains(main_domain_raw)

    ssl_info = {
        'enabled': proxy_rules.get('ssl_enabled', False),
        'cert': proxy_rules.get('ssl_cert_file', '/wechat/ssl/full.crt'),
        'key': proxy_rules.get('ssl_key_file', '/wechat/ssl/private.key'),
    }
    servers = proxy_rules.get('servers', [])

    all_enabled = [s for s in servers if s.get('enabled', False)]
    domain_rules = [s for s in all_enabled if s.get('domain', '').strip()]
    global_rules = [s for s in all_enabled
                    if not s.get('domain', '').strip() and s.get('location', '').strip() != '/']

    if not domain_rules:
        for d in main_domains:
            domain_rules.append({'id': '_auto', 'domain': d, 'location': '', 'port': api_port, 'name': '默认'})

    domain_groups = {}
    for s in domain_rules:
        d = s['domain'].strip()
        domain_groups.setdefault(d, []).append(s)

    for domain, locs in domain_groups.items():
        cfg.append('')
        combined = list(global_rules) + locs
        cfg.extend(_nginx_server_block(domain, combined, ssl_info, api_port=api_port))

    uncovered = [d for d in main_domains if d not in domain_groups]
    for domain in uncovered:
        cfg.append('')
        cfg.extend(_nginx_server_block(domain, global_rules, ssl_info, api_port=api_port))

    if not domain_groups and not main_domains and not global_rules:
        cfg.append('# 无域名/无服务')
        return '\n'.join(cfg)

    cfg.append('')
    cfg.append('server {')
    cfg.append('    listen 80 default_server;')
    cfg.append('    listen [::]:80 default_server;')
    cfg.append('    server_name _;')
    cfg.append('    access_log /wechat/logs/nginx_access.log;')
    cfg.append('    error_log /wechat/logs/nginx_error.log;')
    cfg.append('')
    cfg.append('    location = / {')
    cfg.append(f'        proxy_pass http://127.0.0.1:{api_port};')
    cfg.append('        proxy_set_header Host $host;')
    cfg.append('    }')
    cfg.append('')
    cfg.append('    location = /logo.svg {')
    cfg.append(f'        proxy_pass http://127.0.0.1:{api_port};')
    cfg.append('        proxy_set_header Host $host;')
    cfg.append('    }')
    cfg.append('')
    for loc in global_rules:
        cfg.extend(_nginx_location(loc.get('port', '6080'), loc.get('location', '/'),
                                   loc.get('name', ''), strip_path=loc.get('strip_path', False),
                                   ws=loc.get('ws', False)))
    cfg.append('    location / {')
    cfg.append(f'        proxy_pass http://127.0.0.1:{api_port};')
    cfg.append('        proxy_set_header Host $host;')
    cfg.append('        proxy_set_header X-Real-IP $remote_addr;')
    cfg.append('        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;')
    cfg.append('        proxy_set_header X-Forwarded-Proto $scheme;')
    cfg.append('    }')
    cfg.append('}')

    return '\n'.join(cfg)


DEFAULT_SERVERS = [
    {"name": "noVNC 网页", "port": None, "location": "/vnc.html"},
    {"name": "noVNC 静态", "port": None, "location": "/app/"},
    {"name": "noVNC 核心", "port": None, "location": "/core/"},
    {"name": "noVNC 供应商", "port": None, "location": "/vendor/"},
    {"name": "noVNC 图片", "port": None, "location": "/images/"},
    {"name": "VNC WebSocket", "port": None, "location": "/websockify", "ws": True},
    {"name": "DDNS 管理", "port": None, "location": "/ddns/", "strip_path": True},
    {"name": "留痕 Web", "port": None, "location": "/memotrace/", "strip_path": True},
    {"name": "小龙虾 Gateway", "port": None, "location": "/chat", "ws": True},
]


def _caddy_location_block(loc, api_port, novnc_port, ddns_port, memotrace_port, openclaw_port):
    """根据一条反代规则生成 Caddy handle / handle_path 块（返回行列表）。"""
    lpath = (loc.get('location') or '').strip()
    if not lpath or lpath == '/':
        return []
    name = loc.get('name', '')
    port = loc.get('port')
    forward_auth = [
        '\t\tforward_auth 127.0.0.1:' + str(api_port) + ' {',
        '\t\t\turi /api/auth_check',
        '\t\t}',
    ]
    if port is None:
        if 'DDNS' in name:
            port = ddns_port
        elif '留痕' in name:
            port = memotrace_port
        elif '小龙虾' in name or 'OpenClaw' in name:
            port = openclaw_port
        elif 'noVNC' in name or 'VNC' in name:
            port = novnc_port
        else:
            port = api_port
    strip = loc.get('strip_path', False)
    lines = []
    if strip:
        match = lpath if lpath.endswith('*') else (lpath.rstrip('/') + '/*')
        lines.append('\thandle_path ' + match + ' {')
    elif lpath == '/chat':
        # OpenClaw：proxy_pass 不带 URI，需同时匹配 /chat 与 /chat/...
        lines.append('\thandle /chat {')
        lines.extend(forward_auth)
        lines.append('\t\treverse_proxy 127.0.0.1:' + str(port))
        lines.append('\t}')
        lines.append('\thandle /chat/* {')
        lines.extend(forward_auth)
        lines.append('\t\treverse_proxy 127.0.0.1:' + str(port))
        lines.append('\t}')
        return lines
    else:
        if lpath.endswith('/'):
            match = lpath + '*'
        elif lpath.endswith('*'):
            match = lpath
        elif '.' in lpath:
            match = lpath
        else:
            match = lpath + '*'
        lines.append('\thandle ' + match + ' {')
    need_timeout = (loc.get('name') == '留痕 Web' or lpath == '/memotrace/')
    if need_timeout:
        lines.extend(forward_auth)
        lines.append('\t\treverse_proxy 127.0.0.1:' + str(port) + ' {')
        lines.append('\t\t\ttransport http {')
        lines.append('\t\t\t\tread_timeout 600s')
        lines.append('\t\t\t}')
        lines.append('\t\t}')
    else:
        lines.append('\t\treverse_proxy 127.0.0.1:' + str(port))
    lines.append('\t}')
    return lines


def generate_caddy_config(proxy_rules):
    """生成完整 Caddyfile（替代原 nginx 配置）。"""
    env = load_env()
    api_port = env.get('API_PORT', '8090')
    novnc_port = env.get('NOVNC_PORT', '8060')
    ddns_port = env.get('DDNS_PORT', '9876')
    memotrace_port = env.get('MEMOTRACE_PORT', '8091')
    openclaw_port = env.get('OPENCLAW_PORT', '18789')
    main_domains = _normalize_domains(proxy_rules.get('main_domain', ''))
    servers = proxy_rules.get('servers', [])
    enabled = [s for s in servers if s.get('enabled')]
    if not enabled:
        # 用户未在面板单独启用规则时，使用默认完整反代集合
        enabled = DEFAULT_SERVERS
    domain_rules = [s for s in enabled if s.get('domain', '').strip()]
    global_rules = [s for s in enabled
                    if not s.get('domain', '').strip() and (s.get('location') or '').strip() != '/']
    if not domain_rules:
        for d in main_domains:
            domain_rules.append({'domain': d, 'name': '默认', 'location': '', 'port': api_port})
    domain_groups = {}
    for s in domain_rules:
        domain_groups.setdefault(s['domain'].strip(), []).append(s)
    # RDP (Windows 远程桌面) 端口说明：
    #   标准端口 3389/TCP 对外提供（mstsc 免输端口，连域名即可），
    #   xrdp 实际监听 13389，由防火墙 nat REDIRECT 把入站 3389 重定向到 13389
    #   （规则在 /etc/iptables/rules.v4|v6，由 rdp-redirect.service 开机恢复）。
    #   RDP 是 TCP 协议，标准版 Caddy 2.6.2 无 layer4 模块、无法做 TCP 反代，
    #   故 RDP 不经 Caddy，经域名 DNS 直连（3389 经防火墙重定向）。
    rdp_note = [
        '# ── RDP (Windows 远程桌面) 端口说明 ──',
        '# 标准端口 3389/TCP 对外提供（mstsc 免输端口，连域名即可）；xrdp 实际监听 13389，',
        '# 由防火墙 nat REDIRECT 把入站 3389 重定向到 13389（规则见 /etc/iptables/rules.v4|v6，',
        '# 由 rdp-redirect.service 开机恢复）。',
        '# RDP 为 TCP 协议，标准版 Caddy 2.6.2 无 layer4 模块、无法做 TCP 反代，故 RDP 不经 Caddy，',
        '# 而是经域名 DNS 直连（3389 经防火墙重定向）。如需经 Caddy 统一入口需 caddy-l4 模块。',
    ]
    lines = rdp_note + ['{', '\temail postmaster@' + (main_domains[0] if main_domains else 'example.com'), '}', '']
    # 安全响应头：HSTS / MIME 嗅探 / Referrer / 禁止跨站嵌入
    lines.extend([
        '(security_headers) {',
        '\theader {',
        '\t\tStrict-Transport-Security "max-age=31536000; includeSubDomains"',
        '\t\tX-Content-Type-Options "nosniff"',
        '\t\tReferrer-Policy "strict-origin-when-cross-origin"',
        '\t\tX-Frame-Options "SAMEORIGIN"',
        '\t}',
        '}',
    ])
    # 静态数据目录规则：只允许前端 legal 地区联动需要的两个 JSON 绕过登录直出；
    # 其余 /config/data/*（含 panel_snapshot.db、快照 JSON）一律落回 8090 登录校验。
    # 必须置于兜底反代之前，且固化进生成逻辑以免被 panel 重写覆盖。
    data_block = [
        '\thandle /config/data/legal_laws.json {',
        '\t\troot * /wechat/www',
        '\t\tfile_server',
        '\t}',
        '\thandle /config/data/legal_regions.json {',
        '\t\troot * /wechat/www',
        '\t\tfile_server',
        '\t}',
        '\thandle /config/data/* {',
        '\t\trespond 404',
        '\t}',
        '',
    ]
    for domain, locs in domain_groups.items():
        combined = list(global_rules) + locs
        lines.append('')
        lines.append(domain + ' {')
        lines.append('\timport security_headers')
        lines.append('\t# 显式 :80 跳转块会拦截 HTTP-01 挑战，证书统一走 TLS-ALPN-01（443）')
        lines.append('\ttls {')
        lines.append('\t\tissuer acme {')
        lines.append('\t\t\tdisable_http_challenge')
        lines.append('\t\t}')
        lines.append('\t}')
        for blk in combined:
            lines.extend(_caddy_location_block(blk, api_port, novnc_port, ddns_port, memotrace_port, openclaw_port))
        lines.extend(data_block)
        lines.append('\thandle {')
        lines.append('\t\treverse_proxy 127.0.0.1:' + str(api_port))
        lines.append('\t}')
        lines.append('}')
    uncovered = [d for d in main_domains if d not in domain_groups]
    for domain in uncovered:
        lines.append('')
        lines.append(domain + ' {')
        lines.append('\timport security_headers')
        lines.append('\t# 显式 :80 跳转块会拦截 HTTP-01 挑战，证书统一走 TLS-ALPN-01（443）')
        lines.append('\ttls {')
        lines.append('\t\tissuer acme {')
        lines.append('\t\t\tdisable_http_challenge')
        lines.append('\t\t}')
        lines.append('\t}')
        for blk in global_rules:
            lines.extend(_caddy_location_block(blk, api_port, novnc_port, ddns_port, memotrace_port, openclaw_port))
        lines.extend(data_block)
        lines.append('\thandle {')
        lines.append('\t\treverse_proxy 127.0.0.1:' + str(api_port))
        lines.append('\t}')
        lines.append('}')
    lines.append('')
    lines.append(':80 {')
    # 所有 HTTP 请求统一跳转 HTTPS，避免通过 IP 访问时登录信息明文传输
    target = main_domains[0] if main_domains else '{host}'
    lines.append('\tredir https://' + target + '{uri} 308')
    lines.append('}')
    return '\n'.join(lines)


def apply_domain_config(config):
    if config.get('DOMAIN_ENABLED', 'false') != 'true':
        return True, '域名未启用,无需配置'

    proxy_rules = load_proxy_rules()
    proxy_rules['main_domain'] = config.get('DOMAIN_NAME', '')

    has_any = any(s.get('enabled') for s in proxy_rules.get('servers', []))
    has_main = bool(proxy_rules.get('main_domain', '').strip())
    if not has_any and not has_main:
        return True, '请先在"域名反代"标签页配置代理规则'

    conf_content = generate_caddy_config(proxy_rules)
    # 反向代理已迁移到 Caddy，配置固定写入 /etc/caddy/Caddyfile
    # （NGINX_CONF 仅为兼容键，不再作为实际写入路径）
    caddy_conf = '/etc/caddy/Caddyfile'

    # 先用临时文件校验，避免写坏正在运行的 Caddy
    import tempfile
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', suffix='.caddy', delete=False, encoding='utf-8') as f:
            f.write(conf_content)
            tmp = f.name
        r = subprocess.run(['caddy', 'validate', '--config', tmp, '--adapter', 'caddyfile'],
                           capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return False, f'Caddy配置校验失败:\n{r.stderr}'
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)

    os.makedirs(os.path.dirname(caddy_conf), exist_ok=True)
    with open(caddy_conf, 'w') as f:
        f.write(conf_content)

    subprocess.run(['systemctl', 'reload', 'caddy'], timeout=10)

    domains = set(_normalize_domains(proxy_rules.get('main_domain', '')))
    for s in proxy_rules.get('servers', []):
        if s.get('enabled') and s.get('domain', '').strip():
            domains.add(s['domain'].strip())
    domain_list = ', '.join(sorted(domains)) if domains else '(无域名)'
    return True, f'Caddy已配置 {len(domains)} 个域名: {domain_list}'
