# -*- coding: utf-8 -*-
"""通知内容项目录（标签库）

把全系统「能取到的数据」整理成可勾选的通知内容项，通知正文由勾选结果拼装，
不再依赖手写模板正文：

- TAG_GROUPS：一个分组 = 通知页上的一张卡片（一个大类），如「系统资源」
- TAG_ITEMS：分组下的条目 = 卡片里的一个复选框（一个可发送的内容项）
- EVENT_CATALOG：可触发的通知事件（左侧事件树）

取值优先级：事件上下文（send_event 传入的 kwargs）> 面板快照实时读数。
实时读数走 monitor.get_dashboard_snapshot()（内存/DB 缓存，最多旧 60 秒），
不在通知发送路径上做 du/公网 IP 探测等重操作。
"""
import json
import os
import socket
import time
from datetime import datetime

from .config import NOTIFY_TAGS_FILE, load_env

# ─────────────────────────────────────────────────────────────
# 一、内容目录（大类 → 子组 → 条目 三层树）
# ─────────────────────────────────────────────────────────────
# 大类：按面板功能域划分，如「服务配置」「备份管理」
# 子组：大类下的具体功能模块，如「基础配置」「远程桌面」「创建备份」
# 条目：卡片里的一个复选框 = 一个可发送的内容项
#
# 注：原先的「通用信息」大类已移除 —— 标题/机器名/级别/事项/时间这 5 项
#     改为通知正文里固定的头部（见 build_message），不再作为可勾选内容项。
TAG_GROUPS = [
    {
        'id': 'service', 'name': '服务配置', 'icon': '⚙️',
        'desc': '面板基础配置与各功能模块的运行信息',
        'subgroups': [
            {'id': 'basic', 'name': '基础配置', 'icon': '🔧',
             'desc': '面板密码、端口、网关等基础设置',
             'items': [
                 {'id': 'panel_password', 'label': '面板密码状态', 'icon': '🔑',
                  'desc': '面板登录密码是否已自定义', 'sample': '已自定义'},
                 {'id': 'pwd_type', 'label': '密码类型', 'icon': '🖥️',
                  'desc': '本次变更的是 VNC 还是 RDP 密码',
                  'events': ['password_change', 'rdp_vnc_password_change'], 'sample': 'VNC 直连'},
                 {'id': 'ports', 'label': '端口映射', 'icon': '🔌',
                  'desc': '对外暴露的端口与对应服务', 'sample': '80→面板, 8060→noVNC'},
                 {'id': 'gateway', 'label': '默认网关', 'icon': '🚪',
                  'desc': '局域网默认网关', 'sample': '192.168.1.1'},
                 {'id': 'lan_ip', 'label': '内网 IP', 'icon': '🏠',
                  'desc': '本机局域网地址', 'sample': '192.168.1.10'},
             ]},
            {'id': 'rdp', 'name': '远程桌面', 'icon': '🖥️',
             'desc': '远程桌面里能看到的信息',
             'items': [
                 {'id': 'wechat_status', 'label': '微信运行状态', 'icon': '📴',
                  'desc': '微信进程是否在运行', 'sample': '运行中'},
                 {'id': 'wechat_pid', 'label': '微信进程 PID', 'icon': '🔢',
                  'desc': '微信主进程号', 'sample': '1234'},
                 {'id': 'wechat_version', 'label': '微信版本', 'icon': '🏷️',
                  'desc': '已安装的微信版本号', 'sample': '4.0.6.17'},
             ]},
            {'id': 'domain', 'name': '域名反代', 'icon': '🔗',
             'desc': '主域名、出口 IP 与反代规则',
             'items': [
                 {'id': 'main_domain', 'label': '主域名', 'icon': '🔗',
                  'desc': '面板配置的主域名', 'sample': 'wx.wl.gd.cn'},
                 {'id': 'public_ip', 'label': '外网 IP', 'icon': '🌍',
                  'desc': '本机公网 IPv4', 'sample': '1.2.3.4'},
                 {'id': 'ipv6', 'label': 'IPv6 地址', 'icon': '6️⃣',
                  'desc': '本机公网 IPv6', 'sample': '240e:xxxx::1'},
                 {'id': 'proxy_rules', 'label': '反代规则数', 'icon': '🔀',
                  'desc': '当前生效的反向代理规则条数', 'sample': '10'},
             ]},
            {'id': 'ssl', 'name': 'SSL 证书', 'icon': '🔒',
             'desc': '当前生效证书的信息',
             'items': [
                 {'id': 'ssl_domain', 'label': '证书域名', 'icon': '🔐',
                  'desc': '当前生效证书绑定的域名', 'sample': 'wx.wl.gd.cn'},
                 {'id': 'ssl_issuer', 'label': '证书签发者', 'icon': '📜',
                  'desc': '证书签发机构', 'sample': "Let's Encrypt"},
                 {'id': 'ssl_expire_date', 'label': '证书到期日', 'icon': '📅',
                  'desc': '证书过期日期', 'sample': '2026-12-25'},
                 {'id': 'ssl_days_left', 'label': '证书剩余天数', 'icon': '⏳', 'unit': '天',
                  'desc': '距离证书过期还有多少天', 'sample': '20'},
                 {'id': 'ssl_warn_level', 'label': '到期提醒档位', 'icon': '🚨', 'unit': '天',
                  'desc': '本次触发的到期提醒档位（7/3/1 天）', 'sample': '7'},
             ]},
            {'id': 'ddns', 'name': 'DDNS', 'icon': '📡',
             'desc': 'DDNS-GO 解析状态',
             'items': [
                 {'id': 'ddns_status', 'label': 'DDNS 状态', 'icon': '📡',
                  'desc': 'DDNS-GO 服务运行状态', 'sample': '运行中'},
                 {'id': 'ddns_domains', 'label': 'DDNS 域名', 'icon': '🏷️',
                  'desc': '交给 DDNS 解析的域名清单', 'sample': 'wx.wl.gd.cn'},
             ]},
            {'id': 'notify', 'name': '通知', 'icon': '🔔',
             'desc': '通知渠道自身的状态',
             'items': [
                 {'id': 'channel_count', 'label': '通知渠道数', 'icon': '📡',
                  'desc': '当前已启用的通知渠道数量', 'sample': '3'},
             ]},
        ],
    },
    {
        'id': 'resource', 'name': '系统资源', 'icon': '📈',
        'desc': 'CPU / 内存 / 磁盘 / 负载等实时读数',
        'subgroups': [
            {'id': 'cpu', 'name': 'CPU', 'icon': '🔥',
             'desc': '处理器占用率',
             'items': [
                 {'id': 'cpu_percent', 'label': 'CPU 使用率', 'icon': '🔥', 'unit': '%',
                  'desc': '当前 CPU 使用率', 'sample': '12.7'},
             ]},
            {'id': 'mem', 'name': '内存', 'icon': '💧',
             'desc': '内存占用情况',
             'items': [
                 {'id': 'memory_percent', 'label': '内存使用率', 'icon': '💧', 'unit': '%',
                  'desc': '当前内存使用率', 'sample': '43.1'},
                 {'id': 'memory_total', 'label': '内存总量', 'icon': '🧠',
                  'desc': '物理内存总量', 'sample': '3050MB'},
                 {'id': 'memory_used', 'label': '内存已用', 'icon': '🧠',
                  'desc': '已使用内存', 'sample': '1800MB'},
             ]},
            {'id': 'disk', 'name': '磁盘', 'icon': '💾',
             'desc': '根分区容量占用',
             'items': [
                 {'id': 'disk_percent', 'label': '磁盘使用率', 'icon': '💾', 'unit': '%',
                  'desc': '根分区使用率', 'sample': '63'},
                 {'id': 'disk_total', 'label': '磁盘总量', 'icon': '💾',
                  'desc': '根分区总容量', 'sample': '40G'},
                 {'id': 'disk_used', 'label': '磁盘已用', 'icon': '💾',
                  'desc': '根分区已用容量', 'sample': '25G'},
                 {'id': 'disk_available', 'label': '磁盘剩余', 'icon': '💾',
                  'desc': '根分区可用容量', 'sample': '15G'},
                 {'id': 'disk_free_level', 'label': '剩余告警档位', 'icon': '🚨', 'unit': '%',
                  'desc': '本次触发的剩余空间告警档位', 'sample': '15'},
             ]},
            {'id': 'misc', 'name': '负载与进程', 'icon': '⚖️',
             'desc': '负载、运行时长与进程数',
             'items': [
                 {'id': 'load', 'label': '系统负载', 'icon': '⚖️',
                  'desc': '1/5/15 分钟平均负载', 'sample': '0.52 0.48 0.41'},
                 {'id': 'uptime', 'label': '运行时长', 'icon': '⏱️',
                  'desc': '本机已运行时长', 'sample': '3 天 2 小时'},
                 {'id': 'process_count', 'label': '进程数', 'icon': '🧩',
                  'desc': '当前进程总数', 'sample': '187'},
             ]},
        ],
    },
    {
        'id': 'backup', 'name': '备份管理', 'icon': '📦',
        'desc': '备份文件与网盘上传情况',
        'subgroups': [
            {'id': 'create', 'name': '创建备份', 'icon': '🗂️',
             'desc': '本次备份的类型与产物',
             'items': [
                 {'id': 'backup_type', 'label': '备份类型', 'icon': '🗂️',
                  'events': ['backup_done', 'backup_uploaded', 'backup_failed'],
                  'desc': '本次备份的类型', 'sample': '系统配置备份'},
                 {'id': 'backup_file', 'label': '备份文件名', 'icon': '📄',
                  'events': ['backup_done', 'backup_uploaded', 'backup_failed'],
                  'desc': '生成的备份文件名字', 'sample': 'wechat_backup_20261205_150405.bin'},
                 {'id': 'backup_size', 'label': '备份大小', 'icon': '📏',
                  'events': ['backup_done', 'backup_uploaded', 'backup_failed'],
                  'desc': '备份文件体积', 'sample': '12.3 KB'},
                 {'id': 'backup_error', 'label': '备份错误', 'icon': '❗',
                  'events': ['backup_failed'],
                  'desc': '失败原因原文', 'sample': '磁盘空间不足'},
             ]},
            {'id': 'auto', 'name': '自动备份', 'icon': '🕘',
             'desc': '定时备份的留存情况',
             'items': [
                 {'id': 'backup_count', 'label': '本机备份数量', 'icon': '🗃️',
                  'desc': '本机留存的备份文件个数', 'sample': '12'},
                 {'id': 'backup_last', 'label': '最近备份时间', 'icon': '🕘',
                  'desc': '最近一次备份发生的时间', 'sample': '2026-12-05 03:30:00'},
             ]},
            {'id': 'netdisk', 'name': '网盘上传', 'icon': '☁️',
             'desc': '各网盘的上传结果',
             'items': [
                 {'id': 'upload_summary', 'label': '网盘上传结果', 'icon': '☁️',
                  'events': ['backup_done', 'backup_uploaded', 'backup_failed'],
                  'desc': '各网盘上传成功数，如 2/3 成功', 'sample': '2/3 成功'},
                 {'id': 'upload_details', 'label': '网盘渠道明细', 'icon': '🧾',
                  'events': ['backup_done', 'backup_uploaded', 'backup_failed'],
                  'desc': '每个网盘逐条的成功/失败详情', 'sample': '• 阿里云盘: 成功'},
                 {'id': 'netdisk_list', 'label': '已启用网盘', 'icon': '📡',
                  'desc': '当前启用并已配置好的网盘清单', 'sample': '阿里云盘'},
             ]},
        ],
    },
    {
        'id': 'memotrace', 'name': '留痕 MemoTrace', 'icon': '🔍',
        'desc': '留痕服务与解密统计',
        'subgroups': [
            {'id': 'status', 'name': '服务状态', 'icon': '🟢',
             'desc': '留痕服务运行情况',
             'items': [
                 {'id': 'memotrace_status', 'label': '留痕服务状态', 'icon': '🟢',
                  'desc': '留痕服务是否运行', 'sample': '运行中'},
                 {'id': 'memotrace_msg_count', 'label': '消息总数', 'icon': '💬',
                  'desc': '已入库的聊天消息条数', 'sample': '12800'},
                 {'id': 'memotrace_contact_count', 'label': '联系人数', 'icon': '👥',
                  'desc': '已入库的联系人个数', 'sample': '86'},
                 {'id': 'memotrace_decrypted', 'label': '解密状态', 'icon': '🔓',
                  'desc': '解密库是否可用', 'sample': '可用'},
             ]},
            {'id': 'export', 'name': '解密记录', 'icon': '📤',
             'desc': '每次解密导出的内容',
             'items': [
                 {'id': 'contact_name', 'label': '解密对象', 'icon': '👤',
                  'events': ['memotrace_decrypted'],
                  'desc': '本次解密针对的会话对象', 'sample': '文件传输助手'},
                 {'id': 'msg_count', 'label': '解密消息数', 'icon': '🔢',
                  'events': ['memotrace_decrypted'],
                  'desc': '本次解密处理的消息条数', 'sample': '1280'},
                 {'id': 'media_count', 'label': '解密媒体数', 'icon': '🖼️',
                  'events': ['memotrace_decrypted'],
                  'desc': '本次解密导出的媒体文件个数', 'sample': '42'},
             ]},
        ],
    },
    {
        'id': 'openclaw', 'name': 'OpenClaw AI', 'icon': '🦞',
        'desc': '小龙虾网关与模型状态',
        'subgroups': [
            {'id': 'gateway', 'name': '网关', 'icon': '🟢',
             'desc': '网关运行与绑定状态',
             'items': [
                 {'id': 'openclaw_status', 'label': '网关状态', 'icon': '🟢',
                  'desc': 'OpenClaw 网关是否运行', 'sample': '运行中'},
                 {'id': 'openclaw_bound', 'label': '微信绑定', 'icon': '🔗',
                  'desc': '是否已绑定微信通道', 'sample': '已绑定'},
                 {'id': 'openclaw_port', 'label': '网关端口', 'icon': '🔌',
                  'desc': 'OpenClaw 网关监听端口', 'sample': '18789'},
             ]},
            {'id': 'model', 'name': '模型', 'icon': '🤖',
             'desc': '当前与历史模型',
             'items': [
                 {'id': 'openclaw_model', 'label': '当前模型', 'icon': '🤖',
                  'desc': '默认使用的模型标识', 'sample': 'deepseek/deepseek-chat'},
                 {'id': 'old_model', 'label': '原模型', 'icon': '⬅️',
                  'events': ['openclaw_model_changed'],
                  'desc': '更换前的模型标识', 'sample': '旧模型'},
                 {'id': 'new_model', 'label': '新模型', 'icon': '➡️',
                  'events': ['openclaw_model_changed'],
                  'desc': '更换后的模型标识', 'sample': '新模型'},
             ]},
        ],
    },
    {
        'id': 'change', 'name': '配置变更', 'icon': '✏️',
        'desc': '改了哪些设置（配置保存类通知用）',
        'subgroups': [
            {'id': 'detail', 'name': '变更明细', 'icon': '📋',
             'desc': '逐项列出本次改动',
             'items': [
                 {'id': 'change_panel_password', 'label': '面板密码', 'icon': '🔑',
                  'events': ['config_saved'],
                  'desc': '面板登录密码是否被修改', 'sample': '已修改'},
                 {'id': 'change_vnc_password', 'label': 'VNC 密码', 'icon': '🖥️',
                  'events': ['config_saved'],
                  'desc': 'VNC 直连密码是否被修改', 'sample': '已修改'},
                 {'id': 'change_rdp_password', 'label': 'RDP 密码', 'icon': '🔐',
                  'events': ['config_saved'],
                  'desc': 'RDP 登录密码是否被修改', 'sample': '已修改'},
                 {'id': 'change_rdp_user', 'label': 'RDP 用户', 'icon': '👤',
                  'events': ['config_saved'],
                  'desc': 'RDP 登录用户名是否被修改', 'sample': '已修改'},
                 {'id': 'change_domain', 'label': '域名与反代', 'icon': '🌐',
                  'events': ['config_saved'],
                  'desc': '域名 / 反向代理规则是否被修改', 'sample': '反代规则已更新'},
                 {'id': 'change_env', 'label': '基础设置', 'icon': '⚙️',
                  'events': ['config_saved'],
                  'desc': '端口、开关、阈值等基础配置的改动明细', 'sample': 'VNC_PORT: 5901→5902'},
                 {'id': 'change_notify', 'label': '通知配置', 'icon': '🔔',
                  'events': ['config_saved'],
                  'desc': '通知渠道 / 内容项选择是否被修改', 'sample': '通知配置已更新'},
                 {'id': 'change_netdisk', 'label': '网盘配置', 'icon': '☁️',
                  'events': ['config_saved'],
                  'desc': '网盘路径、账号或启用状态是否被修改', 'sample': '网盘配置已更新'},
             ]},
        ],
    },
]

