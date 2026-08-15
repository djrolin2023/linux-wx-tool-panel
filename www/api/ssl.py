# -*- coding: utf-8 -*-
"""
SSL 证书信息获取

注意：反向代理已切换至 Caddy，证书由 Caddy 通过 Let's Encrypt 自动签发与续期。
因此这里不再读取 /wechat/ssl 下的手动证书，而是直接连本机 443 端口获取
“当前实际生效”的证书（与 Caddy 服务的一致），并标注为自动管理。
"""
import os
import re
import subprocess
from datetime import datetime
from .config import SSL_DIR, load_env


def _parse_openssl(out, info):
    """解析 openssl x509 -noout 的输出，填充 info。"""
    for line in out.strip().split('\n'):
        if 'subject=' in line:
            info['subject'] = line.split('=', 1)[1].strip()
            m = re.search(r'CN\s*=\s*([^,\s]+)', line)
            if m:
                info['domain'] = m.group(1)
        if 'issuer=' in line:
            info['issuer'] = line.split('=', 1)[1].strip()
        if 'notAfter=' in line:
            date_str = line.split('=', 1)[1].strip()
            info['expire_date'] = date_str
            try:
                exp = datetime.strptime(date_str, '%b %d %H:%M:%S %Y %Z')
                info['days_left'] = (exp - datetime.now()).days
            except Exception:
                pass
        if 'SHA256 Fingerprint=' in line:
            info['fingerprint'] = line.split('=', 1)[1].strip()
        if 'serial=' in line:
            info['serial'] = line.split('=', 1)[1].strip()


def get_ssl_info():
    info = {
        'exists': False, 'domain': '', 'issuer': '', 'expire_date': '', 'days_left': 0,
        'subject': '', 'fingerprint': '', 'serial': '', 'cert_file': '', 'key_file': '',
        'cert_size': 0, 'key_size': 0,
        'managed_by': 'Caddy (Let\'s Encrypt 自动管理)',
        'auto_renew': True,
    }
    config = load_env()
    domains = [d.strip() for d in config.get('DOMAIN_NAME', '').split(',') if d.strip()]

    # 优先：连本机 443 取当前生效证书（最准确，反映 Caddy 实际服务证书）
    for domain in domains:
        try:
            pipe = subprocess.run(
                "echo | openssl s_client -connect 127.0.0.1:443 -servername %s "
                "-noout 2>/dev/null | openssl x509 -noout -subject -issuer "
                "-dates -fingerprint -serial" % domain,
                shell=True, capture_output=True, text=True, timeout=5)
            out = pipe.stdout.strip()
            if out:
                _parse_openssl(out, info)
                info['domain'] = domain
                info['exists'] = True
                break
        except Exception:
            continue

    # 回退：直接读取旧的手动证书文件（Caddy 尚未签发时的兜底）
    cert_file = f'{SSL_DIR}/full.crt'
    if not info['exists'] and os.path.exists(cert_file):
        info['exists'] = True
        info['cert_file'] = cert_file
        info['cert_size'] = os.path.getsize(cert_file)
        try:
            r = subprocess.run(['openssl', 'x509', '-in', cert_file, '-noout',
                                '-subject', '-issuer', '-dates', '-fingerprint', '-serial'],
                               capture_output=True, text=True, timeout=5)
            _parse_openssl(r.stdout, info)
        except Exception:
            pass

    if not info['domain']:
        info['domain'] = domains[0] if domains else config.get('DOMAIN_NAME', '')
    return info
