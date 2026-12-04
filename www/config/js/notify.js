/* ============================================================
   通知系统模块 - 多渠道通知
   ============================================================ */

var channelData = {};      // {channelId: {enabled, config: {...}}}
var channelDefs = {};      // channel definitions from server

function toggleNotify(){
  var area = document.getElementById('notifyConfigArea');
  var checked = document.getElementById('NOTIFY_ENABLED').checked;
  area.style.display = checked ? 'block' : 'none';
  if (checked) {
    loadChannels();
    loadTemplates();
    switchNotifyTab('channels');  // 默认显示渠道
  }
  // 程序化回填（admin.js 的 loadConfig/fillEnvToggles 设 __envFill=true）期间：
  // 只做上面 UI 联动，跳过即时存盘，避免“页面一打开就自动写配置”（BUG-1）
  if (window.__envFill) return;
  // 切换总开关即时存盘（无需再点底部“保存通知设置”）
  fetch('/api/notify_save', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({NOTIFY_ENABLED: checked ? 'true' : 'false'})})
    .then(function(r){return r.json()}).then(function(d){
      if (!d.success) showPopup('保存开关失败: ' + (d.msg||''), 'error');
    });
}

/* TAB 切换 */
function switchNotifyTab(tab){
  document.querySelectorAll('.notify-tabs .ntab').forEach(function(b){b.classList.remove('active')});
  var btn = document.querySelector('.notify-tabs .ntab[onclick*="'+tab+'"]');
  if(btn) btn.classList.add('active');
  document.getElementById('notifyPanel-channels').style.display = tab==='channels' ? '' : 'none';
  document.getElementById('notifyPanel-content').style.display = tab==='content' ? '' : 'none';
  if(tab==='content' && typeof loadNotifyTags==='function') loadNotifyTags();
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

    html += '<div class="ch-card' + (hasConfig && !configured ? '' : '') + '" id="ch-card-'+cid+'">';
    html += '<div class="ch-header">';
    // 名称 + 图标
    html += '<span class="ch-name"><span class="ch-icon">'+(def.icon||'📡')+'</span>'+esc(def.name);
    // 配置状态标记
    if (!hasConfig) {
      html += '<span class="ch-badge ok">已内置</span>';
    } else if (configured) {
      html += '<span class="ch-badge ok">已配置</span>';
    } else {
      html += '<span class="ch-badge need-config">未配置</span>';
    }
    html += '</span>';

    // 操作按钮区
    html += '<span class="ch-actions">';
    // 教程链接
    if (def.tutorial) {
      html += '<a href="'+def.tutorial+'" target="_blank" class="ch-btn guide" title="查看教程/注册">📖 教程</a>';
    }
    // 配置按钮（有配置项的渠道）
    if (hasConfig) {
      html += '<button class="ch-btn" onclick="toggleChannelConfig(\''+cid+'\')" title="配置参数">⚙️ 配置</button>';
    }
    // 测试按钮（所有渠道均可测试）
    html += '<button class="ch-btn test" id="ch-test-'+cid+'" onclick="testChannel(\''+cid+'\')" title="测试发送">▶ 测试</button>';
    // 启用开关
    html += '<label class="ch-toggle" title="'+(configured?'点击启用/禁用该渠道':'请先完成配置')+'"><input type="checkbox" id="ch-cb-'+cid+'"'+(enabled?' checked':'')+(configured?'':' disabled')+' onchange="toggleChannel(\''+cid+'\',this.checked)"><span class="slider"></span></label>';
    html += '</span>';
    html += '</div>';

    // 描述
    if (def.desc) {
      html += '<div style="font-size:.7rem;color:#999;margin-top:2px">'+esc(def.desc)+'</div>';
    }

    // 状态文字
    if (!configured && hasConfig) {
      html += '<div class="ch-status pending" id="ch-status-'+cid+'">⚠️ 请完成配置后再启用</div>';
    }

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
      badge.className = 'ch-badge ok';
      badge.textContent = '已配置';
    } else {
      badge.className = 'ch-badge need-config';
      badge.textContent = '未配置';
    }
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

/* ── 发送内容（内容项复选框）── */
/* 左侧选事件，右侧按「内容大类卡片」勾选这条通知要带哪些内容。 */

var tagData = {groups:[], event_groups:[], events:[], selection:{}, event_cfg:{}, defaults:{}};

function tagEventById(k){
  for(var i=0;i<(tagData.events||[]).length;i++){
    if(tagData.events[i].id===k)return tagData.events[i];
  }
  return null;
}
function tagItemsFor(ev){
  var out=[];
  (tagData.groups||[]).forEach(function(g){
    var items=g.items.filter(function(it){
      return !it.events || !it.events.length || it.events.indexOf(ev)>=0;
    });
    if(items.length)out.push({group:g.id,name:g.name,icon:g.icon,desc:g.desc,items:items});
  });
  return out;
}

