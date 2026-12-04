/* ============================================================
   通知系统模块 - 多渠道通知
   ============================================================ */

var channelData = {};      // {channelId: {enabled, config: {...}}}
var channelDefs = {};      // channel definitions from server

function toggleNotify(){
  var area = document.getElementById('notifyConfigArea');
  var cb = document.getElementById('NOTIFY_ENABLED');
  var checked = cb ? cb.checked : false;
  if(area) area.style.display = checked ? 'block' : 'none';
  var box = document.getElementById('nfSwitchBox');
  if(box) box.classList.toggle('on', checked);
  var txt = document.getElementById('nfSwitchText');
  if(txt) txt.textContent = checked ? '通知系统已启用' : '通知系统已关闭';
  // 渠道/统计始终加载（关闭状态下切到渠道页也不会卡在"加载中"）
  loadChannels();
  if(typeof loadNotifyStats==='function') loadNotifyStats();
  if (checked) {
    if(typeof loadNotifyTags==='function') loadNotifyTags();
    switchNotifyTab('channels');
  }
  // 程序化回填（admin.js 的 loadConfig/fillEnvToggles 设 __envFill=true）期间：
  // 只做上面 UI 联动，跳过即时存盘，避免"页面一打开就自动写配置"（BUG-1）
  if (window.__envFill) return;
  // 切换总开关即时存盘（无需再点底部"保存通知设置"）
  fetch('/api/notify_save', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({NOTIFY_ENABLED: checked ? 'true' : 'false'})})
    .then(function(r){return r.json()}).then(function(d){
      if (!d.success) showPopup('保存开关失败: ' + (d.msg||''), 'error');
    });
}

/* TAB 切换（通知渠道 / 发送内容 / 通知记录） */
function switchNotifyTab(tab){
  document.querySelectorAll('.nf-tabs .ntab').forEach(function(b){b.classList.remove('active')});
  var btn = document.querySelector('.nf-tabs .ntab[onclick*="'+tab+'"]');
  if(btn) btn.classList.add('active');
  ['channels','content','records'].forEach(function(k){
    var p=document.getElementById('notifyPanel-'+k);
    if(p) p.style.display = (k===tab)?'':'none';
  });
  if(tab==='content'){
    if((tagData.events||[]).length){ renderEventChips(); renderContentPanel(); }
    else if(typeof loadNotifyTags==='function') loadNotifyTags();
    if(typeof loadNotifyStats==='function') loadNotifyStats();
  }
  if(tab==='records' && typeof loadNotifyRecords==='function') loadNotifyRecords();
}

/* ── 顶部概览统计 ── */
function loadNotifyStats(){
  var box=document.getElementById('nfStats');if(!box)return;
  var chTotal=0,chOn=0;
  for(var cid in channelDefs){
    chTotal++;
    if(channelData[cid]&&channelData[cid].enabled)chOn++;
  }
  var evs=(tagData.events||[]),evOff=0;
  evs.forEach(function(e){if(!e.enabled)evOff++});
  var items=0,subs=0,grps=0;
  (tagData.groups||[]).forEach(function(g){
    grps++;
    (g.subgroups||[]).forEach(function(sg){subs++;items+=(sg.items||[]).length});
  });
  var selCount=(tagData.selection||[]).length;
  var html='';
  html+='<div class="nf-stat '+(chOn?'ok':'warn')+'"><b>'+chOn+'/'+chTotal+'</b><span>已启用通知渠道</span></div>';
  html+='<div class="nf-stat"><b>'+evs.length+'</b><span>通知事件'+(evOff?'（'+evOff+' 个停用）':'')+'</span></div>';
  html+='<div class="nf-stat"><b>'+grps+'/'+subs+'</b><span>内容大类 / 子组</span></div>';
  html+='<div class="nf-stat"><b>'+items+'</b><span>可勾选内容项</span></div>';
  html+='<div class="nf-stat"><b>'+selCount+'</b><span>已勾选内容项</span></div>';
  box.innerHTML=html;
}

/* ── 渠道管理 ── */

function loadChannels() {
  // 状态读取统一从面板快照 notify 表获取（channels + channel defs）
  getJSON('/api/dashboard_snapshot?module=notify', function(d){
    if (!d || d.error) { console.log('notify snapshot error', d); return; }
    channelData = d.channels || {};
    channelDefs = d.defs || {};
    renderChannels();
    // 确保配置区可见，便于直接编辑渠道
    var ca=document.getElementById('notifyConfigArea'); if(ca) ca.style.display='block';
  }, function(e){ console.log('loadChannels error', e); });
}

