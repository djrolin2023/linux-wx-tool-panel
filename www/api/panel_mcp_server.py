#!/usr/bin/env python3
"""Panel MCP Server — 让小龙虾(OpenClaw)通过 MCP 工具直接控制面板。

暴露工具：
  get_cpu_usage        当前 CPU 使用率
  get_memory_usage     内存使用率
  get_disk_usage       磁盘使用率
  get_system_status    面板各服务运行状态
  switch_model         切换 AI 模型（provider/model）
  list_models          列出可用模型
  search_chat_messages 按关键词定位聊天记录（维权助手证据线索）

纯标准库实现 JSON-RPC 2.0 over stdio，无第三方依赖。
"""
import json
import os
import sys
import time

BASE = '/wechat'
OPENCLAW_JSON = '/wechat/program/openclaw/openclaw.json'


def _log(msg):
    sys.stderr.write('[panel-mcp] %s\n' % msg)
    sys.stderr.flush()


def _read_cpu():
    def sample():
        with open('/proc/stat') as f:
            parts = f.readline().split()[1:]
        vals = [int(x) for x in parts[:8]]
        idle = vals[3] + vals[4]
        total = sum(vals)
        return total, idle
    t1, i1 = sample()
    time.sleep(0.25)
    t2, i2 = sample()
    dt = t2 - t1
    di = i2 - i1
    pct = round((1 - di / dt) * 100, 1) if dt > 0 else 0.0
    return {'usage_percent': pct, 'idle_percent': round(100 - pct, 1)}


def _read_mem():
    info = {}
    with open('/proc/meminfo') as f:
        for line in f:
            k, _, rest = line.partition(':')
            info[k] = rest.strip().split()[0]
    total = int(info.get('MemTotal', 0))
    avail = int(info.get('MemAvailable', 0))
    used = total - avail
    return {
        'total_mb': round(total / 1024, 1),
        'used_mb': round(used / 1024, 1),
        'available_mb': round(avail / 1024, 1),
        'usage_percent': round(used / total * 100, 1) if total else 0,
    }


def _read_disk():
    st = os.statvfs('/')
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = total - free
    return {
        'total_gb': round(total / 1024 ** 3, 1),
        'used_gb': round(used / 1024 ** 3, 1),
        'free_gb': round(free / 1024 ** 3, 1),
        'usage_percent': round(used / total * 100, 1) if total else 0,
    }


def _http_json(url, timeout=5):
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8', 'replace'))
    except Exception as e:
        return {'error': str(e)}


def _get_status():
    data = _http_json('http://127.0.0.1/api/public_status')
    if isinstance(data, dict) and 'error' not in data:
        return data
    return _http_json('http://127.0.0.1:8090/api/public_status')


def _load_cfg():
    with open(OPENCLAW_JSON) as f:
        return json.load(f)


def _save_cfg(cfg):
    tmp = OPENCLAW_JSON + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, OPENCLAW_JSON)


def _list_models():
    cfg = _load_cfg()
    models = []
    for name, p in cfg.get('models', {}).get('providers', {}).items():
        for m in p.get('models', []):
            models.append({
                'full': '%s/%s' % (name, m.get('id', '')),
                'provider': name,
                'id': m.get('id', ''),
            })
    return models


def _switch_model(model):
    """model 可为 'provider/model' 或模型名片段。"""
    cfg = _load_cfg()
    target = None
    if '/' in model:
        provider, mid = model.split('/', 1)
        for name, p in cfg.get('models', {}).get('providers', {}).items():
            if name.lower() == provider.lower():
                for m in p.get('models', []):
                    if m.get('id', '').lower() == mid.lower():
                        target = '%s/%s' % (name, m['id'])
                        break
            if target:
                break
    if not target:
        lm = model.lower()
        for item in _list_models():
            if item['full'].lower() == lm or item['id'].lower() == lm or lm in item['full'].lower():
                target = item['full']
                break
    if not target:
        return {'success': False, 'msg': '未找到模型: %s' % model,
                'available': [x['full'] for x in _list_models()]}
    # 切换前自检：必须能正确发起工具调用，否则拒绝切换并保留原模型
    if '/wechat/www' not in sys.path:
        sys.path.insert(0, '/wechat/www')
    from api.model_guard import validate_model
    provider, mid = target.split('/', 1)
    provider_cfg = cfg.get('models', {}).get('providers', {}).get(provider)
    ok, reason = validate_model(provider_cfg, mid)
    if not ok:
        return {'success': False, 'msg': '拒绝切换 %s：%s；当前模型保持不变' % (target, reason),
                'available': [x['full'] for x in _list_models()]}
    # 切换前留一份最后可用配置，便于回滚
    import shutil
    shutil.copy2(OPENCLAW_JSON, OPENCLAW_JSON + '.last-good')
    cfg.setdefault('agents', {}).setdefault('defaults', {})['model'] = target
    _save_cfg(cfg)
    return {'success': True, 'model': target,
            'msg': '默认模型已切换为 %s，网关会自动热重载生效（几秒内）' % target}


