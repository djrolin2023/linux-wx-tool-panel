/* ============================================================
   OpenClaw 小龙虾管理模块
   功能：状态监控 / AI模型配置 / 微信绑定 / Gateway控制
   ============================================================ */

var openclawLoaded = false;

// ── 各服务商 API Key 独立缓存（内存 + localStorage 持久化，刷新/重开标签页均保留）──
var providerApiKeys = {};
// 免费模型数据（供「模型 ID」下拉使用）
var freeModelsData = null;
// 启动时从 localStorage（优先）/sessionStorage 恢复 Key 缓存
(function hydrateApiKeys(){
  var restored = {};
  try {
    for(var i = localStorage.length - 1; i >= 0; i--){
      var k = localStorage.key(i);
      if(k && k.indexOf('ocKey_') === 0) restored[k.substring(6)] = localStorage.getItem(k);
    }
  } catch(e){}
  try {
    for(var j = sessionStorage.length - 1; j >= 0; j--){
      var sk = sessionStorage.key(j);
      if(sk && sk.indexOf('ocKey_') === 0 && !restored[sk.substring(6)]) restored[sk.substring(6)] = sessionStorage.getItem(sk);
    }
  } catch(e){}
  providerApiKeys = restored;
})();
// <provider>-free 与 <provider> 共用同一份 Key 缓存（如 openrouter-free→openrouter）
function realProviderKey(p){ return (p && p.endsWith('-free')) ? p.slice(0, -'-free'.length) : p; }
function cacheApiKey(provider, key){
  if(!key) return;
  var rk = realProviderKey(provider);
  providerApiKeys[rk] = key;
  try { localStorage.setItem('ocKey_' + rk, key); } catch(e){}
}
function getCachedApiKey(provider){
  var rk = realProviderKey(provider);
  if(providerApiKeys[rk]) return providerApiKeys[rk];
  try { return localStorage.getItem('ocKey_' + rk) || ''; } catch(e){ return ''; }
}
// ── 各服务商是否已配 Key（从后端脱敏数据获取）──
var providerHasSavedKey = {};
var providerKeyMasked = {};   // 各服务商已保存 Key 的脱敏值（如 sk-or-****1234）

// ── 默认模型 ID 映射 ──
var modelDefaults = {
  deepseek: 'deepseek-chat',
  dashscope: 'qwen-plus',
  openai: 'gpt-4o-mini',
  openrouter: 'openai/gpt-4o-mini',
  'openrouter-free': 'tencent/hy3:free',
  'siliconflow-free': 'Qwen/Qwen2.5-7B-Instruct'
};

// ── 服务商 Base URL 映射 ──
var providerBases = {
  deepseek: 'https://api.deepseek.com/v1',
  dashscope: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
  openai: 'https://api.openai.com/v1',
  openrouter: 'https://openrouter.ai/api/v1',
  'openrouter-free': 'https://openrouter.ai/api/v1',
  siliconflow: 'https://api.siliconflow.cn/v1',
  'siliconflow-free': 'https://api.siliconflow.cn/v1'
};

// ── 服务商 API Key 获取指引 ──
var providerHelpInfo = {
  deepseek: {
    name: 'DeepSeek',
    url: 'https://platform.deepseek.com/api_keys',
    steps: '注册登录 → 左侧「API Keys」→ 点击「创建 API Key」→ 复制以 <code>sk-</code> 开头的密钥',
    note: '新用户注册即送 500 万 tokens 免费额度，国内可直接访问'
  },
  dashscope: {
    name: '通义千问 (阿里云)',
    url: 'https://dashscope.console.aliyun.com/apiKey',
    steps: '登录阿里云账号 → 开通 DashScope 服务 → 点击「创建 API Key」→ 复制密钥',
    note: '新用户有 100 万 tokens 免费额度（qwen-plus），需实名认证'
  },
  openai: {
    name: 'OpenAI',
    url: 'https://platform.openai.com/api-keys',
    steps: '注册登录 → 左侧「API Keys」→ 「Create new secret key」→ 复制以 <code>sk-</code> 开头的密钥',
    note: '需要国际信用卡绑卡充值（最低 $5），国内访问可能需要代理'
  },
  openrouter: {
    name: 'OpenRouter',
    url: 'https://openrouter.ai/keys',
    steps: '注册登录 → 点击「Create Key」→ 复制密钥 → 可免费使用部分模型（如腾讯 Hy3）',
    note: '聚合平台，无需国际信用卡即可使用免费模型'
  },
  'openrouter-free': {
    name: 'OpenRouter 免费模型',
    url: 'https://openrouter.ai/keys',
    steps: '注册 OpenRouter 免费账号 → 获取 API Key → 填入下方即可免费使用 Hy3、Gemini 等模型',
    note: '完全免费！注册即用，无需绑卡。可选免费模型：Hy3 / Gemini Flash / Llama 4'
  },
  siliconflow: {
    name: '硅基流动 (SiliconFlow)',
    url: 'https://cloud.siliconflow.cn/account/ak',
    steps: '注册登录硅基流动 → 左侧「API密钥」→ 「新建API密钥」→ 复制密钥',
    note: '新用户注册即送免费额度，可调用 Qwen / DeepSeek 等多个开源模型（OpenAI 兼容）'
  },
  'siliconflow-free': {
    name: '硅基流动免费模型',
    url: 'https://cloud.siliconflow.cn/account/ak',
    steps: '注册硅基流动免费账号 → 获取 API Key → 填入下方即可免费使用 Qwen、DeepSeek 等模型',
    note: '完全免费！注册即送额度，无需绑卡。可选免费模型：Qwen2.5 / DeepSeek-V2.5 / Qwen2-VL'
  }
};

// ── 初始化 ──
function loadOpenclaw(){
  if(!openclawLoaded){
    openclawLoaded = true;
    loadOpenclawStatus();
    // 首次进入自动加载免费模型
    if(!freeModelsLoaded) loadFreeModels();
  }
}

// ── 加载完整状态（一次 API 返回 status + model_config）──
// 全局：当前正在使用的模型 ID（用于表格中标记"正在使用"）
var currentDefaultModel = '';