# 兼容旧结构：把三层目录拍平成「大类 → 条目」列表，并生成 id → 条目 索引
for _g in TAG_GROUPS:
    _flat = []
    for _sg in _g['subgroups']:
        for _it in _sg['items']:
            _it.setdefault('subgroup', _sg['id'])
            _it.setdefault('subgroup_name', _sg['name'])
            _flat.append(_it)
    _g['items'] = _flat

# 子组级「适用事件」默认值：内容项全局共用一份勾选，但每个通知只带自己领域的内容。
# 未列出的子组视为通用信息，所有事件都可带。
# 注意：config_saved（配置已保存）是「变更回执」，只应带 change/detail 的变更明细，
# 不应把服务运行状态（网关/IP/微信状态/PID 等）也带出来 —— 那些属于对应服务事件。
SUBGROUP_EVENTS = {
    'service/basic': ['password_change', 'rdp_vnc_password_change'],
    'service/rdp': ['wechat_offline', 'wechat_online', 'wechat_restart'],
    'service/domain': [],
    'service/ssl': ['ssl_expiring'],
    'service/ddns': ['ddns_offline', 'ddns_online'],
    'service/notify': [],
    'resource/cpu': ['cpu_high'],
    'resource/mem': ['memory_high'],
    'resource/disk': ['disk_high'],
    'resource/misc': ['cpu_high', 'memory_high', 'disk_high'],
    'backup/create': ['backup_done', 'backup_uploaded', 'backup_failed'],
    'backup/auto': ['backup_done', 'backup_uploaded'],
    'backup/netdisk': ['backup_done', 'backup_uploaded', 'backup_failed'],
    'memotrace/status': ['memotrace_offline', 'memotrace_online'],
    'memotrace/export': ['memotrace_decrypted'],
    'openclaw/gateway': ['openclaw_offline', 'openclaw_online'],
    'openclaw/model': ['openclaw_model_changed'],
    'change/detail': ['config_saved'],
}
for _g in TAG_GROUPS:
    for _sg in _g['subgroups']:
        _key = '%s/%s' % (_g['id'], _sg['id'])
        if _key not in SUBGROUP_EVENTS:
            continue
        _evs = SUBGROUP_EVENTS[_key]
        for _it in _sg['items']:
            if _it.get('events') is None:
                _it['events'] = list(_evs)


