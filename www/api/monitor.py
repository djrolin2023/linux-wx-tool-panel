# -*- coding: utf-8 -*-
"""
服务状态检查 + 系统资源监控 + MemoTrace 状态
"""
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from .config import MONITOR_FILE, ENV_FILE, load_env

# ── 状态缓存（5秒有效期，避免短时间内重复 subprocess 调用）──
_status_cache = {'data': None, 'time': 0}
_SYS_CACHE = {'data': None, 'time': 0}


def _fmt_uptime(secs):
    """把秒数格式化为 3d 4h 12m 8s 形式。"""
    if secs is None or secs < 0:
        return ''
    secs = int(secs)
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if d: parts.append(f'{d}天')
    if h: parts.append(f'{h}时')
    if m: parts.append(f'{m}分')
    if s or not parts: parts.append(f'{s}秒')
    return ''.join(parts)


def _parse_etime(etime):
    """把 ps etime 的 [[dd-]hh:]mm:ss 形式转为中文运行时长。"""
    if not etime:
        return ''
    etime = etime.strip()
    try:
        days = 0
        if '-' in etime:
            days_str, etime = etime.split('-', 1)
            days = int(days_str)
        h, m, s = (int(x) for x in etime.split(':'))
        return _fmt_uptime(days * 86400 + h * 3600 + m * 60 + s)
    except Exception:
        return etime