function renderChannels() {
  var html = '';
  for (var cid in channelDefs) {
    var def = channelDefs[cid];
    var ch = channelData[cid] || {enabled: false, config: {}};
    var configured = isChannelConfigured(cid, ch);
    var enabled = ch.enabled && configured;
    var hasConfig = def.has_config;

    var cls = 'ch-card';
    if (!configured && hasConfig) cls += ' disabled';
    if (enabled) cls += ' on';
    html += '<div class="'+cls+'" id="ch-card-'+cid+'">';
    html += '<div class="ch-header">';
    // 名称 + 图标
    html += '<span class="ch-name"><span class="ch-icon">'+(def.icon||'📡')+'</span><span>'+esc(def.name)+'</span></span>';
    // 配置状态标记
    if (!hasConfig) {
      html += '<span class="ch-badge">内置</span>';
    } else if (configured) {
      html += '<span class="ch-badge">'+(enabled?'已启用':'已配置')+'</span>';
    } else {
      html += '<span class="ch-badge need-config">未配置</span>';
    }
    // 启用开关
    html += '<label class="ch-toggle" title="'+(configured?'点击启用/禁用该渠道':'请先完成配置')+'"><input type="checkbox" id="ch-cb-'+cid+'"'+(enabled?' checked':'')+(configured?'':' disabled')+' onchange="toggleChannel(\''+cid+'\',this.checked)"><span class="slider"></span></label>';
    html += '</div>';

    // 描述
    if (def.desc) {
      html += '<div class="ch-desc">'+esc(def.desc)+'</div>';
    }

    // 状态文字
    if (!configured && hasConfig) {
      html += '<div class="ch-status pending" id="ch-status-'+cid+'">⚠️ 请完成配置后再启用</div>';
    }

    // 操作按钮区
    html += '<div class="ch-actions">';
    // 配置按钮（有配置项的渠道）
    if (hasConfig) {
      html += '<button class="ch-btn" onclick="toggleChannelConfig(\''+cid+'\')" title="配置参数">⚙️ 配置</button>';
    }
    // 测试按钮（所有渠道均可测试）
    html += '<button class="ch-btn test" id="ch-test-'+cid+'" onclick="testChannel(\''+cid+'\')" title="测试发送">▶ 测试</button>';
    // 教程链接
    if (def.tutorial) {
      html += '<a href="'+def.tutorial+'" target="_blank" class="ch-btn guide" title="查看教程/注册">📖 教程</a>';
    }
    html += '</div>';

    // 配置面板（可展开）
    if (hasConfig && def.fields) {
      html += '<div class="ch-config" id="ch-config-'+cid+'">';
      def.fields.forEach(function(field) {
        var val = ch.config[field.key] || '';
        html += '<div class="form-group">';
        html += '<label>'+esc(field.name||field.key)+'</label>';
        if (field.type === 'select') {
          html += '<select onchange="updateChannelConfig(\''+cid+'\',\''+field.key+'\',this.value)" id="ch-f-'+cid+'-'+field.key+'">';
          (field.options||[]).forEach(function(opt){
            html += '<option value="'+esc(opt.value)+'"'+(val===opt.value?' selected':'')+'>'+esc(opt.label)+'</option>';
          });
          html += '</select>';
        } else if (field.type === 'textarea') {
          html += '<textarea onchange="updateChannelConfig(\''+cid+'\',\''+field.key+'\',this.value)" id="ch-f-'+cid+'-'+field.key+'" placeholder="'+esc(field.placeholder||'')+'">'+esc(val)+'</textarea>';
        } else if (field.type === 'password') {
          // 短信宝密码：已存储的是 MD5，不回填明文（避免用户误改/重复 MD5），留空即保持原值
          var pval = (cid === 'smsbao' && field.key === 'pass' && /^[a-f0-9]{32}$/.test(val||'')) ? '' : val;
          var pph = (cid === 'smsbao' && field.key === 'pass') ? '留空则保持现有密码' : (field.placeholder||'');
          html += '<input type="password" onchange="updateChannelConfig(\''+cid+'\',\''+field.key+'\',this.value)" id="ch-f-'+cid+'-'+field.key+'" placeholder="'+esc(pph)+'" value="'+esc(pval)+'">';
        } else {
          html += '<input type="'+(field.type||'text')+'" onchange="updateChannelConfig(\''+cid+'\',\''+field.key+'\',this.value)" id="ch-f-'+cid+'-'+field.key+'" placeholder="'+esc(field.placeholder||'')+'" value="'+esc(val)+'">';
        }
        html += '</div>';
      });
      // 邮箱额外显示获取授权码教程
      if (cid === 'email') {
        var prov = ch.config.provider || 'qq';
        var presets = def.provider_presets || {};
        var preset = presets[prov];
        var tutUrl = (preset && preset.tutorial) ? preset.tutorial : '';
        html += '<div style="font-size:.7rem;color:#1677ff;margin-top:4px" id="ch-tut-email">';
        if (tutUrl) {
          html += '<a href="'+tutUrl+'" target="_blank">📖 如何获取 '+prov.toUpperCase()+' 邮箱 SMTP 授权码？</a>';
        }
        html += '</div>';
      }
      // 每个渠道配置面板内加独立保存按钮
      html += '<div style="text-align:right;margin-top:6px;padding-top:6px;border-top:1px solid var(--border)">';
      html += '<button class="ch-btn ch-save-btn" id="ch-save-btn-'+cid+'" onclick="saveChannels()">💾 保存</button>';
      html += '</div>';
      html += '</div>';
    }

    html += '</div>';
  }
  document.getElementById('channelList').innerHTML = html;

  // 还原已打开的配置面板
  for (var cid in channelData) {
    var ch = channelData[cid];
    if (ch._configOpen) {
      var el = document.getElementById('ch-config-'+cid);
      if (el) el.classList.add('open');
    }
  }
}

function isChannelConfigured(cid, ch) {
  var def = channelDefs[cid];
  if (!def) return false;
  if (!def.has_config) return true;
  var cfg = ch.config || {};
  var fields = def.fields || [];
  for (var i = 0; i < fields.length; i++) {
    var f = fields[i];
    // 跳过可选字段
    if (f.key === 'topic' || f.key === 'sound' || f.key === 'headers' || f.key === 'secret') continue;
    if (!cfg[f.key] || cfg[f.key].toString().trim() === '') return false;
  }
  return true;
}

function toggleChannelConfig(cid) {
  var el = document.getElementById('ch-config-'+cid);
  if (!el) return;
  var isOpen = el.classList.contains('open');
  if (isOpen) {
    el.classList.remove('open');
    if (channelData[cid]) channelData[cid]._configOpen = false;
  } else {
    el.classList.add('open');
    if (!channelData[cid]) channelData[cid] = {enabled: false, config: {}, _configOpen: true};
    else channelData[cid]._configOpen = true;
  }
}

function updateChannelConfig(cid, key, value) {
  if (!channelData[cid]) channelData[cid] = {enabled: false, config: {}, _configOpen: true};
  if (!channelData[cid].config) channelData[cid].config = {};
  channelData[cid].config[key] = value;

  // 邮箱：切换服务商时自动填充 SMTP 配置（内联更新，不重新渲染）
  if (cid === 'email' && key === 'provider') {
    var def = channelDefs['email'];
    var presets = def.provider_presets || {};
    var preset = presets[value];
    if (preset) {
      var hostEl = document.getElementById('ch-f-email-smtp_host');
      var portEl = document.getElementById('ch-f-email-smtp_port');
      if (hostEl) { hostEl.value = preset.smtp_host || ''; channelData['email'].config['smtp_host'] = preset.smtp_host || ''; }
      if (portEl) { portEl.value = preset.smtp_port || ''; channelData['email'].config['smtp_port'] = preset.smtp_port || ''; }
    }
    // 内联更新教程链接，不重新渲染整个页面
    var tutEl = document.getElementById('ch-tut-email');
    if (tutEl) {
      var prov = value;
      var tutUrl = (preset && preset.tutorial) ? preset.tutorial : '';
      if (tutUrl) {
        tutEl.innerHTML = '<a href="'+tutUrl+'" target="_blank">📖 如何获取 '+prov.toUpperCase()+' 邮箱 SMTP 授权码？</a>';
      } else {
        tutEl.innerHTML = '';
      }
    }
  }

  // 动态更新配置状态标记和勾选框禁用状态
  syncChannelUI(cid);
}

/* 同步单个渠道的 UI 状态（标记 + 勾选框 + 状态文字） */
function syncChannelUI(cid) {
  var def = channelDefs[cid];
  if (!def) return;
  var ch = channelData[cid] || {enabled: false, config: {}};
  var configured = isChannelConfigured(cid, ch);

  // 更新 badge
  var card = document.getElementById('ch-card-'+cid);
  var badge = card ? card.querySelector('.ch-badge') : null;
  if (badge && def.has_config) {
    if (configured) {
      badge.className = 'ch-badge';
      badge.textContent = ch.enabled ? '已启用' : '已配置';
    } else {
      badge.className = 'ch-badge need-config';
      badge.textContent = '未配置';
    }
  }
  if (card) {
    if (configured && ch.enabled) card.classList.add('on');
    else card.classList.remove('on');
  }

  // 更新 checkbox 状态
  var cb = document.getElementById('ch-cb-'+cid);
  if (cb) {
    if (configured) {
      cb.disabled = false;
      // 如果之前是未配置不可选，配置好后自动不勾选，让用户手动勾选
    } else {
      cb.disabled = true;
      cb.checked = false;
      if (ch) ch.enabled = false;
    }
    // 更新 title
    var label = cb.parentElement;
    if (label) {
      label.title = configured ? '点击启用/禁用该渠道' : '请先完成配置';
    }
  }

  // 更新状态提示文字
  var statusEl = document.getElementById('ch-status-'+cid);
  if (statusEl) {
    if (configured) {
      statusEl.style.display = 'none';
    } else {
      statusEl.style.display = 'block';
    }
  }
}