# ─────────────────────────────────────────────────────────────
# 二、事件目录（左侧事件树）
# ─────────────────────────────────────────────────────────────
EVENT_GROUPS = [
    {'id': 'services', 'name': '服务监控'},
    {'id': 'resource', 'name': '系统资源'},
    {'id': 'security', 'name': '安全与网络'},
    {'id': 'change', 'name': '配置变更'},
    {'id': 'backup', 'name': '备份与网盘'},
    {'id': 'ai', 'name': 'OpenClaw AI'},
    {'id': 'memotrace', 'name': '留痕 MemoTrace'},
]

EVENT_CATALOG = [
    {'id': 'wechat_offline', 'name': '微信掉线', 'group': 'services',
     'icon': '📴', 'severity': 'critical', 'desc': '心跳判定微信进程已不在'},
    {'id': 'wechat_online', 'name': '微信恢复', 'group': 'services',
     'icon': '📲', 'severity': 'info', 'desc': '微信进程重新起来'},
    {'id': 'wechat_restart', 'name': '微信重启', 'group': 'services',
     'icon': '🔄', 'severity': 'info', 'desc': '心跳自动重启微信'},
    {'id': 'openclaw_offline', 'name': '小龙虾掉线', 'group': 'services',
     'icon': '🦞', 'severity': 'critical', 'desc': 'OpenClaw 网关不可用'},
    {'id': 'openclaw_online', 'name': '小龙虾恢复', 'group': 'services',
     'icon': '🦞', 'severity': 'info', 'desc': 'OpenClaw 网关恢复'},
    {'id': 'memotrace_offline', 'name': '留痕掉线', 'group': 'services',
     'icon': '🔍', 'severity': 'critical', 'desc': '留痕服务不可用'},
    {'id': 'memotrace_online', 'name': '留痕恢复', 'group': 'services',
     'icon': '🔍', 'severity': 'info', 'desc': '留痕服务恢复'},
    {'id': 'ddns_offline', 'name': 'DDNS 异常', 'group': 'services',
     'icon': '📡', 'severity': 'critical', 'desc': 'DDNS-GO 服务异常'},
    {'id': 'ddns_online', 'name': 'DDNS 恢复', 'group': 'services',
     'icon': '📡', 'severity': 'info', 'desc': 'DDNS-GO 服务恢复'},
    {'id': 'cpu_high', 'name': 'CPU 使用率过高', 'group': 'resource',
     'icon': '🔥', 'severity': 'warning', 'desc': 'CPU 超过设定阈值'},
    {'id': 'memory_high', 'name': '内存使用率过高', 'group': 'resource',
     'icon': '💧', 'severity': 'warning', 'desc': '内存超过设定阈值'},
    {'id': 'disk_high', 'name': '磁盘使用率过高', 'group': 'resource',
     'icon': '💾', 'severity': 'critical', 'desc': '磁盘超过设定阈值'},
    {'id': 'ssl_expiring', 'name': 'SSL 证书即将过期', 'group': 'security',
     'icon': '🔒', 'severity': 'warning', 'desc': '证书剩余天数不足'},
    {'id': 'password_change', 'name': '面板密码修改', 'group': 'security',
     'icon': '🔑', 'severity': 'info', 'desc': '面板登录密码被修改'},
    {'id': 'rdp_vnc_password_change', 'name': 'VNC/RDP 密码修改', 'group': 'security',
     'icon': '🖥️', 'severity': 'info', 'desc': '远程桌面密码被修改'},
    {'id': 'config_saved', 'name': '配置已保存', 'group': 'change',
     'icon': '💾', 'severity': 'info', 'desc': '面板配置发生变更并已落盘'},
    {'id': 'backup_done', 'name': '备份完成', 'group': 'backup',
     'icon': '📦', 'severity': 'info', 'desc': '本地备份已生成'},
    {'id': 'backup_uploaded', 'name': '网盘上传完成', 'group': 'backup',
     'icon': '☁️', 'severity': 'info', 'desc': '备份已上传到网盘'},
    {'id': 'backup_failed', 'name': '备份失败', 'group': 'backup',
     'icon': '❌', 'severity': 'critical', 'desc': '备份过程出错'},
    {'id': 'openclaw_model_changed', 'name': 'AI 模型更换', 'group': 'ai',
     'icon': '🤖', 'severity': 'info', 'desc': 'OpenClaw 默认模型被更换'},
    {'id': 'memotrace_decrypted', 'name': '留痕解密完成', 'group': 'memotrace',
     'icon': '🔓', 'severity': 'info', 'desc': '聊天记录解密导出完成'},
]