function loadOpenclawStatus(){
  var card = document.getElementById('openclawStatusCard');
  if(card) card.innerHTML = '<div class="empty-state">加载中...</div>';

  // 状态读取统一从面板快照 openclaw 表获取（get_status 结果）
  getJSON('/api/dashboard_snapshot?module=openclaw', function(d){
    if(!d||d.error){ if(card) card.innerHTML='<div class="empty-state" style="color:var(--danger)">加载失败</div>'; return; }
    currentDefaultModel = d.default_model || '';
    var _safe = function(name, fn){ try { fn(); } catch(err){ console.error('[openclaw] '+name+' 渲染失败:', err); if(card) card.innerHTML='<div class="empty-state" style="color:var(--danger)">'+name+' 渲染异常: '+esc((err&&err.message)||'')+'</div>'; } };
    _safe('状态卡片', function(){ renderStatusCard(d); });
    _safe('微信绑定', function(){ renderWechatBind(d); });
    _safe('QQ机器人', function(){ renderQqbotCard(d); });
    // 使用合并返回的 model_config（不再单独请求）
    if(d.model_config) _safe('模型信息', function(){ renderModelInfo(d.model_config); });
  }, function(e){
    if(card) card.innerHTML = '<div class="empty-state" style="color:var(--danger)">加载失败: ' + esc((e&&e.message)||'') + '</div>';
  });
}

// ── 渲染状态卡片 ──
function renderStatusCard(d){
  var card = document.getElementById('openclawStatusCard');
  if(!card) return;

  var gwColor = d.gateway_running ? 'var(--success)' : 'var(--danger)';
  var gwText = d.gateway_running ? '运行中' : '已停止';
  var gwIcon = d.gateway_running ? '&#x2705;' : '&#x274C;';

  var modelText = d.default_model || '未配置';
  var apiKeyStatus = d.has_api_key ? '&#x2705; 已配置' : '&#x26A0; 未配置';

  var wechatColor = d.wechat_bound ? 'var(--ok-text)' : 'var(--warn-text)';
  var wechatText = d.wechat_bound ? '&#x2705; 已绑定' : '&#x26A0; 未绑定';

  var qqbotColor = d.qqbot_bound ? 'var(--ok-text)' : 'var(--warn-text)';
  var qqbotText = d.qqbot_bound ? '&#x2705; 已绑定' : '&#x26A0; 未绑定';

  card.innerHTML =
    '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px">' +
      statusItem('Gateway', gwIcon + ' ' + gwText, gwColor, '端口 ' + (d.port||'--')) +
      statusItem('AI 模型', modelText, modelText !== '未配置' ? 'var(--ok-text)' : 'var(--warn-text)', apiKeyStatus) +
      statusItem('微信绑定', wechatText, wechatColor, 'ClawBot 插件') +
      statusItem('QQ 机器人', qqbotText, qqbotColor, 'QQ Bot 插件') +
      statusItem('版本', 'v' + (d.version||'--'), 'var(--text-muted)', d.health_ok ? '&#x2705; 健康' : '&#x26A0; 异常') +
    '</div>' +
    (d.gateway_token ? '<div style="margin-top:10px;padding:8px 12px;background:var(--bg-light);border-radius:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">' +
      '<span style="font-size:.75rem;color:var(--text-muted);white-space:nowrap">Gateway Token:</span>' +
      '<code style="font-size:.78rem;background:var(--bg-light);color:var(--text);border:1px solid var(--border);padding:3px 8px;border-radius:4px;word-break:break-all;flex:1;min-width:0">' + esc(d.gateway_token) + '</code>' +
      '<button type="button" class="btn btn-xs btn-default" onclick="copyGatewayToken(this)" style="white-space:nowrap;padding:2px 8px;font-size:.72rem">复制</button>' +
    '</div>' : '');

  // 更新 Dashboard 按钮
  var btn = document.getElementById('openclawDashboardBtn');
  if(btn) btn.disabled = !d.gateway_running;
}

function statusItem(title, value, color, sub){
  return '<div style="padding:8px 12px;background:var(--bg-light);border-radius:6px">' +
    '<div style="font-size:.7rem;color:var(--text-muted);margin-bottom:2px">' + esc(title) + '</div>' +
    '<div style="font-size:.9rem;font-weight:600;color:' + color + '">' + value + '</div>' +
    '<div style="font-size:.65rem;color:var(--text-muted);margin-top:2px">' + sub + '</div>' +
  '</div>';
}

// ── 渲染模型信息 ──
function renderModelInfo(d){
  var info = document.getElementById('currentModelInfo');
  if(!info) return;

  var providers = d.providers || [];
  // 刷新各服务商是否有已保存密钥的记录
  providerHasSavedKey = {};
  providerKeyMasked = {};
  providers.forEach(function(p){
    providerHasSavedKey[p.name] = p.has_key;
    if(p.api_key_masked) providerKeyMasked[p.name] = p.api_key_masked;
  });

  if(providers.length === 0){
    info.style.display = 'block';
    info.innerHTML = '<span style="color:var(--warn-text)">⚠ 尚未配置 AI 模型，请选择服务商并填入 API Key</span>';
    return;
  }

  info.style.display = 'block';
  var html = '<strong>已配置模型：</strong><br>';
  providers.forEach(function(p){
    html += '&nbsp;&nbsp;• <strong>' + esc(p.name) + '</strong> → ' + (p.models||[]).join(', ');
    if(p.api_key_masked){
      html += ' &nbsp;(🔑 <code style="font-size:.72rem">' + esc(p.api_key_masked) + '</code>)';
    } else if(p.has_key){
      html += ' &nbsp;(🔑 密钥已设)';
    } else {
      html += ' &nbsp;(⚠ 无密钥)';
    }
    html += '<br>';
  });
  if(d.default_model){
    html += '<strong>当前默认：</strong>' + esc(d.default_model);
  }
  info.innerHTML = html;

  // 根据 default_model 匹配服务商，自动选中下拉框
  if(providers.length > 0){
    var defaultModel = d.default_model || '';
    var matchProvider = '';
    // 解析 "provider/model_id" 格式，提取 provider
    var slashIdx = defaultModel.indexOf('/');
    if(slashIdx > 0){
      var resolvedProvider = defaultModel.substring(0, slashIdx);
      // 检查是否在已配置的 providers 中
      for(var i = 0; i < providers.length; i++){
        if(providers[i].name === resolvedProvider){
          matchProvider = resolvedProvider;
          break;
        }
      }
    }
    // 未匹配到则用第一个
    if(!matchProvider) matchProvider = providers[0].name;

    // 后台写回的 provider 通常是真实名（如 siliconflow/openrouter），
    // 若对应免费选项（-free）存在于下拉，则优先选中免费版，保持 UI 一致
    var provSel = document.getElementById('openclawProvider');
    var freeAlias = matchProvider + '-free';
    if(provSel){
      var hasFree = false;
      for(var oi = 0; oi < provSel.options.length; oi++){
        if(provSel.options[oi].value === freeAlias){ hasFree = true; break; }
      }
      if(hasFree) matchProvider = freeAlias;
    }

    var sel = provSel;
    if(sel) sel.value = matchProvider;

    // 填入默认模型 ID（根据服务商切换输入框/下拉）
    var pFirst = providers[0];
    var modelIdPart = '';
    if(slashIdx > 0){
      modelIdPart = defaultModel.substring(slashIdx + 1);
    } else if(pFirst.models && pFirst.models.length > 0){
      modelIdPart = pFirst.models[0];
    }
    applyProviderModelIdUI(matchProvider, modelIdPart);

    // API Key 输入框：如果有缓存则回填（刷新/切换后仍显示），否则显示脱敏提示
    var apiKeyInput = document.getElementById('openclawApiKey');
    if(apiKeyInput){
      var cachedKey = getCachedApiKey(matchProvider);
      if(cachedKey){
        apiKeyInput.value = cachedKey;
        apiKeyInput.placeholder = '';
      } else if(providerHasSavedKey[realProviderKey(matchProvider)]){
        apiKeyInput.value = '';
        apiKeyInput.placeholder = '已保存密钥（切换服务商后自动回填，或留空复用已有密钥）';
      } else {
        apiKeyInput.value = '';
        apiKeyInput.placeholder = '';
      }
    }

    // 触发指引更新
    onProviderChange();
  }
}