function toggleChannel(cid, checked) {
  if (!channelData[cid]) channelData[cid] = {enabled: false, config: {}};
  channelData[cid].enabled = checked;
  syncChannelUI(cid);
  if (typeof loadNotifyStats === 'function') loadNotifyStats();
}

/* 收集表单中所有字段的值到 channelData（处理未触发 onchange 的字段） */
function collectFormConfig(cid) {
  var def = channelDefs[cid];
  if (!def || !def.fields) return;
  if (!channelData[cid]) channelData[cid] = {enabled: false, config: {}};
  if (!channelData[cid].config) channelData[cid].config = {};

  def.fields.forEach(function(field) {
    var el = document.getElementById('ch-f-'+cid+'-'+field.key);
    if (el) {
      var v = el.value;
      // 短信宝密码：前端只传明文，由后端统一做 MD5。
      // 若输入框留空且已存储的是 MD5（之前已配置），则保留原有值，避免把空串或 MD5 再 MD5。
      if (cid === 'smsbao' && field.key === 'pass' && v === '' &&
          /^[a-f0-9]{32}$/.test(channelData[cid].config['pass'] || '')) {
        return;
      }
      channelData[cid].config[field.key] = v;
    }
  });
}

/* 计算 MD5 哈希 */
function md5Hash(str) {
  // 使用简单的 MD5 实现（如果需要更可靠的，可通过 API）
  // 这里用 SparkMD5 风格的内联实现
  function safeAdd(x, y) {
    var lsw = (x & 0xffff) + (y & 0xffff);
    var msw = (x >> 16) + (y >> 16) + (lsw >> 16);
    return (msw << 16) | (lsw & 0xffff);
  }
  function bitRotateLeft(num, cnt) {
    return (num << cnt) | (num >>> (32 - cnt));
  }
  function md5cmn(q, a, b, x, s, t) {
    return safeAdd(bitRotateLeft(safeAdd(safeAdd(a, q), safeAdd(x, t)), s), b);
  }
  function md5ff(a, b, c, d, x, s, t) { return md5cmn((b & c) | (~b & d), a, b, x, s, t); }
  function md5gg(a, b, c, d, x, s, t) { return md5cmn((b & d) | (c & ~d), a, b, x, s, t); }
  function md5hh(a, b, c, d, x, s, t) { return md5cmn(b ^ c ^ d, a, b, x, s, t); }
  function md5ii(a, b, c, d, x, s, t) { return md5cmn(c ^ (b | ~d), a, b, x, s, t); }
  function binlMD5(x, len) {
    x[len >> 5] |= 0x80 << (len % 32);
    x[(((len + 64) >>> 9) << 4) + 14] = len;
    var a = 1732584193, b = -271733879, c = -1732584194, d = 271733878;
    for (var i = 0; i < x.length; i += 16) {
      var olda = a, oldb = b, oldc = c, oldd = d;
      a = md5ff(a, b, c, d, x[i], 7, -680876936); d = md5ff(d, a, b, c, x[i+1], 12, -389564586);
      c = md5ff(c, d, a, b, x[i+2], 17, 606105819); b = md5ff(b, c, d, a, x[i+3], 22, -1044525330);
      a = md5ff(a, b, c, d, x[i+4], 7, -176418897); d = md5ff(d, a, b, c, x[i+5], 12, 1200080426);
      c = md5ff(c, d, a, b, x[i+6], 17, -1473231341); b = md5ff(b, c, d, a, x[i+7], 22, -45705983);
      a = md5ff(a, b, c, d, x[i+8], 7, 1770035416); d = md5ff(d, a, b, c, x[i+9], 12, -1958414417);
      c = md5ff(c, d, a, b, x[i+10], 17, -42063); b = md5ff(b, c, d, a, x[i+11], 22, -1990404162);
      a = md5ff(a, b, c, d, x[i+12], 7, 1804603682); d = md5ff(d, a, b, c, x[i+13], 12, -40341101);
      c = md5ff(c, d, a, b, x[i+14], 17, -1502002290); b = md5ff(b, c, d, a, x[i+15], 22, 1236535329);
      a = md5gg(a, b, c, d, x[i+1], 5, -165796510); d = md5gg(d, a, b, c, x[i+6], 9, -1069501632);
      c = md5gg(c, d, a, b, x[i+11], 14, 643717713); b = md5gg(b, c, d, a, x[i], 20, -373897302);
      a = md5gg(a, b, c, d, x[i+5], 5, -701558691); d = md5gg(d, a, b, c, x[i+10], 9, 38016083);
      c = md5gg(c, d, a, b, x[i+15], 14, -660478335); b = md5gg(b, c, d, a, x[i+4], 20, -405537848);
      a = md5gg(a, b, c, d, x[i+9], 5, 568446438); d = md5gg(d, a, b, c, x[i+14], 9, -1019803690);
      c = md5gg(c, d, a, b, x[i+3], 14, -187363961); b = md5gg(b, c, d, a, x[i+8], 20, 1163531501);
      a = md5gg(a, b, c, d, x[i+13], 5, -1444681467); d = md5gg(d, a, b, c, x[i+2], 9, -51403784);
      c = md5gg(c, d, a, b, x[i+7], 14, 1735328473); b = md5gg(b, c, d, a, x[i+12], 20, -1926607734);
      a = md5hh(a, b, c, d, x[i+5], 4, -378558); d = md5hh(d, a, b, c, x[i+8], 11, -2022574463);
      c = md5hh(c, d, a, b, x[i+11], 16, 1839030562); b = md5hh(b, c, d, a, x[i+14], 23, -35309556);
      a = md5hh(a, b, c, d, x[i+1], 4, -1530992060); d = md5hh(d, a, b, c, x[i+4], 11, 1272893353);
      c = md5hh(c, d, a, b, x[i+7], 16, -155497632); b = md5hh(b, c, d, a, x[i+10], 23, -1094730640);
      a = md5hh(a, b, c, d, x[i+13], 4, 681279174); d = md5hh(d, a, b, c, x[i], 11, -358537222);
      c = md5hh(c, d, a, b, x[i+3], 16, -722521979); b = md5hh(b, c, d, a, x[i+6], 23, 76029189);
      a = md5hh(a, b, c, d, x[i+9], 4, -640364487); d = md5hh(d, a, b, c, x[i+12], 11, -421815835);
      c = md5hh(c, d, a, b, x[i+15], 16, 530742520);
      b = md5hh(b, c, d, a, x[i+2], 23, -995338651);
      a = md5ii(a, b, c, d, x[i], 6, -198630844); d = md5ii(d, a, b, c, x[i+7], 10, 1126891415);
      c = md5ii(c, d, a, b, x[i+14], 15, -1416354905); b = md5ii(b, c, d, a, x[i+5], 21, -57434055);
      a = md5ii(a, b, c, d, x[i+12], 6, 1700485571); d = md5ii(d, a, b, c, x[i+3], 10, -1894986606);
      c = md5ii(c, d, a, b, x[i+10], 15, -1051523); b = md5ii(b, c, d, a, x[i+1], 21, -2054922799);
      a = md5ii(a, b, c, d, x[i+8], 6, 1873313359); d = md5ii(d, a, b, c, x[i+15], 10, -30611744);
      c = md5ii(c, d, a, b, x[i+6], 15, -1560198380); b = md5ii(b, c, d, a, x[i+13], 21, 1309151649);
      a = md5ii(a, b, c, d, x[i+4], 6, -145523070); d = md5ii(d, a, b, c, x[i+11], 10, -1120210379);
      c = md5ii(c, d, a, b, x[i+2], 15, 718787259); b = md5ii(b, c, d, a, x[i+9], 21, -343485551);
      a = safeAdd(a, olda); b = safeAdd(b, oldb); c = safeAdd(c, oldc); d = safeAdd(d, oldd);
    }
    return [a, b, c, d];
  }
  function binl2rstr(input) {
    var i, output = '';
    for (i = 0; i < input.length * 32; i += 8) {
      output += String.fromCharCode((input[i >> 5] >>> (i % 32)) & 0xff);
    }
    return output;
  }
  function rstr2binl(input) {
    var i, output = Array(input.length >> 2);
    for (i = 0; i < output.length; i++) output[i] = 0;
    for (i = 0; i < input.length * 8; i += 8) {
      output[i >> 5] |= (input.charCodeAt(i / 8) & 0xff) << (i % 32);
    }
    return output;
  }
  function rstrMD5(s) { return binl2rstr(binlMD5(rstr2binl(s), s.length * 8)); }
  function rstr2hex(input) {
    var hexTab = '0123456789abcdef', output = '';
    for (var i = 0; i < input.length; i++) {
      output += hexTab.charAt((input.charCodeAt(i) >>> 4) & 0x0f) + hexTab.charAt(input.charCodeAt(i) & 0x0f);
    }
    return output;
  }
  return rstr2hex(rstrMD5(str));
}

