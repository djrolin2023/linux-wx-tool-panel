# -*- coding: utf-8 -*-
"""
OpenClaw 小龙虾管理 — 后端 API
提供：状态查询、模型/密钥配置、微信绑定、Gateway 控制
"""
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

# ── 路径常量 ──
OPENCLAW_JSON = os.path.expanduser("~/.openclaw/openclaw.json")
AUTH_PROFILES = os.path.expanduser("~/.openclaw/auth-profiles.json")
OPENCLAW_WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
IMAGE_KEY_FILE = "/wechat/image_aes_key.txt"

# ── 模块级缓存 ──
_openclaw_bin_cache = None  # openclaw 可执行文件路径（不变）
_status_cache = {'data': None, 'time': 0}  # status 结果缓存 10 秒


def _find_openclaw_bin():
    """查找 openclaw 可执行文件（模块级缓存）"""
    global _openclaw_bin_cache
    if _openclaw_bin_cache:
        return _openclaw_bin_cache
    nvm_versions = os.path.expanduser("~/.nvm/versions/node")
    if os.path.isdir(nvm_versions):
        for ver in sorted(os.listdir(nvm_versions), reverse=True):
            p = os.path.join(nvm_versions, ver, "bin", "openclaw")
            if os.path.isfile(p):
                _openclaw_bin_cache = p
                return p
    return None


def _run_cli(args, timeout=15):
    """执行 openclaw 命令行（加载 NVM 环境 + 避免交互式 TUI）"""
    bin_path = _find_openclaw_bin()
    if bin_path:
        cmd = [bin_path] + args
    else:
        cmd = ["openclaw"] + args

    env = os.environ.copy()
    if bin_path:
        node_bin = os.path.dirname(bin_path)
        env["PATH"] = node_bin + ":" + env.get("PATH", "")
    env.setdefault("NVM_DIR", os.path.expanduser("~/.nvm"))
    env.setdefault("HOME", os.path.expanduser("~"))

    try:
        # stdin 指向 /dev/null 避免进入交互式 TUI
        with open(os.devnull, 'r') as devnull:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=timeout, env=env, stdin=devnull)
        return r.stdout.strip(), r.stderr.strip(), r.returncode
    except subprocess.TimeoutExpired:
        return "", "Timeout", -1
    except Exception as e:
        return "", str(e), -1


# ──────────────────────────── 配置读写 ────────────────────────────

def _load_openclaw_json():
    if os.path.exists(OPENCLAW_JSON):
        with open(OPENCLAW_JSON, 'r') as f:
            return json.load(f)
    return {}


def _save_openclaw_json(data):
    os.makedirs(os.path.dirname(OPENCLAW_JSON), exist_ok=True)
    with open(OPENCLAW_JSON, 'w') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _load_auth_profiles():
    if os.path.exists(AUTH_PROFILES):
        with open(AUTH_PROFILES, 'r') as f:
            return json.load(f)
    return {}


def _save_auth_profiles(data):
    os.makedirs(os.path.dirname(AUTH_PROFILES), exist_ok=True)
    with open(AUTH_PROFILES, 'w') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ──────────────────────────── API ────────────────────────────