// ── 渲染微信绑定卡片 ──
function renderWechatBind(d){
  var card = document.getElementById('wechatBindCard');
  if(!card) return;

  if(d.wechat_bound){
    card.innerHTML =
      '<div style="background:var(--ok-bg);border:1px solid var(--ok-border);border-radius:6px;padding:12px">' +
        '<strong style="color:var(--ok-text)">&#x2705; 微信 ClawBot 已绑定</strong>' +
        '<div style="font-size:.78rem;color:var(--text-muted);margin-top:4px">' +
          '在手机微信中找到「微信 ClawBot」对话即可使用 AI 助手' +
        '</div>' +
        '<div style="margin-top:8px"><button type="button" class="btn btn-sm btn-danger" onclick="openclawUnbind()">解绑</button></div>' +
      '</div>';
  } else {
    card.innerHTML =
      '<div style="background:var(--warn-bg);border:1px solid var(--warn-border);border-radius:6px;padding:12px">' +
        '<strong style="color:var(--warn-text)">&#x26A0; 微信 ClawBot 未绑定</strong>' +
        '<div style="font-size:.78rem;color:var(--text-muted);margin-top:4px">' +
          '<strong>前提条件：</strong><br>' +
          '1. 手机微信版本 ≥ 8.0.70（iOS）或最新版 Android<br>' +
          '2. 在微信「我 → 设置 → 插件」中启用「微信 ClawBot」<br>' +
          '3. 完成上述步骤后，在此点击「生成绑定码」<br>' +
        '</div>' +
        '<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
          '<button type="button" class="btn btn-sm btn-primary" onclick="openclawBind()">&#x1F4F7; 生成绑定码</button>' +
          '<span style="font-size:.72rem;color:var(--text-muted)">或手动执行: <code>openclaw channels login --channel openclaw-weixin</code></span>' +
        '</div>' +
        '<div id="openclawBindResult" style="margin-top:8px"></div>' +
      '</div>';
  }
}

// ── Gateway 控制 ──
function openclawGateway(action){
  var btns = document.querySelectorAll('#openclawActions button');
  btns.forEach(function(b){ b.disabled = true; });

  fetch('/api/openclaw/gateway', {
    method: 'POST',
    headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'action=' + encodeURIComponent(action)
  })
  .then(function(r){ return r.json(); })
  .then(function(d){
    showAlert(d.msg || d.error || '操作完成', d.success ? 'success' : 'error');
    setTimeout(loadOpenclawStatus, 800);
  })
  .catch(function(e){
    showAlert('网络错误: ' + e, 'error');
    btns.forEach(function(b){ b.disabled = false; });
  })
  .finally(function(){
    setTimeout(function(){
      btns.forEach(function(b){ b.disabled = false; });
    }, 2000);
  });
}

// ── 复制 Gateway Token ──
function copyGatewayToken(btn){
  var code = btn.parentNode.querySelector('code');
  if(!code) return;
  var text = code.textContent;
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(function(){
      btn.textContent = '已复制';
      setTimeout(function(){ btn.textContent = '复制'; }, 2000);
    });
  } else {
    var ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    document.execCommand('copy'); document.body.removeChild(ta);
    btn.textContent = '已复制';
    setTimeout(function(){ btn.textContent = '复制'; }, 2000);
  }
}

// ── 模型配置 ──
function onProviderChange(){
  var sel = document.getElementById('openclawProvider');
  var mid = document.getElementById('openclawModelId');
  if(!sel || !mid) return;

  var provider = sel.value;

  // 免费模型：切换为下拉选择器
  applyProviderModelIdUI(provider);

  // 切换服务商时回填 API Key（openrouter-free 与 openrouter 共用同一份 Key）
  var apiKeyInput = document.getElementById('openclawApiKey');
  if(apiKeyInput){
    var rk = realProviderKey(provider);
    var cachedKey = getCachedApiKey(provider);
    if(cachedKey){
      // 缓存中有该服务商的 Key，自动填入（刷新/切换后仍显示）
      apiKeyInput.value = cachedKey;
      apiKeyInput.placeholder = '';
    } else if(providerHasSavedKey[rk]){
      // 后端有保存但前端没缓存（如清缓存后），提示无需重输
      apiKeyInput.value = '';
      apiKeyInput.placeholder = '已保存密钥（留空复用已有密钥）';
    } else {
      // 新服务商，清空输入
      apiKeyInput.value = '';
      apiKeyInput.placeholder = '';
    }
  }

  // 免费模型（*-free）：模型 ID 下拉从已刷新的免费模型自动加载
  if(provider && provider.endsWith('-free')){
    populateFreeModelSelect();
  }

  // 显示如何获取 API Key 的指引
  var helpDiv = document.getElementById('providerHelp');
  var helpContent = document.getElementById('providerHelpContent');
  if(!helpDiv || !helpContent) return;

  var info = providerHelpInfo[sel.value];
  if(info){
    helpDiv.style.display = 'block';
    helpContent.innerHTML =
      '<div style="margin-top:4px">' +
        '<strong>获取地址：</strong><a href="' + esc(info.url) + '" target="_blank" rel="noopener" style="color:var(--info-text)">' + esc(info.url) + ' ↗</a><br>' +
        '<strong>步骤：</strong>' + info.steps + '<br>' +
        '<strong>提示：</strong>' + esc(info.note) +
      '</div>';
  } else {
    helpDiv.style.display = 'none';
  }
}