function saveChannels() {
  // 先收集所有已展开配置面板中表单的值
  for (var cid in channelDefs) {
    collectFormConfig(cid);
  }
  fetch('/api/channels', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(channelData)
  }).then(function(r){return r.json()}).then(function(d){
    showPopup(d.success ? '渠道配置已保存' : '保存失败: ' + (d.msg||''), d.success ? 'success' : 'error');
    if (d.success) {
      loadChannels();
    }
  });
}

function testChannel(cid) {
  var def = channelDefs[cid];
  var cname = def ? def.name : cid;
  var btn = document.getElementById('ch-test-'+cid);
  var origText = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = '测试中...'; }

  // 先收集表单中当前的值（包括未触发 onchange 的字段）
  collectFormConfig(cid);

  function restore(){ if (btn) { btn.disabled = false; btn.textContent = origText; } }

  // 先保存当前渠道配置
  fetch('/api/channels', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(channelData)
  }).then(function(saveRes){return saveRes.json()}).then(function(saveData){
    if (!saveData.success) {
      restore();
      showPopup('❌ '+cname+': 保存配置失败 - '+(saveData.msg||''), 'error');
      return;
    }
    return fetch('/api/test_channel?channel='+encodeURIComponent(cid)+'&t='+Date.now());
  }).then(function(r){
    if (!r) { restore(); return null; }
    return r.json();
  }).then(function(d){
    restore();
    if (!d) return;
    if (d.need_login) { window.location.href='/login'; return; }
    showPopup((d.success ? '✅ ' : '❌ ') + cname + ': ' + (d.msg||''), d.success ? 'success' : 'error');
  }).catch(function(e){
    restore();
    showPopup('❌ 请求失败: ' + e.message, 'error');
  });
}

/* ── 发送内容（左：层级树 = 事件大类 + 内容大类；右：所选大类的明细）── */

var tagData = {groups:[], event_groups:[], events:[], selection:[], event_cfg:{}, defaults:[], order:null};
var currentEv = '';        // 选中的事件 id
var selEvGrp = '';         // 选中的事件大类 id
var selCtGrp = '';         // 选中的内容大类 id
var currentSub = '';       // 选中的内容子组（gid/sid）
var rightMode = 'ev';      // 右侧明细：ev=事件列表  ct=内容项
var opened = {};           // {key:true} 展开状态（用户手动切换过的才记录）
var lvToggled = {};        // {key:true} 用户手动切换过的节点

/* 层级节点默认展开状态：默认全部折叠（与参考表一致，左栏紧凑），选中大类时自动展开 */
function lvOpen(key, def){
  if(lvToggled[key]) return !!opened[key];
  return !!def;
}
function lvSetOpen(key, val){
  lvToggled[key]=true;
  opened[key]=!!val;
}
var dragState = null;      // 拖拽状态 {level:'group'|'sub'|'item', gid, sid, iid}

function currentEventId(){
  return currentEv || '';
}

function tagEventById(k){
  for(var i=0;i<(tagData.events||[]).length;i++){
    if(tagData.events[i].id===k)return tagData.events[i];
  }
  return null;
}

/* ── 全局勾选集合（内容项全局共用一份，勾一次对所有适用事件生效）── */
function selList(){
  if(!Array.isArray(tagData.selection)) tagData.selection=[];
  return tagData.selection;
}
function selHas(id){ return selList().indexOf(id)>=0; }
function selAdd(id){ if(!selHas(id)) selList().push(id); }
function selDel(id){ var s=selList(), i=s.indexOf(id); if(i>=0) s.splice(i,1); }

/* 内容项对某事件是否适用（events 为空 = 通用，所有事件都带） */
function tagApplies(it, evId){
  var evs=it.events||[];
  if(!evs.length) return true;
  if(!evId) return false;
  return evs.indexOf(evId)>=0;
}

/* 某内容项的适用事件名（用于条目上的适用范围说明） */
function tagScopeText(it){
  var evs=it.events||[];
  if(!evs.length) return '通用';
  var names=[];
  evs.forEach(function(id){
    var e=tagEventById(id);
    names.push(e?e.name:id);
  });
  return names.join(' / ');
}

/* 某事件实际会带的内容项数（全局勾选 ∩ 事件适用范围） */
function tagEvItemCount(evId){
  var n=0;
  tagTreeAll().forEach(function(g){
    g.subgroups.forEach(function(sg){
      sg.items.forEach(function(it){
        if(selHas(it.id)&&tagApplies(it,evId))n++;
      });
    });
  });
  return n;
}

/* 取内容大类树（大类 → 子组 → 条目），严格按 tagData.order 排序 */
function tagTreeAll(){
  var out=[];
  var order=tagData.order||{};
  var gids=order.groups&&order.groups.length?order.groups:(tagData.groups||[]).map(function(g){return g.id});
  gids.forEach(function(gid){
    var g=null;
    (tagData.groups||[]).forEach(function(x){if(x.id===gid)g=x});
    if(!g)return;
    var subs=[];
    var sids=(order.subgroups&&order.subgroups[gid])||(g.subgroups||[]).map(function(s){return s.id});
    sids.forEach(function(sid){
      var sg=null;
      (g.subgroups||[]).forEach(function(x){if(x.id===sid)sg=x});
      if(!sg)return;
      var iids=(order.items&&order.items[gid+'/'+sid])||(sg.items||[]).map(function(it){return it.id});
      var items=[];
      iids.forEach(function(iid){
        (sg.items||[]).forEach(function(it){if(it.id===iid)items.push(it)});
      });
      if(items.length)subs.push({id:sg.id,name:sg.name,icon:sg.icon,desc:sg.desc,items:items});
    });
    if(subs.length)out.push({id:g.id,name:g.name,icon:g.icon,desc:g.desc,
                             shared:g.id==='common',subgroups:subs});
  });
  return out;
}

