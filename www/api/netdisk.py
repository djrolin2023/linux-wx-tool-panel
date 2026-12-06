# -*- coding: utf-8 -*-
"""备份上传：统一走 rclone（支持阿里云盘/OneDrive/百度网盘/S3/坚果云/WebDAV 等 70+）。

用户在终端用 `rclone config` 按需配置多个 remote，面板读 `rclone listremotes`
展示供用户选择；上传时调用 `rclone copyto <file> <remote>/<name>`。
保留 upload_to_all 框架以便未来扩展"同时传多个 remote"。
"""
import os
import subprocess

from . import config as cfg


def _run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, '命令未安装: %s' % cmd[0]
    except subprocess.TimeoutExpired:
        return False, '命令超时（%d 秒）' % timeout
    return p.returncode == 0, ((p.stdout or '') + (p.stderr or '')).strip()


def rclone_list_remotes():
    """返回已配置的 rclone remote 列表（给面板下拉用）。"""
    ok, out = _run(['rclone', 'listremotes', '--short'])
    if not ok or not out.strip():
        return []
    return [r.rstrip(':') for r in out.splitlines() if r.strip()]


def rclone_check_cls():
    """检查 rclone 是否安装 + 至少配了一个 remote。返回 (ok, detail_msg, remotes)。"""
    try:
        subprocess.run(['rclone', 'version'], capture_output=True, text=True, timeout=10)
    except FileNotFoundError:
        return False, 'rclone 未安装', []
    except subprocess.TimeoutExpired:
        return False, 'rclone 超时', []
    remotes = rclone_list_remotes()
    if not remotes:
        return False, 'rclone 已安装但未配置任何 remote（请在终端运行: rclone config）', []
    return True, f'rclone 就绪，已配置 {len(remotes)} 个 remote', remotes


def enabled():
    """返回已配置好的 rclone remote 列表（upload_to_all 遍历用）。"""
    env = cfg.load_env()
    remote = (env.get('BACKUP_RCLONE_REMOTE') or '').strip().rstrip(':')
    if not remote:
        return []
    ok, _ = rclone_check_cls()
    if not ok:
        return []
    # 校验配置里的 remote 是否真的存在于 rclone
    all_remotes = rclone_list_remotes()
    if remote not in all_remotes:
        return []
    return ['rclone:' + remote]


def diagnose_all():
    """面板诊断：返回 rclone 状态 + 已配置的 remote 列表。"""
    ok, msg, remotes = rclone_check_cls()
    return {
        'rclone': {
            'installed': ok or '未安装' not in msg,
            'configured': bool(remotes),
            'remotes': remotes,
            'detail': msg,
        },
        'panel_remote': (cfg.load_env().get('BACKUP_RCLONE_REMOTE') or '').rstrip(':'),
    }


def upload_one(transport, filepath):
    """通过 rclone 上传。transport 形如 'rclone:aliyun'。"""
    if not transport.startswith('rclone:'):
        return False, '只支持 rclone 通道'
    remote_name = transport[len('rclone:'):]
    remote = remote_name + ':'
    name = os.path.basename(filepath)
    ok, out = _run(['rclone', 'copyto', '--ignore-existing', filepath, remote + '/' + name], timeout=1800)
    detail = (out or '').strip().splitlines()
    return ok, (detail[-1] if detail else ('上传成功' if ok else '上传失败'))[:300]


def upload_to_all(filepath):
    """上传到所有已启用 rclone remote（当前只支持 env 里指定的一个，未来可扩展多选）。"""
    targets = enabled()
    if not targets:
        return {'count': 0, 'results': [], 'ok': 0}
    results = []
    for t in targets:
        ok, detail = upload_one(t, filepath)
        results.append({'transport': t, 'name': 'rclone (%s)' % t.split(':', 1)[1],
                        'success': bool(ok), 'detail': detail})
    return {'count': len(results), 'results': results,
            'ok': sum(1 for r in results if r['success'])}


def upload_local(name):
    """把本地已有备份包上传到已配置的 rclone remote。"""
    import re as _re
    if not name or not _re.match(r'^[A-Za-z0-9_\-.]+$', name):
        return {'success': False, 'output': '文件名不合法'}
    paths = [os.path.join('/wechat/backup', name),
             os.path.join('/wechat/backup/auto', name)]
    filepath = None
    for p in paths:
        if os.path.isfile(p):
            filepath = p
            break
    if not filepath:
        return {'success': False, 'output': '未找到本地备份: %s' % name}
    result = upload_to_all(filepath)
    notify_backup_result('网盘上传', filepath, result, event_id='backup_uploaded')
    if not result['count']:
        return {'success': False, 'output': '未配置 rclone remote，无法上传'}
    out = '上传至云盘: %d/%d 成功\n' % (result['ok'], result['count'])
    for r in result['results']:
        out += '• %s: %s — %s\n' % (r['name'], '成功' if r['success'] else '失败', r.get('detail', ''))
    return {'success': result['ok'] > 0, 'output': out.strip(), 'upload': result}


def notify_backup_result(kind, filepath, upload=None, error=None, event_id=None):
    """备份/上传结果通知（同之前逻辑不变）。"""
    try:
        from . import notification
    except Exception:
        return None
    try:
        fname = os.path.basename(filepath) if filepath else '（未生成文件）'
        size = ''
        if filepath and os.path.exists(filepath):
            n = os.path.getsize(filepath)
            size = ('%.1f MB' % (n / 1024 / 1024)) if n >= 1024 * 1024 else ('%.1f KB' % (n / 1024))
        summary = '未上传'
        details = ''
        if upload:
            summary = '%d/%d 成功' % (upload.get('ok', 0), upload.get('count', 0))
            for r in upload.get('results', []):
                details += '• %s: %s — %s\n' % (
                    r['name'], '成功' if r['success'] else '失败', r.get('detail', ''))
            details = details.strip()
        if not event_id:
            event_id = 'backup_failed' if error else 'backup_done'
        kwargs = {
            'backup_type': kind,
            'backup_file': fname,
            'backup_size': size or '未知',
            'upload_summary': summary,
            'upload_details': details,
            'error': error or '',
        }
        return notification.send_event(event_id, **kwargs)
    except Exception:
        return None