function toggleApiKeyVisibility(){
  var inp = document.getElementById('openclawApiKey');
  if(inp){
    inp.type = inp.type === 'password' ? 'text' : 'password';
  }
}

function saveModelConfig(){
  var provider = document.getElementById('openclawProvider').value;
  var apiKey = document.getElementById('openclawApiKey').value.trim();
  var midInput = document.getElementById('openclawModelId');
  var midSelect = document.getElementById('openclawModelIdSelect');
  var modelId = (midSelect && midSelect.style.display !== 'none')
    ? midSelect.value.trim()
    : midInput.value.trim();

  if(!provider){ showAlert('请选择 AI 服务商', 'error'); return; }
  if(!modelId){ modelId = modelDefaults[provider] || provider; }

  // 如果未输入新 Key，尝试用缓存或留空让后端保留已有 Key
  if(!apiKey){
    apiKey = getCachedApiKey(provider) || '';
  }
  if(!apiKey && !providerHasSavedKey[realProviderKey(provider)]){
    showAlert('请输入 API Key', 'error'); return;
  }

  // 缓存本次输入的 Key（持久化到 localStorage，刷新/重开标签页/切换后仍显示）
  cacheApiKey(provider, apiKey);

  var statusDiv = document.getElementById('modelConfigStatus');
  if(statusDiv){ statusDiv.innerHTML = '<span style="color:var(--info-text)">正在保存配置...</span>'; }

  // 免费模型（*-free）走专用 API；provider 参数传真实后端名（去掉 -free）
  var endpoint, body;
  if(provider && provider.endsWith('-free')){
    var realP = realProviderKey(provider);
    endpoint = '/api/openclaw/free_model';
    body = 'provider=' + encodeURIComponent(realP) +
           '&model_id=' + encodeURIComponent(modelId) +
           '&api_key=' + encodeURIComponent(apiKey);
    // cacheApiKey 已按真实 provider 为 key 写入（realProviderKey 映射）
  } else {
    endpoint = '/api/openclaw/model';
    body = 'provider=' + encodeURIComponent(provider) +
           '&api_key=' + encodeURIComponent(apiKey) +
           '&model_id=' + encodeURIComponent(modelId);
  }

  fetch(endpoint, {
    method: 'POST',
    headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: body
  })
  .then(function(r){ return r.json(); })
  .then(function(d){
    if(statusDiv){
      if(d.success){
        statusDiv.innerHTML = '<span style="color:var(--ok-text)">&#x2705; ' + esc(d.msg) + '</span>';
        // 标记该服务商已配 Key（openrouter-free 映射到 openrouter）
        providerHasSavedKey[realProviderKey(provider)] = true;
        openclawGateway('start');
      } else {
        statusDiv.innerHTML = '<span style="color:var(--danger)">&#x274C; ' + esc(d.msg) + '</span>';
      }
    }
    showAlert(d.msg || d.error || '操作完成', d.success ? 'success' : 'error');
    setTimeout(loadOpenclawStatus, 800);
  })
  .catch(function(e){
    if(statusDiv){ statusDiv.innerHTML = '<span style="color:var(--danger)">网络错误</span>'; }
    showAlert('网络错误: ' + e, 'error');
  });
}

// ── 微信绑定/解绑 ──
function openclawBind(){
  var div = document.getElementById('openclawBindResult');
  if(div){
    div.innerHTML =
      '<div style="background:var(--info-bg);border:1px solid var(--info-border);border-radius:6px;padding:10px;margin-top:6px">' +
        '<strong style="color:var(--info-text)">📱 绑定说明</strong>' +
        '<div style="font-size:.78rem;margin-top:4px;color:var(--text)">' +
          '<p><strong>绑定需要终端交互（显示二维码），无法在网页中完成。</strong></p>' +
          '<p style="margin-top:6px">请在<strong>连接到此服务器的 SSH 终端</strong>中执行：</p>' +
          '<pre style="background:#1a1a2e;color:#0f0;padding:10px;border-radius:4px;font-size:.75rem;overflow-x:auto;white-space:pre-wrap">source ~/.nvm/nvm.sh && openclaw channels login --channel openclaw-weixin</pre>' +
          '<p style="margin-top:6px">终端会显示 <strong>二维码</strong>，打开手机微信扫描即可完成绑定。</p>' +
          '<p style="font-size:.7rem;color:var(--text-muted);margin-top:4px">' +
            '前提：手机微信 我→设置→插件→启用「微信 ClawBot」' +
          '</p>' +
        '</div>' +
      '</div>';
  }
}

function openclawUnbind(){
confirm_('确定要解绑微信 ClawBot 吗？').then(function(ok){
  if(!ok) return;

  fetch('/api/openclaw/unbind', { method: 'POST' })
    .then(function(r){ return r.json(); })
    .then(function(d){
      showAlert(d.msg || '已解绑', d.success ? 'success' : 'error');
      loadOpenclawStatus();
    })
    .catch(function(e){ showAlert('请求失败: ' + e, 'error'); });
});
}

// ── QQ 机器人集成 ──
function renderQqbotCard(d){
  var card = document.getElementById('qqbotCard');
  if(!card) return;

  if(d.qqbot_bound){
    card.innerHTML =
      '<div style="background:var(--ok-bg);border:1px solid var(--ok-border);border-radius:6px;padding:12px">' +
        '<strong style="color:var(--ok-text)">&#x2705; QQ 机器人已配置</strong>' +
        '<div style="font-size:.78rem;color:var(--text-muted);margin-top:4px">' +
          'AppID: <code>' + esc(d.app_id || '已配置') + '</code> &nbsp;' +
          '状态: ' + (d.qqbot_enabled ? '已启用' : '已配置但未启用') +
        '</div>' +
        '<div style="margin-top:8px"><button type="button" class="btn btn-sm btn-danger" onclick="unbindQqbot()">解绑</button></div>' +
      '</div>';
  } else {
    card.innerHTML =
      '<div style="background:var(--warn-bg);border:1px solid var(--warn-border);border-radius:6px;padding:12px">' +
        '<strong style="color:var(--warn-text)">&#x26A0; QQ 机器人未配置</strong>' +
        '<div style="font-size:.78rem;color:var(--text-muted);margin-top:4px">' +
          '前往 <a href="https://q.qq.com" target="_blank" rel="noopener" style="color:var(--info-text)">QQ 开放平台 ↗</a> 创建机器人，获取 AppID 和 AppSecret 后填入下方。' +
        '</div>' +
        '<div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">' +
          '<div style="flex:1;min-width:140px">' +
            '<label style="font-size:.72rem;color:var(--text-muted);display:block;margin-bottom:3px">AppID</label>' +
            '<input type="text" id="qqbotAppId" class="form-input" placeholder="1234567890" style="width:100%;font-size:.78rem">' +
          '</div>' +
          '<div style="flex:2;min-width:200px">' +
            '<label style="font-size:.72rem;color:var(--text-muted);display:block;margin-bottom:3px">AppSecret</label>' +
            '<div style="display:flex;gap:6px">' +
              '<input type="password" id="qqbotSecret" class="form-input" placeholder="从 QQ 开放平台获取" style="flex:1;font-size:.78rem">' +
              '<button type="button" class="btn btn-sm btn-default" onclick="toggleQqbotSecret()" style="white-space:nowrap">&#x1F441;</button>' +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div style="margin-top:8px">' +
          '<button type="button" class="btn btn-sm btn-primary" onclick="saveQqbotConfig()">&#x2705; 保存并启用</button>' +
        '</div>' +
        '<div id="qqbotSaveStatus" style="margin-top:6px;font-size:.75rem"></div>' +
      '</div>';
  }
}