/* 渲染左侧事件树 */
function renderTplTree(){
  var tree=document.getElementById('tplTreeList');
  if(!tree)return;
  var html='';
  (tagData.event_groups||[]).forEach(function(g){
    var items=(tagData.events||[]).filter(function(e){return e.group===g.id});
    if(!items.length)return;
    html+='<div class="tpl-group" data-group="'+esc(g.name)+'">';
    html+='<div class="tpl-group-title" onclick="this.parentElement.classList.toggle(\'collapsed\')"><span class="arrow">&#9660;</span>'+esc(g.name)+'</div>';
    html+='<div class="tpl-group-items">';
    items.forEach(function(e){
      var lvl=(e.severity==='critical')?'lv-warn':'lv-info';
      html+='<div class="tpl-tree-item '+lvl+'" data-key="'+e.id+'" onclick="selectTpl(\''+e.id+'\', this)">'+
            '<span class="tpl-dot"></span>'+esc(e.name)+
            (e.enabled?'':'<span class="tpl-off">停用</span>')+'</div>';
    });
    html+='</div></div>';
  });
  tree.innerHTML=html;
}

/* 选择事件 -> 渲染右侧：事件设置 + 内容大类卡片（复选框） */
function selectTpl(k, el){
  document.querySelectorAll('.tpl-tree-item').forEach(function(i){i.classList.remove('active')});
  if(el)el.classList.add('active');
  var ev=tagEventById(k);
  var box=document.getElementById('tplEditorArea');
  if(!box)return;
  if(!ev){box.innerHTML='<div class="tpl-empty">未找到该事件</div>';return}
  var sel=tagData.selection[k]=tagData.selection[k]||[];
  var html='<div class="tpl-editor" data-key="'+esc(k)+'">';
  html+='<div class="tpl-editor-head"><h4>'+(ev.icon||'')+' '+esc(ev.name)+' <span class="tpl-key">['+esc(k)+']</span></h4></div>';
  html+='<div class="tg-evcfg">';
  html+='<label class="toggle" style="width:36px;height:20px" title="启用此事件通知"><input type="checkbox" onchange="tagSetEventCfg(\''+k+'\',\'enabled\',this.checked)"'+(ev.enabled?' checked':'')+'><span class="slider"></span></label>';
  html+='<span style="font-size:.78rem">启用此事件</span>';
  html+='<span style="font-size:.78rem;color:var(--text-muted)">静默(分钟)</span>';
  html+='<input type="number" min="0" max="10080" value="'+(ev.throttle_minutes||0)+'" onchange="tagSetEventCfg(\''+k+'\',\'throttle_minutes\',parseInt(this.value)||0)" style="width:90px;font-size:.8rem;padding:5px 8px;border:1px solid var(--input-border,#ddd);border-radius:6px;background:var(--input-bg,#fff);color:var(--text,#191919)">';
  html+='<span style="font-size:.74rem;color:var(--text-muted);flex:1">'+esc(ev.desc||'')+' · 级别：'+esc(ev.severity_label||'信息')+'</span>';
  html+='</div>';
  html+='</div>';

  /* 内容大类卡片 */
  html+='<div class="tg-grid">';
  tagItemsFor(k).forEach(function(g){
    html+='<div class="tg-card" data-group="'+esc(g.id)+'">';
    html+='<div class="tg-card-head"><span class="tg-card-title">'+(g.icon||'')+' '+esc(g.name)+'</span>'+
          '<span class="tg-card-acts"><a href="javascript:void(0)" onclick="tagGroupAll(\''+k+'\',\''+g.id+'\',true)">全选</a>'+
          '<a href="javascript:void(0)" onclick="tagGroupAll(\''+k+'\',\''+g.id+'\',false)">清空</a></span></div>';
    if(g.desc)html+='<div class="tg-card-desc">'+esc(g.desc)+'</div>';
    html+='<div class="tg-card-items">';
    g.items.forEach(function(it){
      var on=sel.indexOf(it.id)>=0;
      html+='<label class="tg-item"><input type="checkbox" data-ev="'+esc(k)+'" data-tag="'+esc(it.id)+'"'+(on?' checked':'')+' onchange="tagToggle(this)">'+
            '<span class="tg-item-ic">'+(it.icon||'')+'</span><span class="tg-item-label">'+esc(it.label)+'</span>'+
            (it.unit?'<span class="tg-item-unit">'+esc(it.unit)+'</span>':'')+'</label>';
      if(it.desc)html+='<div class="tg-item-desc">'+esc(it.desc)+'</div>';
    });
    html+='</div></div>';
  });
  html+='</div>';

  html+='<div class="tpl-editor-actions">'+
    '<button type="button" class="btn btn-primary btn-sm" onclick="saveTagSelection()">&#x1F4BE; 保存内容选择</button>'+
    '<button type="button" class="btn btn-default btn-sm" onclick="tagPreview(\''+k+'\')">&#x1F441; 预览消息</button>'+
    '<button type="button" class="btn btn-default btn-sm" onclick="testNotify(\''+k+'\', this)">&#x1F6A8; 测试此通知</button>'+
    '<button type="button" class="btn btn-default btn-sm" onclick="tagReset(\''+k+'\')">&#x21BB; 恢复默认勾选</button>'+
    '</div>';
  box.innerHTML=html;
}