SEVERITY_LABEL = {'info': '信息', 'warning': '警告', 'critical': '严重'}

# ─────────────────────────────────────────────────────────────
# 事件元信息：通知标题的「类别名」、正文的「服务名」与「结果」
#
# category：发送内容页界面上的三个大类名（操作系统 / 面板系统 / 服务配置），
#           用于拼标题「[机器名]类别名通知」。
# service ：具体服务的中文名，用于正文「服务名：」行。
# result  ：结果状态——'success' 成功 / 'failure' 失败 / '' 不适用（如阈值告警）。
# ─────────────────────────────────────────────────────────────
EVENT_CATEGORY = {
    # 操作系统
    'cpu_high': '操作系统', 'memory_high': '操作系统', 'disk_high': '操作系统',
    # 面板系统
    'wechat_offline': '面板系统', 'wechat_online': '面板系统', 'wechat_restart': '面板系统',
    'openclaw_offline': '面板系统', 'openclaw_online': '面板系统',
    'openclaw_model_changed': '面板系统',
    'memotrace_offline': '面板系统', 'memotrace_online': '面板系统',
    'memotrace_decrypted': '面板系统',
    # 服务配置
    'ssl_expiring': '服务配置',
    'password_change': '服务配置', 'rdp_vnc_password_change': '服务配置',
    'config_saved': '服务配置',
    'backup_done': '服务配置', 'backup_uploaded': '服务配置', 'backup_failed': '服务配置',
    'ddns_offline': '服务配置', 'ddns_online': '服务配置',
}

EVENT_SERVICE = {
    # 操作系统：按具体资源分名，不再笼统写「系统」
    'cpu_high': 'CPU', 'memory_high': '内存', 'disk_high': '磁盘',
    'wechat_offline': '微信', 'wechat_online': '微信', 'wechat_restart': '微信',
    'openclaw_offline': '小龙虾', 'openclaw_online': '小龙虾',
    'openclaw_model_changed': '小龙虾',
    'memotrace_offline': '留痕', 'memotrace_online': '留痕', 'memotrace_decrypted': '留痕',
    'ssl_expiring': 'SSL 证书',
    'password_change': '面板', 'rdp_vnc_password_change': '远程桌面',
    'config_saved': '面板',
    'backup_done': '备份', 'backup_uploaded': '备份', 'backup_failed': '备份',
    'ddns_offline': 'DDNS', 'ddns_online': 'DDNS',
}

# 结果状态：成功 / 失败 / ''（不适用——阈值型告警没有「成功失败」可言）
EVENT_RESULT = {
    'wechat_offline': 'failure', 'wechat_online': 'success', 'wechat_restart': 'success',
    'openclaw_offline': 'failure', 'openclaw_online': 'success',
    'openclaw_model_changed': 'success',
    'memotrace_offline': 'failure', 'memotrace_online': 'success',
    'memotrace_decrypted': 'success',
    'ddns_offline': 'failure', 'ddns_online': 'success',
    'password_change': 'success', 'rdp_vnc_password_change': 'success',
    'config_saved': 'success',
    'backup_done': 'success', 'backup_uploaded': 'success', 'backup_failed': 'failure',
    # 阈值告警类：cpu_high / memory_high / disk_high / ssl_expiring → 不适用
}

RESULT_LABEL = {'success': '成功', 'failure': '失败', '': ''}

# ─────────────────────────────────────────────────────────────
# 正文格式行：通知正文由哪些行组成，以及它们的默认顺序。
# 用户可在「发送内容」页的「通知格式」卡片里自由拖拽排列，
# 顺序存到 notify_tags.json 的 order['format']，拼正文时按此顺序输出。
#   severity 级别行 / service 服务名行 / item 事项行
#   result   结果行（空值时整行省略）/ content 内容块 / time 时间行
# ─────────────────────────────────────────────────────────────
FORMAT_FIELDS = [
    {'id': 'severity', 'label': '级别', 'icon': '🚦',
     'desc': '事件的严重程度：信息 / 警告 / 严重'},
    {'id': 'service', 'label': '服务名', 'icon': '🏷️',
     'desc': '具体服务的中文名，如 微信 / 小龙虾 / CPU'},
    {'id': 'item', 'label': '事项', 'icon': '📌',
     'desc': '本次发生了什么，如 微信掉线'},
    {'id': 'result', 'label': '结果', 'icon': '✅',
     'desc': '成功 / 失败；阈值型告警无成败可言，该行会整行省略'},
    {'id': 'content', 'label': '内容', 'icon': '📄',
     'desc': '本次事件实际带出的内容项，平铺输出'},
    {'id': 'time', 'label': '时间', 'icon': '🕐',
     'desc': '通知产生时间'},
]
FORMAT_FIELD_MAP = {f['id']: f for f in FORMAT_FIELDS}
DEFAULT_FORMAT_ORDER = [f['id'] for f in FORMAT_FIELDS]

# ─────────────────────────────────────────────────────────────
# 事件语义状态：某些事件本身就是「某个服务掉线 / 恢复」，
# 内容项若一律取实时读数，就会与「事项 / 结果」自相矛盾
# （例：微信掉线 → 结果失败，却显示「微信运行状态：运行中」）。
# 这里按事件锁定状态类内容项的取值；调用方显式传入的上下文优先。
# ─────────────────────────────────────────────────────────────
EVENT_STATE_VALUE = {
    'wechat_offline':    {'wechat_status': '未运行'},
    'wechat_online':     {'wechat_status': '运行中'},
    'wechat_restart':    {'wechat_status': '运行中'},
    'openclaw_offline':  {'openclaw_status': '未运行'},
    'openclaw_online':   {'openclaw_status': '运行中'},
    'memotrace_offline': {'memotrace_status': '未运行'},
    'memotrace_online':  {'memotrace_status': '运行中'},
    'ddns_offline':      {'ddns_status': '未运行'},
    'ddns_online':       {'ddns_status': '运行中'},
}