function toggleQqbotSecret(){
  var inp = document.getElementById('qqbotSecret');
  if(inp) inp.type = inp.type === 'password' ? 'text' : 'password';
}

function saveQqbotConfig(){
  var appId = document.getElementById('qqbotAppId').value.trim();
  var secret = document.getElementById('qqbotSecret').value.trim();
  var statusDiv = document.getElementById('qqbotSaveStatus');

  if(!appId){ if(statusDiv) statusDiv.innerHTML = '<span style="color:var(--danger)">请填写 AppID</span>'; return; }
  if(!secret){ if(statusDiv) statusDiv.innerHTML = '<span style="color:var(--danger)">请填写 AppSecret</span>'; return; }

  if(statusDiv) statusDiv.innerHTML = '<span style="color:var(--info-text)">保存中...</span>';

  fetch('/api/openclaw/qqbot', {
    method: 'POST',
    headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'app_id=' + encodeURIComponent(appId) + '&client_secret=' + encodeURIComponent(secret)
  })
  .then(function(r){ return r.json(); })
  .then(function(d){
    if(statusDiv){
      if(d.success) statusDiv.innerHTML = '<span style="color:var(--ok-text)">&#x2705; ' + esc(d.msg) + '</span>';
      else statusDiv.innerHTML = '<span style="color:var(--danger)">&#x274C; ' + esc(d.msg) + '</span>';
    }
    showAlert(d.msg, d.success ? 'success' : 'error');
    if(d.success) loadOpenclawStatus();
  })
  .catch(function(e){
    if(statusDiv) statusDiv.innerHTML = '<span style="color:var(--danger)">请求失败</span>';
    showAlert('网络错误: ' + e, 'error');
  });
}

function unbindQqbot(){
confirm_('确定要解绑 QQ 机器人吗？').then(function(ok){
  if(!ok) return;

  fetch('/api/openclaw/unbind_qqbot', { method: 'POST' })
    .then(function(r){ return r.json(); })
    .then(function(d){
      showAlert(d.msg || '已解绑', d.success ? 'success' : 'error');
      loadOpenclawStatus();
    })
    .catch(function(e){ showAlert('请求失败: ' + e, 'error'); });
});
}

// ── 免费模型 ──
var freeModelsLoaded = false;

function loadFreeModels(){
  var div = document.getElementById('freeModelList');
  if(div) div.innerHTML = '<div class="empty-state">⏳ 正在获取免费模型列表...</div>';

  fetch('/api/openclaw/free_models?t=' + Date.now())
    .then(function(r){
      return r.text().then(function(txt){
        if(!txt) throw new Error('免费模型列表为空，请刷新页面重试');
        var ct = r.headers.get('content-type') || '';
        if(!ct.includes('json')) throw new Error('服务器返回异常，请刷新页面重试');
        try { return JSON.parse(txt); }
        catch(e){ throw new Error('免费模型数据解析失败，请刷新页面重试'); }
      });
    })
    .then(function(d){
      freeModelsLoaded = true;
      freeModelsData = d;
      renderFreeModels(d);
      // 若当前 AI 模型配置选中的是 OpenRouter 免费模型，立即刷新模型 ID 下拉
      var psel = document.getElementById('openclawProvider');
      if(psel && psel.value === 'openrouter-free'){
        populateFreeModelDatalist();
        populateFreeModelSelect();
      }
    })
    .catch(function(e){
      if(!loadFreeModels._retried){
        loadFreeModels._retried = true;
        // 首次进入偶发竞态时自动重试一次
        setTimeout(loadFreeModels, 400);
        return;
      }
      loadFreeModels._retried = false;
      if(div) div.innerHTML = '<div class="empty-state" style="color:var(--danger)">加载失败: ' + esc(e.message) + '</div>';
    });
}

// 将已刷新的免费模型填充进「模型 ID」下拉（datalist）
function populateFreeModelDatalist(){
  var dl = document.getElementById('freeModelList_datalist');
  if(!dl) return;
  if(!freeModelsData){
    // 数据还没回来，触发一次刷新
    if(!freeModelsLoaded) loadFreeModels();
    return;
  }
  var opts = '';
  (freeModelsData.free_providers || []).forEach(function(prov){
    (prov.models || []).forEach(function(m){
      var label = esc(m.name || m.id) + (m.note ? ' · ' + esc(m.note) : '');
      opts += '<option value="' + esc(m.id) + '">' + label + '</option>';
    });
  });
  dl.innerHTML = opts;
}

// 根据服务商切换模型 ID 控件：OpenRouter 免费模型用下拉，其余用输入框
function applyProviderModelIdUI(provider, selectedValue){
  var sel = document.getElementById('openclawModelIdSelect');
  var inp = document.getElementById('openclawModelId');
  if(!sel || !inp) return;
  if(provider && provider.endsWith('-free')){
    sel.style.display = '';
    inp.style.display = 'none';
    populateFreeModelSelect(selectedValue);
  } else {
    sel.style.display = 'none';
    inp.style.display = '';
    if(selectedValue != null) inp.value = selectedValue;
  }
}

// 填充免费模型下拉（根据当前选中的 -free 服务商动态匹配：openrouter-free / siliconflow-free ...）
function populateFreeModelSelect(selectedValue){
  var sel = document.getElementById('openclawModelIdSelect');
  if(!sel) return;
  if(selectedValue != null) sel._pendingValue = selectedValue;
  // 当前选中的服务商，若为 -free 类型，则下拉只展示该服务商的模型
  var psel = document.getElementById('openclawProvider');
  var curProvider = psel ? psel.value : '';
  var targetProvider = (curProvider && curProvider.endsWith('-free')) ? curProvider : 'openrouter-free';
  function fill(){
    var prov = (freeModelsData.free_providers || []).find(function(p){ return p.name === targetProvider; });
    var opts = '<option value="">— 请选择免费模型 —</option>';
    if(prov){
      (prov.models || []).forEach(function(m){
        var label = esc(m.name || m.id) + (m.note ? ' · ' + esc(m.note) : '');
        opts += '<option value="' + esc(m.id) + '">' + label + '</option>';
      });
    }
    sel.innerHTML = opts;
    if(sel._pendingValue != null) sel.value = sel._pendingValue;
  }
  if(!freeModelsData){
    if(!freeModelsLoaded) loadFreeModels();
    return;
  }
  fill();
}