/* ── 左栏：层级树（事件大类 + 内容大类）── */
function renderEventChips(){
  var box=document.getElementById('evChips');
  if(!box)return;
  var se=document.getElementById('evSearch');
  var q=se?(se.value||'').trim().toLowerCase():'';
  var html='';
  var shown=0;

  /* 事件大类 */
  html+='<div class="ct-sec">事件大类</div>';
  (tagData.event_groups||[]).forEach(function(g){
    var items=(tagData.events||[]).filter(function(e){
      if(e.group!==g.id)return false;
      if(!q)return true;
      return ((e.name||'')+(e.id||'')+(e.desc||'')).toLowerCase().indexOf(q)>=0;
    });
    if(q&&!items.length&&g.name.toLowerCase().indexOf(q)<0)return;
    var onCount=items.filter(function(e){return e.enabled!==false;}).length;
    var key='eg:'+g.id;
    var open=lvOpen(key,false);
    html+='<div class="ct-lv eg'+(selEvGrp===g.id?' active':'')+'">';
    html+='<span class="ct-lv-caret" onclick="event.stopPropagation();tagToggleLv(\''+key+'\')">'+(open?'&#x25BE;':'&#x25B8;')+'</span>';
    html+='<span class="ct-lv-nm" onclick="selectEvGroup(\''+esc(g.id)+'\')">'+esc(g.name)+'</span>';
    html+='<span class="ct-lv-cnt">'+onCount+'/'+items.length+'</span>';
    html+='</div>';
    if(open){
      items.forEach(function(e){
        shown++;
        var lv=e.severity==='critical'?'lv-crit':(e.severity==='warning'?'lv-warn':'');
        var on=(e.enabled!==false);
        html+='<div class="ct-ev '+lv+(e.id===currentEv?' active':'')+'" data-key="'+esc(e.id)+'" onclick="selectEvent(\''+e.id+'\')" title="'+esc(e.desc||e.name)+'">'+
              '<label class="ct-ev-cb" onclick="event.stopPropagation()" title="变更了是否要发送">'+
              '<input type="checkbox"'+(on?' checked':'')+' onchange="tagSetEventSend(\''+e.id+'\',this.checked)"></label>'+
              '<span class="dot"></span><span class="ico">'+(e.icon||'')+'</span>'+
              '<span class="nm">'+esc(e.name)+'</span>'+(on?'':'<span class="off">停用</span>')+'</div>';
      });
    }
  });

  /* 内容大类 */
  html+='<div class="ct-sec">内容大类</div>';
  tagTreeAll().forEach(function(g){
    var gp=0,ga=0;
    g.subgroups.forEach(function(sg){sg.items.forEach(function(it){ga++;if(selHas(it.id))gp++;})});
    var key='cg:'+g.id;
    var open=lvOpen(key,false);
    html+='<div class="ct-lv cg'+(selCtGrp===g.id?' active':'')+'" data-level="group" data-gid="'+esc(g.id)+'" ondragover="tagNodeDragOver(event,this)" ondrop="tagDropNode(event,this)">';
    html+='<span class="ct-lv-caret" onclick="event.stopPropagation();tagToggleLv(\''+key+'\')">'+(open?'&#x25BE;':'&#x25B8;')+'</span>';
    html+='<span class="tg-grab" draggable="true" title="拖动调整大类顺序（决定正文里的先后）" ondragstart="tagDragStart(event,\'group\',\''+esc(g.id)+'\')" ondragend="tagDragEnd(event)">&#x2807;</span>';
    html+='<span class="ct-lv-nm" onclick="selectContentGroup(\''+esc(g.id)+'\')">'+esc(g.name)+'</span>';
    if(g.shared)html+='<span class="ct-shared" title="全局共用：所有事件都适用，只配一次">共用</span>';
    html+='<span class="ct-lv-cnt">'+gp+'/'+ga+'</span>';
    html+='</div>';
    if(open){
      g.subgroups.forEach(function(sg){
        var sp=0;
        sg.items.forEach(function(it){if(selHas(it.id))sp++});
        var skey=g.id+'/'+sg.id;
        html+='<div class="ct-sub'+(currentSub===skey?' active':'')+'" data-key="'+esc(skey)+'" onclick="selectContentSub(\''+esc(g.id)+'\',\''+esc(sg.id)+'\')">'+
              '<span class="ct-lv-nm">'+esc(sg.name)+'</span>'+
              '<span class="ct-lv-cnt">'+sp+'/'+sg.items.length+'</span></div>';
      });
    }
  });

  if(!html)html='<div class="rec-empty">没有匹配的内容</div>';
  box.innerHTML=html;
  var cnt=document.getElementById('ctEvCount');
  if(cnt)cnt.textContent=shown+' 个事件';
}

function filterEventChips(q){ renderEventChips(); }

/* 折叠/展开一个层级节点 */
function tagToggleLv(key){
  lvSetOpen(key,!lvOpen(key,false));
  renderEventChips();
}

/* 展开/折叠左栏全部层级 */
function tagExpandAll(open){
  (tagData.event_groups||[]).forEach(function(g){ lvSetOpen('eg:'+g.id,open); });
  tagTreeAll().forEach(function(g){ lvSetOpen('cg:'+g.id,open); });
  renderEventChips();
}

/* 选中事件大类 → 右侧显示该类下的事件列表 */
function selectEvGroup(gid){
  selEvGrp=gid;
  rightMode='ev';
  lvSetOpen('eg:'+gid,true);
  var items=(tagData.events||[]).filter(function(e){return e.group===gid;});
  if(!currentEv||!items.some(function(e){return e.id===currentEv;})){
    currentEv=items.length?items[0].id:'';
  }
  renderEventChips();
  renderContentPanel();
}

/* 选中内容大类 → 右侧显示该类下的子组与条目 */
function selectContentGroup(gid){
  selCtGrp=gid;
  rightMode='ct';
  lvSetOpen('cg:'+gid,true);
  renderEventChips();
  renderContentPanel();
}

/* 选中内容子组 */
function selectContentSub(gid,sid){
  selCtGrp=gid;
  currentSub=gid+'/'+sid;
  rightMode='ct';
  lvSetOpen('cg:'+gid,true);
  renderEventChips();
  renderContentPanel();
}

/* 选中事件 */
function selectEvent(k){
  currentEv=k;
  var ev=tagEventById(k);
  if(ev){ selEvGrp=ev.group; rightMode='ev'; }
  renderEventChips();
  renderContentPanel();
}