# 事件发生那一刻该服务压根没有进程，相关内容项不输出（如掉线时的 PID）
EVENT_STATE_SKIP = {
    'wechat_offline': {'wechat_pid'},
}

ITEM_MAP = {}
GROUP_MAP = {}
SUBGROUP_MAP = {}
for _g in TAG_GROUPS:
    GROUP_MAP[_g['id']] = _g
    for _sg in _g['subgroups']:
        SUBGROUP_MAP['%s/%s' % (_g['id'], _sg['id'])] = _sg
        for _it in _sg['items']:
            ITEM_MAP[_it['id']] = dict(_it, group=_g['id'], group_name=_g['name'])
EVENT_MAP = {e['id']: e for e in EVENT_CATALOG}
EVENT_GROUP_MAP = {g['id']: g for g in EVENT_GROUPS}


def applicable(item, event_id):
    """该内容项对指定事件是否适用。

    events 为 None（未设置）= 所有事件可用；
    events 为空列表 = 不挂靠任何事件（纯展示项，不自动带入通知）。
    """
    evs = item.get('events')
    if evs is None:
        return True
    return event_id in evs


def items_for_event(event_id):
    """某事件可用的内容项列表（按大类顺序）。"""
    out = []
    for g in TAG_GROUPS:
        picked = [i for i in g['items'] if applicable(i, event_id)]
        if picked:
            out.append({'group': g['id'], 'name': g['name'], 'icon': g['icon'],
                        'desc': g.get('desc', ''), 'items': picked})
    return out


def selected_for_event(event_id, selection=None):
    """某事件最终会带上的内容项 id 列表（全局勾选 ∩ 事件适用范围）。"""
    if selection is None:
        selection = load_tags()['selection']
    sel_set = set(selection or [])
    return [i['id'] for i in ITEM_MAP.values()
            if i['id'] in sel_set and applicable(i, event_id)]


# ─────────────────────────────────────────────────────────────
# 三、实时取值（面板快照 + 轻量读数）
# ─────────────────────────────────────────────────────────────
_snap_cache = {'data': None, 'ts': 0}


def _snapshot():
    """面板快照（内存/落库/落盘，最多旧 60 秒）。

    只读已有快照，绝不在通知发送路径触发现场重采集（build_dashboard_snapshot
    内含 du -sb 重 I/O 与公网 IP 探测，会把通知拖住）。
    """
    now = time.time()
    if _snap_cache['data'] is not None and now - _snap_cache['ts'] < 30:
        return _snap_cache['data']
    data = None
    try:
        from . import monitor
        data = monitor.get_cached_snapshot()
    except Exception:
        data = None
    if not isinstance(data, dict):
        data = {}
    _snap_cache['data'] = data
    _snap_cache['ts'] = now
    return data


def _mod(name):
    v = _snapshot().get(name)
    return v if isinstance(v, dict) else {}


def _sys(key, default=''):
    return _mod('system').get(key, default)


def _svc(key, default=''):
    return _mod('services').get(key, default)


def _ctx_val(ctx, key, default=''):
    v = ctx.get(key)
    return default if v is None else v


def _v_cpu(ctx, ev):
    v = _ctx_val(ctx, 'cpu_percent', '')
    return v if v != '' else _sys('cpu', '')


def _v_mem_pct(ctx, ev):
    v = _ctx_val(ctx, 'memory_percent', '')
    return v if v != '' else _sys('mem', '')


def _v_mem_total(ctx, ev):
    v = _ctx_val(ctx, 'memory_total', '')
    return v if v != '' else _sys('mem_total', '')


def _v_mem_used(ctx, ev):
    v = _ctx_val(ctx, 'memory_used', '')
    return v if v != '' else _sys('mem_used', '')


def _v_disk_pct(ctx, ev):
    v = _ctx_val(ctx, 'disk_percent', '')
    return v if v != '' else _sys('disk', '')


def _v_disk_total(ctx, ev):
    v = _ctx_val(ctx, 'disk_total', '')
    return v if v != '' else _sys('disk_total', '')


def _v_disk_used(ctx, ev):
    v = _ctx_val(ctx, 'disk_used', '')
    return v if v != '' else _sys('disk_used', '')


def _v_disk_avail(ctx, ev):
    v = _ctx_val(ctx, 'disk_available', '')
    return v if v != '' else _sys('disk_avail', '')


def _v_load(ctx, ev):
    v = _ctx_val(ctx, 'load', '')
    return v if v != '' else _sys('load', '')


def _v_uptime(ctx, ev):
    v = _ctx_val(ctx, 'uptime', '')
    if v != '':
        return v
    return _fmt_uptime_cn()