def get_status(host=None):
    """获取 OpenClaw 完整状态 + 模型配置（合并返回，减少前端请求）
    host: 用于构建 dashboard_url，例如 '192.168.1.100' 或 'myserver.com'"""
    if not host:
        host = "127.0.0.1"
    # 只保留主机名，去掉端口号
    host = host.rsplit(':', 1)[0]
    cache_key = f"_{host}"
    now = time.time()
    cache_entry = _status_cache.get(cache_key)
    if cache_entry is not None and (now - cache_entry['time']) < 10:
        return cache_entry['data']

    default_result = {
        "installed": False, "version": "unknown",
        "gateway_running": False, "health_ok": False,
        "dashboard_url": "", "port": 18789,
        "gateway_token": "",
        "wechat_bound": False, "default_model": "",
        "has_api_key": False, "providers": [], "auth_profiles": [],
        "model_config": None,
    }
    try:
        cfg = _load_openclaw_json()
        auth = _load_auth_profiles()

        # 1) 检测 Gateway 进程 + HTTP 健康（并行，不依赖 CLI）
        def _pgrep_gateway():
            r = subprocess.run(['pgrep', '-f', 'openclaw-gateway'],
                               capture_output=True, text=True, timeout=2)
            return r.returncode == 0 and bool(r.stdout.strip())

        def _http_health():
            try:
                import urllib.request
                req = urllib.request.Request("http://127.0.0.1:18789/health")
                resp = urllib.request.urlopen(req, timeout=2)
                return resp.status == 200
            except Exception:
                import traceback; traceback.print_exc()
                return False

        with ThreadPoolExecutor(max_workers=2) as executor:
            f_pgrep = executor.submit(_pgrep_gateway)
            f_health = executor.submit(_http_health)
            try: gw_process = f_pgrep.result()
            except Exception:
                import traceback; traceback.print_exc()
                gw_process = False
            try: health_ok = f_health.result()
            except Exception:
                import traceback; traceback.print_exc()
                health_ok = False

        gw_running = health_ok or gw_process

        # 2) 版本号（独立调用，不影响其他结果）
        version = "unknown"
        try:
            out, _, _ = _run_cli(["--version"], timeout=10)
            if out:
                version = out.strip().split("\n")[0]
        except Exception:
            import traceback; traceback.print_exc()
            pass

        # 3) 微信绑定状态 — 从配置文件 + 账号目录双重判断
        channels_cfg = cfg.get("channels", {})
        wx_cfg = channels_cfg.get("openclaw-weixin", {})
        wechat_bound = bool(wx_cfg)

        # 同时检查账号目录
        account_dir = os.path.expanduser("~/.openclaw/openclaw-weixin/accounts")
        if not wechat_bound and os.path.isdir(account_dir):
            try:
                for f in os.listdir(account_dir):
                    if f.endswith(".json"):
                        with open(os.path.join(account_dir, f)) as af:
                            adata = json.load(af)
                            if adata.get("token"):
                                wechat_bound = True
                                break
            except Exception:
                import traceback; traceback.print_exc()
                pass

        # 4) 模型配置
        agents = cfg.get("agents", {})
        defaults = agents.get("defaults", {})
        model_cfg = defaults.get("model", "")
        if isinstance(model_cfg, dict):
            default_model = model_cfg.get("primary", "")
        else:
            default_model = model_cfg if isinstance(model_cfg, str) else ""
        providers = list(cfg.get("models", {}).get("providers", {}).keys())
        auth_profiles = list(auth.get("profiles", {}).keys()) if auth.get("profiles") else []
        has_api_key = bool(providers or auth_profiles)

        port = cfg.get("gateway", {}).get("port", 18789)
        dashboard_url = f"http://{host}:{port}"

        # 辅助函数：脱敏
        def _mask_key(key):
            if not key or len(key) < 10:
                return "***" if key else ""
            return key[:5] + "*****" + key[-5:]

        # QQ Bot 状态
        qqbot_cfg_data = cfg.get("channels", {}).get("qqbot", {})
        qqbot_bound = bool(qqbot_cfg_data.get("appId") and qqbot_cfg_data.get("clientSecret"))
        qqbot_enabled = qqbot_cfg_data.get("enabled", False) if qqbot_bound else False

        model_config = {"default_model": default_model, "providers": []}
        auth_profiles_dict = auth.get("profiles", {}) or {}
        def _resolve_api_key(profile_name, p):
            # 优先 models.providers[].apiKey；网关启动时常把 Key 迁移到 auth-profiles，需兜底
            k = (p.get("apiKey", "") or "")
            if k:
                return k
            prof = auth_profiles_dict.get(f"{profile_name}:default") or auth_profiles_dict.get(profile_name) or {}
            return prof.get("apiKey", "") or ""
        for name, p in cfg.get("models", {}).get("providers", {}).items():
            api_key = _resolve_api_key(name, p)
            model_config["providers"].append({
                "name": name, "base_url": p.get("baseUrl", ""),
                "has_key": bool(api_key), "api_key_masked": _mask_key(api_key),
                "models": [m.get("id", "") for m in p.get("models", [])],
            })

        # Gateway Token（用于登录控制台）
        gateway_token = cfg.get("gateway", {}).get("auth", {}).get("token", "")

        result = {
            "installed": bool(version and version != "unknown"),
            "version": version,
            "gateway_running": gw_running,
            "health_ok": health_ok,
            "dashboard_url": dashboard_url,
            "port": port,
            "gateway_token": gateway_token,
            "wechat_bound": wechat_bound,
            "qqbot_bound": qqbot_bound,
            "qqbot_enabled": qqbot_enabled,
            "default_model": default_model,
            "has_api_key": has_api_key,
            "providers": providers,
            "auth_profiles": auth_profiles,
            "model_config": model_config,
        }
        _status_cache[cache_key] = {'data': result, 'time': now}
        return result
    except Exception as e:
        default_result["error"] = str(e)
        return default_result


def get_wechat_status():
    """获取微信绑定详细状态"""
    ch_out, _, _ = _run_cli(["channels", "list"], timeout=10)
    wechat_lines = [l for l in ch_out.split("\n") if "weixin" in l.lower() or "wechat" in l.lower()]
    configured = any("configured" in l for l in wechat_lines)
    enabled = any("enabled" in l for l in wechat_lines)

    # 检查是否已有绑定记录
    cfg = _load_openclaw_json()
    plugins = cfg.get("plugins", {})
    weixin_cfg = plugins.get("entries", {}).get("openclaw-weixin", {})

    return {
        "installed": True,
        "configured": configured,
        "enabled": enabled,
        "bound": configured and enabled,
        "detail": wechat_lines,
        "plugin_config": weixin_cfg,
    }