/* ── 右栏：所选大类的明细 ── */
function renderContentPanel(){
  var box=document.getElementById('evPanel');
  var head=document.getElementById('evHead');
  if(!box)return;
  var ev=tagEventById(currentEv);

  /* 顶部：事件设置条（选中事件时） */
  if(head){
    if(ev){
      head.innerHTML='<div class="ct-main-head">'+
        '<span class="ev-name">'+(ev.icon||'')+' '+esc(ev.name)+'</span>'+
        '<span class="ev-key">['+esc(ev.id)+']</span>'+
        '<span class="ev-desc">'+esc(ev.desc||'')+' · 级别：'+esc(ev.severity_label||'信息')+'</span>'+
        '<span class="ev-ctl ev-ctl-group">变更时发送 <label class="toggle"><input type="checkbox" onchange="tagSetEventSend(\''+ev.id+'\',this.checked)"'+(ev.enabled!==false?' checked':'')+'><span class="slider"></span></label></span>'+
        '<span class="ev-ctl ev-ctl-group">静默(分) <input type="number" min="0" max="10080" value="'+(ev.throttle_minutes||0)+'" onchange="tagSetEventCfg(\''+ev.id+'\',\'throttle_minutes\',parseInt(this.value)||0)"></span>'+
        '<span class="ev-ctl">实际会带 <b>'+tagEvItemCount(ev.id)+'</b> 项内容</span>'+
        '</div>';
    }else{
      head.innerHTML='<div class="ct-main-head"><span class="ev-desc">在左侧选择事件大类或内容大类，右侧显示其明细</span></div>';
    }
  }

  var html='';
  if(rightMode==='ct'&&selCtGrp){
    html=renderContentDetail(selCtGrp);
  }else{
    html=renderEventDetail(selEvGrp);
  }
  box.innerHTML=html;
  tagRefreshCounts();
}

/* 右栏：事件大类下的事件列表（勾选框 = 变更了是否要发送） */
function renderEventDetail(gid){
  var g=null;
  (tagData.event_groups||[]).forEach(function(x){if(x.id===gid)g=x});
  var items=(tagData.events||[]).filter(function(e){return e.group===gid;});
  if(!g||!items.length)return '<div class="rec-empty">请在左侧选择一个大类</div>';
  var onCount=items.filter(function(e){return e.enabled!==false;}).length;
  var html='<div class="ct-table">';
  html+='<div class="ct-table-head"><span class="ct-th-lv">事件</span><span class="ct-th-ev">说明</span></div>';
  items.forEach(function(e){
    var on=(e.enabled!==false);
    var lv=e.severity==='critical'?'lv-crit':(e.severity==='warning'?'lv-warn':'');
    html+='<div class="ct-row'+(e.id===currentEv?' active':'')+'" data-key="'+esc(e.id)+'" onclick="selectEvent(\''+e.id+'\')">';
    html+='<span class="ct-row-lv">';
    html+='<label class="ct-ev-cb" onclick="event.stopPropagation()" title="变更了是否要发送">'+
          '<input type="checkbox"'+(on?' checked':'')+' onchange="tagSetEventSend(\''+e.id+'\',this.checked)"></label>';
    html+='<span class="ct-row-dot '+lv+'"></span>';
    html+='<span class="ct-row-ico">'+(e.icon||'')+'</span>';
    html+='<span class="ct-row-nm">'+esc(e.name)+'</span>';
    html+='<span class="ct-row-tag">'+esc(e.severity_label||'信息')+'</span>';
    html+='</span>';
    html+='<span class="ct-row-desc">'+esc(e.desc||'')+' · 实际会带 '+tagEvItemCount(e.id)+' 项内容</span>';
    html+='</div>';
  });
  html+='</div>';
  return html;
}

/* 右栏：内容大类下的子组与条目（全局共用一份，可拖拽排序） */
function renderContentDetail(gid){
  var g=null;
  tagTreeAll().forEach(function(x){if(x.id===gid)g=x});
  if(!g)return '<div class="rec-empty">请在左侧选择一个内容大类</div>';
  var html='<div class="ct-subtree">';
  if(g.shared){
    html+='<div class="ct-shared-note">该大类全局共用：所有事件都适用，勾一次即可，不用每个事件单独配。</div>';
  }
  g.subgroups.forEach(function(sg){
    var sp=0;
    sg.items.forEach(function(it){if(selHas(it.id))sp++});
    html+='<div class="tg-node sub" data-level="sub" data-gid="'+esc(g.id)+'" data-sid="'+esc(sg.id)+'" ondragover="tagNodeDragOver(event,this)" ondrop="tagDropNode(event,this)">';
    html+='<div class="tg-node-head">';
    html+='<span class="tg-grab" draggable="true" title="拖动调整子组顺序" ondragstart="tagDragStart(event,\'sub\',\''+esc(g.id)+'\',\''+esc(sg.id)+'\')" ondragend="tagDragEnd(event)">&#x2807;</span>';
    html+='<span class="tg-node-title">'+(sg.icon||'')+' '+esc(sg.name)+'</span>';
    if(sg.desc)html+='<span class="tg-node-desc">'+esc(sg.desc)+'</span>';
    html+='<span class="tg-node-count">'+sp+'/'+sg.items.length+'</span>';
    html+='<span class="tg-node-acts">'+
          '<a href="javascript:void(0)" onclick="event.stopPropagation();tagSubAll(\''+esc(g.id)+'\',\''+esc(sg.id)+'\',true)">全选</a>'+
          '<a href="javascript:void(0)" onclick="event.stopPropagation();tagSubAll(\''+esc(g.id)+'\',\''+esc(sg.id)+'\',false)">清空</a>'+
          '</span>';
    html+='</div>';
    html+='<div class="tg-node-body"><div class="tg-sub-wrap">';
    sg.items.forEach(function(it){
      var on=selHas(it.id);
      var applies=tagApplies(it,currentEv);
      html+='<div class="tg-item'+(applies?'':' off')+'" data-level="item" data-gid="'+esc(g.id)+'" data-sid="'+esc(sg.id)+'" data-iid="'+esc(it.id)+'" ondragover="tagItemDragOver(event,this)" ondrop="tagDropItem(event,this)">';
      html+='<span class="tg-grab" draggable="true" title="拖动调整条目顺序" ondragstart="tagDragStart(event,\'item\',\''+esc(g.id)+'\',\''+esc(sg.id)+'\',\''+esc(it.id)+'\')" ondragend="tagDragEnd(event)">&#x2807;</span>';
      html+='<label style="flex:1;min-width:0;cursor:pointer">';
      html+='<span class="tg-item-row">';
      html+='<input type="checkbox" data-tag="'+esc(it.id)+'"'+(on?' checked':'')+' onchange="tagToggle(this)">';
      html+='<span class="tg-item-ic">'+(it.icon||'')+'</span><span class="tg-item-label">'+esc(it.label)+'</span>'+
            (it.unit?'<span class="tg-item-unit">'+esc(it.unit)+'</span>':'')+
            '<span class="tg-item-scope" title="适用事件：'+esc(tagScopeText(it))+'">'+esc(tagScopeText(it))+'</span>';
      html+='</span>';
      if(it.desc)html+='<span class="tg-item-desc">'+esc(it.desc)+'</span>';
      html+='</label>';
      html+='</div>';
    });
    html+='</div></div></div>';
  });
  html+='</div>';
  return html;
}

/* ── 拖拽排序（大类 / 子组 / 条目）── */
function tagDragStart(e, level, gid, sid, iid){
  dragState={level:level, gid:gid, sid:sid||'', iid:iid||''};
  try{
    e.dataTransfer.effectAllowed='move';
    e.dataTransfer.setData('text/plain', level+':'+(gid||'')+':'+(sid||'')+':'+(iid||''));
  }catch(err){}
  var node=e.target.closest?e.target.closest('.tg-item,.tg-node'):null;
  if(node)node.classList.add('dragging');
}
function tagDragEnd(e){
  dragState=null;
  document.querySelectorAll('.dragging,.drop-before,.drop-after,.drop-into').forEach(function(el){
    el.classList.remove('dragging','drop-before','drop-after','drop-into');
  });
}