def _fmt_uptime_cn():
    """运行时长中文化：读 /proc/uptime 精确换算成「N 天 M 小时 K 分钟」。"""
    try:
        with open('/proc/uptime', 'r') as f:
            secs = float(f.read().split()[0])
    except Exception:
        return ''
    secs = int(secs)
    days, rest = divmod(secs, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    parts = []
    if days:
        parts.append('%d 天' % days)
    if hours:
        parts.append('%d 小时' % hours)
    if minutes or not parts:
        parts.append('%d 分钟' % minutes)
    return ' '.join(parts)


def _v_proc_count(ctx, ev):
    v = _ctx_val(ctx, 'process_count', '')
    return v if v != '' else _sys('process_count', '')


def _v_wechat_status(ctx, ev):
    v = _ctx_val(ctx, 'wechat_status', '')
    if v != '':
        return v
    proc = _svc('wechat_proc') or {}
    if proc.get('running'):
        return '运行中'
    return '未运行'


def _v_wechat_pid(ctx, ev):
    v = _ctx_val(ctx, 'wechat_pid', '')
    if v != '':
        return v
    proc = _svc('wechat_proc') or {}
    detail = str(proc.get('detail') or '')
    if 'PID:' in detail:
        return detail.split('PID:')[1].split(',')[0].strip()
    return proc.get('pid', '')


def _v_wechat_version(ctx, ev):
    v = _ctx_val(ctx, 'wechat_version', '')
    if v != '':
        return v
    return load_env().get('WECHAT_VERSION', '')


def _v_main_domain(ctx, ev):
    v = _ctx_val(ctx, 'main_domain', '')
    if v != '':
        return v
    return load_env().get('DOMAIN_NAME', '')


def _v_lan_ip(ctx, ev):
    v = _ctx_val(ctx, 'lan_ip', '')
    if v != '':
        return v
    return _mod('network').get('lan', '') or _mod('network').get('local_ip', '')


def _v_public_ip(ctx, ev):
    v = _ctx_val(ctx, 'public_ip', '')
    if v != '':
        return v
    return _mod('network').get('public', '')


def _v_ipv6(ctx, ev):
    v = _ctx_val(ctx, 'ipv6', '')
    if v != '':
        return v
    return _mod('network').get('ipv6', '')


def _v_gateway(ctx, ev):
    v = _ctx_val(ctx, 'gateway', '')
    if v != '':
        return v
    return _mod('network').get('gateway', '')


def _v_proxy_rules(ctx, ev):
    v = _ctx_val(ctx, 'proxy_rules', '')
    if v != '':
        return v
    servers = _mod('proxy').get('servers') or []
    return len(servers)


def _v_ports(ctx, ev):
    v = _ctx_val(ctx, 'ports', '')
    if v != '':
        return v
    ports = _mod('network').get('ports') or []
    return '、'.join('%s→%s' % (p.get('port'), p.get('name') or '')
                     for p in ports[:6]) if ports else ''


def _v_ddns_status(ctx, ev):
    v = _ctx_val(ctx, 'ddns_status', '')
    if v != '':
        return v
    d = _svc('ddns') or {}
    return '运行中' if d.get('running') else '未运行'


def _v_ddns_domains(ctx, ev):
    v = _ctx_val(ctx, 'ddns_domains', '')
    if v != '':
        return v
    data = _mod('ddnsgo').get('data') or {}
    doms = list(data.get('ipv4_domains') or []) + list(data.get('ipv6_domains') or [])
    return '、'.join(doms)


def _v_ssl_domain(ctx, ev):
    v = _ctx_val(ctx, 'ssl_domain', '')
    if v != '':
        return v
    return _mod('ssl').get('domain', '')


def _v_ssl_issuer(ctx, ev):
    v = _ctx_val(ctx, 'ssl_issuer', '')
    if v != '':
        return v
    return _mod('ssl').get('issuer', '')


def _v_ssl_expire(ctx, ev):
    v = _ctx_val(ctx, 'ssl_expire_date', '')
    if v != '':
        return v
    return _mod('ssl').get('expire_date', '')


def _v_ssl_days(ctx, ev):
    v = _ctx_val(ctx, 'ssl_days_left', '')
    if v != '':
        return v
    d = _mod('ssl').get('days_left')
    return '' if d is None else d


def _v_ssl_warn_level(ctx, ev):
    return _ctx_val(ctx, 'ssl_warn_level', '')


def _v_disk_free_level(ctx, ev):
    return _ctx_val(ctx, 'disk_free_level', '')


def _v_panel_password(ctx, ev):
    v = _ctx_val(ctx, 'panel_password', '')
    if v != '':
        return v
    ov = _mod('config_overview') or {}
    return '已自定义' if ov.get('panel_password_set') else '默认密码'


def _v_pwd_type(ctx, ev):
    return _ctx_val(ctx, 'pwd_type', '')


def _v_channel_count(ctx, ev):
    v = _ctx_val(ctx, 'channel_count', '')
    if v != '':
        return v
    return len(_mod('notify').get('channels') or [])


def _v_backup_type(ctx, ev):
    return _ctx_val(ctx, 'backup_type', '')


def _v_backup_file(ctx, ev):
    return _ctx_val(ctx, 'backup_file', '')


def _v_backup_size(ctx, ev):
    return _ctx_val(ctx, 'backup_size', '')


def _v_upload_summary(ctx, ev):
    return _ctx_val(ctx, 'upload_summary', '')


def _v_upload_details(ctx, ev):
    return _ctx_val(ctx, 'upload_details', '')


def _v_backup_error(ctx, ev):
    return _ctx_val(ctx, 'error', '')


def _v_netdisk_list(ctx, ev):
    v = _ctx_val(ctx, 'netdisk_list', '')
    if v != '':
        return v
    try:
        from . import netdisk
        names = [netdisk.NAMES.get(t, t) for t in netdisk.enabled()]
        return '、'.join(names)
    except Exception:
        return ''


def _v_backup_count(ctx, ev):
    v = _ctx_val(ctx, 'backup_count', '')
    if v != '':
        return v
    b = _mod('backup') or {}
    return len(b.get('list') or []) + len(b.get('chat_list') or [])


def _v_backup_last(ctx, ev):
    v = _ctx_val(ctx, 'backup_last', '')
    if v != '':
        return v
    b = _mod('backup') or {}
    items = list(b.get('list') or []) + list(b.get('chat_list') or [])
    times = [x.get('time') for x in items if x.get('time')]
    return max(times) if times else ''


def _v_openclaw_status(ctx, ev):
    v = _ctx_val(ctx, 'openclaw_status', '')
    if v != '':
        return v
    oc = _mod('openclaw') or {}
    return '运行中' if oc.get('gateway_running') else '未运行'


def _v_openclaw_model(ctx, ev):
    v = _ctx_val(ctx, 'openclaw_model', '')
    if v != '':
        return v
    return _mod('openclaw').get('default_model', '')


def _v_openclaw_bound(ctx, ev):
    v = _ctx_val(ctx, 'openclaw_bound', '')
    if v != '':
        return v
    oc = _mod('openclaw') or {}
    return '已绑定' if oc.get('wechat_bound') else '未绑定'


def _v_openclaw_port(ctx, ev):
    v = _ctx_val(ctx, 'openclaw_port', '')
    if v != '':
        return v
    oc = _mod('openclaw') or {}
    port = oc.get('port') or load_env().get('OPENCLAW_PORT', '')
    return port


def _v_old_model(ctx, ev):
    return _ctx_val(ctx, 'old_model', '')


def _v_new_model(ctx, ev):
    return _ctx_val(ctx, 'new_model', '')


def _v_mt_status(ctx, ev):
    v = _ctx_val(ctx, 'memotrace_status', '')
    if v != '':
        return v
    mt = _svc('memotrace') or {}
    return '运行中' if mt.get('running') else '未运行'


def _v_mt_msg(ctx, ev):
    v = _ctx_val(ctx, 'memotrace_msg_count', '')
    if v != '':
        return v
    mt = _svc('memotrace') or {}
    return mt.get('mt_msg_count', '')


def _v_mt_contact(ctx, ev):
    v = _ctx_val(ctx, 'memotrace_contact_count', '')
    if v != '':
        return v
    mt = _svc('memotrace') or {}
    return mt.get('mt_contact_count', '')


def _v_mt_decrypted(ctx, ev):
    v = _ctx_val(ctx, 'memotrace_decrypted', '')
    if v != '':
        return v
    mt = _svc('memotrace') or {}
    return '可用' if mt.get('mt_decrypted') else '不可用'


def _v_contact_name(ctx, ev):
    return _ctx_val(ctx, 'contact_name', '')


def _v_msg_count(ctx, ev):
    return _ctx_val(ctx, 'msg_count', '')


def _v_media_count(ctx, ev):
    return _ctx_val(ctx, 'media_count', '')


def _v_change(ctx, ev, key):
    return _ctx_val(ctx, key, '')


LIVE = {
    'cpu_percent': _v_cpu,
    'memory_percent': _v_mem_pct,
    'memory_total': _v_mem_total,
    'memory_used': _v_mem_used,
    'disk_percent': _v_disk_pct,
    'disk_total': _v_disk_total,
    'disk_used': _v_disk_used,
    'disk_available': _v_disk_avail,
    'load': _v_load,
    'uptime': _v_uptime,
    'process_count': _v_proc_count,
    'wechat_status': _v_wechat_status,
    'wechat_pid': _v_wechat_pid,
    'wechat_version': _v_wechat_version,
    'main_domain': _v_main_domain,
    'lan_ip': _v_lan_ip,
    'public_ip': _v_public_ip,
    'ipv6': _v_ipv6,
    'gateway': _v_gateway,
    'proxy_rules': _v_proxy_rules,
    'ports': _v_ports,
    'ddns_status': _v_ddns_status,
    'ddns_domains': _v_ddns_domains,
    'ssl_domain': _v_ssl_domain,
    'ssl_issuer': _v_ssl_issuer,
    'ssl_expire_date': _v_ssl_expire,
    'ssl_days_left': _v_ssl_days,
    'ssl_warn_level': _v_ssl_warn_level,
    'disk_free_level': _v_disk_free_level,
    'panel_password': _v_panel_password,
    'pwd_type': _v_pwd_type,
    'channel_count': _v_channel_count,
    'backup_type': _v_backup_type,
    'backup_file': _v_backup_file,
    'backup_size': _v_backup_size,
    'upload_summary': _v_upload_summary,
    'upload_details': _v_upload_details,
    'backup_error': _v_backup_error,
    'netdisk_list': _v_netdisk_list,
    'backup_count': _v_backup_count,
    'backup_last': _v_backup_last,
    'openclaw_status': _v_openclaw_status,
    'openclaw_model': _v_openclaw_model,
    'openclaw_bound': _v_openclaw_bound,
    'openclaw_port': _v_openclaw_port,
    'old_model': _v_old_model,
    'new_model': _v_new_model,
    'memotrace_status': _v_mt_status,
    'memotrace_msg_count': _v_mt_msg,
    'memotrace_contact_count': _v_mt_contact,
    'memotrace_decrypted': _v_mt_decrypted,
    'contact_name': _v_contact_name,
    'msg_count': _v_msg_count,
    'media_count': _v_media_count,
}

CHANGE_TAGS = ['change_panel_password', 'change_vnc_password', 'change_rdp_password',
               'change_rdp_user', 'change_domain', 'change_env', 'change_notify',
               'change_netdisk']

# 配置变更明细类内容项：值全部来自事件上下文
for _k in CHANGE_TAGS:
    LIVE[_k] = (lambda key: (lambda ctx, ev: _v_change(ctx, ev, key)))(_k)


def resolve(tag_id, ctx, ev):
    """取某个内容项的值：先看事件上下文，再看实时读数。"""
    fn = LIVE.get(tag_id)
    if not fn:
        return ''
    try:
        return str(fn(ctx, ev))
    except Exception:
        return ''


# ─────────────────────────────────────────────────────────────
# 四、勾选配置的读写
# ─────────────────────────────────────────────────────────────
def default_selection():
    """默认勾选的内容项（全局一份，所有事件共用）。

    内容项与事件的对应关系由各自的 events 作用域决定：
    勾了「CPU 使用率」只有 cpu_high 这类事件会带它。
    """
    out = []
    for _g in TAG_GROUPS:
        for _sg in _g['subgroups']:
            for _it in _sg['items']:
                if _it['id'] not in out:
                    out.append(_it['id'])
    return out


def default_order():
    """默认顺序：大类 → 子组 → 条目（三级，取目录定义顺序）+ 正文格式行顺序。"""
    return {
        'groups': [g['id'] for g in TAG_GROUPS],
        'subgroups': {g['id']: [sg['id'] for sg in g['subgroups']] for g in TAG_GROUPS},
        'items': {'%s/%s' % (g['id'], sg['id']): [it['id'] for it in sg['items']]
                  for g in TAG_GROUPS for sg in g['subgroups']},
        'format': list(DEFAULT_FORMAT_ORDER),
    }


def _merge_order(stored):
    """把落盘的顺序与当前目录合并（新增项自动补到末尾，失效项丢弃）。"""
    base = default_order()
    if not isinstance(stored, dict):
        return base
    gs = [g for g in (stored.get('groups') or []) if isinstance(g, str) and g in GROUP_MAP]
    for g in base['groups']:
        if g not in gs:
            gs.append(g)
    base['groups'] = gs
    sg_stored = stored.get('subgroups')
    sg_stored = sg_stored if isinstance(sg_stored, dict) else {}
    for gid in base['groups']:
        valid = [sg['id'] for sg in GROUP_MAP[gid]['subgroups']]
        ss = [s for s in (sg_stored.get(gid) or []) if isinstance(s, str) and s in valid]
        for s in valid:
            if s not in ss:
                ss.append(s)
        base['subgroups'][gid] = ss
    it_stored = stored.get('items')
    it_stored = it_stored if isinstance(it_stored, dict) else {}
    for gid in base['groups']:
        for sg in GROUP_MAP[gid]['subgroups']:
            key = '%s/%s' % (gid, sg['id'])
            valid = [it['id'] for it in sg['items']]
            its = [i for i in (it_stored.get(key) or []) if isinstance(i, str) and i in valid]
            for i in valid:
                if i not in its:
                    its.append(i)
            base['items'][key] = its
    # 正文格式行顺序：失效项丢弃，新增项补到末尾
    fmt_stored = stored.get('format')
    fmt_stored = fmt_stored if isinstance(fmt_stored, list) else []
    fm = [f for f in fmt_stored if isinstance(f, str) and f in FORMAT_FIELD_MAP]
    for f in DEFAULT_FORMAT_ORDER:
        if f not in fm:
            fm.append(f)
    base['format'] = fm
    return base


def _clean_selection(sel, allow_empty=False):
    """把落盘的 selection 归一为「全局一份」的内容项 id 列表。

    兼容旧版按事件存储的结构 {"event_id": [tag_id...]}：
    取所有事件的并集（内容项全局共用一份），再按适用性过滤不会串味。
    """
    valid = set(ITEM_MAP.keys())
    out = []
    if isinstance(sel, dict):
        for _eid in sorted(sel.keys()):
            for t in (sel.get(_eid) or []):
                if isinstance(t, str) and t in valid and t not in out:
                    out.append(t)
    elif isinstance(sel, list):
        for t in sel:
            if isinstance(t, str) and t in valid and t not in out:
                out.append(t)
    if not out and not allow_empty:
        out = default_selection()
    return out


def load_tags():
    """读取内容项勾选配置。

    结构：{"selection": [tag_id...]（全局一份）, "events": {event_id: {...}},
           "order": {"groups": [...], "subgroups": {...}, "items": {...}}}
    """
    stored = {}
    try:
        if os.path.exists(NOTIFY_TAGS_FILE):
            with open(NOTIFY_TAGS_FILE, 'r', encoding='utf-8') as f:
                stored = json.load(f) or {}
    except Exception:
        stored = {}
    if not isinstance(stored, dict):
        stored = {}
    # 「从未配置过」才回落默认值；用户主动清空（空列表）要保留为空
    if 'selection' in stored:
        sel = _clean_selection(stored.get('selection'), allow_empty=True)
    else:
        sel = default_selection()
    events = stored.get('events')
    events = events if isinstance(events, dict) else {}
    order = _merge_order(stored.get('order'))
    return {'selection': sel, 'events': events, 'order': order}


def save_tags(data):
    """保存内容项勾选、事件设置与三级顺序。"""
    sel = data.get('selection') if isinstance(data, dict) else None
    events = data.get('events') if isinstance(data, dict) else None
    if sel is None or not isinstance(sel, (list, dict)):
        return {'success': False, 'msg': '内容项选择格式不正确'}
    clean = _clean_selection(sel, allow_empty=True)
    payload = {'selection': clean}
    if isinstance(events, dict):
        ev_clean = {}
        for eid, cfg in events.items():
            if eid not in EVENT_MAP or not isinstance(cfg, dict):
                continue
            entry = {}
            if 'enabled' in cfg:
                entry['enabled'] = bool(cfg['enabled'])
            try:
                if cfg.get('throttle_minutes') is not None:
                    entry['throttle_minutes'] = max(0, int(cfg['throttle_minutes']))
            except (TypeError, ValueError):
                pass
            if entry:
                ev_clean[eid] = entry
        payload['events'] = ev_clean
    if isinstance(data.get('order'), dict):
        payload['order'] = _merge_order(data['order'])
    try:
        os.makedirs(os.path.dirname(NOTIFY_TAGS_FILE), exist_ok=True)
        with open(NOTIFY_TAGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.chmod(NOTIFY_TAGS_FILE, 0o600)
    except Exception as e:
        return {'success': False, 'msg': '保存失败: %s' % e}
    return {'success': True, 'msg': '已保存内容项选择'}


# ─────────────────────────────────────────────────────────────
# 五、消息组装
# ─────────────────────────────────────────────────────────────
def build_parts(event_id, ctx=None, tag_ids=None, order=None):
    """组装通知的结构化字段，返回 (title, parts)。

    parts 为各格式行的原始取值，供短信宝自定义模板插值使用：
        {'severity': 级别, 'service': 服务名, 'item': 事项,
         'result': 结果（可能为空串）, 'content': [内容行...], 'time': 时间}
    正文排版由 compose_content() 按 order['format'] 决定。
    """
    ctx = ctx or {}
    ev = EVENT_MAP.get(event_id) or {'id': event_id, 'name': event_id,
                                     'severity': 'info', 'desc': ''}
    if tag_ids is None:
        tag_ids = load_tags()['selection']
    if isinstance(tag_ids, dict):
        # 兼容旧版按事件存的字典结构
        tag_ids = _clean_selection(tag_ids, allow_empty=True)
    if order is None:
        order = _merge_order(load_tags().get('order'))
    picked = [t for t in (tag_ids or []) if t in ITEM_MAP]
    picked_set = set(picked)

    # ── 各格式行的取值 ──
    sev = ev.get('severity', 'info')
    sev_label = SEVERITY_LABEL.get(sev, '信息')
    category = EVENT_CATEGORY.get(event_id, '服务配置')
    service = EVENT_SERVICE.get(event_id, '系统')
    result = RESULT_LABEL.get(EVENT_RESULT.get(event_id, ''), '')
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    # ── 内容项（平铺，只保留本次要发的）──
    # 事件语义状态：掉线/恢复类事件锁定对应服务状态，避免与「结果」矛盾
    state_val = EVENT_STATE_VALUE.get(event_id) or {}
    state_skip = EVENT_STATE_SKIP.get(event_id) or set()
    item_lines = []
    for gid in order.get('groups', []):
        for sid in order.get('subgroups', {}).get(gid, []):
            for itid in order.get('items', {}).get('%s/%s' % (gid, sid), []):
                it = ITEM_MAP.get(itid)
                if not it or itid not in picked_set:
                    continue
                if not applicable(it, event_id):
                    continue
                if itid in state_skip:
                    continue
                if itid in state_val:
                    # 事件上下文显式给的值优先于事件语义
                    val = _ctx_val(ctx, itid, '') or state_val[itid]
                else:
                    val = resolve(itid, ctx, ev)
                if val is None or str(val).strip() == '':
                    continue
                unit = it.get('unit')
                if unit and not str(val).endswith(unit):
                    val = '%s%s' % (val, unit)
                item_lines.append('%s %s：%s' % (it.get('icon', ''), it['label'], val))

    parts = {
        'severity': sev_label,
        'service': service,
        'item': ev.get('name') or event_id,
        'result': result,
        'content': item_lines,
        'time': now_str,
        'event_id': event_id,
    }
    title = '[%s]%s通知' % (socket.gethostname(), category)
    return title, parts


def compose_content(parts, order=None):
    """按格式行顺序把 parts 拼成正文（结果为空时该行整行省略）。"""
    if order is None:
        order = _merge_order(load_tags().get('order'))
    item_lines = parts.get('content') or []
    if item_lines:
        # 第一行带「内容：」标签，其余平铺，不再有分组标题行与树形缩进
        content_lines = ['内容：' + item_lines[0]] + item_lines[1:]
    else:
        content_lines = ['内容：（本事件未勾选任何内容项）']
    fmt_rows = {
        'severity': ['级别：%s' % parts.get('severity', '')],
        'service': ['服务名：%s' % parts.get('service', '')],
        'item': ['事项：%s' % parts.get('item', '')],
        # 结果为空（阈值型告警）时该行整行省略
        'result': (['结果：%s' % parts['result']] if parts.get('result') else []),
        'content': content_lines,
        'time': ['时间：%s' % parts.get('time', '')],
    }
    fmt_order = order.get('format') or DEFAULT_FORMAT_ORDER
    lines = []
    for fid in fmt_order:
        lines.extend(fmt_rows.get(fid) or [])
    return '\n'.join(lines)


def build_message(event_id, ctx=None, tag_ids=None, order=None):
    """按勾选的内容项与格式行顺序拼装通知标题与正文。

    标题：[机器名]类别名通知（类别名取界面上的三个大类：操作系统/面板系统/服务配置）。
    正文由「格式行」组成，顺序取用户在通知页拖拽保存的 order['format']
    （缺省用默认顺序），每一行：

        级别：X      severity
        服务名：X    service
        事项：X      item
        结果：X      result（空值时整行省略）
        内容：…      content（本次要发的内容项平铺，可多行）
        时间：X      time

    「结果」只有 3 种取值：成功 / 失败 / 空（阈值型告警无成败可言）。
    内容项的取舍顺序取 order 里的三级顺序（缺省用目录默认顺序），
    只包含已勾选且该事件适用的条目（内容项全局共用一份勾选）。
    """
    title, parts = build_parts(event_id, ctx, tag_ids, order)
    return title, compose_content(parts, order)


def catalog_payload():
    """给前端：三层内容树（大类 → 子组 → 条目）+ 事件目录 + 当前勾选 + 顺序。"""
    tags = load_tags()
    order = tags['order']
    groups = []
    for gid in order.get('groups', []):
        g = GROUP_MAP.get(gid)
        if not g:
            continue
        subgroups = []
        for sid in order.get('subgroups', {}).get(gid, []):
            sg = SUBGROUP_MAP.get('%s/%s' % (gid, sid))
            if not sg:
                continue
            items = []
            for itid in order.get('items', {}).get('%s/%s' % (gid, sid), []):
                i = ITEM_MAP.get(itid)
                if not i:
                    continue
                items.append({'id': i['id'], 'label': i['label'], 'icon': i.get('icon', ''),
                              'desc': i.get('desc', ''), 'unit': i.get('unit', ''),
                              'sample': i.get('sample', ''),
                              # shared=True 的内容项（通用信息）全局共用：勾一次对所有事件生效
                              'shared': bool(gid == 'common'),
                              'events': i.get('events') or []})
            subgroups.append({'id': sg['id'], 'name': sg['name'], 'icon': sg.get('icon', ''),
                              'desc': sg.get('desc', ''), 'items': items})
        groups.append({'id': g['id'], 'name': g['name'], 'icon': g['icon'],
                       'desc': g.get('desc', ''), 'subgroups': subgroups})
    events = []
    sel_set = set(tags['selection'] or [])
    for e in EVENT_CATALOG:
        ev = dict(e)
        ev['severity_label'] = SEVERITY_LABEL.get(e.get('severity', 'info'), '信息')
        # 该事件最终会带上的内容项（全局勾选 ∩ 事件适用范围）
        ev['selected'] = [i['id'] for i in ITEM_MAP.values()
                          if i['id'] in sel_set and applicable(i, e['id'])]
        ev['event_cfg'] = tags['events'].get(e['id'], {})
        events.append(ev)
    return {'groups': groups, 'event_groups': EVENT_GROUPS, 'events': events,
            'selection': tags['selection'], 'event_cfg': tags['events'],
            'order': order,
            'default_order': default_order(),
            # 正文格式行（可在「通知格式」卡片里拖拽排序）
            'format_fields': FORMAT_FIELDS,
            'format_order': order.get('format') or list(DEFAULT_FORMAT_ORDER),
            'defaults': default_selection()}
