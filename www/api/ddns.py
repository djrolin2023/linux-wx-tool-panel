# -*- coding: utf-8 -*-
"""
DDNS-GO 域名同步 + 面板内配置读写
"""
import os
import subprocess
import re
from . import config as cfg

DDNS_CONFIG = '/wechat/ddns-go/.ddns_go_config.yaml'


def _read_yaml_raw():
    with open(DDNS_CONFIG, 'r', encoding='utf-8') as f:
        return f.read()


def _write_yaml_raw(text):
    with open(DDNS_CONFIG, 'w', encoding='utf-8') as f:
        f.write(text)
    # 若服务在跑，重启使其加载新配置
    try:
        r = subprocess.run(['systemctl', 'is-active', 'ddns-go'],
                           capture_output=True, text=True, timeout=3)
        if r.stdout.strip() == 'active':
            subprocess.run(['systemctl', 'restart', 'ddns-go'], timeout=10)
    except Exception:
        pass


def load_ddns_config():
    """读取 DDNS-GO 核心配置字段并返回 dict（供面板表单渲染）"""
    enabled = cfg.load_env().get('DDNS_ENABLED', 'false') == 'true'
    if not os.path.exists(DDNS_CONFIG):
        return {'success': False, 'msg': 'DDNS-GO 配置文件不存在',
                'data': {'enabled': enabled}}
    try:
        text = _read_yaml_raw()
    except Exception as e:
        return {'success': False, 'msg': '读取配置失败: ' + str(e)}

    def field(patterns):
        for p in patterns:
            m = re.search(p, text, re.M)
            if m:
                return m.group(1)
        return ''

    # dns 子块内的 name/id/secret（缩进 8 空格，位于 6 空格 dns: 下）
    provider = field([r'^        name:\s*(\S+)\s*$'])
    secret_id = field([r'^        id:\s*(\S+)\s*$'])
    secret = field([r'^        secret:\s*(\S+)\s*$'])

    # IPv4 / IPv6 域名 + 获取 IP 方式（dnsconf 列表内）
    def ip_block(section):
        mb = re.search(r'^\s*' + section + r':\s*\n(.*?)(\n\S|\Z)', text, re.S | re.M)
        if not mb:
            return {}
        blk = mb.group(1)
        res = {}
        res['domains'] = re.findall(r'^\s*-\s*(\S+)\s*$', blk, re.M)
        mg = re.search(r'^\s*gettype:\s*(\S+)\s*$', blk, re.M)
        res['gettype'] = mg.group(1) if mg else 'url'
        mu = re.search(r'^\s*url:\s*(.+?)\s*$', blk, re.M)
        res['url'] = mu.group(1) if mu else ''
        mn = re.search(r'^\s*netinterface:\s*(\S+)\s*$', blk, re.M)
        res['netinterface'] = mn.group(1) if mn else ''
        mc = re.search(r'^\s*cmd:\s*(.*?)\s*$', blk, re.M)
        res['cmd'] = mc.group(1) if mc and mc.group(1) not in ('""', "''") else ''
        return res

    ipv4 = ip_block('ipv4')
    ipv6 = ip_block('ipv6')
    # ddns-go 重启会重复追加域名，读取时去重保序
    def dedupe(lst):
        seen = set()
        out = []
        for x in lst:
            if x not in seen:
                seen.add(x)
                out.append(x)
        return out
    ipv4['domains'] = dedupe(ipv4.get('domains', []))
    ipv6['domains'] = dedupe(ipv6.get('domains', []))

    # webhook（单个 URL 字段）
    webhook = field([r'^  webhookurl:\s*(\S+)\s*$', r'^    webhookurl:\s*(\S+)\s*$'])

    return {
        'success': True,
        'data': {
            'enabled': cfg.load_env().get('DDNS_ENABLED', 'false') == 'true',
            'provider': provider,
            'secret_id': secret_id,
            'secret_key': secret,
            'ipv4_domains': ipv4.get('domains', []),
            'ipv4_gettype': ipv4.get('gettype', 'url'),
            'ipv4_url': ipv4.get('url', ''),
            'ipv4_netinterface': ipv4.get('netinterface', ''),
            'ipv4_cmd': ipv4.get('cmd', ''),
            'ipv6_domains': ipv6.get('domains', []),
            'ipv6_gettype': ipv6.get('gettype', 'url'),
            'ipv6_url': ipv6.get('url', ''),
            'ipv6_netinterface': ipv6.get('netinterface', ''),
            'ipv6_cmd': ipv6.get('cmd', ''),
            'webhooks': [webhook] if webhook else [],
        }
    }