/* 计算落点方向：上半 = before，下半 = after */
function tagDropSide(e, el){
  var r=el.getBoundingClientRect();
  return (e.clientY - r.top) < (r.height/2) ? 'before' : 'after';
}

/* 条目拖拽落点 */
function tagItemDragOver(e, el){
  if(!dragState||dragState.level!=='item')return;
  e.preventDefault();e.stopPropagation();
  document.querySelectorAll('.drop-before,.drop-after').forEach(function(x){x.classList.remove('drop-before','drop-after')});
  el.classList.add('drop-'+tagDropSide(e,el));
}
/* 子组 / 大类拖拽落点（落入另一节点 = 整体搬过去） */
function tagNodeDragOver(e, el){
  if(!dragState)return;
  if(dragState.level==='item')return;
  e.preventDefault();e.stopPropagation();
  document.querySelectorAll('.drop-into').forEach(function(x){x.classList.remove('drop-into')});
  el.classList.add('drop-into');
}

function tagDropItem(e, el){
  if(!dragState||dragState.level!=='item')return;
  e.preventDefault();e.stopPropagation();
  var src=dragState;
  var dstGid=el.getAttribute('data-gid'), dstSid=el.getAttribute('data-sid'), dstIid=el.getAttribute('data-iid');
  var side=tagDropSide(e,el);
  var o=tagData.order;
  if(!o)return;
  var srcKey=src.gid+'/'+src.sid, dstKey=dstGid+'/'+dstSid;
  var srcArr=o.items[srcKey]||(o.items[srcKey]=[]);
  var dstArr=o.items[dstKey]||(o.items[dstKey]=[]);
  var si=srcArr.indexOf(src.iid);
  if(si<0)return;
  srcArr.splice(si,1);
  var di=dstArr.indexOf(dstIid);
  if(di<0)di=dstArr.length;
  dstArr.splice(side==='before'?di:di+1,0,src.iid);
  tagDragEnd(e);
  renderContentPanel();
  renderEventChips();
  tagMarkDirty();
}

function tagDropNode(e, el){
  if(!dragState||dragState.level==='item')return;
  e.preventDefault();e.stopPropagation();
  var src=dragState, o=tagData.order;
  if(!o)return;
  var lvl=el.getAttribute('data-level');
  if(src.level==='group'&&lvl==='group'){
    if(src.gid===el.getAttribute('data-gid')){tagDragEnd(e);return}
    var gi=o.groups.indexOf(src.gid);
    if(gi<0){tagDragEnd(e);return}
    o.groups.splice(gi,1);
    var tgt=o.groups.indexOf(el.getAttribute('data-gid'));
    o.groups.splice(tgt<0?o.groups.length:tgt,0,src.gid);
  }else if(src.level==='sub'&&lvl==='sub'){
    var dstGid=el.getAttribute('data-gid');
    var srcArr=o.subgroups[src.gid]||[];
    var dstArr=o.subgroups[dstGid]||(o.subgroups[dstGid]=[]);
    var si2=srcArr.indexOf(src.sid);
    if(si2<0){tagDragEnd(e);return}
    srcArr.splice(si2,1);
    var ti2=dstArr.indexOf(el.getAttribute('data-sid'));
    dstArr.splice(ti2<0?dstArr.length:ti2,0,src.sid);
    // 子组换了大类：条目跟着搬
    var oldKey=src.gid+'/'+src.sid, newKey=dstGid+'/'+src.sid;
    var oldItems=o.items[oldKey]||[];
    o.items[newKey]=(o.items[newKey]||[]).concat(oldItems.filter(function(x){return oldItems.indexOf(x)>=0}));
    o.items[oldKey]=[];
  }else{
    tagDragEnd(e);return;
  }
  tagDragEnd(e);
  renderContentPanel();
  renderEventChips();
  tagMarkDirty();
}

/* 标记顺序已改动 */
function tagMarkDirty(){
  var tip=document.getElementById('tgTip');
  if(tip)tip.textContent='顺序已调整，记得点「保存发送配置」才会生效。';
}

/* 恢复默认顺序（取目录定义的原始顺序，而不是当前已保存的顺序） */
function tagResetOrder(){
  var def=tagData.default_order;
  if(def&&def.groups){
    tagData.order={groups:def.groups.slice(),
                   subgroups:JSON.parse(JSON.stringify(def.subgroups||{})),
                   items:JSON.parse(JSON.stringify(def.items||{}))};
  }else{
    var groups=[],subgroups={},items={};
    (tagData.groups||[]).forEach(function(g){
      groups.push(g.id);
      subgroups[g.id]=(g.subgroups||[]).map(function(s){return s.id});
      (g.subgroups||[]).forEach(function(s){
        items[g.id+'/'+s.id]=(s.items||[]).map(function(it){return it.id});
      });
    });
    tagData.order={groups:groups,subgroups:subgroups,items:items};
  }
  renderContentPanel();
  renderEventChips();
  tagMarkDirty();
  showPopup('已恢复默认顺序，记得点「保存发送配置」','success');
}

/* 勾选/取消一个内容项（全局共用一份；就地更新计数，不整树重渲染） */
function tagToggle(cb){
  var tag=cb.getAttribute('data-tag');
  if(cb.checked) selAdd(tag);
  else selDel(tag);
  tagRefreshCounts();
}

/* 重算各大类/子组的「已勾/总数」计数与底部提示 */
function tagRefreshCounts(){
  var tree=tagTreeAll();
  var gTotal=0,gPick=0,evPick=0;
  tree.forEach(function(g){
    var gp=0,ga=0;
    g.subgroups.forEach(function(sg){
      var sp=0;
      sg.items.forEach(function(it){
        ga++;
        if(selHas(it.id)){sp++;gp++;}
        if(tagApplies(it,currentEv)&&selHas(it.id))evPick++;
      });
      var node=document.querySelector('#evPanel .tg-node.sub[data-gid="'+g.id+'"][data-sid="'+sg.id+'"] .tg-node-count');
      if(node)node.textContent=sp+'/'+sg.items.length;
    });
    gTotal+=ga;gPick+=gp;
    var cnt=document.querySelector('#evChips .ct-lv.cg[data-gid="'+g.id+'"] .ct-lv-cnt');
    if(cnt)cnt.textContent=gp+'/'+ga;
  });
  var tip=document.getElementById('tgTip');
  var ev=tagEventById(currentEv);
  if(tip){
    tip.textContent='内容项全局共用一份：已勾选 '+gPick+'/'+gTotal+' 项'+
      (ev?('；当前事件「'+ev.name+'」实际会带 '+evPick+' 项'):'')+
      '。拖动 ⠿ 可调整大类 / 子组 / 条目顺序，改动后记得点「保存发送配置」。';
  }
}

/* 某个子组内全选 / 清空（全局共用一份） */
function tagSubAll(gid, sid, on){
  tagTreeAll().forEach(function(g){
    if(g.id!==gid)return;
    g.subgroups.forEach(function(sg){
      if(sg.id!==sid)return;
      sg.items.forEach(function(it){
        if(on) selAdd(it.id);
        else selDel(it.id);
      });
    });
  });
  renderContentPanel();
  renderEventChips();
  if(typeof loadNotifyStats==='function') loadNotifyStats();
}

