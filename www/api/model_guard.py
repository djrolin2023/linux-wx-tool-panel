"""模型切换前的工具调用自检：阻止把默认模型切到不会调用工具的弱模型。
用法：validate_model(provider_cfg, model_id) -> (ok, reason)
紧急绕过：在 env.sh 设置 MODEL_GUARD_DISABLE=1（不推荐）。
"""
import json
import os
import urllib.request

# 已实测：会把工具调用 JSON 当纯文本吐出、永远不执行运维命令的模型
KNOWN_WEAK_MODELS = {
    'qwen/qwen2.5-7b-instruct',
    'qwen2.5-7b-instruct',
}

_TOOLS = [{
    'type': 'function',
    'function': {
        'name': 'exec',
        'description': '执行服务器命令',
        'parameters': {
            'type': 'object',
            'properties': {'command': {'type': 'string'}},
            'required': ['command'],
        },
    },
}]


def validate_model(provider_cfg, model_id, timeout=25):
    from . import config as _cfg
    disabled = os.environ.get('MODEL_GUARD_DISABLE')
    if disabled is None:
        try:
            for line in open(_cfg.ENV_FILE, encoding='utf-8'):
                if line.strip().startswith('MODEL_GUARD_DISABLE='):
                    disabled = line.split('=', 1)[1].strip().strip('"\'')
                    break
        except OSError:
            pass
    if disabled == '1':
        return True, '自检已按环境变量要求跳过'
    if not provider_cfg or not isinstance(provider_cfg, dict):
        return False, '未找到该服务商配置，无法自检'
    mid = (model_id or '').lower()
    if mid in KNOWN_WEAK_MODELS:
        return False, '该模型实测不会调用工具，ClawBot 将无法执行运维命令'
    base = (provider_cfg.get('baseUrl') or '').rstrip('/')
    key = provider_cfg.get('apiKey') or ''
    if not base or not key:
        return False, '服务商缺少 baseUrl/apiKey，无法自检'
    body = json.dumps({
        'model': model_id,
        'messages': [
            {'role': 'system', 'content': '需要执行命令时必须调用 exec 工具，不要编造执行结果。'},
            {'role': 'user', 'content': '执行 echo ok 检查系统状态'},
        ],
        'tools': _TOOLS,
        'tool_choice': 'auto',
        'max_tokens': 200,
    }).encode('utf-8')
    req = urllib.request.Request(
        base + '/chat/completions', data=body,
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key},
    )
    try:
        resp = json.load(urllib.request.urlopen(req, timeout=timeout))
        msg = resp['choices'][0]['message']
        calls = msg.get('tool_calls') or []
        if not calls:
            return False, '模型未返回工具调用（不会真正执行命令）'
        return True, ''
    except Exception as exc:
        return False, '工具调用自检失败: %s' % exc