def configure_model(provider, api_key, model_id=None, base_url=None):
    """配置 AI 模型：写入 openclaw.json，支持多服务商各自存 Key
    - 若 api_key 为空但 provider 已有密钥，则保留旧密钥
    - 若 model_id 为空，尝试用已有模型或默认值
    """
    if not provider:
        return False, "缺少必要参数: provider"

    cfg = _load_openclaw_json()

    # 已有 provider 配置
    existing = cfg.get("models", {}).get("providers", {}).get(provider, {})

    # API Key：空则保留已有的
    if not api_key:
        api_key = existing.get("apiKey", "")
        if not api_key:
            return False, "缺少必要参数: api_key（该服务商尚无已保存的密钥，请提供）"

    # 设置 providers 的默认 baseUrl
    provider_bases = {
        "deepseek": "https://api.deepseek.com/v1",
        "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "openai": "https://api.openai.com/v1",
        "openrouter": "https://openrouter.ai/api/v1",
        "siliconflow": "https://api.siliconflow.cn/v1",
    }

    if not base_url:
        base_url = provider_bases.get(provider, "")

    if not model_id:
        model_defaults = {
            "deepseek": "deepseek-chat",
            "dashscope": "qwen-plus",
            "qwen": "qwen-plus",
            "openai": "gpt-4o-mini",
            "openrouter": "openai/gpt-4o-mini",
            "siliconflow": "Qwen/Qwen2.5-7B-Instruct",
        }
        # 优先用已有模型列表的第一个，否则用默认值
        existing_models = existing.get("models", [])
        if existing_models:
            model_id = existing_models[0].get("id", model_defaults.get(provider, provider))
        else:
            model_id = model_defaults.get(provider, provider)

    # 切换前自检：模型必须能正确发起工具调用，否则拒绝（失败不留半写入状态）
    from api.model_guard import validate_model
    candidate = {
        'baseUrl': existing.get('baseUrl') or base_url,
        'apiKey': api_key,
    }
    ok, reason = validate_model(candidate, model_id)
    if not ok:
        return False, "拒绝切换 %s/%s：%s；当前配置保持不变" % (provider, model_id, reason)

    # 写入 auth-profiles.json
    auth = _load_auth_profiles()
    if "profiles" not in auth:
        auth["profiles"] = {}
    profile_id = f"{provider}:default"
    auth["profiles"][profile_id] = {
        "provider": provider,
        "mode": "api_key",
        "apiKey": api_key,
    }
    # 设置默认顺序
    if "order" not in auth:
        auth["order"] = {}
    auth["order"][provider] = [profile_id]
    _save_auth_profiles(auth)

    # 写入 openclaw.json — models.providers
    if "models" not in cfg:
        cfg["models"] = {}
    if "providers" not in cfg["models"]:
        cfg["models"]["providers"] = {}
    cfg["models"]["mode"] = "merge"

    provider_cfg = {
        "baseUrl": existing.get("baseUrl") or base_url,
        "api": "openai-completions",
        "apiKey": api_key,
        "models": [{"id": model_id, "name": f"{provider}/{model_id}",
                     "input": ["text"], "contextWindow": 65536, "maxTokens": 8192}],
    }
    cfg["models"]["providers"][provider] = provider_cfg

    # 设置默认模型
    if "agents" not in cfg:
        cfg["agents"] = {}
    if "defaults" not in cfg["agents"]:
        cfg["agents"]["defaults"] = {}
    cfg["agents"]["defaults"]["model"] = f"{provider}/{model_id}"

    # Gateway 配置
    if "gateway" not in cfg:
        cfg["gateway"] = {}
    cfg["gateway"]["mode"] = "local"
    cfg["gateway"]["port"] = cfg.get("gateway", {}).get("port", 18789)
    cfg["gateway"]["bind"] = "lan"

    _save_openclaw_json(cfg)

    return True, f"模型 {provider}/{model_id} 配置成功"


def get_model_config():
    """获取当前模型配置（隐藏 API Key 完整值，只返回脱敏版本）"""
    cfg = _load_openclaw_json()
    providers = cfg.get("models", {}).get("providers", {})
    defaults = cfg.get("agents", {}).get("defaults", {})
    model_cfg = defaults.get("model", "")
    if isinstance(model_cfg, dict):
        default_model = model_cfg.get("primary", "")
    else:
        default_model = model_cfg if isinstance(model_cfg, str) else ""

    def mask_key(key):
        """脱敏：前5后5，中间替换为 *****"""
        if not key or len(key) < 10:
            return "***" if key else ""
        return key[:5] + "*****" + key[-5:]

    result = {"default_model": default_model, "providers": []}
    for name, p in providers.items():
        api_key = p.get("apiKey", "")
        result["providers"].append({
            "name": name,
            "base_url": p.get("baseUrl", ""),
            "has_key": bool(api_key),
            "api_key_masked": mask_key(api_key),
            "models": [m.get("id", "") for m in p.get("models", [])],
        })
    return result


def gateway_control(action: str):
    """控制 Gateway: start/stop/restart（轮询替代硬编码 sleep）"""
    valid = {"start", "stop", "restart"}
    if action not in valid:
        return False, f"无效操作: {action}"

    if action == "start":
        rc = subprocess.run(["systemctl", "start", "openclaw-gateway"], capture_output=True, timeout=10).returncode
        if rc != 0:
            out, err, _ = _run_cli(["gateway", "start"], timeout=15)
            if err and "already running" not in err.lower():
                return False, f"启动失败: {err}"
        # 轮询等待（最多 5 秒）
        for _ in range(10):
            time.sleep(0.5)
            r = subprocess.run(['pgrep', '-f', 'openclaw-gateway'], capture_output=True, text=True, timeout=2)
            if r.returncode == 0 and r.stdout.strip():
                return True, "Gateway 启动成功"
        return True, "Gateway 启动中（请等待 5-10 秒）"

    elif action == "stop":
        rc = subprocess.run(["systemctl", "stop", "openclaw-gateway"], capture_output=True, timeout=10).returncode
        if rc != 0:
            _run_cli(["gateway", "stop"], timeout=10)
        return True, "Gateway 已停止"

    elif action == "restart":
        rc = subprocess.run(["systemctl", "restart", "openclaw-gateway"], capture_output=True, timeout=10).returncode
        if rc != 0:
            gateway_control("stop")
            time.sleep(1)
            return gateway_control("start")
        time.sleep(1)
        return True, "Gateway 重启成功"


def get_qr_code():
    """获取微信绑定指令 — 二维码只能通过终端交互生成，此处返回终端命令"""
    # channels login 是交互式 TUI，无法在后台 API 中运行
    # 直接返回终端命令供用户手动执行
    cmd = "openclaw channels login --channel openclaw-weixin"
    return {
        "success": True,
        "interactive": True,
        "command": cmd,
        "full_cmd": f"source ~/.nvm/nvm.sh && {cmd}",
        "output": "",
        "error": "",
        "note": "该操作需要在终端中交互执行（显示二维码）。请 SSH 到服务器，粘贴上述命令，然后扫描二维码。",
    }