/* 事件级设置（静默分钟） */
function tagSetEventCfg(k, field, val){
  var ev=tagEventById(k); if(ev)ev[field]=val;
  var cfg=tagData.event_cfg[k]=tagData.event_cfg[k]||{};
  cfg[field]=val;
  renderEventChips();
}

/* 单个事件：变更了是否要发送 */
function tagSetEventSend(k, on){
  var ev=tagEventById(k); if(ev)ev.enabled=!!on;
  var cfg=tagData.event_cfg[k]=tagData.event_cfg[k]||{};
  cfg.enabled=!!on;
  renderEventChips();
  renderContentPanel();
  if(typeof loadNotifyStats==='function') loadNotifyStats();
}

/* 事件分组：整组开关 */
function tagSetGroupSend(gid, on){
  (tagData.events||[]).forEach(function(e){
    if(e.group!==gid)return;
    e.enabled=!!on;
    var cfg=tagData.event_cfg[e.id]=tagData.event_cfg[e.id]||{};
    cfg.enabled=!!on;
  });
  renderEventChips();
  renderContentPanel();
  if(typeof loadNotifyStats==='function') loadNotifyStats();
}

/* 恢复默认勾选（全局一份） */
function tagResetCurrent(){
  var def=tagData.defaults;
  if(!Array.isArray(def)||!def.length){showPopup('没有默认勾选','error');return}
  tagData.selection=def.slice();
  renderContentPanel();
  renderEventChips();
  showPopup('已恢复默认勾选，记得点「保存发送配置」','success');
}

/* 保存内容项勾选（全局一份）+ 事件开关/静默分钟 + 三级顺序 */
function saveTagSelection(){
  fetch('/api/notify_tags',{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({selection:selList(), events:tagData.event_cfg, order:tagData.order})
  }).then(function(r){return r.json()}).then(function(d){
    showPopup(d.success?'发送配置已保存':('保存失败: '+(d.msg||'未知错误')), d.success?'success':'error');
    if(d.success)loadNotifyTags();
  }).catch(function(e){showPopup('保存失败: '+e.message,'error')});
}

/* 预览该事件按当前勾选拼出来的消息（不发送） */
function tagPreview(k){
  if(!k){showPopup('请先选择一个事件','error');return}
  // 把当前未保存的勾选与顺序一并带上，预览结果与保存后一致
  var payload={event:k, selection:selList(), order:tagData.order};
  fetch('/api/notify_preview?event='+encodeURIComponent(k)+'&t='+Date.now(),{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)
  }).then(function(r){return r.json()}).then(function(d){
    if(!d||!d.success){showPopup('预览失败','error');return}
    if(typeof mtModal==='function')mtModal('消息预览 · '+k, d.title+'\n\n'+d.content, null, {okText:'关闭'});
    else showPopup(d.title+'\n'+d.content,'info');
  }).catch(function(e){showPopup('预览失败，请重试','error')});
}

/* ── 通知记录 ── */
function loadNotifyRecords(){
  var box=document.getElementById('recList');
  if(box)box.innerHTML='<div class="rec-empty">加载中...</div>';
  getJSON('/api/notify_queue?limit=30&with_content=1&t='+Date.now(), function(d){
    if(!d||d.error){console.log('loadNotifyRecords error',d);
      if(box)box.innerHTML='<div class="rec-empty">加载失败</div>';return}
    renderNotifyRecords(d.items||[]);
  }, function(e){
    console.log('loadNotifyRecords error', e);
    if(box)box.innerHTML='<div class="rec-empty">加载失败，请重试</div>';
  });
}

function renderNotifyRecords(items){
  var box=document.getElementById('recList');
  if(!box)return;
  if(!items.length){box.innerHTML='<div class="rec-empty">还没有发送记录</div>';return}
  var html='';
  items.forEach(function(it){
    html+='<div class="rec-item'+(it.is_test?' test':'')+'">';
    html+='<div class="rec-head">';
    html+='<span class="rec-title">'+esc(it.title||'(无标题)')+'</span>';
    if(it.time)html+='<span>'+esc(it.time)+'</span>';
    if(it.host)html+='<span>'+esc(it.host)+'</span>';
    if(it.is_test)html+='<span class="rec-badge">测试</span>';
    html+='</div>';
    if(it.content)html+='<div class="rec-body">'+esc(it.content)+'</div>';
    html+='</div>';
  });
  box.innerHTML=html;
}

function loadTemplates(){
  // 模板读取统一从面板快照 notify 表的 templates 字段获取
  getJSON('/api/dashboard_snapshot?module=notify', function(d){
    if(!d||d.error)return;tplData=d.templates||{};
  }, function(e){ console.log('loadTemplates error', e); });
  // 通知正文由「内容项复选框」决定，事件 chips 与内容大类卡片由此渲染
  loadNotifyTags();
}

/* 载入内容项目录（层级树 + 全局勾选） */
function loadNotifyTags(){
  getJSON('/api/notify_tags?t='+Date.now(), function(d){
    if(!d||d.error){console.log('loadNotifyTags error',d);return}
    tagData=d;
    // 若当前事件已不存在，自动回退到第一个事件
    if(!currentEv || !tagEventById(currentEv)){
      currentEv = (tagData.events||[]).length ? tagData.events[0].id : '';
    }
    var ev=tagEventById(currentEv);
    if(ev&&!selEvGrp) selEvGrp=ev.group;
    // 首次进入默认展示事件大类；之后保持用户当前所在的大类
    if(!selEvGrp&&!selCtGrp&&ev) selEvGrp=ev.group;
    if(!selCtGrp&&(tagData.groups||[]).length) selCtGrp=tagData.groups[0].id;
    renderEventChips();
    renderContentPanel();
    if(typeof loadNotifyStats==='function') loadNotifyStats();
  }, function(e){ console.log('loadNotifyTags error', e); });
}

function testNotify(eventId,btn){
  if(!btn)btn=(typeof event!=='undefined'&&event)?event.target:null;if(!btn)return;
  if(btn._testing)return;
  btn._testing=true;
  btn.disabled=true;
  btn.textContent='发送中...';
  var done=false;
  // 超时兜底：防止真实渠道发送卡住时一直停在"发送中"
  var timer=setTimeout(function(){
    if(done)return;
    btn.disabled=false;btn.textContent='测试此通知';btn._testing=false;
    showPopup('请求超时（可能渠道服务器无响应，请检查通知渠道配置）','error');
  },35000);
  fetch('/api/notify?event='+eventId+'&t='+Date.now(),{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:''})
  .then(function(r){return r.json()}).then(function(d){
    done=true;clearTimeout(timer);
    btn.disabled=false;btn.textContent='测试此通知';btn._testing=false;
    if(d.need_login){window.location.href='/login';return}
    showPopup(d.msg||(d.success?'已发送':'失败'),d.success?'success':'error');
  }).catch(function(e){
    done=true;clearTimeout(timer);
    btn.disabled=false;btn.textContent='测试此通知';btn._testing=false;
    showPopup('请求失败: '+e.message,'error');
  });
}

/* ── 工具函数 ── */

function esc(s) {
  if (!s) return '';
  return (''+s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}