def svc_extras(svc_name, running):
    """读取 systemd 服务的 PID / 进程名 / 启动时间 / 运行时长。"""
    ext = {'pid': None, 'process': '', 'start_time': '', 'uptime': ''}
    if not running:
        return ext
    try:
        r = subprocess.run(['systemctl', 'show', svc_name, '-p', 'MainPID',
                            '-p', 'ExecMainStartTimestamp'],
                           capture_output=True, text=True, timeout=3)
        pid = None
        ts = ''
        for line in r.stdout.splitlines():
            if line.startswith('MainPID='):
                v = line.split('=', 1)[1].strip()
                pid = v if (v and v != '0') else None
            elif line.startswith('ExecMainStartTimestamp='):
                ts = line.split('=', 1)[1].strip()
        if pid:
            ext['pid'] = int(pid)
            # 启动时间
            if ts:
                m = re.search(r'(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})', ts)
                if m:
                    base = m.group(1) + ' ' + m.group(2)
                    try:
                        dt = datetime.strptime(base, '%Y-%m-%d %H:%M:%S')
                        ext['start_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                        ext['uptime'] = _fmt_uptime((datetime.now() - dt).total_seconds())
                    except Exception:
                        pass
                if not ext['start_time']:
                    ext['start_time'] = ts
            # 进程名（comm）+ 运行时长（etime）
            try:
                rr = subprocess.run(['ps', '-p', str(pid), '-o', 'comm=', '-o', 'etime='],
                                    capture_output=True, text=True, timeout=3)
                cols = rr.stdout.split()
                if cols:
                    ext['process'] = cols[0]
                if len(cols) > 1 and not ext['uptime']:
                    ext['uptime'] = _parse_etime(cols[1].strip())
            except Exception:
                pass
    except Exception:
        pass
    return ext


def get_service_status(force=False):
    now = time.time()
    if not force and _status_cache['data'] is not None and (now - _status_cache['time']) < 5:
        return _status_cache['data']
    services = {
        'rdp': {'name': 'RDP/xrdp', 'svc': 'xrdp'},
        'vnc': {'name': 'VNC 服务', 'svc': 'wechat-vnc'},
        'novnc': {'name': 'noVNC Web', 'svc': 'wechat-novnc'},
        'api': {'name': '配置面板', 'svc': 'wechat-api'},
        'heart': {'name': '心跳监控', 'svc': 'wechat-heart'},
        'caddy': {'name': 'Caddy', 'svc': 'caddy'},
        'ddns': {'name': 'DDNS-GO', 'svc': 'ddns-go'},
        'memotrace': {'name': '留痕分析', 'svc': 'wechat-memotrace'},
    }

    def check_systemctl(svc_name):
        try:
            r = subprocess.run(['systemctl', 'is-active', svc_name],
                               capture_output=True, text=True, timeout=3)
            running = (r.stdout.strip() == 'active')
            detail = svc_name + (' 运行中' if running else r.stdout.strip())
            return running, detail
        except Exception:
            import traceback; traceback.print_exc()
            return False, '无法检测'

    def check_wechat_proc():
        try:
            r = subprocess.run(['pgrep', '-x', 'wechat'], capture_output=True, text=True, timeout=3)
            running = (r.returncode == 0)
            detail = '进程运行中 PID:' + r.stdout.strip().replace('\n', ',') if running else '进程未运行'
            return running, detail
        except Exception:
            import traceback; traceback.print_exc()
            return False, '无法检测'

    def check_vnc_port():
        try:
            vnc_port = load_env().get('VNC_PORT', '5901')
            r = subprocess.run(['ss', '-tln'], capture_output=True, text=True, timeout=3)
            running = f':{vnc_port}' in r.stdout
            detail = f'端口{vnc_port} ' + ('监听中' if running else '未监听')
            return running, detail, vnc_port
        except Exception:
            import traceback; traceback.print_exc()
            return False, '无法检测', '5901'

    def check_memotrace_detail():
        try:
            req = urllib.request.Request('http://127.0.0.1:8091/api/status')
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode())
            return data
        except Exception:
            import traceback; traceback.print_exc()
            return None

    def check_openclaw():
        """检测 OpenClaw 小龙虾状态（只收集非敏感信息）"""
        result = {'running': False, 'installed': False, 'model': '', 'wechat_bound': False}
        import json
        home = os.path.expanduser('~')
        cfg_path = os.path.join(home, '.openclaw', 'openclaw.json')
        try:
            if os.path.exists(cfg_path):
                result['installed'] = True
                with open(cfg_path, 'r', encoding='utf-8') as f:
                    cfg = json.load(f)
                # 默认模型 — 兼容字符串(新版本)与 {primary} 对象(旧版本)
                agents = cfg.get('agents', {})
                agent_defaults = agents.get('defaults', {})
                model_cfg = agent_defaults.get('model', {})
                if isinstance(model_cfg, dict):
                    result['model'] = model_cfg.get('primary', '')
                else:
                    result['model'] = str(model_cfg) if model_cfg else ''
                # 微信绑定
                chans = cfg.get('channels', {})
                result['wechat_bound'] = bool(chans.get('openclaw-weixin'))
        except Exception:
            pass
        # 检查 Gateway 进程
        try:
            r = subprocess.run(['pgrep', '-f', 'openclaw-gateway'], capture_output=True, text=True, timeout=3)
            result['running'] = r.returncode == 0 and bool(r.stdout.strip())
        except Exception:
            pass
        return result

    results = {}
    with ThreadPoolExecutor(max_workers=10) as executor:
        svc_futures = {executor.submit(check_systemctl, v['svc']): k for k, v in services.items()}
        wechat_future = executor.submit(check_wechat_proc)
        vnc_future = executor.submit(check_vnc_port)
        memotrace_detail_future = executor.submit(check_memotrace_detail)
        openclaw_future = executor.submit(check_openclaw)

        for future in as_completed(svc_futures):
            k = svc_futures[future]
            running, detail = future.result()
            extra = svc_extras(services[k]['svc'], running)
            results[k] = {'running': running, 'name': services[k]['name'], 'detail': detail, **extra}

    # RustDesk 自建中继：已移除（2026-08-09 全量清理）

    # 以下微信/VNC/留痕/OpenClaw 详情解析
    try:
        running, detail = wechat_future.result()
        ext = {'pid': None, 'process': 'wechat', 'start_time': '', 'uptime': ''}
        m = re.search(r'PID:(\d+)', detail)
        if m:
            ext['pid'] = int(m.group(1))
            try:
                rr = subprocess.run(['ps', '-p', str(ext['pid']), '-o', 'lstart=', '-o', 'etime='],
                                    capture_output=True, text=True, timeout=3)
                line = rr.stdout.split('\n')[0].strip()
                dt = None
                # 优先尝试 ps lstart 默认格式：Wed Aug 6 12:34:56 2026
                try:
                    dt = datetime.strptime(' '.join(line.split()[:5]), '%a %b %d %H:%M:%S %Y')
                except Exception:
                    m = re.search(r'(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})', line)
                    if m:
                        try:
                            dt = datetime.strptime(m.group(1)+' '+m.group(2), '%Y-%m-%d %H:%M:%S')
                        except Exception:
                            dt = None
                if dt:
                    ext['start_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                    ext['uptime'] = _fmt_uptime((datetime.now() - dt).total_seconds())
            except Exception:
                pass
        results['wechat_proc'] = {'running': running, 'name': '微信进程', 'detail': detail, **ext}
    except Exception:
        import traceback; traceback.print_exc()
        pass

    try:
        running, detail, vnc_port = vnc_future.result()
        results['vnc_port'] = {'running': running, 'name': f'VNC端口({vnc_port})', 'detail': detail,
                               'pid': None, 'process': '', 'start_time': '', 'uptime': ''}
    except Exception:
        import traceback; traceback.print_exc()
        pass

    try:
        mt_detail = memotrace_detail_future.result()
        if mt_detail and results.get('memotrace'):
            results['memotrace']['mt_mode'] = mt_detail.get('mode', 'unknown')
            results['memotrace']['mt_msg_count'] = mt_detail.get('msg_stats', {}).get('total_messages', 0)
            results['memotrace']['mt_contact_count'] = mt_detail.get('msg_stats', {}).get('total_contacts', 0)
            results['memotrace']['mt_group_count'] = mt_detail.get('msg_stats', {}).get('total_groups', 0)
            results['memotrace']['mt_key_count'] = mt_detail.get('key_count', 0)
            results['memotrace']['mt_decrypted'] = mt_detail.get('decrypted_db_available', False)
            results['memotrace']['mt_xwechat'] = mt_detail.get('xwechat', {}).get('is_xwechat', False)
    except Exception:
        import traceback; traceback.print_exc()
        pass

    try:
        oc = openclaw_future.result()
        ext = {'pid': None, 'process': 'openclaw-gateway', 'start_time': '', 'uptime': ''}
        if oc['running']:
            try:
                rr = subprocess.run(['pgrep', '-f', 'openclaw-gateway'], capture_output=True, text=True, timeout=3)
                pids = [p for p in rr.stdout.strip().split('\n') if p]
                if pids:
                    ext['pid'] = int(pids[0])
                    pr = subprocess.run(['ps', '-p', pids[0], '-o', 'lstart=', '-o', 'etime='],
                                        capture_output=True, text=True, timeout=3)
                    line = pr.stdout.strip()
                    dt = None
                    try:
                        dt = datetime.strptime(' '.join(line.split()[:5]), '%a %b %d %H:%M:%S %Y')
                    except Exception:
                        m = re.search(r'(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})', line)
                        if m:
                            try:
                                dt = datetime.strptime(m.group(1)+' '+m.group(2), '%Y-%m-%d %H:%M:%S')
                            except Exception:
                                dt = None
                    if dt:
                        ext['start_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                        ext['uptime'] = _fmt_uptime((datetime.now() - dt).total_seconds())
            except Exception:
                pass
        results['openclaw'] = {
            'running': oc['running'],
            'name': '微信 ClawBot',
            'detail': (oc['model'] or '未配置模型') if oc['installed'] else '未安装',
            'installed': oc['installed'],
            'model': oc['model'],
            'wechat_bound': oc['wechat_bound'],
            **ext,
        }
    except Exception:
        import traceback; traceback.print_exc()
        pass

    # 写入缓存
    _status_cache['data'] = results
    _status_cache['time'] = time.time()
    return results


def build_monitor_payload():
    """组装 /api/monitor 的完整 payload（仪表盘系统资源模块的统一来源）。
    供 /api/monitor 端点与统一快照共用，避免重复组装逻辑。
    CPU 采样(mpstat/两次采样) + 网络采样(time.sleep) 是主要耗时点，
    全部并行执行，使单次 /api/monitor 从 ~3.2s 降到 ~0.6s。"""
    data = get_system_monitor()

    def _history():
        try:
            return get_monitor_history()
        except Exception:
            return []

    def _cpu():
        try:
            cores = get_cpu_detail().get('cores', [])
            return [{'core': c.get('core'), 'usage': c.get('usage', 0)} for c in cores]
        except Exception:
            return []

    def _disk():
        try:
            return get_disk_detail().get('partitions', [])
        except Exception:
            return []

    def _sysinfo():
        try:
            return get_system_info()
        except Exception:
            return {}

    def _net():
        try:
            return get_network_traffic(interval=0.1)
        except Exception:
            return {'bytes_in': 0, 'bytes_out': 0}

    with ThreadPoolExecutor(max_workers=5) as ex:
        f_history = ex.submit(_history)
        f_cpu = ex.submit(_cpu)
        f_disk = ex.submit(_disk)
        f_info = ex.submit(_sysinfo)
        f_net = ex.submit(_net)
        data['history'] = f_history.result()
        data['cpu_cores'] = f_cpu.result()
        data['disk_partitions'] = f_disk.result()
        data['system_info'] = f_info.result()
        data['net_traffic'] = f_net.result()
    return data


def get_memotrace_detail():
    try:
        req = urllib.request.Request('http://127.0.0.1:8091/api/status')
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {'error': str(e), 'running': False}


def get_system_monitor():
    """并行执行 5 个子进程，大幅降低延迟"""
    data = {
        'cpu': 0, 'mem': 0, 'disk': 0, 'cpu_detail': '', 'mem_detail': '', 'disk_detail': '',
        'mem_total': '', 'mem_used': '', 'mem_avail': '',
        'disk_total': '', 'disk_used': '', 'disk_avail': '', 'disk_mount': '/',
        'uptime': '', 'load': '', 'process_count': 0, 'boot_time': 0
    }

    def _read_cpu_stats():
        stats = {}
        try:
            with open('/proc/stat') as f:
                for line in f:
                    if line.startswith('cpu '):
                        parts = [int(x) for x in line.split()[1:]]
                        total = sum(parts)
                        idle = parts[3] if len(parts) > 3 else 0
                        stats['total'] = total
                        stats['idle'] = idle
                        break
        except Exception:
            import traceback; traceback.print_exc()
            pass
        return stats

    def _read_meminfo():
        info = {}
        try:
            with open('/proc/meminfo') as f:
                for line in f:
                    parts = line.split(':')
                    if len(parts) == 2:
                        info[parts[0].strip()] = int(parts[1].strip().split()[0])  # KB
        except Exception:
            import traceback; traceback.print_exc()
            pass
        return info

    def _df_disk():
        return subprocess.run("df -h /", shell=True, capture_output=True, text=True, timeout=5).stdout.strip()

    def _get_uptime():
        r = subprocess.run("uptime", shell=True, capture_output=True, text=True, timeout=3)
        return r.stdout.strip()

    def _ps_count():
        r = subprocess.run("ps aux | wc -l", shell=True, capture_output=True, text=True, timeout=3)
        return int(r.stdout.strip()) - 1

    with ThreadPoolExecutor(max_workers=5) as executor:
        f_disk = executor.submit(_df_disk)
        f_uptime = executor.submit(_get_uptime)
        f_ps = executor.submit(_ps_count)

        # CPU：两次采样 /proc/stat 计算真实瞬时使用率（避免 top 首行平均导致虚高）
        try:
            s1 = _read_cpu_stats()
            time.sleep(2)
            s2 = _read_cpu_stats()
            if s1.get('total') and s2.get('total') and s2['total'] > s1['total']:
                d_total = s2['total'] - s1['total']
                d_idle = s2['idle'] - s1['idle']
                data['cpu'] = round(100 * (1 - d_idle / d_total), 1) if d_total > 0 else 0
        except Exception:
            import traceback; traceback.print_exc()
            pass

        # 内存：/proc/meminfo（MemTotal / MemAvailable，KB）
        try:
            mem = _read_meminfo()
            total = mem.get('MemTotal', 0)
            avail = mem.get('MemAvailable', mem.get('MemFree', 0))
            if total:
                used = total - avail
                data['mem'] = round(used / total * 100, 1)
                data['mem_total'] = f'{round(total/1024)}MB'
                data['mem_used'] = f'{round(used/1024)}MB'
                data['mem_avail'] = f'{round(avail/1024)}MB'
        except Exception:
            import traceback; traceback.print_exc()
            pass

        try:
            disk_out = f_disk.result()
            lines = disk_out.split('\n')
            if len(lines) >= 2:
                parts = lines[1].split()
                if len(parts) >= 5:
                    data['disk_total'] = parts[1]
                    data['disk_used'] = parts[2]
                    data['disk_avail'] = parts[3]
                    data['disk_mount'] = parts[5]
                    dm = re.search(r'(\d+)%', parts[4])
                    if dm:
                        data['disk'] = int(dm.group(1))
            data['disk_detail'] = disk_out
        except Exception:
            import traceback; traceback.print_exc()
            pass

        try:
            uptime_out = f_uptime.result()
            data['uptime'] = uptime_out
            m = re.search(r'load average:\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)', uptime_out)
            if m:
                data['load'] = f'{m.group(1)} {m.group(2)} {m.group(3)}'
        except Exception:
            import traceback; traceback.print_exc()
            pass

        try:
            data['process_count'] = f_ps.result()
        except Exception:
            import traceback; traceback.print_exc()
            pass

        try:
            with open('/proc/stat') as f:
                for line in f:
                    if line.startswith('btime'):
                        data['boot_time'] = int(line.split()[1])
                        break
        except Exception:
            import traceback; traceback.print_exc()
            pass

    return data


def save_monitor_history(data):
    minute = datetime.now().strftime('%H:%M')
    record = {
        'time': minute,
        'cpu': data.get('cpu', 0),
        'mem': data.get('mem', 0),
        'disk': data.get('disk', 0),
        'load': data.get('load', '')
    }
    max_records = 30  # 近 30 分钟（每分钟 1 点）
    history = []
    if os.path.exists(MONITOR_FILE):
        try:
            with open(MONITOR_FILE, 'r') as f:
                history = json.load(f)
        except Exception:
            history = []
    # 同一分钟只更新最后一条，避免高频采样导致分钟标签刷屏、曲线抖动
    if history and history[-1].get('time') == minute:
        history[-1] = record
    else:
        history.append(record)
        if len(history) > max_records:
            history = history[-max_records:]
    try:
        with open(MONITOR_FILE, 'w') as f:
            json.dump(history, f, ensure_ascii=False)
    except Exception:
        pass
    return history


def get_monitor_history():
    if os.path.exists(MONITOR_FILE):
        try:
            with open(MONITOR_FILE, 'r') as f:
                return json.load(f)
        except Exception:
            pass
    return []


def get_cpu_detail():
    """CPU 详情：每核使用率 + top 进程"""
    result = {'cores': [], 'top_processes': [], 'cpu_model': '', 'cpu_info': ''}
    # 获取 CPU 型号
    try:
        r = subprocess.run("cat /proc/cpuinfo | grep 'model name' | head -1", shell=True, capture_output=True, text=True, timeout=3)
        m = re.search(r'[Mm]odel\s+[Nn]ame\s*:\s*(.+)', r.stdout)
        result['cpu_model'] = m.group(1).strip() if m else ''
    except Exception:
        import traceback; traceback.print_exc()
        pass
    # 获取 CPU 信息（核数等）
    try:
        r = subprocess.run("lscpu | head -20", shell=True, capture_output=True, text=True, timeout=3)
        result['cpu_info'] = r.stdout.strip()
    except Exception:
        import traceback; traceback.print_exc()
        pass
    # 每核使用率：优先 /proc/stat 两次采样（0.1s，无需 mpstat 依赖）
    try:
        def _read_cpu_stats():
            stats = {}
            with open('/proc/stat') as f:
                for line in f:
                    if line.startswith('cpu'):
                        parts = line.split()
                        name = parts[0][3:] if parts[0] != 'cpu' else 'total'
                        ticks = [int(x) for x in parts[1:]]
                        total = sum(ticks)
                        idle = ticks[3] if len(ticks) > 3 else 0
                        stats[name] = {'total': total, 'idle': idle}
            return stats
        s1 = _read_cpu_stats()
        time.sleep(0.1)
        s2 = _read_cpu_stats()
        for core in sorted(s1.keys()):
            if core == 'total':
                continue
            if core in s2:
                d_total = s2[core]['total'] - s1[core]['total']
                d_idle = s2[core]['idle'] - s1[core]['idle']
                if d_total > 0:
                    usage = round(100 * (1 - d_idle / d_total), 1)
                else:
                    usage = 0
                result['cores'].append({'core': core, 'usage': usage})
    except Exception:
        import traceback; traceback.print_exc()
        pass
    # 若 /proc/stat 不可用（理论上不会），fallback 到 mpstat -P ALL
    if not result['cores']:
        try:
            r = subprocess.run("mpstat -P ALL 1 1 2>/dev/null | tail -n +5", shell=True, capture_output=True, text=True, timeout=5)
            for line in r.stdout.strip().split('\n'):
                if not line.strip():
                    continue
                parts = line.split()
                if len(parts) >= 4 and parts[1] != 'CPU':
                    core_name = parts[1]
                    try:
                        idle = float(parts[-1])
                        usage = round(100 - idle, 1)
                    except Exception:
                        import traceback; traceback.print_exc()
                        usage = 0
                    result['cores'].append({'core': core_name, 'usage': usage})
        except Exception:
            import traceback; traceback.print_exc()
            pass
    # Top CPU 进程
    result['top_processes'] = _get_top_processes('cpu')
    return result


def get_mem_detail():
    """内存详情：详细内存分布 + top 进程"""
    result = {'total': '', 'used': '', 'free': '', 'shared': '', 'buff_cache': '',
              'available': '', 'swap_total': '', 'swap_used': '', 'swap_free': '',
              'mem_detail': '', 'top_processes': []}
    try:
        r = subprocess.run("free -h", shell=True, capture_output=True, text=True, timeout=3)
        result['mem_detail'] = r.stdout.strip()
        for line in r.stdout.strip().split('\n'):
            parts = line.split()
            if not parts:
                continue
            if parts[0] in ('Mem:', '内存：'):
                result['total'] = parts[1] if len(parts) > 1 else ''
                result['used'] = parts[2] if len(parts) > 2 else ''
                result['free'] = parts[3] if len(parts) > 3 else ''
                result['shared'] = parts[4] if len(parts) > 4 else ''
                result['buff_cache'] = parts[5] if len(parts) > 5 else ''
                result['available'] = parts[6] if len(parts) > 6 else ''
            elif parts[0] in ('Swap:', '交换：'):
                result['swap_total'] = parts[1] if len(parts) > 1 else ''
                result['swap_used'] = parts[2] if len(parts) > 2 else ''
                result['swap_free'] = parts[3] if len(parts) > 3 else ''
    except Exception:
        import traceback; traceback.print_exc()
        pass
    # Top 内存进程
    result['top_processes'] = _get_top_processes('mem')
    return result


def get_disk_detail():
    """磁盘详情：所有分区 + I/O"""
    result = {'partitions': [], 'disk_detail': ''}
    try:
        r = subprocess.run("df -h", shell=True, capture_output=True, text=True, timeout=5)
        result['disk_detail'] = r.stdout.strip()
        lines = r.stdout.strip().split('\n')
        for line in lines[1:]:
            parts = line.split()
            if len(parts) >= 6:
                pct_used = int(parts[4].replace('%', '')) if parts[4].replace('%', '').isdigit() else 0
                result['partitions'].append({
                    'filesystem': parts[0],
                    'size': parts[1],
                    'used': parts[2],
                    'avail': parts[3],
                    'use_pct': pct_used,
                    'mount': parts[5]
                })
    except Exception:
        import traceback; traceback.print_exc()
        pass
    return result


def _proc_name(cmd):
    """从完整命令行中提取进程名（basename）"""
    if not cmd:
        return ''
    first = cmd.split()[0]
    # 去除可能的前导括号，如 [kworker] 保持原样；/usr/bin/python3 -> python3
    name = os.path.basename(first)
    return name


def _get_top_processes(sort_by='cpu', limit=10):
    """获取 Top N 进程列表"""
    result = []
    try:
        if sort_by == 'cpu':
            cmd = "ps aux --sort=-%cpu | head -" + str(limit+1)
        elif sort_by == 'mem':
            cmd = "ps aux --sort=-%mem | head -" + str(limit+1)
        else:
            cmd = "ps aux | head -" + str(limit+1)
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=5)
        lines = r.stdout.strip().split('\n')
        if len(lines) > 1:
            for line in lines[1:limit+1]:
                parts = line.split()
                if len(parts) >= 11:
                    try:
                        full_cmd = ' '.join(parts[10:])
                        result.append({
                            'user': parts[0],
                            'pid': int(parts[1]),
                            'name': _proc_name(full_cmd),
                            'cpu': float(parts[2]),
                            'mem': float(parts[3]),
                            'vsz': parts[4],
                            'rss': parts[5],
                            'tty': parts[6],
                            'stat': parts[7],
                            'start': parts[8],
                            'time': parts[9],
                            'command': full_cmd
                        })
                    except (ValueError, IndexError):
                        pass
    except Exception:
        import traceback; traceback.print_exc()
        pass
    return result


def get_processes(page=1, per_page=50, sort_by='cpu', sort_dir='desc', search=''):
    """获取进程列表，支持分页、排序、搜索"""
    result = {'processes': [], 'total': 0, 'page': page, 'per_page': per_page}
    try:
        r = subprocess.run("ps aux --no-headers", shell=True, capture_output=True, text=True, timeout=5)
        lines = r.stdout.strip().split('\n')
        procs = []
        for line in lines:
            parts = line.split()
            if len(parts) >= 11:
                try:
                    pid = int(parts[1])
                    user = parts[0]
                    cpu = float(parts[2])
                    mem = float(parts[3])
                    vsz = parts[4]
                    rss = parts[5]
                    tty = parts[6]
                    stat = parts[7]
                    start = parts[8]
                    cputime = parts[9]
                    cmd = ' '.join(parts[10:])
                    name = _proc_name(cmd)
                    if search and search.lower() not in name.lower() and search.lower() not in cmd.lower() and search.lower() not in user.lower() and str(pid) != search:
                        continue
                    procs.append({
                        'pid': pid, 'name': name, 'user': user, 'cpu': cpu, 'mem': mem,
                        'vsz': vsz, 'rss': rss, 'tty': tty, 'stat': stat,
                        'start': start, 'time': cputime, 'cmd': cmd
                    })
                except (ValueError, IndexError):
                    pass
        # 排序
        rev = (sort_dir == 'desc')
        if sort_by == 'mem':
            procs.sort(key=lambda x: x['mem'], reverse=rev)
        elif sort_by == 'pid':
            procs.sort(key=lambda x: x['pid'], reverse=rev)
        elif sort_by == 'cmd':
            procs.sort(key=lambda x: x['cmd'].lower(), reverse=rev)
        elif sort_by == 'name':
            procs.sort(key=lambda x: x['name'].lower(), reverse=rev)
        else:
            procs.sort(key=lambda x: x['cpu'], reverse=rev)
        result['total'] = len(procs)
        # 分页
        start_idx = (page - 1) * per_page
        result['processes'] = procs[start_idx:start_idx+per_page]
    except Exception:
        import traceback; traceback.print_exc()
        pass
    return result


def kill_process(pid, signal='9'):
    """Kill 进程（无 shell 注入风险：参数白名单 + 整数校验 + shell=False）"""
    try:
        pid = int(pid)
        if pid <= 0:
            return {'success': False, 'msg': 'PID 无效'}
        sig = '9' if signal not in ('9', '15', '2') else signal
        # shell=False：pid/sig 均经 int 校验与白名单，杜绝命令注入
        r = subprocess.run(['kill', f'-{sig}', str(pid)],
                           shell=False, capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            return {'success': True, 'msg': f'已终止进程 PID={pid}'}
        else:
            return {'success': False, 'msg': f'终止失败: {r.stderr.strip() or "进程可能不存在"}'}
    except (ValueError, TypeError):
        return {'success': False, 'msg': 'PID 必须为整数'}
    except Exception as e:
        return {'success': False, 'msg': f'操作失败: {str(e)}'}


def get_system_info():
    """系统基础信息：主机名 / 操作系统 / 内核 / 架构 / CPU 型号与核数"""
    info = {'hostname': '', 'os': '', 'kernel': '', 'arch': '',
            'cpu_model': '', 'cpu_cores': 0, 'cpu_threads': 0}
    try:
        info['hostname'] = socket.gethostname()
    except Exception:
        pass
    try:
        r = subprocess.run("cat /etc/os-release 2>/dev/null | grep -E '^(PRETTY_NAME|NAME)=' | head -1",
                           shell=True, capture_output=True, text=True, timeout=3)
        m = re.search(r'="?([^"\n]+)', r.stdout)
        if m:
            info['os'] = m.group(1).strip()
    except Exception:
        pass
    try:
        r = subprocess.run("uname -r", shell=True, capture_output=True, text=True, timeout=3)
        info['kernel'] = r.stdout.strip()
        r2 = subprocess.run("uname -m", shell=True, capture_output=True, text=True, timeout=3)
        info['arch'] = r2.stdout.strip()
    except Exception:
        pass
    try:
        r = subprocess.run("lscpu", shell=True, capture_output=True, text=True, timeout=3)
        for line in r.stdout.split('\n'):
            if line.startswith('Model name:'):
                info['cpu_model'] = line.split(':', 1)[1].strip()
            elif line.startswith('CPU(s):'):
                try:
                    info['cpu_threads'] = int(line.split(':', 1)[1].strip())
                except Exception:
                    pass
            elif line.startswith('Core(s) per socket:'):
                try:
                    cores = int(line.split(':', 1)[1].strip())
                    sockets = 1
                    for l2 in r.stdout.split('\n'):
                        if l2.startswith('Socket(s):'):
                            try:
                                sockets = int(l2.split(':', 1)[1].strip())
                            except Exception:
                                pass
                    info['cpu_cores'] = cores * sockets
                except Exception:
                    pass
    except Exception:
        pass
    if not info['cpu_model']:
        try:
            r = subprocess.run("cat /proc/cpuinfo | grep -m1 'model name'", shell=True, capture_output=True, text=True, timeout=3)
            m = re.search(r':\s*(.+)', r.stdout)
            if m:
                info['cpu_model'] = m.group(1).strip()
        except Exception:
            pass
    return info


def get_network_traffic(interval=0.1):
    """实时网络流量（字节/秒）：基于 /proc/net/dev 两次采样。
    返回 {bytes_in, bytes_out, packets_in, packets_out} 的当前速率。
    默认采样间隔 0.1s（原 1.0s 让 /api/monitor 每次多等 1 秒）。"""

    def _read():
        stats = {'rx': 0, 'tx': 0, 'rxp': 0, 'txp': 0}
        try:
            with open('/proc/net/dev') as f:
                for line in f:
                    if ':' not in line:
                        continue
                    name, data = line.split(':', 1)
                    name = name.strip()
                    # 跳过纯环回接口流量，更贴近“外网”感知
                    if name == 'lo' or name.startswith('veth') or name.startswith('docker') or name.startswith('br-'):
                        continue
                    cols = data.split()
                    if len(cols) >= 16:
                        stats['rx'] += int(cols[0])
                        stats['rxp'] += int(cols[1])
                        stats['tx'] += int(cols[8])
                        stats['txp'] += int(cols[9])
        except Exception:
            pass
        return stats

    s1 = _read()
    time.sleep(interval)
    s2 = _read()
    dt = max(interval, 0.001)
    return {
        'bytes_in': max(0, int((s2['rx'] - s1['rx']) / dt)),
        'bytes_out': max(0, int((s2['tx'] - s1['tx']) / dt)),
        'packets_in': max(0, int((s2['rxp'] - s1['rxp']) / dt)),
        'packets_out': max(0, int((s2['txp'] - s1['txp']) / dt)),
    }





# socket 在文件尾部使用，确保已导入
import socket  # noqa: E402


_APP_DISK_CACHE = {'data': None, 'time': 0}


def _human_size(num_bytes):
    """把字节数转成人类可读（用于 app_disk 展示）。"""
    try:
        n = float(num_bytes)
    except Exception:
        return '—'
    if n <= 0:
        return '0B'
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    i = 0
    while n >= 1024 and i < len(units) - 1:
        n /= 1024.0
        i += 1
    if i == 0:
        return f'{int(n)}{units[i]}'
    return f'{n:.1f}{units[i]}'


def get_app_disk_usage():
    """关键应用目录磁盘占用（du 估算，带 120s 缓存避免拖慢轮询）。"""
    global _APP_DISK_CACHE
    now = time.time()
    if _APP_DISK_CACHE['data'] is not None and (now - _APP_DISK_CACHE['time']) < 120:
        return _APP_DISK_CACHE['data']
    apps = [
        ('留痕 MemoTrace', '/wechat/www/memotrace'),
        ('小龙虾 OpenClaw', '/wechat/program/openclaw'),
        ('微信程序', '/wechat/program/wechat'),
        ('数据备份', '/wechat/data'),
        ('下载/缓存', '/wechat/downloads'),
    ]
    result = []
    for name, path in apps:
        size = '—'
        bytes_val = 0
        try:
            if os.path.exists(path):
                r = subprocess.run(f"du -sb '{path}' 2>/dev/null | cut -f1",
                                   shell=True, capture_output=True, text=True, timeout=20)
                bs = r.stdout.strip()
                if bs.isdigit():
                    bytes_val = int(bs)
                    size = _human_size(bytes_val)
        except Exception:
            pass
        result.append({'name': name, 'path': path, 'size': size, 'bytes': bytes_val})
    _APP_DISK_CACHE = {'data': result, 'time': now}
    return result


# ────────────────────────────────────────────────────────────────────────────
# 统一仪表盘数据快照（A 主 JSON + B 辅 SQLite）
# 所有面板页面（仪表盘/留痕/OpenClaw/DDNS/代理/SSL/通知/备份等）的状态读取型
# 数据统一在此聚合，写入 JSON 文件（主）与 SQLite 表（辅），前端只拉一个接口。
# ────────────────────────────────────────────────────────────────────────────
import sqlite3 as _sqlite3

# 面板专属目录（与 sessions.db 平级），避免与微信/留痕业务数据库混淆
import os.path as _osp
DASHBOARD_SNAPSHOT_DIR = _osp.join(_osp.dirname(_osp.dirname(_osp.abspath(__file__))), 'config', 'data')
DASHBOARD_SNAPSHOT_JSON = _osp.join(DASHBOARD_SNAPSHOT_DIR, 'panel_snapshot.json')
DASHBOARD_SNAPSHOT_DB = _osp.join(DASHBOARD_SNAPSHOT_DIR, 'panel_snapshot.db')
# 后台定时聚合间隔（秒）
DASHBOARD_SNAPSHOT_INTERVAL = 60
_dashboard_snapshot_cache = {'data': None, 'time': 0}


def _snapshot_collect_memotrace():
    """留痕总览：聚合 8091 的 status + overview + wx_info。
    wx_info 提供前端 refreshMemotraceWxInfo 所需的 need_key/accounts/active_account_index。"""
    out = {'running': False, 'status': {}, 'overview': {}, 'wx_info': {}}
    try:
        req = urllib.request.Request('http://127.0.0.1:8091/api/status')
        with urllib.request.urlopen(req, timeout=5) as resp:
            out['status'] = json.loads(resp.read().decode())
            out['running'] = out['status'].get('running', True)
    except Exception as e:
        out['status'] = {'error': str(e), 'running': False}
    try:
        req = urllib.request.Request('http://127.0.0.1:8091/api/overview')
        with urllib.request.urlopen(req, timeout=8) as resp:
            out['overview'] = json.loads(resp.read().decode())
    except Exception as e:
        out['overview'] = {'error': str(e)}
    try:
        req = urllib.request.Request('http://127.0.0.1:8091/api/wx_info')
        with urllib.request.urlopen(req, timeout=5) as resp:
            out['wx_info'] = json.loads(resp.read().decode())
    except Exception as e:
        out['wx_info'] = {'error': str(e)}
    return out


def _snapshot_collect_openclaw():
    try:
        from .openclaw_mgr import get_status
        return get_status()
    except Exception as e:
        return {'error': str(e), 'gateway_running': False}


def _snapshot_collect_notify():
    try:
        from . import notification as _nt
        channels = _nt.load_channels()
        queue = []
        try:
            queue = _nt.get_notify_queue(limit=20)
        except Exception:
            pass
        defs = {}
        try:
            defs = _nt.CHANNEL_DEFS
        except Exception:
            defs = {}
        templates = {}
        try:
            templates = _nt.load_templates()
        except Exception:
            templates = {}
        return {'channels': channels, 'defs': defs, 'queue': queue, 'templates': templates}
    except Exception as e:
        return {'error': str(e), 'channels': {}, 'defs': {}, 'queue': [], 'templates': {}}


def _snapshot_collect_backup():
    try:
        from . import backup as _bk
        return {'list': _bk.backup_list(), 'chat_list': _bk.chat_backup_list()}
    except Exception as e:
        return {'error': str(e), 'list': [], 'chat_list': []}


def _snapshot_collect_ssl():
    try:
        from . import ssl as _ssl
        return _ssl.get_ssl_info()
    except Exception as e:
        return {'error': str(e)}


def _snapshot_collect_proxy():
    try:
        from . import proxy as _proxy
        return _proxy.load_proxy_rules()
    except Exception as e:
        return {'error': str(e)}


def _snapshot_collect_ddns():
    try:
        from . import ddns as _ddns
        return _ddns.load_ddns_config()
    except Exception as e:
        return {'error': str(e)}


def _snapshot_collect_network():
    try:
        from . import config as _cfg, utils as _utils, proxy as _proxy
        with ThreadPoolExecutor(max_workers=6) as ex:
            f_ip = ex.submit(_utils.get_local_ip)
            f_pub = ex.submit(_utils.get_public_ip)
            f_ip6 = ex.submit(_utils.get_ipv6)
            f_pub6 = ex.submit(_utils.get_public_ipv6)
            ip = f_ip.result(); pub = f_pub.result()
            ip6 = f_ip6.result(); pub6 = f_pub6.result()
        config = _cfg.load_env()
        proxy_rules = _proxy.load_proxy_rules()
        proto = 'https' if proxy_rules.get('ssl_enabled', False) and config.get('SSL_ENABLED', 'false') == 'true' else 'http'
        main_domain = proxy_rules.get('main_domain', '') or config.get('DOMAIN_NAME', '')
        gateway = ''
        try:
            import subprocess
            gr = subprocess.run(['ip', 'route', 'show', 'default'], capture_output=True, text=True, timeout=3)
            for tok in gr.stdout.split():
                if '.' in tok and tok != 'default' and tok != 'via':
                    gateway = tok; break
        except Exception:
            gateway = ''
        ssl_on = proxy_rules.get('ssl_enabled', False)
        # 端口列表（与 /api/network_info 保持一致）
        servers_info = []
        ports_seen = set()
        for s in proxy_rules.get('servers', []) or []:
            p = s.get('port', '')
            if p and p not in ports_seen:
                ports_seen.add(p)
                servers_info.append({'port': p, 'name': s.get('name', ''),
                                     'domain': s.get('domain', ''), 'enabled': s.get('enabled', False)})
        return {
            'local_ip': ip, 'lan': ip, 'gateway': gateway,
            'public': pub, 'public_ipv6': pub6, 'ipv6': ip6,
            'proto': proto, 'main_domain': main_domain, 'ssl': ssl_on,
            'ports': servers_info,
        }
    except Exception as e:
        return {'error': str(e)}


def _snapshot_collect_config_overview():
    try:
        import os as _os
        from . import notification as _nt, config as _cfg
        channels = _nt.load_channels()
        enabled_channels = []
        for cid, cdata in channels.items():
            if cdata.get('enabled') and cdata.get('config'):
                cfg_data = cdata['config']
                summary = {}
                for fk, fv in cfg_data.items():
                    if fk in ('token', 'pass', 'sendkey', 'api_key', 'secret', 'password', 'app_id', 'client_secret', 'smtp_pass', 'bot_token'):
                        sv = str(fv); summary[fk] = (sv[:4] + '****') if len(sv) > 4 else '****'
                    elif fk in ('smtp_user', 'to_email', 'user', 'phone', 'webhook_url', 'channel_id'):
                        summary[fk] = str(fv)
                cdef = _nt.CHANNEL_DEFS.get(cid, {})
                enabled_channels.append({'id': cid, 'name': cdef.get('name', cid), 'icon': cdef.get('icon', ''), 'fields': summary})
        openclaw_cfg = _os.path.expanduser("~/.openclaw/openclaw.json")
        openclaw_auth = _os.path.expanduser("~/.openclaw/auth-profiles.json")
        image_key = "/wechat/image_aes_key.txt"
        panel_passwd = _cfg.PANEL_PASS_FILE
        return {
            'channels': enabled_channels,
            'has_image_key': _os.path.exists(image_key),
            'has_openclaw_config': _os.path.exists(openclaw_cfg),
            'has_openclaw_auth': _os.path.exists(openclaw_auth),
            'has_panel_password': _os.path.exists(panel_passwd),
            'panel_password_set': bool(_cfg.load_panel_password()),
        }
    except Exception as e:
        return {'error': str(e)}


def _snapshot_collect_diagnostic():
    """诊断工具（工具箱）：输入法状态 + 可做的几项快速自检。"""
    out = {'shurufa': {}, 'checks': {}}
    try:
        import subprocess
        # 输入法状态
        try:
            r = subprocess.run(['bash', '/wechat/shurufa/install.sh', 'status'],
                               capture_output=True, text=True, timeout=8)
            out['shurufa'] = {'output': r.stdout.strip(), 'ok': r.returncode == 0}
        except Exception as e:
            out['shurufa'] = {'output': str(e), 'ok': False}
        # 快速自检（与 tools.js 用到的 action 对应）
        def _run(cmd):
            try:
                rr = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=8)
                return (rr.stdout + rr.stderr).strip()
            except Exception as e:
                return str(e)
        out['checks'] = {
            'disk': _run('df -h /wechat 2>/dev/null | tail -1'),
            'memory': _run('free -h 2>/dev/null | head -2'),
            'wechat_site': _run('curl -s --connect-timeout 3 -o /dev/null -w "%{http_code}" https://linux.weixin.qq.com/ 2>/dev/null') or 'unreachable',
        }
    except Exception as e:
        out['error'] = str(e)
    return out


def _snapshot_collect_overview():
    """总览/账户卡：env 配置 + 服务总览 + 网络。"""
    out = {'env': {}, 'status': {}, 'network': {}}
    try:
        from . import config as _cfg
        out['env'] = _cfg.load_env()
        out['status'] = get_service_status(force=True)
        out['network'] = _snapshot_collect_network()
    except Exception as e:
        out['error'] = str(e)
    return out


def _snapshot_collect_about():
    """关于页：系统/版本信息。"""
    out = {'os': '', 'kernel': '', 'python': '', 'hostname': '', 'uptime': '', 'arch': ''}
    try:
        import platform, subprocess
        out['os'] = platform.platform()
        out['kernel'] = platform.release()
        out['python'] = platform.python_version()
        out['arch'] = platform.machine()
        try:
            out['hostname'] = subprocess.run(['hostname'], capture_output=True, text=True, timeout=3).stdout.strip()
        except Exception:
            pass
        try:
            out['uptime'] = subprocess.run(['uptime', '-p'], capture_output=True, text=True, timeout=3).stdout.strip()
        except Exception:
            pass
    except Exception as e:
        out['error'] = str(e)
    return out


# 各功能模块采集函数映射（module 名 = 表名）
_SNAPSHOT_JOBS = {
    'services': lambda: get_service_status(force=True),
    'system': build_monitor_payload,
    'memotrace': _snapshot_collect_memotrace,
    'openclaw': _snapshot_collect_openclaw,
    'notify': _snapshot_collect_notify,
    'backup': _snapshot_collect_backup,
    'ssl': _snapshot_collect_ssl,
    'proxy': _snapshot_collect_proxy,
    'ddnsgo': _snapshot_collect_ddns,
    'domain': _snapshot_collect_proxy,
    'network': _snapshot_collect_network,
    'config_overview': _snapshot_collect_config_overview,
    'diagnostic': _snapshot_collect_diagnostic,
    'overview': _snapshot_collect_overview,
    'about': _snapshot_collect_about,
}


_snapshot_build_lock = threading.Lock()
_snapshot_bg_state = {'running': False}
_module_cache = {}   # 单模块兜底采集的 60s 缓存 {module: (data, ts)}


def refresh_snapshot_background():
    """触发一次后台单飞快照刷新（已在刷新中则跳过）。"""
    if _snapshot_bg_state['running']:
        return
    _snapshot_bg_state['running'] = True

    def _worker():
        try:
            build_dashboard_snapshot(force=True)
        except Exception:
            pass
        finally:
            _snapshot_bg_state['running'] = False

    threading.Thread(target=_worker, daemon=True, name='snapshot-bg-refresh').start()


def build_dashboard_snapshot(force=False):
    """聚合所有面板状态数据，写入 SQLite（按功能分表，单库）。返回完整快照 dict。
    顶层 key 与各功能表名一致；dashboard 表额外存完整聚合，兼容旧前端 loadSnapshot。
    采集全程持互斥锁：并发请求只会等锁后命中新缓存，杜绝重复采集导致的挂起堆积。"""
    global _dashboard_snapshot_cache
    with _snapshot_build_lock:
        now = time.time()
        # 双重检查：等锁期间缓存可能已被其他线程刷新
        if not force and _dashboard_snapshot_cache['data'] is not None and \
                (now - _dashboard_snapshot_cache['time']) < DASHBOARD_SNAPSHOT_INTERVAL:
            return _dashboard_snapshot_cache['data']

        snapshot = {'updated_at': now}
        with ThreadPoolExecutor(max_workers=len(_SNAPSHOT_JOBS)) as ex:
            fut = {k: ex.submit(fn) for k, fn in _SNAPSHOT_JOBS.items()}
            for k, f in fut.items():
                try:
                    snapshot[k] = f.result(timeout=15)
                except Exception as e:
                    snapshot[k] = {'error': str(e)}
        # app_disk 原属 /api/monitor/app_disk，统一收进 system.apps_disk（前端 renderAppDisk 用 .apps）
        try:
            snapshot['system']['apps_disk'] = get_app_disk_usage()
        except Exception:
            snapshot['system']['apps_disk'] = []
        # proxy 模块前端用 proxy 表名，ddnsgo 模块用 ddnsgo 表名；两者都采集 proxy/ddns 数据
        snapshot['proxy'] = _snapshot_collect_proxy()
        snapshot['ddnsgo'] = _snapshot_collect_ddns()

        _dashboard_snapshot_cache = {'data': snapshot, 'time': now}
        # 确保面板专属目录存在
        try:
            os.makedirs(DASHBOARD_SNAPSHOT_DIR, exist_ok=True)
        except Exception:
            pass
        # 主数据源：按功能写入单库多表（权限收敛，不暴露为 web 可读文件）
        _write_snapshot_to_db(snapshot, now)
        # 辅：写 JSON 文件（可移植/可人工查看的兜底，权限同样收敛）
        try:
            with open(DASHBOARD_SNAPSHOT_JSON, 'w') as f:
                json.dump(snapshot, f, ensure_ascii=False)
            try:
                os.chmod(DASHBOARD_SNAPSHOT_JSON, 0o600)
            except Exception:
                pass
        except Exception:
            pass
        return snapshot


def _write_snapshot_to_db(snapshot, now):
    """主数据源：单库多表，每个功能一张表（表名=module）。
    建库即收 600 权限，仅 root/服务用户可读。"""
    try:
        _conn = _sqlite3.connect(DASHBOARD_SNAPSHOT_DB, timeout=5)
        _cur = _conn.cursor()
        # dashboard 表存完整聚合（兼容旧前端 loadSnapshot 顶层结构）
        modules = dict(snapshot)
        modules['dashboard'] = snapshot
        for name, data in modules.items():
            if name == 'updated_at':
                continue
            _cur.execute(
                'CREATE TABLE IF NOT EXISTS "%s" (key TEXT PRIMARY KEY, data TEXT, updated_at REAL)' % name)
            _cur.execute(
                'REPLACE INTO "%s" (key, data, updated_at) VALUES (?, ?, ?)' % name,
                ('all', json.dumps(data, ensure_ascii=False), now))
        _conn.commit()
        _conn.close()
        try:
            os.chmod(DASHBOARD_SNAPSHOT_DB, 0o600)
        except Exception:
            pass
    except Exception:
        pass


def get_dashboard_snapshot(force=False, module=None):
    """读取统一快照（单接口后端组装）。
    force=True 强制重算；module 指定只返回该表（功能页逐页迁移用）。
    无 module 时返回完整聚合（dashboard 表，含所有功能子键）。
    读取优先级：内存缓存 → 数据库(主，按表) → 现场重算。"""
    global _dashboard_snapshot_cache
    if force:
        snap = build_dashboard_snapshot(force=True)
    else:
        # 1) 内存缓存必须带 TTL：旧逻辑只要缓存存在就一直返回，导致系统资源和留痕数字永不刷新
        now = time.time()
        if (_dashboard_snapshot_cache['data'] is not None and
                now - _dashboard_snapshot_cache['time'] < DASHBOARD_SNAPSHOT_INTERVAL):
            snap = _dashboard_snapshot_cache['data']
        else:
            # 2) 缓存过期：立即返回内存旧快照（后台线程每 60s 自动刷新，数据最多旧一个周期），
            #    其次回退数据库旧快照；严禁在请求线程里同步重算——5 秒轮询下会并发重复采集、
            #    请求挂起堆积，导致浏览器端 Failed to fetch。仅首次完全无数据时才同步采集。
            if _dashboard_snapshot_cache['data'] is not None:
                snap = _dashboard_snapshot_cache['data']
            else:
                snap = _load_snapshot_from_db('dashboard')
            if snap is not None:
                refresh_snapshot_background()
            else:
                snap = build_dashboard_snapshot(force=True)
    if module:
        if isinstance(snap, dict) and module in snap:
            return snap[module]
        # 单表可能在内存缓存里没有独立存，回退按表从库读/重算单模块
        single = _load_snapshot_from_db(module)
        if single is not None:
            return single
        # 最后兜底：同步采集单模块，但加 60s 模块级缓存，
        # 避免缺键时每个请求都现场采集（如公网 IP 探测）而挂起
        now2 = time.time()
        mc = _module_cache.get(module)
        if mc is not None and now2 - mc[1] < 60:
            return mc[0]
        fn = _SNAPSHOT_JOBS.get(module)
        if fn is not None:
            try:
                data = fn()
                _module_cache[module] = (data, now2)
                return data
            except Exception as e:
                return {'error': str(e)}
        return {}
    return snap


def get_cached_snapshot():
    """只取「已有」的快照：内存缓存 → 落库 → 落盘 JSON。

    绝不触发现场重采集（build_dashboard_snapshot 内含 du -sb 等重 I/O 与公网 IP 探测）。
    供通知内容项取实时值使用：发通知不能因为缓存冷就把这些重活跑一遍。
    """
    d = _dashboard_snapshot_cache.get('data')
    if d is not None:
        return d
    d = _load_snapshot_from_db('dashboard')
    if d is None:
        try:
            if os.path.exists(DASHBOARD_SNAPSHOT_JSON):
                with open(DASHBOARD_SNAPSHOT_JSON, 'r', encoding='utf-8') as f:
                    d = json.load(f)
        except Exception:
            d = None
    return d or {}


def _load_snapshot_from_db(table):
    """从单库多表中读取指定表（table='dashboard' 即完整聚合）。"""
    try:
        _conn = _sqlite3.connect(DASHBOARD_SNAPSHOT_DB, timeout=5)
        _cur = _conn.cursor()
        _cur.execute('CREATE TABLE IF NOT EXISTS "%s" (key TEXT PRIMARY KEY, data TEXT, updated_at REAL)' % table)
        _cur.execute('SELECT data FROM "%s" WHERE key=\'all\'' % table)
        row = _cur.fetchone()
        _conn.close()
        if row and row[0]:
            return json.loads(row[0])
    except Exception:
        pass
    return None