def unbind_wechat():
    """解绑微信"""
    out, _, _ = _run_cli(["channels", "logout", "--channel", "openclaw-weixin"], timeout=10)
    return {"success": True, "msg": "微信已解绑，可重新扫码绑定"}


def send_test(message="Hello from OpenClaw!"):
    """发送测试消息"""
    out, err, rc = _run_cli(["message", "send", message], timeout=30)
    return {
        "success": rc == 0,
        "output": out,
        "error": err,
    }


def _parse_agent_output(out):
    """从 openclaw agent --json 输出中提取文本。CLI 常在前方打印日志行。"""
    import json as _json
    data = None
    try:
        data = _json.loads(out)
    except Exception:
        try:
            data = _json.loads(out[out.index("{"):])
        except Exception:
            data = None
    if data is None:
        return out.strip() if out.strip() else ""
    if data.get("status") not in ("ok", "completed", None):
        return ""
    payloads = data.get("payloads")
    if not payloads and isinstance(data.get("result"), dict):
        payloads = data["result"].get("payloads")
    text = "\n".join([str(p.get("text", "")) for p in (payloads or []) if isinstance(p, dict)]).strip()
    if not text:
        text = str(data.get("finalAssistantVisibleText") or
                   data.get("finalAssistantRawText") or "").strip()
    return text