function renderFreeModels(d){
  var div = document.getElementById('freeModelList');
  if(!div) return;

  var html = '';

  // Promo info
  if(d.promos && d.promos.length > 0){
    html += '<div style="background:var(--warn-bg);border:1px solid var(--warn-border);border-radius:4px;padding:8px;margin-bottom:8px">' +
      '<strong>🎁 官方活动：</strong><br>';
    d.promos.forEach(function(p){
      html += esc(p.desc);
      if(p.claim_cmd) html += '<br><code style="font-size:.7rem">' + esc(p.claim_cmd) + '</code>';
      html += '<br>';
    });
    html += '</div>';
  }

  // 收集所有模型，并按出品方分组（同出品方聚合在一起）
  var groups = {};   // vendor → {vendor, vendorSite, providerName, providerLabel, models:[]}
  var order = [];    // 保持出品方出现顺序
  (d.free_providers || []).forEach(function(prov){
    (prov.models || []).forEach(function(m){
      var vendor = m.vendor || (m.id.split("/")[0] || '').replace(/-/g, ' ').replace(/\b\w/g, function(c){ return c.toUpperCase(); });
      var vendorSite = m.vendor_site || prov.url || '';
      if(!groups[vendor]){
        groups[vendor] = {
          vendor: vendor,
          vendorSite: vendorSite,
          providerName: prov.name,
          providerLabel: prov.label || prov.name,
          models: [],
        };
        order.push(vendor);
      }
      groups[vendor].models.push(m);
    });
  });

  // 扁平化为带全局序号的列表（同出品方连续编号）
  var flat = [];
  order.forEach(function(vendor){
    groups[vendor].models.forEach(function(m){
      flat.push({ group: groups[vendor], model: m });
    });
  });

  if(flat.length === 0){
    div.innerHTML = '<div class="empty-state">暂无可用的免费模型，请在「AI 模型配置」中手动选择服务商</div>';
    return;
  }

  // 表头全部居中；行悬停高亮交互
  html += '<style>' +
    '.free-model-table tbody tr { transition: background-color .12s ease; }' +
    '.free-model-table tbody tr:hover { background:var(--info-bg, #eef5ff) !important; }' +
    '.free-model-table tbody tr.using-row { background:var(--ok-bg, #eafaef) !important; }' +
    '.free-model-table tbody tr.using-row:hover { background:var(--ok-bg-hover, #d8f5e3) !important; }' +
  '</style>';
  html += '<table class="free-model-table" style="width:100%;border-collapse:collapse;font-size:.78rem;border:1px solid var(--border);border-radius:6px;overflow:hidden">' +
    '<thead>' +
    '<tr style="background:var(--bg-light, #f5f5f5);color:var(--text)">' +
      '<th style="padding:8px 6px;text-align:center;width:44px;border-bottom:2px solid var(--border)">序号</th>' +
      '<th style="padding:8px 6px;text-align:center;width:80px;border-bottom:2px solid var(--border)">服务商</th>' +
      '<th style="padding:8px 6px;text-align:center;min-width:180px;border-bottom:2px solid var(--border)">模型名称</th>' +
      '<th style="padding:8px 6px;text-align:center;width:110px;border-bottom:2px solid var(--border)">可用类型</th>' +
      '<th style="padding:8px 6px;text-align:center;min-width:200px;border-bottom:2px solid var(--border)">模型介绍</th>' +
      '<th style="padding:8px 6px;text-align:center;width:160px;border-bottom:2px solid var(--border)">操作</th>' +
    '</tr>' +
    '</thead>' +
    '<tbody>';

  flat.forEach(function(item, idx){
    var g = item.group;
    var m = item.model;
    var vendor = g.vendor;
    var name = m.name || m.id;
    var types = m.types || '文本';
    var desc = m.description || m.note || '';
    var vendorSite = g.vendorSite || '';
    var modelPage = m.model_page || ('https://openrouter.ai/' + m.id);
    var modelNameEsc = esc(name);
    var modelIdEsc = esc(m.id);

    // 是否正在使用：对比当前 default_model（精确匹配，兼容 "openrouter/<id>" 前缀形式）
    var normDefault = currentDefaultModel || '';
    var isUsing = !!m.id && (
      normDefault === m.id ||
      normDefault === ('openrouter/' + m.id) ||
      normDefault.indexOf('openrouter/' + m.id) !== -1
    );

    html += '<tr' + (isUsing ? ' class="using-row"' : '') + ' style="border-bottom:1px solid var(--border, #eee)' + (idx % 2 === 0 ? ';background:var(--bg, #fff)' : ';background:var(--bg-light, #fafafa)') + '">' +
      '<td style="padding:6px;text-align:center;color:var(--text-muted);font-size:.75rem">' + String(idx + 1).padStart(2, '0') + '</td>' +
      '<td style="padding:6px;font-weight:600;font-size:.75rem;text-align:center">' +
        (vendorSite
          ? '<a href="' + esc(vendorSite) + '" target="_blank" rel="noopener" style="color:var(--info-text, var(--primary));text-decoration:none" title="访问 ' + esc(vendor) + ' 官网">' + esc(vendor) + ' ↗</a>'
          : '<span style="color:var(--info-text, var(--primary))">' + esc(vendor) + '</span>') +
      '</td>' +
      '<td style="padding:6px;text-align:center">' +
        '<a href="' + esc(modelPage) + '" target="_blank" rel="noopener" style="font-weight:600;color:var(--text);text-decoration:none" title="查看模型详情：' + esc(modelPage) + '">' + modelNameEsc + ' ↗</a>' +
        (isUsing ? ' <span style="font-size:.62rem;color:var(--success);border:1px solid var(--success);border-radius:3px;padding:0 3px;vertical-align:middle">● 使用中</span>' : '') +
        '<br><span style="font-size:.65rem;color:var(--text-muted);font-family:monospace">' + modelIdEsc + '</span>' +
      '</td>' +
      '<td style="padding:6px;text-align:center;font-size:.72rem">' + esc(types) + '</td>' +
      '<td style="padding:6px;font-size:.72rem;color:var(--text-muted);max-width:200px;word-break:break-word;text-align:center" title="' + esc(desc) + '">' + esc(desc) + '</td>' +
      '<td style="padding:6px;text-align:center">' +
        '<div style="display:flex;gap:4px;justify-content:center;flex-wrap:wrap">' +
          '<button type="button" class="btn btn-xs btn-default" style="font-size:.68rem;padding:2px 6px" onclick="setFreeModelKey(\'' + esc(g.providerName) + '\', \'' + modelIdEsc + '\', \'' + modelNameEsc + '\')" title="填写并设置 OpenRouter Key">KEY</button> ' +
          '<button type="button" class="btn btn-xs btn-primary" style="font-size:.68rem;padding:2px 6px" onclick="quickConfigFree(\'' + esc(g.providerName) + '\', \'' + modelIdEsc + '\')" title="一键配置此模型">切换</button> ' +
          '<button type="button" class="btn btn-xs btn-danger" style="font-size:.68rem;padding:2px 6px" onclick="deleteFreeModel(\'' + esc(g.providerName) + '\', \'' + modelIdEsc + '\')" title="删除此模型">删除</button>' +
        '</div>' +
      '</td>' +
    '</tr>';
  });

  html += '</tbody></table>';
  html += '<div style="margin-top:6px;font-size:.7rem;color:var(--text-muted)">共 ' + flat.length + ' 个免费模型，按出品方分组排列' + (currentDefaultModel ? ' · 当前使用：' + esc(currentDefaultModel) : '') + '</div>';

  div.innerHTML = html;

  // 填充"添加模型"表单的服务商候选
  var dl = document.getElementById('fmProviderList');
  if(dl){
    dl.innerHTML = (d.free_providers || []).map(function(p){
      return '<option value="' + esc(p.name) + '">';
    }).join('');
  }
}