/* 勾选/取消一个内容项 */
function tagToggle(cb){
  var ev=cb.getAttribute('data-ev'), tag=cb.getAttribute('data-tag');
  var sel=tagData.selection[ev]=tagData.selection[ev]||[];
  var i=sel.indexOf(tag);
  if(cb.checked&&i<0)sel.push(tag);
  if(!cb.checked&&i>=0)sel.splice(i,1);
}

/* 某个内容大类卡片内全选 / 清空 */
function tagGroupAll(ev, group, on){
  var sel=tagData.selection[ev]=tagData.selection[ev]||[];
  (tagData.groups||[]).forEach(function(g){
    if(g.id!==group)return;
    g.items.forEach(function(it){
      var i=sel.indexOf(it.id);
      if(on&&i<0)sel.push(it.id);
      if(!on&&i>=0)sel.splice(i,1);
    });
  });
  selectTpl(ev, document.querySelector('.tpl-tree-item[data-key="'+ev+'"]'));
}

/* 事件级设置（启用 / 静默分钟） */
function tagSetEventCfg(k, field, val){
  var ev=tagEventById(k); if(ev)ev[field]=val;
  var cfg=tagData.event_cfg[k]=tagData.event_cfg[k]||{};
  cfg[field]=val;
}

/* 恢复该事件的默认勾选 */
function tagReset(k){
  var def=(tagData.defaults||{})[k];
  if(!def){showPopup('该事件没有默认勾选','error');return}
  tagData.selection[k]=def.slice();
  selectTpl(k, document.querySelector('.tpl-tree-item[data-key="'+k+'"]'));
  showPopup('已恢复默认勾选，记得点「保存内容选择」','success');
}

/* 保存全部事件的内容项选择 + 事件设置 */
function saveTagSelection(){
  fetch('/api/notify_tags',{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({selection:tagData.selection, events:tagData.event_cfg})
  }).then(function(r){return r.json()}).then(function(d){
    showPopup(d.success?'内容项选择已保存':('保存失败: '+(d.msg||'未知错误')), d.success?'success':'error');
    if(d.success)loadNotifyTags();
  }).catch(function(e){showPopup('保存失败: '+e.message,'error')});
}

/* 预览该事件按当前勾选拼出来的消息（不发送） */
function tagPreview(k){
  getJSON('/api/notify_preview?event='+encodeURIComponent(k)+'&t='+Date.now(), function(d){
    if(!d||!d.success){showPopup('预览失败','error');return}
    if(typeof mtModal==='function')mtModal('消息预览 · '+k, d.title+'\n\n'+d.content, null, {okText:'关闭'});
    else showPopup(d.title+'\n'+d.content,'info');
  }, function(){showPopup('预览失败，请重试','error')});
}

/* 搜索过滤事件树 */
function filterTplTree(q){
  q=(q||'').trim().toLowerCase();
  document.querySelectorAll('.tpl-group').forEach(function(g){
    var anyVisible=false;
    g.querySelectorAll('.tpl-tree-item').forEach(function(i){
      var hit=!q||i.textContent.toLowerCase().indexOf(q)>=0;
      i.style.display=hit?'':'none';
      if(hit)anyVisible=true;
    });
    g.style.display=(!q||anyVisible)?'':'none';
  });
}

function loadTemplates(){
  // 模板读取统一从面板快照 notify 表的 templates 字段获取
  getJSON('/api/dashboard_snapshot?module=notify', function(d){
    if(!d||d.error)return;tplData=d.templates||{};
  }, function(e){ console.log('loadTemplates error', e); });
  // 通知正文由「内容项复选框」决定，事件树与卡片由此渲染
  loadNotifyTags();
}

/* 载入内容项目录（内容大类卡片 + 事件 + 当前勾选） */
function loadNotifyTags(){
  getJSON('/api/notify_tags?t='+Date.now(), function(d){
    if(!d||d.error){console.log('loadNotifyTags error',d);return}
    tagData=d;
    renderTplTree();
    var cur=document.querySelector('.tpl-tree-item.active');
    var first=cur||document.querySelector('.tpl-tree-item');
    if(first)selectTpl(first.getAttribute('data-key'), first);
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