def ask_ai(prompt, timeout=180, session_key="agent:main:legal-evidence", model=None):
    """一次性向 AI 提问并取回文本回复（维权助手的证据梳理/文书生成用）。

    实现：直接 HTTP 调用模型 OpenAI 兼容 API（不走 OpenClaw CLI）。
    原因：从 Python 进程 subprocess 启动 openclaw agent 会触发 embedded 本地
    推理导致长时间卡住，而直接 HTTP 调用秒级返回且稳定。
    """
    import json as _json
    import urllib.request
    if not prompt or not prompt.strip():
        return {"success": False, "text": "", "error": "prompt 为空"}

    try:
        with open(OPENCLAW_JSON) as _f:
            cfg = _json.load(_f)
    except Exception as e:
        return {"success": False, "text": "", "error": "读取配置失败: %s" % e}

    # 解析 provider/model
    full = model or cfg.get("agents", {}).get("defaults", {}).get("model", "")
    provider, model_id = None, None
    if "/" in full:
        provider, model_id = full.split("/", 1)
    pcfg = cfg.get("models", {}).get("providers", {}).get(provider, {})
    base_url = pcfg.get("baseUrl", "")
    api_key = pcfg.get("apiKey", "")
    # 用 provider 里定义的真实模型 id（name 可能是别名）
    for m in pcfg.get("models", []):
        if m.get("id") == model_id or m.get("name") == full:
            model_id = m.get("id", model_id)
            break
    if not base_url or not api_key:
        return {"success": False, "text": "", "error": "模型 provider 未配置: %s" % full}

    url = base_url.rstrip("/") + "/chat/completions"
    body = _json.dumps({
        "model": model_id,
        "messages": [
            {"role": "system", "content": "你是劳动维权助手，回答简洁专业，使用中文。"},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 4096,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=min(timeout, 120)) as resp:
            data = _json.loads(resp.read().decode("utf-8", "replace"))
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
        if not text:
            text = str((data.get("choices") or [{}])[0].get("message", {}).get("reasoning_content", "")).strip()
        if not text:
            return {"success": False, "text": "", "error": "模型返回内容为空"}
        return {"success": True, "text": text, "error": ""}
    except Exception as e:
        return {"success": False, "text": "", "error": str(e)[:300]}


def install_deps_check():
    """检查并安装缺失的依赖"""
    issues = []

    # 使用 nvm 路径检查 Node.js
    nvm_versions = os.path.expanduser("~/.nvm/versions/node")
    node_found = False
    if os.path.isdir(nvm_versions):
        for ver in os.listdir(nvm_versions):
            node_bin = os.path.join(nvm_versions, ver, "bin", "node")
            if os.path.isfile(node_bin):
                try:
                    r = subprocess.run([node_bin, "--version"], capture_output=True, text=True, timeout=5)
                    if r.returncode == 0:
                        node_found = True
                        break
                except Exception:
                    import traceback; traceback.print_exc()
                    pass
    if not node_found:
        try:
            r = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                node_found = True
        except Exception:
            import traceback; traceback.print_exc()
            pass
    if not node_found:
        issues.append("Node.js 未找到（请确保 nvm 已安装）")

    # 检查 openclaw
    if not _find_openclaw_bin():
        issues.append("openclaw 未安装（请运行: npm install -g openclaw）")

    return {
        "ok": len(issues) == 0,
        "issues": issues,
    }


def get_install_log():
    """获取 OpenClaw 日志"""
    log_files = [
        "/tmp/openclaw/openclaw-*.log",
        os.path.expanduser("~/.openclaw/logs/*.log"),
    ]
    lines = []
    import glob as _glob
    for pat in log_files:
        for f in sorted(_glob.glob(pat))[-3:]:  # 最近 3 个
            try:
                with open(f, 'r') as fh:
                    content = fh.read()
                lines.append(f"=== {os.path.basename(f)} ===\n{content[-4096:]}")
            except Exception:
                import traceback; traceback.print_exc()
                pass
    return "\n\n".join(lines) if lines else "暂无日志"


def reset_config():
    """重置 OpenClaw 配置"""
    import shutil
    backup_dir = os.path.expanduser("~/.openclaw.backup")
    src_dir = os.path.expanduser("~/.openclaw")
    if os.path.exists(src_dir):
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        dest = f"{backup_dir}_{timestamp}"
        shutil.move(src_dir, dest)
        return True, f"配置已备份至 {dest}"
    return True, "无需重置"


def get_qqbot_status():
    """获取 QQ Bot 绑定状态"""
    cfg = _load_openclaw_json()
    channels_cfg = cfg.get("channels", {})
    qqbot_cfg = channels_cfg.get("qqbot", {})

    # 检查是否已配置
    configured = bool(qqbot_cfg.get("appId") and qqbot_cfg.get("clientSecret"))
    enabled = qqbot_cfg.get("enabled", False) if configured else False

    return {
        "installed": True,
        "configured": configured,
        "enabled": enabled,
        "bound": configured and enabled,
        "app_id": qqbot_cfg.get("appId", ""),
        "client_secret_masked": "*****" if qqbot_cfg.get("clientSecret") else "",
        "config": {k: v for k, v in qqbot_cfg.items() if k not in ("clientSecret",)} if qqbot_cfg else {},
    }


def configure_qqbot(app_id, client_secret):
    """配置 QQ Bot：写入 openclaw.json channels.qqbot
    使用 openclaw CLI 添加渠道账号
    """
    if not app_id:
        return False, "缺少 AppID"
    if not client_secret:
        return False, "缺少 AppSecret"

    cfg = _load_openclaw_json()
    if "channels" not in cfg:
        cfg["channels"] = {}

    # 写入 QQ Bot 配置
    cfg["channels"]["qqbot"] = {
        "enabled": True,
        "appId": app_id,
        "clientSecret": client_secret,
    }
    _save_openclaw_json(cfg)

    # 使用 CLI 添加渠道账号
    token = f"{app_id}:{client_secret}"
    out, err, rc = _run_cli(
        ["channels", "add", "--channel", "qqbot", "--token", token],
        timeout=30
    )
    if rc != 0 and "already configured" not in err.lower() and "already exists" not in err.lower():
        # 如果 CLI 添加失败但配置已写入，返回警告
        return True, f"配置已保存，但 CLI 添加返回: {err or out}"

    return True, "QQ Bot 配置成功"


def unbind_qqbot():
    """解绑 QQ Bot"""
    out, _, _ = _run_cli(["channels", "logout", "--channel", "qqbot"], timeout=10)

    # 同时清除配置
    cfg = _load_openclaw_json()
    if "channels" in cfg and "qqbot" in cfg["channels"]:
        del cfg["channels"]["qqbot"]
        _save_openclaw_json(cfg)

    return {"success": True, "msg": "QQ Bot 已解绑"}


# 免费模型清单持久化文件（与 openclaw.json 同目录，升级不会覆盖）
FREE_MODELS_FILE = os.path.expanduser("~/.openclaw/free_models.json")

# 默认种子（首次运行时写入文件，之后以文件为准，可随意增删）
_DEFAULT_FREE_PROVIDERS = [
    {
        "name": "openrouter-free",
        "label": "OpenRouter 免费模型",
        "desc": "注册 OpenRouter 即可免费使用多个模型（无需绑卡）",
        "url": "https://openrouter.ai/keys",
        "models": [
            {"id": "tencent/hy3:free", "name": "腾讯 Hy3 (免费)", "note": "免费"},
            {"id": "google/gemini-2.5-flash-lite:free", "name": "Gemini 2.5 Flash Lite (免费)", "note": "Google 免费模型"},
            {"id": "meta-llama/llama-4-scout:free", "name": "Llama 4 Scout (免费)", "note": "Meta 免费模型"},
        ],
        "base_url": "https://openrouter.ai/api/v1",
        "api": "openai-completions",
    },
]


def _load_free_models_file():
    """读取免费模型清单；文件不存在则用默认种子初始化并落盘"""
    if os.path.exists(FREE_MODELS_FILE):
        try:
            with open(FREE_MODELS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict) and "free_providers" in data:
                return data
        except Exception:
            pass
    # 初始化默认文件
    data = {"free_providers": _DEFAULT_FREE_PROVIDERS}
    try:
        _save_free_models_file(data)
    except Exception:
        pass
    return data


def _save_free_models_file(data):
    os.makedirs(os.path.dirname(FREE_MODELS_FILE), exist_ok=True)
    tmp = FREE_MODELS_FILE + ".tmp"
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, FREE_MODELS_FILE)


def _normalize_free_model(m, vendor_site_fallback=""):
    """补全单个模型的展示字段，兼容旧版同步数据（仅有 id/name/note）"""
    mid = m.get("id", "")
    if not mid:
        return m
    # 出品方中文名
    if not m.get("vendor"):
        vendor_raw = mid.split("/")[0] if "/" in mid else ""
        vendor_map = {
            "tencent": "腾讯", "google": "Google", "meta-llama": "Meta",
            "deepseek": "深度求索", "qwen": "通义千问", "mistral": "Mistral",
            "openai": "OpenAI", "anthropic": "Anthropic", "nvidia": "NVIDIA",
            "moonshot": "Moonshot", "z-ai": "零一万物", "minimax": "MiniMax",
            "glm": "智谱GLM", "stepfun": "阶跃星辰", "siliconflow": "SiliconFlow",
            "x-ai": "xAI", "perplexity": "Perplexity", "cohere": "Cohere",
            "huggingfaceh4": "HuggingFace", "01ai": "零一万物",
        }
        m["vendor"] = vendor_map.get(vendor_raw.lower(), vendor_raw.title() or "未知")
    if not m.get("vendor_raw"):
        m["vendor_raw"] = mid.split("/")[0] if "/" in mid else ""
    if not m.get("vendor_site"):
        m["vendor_site"] = vendor_site_fallback
    if not m.get("types"):
        m["types"] = "文本"
    if not m.get("description"):
        m["description"] = m.get("note", "")
    if not m.get("model_page"):
        m["model_page"] = "https://openrouter.ai/" + mid
    return m


def get_free_models():
    """获取可用的免费模型信息（仅读取本地缓存 JSON，不执行任何耗时 CLI 查询）

    耗时的 OpenRouter 同步与 promo 查询仅在「从 OpenRouter 同步」时执行，
    结果写入 OPENROUTER_FREE_FILE，此处只负责读取，保证刷新列表秒开。
    """
    data = _load_free_models_file()
    # 归一化每个模型的展示字段，兼容旧版数据（仅有 id/name/note），
    # 并做一次 id 去重（保留首个），清理历史重复/空 id 项（P2）
    providers = data.get("free_providers", [])
    for p in providers:
        site = p.get("url", "")
        seen = set()
        deduped = []
        for mm in p.get("models", []):
            mid = mm.get("id", "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            deduped.append(_normalize_free_model(mm, site))
        p["models"] = deduped
    return {
        "promos": data.get("promos", []),
        "free_providers": providers,
    }


def add_free_model(provider_name, model):
    """向指定服务商追加/更新一个免费模型。model: {id,name,note}"""
    if not provider_name or not isinstance(model, dict) or not model.get("id"):
        return False, "参数不完整（需要 provider 与 model.id）"
    data = _load_free_models_file()
    prov = None
    for p in data.get("free_providers", []):
        if p.get("name") == provider_name:
            prov = p
            break
    if prov is None:
        return False, "未找到服务商「%s」" % provider_name
    models = prov.setdefault("models", [])
    for m in models:
        if m.get("id") == model.get("id"):
            m.update(model)
            _save_free_models_file(data)
            return True, "已更新模型 %s" % model.get("id")
    models.append(model)
    _save_free_models_file(data)
    return True, "已添加模型 %s" % model.get("id")


def delete_free_model(provider_name, model_id):
    """从指定服务商删除一个免费模型"""
    if not provider_name or not model_id:
        return False, "参数不完整"
    data = _load_free_models_file()
    for p in data.get("free_providers", []):
        if p.get("name") == provider_name:
            before = len(p.get("models", []))
            p["models"] = [m for m in p.get("models", []) if m.get("id") != model_id]
            if len(p["models"]) == before:
                return False, "未找到模型 %s" % model_id
            _save_free_models_file(data)
            return True, "已删除模型 %s" % model_id
    return False, "未找到服务商「%s」" % provider_name


def sync_openrouter_free_models():
    """从 OpenRouter 公开 API 拉取免费（定价=0）模型并合并进清单"""
    try:
        import ssl, urllib.request
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/models",
            headers={"User-Agent": "openclaw-panel"})
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            remote = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return False, "拉取 OpenRouter 模型失败：%s" % e

    free = []
    for m in remote.get("data", []):
        pricing = m.get("pricing", {})
        try:
            if float(pricing.get("prompt", "1")) != 0 or float(pricing.get("completion", "1")) != 0:
                continue
        except Exception:
            continue
        mid = m.get("id", "")
        if not mid:
            continue
        # 提取丰富字段用于表格展示
        api_name = (m.get("name") or "").strip()
        short = mid.split("/")[-1] if "/" in mid else mid
        disp_name = api_name if api_name else short

        # 出品方：取 id 的首段（如 tencent/hy3:free → Tencent）
        vendor_raw = mid.split("/")[0] if "/" in mid else ""
        # 美化出品方名称
        vendor_map = {
            "tencent": "腾讯", "google": "Google", "meta-llama": "Meta",
            "deepseek": "深度求索", "qwen": "通义千问", "mistral": "Mistral",
            "openai": "OpenAI", "anthropic": "Anthropic", "nvidia": "NVIDIA",
            "inflection": "Inflection", "intel": "Intel", "sao01k": "Sao01K",
            "cognitive-processings": "CogniScale", "moonshot": "Moonshot",
            "z-ai": "零一万物", "liquid": "Liquid AI", "huggingfaceh4": "HuggingFace",
            "gryphe": "Gryphe", "ai21": "AI21", "cohere": "Cohere",
            "perplexity": "Perplexity", "x-ai": "xAI", "amazon": "Amazon",
            "ibm": "IBM", "databricks": "Databricks", "fireworks": "Fireworks",
            "togethercomputer": "Together AI", "writer": "Writer",
            "nousresearch": "Nous Research", "fuzzysearch": "FuzzySearch",
            "promeai": "PromeAI", "alibaba": "阿里", "bayago": "Bayago",
            "chutes": "Chutes", "viratx": "ViraTX", "kolper": "Kolper",
            "prithvidml": "PrithviML", "mancer": "Mancer", "arcee": "Arcee",
            "medialab": "MediaLab", "gptomepaper": "GPTOmePaper",
            "deepnlp": "DeepNLP", "ciayn": "Ciayn", "tngtech": "TNG Tech",
            "sonnetteam": "Sonnet Team", "helixon": "Helixon",
            "sentience": "Sentience", "rivermatrix": "RiverMatrix",
            "kalke": "Kalke", "kagami": "Kagami", "aiprint": "AiPrint",
            "neversleep": "NeverSleep", "novelcore": "NovelCore",
            "railbird": "Railbird", "paulovsm": "Paulo VSM",
            "siliconflow": "SiliconFlow", "theblufx": "TheBluFX",
            "chatgppturbo": "ChatGPT Turbo", "openbmb": "OpenBMB",
            "inceptionlabs": "Inception Labs", "minimax": "MiniMax",
            "glm": "智谱GLM", "stepfun": "阶跃星辰", "moonshotai": "Moonshot AI",
            "01ai": "零一万物", "zai": "智谱",
        }
        vendor = vendor_map.get(vendor_raw.lower(), vendor_raw.title()) if vendor_raw else "未知"

        # 出品方官网链接映射
        vendor_site_map = {
            "tencent": "https://cloud.tencent.com/product/hunyuan",
            "google": "https://ai.google.dev/",
            "meta-llama": "https://www.llama.com/",
            "deepseek": "https://www.deepseek.com/",
            "qwen": "https://qwen.ai/",
            "mistral": "https://mistral.ai/",
            "openai": "https://openai.com/",
            "anthropic": "https://www.anthropic.com/",
            "nvidia": "https://www.nvidia.com/en-us/ai/",
            "moonshot": "https://www.moonshot.cn/",
            "z-ai": "https://www.01.ai/",
            "minimax": "https://www.minimax.io/",
            "glm": "https://chatglm.cn/",
            "stepfun": "https://www.stepfun.com/",
            "siliconflow": "https://siliconflow.cn/",
            "x-ai": "https://x.ai/",
            "perplexity": "https://www.perplexity.ai/",
            "cohere": "https://cohere.com/",
            "huggingfaceh4": "https://huggingface.co/",
            "01ai": "https://www.01.ai/",
        }
        vendor_site = vendor_site_map.get(vendor_raw.lower(), "")

        # 可用类型：从 OpenRouter 的 architecture.input_modalities / output_modalities 推断
        arch = m.get("architecture", {}) if isinstance(m.get("architecture"), dict) else {}
        input_mod = arch.get("input_modalities", []) or []
        output_mod = arch.get("output_modalities", []) or []

        type_parts = []
        if "image" in input_mod:
            type_parts.append("图片输入")
        if "audio" in input_mod:
            type_parts.append("音频输入")
        if "video" in input_mod:
            type_parts.append("视频输入")
        if "text" in input_mod or "text" in output_mod:
            type_parts.append("文本")
        # 推理能力：根据 id / name 关键字判断
        if any(k in (mid + " " + api_name).lower() for k in ["reasoning", "think", "r1", "-nano", "deepseek-r1", "qwq", "o1", "o3", "o4"]):
            type_parts.append("推理")
        # 去重保序
        seen = set()
        type_parts = [x for x in type_parts if not (x in seen or seen.add(x))]
        if not type_parts:
            type_parts.append("文本")

        # 模型页面地址（OpenRouter 模型详情页）
        model_page = "https://openrouter.ai/" + mid

        free.append({
            "id": mid,
            "name": disp_name,
            "note": api_name or "OpenRouter 免费",
            "vendor": vendor,              # 出品方（中文）
            "vendor_raw": vendor_raw,      # 原始出品方标识
            "vendor_site": vendor_site,    # 出品方官网
            "types": ", ".join(type_parts), # 可用类型
            "context_length": m.get("context_length", 0),  # 上下文长度
            "description": m.get("description", ""),  # 模型介绍
            "model_page": model_page,      # 模型页面地址
        })

    if not free:
        return False, "未找到免费模型（可能网络受限或解析失败）"

    data = _load_free_models_file()
    prov = None
    for p in data.get("free_providers", []):
        if p.get("name") == "openrouter-free":
            prov = p
            break
    if prov is None:
        data.setdefault("free_providers", []).append({
            "name": "openrouter-free", "label": "OpenRouter 免费模型",
            "desc": "注册 OpenRouter 即可免费使用多个模型（无需绑卡）",
            "url": "https://openrouter.ai/keys",
            "base_url": "https://openrouter.ai/api/v1", "api": "openai-completions",
            "models": free,
        })
    else:
        existing = {m.get("id") for m in prov.get("models", [])}
        added = 0
        for m in free:
            if m["id"] not in existing:
                prov.setdefault("models", []).append(m)
                added += 1

    # 同步硅基流动（SiliconFlow）免费模型，作为独立的免费服务商
    sf_added = _sync_siliconflow_into_data(data)
    added += sf_added

    # 顺带同步一次官方 promo 活动列表（仅在此处耗时查询，刷新列表不再查）
    try:
        out, err, rc = _run_cli(["promos", "list"], timeout=10)
        promos = []
        if rc == 0 and out:
            for line in out.split("\n"):
                line = line.strip()
                if not line or line.startswith("OpenClaw"):
                    continue
                claim_match = re.search(r"(openclaw promos claim \S+)", line)
                cmd = claim_match.group(1) if claim_match else ""
                promos.append({
                    "desc": line.split(" — ")[0] if " — " in line else line,
                    "claim_cmd": cmd,
                })
        data["promos"] = promos
    except Exception:
        # promo 查询失败不影响模型同步结果
        pass

    _save_free_models_file(data)
    return True, "已从 OpenRouter 同步 %d 个免费模型（新增 %d），硅基流动新增 %d" % (len(free), added - sf_added, sf_added)


def _sync_siliconflow_into_data(data):
    """将硅基流动（SiliconFlow）免费模型合并进免费清单，返回新增数量

    硅基流动模型 ID 形如 "Qwen/Qwen2.5-7B-Instruct"，通过其 /v1/models 接口
    查询免费模型；查询失败时回退到内置的知名免费模型种子。
    """
    try:
        import ssl, urllib.request
        req = urllib.request.Request(
            "https://api.siliconflow.cn/v1/models",
            headers={"User-Agent": "openclaw-panel"})
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            remote = json.loads(resp.read().decode("utf-8"))
        models_raw = remote.get("data", []) if isinstance(remote, dict) else remote
        sf_models = []
        for m in models_raw:
            mid = m.get("id", "")
            if not mid:
                continue
            # 硅基流动免费模型：description 含「免费」或 price 为 0
            price = (m.get("price") or {})
            is_free = False
            try:
                if price.get("input") is not None and float(price.get("input")) == 0:
                    is_free = True
            except Exception:
                pass
            if not is_free and "免费" not in str(m.get("description", "")):
                # 保守起见，只收录名称含免费或价格明确为 0 的
                if "free" not in mid.lower():
                    continue
            sf_models.append({
                "id": mid,
                "name": mid.split("/")[-1] if "/" in mid else mid,
                "note": m.get("description") or "硅基流动免费模型",
                "vendor": "SiliconFlow",
                "vendor_raw": "siliconflow",
                "vendor_site": "https://cloud.siliconflow.cn/",
                "types": "文本",
                "description": m.get("description") or "硅基流动提供的免费模型（OpenAI 兼容）",
                "model_page": "https://cloud.siliconflow.cn/models",
            })
    except Exception:
        # 接口不可达时回退到内置免费种子
        sf_models = [
            {"id": "Qwen/Qwen2.5-7B-Instruct", "name": "Qwen2.5-7B-Instruct",
             "note": "通义千问 2.5 7B 指令模型", "vendor": "SiliconFlow",
             "vendor_raw": "siliconflow", "vendor_site": "https://cloud.siliconflow.cn/",
             "types": "文本", "description": "阿里通义千问 Qwen2.5-7B 指令微调版，硅基流动免费额度可用",
             "model_page": "https://cloud.siliconflow.cn/models"},
            {"id": "deepseek-ai/DeepSeek-V2.5", "name": "DeepSeek-V2.5",
             "note": "深度求索 V2.5", "vendor": "SiliconFlow",
             "vendor_raw": "siliconflow", "vendor_site": "https://cloud.siliconflow.cn/",
             "types": "文本", "description": "深度求索 DeepSeek-V2.5 混合专家模型，硅基流动免费额度可用",
             "model_page": "https://cloud.siliconflow.cn/models"},
            {"id": "Qwen/Qwen2-VL-7B-Instruct", "name": "Qwen2-VL-7B-Instruct",
             "note": "通义千问视觉语言模型", "vendor": "SiliconFlow",
             "vendor_raw": "siliconflow", "vendor_site": "https://cloud.siliconflow.cn/",
             "types": "图片输入、文本", "description": "阿里通义千问 Qwen2-VL 视觉语言模型，支持图片理解，硅基流动免费额度可用",
             "model_page": "https://cloud.siliconflow.cn/models"},
        ]

    prov = None
    for p in data.get("free_providers", []):
        if p.get("name") == "siliconflow-free":
            prov = p
            break
    if prov is None:
        data.setdefault("free_providers", []).append({
            "name": "siliconflow-free", "label": "硅基流动免费模型",
            "desc": "注册硅基流动即获免费额度，可调用多个开源模型（OpenAI 兼容）",
            "url": "https://cloud.siliconflow.cn/",
            "base_url": "https://api.siliconflow.cn/v1", "api": "openai-completions",
            "models": sf_models,
        })
        return len(sf_models)
    else:
        existing = {m.get("id") for m in prov.get("models", [])}
        added = 0
        for m in sf_models:
            if m["id"] not in existing:
                prov.setdefault("models", []).append(m)
                added += 1
        return added


def configure_free_model(provider_name, model_id, openrouter_key=""):
    """配置免费模型提供商（如 OpenRouter / 硅基流动 免费方案）

    参数:
        provider_name: 服务商标识，如 "openrouter" / "openrouter-free" / "siliconflow" / "siliconflow-free"
        model_id: 模型 ID，如 "tencent/hy3:free"（OpenRouter）或 "Qwen/Qwen2.5-7B-Instruct"（硅基流动）
        openrouter_key: 对应服务商的 API Key（免费注册即可获得，留空则复用已保存的）
    """
    # 前端免费模型统一使用 "<provider>-free" 作为标识，此处等价映射到真实 provider
    real_provider = provider_name.replace("-free", "") if provider_name.endswith("-free") else provider_name

    if real_provider == "openrouter":
        base_url = "https://openrouter.ai/api/v1"
        key = openrouter_key
        if not key:
            cfg = _load_openclaw_json()
            key = cfg.get("models", {}).get("providers", {}).get("openrouter", {}).get("apiKey", "")
        if not key:
            return False, "OpenRouter 免费模型仍需注册获取 API Key（免费，无需信用卡）。请访问 openrouter.ai/keys"
        return configure_model("openrouter", key, model_id, base_url)

    if real_provider == "siliconflow":
        base_url = "https://api.siliconflow.cn/v1"
        key = openrouter_key
        if not key:
            cfg = _load_openclaw_json()
            key = cfg.get("models", {}).get("providers", {}).get("siliconflow", {}).get("apiKey", "")
        if not key:
            return False, "硅基流动免费模型需注册获取 API Key（免费额度）。请访问 cloud.siliconflow.cn 获取"
        return configure_model("siliconflow", key, model_id, base_url)

    return False, f"未知的免费模型提供商: {provider_name}"