function syncFreeModels(){
  var div = document.getElementById('freeModelList');
  if(div) div.innerHTML = '<div class="empty-state">⏳ 正在从 OpenRouter 同步免费模型...</div>';
  fetch('/api/openclaw/free_model_sync?t=' + Date.now(), {method:'POST'})
    .then(function(r){ return r.json(); })
    .then(function(d){
      showAlert(d.msg || (d.success ? '同步成功' : '同步失败'), d.success ? 'success' : 'error');
      // 延迟 300ms 刷新，确保后端文件已落盘
      setTimeout(function(){ loadFreeModels(); }, 300);
    })
    .catch(function(e){ showAlert('同步失败: ' + e, 'error'); loadFreeModels(); });
}

function toggleAddFreeModel(){
  var f = document.getElementById('addFreeModelForm');
  if(f) f.style.display = (f.style.display === 'none' || !f.style.display) ? 'block' : 'none';
}

function submitAddFreeModel(){
  var provider = (document.getElementById('fmProvider').value || '').trim();
  var modelId = (document.getElementById('fmModelId').value || '').trim();
  var name = (document.getElementById('fmName').value || '').trim();
  var note = (document.getElementById('fmNote').value || '').trim();
  if(!provider || !modelId){
    showAlert('请填写服务商与模型 ID', 'error');
    return;
  }
  var model = {"id": modelId, "name": name || modelId, "note": note || '免费'};
  fetch('/api/openclaw/free_model_add', {
    method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: 'provider=' + encodeURIComponent(provider) + '&model=' + encodeURIComponent(JSON.stringify(model))
  })
    .then(function(r){ return r.json(); })
    .then(function(d){
      showAlert(d.msg || (d.success ? '已添加' : '添加失败'), d.success ? 'success' : 'error');
      if(d.success){
        toggleAddFreeModel();
        ['fmProvider','fmModelId','fmName','fmNote'].forEach(function(id){ var e=document.getElementById(id); if(e) e.value=''; });
        loadFreeModels();
      }
    })
    .catch(function(e){ showAlert('添加失败: ' + e, 'error'); });
}

function deleteFreeModel(provider, modelId){
confirm_('确定删除免费模型 ' + modelId + ' ？').then(function(ok){
  if(!ok) return;
  fetch('/api/openclaw/free_model_del', {
    method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: 'provider=' + encodeURIComponent(provider) + '&model_id=' + encodeURIComponent(modelId)
});
  })
    .then(function(r){ return r.json(); })
    .then(function(d){
      showAlert(d.msg || (d.success ? '已删除' : '删除失败'), d.success ? 'success' : 'error');
      if(d.success) loadFreeModels();
    })
    .catch(function(e){ showAlert('删除失败: ' + e, 'error'); });
}

// 保存 KEY 模态框的当前目标（provider + modelId）
var keyModalTarget = { provider: '', modelId: '', modelName: '', originalMasked: '' };

// 打开 KEY 模态框（用于"KEY"按钮）
function setFreeModelKey(provider, modelId, modelName){
  keyModalTarget = { provider: provider, modelId: modelId, modelName: modelName || modelId, originalMasked: '' };
  var titleEl = document.getElementById('keyModalTitle');
  var descEl = document.getElementById('keyModalDesc');
  var inputEl = document.getElementById('keyModalInput');
  var statusEl = document.getElementById('keyModalStatus');
  // 各免费 provider 对应的真实后端 provider 名、Key 获取地址、名称
  var providerMeta = {
    'openrouter-free': { real: 'openrouter', label: 'OpenRouter', keyUrl: 'https://openrouter.ai/keys' },
    'siliconflow-free': { real: 'siliconflow', label: '硅基流动', keyUrl: 'https://cloud.siliconflow.cn/' },
  };
  var meta = providerMeta[provider] || { real: provider, label: 'OpenRouter', keyUrl: 'https://openrouter.ai/keys' };
  if(titleEl) titleEl.textContent = '填写 ' + meta.label + ' API Key';
  if(descEl) descEl.innerHTML = '为模型 <strong style="color:var(--text)">' + esc(modelName || modelId) + '</strong> 配置 API Key。<br>Key 可在 <a href="' + meta.keyUrl + '" target="_blank" rel="noopener" style="color:var(--info-text);font-weight:600;text-decoration:underline">' + meta.keyUrl + '</a> 获取，留空则复用已保存的 Key。';
  // 查找已保存的脱敏 Key：<provider>-free 对应后端 <provider>
  var realProvider = meta.real;
  var maskedKey = providerKeyMasked[realProvider] || providerKeyMasked[provider] || '';
  if(inputEl){
    if(maskedKey){
      // 已填写过 KEY：脱敏显示在输入框中（明文显示，方便用户确认/修改）
      inputEl.value = maskedKey;
      inputEl.type = 'text';
      inputEl.focus();
      inputEl.select();
      keyModalTarget.originalMasked = maskedKey;
    } else {
      inputEl.value = '';
      inputEl.type = 'password';
      inputEl.focus();
      keyModalTarget.originalMasked = '';
    }
  }
  if(statusEl) statusEl.textContent = maskedKey ? '🔑 已检测到已保存的 Key（脱敏显示），修改后保存将更新' : '';
  var overlay = document.getElementById('keyModal');
  if(overlay) overlay.classList.add('show');
}