def save_ddns_config(data):
    """将面板表单数据写回 DDNS-GO 配置（字段级替换，保留其余默认配置）"""
    if not os.path.exists(DDNS_CONFIG):
        return {'success': False, 'msg': 'DDNS-GO 配置文件不存在，请先初始化'}
    try:
        text = _read_yaml_raw()
    except Exception as e:
        return {'success': False, 'msg': '读取配置失败: ' + str(e)}

    provider = (data.get('provider') or '').strip()
    secret_id = (data.get('secret_id') or '').strip()
    secret_key = (data.get('secret_key') or '').strip()
    ipv4 = [d.strip() for d in (data.get('ipv4_domains') or []) if d.strip()]
    ipv6 = [d.strip() for d in (data.get('ipv6_domains') or []) if d.strip()]
    webhooks = [w.strip() for w in (data.get('webhooks') or []) if w.strip()]

    ipv4_gettype = (data.get('ipv4_gettype') or 'url').strip()
    ipv4_url = (data.get('ipv4_url') or '').strip()
    ipv4_net = (data.get('ipv4_netinterface') or '').strip()
    ipv4_cmd = (data.get('ipv4_cmd') or '').strip()
    ipv6_gettype = (data.get('ipv6_gettype') or 'url').strip()
    ipv6_url = (data.get('ipv6_url') or '').strip()
    ipv6_net = (data.get('ipv6_netinterface') or '').strip()
    ipv6_cmd = (data.get('ipv6_cmd') or '').strip()

    lines = text.split('\n')
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        indent = re.match(r'^(\s*)', line).group(1)
        # dns 子块的 name/id/secret（8 空格缩进）
        if re.match(r'^( ){8}name:\s', line):
            if provider:
                out.append(f'{indent}name: {provider}'); i += 1; continue
        if re.match(r'^( ){8}id:\s', line):
            if secret_id:
                out.append(f'{indent}id: {secret_id}'); i += 1; continue
        if re.match(r'^( ){8}secret:\s', line):
            if secret_key:
                out.append(f'{indent}secret: {secret_key}'); i += 1; continue
        out.append(line)
        i += 1
    text = '\n'.join(out)

    # 替换 ipv4 / ipv6 块（domains + gettype + url + netinterface + cmd）
    def replace_block(section, domains, gettype, url, net, cmd):
        nonlocal text
        lines = text.split('\n')
        out = []
        i = 0
        n = len(lines)
        replaced = False
        while i < n:
            line = lines[i]
            if re.match(r'^\s*' + re.escape(section) + r':\s*$', line):
                out.append(line)
                i += 1
                # 复制块内其余字段，替换目标字段
                while i < n and not re.match(r'^\s*domains:\s*$', lines[i]):
                    cur = lines[i]
                    if re.match(r'^\s*gettype:\s', cur):
                        out.append(f'        gettype: {gettype}')
                    elif re.match(r'^\s*url:\s', cur):
                        out.append(f'        url: {url}')
                    elif re.match(r'^\s*netinterface:\s', cur):
                        out.append(f'        netinterface: {net}')
                    elif re.match(r'^\s*cmd:\s', cur):
                        out.append(f'        cmd: "{cmd}"')
                    else:
                        out.append(cur)
                    i += 1
                # 现在 lines[i] 是 domains:
                out.append(lines[i])
                i += 1
                # 跳过旧列表项
                while i < n and re.match(r'^\s*-\s', lines[i]):
                    i += 1
                for d in domains:
                    out.append(f'            - {d}')
                replaced = True
                continue
            out.append(line)
            i += 1
        if replaced:
            text = '\n'.join(out)

    replace_block('ipv4', ipv4, ipv4_gettype, ipv4_url, ipv4_net, ipv4_cmd)
    replace_block('ipv6', ipv6, ipv6_gettype, ipv6_url, ipv6_net, ipv6_cmd)

    # 替换 webhookurl（单个字段，位于 4 空格 webhook: 下）
    if webhooks:
        lines = text.split('\n')
        for idx, line in enumerate(lines):
            if re.match(r'^( ){4}webhookurl:\s', line):
                lines[idx] = f'    webhookurl: {webhooks[0]}'
        text = '\n'.join(lines)

    try:
        _write_yaml_raw(text)
    except Exception as e:
        return {'success': False, 'msg': '写入配置失败: ' + str(e)}
    return {'success': True, 'msg': 'DDNS 配置已保存，ddns-go 已重启加载'}


def sync_ddns_domains(domains_str):
    if not os.path.exists(DDNS_CONFIG):
        return
    domains = [d.strip() for d in domains_str.split(',') if d.strip()]
    if not domains:
        return
    with open(DDNS_CONFIG, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    new_lines = []
    in_domains = False
    in_section = None
    for line in lines:
        stripped = line.rstrip()
        if stripped.startswith('      ipv4:'):
            in_section = 'ipv4'
        elif stripped.startswith('      ipv6:'):
            in_section = 'ipv6'
        elif stripped.startswith('      ') and not stripped.startswith('        ') and ':' in stripped:
            in_section = None

        if in_section and stripped == '        domains:':
            in_domains = True
            new_lines.append(line)
            for d in domains:
                new_lines.append(f'            - {d}\n')
            continue

        if in_domains:
            if line.startswith('            - '):
                continue
            else:
                in_domains = False
        new_lines.append(line)

    with open(DDNS_CONFIG, 'w', encoding='utf-8') as f:
        f.writelines(new_lines)

    try:
        r = subprocess.run(['systemctl', 'is-active', 'ddns-go'],
                           capture_output=True, text=True, timeout=3)
        if r.stdout.strip() == 'active':
            subprocess.run(['systemctl', 'restart', 'ddns-go'], timeout=10)
    except Exception:
        pass
