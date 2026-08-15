# -*- coding: utf-8 -*-
"""
网络信息获取 + 命令执行 + HTML格式化
"""
import json
import re
import socket
import subprocess


def _html_escape(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _fetch_external_ip(url, pattern):
    """通过外部服务获取公网 IP，返回匹配到的地址或 '未检测到'。"""
    try:
        r = subprocess.run(['curl', '-s', '--connect-timeout', '3', url],
                           capture_output=True, text=True, timeout=5)
        data = json.loads(r.stdout)
        ip = data.get('ip', '')
        if ip and re.match(pattern, ip, re.IGNORECASE):
            return ip
    except Exception:
        pass
    return '未检测到'


def get_local_ip():
    try:
        result = subprocess.run(['ip', '-4', 'addr', 'show', 'scope', 'global'],
                                capture_output=True, text=True, timeout=5)
        m = re.search(r'inet\s+(\d+\.\d+\.\d+\.\d+)', result.stdout)
        if m:
            return m.group(1)
    except Exception:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return '未检测到'


def get_public_ip():
    """通过 v4.yinghualuo.cn 获取公网IPv4"""
    return _fetch_external_ip('https://v4.yinghualuo.cn/bejson', r'^\d+\.\d+\.\d+\.\d+$')


def get_public_ipv6():
    """通过 v6.yinghualuo.cn 获取公网IPv6"""
    return _fetch_external_ip('https://v6.yinghualuo.cn/bejson', r'^[0-9a-f:]+$')


def get_ipv6():
    """获取本机IPv6地址（网卡）"""
    try:
        r = subprocess.run(['ip', '-6', 'addr', 'show', 'scope', 'global'],
                           capture_output=True, text=True, timeout=5)
        for m in re.finditer(r'inet6\s+([0-9a-f:]+)', r.stdout):
            if not m.group(1).startswith('fe80'):
                return m.group(1)
    except Exception:
        pass
    return '未检测到'


def strip_ansi(s):
    return re.sub(r'\x1b\[[0-9;]*m', '', s)


def run_command(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return strip_ansi(r.stdout) + strip_ansi(r.stderr)
    except Exception as e:
        return str(e)


def _build_table(headers, rows):
    html_escape = lambda s: s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    th = ''.join(f'<th>{h}</th>' for h in headers)
    trs = ''.join('<tr>' + ''.join(f'<td>{html_escape(c)}</td>' for c in r) + '</tr>' for r in rows)
    return f'<table style="width:100%;border-collapse:collapse;font-size:.82rem"><thead><tr style="background:#2a2a4e;color:#0f0">{th}</tr></thead><tbody>{trs}</tbody></table>'


def format_to_table(cmd, raw):
    html_escape = _html_escape

    try:
        if cmd == 'port_check':
            headers = ['协议', '本地地址', '外部地址', '状态', '进程']
            rows = []
            for line in raw.strip().split('\n'):
                if not line.strip():
                    continue
                parts = line.split()
                if len(parts) >= 4:
                    proto = parts[0]
                    local = parts[3]
                    foreign = parts[4] if len(parts) > 4 else '-'
                    state = parts[5] if len(parts) > 5 else '-'
                    pid_info = ' '.join(parts[6:]) if len(parts) > 6 else '-'
                    rows.append([proto, local, foreign, state, pid_info])
            return _build_table(headers, rows) if rows else '<p style="color:#ff0">未检测到相关端口</p>'

        elif cmd == 'process_check':
            headers = ['用户', 'PID', 'CPU%', '内存%', '命令']
            rows = []
            for line in raw.strip().split('\n'):
                if not line.strip():
                    continue
                parts = line.split(None, 10)
                if len(parts) >= 11:
                    rows.append([parts[0], parts[1], parts[2], parts[3], parts[10]])
            return _build_table(headers, rows) if rows else '<p style="color:#ff0">未检测到相关进程</p>'

        elif cmd == 'disk_check':
            lines = raw.strip().split('\n')
            df_rows = []
            du_lines = []
            in_df = False
            for line in lines:
                if line.startswith('文件系统') or line.startswith('Filesystem'):
                    in_df = True
                    continue
                if in_df and line.startswith('/'):
                    parts = line.split()
                    if len(parts) >= 6:
                        df_rows.append([parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]])
                if not line.startswith('/') and line.strip() and not in_df:
                    in_df = False
                if not in_df and ('/wechat' in line or '/root' in line or 'M' in line or 'G' in line):
                    du_lines.append(line)
            result = ''
            if df_rows:
                result += '<h5 style="color:#0f0;margin:0 0 6px">磁盘使用情况</h5>'
                result += _build_table(['文件系统', '总容量', '已用', '可用', '使用率', '挂载点'], df_rows)
            if du_lines:
                result += '<h5 style="color:#0f0;margin:8px 0 6px">目录占用</h5><pre style="margin:0;color:#0f0">' + '\n'.join(du_lines) + '</pre>'
            return result or f'<pre style="margin:0;color:#0f0">{html_escape(raw)}</pre>'

        elif cmd == 'memory_check':
            result = ''
            for line in raw.strip().split('\n'):
                if 'Mem:' in line:
                    parts = line.split()
                    result += f'<p style="margin:2px 0"><span style="color:#aaa">内存:</span> 总计 <b>{parts[1]}</b> | 已用 <b style="color:#ff0">{parts[2]}</b> | 可用 <b style="color:#0f0">{parts[4]}</b></p>'
                elif 'Swap:' in line:
                    parts = line.split()
                    result += f'<p style="margin:2px 0"><span style="color:#aaa">交换:</span> 总计 <b>{parts[1]}</b> | 已用 <b>{parts[2]}</b> | 可用 <b>{parts[3]}</b></p>'
                elif line.startswith('top -'):
                    result += f'<p style="margin:2px 0;color:#888;font-size:.7rem">{html_escape(line)}</p>'
                elif line.startswith('Tasks:') or line.startswith('%Cpu') or line.startswith('MiB'):
                    result += f'<p style="margin:2px 0;color:#aaa;font-size:.75rem">{html_escape(line)}</p>'
            return result if result else f'<pre style="margin:0;color:#0f0">{html_escape(raw)}</pre>'

        elif cmd == 'network_check':
            result = ''
            current_iface = ''
            for line in raw.strip().split('\n'):
                if ': ' in line and 'inet' not in line and 'link' not in line:
                    current_iface = line.split(':')[0].strip()
                if 'inet ' in line:
                    parts = line.strip().split()
                    ip = parts[1]
                    result += f'<p style="margin:2px 0"><span style="color:#0f0">网络接口:</span> <b>{current_iface}</b> - IP: <b>{html_escape(ip)}</b></p>'
                if '微信官网可达' in line or '微信官网不可达' in line:
                    color = '#0f0' if '可达' in line else '#f44'
                    result += f'<p style="margin:2px 0"><span style="color:#0f0">连通性:</span> <b style="color:{color}">{html_escape(line)}</b></p>'
            return result if result else f'<pre style="margin:0;color:#0f0">{html_escape(raw)}</pre>'

        elif cmd == 'systemctl_status':
            result = ''
            lines = raw.strip().split('\n')
            i = 0
            while i < len(lines):
                line = lines[i].strip()
                if line.startswith('\u25cf') or line.startswith('●'):
                    name = line.split(' - ')[0] if ' - ' in line else line
                    result += f'<p style="margin:4px 0 0;color:#0f0"><b>{html_escape(name)}</b></p>'
                elif 'Active:' in line:
                    active = line.split('Active:')[1].strip() if 'Active:' in line else line
                    result += f'<p style="margin:0 0 0 12px;color:#aaa">{html_escape(active)}</p>'
                elif 'Loaded:' in line and not result.endswith('</p>\n'):
                    loaded = line.split('Loaded:')[1].strip() if 'Loaded:' in line else line
                    result += f'<p style="margin:0 0 8px 12px;color:#888">{html_escape(loaded)}</p>'
                i += 1
            return result if result else f'<pre style="margin:0;color:#0f0">{html_escape(raw)}</pre>'

        if '%' in raw or ': ' in raw or '\n' in raw:
            return f'<pre style="margin:0;color:#0f0;white-space:pre-wrap;word-break:break-all">{html_escape(raw)}</pre>'

        return f'<p style="color:#0f0;margin:0">{html_escape(raw)}</p>'

    except Exception:
        return f'<pre style="margin:0;color:#0f0">{html_escape(raw)}</pre>'
