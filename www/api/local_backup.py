# -*- coding: utf-8 -*-
"""本地备份统一入口：系统配置 / 微信聊天记录 / 全盘备份。

三种备份各自生成本地文件后，若前端勾选「保存到网盘」且存在已启用网盘，
则上传到所有启用的网盘。成功与失败都会发送含文件名、大小、渠道的通知。
本地删除不影响网盘副本。
"""
import os

from . import backup as bk
from . import netdisk

KIND_LABEL = {'config': '系统配置备份', 'chat': '微信聊天记录', 'full': '全盘备份'}


def create(kind, password='', upload=False):
    kind = (kind or '').strip()
    if kind not in KIND_LABEL:
        return {'success': False, 'output': '未知备份类型: %s' % kind}

    filepath = ''
    if kind == 'config':
        # notify=False：通知统一在下面发（含网盘上传结果），避免重复两条消息
        ok, msg = bk.backup_create(password, notify=False)
        if ok:
            filepath = os.path.join(bk.BACKUP_DIR, msg.split(': ', 1)[1].split(' (')[0])
    elif kind == 'chat':
        ok, msg = bk.chat_backup_create()
        if ok:
            filepath = os.path.join(bk.CHAT_BACKUP_DIR, msg.split(': ', 1)[1].split(' (')[0])
    else:
        ok, filepath, msg = bk.full_backup_create(password)

    if not ok:
        netdisk.notify_backup_result(KIND_LABEL[kind], '', error=msg, event_id='backup_failed')
        return {'success': False, 'output': msg}

    result = None
    if upload:
        result = netdisk.upload_to_all(filepath)
    netdisk.notify_backup_result(KIND_LABEL[kind], filepath, result, event_id='backup_done')
    out = msg
    if result:
        out += '\n网盘上传: %d/%d 成功' % (result['ok'], result['count'])
        for r in result['results']:
            out += '\n• %s: %s — %s' % (r['name'], '成功' if r['success'] else '失败', r.get('detail', ''))
    return {'success': True, 'output': out, 'name': os.path.basename(filepath),
            'file': filepath, 'upload': result}