function closeKeyModal(){
  var overlay = document.getElementById('keyModal');
  if(overlay) overlay.classList.remove('show');
  keyModalTarget = { provider: '', modelId: '', modelName: '', originalMasked: '' };
}

function toggleKeyModalVisibility(){
  var inputEl = document.getElementById('keyModalInput');
  if(inputEl) inputEl.type = (inputEl.type === 'password') ? 'text' : 'password';
}

// 提交 KEY 模态框
function submitKeyModal(){
  var provider = keyModalTarget.provider;
  var modelId = keyModalTarget.modelId;
  var modelName = keyModalTarget.modelName;
  if(!provider || !modelId) return;
  var inputEl = document.getElementById('keyModalInput');
  var statusEl = document.getElementById('keyModalStatus');
  var saveBtn = document.getElementById('keyModalSaveBtn');
  var key = inputEl ? inputEl.value.trim() : '';
  // 若用户未修改脱敏显示的 Key，则传空让后端复用已保存的密钥
  if(keyModalTarget.originalMasked && key === keyModalTarget.originalMasked){
    key = '';
  }
  if(statusEl) statusEl.textContent = '⏳ 配置中...';
  if(saveBtn){ saveBtn.disabled = true; }
  // <provider>-free 实际对应后端 <provider>（如 openrouter-free→openrouter, siliconflow-free→siliconflow）
  var realProvider = provider.endsWith('-free') ? provider.slice(0, -'-free'.length) : provider;
  fetch('/api/openclaw/free_model', {
    method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: 'provider=' + encodeURIComponent(realProvider) +
          '&model_id=' + encodeURIComponent(modelId) +
          '&api_key=' + encodeURIComponent(key)
  })
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(statusEl) statusEl.textContent = '';
      if(saveBtn) saveBtn.disabled = false;
      showAlert(d.msg || (d.success ? '已配置 Key' : '配置失败'), d.success ? 'success' : 'error');
      if(d.success){
        // 同步更新上方 AI 模型配置表单（沿用当前免费服务商，而非写死 openrouter-free）
        var sel = document.getElementById('openclawProvider');
        var mid = document.getElementById('openclawModelId');
        var curP = keyModalTarget.provider || 'openrouter-free';
        if(sel) sel.value = curP;
        applyProviderModelIdUI(curP, modelId);
        if(mid) mid.value = modelId;
        closeKeyModal();
      }
    })
    .catch(function(e){
      if(statusEl) statusEl.textContent = '';
      if(saveBtn) saveBtn.disabled = false;
      showAlert('配置失败: ' + e, 'error');
    });
}

function quickConfigFree(provider, modelId){
  var sel = document.getElementById('openclawProvider');
  var mid = document.getElementById('openclawModelId');
  var midSel = document.getElementById('openclawModelIdSelect');
  var key = document.getElementById('openclawApiKey');

  var providerLabelMap = { 'openrouter-free': 'OpenRouter', 'siliconflow-free': '硅基流动' };
  var keyHintMap = { 'openrouter-free': 'OpenRouter API Key', 'siliconflow-free': '硅基流动 API Key' };
  var label = providerLabelMap[provider] || 'OpenRouter';
  var keyHint = keyHintMap[provider] || 'OpenRouter API Key';

  // 自动填写上方「AI 模型配置」表单
  if(sel) sel.value = provider;
  applyProviderModelIdUI(provider, modelId);
  if(mid) mid.value = modelId;
  if(midSel) midSel.value = modelId;
  onProviderChange();

  var realProvider = provider.endsWith('-free') ? provider.slice(0, -'-free'.length) : provider;
  var savedKeyMasked = providerKeyMasked[realProvider] || providerKeyMasked[provider] || '';

  if(savedKeyMasked){
    // 已有保存的 Key：直接自动保存，复用已存 Key
    showAlert('正在切换为免费模型：' + modelId + ' ...', 'info');
    saveModelConfig();
  } else {
    // 尚无 Key：填表并聚焦 Key 输入框，提示用户填写后保存
    if(key) key.focus();
    showAlert('已选择免费模型：' + modelId + '，请在下方填入' + keyHint + '后保存', 'info');
  }

  // 滚动到配置区
  var card = document.getElementById('openclawProvider');
  if(card) card.scrollIntoView({behavior: 'smooth', block: 'center'});
}

// ── 日志 ──
function loadOpenclawLogs(){
  var div = document.getElementById('openclawLogArea');
  if(!div) return;
  if(div.style.display === '' || div.style.display === 'block'){
    div.style.display = 'none';
    return;
  }
  div.style.display = 'block';
  div.textContent = '加载中...';

  fetch('/api/openclaw/logs?t=' + Date.now())
    .then(function(r){ return r.text(); })
    .then(function(t){
      try{ var d = JSON.parse(t); div.textContent = d.logs || '暂无日志'; }
      catch(e){ div.textContent = t; }
    })
    .catch(function(e){ div.textContent = '加载失败: ' + e; });
}

// ── 依赖检查 ──
function loadOpenclawDeps(){
  var div = document.getElementById('openclawLogArea');
  if(div){
    div.style.display = 'block';
    div.textContent = '检查中...';
  }

  fetch('/api/openclaw/deps?t=' + Date.now())
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(div){
        if(d.ok){
          div.textContent = '✅ 所有依赖正常\n\nNode.js: OK\nopenclaw: OK';
        } else {
          div.textContent = '❌ 发现问题:\n' + d.issues.join('\n');
        }
      }
    })
    .catch(function(e){
      if(div) div.textContent = '检查失败: ' + e;
    });
}

// ── 重置配置 ──
function resetOpenclawConfig(){
confirm_('确定要重置 OpenClaw 配置吗？\n\n此操作会备份当前配置并清空所有设置（包括 API Key）。').then(function(ok){
  if(!ok) return;

  fetch('/api/openclaw/reset', { method: 'POST' })
    .then(function(r){ return r.json(); })
    .then(function(d){
      showAlert(d.msg || '已重置', d.success ? 'success' : 'error');
      loadOpenclawStatus();
    })
    .catch(function(e){ showAlert('请求失败: ' + e, 'error'); });
});
}
