#!/bin/bash
# ============================================
# 多渠道通知模块 - Shell侧
# 心跳脚本通过 Python notification.broadcast_to_channels 发送到所有已启用的渠道
# ============================================

NOTIFY_QUEUE="/wechat/config/.notify_queue.json"
THROTTLE_FILE="/wechat/config/.notify_throttle.json"

# Python 辅助：写入通知队列
_notify_queue_append() {
    python3 -c "
import json,os,sys
q=[]
f='$NOTIFY_QUEUE'
if os.path.exists(f):
    try:
        with open(f) as fp: q=json.load(fp)
    except: q=[]
entry=json.loads(sys.argv[1])
q.append(entry)
if len(q)>50: q=q[-50:]
os.makedirs(os.path.dirname(f),exist_ok=True)
with open(f,'w') as fp: json.dump(q,fp,ensure_ascii=False)
print(len(q))
" "$1" 2>/dev/null
}

# Python 辅助：频率检查+更新
_notify_throttle_check() {
    python3 -c "
import json,os,time,sys
f='$THROTTLE_FILE'
eid='$1'
mins=int('${2:-10}')
d={}
if os.path.exists(f):
    try:
        with open(f) as fp: d=json.load(fp)
    except: d={}
now=int(time.time())
last=d.get(eid,0)
if now-last < mins*60:
    sys.exit(1)
d[eid]=now
os.makedirs(os.path.dirname(f),exist_ok=True)
with open(f,'w') as fp: json.dump(d,fp)
" 2>/dev/null
}

# 多渠道广播 - 通过 Python notification 模块发送到所有已启用渠道
_broadcast_notify() {
    local TITLE="$1" CONTENT="$2"
    # 后台异步发送，不阻塞心跳循环
    (
        python3 -c "
import sys
sys.path.insert(0,'/wechat/www')
from api.notification import broadcast_to_channels
results = broadcast_to_channels('''${TITLE}''', '''${CONTENT}''')
if results:
    print('[BROADCAST] ' + ' | '.join(results))
else:
    print('[BROADCAST] 无可用渠道')
" 2>&1 | while IFS= read -r line; do
            echo "[$(date '+%Y-%m-%d %H:%M:%S')] $line" >> /wechat/logs/heartbeat.log 2>/dev/null
        done
    ) &
}

# 发送告警 - 走面板模板系统（自动替换变量 + 频率限制）
# 参数: event_id title content throttle_minutes [kwargs_json]
#   title/content 现已不再使用（由模板生成），保留仅为兼容旧调用
#   kwargs_json: JSON 字符串，传入事件专属变量，如 {"cpu_percent":"95","memory_total":"8.0"}
send_openclaw_alert() {
    local EVENT_ID="$1" TITLE="$2" CONTENT="$3" THROTTLE_MIN="${4:-10}"
    local KWARGS_JSON="${5:-{}}"
    local HOSTNAME=$(hostname)
    local NOW_STR=$(date '+%Y-%m-%d %H:%M:%S')

    # 频率检查（与面板模板的 throttle_minutes 双重保险，避免重复写队列）
    if ! _notify_throttle_check "$EVENT_ID" "$THROTTLE_MIN"; then
        return 1
    fi

    # 写入队列（作为日志备份，标题用模板名）
    local ENTRY=$(python3 -c "
import json,sys
kw=${KWARGS_JSON}
print(json.dumps({
    'id':'$EVENT_ID',
    'title':kw.get('title','$EVENT_ID'),
    'content':kw.get('content',''),
    'time':'$NOW_STR',
    'ts':int(__import__('time').time()),
    'host':'$HOSTNAME'
}))
" 2>/dev/null)
    _notify_queue_append "$ENTRY"

    # 通过 Python 走面板模板系统发送（后台异步，不阻塞心跳循环）
    # 注意：KWARGS_JSON 经环境变量传入，避免 bash 字符串插值到 python 代码里
    # 造成 JSON 中 '}}' 触发 SyntaxError（CPU/内存/磁盘告警曾因此全部发送失败）
    (
        KWARGS_JSON="$KWARGS_JSON" EVENT_ID="$EVENT_ID" python3 -c "
import sys, os, json
sys.path.insert(0,'/wechat/www')
from api.notification import send_event
kw_raw = os.environ.get('KWARGS_JSON') or '{}'
try:
    kw = json.loads(kw_raw)
except Exception:
    kw = {}
ok,msg=send_event(os.environ.get('EVENT_ID',''), **kw)
print('[SEND_EVENT]', os.environ.get('EVENT_ID',''), '->', ok, msg)
" 2>&1 | while IFS= read -r line; do
            echo "[$(date '+%Y-%m-%d %H:%M:%S')] $line" >> /wechat/logs/heartbeat.log 2>/dev/null
        done
    ) &

    return 0
}

# 获取队列中待发送的告警数量
get_queue_count() {
    if [ -f "$NOTIFY_QUEUE" ]; then
        python3 -c "import json;print(len(json.load(open('$NOTIFY_QUEUE'))))" 2>/dev/null || echo 0
    else
        echo 0
    fi
}

# 检查DDNS-GO状态
check_ddns() {
    local DDNS_PORT="${DDNS_PORT:-9876}"
    if ! ss -ltn 2>/dev/null | grep -q ":${DDNS_PORT} "; then
        return 1
    fi
    if pgrep -f "ddns-go" > /dev/null 2>&1; then
        return 0
    fi
    return 1
}