def _search_chat(keyword, limit=20):
    """调用 memotrace 搜索接口按关键词定位聊天记录（POST，与面板前端一致）。"""
    import urllib.request
    url = 'http://127.0.0.1:8091/api/search_messages'
    payload = json.dumps({'keywords': [keyword], 'wxids': [], 'num': limit, 'max_len': 500}).encode('utf-8')
    req = urllib.request.Request(url, data=payload, headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode('utf-8', 'replace'))
    except Exception as e:
        return {'count': 0, 'messages': [], 'error': str(e)}
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = data.get('dialogs') or data.get('results') or data.get('messages') or data.get('data') or []
    else:
        rows = []
    return {'count': len(rows), 'messages': rows[:limit]}


TOOLS = [
    {
        'name': 'get_cpu_usage',
        'description': '查询服务器当前的 CPU 使用率。用户问"CPU使用率/当前CPU/系统负载"时调用。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'get_memory_usage',
        'description': '查询服务器内存使用情况。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'get_disk_usage',
        'description': '查询服务器磁盘使用情况。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'get_system_status',
        'description': '查询面板各服务运行状态（VNC、微信、Caddy、留痕、DDNS等）。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'switch_model',
        'description': '切换小龙虾 AI 的默认模型。用户说"换模型/用XX模型"时调用。',
        'inputSchema': {
            'type': 'object',
            'properties': {'model': {'type': 'string', 'description': '模型名，如 doubao/doubao-seed-2-1-pro 或模型片段'}},
            'required': ['model'],
        },
    },
    {
        'name': 'list_models',
        'description': '列出当前可用的所有 AI 模型。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'search_chat_messages',
        'description': '按关键词在微信聊天记录中定位消息，用于维权助手固定证据线索。',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'keyword': {'type': 'string', 'description': '要搜索的关键词'},
                'limit': {'type': 'integer', 'description': '返回条数，默认20'},
            },
            'required': ['keyword'],
        },
    },
]


def dispatch(name, args):
    if name == 'get_cpu_usage':
        return _read_cpu()
    if name == 'get_memory_usage':
        return _read_mem()
    if name == 'get_disk_usage':
        return _read_disk()
    if name == 'get_system_status':
        return _get_status()
    if name == 'switch_model':
        return _switch_model(args.get('model', ''))
    if name == 'list_models':
        return {'models': _list_models()}
    if name == 'search_chat_messages':
        return _search_chat(args.get('keyword', ''), int(args.get('limit', 20)))
    return {'error': 'unknown tool: %s' % name}


def handle(msg):
    method = msg.get('method')
    mid = msg.get('id')
    if method == 'initialize':
        return {'jsonrpc': '2.0', 'id': mid, 'result': {
            'protocolVersion': '2024-11-05',
            'capabilities': {'tools': {}},
            'serverInfo': {'name': 'panel-mcp', 'version': '1.0'},
        }}
    if method == 'notifications/initialized':
        return None
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': mid, 'result': {'tools': TOOLS}}
    if method == 'tools/call':
        params = msg.get('params', {})
        name = params.get('name', '')
        args = params.get('arguments') or {}
        try:
            result = dispatch(name, args)
            content = [{'type': 'text', 'text': json.dumps(result, ensure_ascii=False)}]
            return {'jsonrpc': '2.0', 'id': mid, 'result': {'content': content}}
        except Exception as e:
            content = [{'type': 'text', 'text': json.dumps({'error': str(e)}, ensure_ascii=False)}]
            return {'jsonrpc': '2.0', 'id': mid, 'result': {'content': content, 'isError': True}}
    if method == 'ping':
        return {'jsonrpc': '2.0', 'id': mid, 'result': {}}
    if mid is not None:
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'Method not found'}}
    return None


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        resp = handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + '\n')
            sys.stdout.flush()


if __name__ == '__main__':
    main()
