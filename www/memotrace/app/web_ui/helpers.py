#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 工具函数 & 消息类型配置
"""
import os
import app.web_ui.gv as gv

from app.web_ui.config import MEMOTRACE_DIR
from app.DataBase import msg_db, micro_msg_db
from app.DataBase.hard_link import decodeExtraBuf
from app.person import Contact, ContactDefault


# =========================== 消息类型配置 ===========================

MESSAGE_TYPES_CONFIG = {
    'text':        {'type': 1,   'sub_type': None, 'name': '文本',       'icon': '💬'},
    'image':       {'type': 3,   'sub_type': None, 'name': '图片',       'icon': '🖼️'},
    'voice':       {'type': 34,  'sub_type': None, 'name': '语音',       'icon': '🎤'},
    'video':       {'type': 43,  'sub_type': None, 'name': '视频',       'icon': '🎬'},
    'emoji':       {'type': 47,  'sub_type': None, 'name': '表情包',     'icon': '😊'},
    'location':    {'type': 48,  'sub_type': None, 'name': '位置分享',   'icon': '📍'},
    'file':        {'type': 49,  'sub_type': 6,    'name': '文件',       'icon': '📁'},
    'music':       {'type': 49,  'sub_type': 3,    'name': '音乐与音频', 'icon': '🎵'},
    'share_card':  {'type': 49,  'sub_type': 5,    'name': '分享链接/小程序/视频号', 'icon': '🔗'},
    'name_card':   {'type': 49,  'sub_type': 42,   'name': '名片',       'icon': '👤'},
    'combine_msg': {'type': 49,  'sub_type': 33,   'name': '合并转发',   'icon': '📦'},
    'miniprogram': {'type': 49,  'sub_type': 36,   'name': '小程序',     'icon': '📱'},
    'refer_msg':   {'type': 49,  'sub_type': 57,   'name': '引用消息',   'icon': '💬'},
    'transfer':    {'type': 49,  'sub_type': 2000, 'name': '转账',       'icon': '💰'},
    'call':        {'type': 50,  'sub_type': None, 'name': '音视频通话', 'icon': '📞'},
    'system':      {'type': 10000, 'sub_type': None, 'name': '系统消息/拍一拍', 'icon': '📢'},
}

# 导出器内部 type key 映射
EXPORTER_TYPE_KEYS = {1: 1, 3: 3, 34: 34, 43: 43, 47: 47, 48: 48, 10000: 10000, 50: 50}
for _k in ['file', 'music', 'share_card', 'name_card', 'combine_msg', 'miniprogram', 'transfer']:
    _cfg = MESSAGE_TYPES_CONFIG[_k]
    EXPORTER_TYPE_KEYS[_cfg['type'] * 100 + _cfg['sub_type']] = _cfg['type'] * 100 + _cfg['sub_type']


def build_msg_types(enabled_types):
    """构建导出器需要的 message_types dict"""
    result = {1: False, 3: False, 34: False, 43: False, 47: False, 48: False,
              10000: False, 50: False, 4903: False, 4905: False, 4906: False,
              492000: False, 4942: False, 4933: False, 4936: False}
    for t_key in enabled_types:
        cfg = MESSAGE_TYPES_CONFIG.get(t_key)
        if not cfg:
            continue
        if cfg['sub_type'] is not None:
            map_key = cfg['type'] * 100 + cfg['sub_type']
            result[map_key] = True
        else:
            result[cfg['type']] = True
    return result


# =========================== 联系人对象获取 ===========================

def get_contact_or_default(wxid):
    """获取联系人对象（必要时降级到仅 wxid）
    显示名优先级：数据库备注 > 数据库昵称 > 名称缓存(含群名) > wxid
    """
    from app.DataBase import name_cache

    # 先用数据库查备注/昵称，并回写缓存
    db_remark = ''
    db_nick = ''
    if micro_msg_db.open_flag:
        try:
            info = micro_msg_db.get_contact_by_username(wxid)
            if info:
                db_remark = info[3] if len(info) > 3 else '' or ''
                db_nick = info[4] if len(info) > 4 else '' or ''
                # 回写缓存：备注优先，其次昵称
                _db_name = db_remark or db_nick
                if _db_name and _db_name != wxid:
                    name_cache.set_name(wxid, _db_name)
        except Exception:
            pass

    # 缓存兜底（群名等信息来自 chat_room 解析，已写入缓存）
    cached_name = name_cache.resolve(wxid)

    # 显示名优先级：备注 > 昵称 > 缓存
    display = db_remark or db_nick or (cached_name if cached_name and cached_name != wxid else '')

    if display:
        contact_info = {
            'UserName': wxid, 'Alias': '',
            'Type': 0,
            'Remark': display,
            'NickName': db_nick or display,
            'smallHeadImgUrl': '',
            'label_name': '',
            'detail': {}
        }
        return Contact(contact_info)

    if cached_name:
        return ContactDefault(wxid, name=cached_name)

    return ContactDefault(wxid)


# =========================== 工作区诊断 ===========================

def prepare_workspace_data():
    """为诊断工具提供工作区数据概览，返回 (ok, msg)"""
    lines = []
    lines.append("=== MemoTrace 工作区诊断 ===")
    lines.append("")

    from app.web_ui.config import WECHAT_FILES
    lines.append(f"数据根目录: {WECHAT_FILES}")
    lines.append(f"xwechat_dir: {gv.WX_INFO.get('xwechat_dir', '未找到')}")
    lines.append(f"当前账号: {gv.WX_INFO.get('wxid', '未检测')}")
    lines.append(f"昵称: {gv.WX_INFO.get('nickname', '未知')}")
    lines.append(f"数据库目录: {gv.WX_INFO.get('db_dir', '未找到')}")
    lines.append("")

    for key, label in [('msg', '消息'), ('micro_msg', '联系人'), ('media_msg', '媒体'), ('hard_link', '硬链接')]:
        path = gv.SOURCE_DB_PATHS.get(key, '')
        exists = os.path.exists(path) if path else False
        size = f" ({os.path.getsize(path)/1024/1024:.1f}MB)" if exists else ""
        lines.append(f"  [{label}] {os.path.basename(path) if path else '无'}{size} {'✓' if exists else '✗'}")

    lines.append("")
    lines.append(f"DB连接状态: {gv.db_status}")
    lines.append(f"DB密钥: {'已配置' if gv.DB_KEYS else '未配置'} ({len(gv.DB_KEYS)}个)")
    lines.append(f"加密状态: {'数据库已加密' if gv.DB_KEYS and not gv.db_status.get('msg', False) else '数据库可访问' if gv.db_status.get('msg', False) else '数据库不可访问'}")

    lines.append("")
    lines.append(f"发现账号数: {len(gv.WX_ACCOUNTS)}")
    for i, acc in enumerate(gv.WX_ACCOUNTS):
        active_mark = ' ← 当前' if i == gv.ACTIVE_ACCOUNT_INDEX else ''
        name = acc.get('nickname') or acc.get('display_name') or acc['wxid']
        lines.append(f"  [{i}] {name} (wxid={acc['wxid']}){active_mark}")

    lines.append("")
    lines.append("=== 诊断完成 ===")
    return True, '\n'.join(lines)


# =========================== 资源重新生成 ===========================

def _contact_cache_ok(contact_obj):
    """缓存是否齐全(含 index.html 与主要媒体子目录)且新鲜。

    新鲜度以最近一次解密时间(auto_decrypt_state)为准; 若无法取解密时间,
    只要缓存 manifest 存在即视为可用(解密流程会刷新, 非解密路径不强制新鲜)。"""
    try:
        from app.web_ui import auto_decrypt
        from app.web_ui.persist_cache import cache_dir_for, cache_is_fresh
        cache_dir = cache_dir_for(contact_obj)
        if not os.path.isdir(cache_dir):
            return False
        # 缓存必须至少有聊天 HTML 与 manifest
        if not os.path.exists(os.path.join(cache_dir, 'index.html')):
            return False
        if not os.path.exists(os.path.join(cache_dir, 'manifest.json')):
            return False
        # 新鲜度判定: 有最近解密时间则要求缓存不早于它
        last = auto_decrypt.load_state().get('last_decrypt_time')
        if last and not cache_is_fresh(contact_obj.wxid, last):
            return False
        return True
    except Exception:
        return False


def regenerate_contact_resources(contact_obj, msg_types, keep_html=False,
                                 use_cache_if_fresh=True):
    """重新生成某联系人的聊天导出资源（图片/语音/视频等媒体）。

    每次调用都会实时重新导出，确保网页版拿到的是最新版本。
    keep_html=True 时保留生成的聊天窗口 HTML（供「网页版（含媒体）」iframe 直接展示）；
    keep_html=False 时（如打包下载）按旧逻辑在生成后删除该 HTML，避免被一起打包。

    use_cache_if_fresh=True 时: 若持久化缓存(由 auto_decrypt 解密成功后生成)
    已经齐全且新鲜, 直接复用缓存产物, 跳过现场实时导出, 消除查看/导出卡顿。
    返回导出目录路径。
    """
    from app.util.exporter.exporter_html import HtmlExporter

    export_dir = os.path.join(MEMOTRACE_DIR, 'data', '聊天记录', f"{contact_obj.remark}({contact_obj.wxid})")

    # 已生成的导出目录若比最近一次解密更新，直接复用，避免大群聊全量重建卡住。
    if use_cache_if_fresh:
        html_path = os.path.join(export_dir, 'index.html')
        if os.path.exists(html_path):
            try:
                from datetime import datetime
                from app.web_ui import auto_decrypt
                last = auto_decrypt.load_state().get('last_decrypt_time')
                if not last or os.path.getmtime(html_path) >= datetime.strptime(last, '%Y-%m-%d %H:%M:%S').timestamp():
                    return export_dir
            except Exception:
                pass

    if use_cache_if_fresh and _contact_cache_ok(contact_obj):
        # 缓存新鲜: 把缓存里的 index.html + 媒体同步到导出目录, 跳过 exporter 重算
        try:
            from app.web_ui.persist_cache import cache_dir_for, _sync_export_to_cache
            cache_dir = cache_dir_for(contact_obj)
            os.makedirs(export_dir, exist_ok=True)
            _sync_export_to_cache(cache_dir, export_dir)
            # 显式确保 index.html 在场
            ch = os.path.join(cache_dir, 'index.html')
            dh = os.path.join(export_dir, 'index.html')
            if os.path.exists(ch) and not os.path.exists(dh):
                import shutil
                shutil.copyfile(ch, dh)
            return export_dir
        except Exception:
            pass  # 同步失败则回退现场生成

    exporter = HtmlExporter(contact_obj, type_=2, message_types=msg_types, time_range=None)
    exporter.export()

    html_file = os.path.join(export_dir, 'index.html')
    if not keep_html and os.path.exists(html_file):
        try:
            os.remove(html_file)
        except Exception:
            pass
    return export_dir
