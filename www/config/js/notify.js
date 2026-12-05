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
    var enabled = !!ch.enabled;
    var hasConfig = def.has_config;

    var cls = 'ch-card';
    if (enabled) cls += ' on';
    if (hasConfig) cls += ' clickable';
    html += '<div class="'+cls+'" id="ch-card-'+cid+'"'+(hasConfig?' onclick="nsCardClick(event,\''+cid+'\')" title="点击打开配置弹窗"':'')+'>';
    html += '<div class="ch-header">';
    // 名称 + 图标
    html += '<span class="ch-name"><span class="ch-icon">'+(def.icon||'📡')+'</span><span>'+esc(def.name)+'</span></span>';
    // 配置状态标记（仅作提示，不拦截启用）
    if (!hasConfig) {
      html += '<span class="ch-badge">内置</span>';
    } else if (enabled) {
      html += '<span class="ch-badge"'+(configured?'':' title="尚未配置参数，不会实际发送"')+'>已启用</span>';
    } else if (configured) {
      html += '<span class="ch-badge">已配置</span>';
    } else {
      html += '<span class="ch-badge need-config">未配置</span>';
    }
    // 启用开关（未配置也可点，发送时后端会跳过未配好的渠道）
    html += '<label class="ch-toggle" title="'+(configured?'点击启用/禁用该渠道':'点击启用；未完成配置时不会实际发送')+'"><input type="checkbox" id="ch-cb-'+cid+'"'+(enabled?' checked':'')+' onchange="toggleChannel(\''+cid+'\',this.checked)"><span class="slider"></span></label>';
    html += '</div>';

    // 描述
    if (def.desc) {
      html += '<div class="ch-desc">'+esc(def.desc)+'</div>';
    }

    // 操作按钮区（开关在卡片头部，始终保留；配置在弹窗里完成）
    html += '<div class="ch-actions">';
    if (hasConfig) {
      html += '<button class="ch-btn" onclick="nsChannelModal(event,\''+cid+'\')" title="在弹窗中配置参数">⚙️ 配置</button>';
    }
    // 测试按钮（所有渠道均可测试）
    html += '<button class="ch-btn test" id="ch-test-'+cid+'" onclick="testChannel(\''+cid+'\')" title="测试发送">▶ 测试</button>';
    // 教程链接
    if (def.tutorial) {
      html += '<a href="'+def.tutorial+'" target="_blank" class="ch-btn guide" title="查看教程/注册">📖 教程</a>';
    }
    html += '</div>';

    html += '</div>';
  }
  document.getElementById('channelList').innerHTML = html;
}

/* 点击卡片主体打开配置弹窗；开关/按钮/链接不拦截 */
function nsCardClick(e,cid){
  if(e.target.closest&&e.target.closest('.ch-toggle,.ch-btn,a'))return;
  nsChannelModal(null,cid);
}
function nsChannelModal(e,cid){
  if(e){e.preventDefault();e.stopPropagation();}
  if(typeof mtModal!=='function')return;
  var def=channelDefs[cid];
  if(!def||!def.fields||!def.fields.length)return;
  var ch=channelData[cid]||{enabled:false,config:{}};
  var box=nsEl('div','ns-modal');
  box.style.whiteSpace='normal';
  if(def.desc)box.appendChild(nsEl('div','ns-note',def.desc));
  def.fields.forEach(function(field){
    var g=nsEl('div','form-group');
    g.appendChild(nsEl('label',null,field.name||field.key));
    var val=ch.config[field.key]||'';
    var input;
    if(field.type==='select'){
      input=nsEl('select');
      (field.options||[]).forEach(function(opt){
        var o=nsEl('option',null,opt.label);
        o.value=opt.value;
        if(val===opt.value)o.selected=true;
        input.appendChild(o);
      });
      if(cid==='email'&&field.key==='provider'){
        input.onchange=function(){updateChannelConfig(cid,field.key,this.value)};
      }else{
        input.onchange=function(){updateChannelConfig(cid,field.key,this.value)};
      }
    }else if(field.type==='textarea'){
      input=nsEl('textarea',null);
      input.value=val;
      input.placeholder=field.placeholder||'';
      if(cid==='smsbao'&&field.key==='template'){
        input.rows=4;
        input.onchange=function(){
          if(!channelData[cid])channelData[cid]={enabled:false,config:{}};
          if(!channelData[cid].config)channelData[cid].config={};
          channelData[cid].config[field.key]=this.value;
          syncChannelUI(cid);
        };
      }else{
        input.onchange=function(){updateChannelConfig(cid,field.key,this.value)};
      }
    }else{
      input=nsEl('input');
      input.type=field.type||'text';
      input.placeholder=field.placeholder||'';
      // 短信宝密码：已存 MD5 时不回填，留空表示保持原值
      if(cid==='smsbao'&&field.key==='pass'&&/^[a-f0-9]{32}$/.test(val||'')){
        input.placeholder='留空则保持现有密码';
      }else{
        input.value=val;
      }
      input.onchange=function(){updateChannelConfig(cid,field.key,this.value)};
    }
    input.id='ch-f-'+cid+'-'+field.key;
    g.appendChild(input);
    // 短信宝模板：可点击插入的标签
    if(cid==='smsbao'&&field.key==='template'){
      var tags=nsEl('div','ns-tag-hints');
      tags.appendChild(nsEl('span',null,'留空则与其他渠道使用同一份正文。可用标签（点击插入）：'));
      ['{机器名}','{当前时间}','{标题}','{级别}','{服务名}','{事项}','{结果}','{内容}'].forEach(function(t){
        var code=nsEl('code','ns-tag-code',t);
        code.onclick=function(){nsInsertTag(this)};
        tags.appendChild(code);
      });
      tags.appendChild(nsEl('div',null,'仅短信宝使用该模板，其他渠道仍按统一正文发送。'));
      g.appendChild(tags);
    }
    box.appendChild(g);
  });
  // 邮箱授权码教程（用 DOM 构建，避免 innerHTML）
  if(cid==='email'){
    var tut=nsEl('div','ns-help-link','');
    tut.id='ch-tut-email';
    var preset=(def.provider_presets||{})[ch.config.provider||'qq'];
    if(preset&&preset.tutorial){
      var a=nsEl('a',null,'📖 如何获取 '+(ch.config.provider||'qq').toUpperCase()+' 邮箱 SMTP 授权码？');
      a.href=preset.tutorial;
      a.target='_blank';
      tut.appendChild(a);
    }
    box.appendChild(tut);
  }
  mtModal((def.icon||'📡')+' '+def.name+' 配置','',function(){
    collectFormConfig(cid);
    saveChannels();
  },{node:box, okText:'保存'});
}

function isChannelConfigured(cid, ch) {
  var def = channelDefs[cid];
  if (!def) return false;
  if (!def.has_config) return true;
  var cfg = ch.config || {};
  var fields = def.fields || [];
  for (var i = 0; i < fields.length; i++) {
    var f = fields[i];
    // 跳过可选字段（template = 短信宝自定义模板，留空表示沿用统一正文）
    if (f.key === 'topic' || f.key === 'sound' || f.key === 'headers' || f.key === 'secret' || f.key === 'template') continue;
    if (!cfg[f.key] || cfg[f.key].toString().trim() === '') return false;
  }
  return true;
}

function toggleChannelConfig(cid) {
  nsChannelModal(null,cid);
}

function updateChannelConfig(cid, key, value) {
  if (!channelData[cid]) channelData[cid] = {enabled: false, config: {}};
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
    if (ch.enabled) {
      badge.className = 'ch-badge';
      badge.textContent = '已启用';
      badge.title = configured ? '' : '尚未配置参数，不会实际发送';
    } else if (configured) {
      badge.className = 'ch-badge';
      badge.textContent = '已配置';
      badge.title = '';
    } else {
      badge.className = 'ch-badge need-config';
      badge.textContent = '未配置';
      badge.title = '';
    }
  }
  if (card) {
    if (ch.enabled) card.classList.add('on');
    else card.classList.remove('on');
  }

  // 更新 checkbox 状态（未配置也可勾选，后端发送时自行跳过）
  var cb = document.getElementById('ch-cb-'+cid);
  if (cb) {
    cb.disabled = false;
    cb.checked = !!ch.enabled;
    // 更新 title
    var label = cb.parentElement;
    if (label) {
      label.title = configured ? '点击启用/禁用该渠道' : '点击启用；未完成配置时不会实际发送';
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

/* 把标签插入短信宝模板文本框（光标位置） */
function nsInsertTag(el){
  var tag=el.textContent;
  var ta=document.getElementById('ch-f-smsbao-template');
  if(!ta)return;
  var s=ta.selectionStart||0, e=ta.selectionEnd||0;
  ta.value=ta.value.slice(0,s)+tag+ta.value.slice(e);
  ta.selectionStart=ta.selectionEnd=s+tag.length;
  ta.focus();
  if(channelData['smsbao'])channelData['smsbao'].config['template']=ta.value;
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

/* 精简后的通知主题：一个主题同时收纳相关事件与正文内容项
   ev = 事件大类 id 列表；ct = 内容大类 id 列表；gid = 用于正文大类拖拽排序的主 id */
var TAG_THEMES = [
  {id:'service',  name:'服务与网络', icon:'🖥️', ev:['services','security'], ct:['service'],          gid:'service'},
  {id:'resource', name:'系统资源',   icon:'📈', ev:['resource'],        ct:['resource'],           gid:'resource'},
  {id:'change',   name:'配置变更',   icon:'📝', ev:['change'],          ct:['change'],             gid:'change'},
  {id:'backup',   name:'备份与网盘', icon:'📦', ev:['backup'],          ct:['backup'],             gid:'backup'},
  {id:'extra',    name:'AI 与留痕',  icon:'🤖', ev:['ai','memotrace'],  ct:['openclaw','memotrace'], gid:'openclaw'}
];

/* 发送内容页：三大类 → 服务卡片 → 模态框内的通知项 */
var NS_CATEGORIES = [
  {id:'os', name:'操作系统', cards:[
    {id:'resource', name:'负载与进程', icon:'📊',
     events:['cpu_high','memory_high','disk_high'],
     tags:['cpu_percent','memory_percent','memory_total','memory_used',
           'disk_percent','disk_total','disk_used','disk_available',
           'load','uptime','process_count']},
  ]},
  {id:'panel', name:'面板系统', cards:[
    {id:'wechat', name:'微信', icon:'💬', events:['wechat_offline','wechat_online','wechat_restart'], tags:['wechat_status','wechat_pid','wechat_version']},
    {id:'clawbot', name:'小龙虾', icon:'🦞', events:['openclaw_offline','openclaw_online','openclaw_model_changed'], tags:['openclaw_status','openclaw_bound','openclaw_port','openclaw_model','old_model','new_model']},
    {id:'legal', name:'维权助手', icon:'⚖️', events:[], tags:[]},
    {id:'memotrace', name:'留痕', icon:'🔍', events:['memotrace_offline','memotrace_online','memotrace_decrypted'], tags:['memotrace_status','memotrace_msg_count','memotrace_contact_count','memotrace_decrypted','contact_name','msg_count','media_count']},
  ]},
  {id:'svc', name:'服务配置', cards:[
    {id:'domain', name:'域名反代', icon:'🔗', events:[], tags:['main_domain','public_ip','ipv6','proxy_rules']},
    {id:'ssl', name:'SSL 证书', icon:'🔒', events:['ssl_expiring'], tags:['ssl_domain','ssl_issuer','ssl_expire_date','ssl_days_left']},
    {id:'ddns', name:'DDNS', icon:'📡', events:['ddns_offline','ddns_online'], tags:['ddns_status','ddns_domains']},
    {id:'notify', name:'通知', icon:'🔔', events:[], tags:['channel_count']},
    {id:'backup', name:'备份与网盘', icon:'📦', events:['backup_done','backup_uploaded','backup_failed'], tags:['backup_type','backup_file','backup_size','backup_error','backup_count','backup_last','upload_summary','upload_details','netdisk_list']},
    {id:'basic', name:'基础配置', icon:'⚙️', events:['password_change','rdp_vnc_password_change','config_saved'], tags:['panel_password','pwd_type','ports','gateway','lan_ip','change_panel_password','change_vnc_password','change_rdp_password','change_rdp_user','change_domain','change_env','change_notify','change_netdisk']},
  ]},
];

var currentEv = '';        // 选中的事件 id
var selTheme = '';         // 选中的主题 id
var selCtSub = '';         // 选中的正文子组（gid/sid），空 = 该主题全部内容
var openThemes = {};       // 主题在左栏的展开状态
var evSearchQ = '';        // 事件搜索词（左栏与右侧事件表同步过滤）
var dragState = null;      // 拖拽状态 {level:'group'|'sub'|'item', gid, sid, iid}
var tagSaveTimer = null;   // 自动保存防抖
var tagSaveHint = '改动会自动保存';

function themeById(id){
  for(var i=0;i<TAG_THEMES.length;i++) if(TAG_THEMES[i].id===id) return TAG_THEMES[i];
  return null;
}
function themeByEventGroup(gid){
  for(var i=0;i<TAG_THEMES.length;i++) if(TAG_THEMES[i].ev.indexOf(gid)>=0) return TAG_THEMES[i];
  return null;
}
function tagToggleTheme(id){
  openThemes[id]=!openThemes[id];
  renderEventChips();
}

/* 卡片总开关：有事件时按「是否有事件处于开启」判定；无事件时按内容项勾选状态判定 */
function nsCardById(id){
  for(var i=0;i<NS_CATEGORIES.length;i++){
    var cat=NS_CATEGORIES[i];
    for(var j=0;j<cat.cards.length;j++) if(cat.cards[j].id===id) return cat.cards[j];
  }
  return null;
}
function nsCardHasItems(card){
  return !!(card&&((card.events||[]).length||(card.tags||[]).length));
}
function nsCardOn(card){
  if(!nsCardHasItems(card))return false;
  if((card.events||[]).length){
    var evs=(card.events||[]).map(tagEventById).filter(Boolean);
    return evs.some(function(e){return e.enabled!==false;});
  }
  return (card.tags||[]).some(function(id){return selHas(id);});
}
function nsSetCardOn(cardId,on){
  var card=nsCardById(cardId);
  if(!card||!nsCardHasItems(card))return;
  if((card.events||[]).length){
    (card.events||[]).forEach(function(id){tagSetEventSend(id,on);});
  }else{
    (card.tags||[]).forEach(function(id){if(on)selAdd(id);else selDel(id);});
    renderContentPanel();
    tagRefreshCounts();
    scheduleTagSave();
  }
}
function nsToggleEvent(id,on){
  tagSetEventSend(id,on);
  var cell=document.querySelector('.ns-ev[data-ev="'+id+'"]');
  if(cell)cell.classList.toggle('off',!on);
}
function nsToggleTag(id,on){
  if(on)selAdd(id);else selDel(id);
  tagRefreshCounts();
  renderContentPanel();
  scheduleTagSave();
}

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

/* ── 左栏：精简主题导航（一个主题 = 相关事件 + 相关正文内容）── */
function renderEventChips(){
  var box=document.getElementById('evChips');
  if(!box)return;
  var q=(evSearchQ||'').trim().toLowerCase();
  var html='<div class="ct-sec">通知主题</div>';
  var evTotal=(tagData.events||[]).length, evMatch=0;

  TAG_THEMES.forEach(function(t){
    var all=(tagData.events||[]).filter(function(e){return t.ev.indexOf(e.group)>=0;});
    var hit=q?all.filter(function(e){
      return ((e.name||'')+(e.id||'')+(e.desc||'')).toLowerCase().indexOf(q)>=0;
    }):all;
    if(q&&!hit.length&&(t.name||'').toLowerCase().indexOf(q)<0)return;
    evMatch+=hit.length;

    var onCount=all.filter(function(e){return e.enabled!==false;}).length;
    var allOn=all.length>0&&onCount===all.length;
    var cp=0,ca=0;
    t.ct.forEach(function(gid){
      var g=null;
      tagTreeAll().forEach(function(x){if(x.id===gid)g=x});
      if(!g)return;
      g.subgroups.forEach(function(sg){sg.items.forEach(function(it){ca++;if(selHas(it.id))cp++;})});
    });

    var open=!!openThemes[t.id];
    var subs=[];
    t.ct.forEach(function(gid){
      var g=null;
      tagTreeAll().forEach(function(x){if(x.id===gid)g=x});
      if(!g)return;
      g.subgroups.forEach(function(sg){subs.push({gid:gid,sid:sg.id,name:sg.name,items:sg.items});});
    });

    html+='<div class="ct-lv th'+(selTheme===t.id?' active':'')+'" data-theme="'+esc(t.id)+'" data-level="group" data-gid="'+esc(t.gid)+'" onclick="selectTheme(\''+esc(t.id)+'\')" ondragover="tagNodeDragOver(event,this)" ondrop="tagDropNode(event,this)" title="'+esc(t.name)+'：右侧查看该主题的事件与正文内容">';
    html+='<span class="ct-caret" onclick="event.stopPropagation();tagToggleTheme(\''+esc(t.id)+'\')" title="展开/收起正文子组">'+(open?'&#x25BE;':'&#x25B8;')+'</span>';
    html+='<span class="tg-grab" draggable="true" title="拖动调整正文大类顺序" ondragstart="tagDragStart(event,\'group\',\''+esc(t.gid)+'\')" ondragend="tagDragEnd(event)">&#x2807;</span>';
    html+='<span class="ct-lv-nm">'+esc(t.name)+'</span>';
    html+='<span class="ct-lv-cnt" title="事件 '+onCount+'/'+all.length+' · 正文 '+cp+'/'+ca+'">'+(all.length?(onCount+'/'+all.length):'—')+' · '+cp+'/'+ca+'</span>';
    if(all.length){
      html+='<label class="ct-sw ct-lv-sw" onclick="event.stopPropagation()" title="整组开关：启用/停用该主题的所有事件">'+
            '<input type="checkbox"'+(allOn?' checked':'')+' onchange="tagSetGroupSend(\''+esc(t.id)+'\',this.checked)"><span class="slider"></span></label>';
    }
    html+='</div>';
    if(open&&subs.length){
      html+='<div class="ct-sub'+(selTheme===t.id&&!selCtSub?' active':'')+'" data-subkey="all" onclick="selectThemeSub(\''+esc(t.id)+'\',\'\',\'\')" title="显示该主题全部正文内容"><span class="ct-lv-nm">全部内容</span></div>';
      subs.forEach(function(sg){
        var picked=sg.items.filter(function(it){return selHas(it.id);}).length;
        var key=sg.gid+'/'+sg.sid;
        html+='<div class="ct-sub'+(selTheme===t.id&&selCtSub===key?' active':'')+'" data-subkey="'+esc(key)+'" onclick="selectThemeSub(\''+esc(t.id)+'\',\''+esc(sg.gid)+'\',\''+esc(sg.sid)+'\')" title="右侧只显示'+esc(sg.name)+'的内容项">'+
              '<span class="ct-lv-nm">'+esc(sg.name)+'</span><span class="ct-lv-cnt">'+picked+'/'+sg.items.length+'</span></div>';
      });
    }
  });

  if(!html)html='<div class="rec-empty">没有匹配的主题</div>';
  box.innerHTML=html;
  var cnt=document.getElementById('ctEvCount');
  if(cnt)cnt.textContent=q?(evMatch+'/'+evTotal+' 个事件'):(TAG_THEMES.length+' 个主题');
}

function filterEventChips(q){
  evSearchQ=q||'';
  renderEventChips();
  renderContentPanel();
}

/* 选中主题 → 右侧同时显示该主题的事件与正文内容 */
function selectTheme(id){
  var t=themeById(id);
  if(!t)return;
  if(selTheme!==id)selCtSub='';
  selTheme=id;
  openThemes[id]=true;
  var items=(tagData.events||[]).filter(function(e){return t.ev.indexOf(e.group)>=0;});
  if(!currentEv||!items.some(function(e){return e.id===currentEv;})){
    currentEv=items.length?items[0].id:'';
  }
  renderEventChips();
  renderContentPanel();
}

/* 点击左侧子组（如「磁盘」）→ 右侧只显示该子组的内容项 */
function selectThemeSub(tid, gid, sid){
  selectTheme(tid);
  selCtSub=(gid&&sid)?(gid+'/'+sid):'';
  renderEventChips();
  renderContentPanel();
}

/* 选中事件 */
function selectEvent(k){
  currentEv=k;
  var ev=tagEventById(k);
  if(ev){
    var t=themeByEventGroup(ev.group);
    if(t&&selTheme!==t.id){selTheme=t.id;renderEventChips();}
  }
  renderContentPanel();
}

/* ── 右栏：所选大类的明细 ── */
function renderContentPanel(){
  renderGlobalCard();
  var box=document.getElementById('evPanel');
  if(!box)return;
  var html='';
  NS_CATEGORIES.forEach(function(cat){
    // 该大类下真正有可配置项的卡片（无事件且无内容项的卡片不渲染）
    var cards=cat.cards.filter(function(card){
      return nsCardHasItems(card) || nsCardExtra(card);
    });
    if(!cards.length)return;
    html+='<div class="ns-cat">'+esc(cat.name)+'</div><div class="ns-grid">';
    cards.forEach(function(card){
      var has=nsCardHasItems(card), on=nsCardOn(card);
      html+='<div class="ns-card'+(on?'':' disabled')+'" data-card="'+esc(card.id)+'" onclick="nsOpenCard(\''+esc(card.id)+'\')" title="'+esc(card.name)+'：点击配置通知项">';
      html+='<span class="ns-card-ic">'+card.icon+'</span>';
      html+='<span class="ns-card-tx"><span class="ns-card-name">'+esc(card.name)+'</span>'+
            '<span class="ns-card-desc">'+(has?(on?'总开关已开启':'总开关未开启'):'暂无可配置项')+'</span></span>';
      html+='<label class="ct-sw" onclick="event.stopPropagation()" title="卡片总开关">'+
            '<input type="checkbox"'+(on?' checked':'')+(has?'':' disabled')+' onchange="nsSetCardOn(\''+esc(card.id)+'\',this.checked)"><span class="slider"></span></label>';
      html+='</div>';
    });
    html+='</div>';
  });
  box.innerHTML=html;
  updateTagTip();
}

function tagItemById(id){
  var tree=tagTreeAll();
  for(var i=0;i<tree.length;i++)for(var j=0;j<tree[i].subgroups.length;j++){
    var items=tree[i].subgroups[j].items;
    for(var k=0;k<items.length;k++)if(items[k].id===id)return items[k];
  }
  return null;
}

/* 事件格子：只显示事件名 + 开关，自适应网格（一行 3~4 个） */
function nsEventCell(id, ev){
  var on=ev.enabled!==false;
  return '<div class="ns-ev'+(on?'':' off')+'" data-ev="'+esc(id)+'" title="'+esc(ev.name+(ev.desc?('：'+ev.desc):''))+'">'+
    '<span class="ns-ev-name">'+esc(ev.name)+'</span>'+
    '<label class="ct-sw"><input type="checkbox"'+(on?' checked':'')+' onchange="nsToggleEvent(\''+esc(id)+'\',this.checked)"><span class="slider"></span></label></div>';
}

function nsOpenCard(cardId){
  var card=nsCardById(cardId);
  if(!card)return;
  var extra=nsCardExtra(card);
  if(!nsCardHasItems(card)&&!extra){showPopup('「'+card.name+'」暂无可配置项','info');return;}
  var html='<div class="ns-modal" style="white-space:normal">';
  if(card.events.length){
    html+='<div class="ns-ev-grid">';
    card.events.forEach(function(id){
      var ev=tagEventById(id);
      if(ev)html+=nsEventCell(id, ev);
    });
    html+='</div>';
  }else if(!extra){
    html+='<div class="ns-empty">该服务没有独立通知事件；卡片开关控制它的内容项是否出现在通知正文里。</div>';
  }
  if(extra)html+=extra;
  if(!nsCardOn(card))html+='<div class="ns-note">当前卡片总开关未开启，这里的事件不会发送。</div>';
  html+='</div>';
  if(typeof mtModal==='function')mtModal(card.icon+' '+card.name, html, null, {html:true, okText:'完成'});
  nsLoadCardConfig(card);
}

/* ── 卡片附加配置：阈值 / 到期档位 ── */
function nsCardExtra(card){
  if(card.id==='resource')return nsResourceExtra();
  if(card.id==='ssl')return nsSslExtra();
  if(card.id==='domain')return nsDomainExtra();
  return '';
}

function nsChipRow(label, chips, boxId, unit){
  var html='<div class="ns-thr-row ns-thr-chips"><span class="ns-thr-label">'+esc(label)+'</span><span class="ns-chips" id="'+boxId+'">';
  chips.forEach(function(v){
    html+='<button type="button" class="ns-chip" data-v="'+esc(v)+'" onclick="nsToggleChip(this)">'+esc(v)+(unit||'')+'</button>';
  });
  html+='</span></div>';
  return html;
}

function nsResourceExtra(){
  return '<div class="ns-modal-sec">告警阈值</div>'+
    '<div class="ns-thr-row"><span class="ns-thr-label">CPU 使用率 ≥</span>'+
    '<input type="number" class="ns-thr-input" id="nsThrCpu" min="1" max="100" step="1"><span class="ns-thr-unit">%</span></div>'+
    '<div class="ns-thr-row"><span class="ns-thr-label">内存使用率 ≥</span>'+
    '<input type="number" class="ns-thr-input" id="nsThrMem" min="1" max="100" step="1"><span class="ns-thr-unit">%</span></div>'+
    nsChipRow('存储空间剩余低于', ['30','20','15','10','5'], 'nsDiskLevels', '%')+
    '<div class="ns-note">存储空间按「剩余百分比」判定，命中所选档位里最紧的一档时提醒（如剩余 12% 按 15% 档提醒）；一个都不选则不按剩余空间提醒。</div>'+
    '<div class="ns-actions"><button class="btn btn-primary btn-sm" onclick="nsSaveThresholds()">保存阈值</button></div>';
}

function nsSslExtra(){
  return '<div class="ns-modal-sec">到期提醒</div>'+
    nsChipRow('证书剩余天数进入', ['7','3','1'], 'nsSslLevels', ' 天')+
    '<div class="ns-note">命中档位时提醒一次，<b>每天最多提醒一次</b>；证书已过期同样每天提醒一次，直到 Caddy 续签成功。</div>'+
    '<div class="ns-actions"><button class="btn btn-primary btn-sm" onclick="nsSaveSslLevels()">保存提醒档位</button></div>';
}

function nsDomainExtra(){
  return '<div class="ns-empty">「域名反代」没有独立通知事件；主域名、公网 IP、IPv6 等内容项由上方卡片总开关控制是否出现在通知正文里。域名的新增/删除请到「服务配置 → 域名反代」页操作。</div>';
}

/* 读取当前配置填充弹窗（env.sh） */
function nsLoadCardConfig(card){
  if(card.id!=='resource'&&card.id!=='ssl')return;
  fetch('/env.sh?t='+Date.now()).then(function(r){return r.text()}).then(function(txt){
    var env={};
    txt.split('\n').forEach(function(l){
      var m=/^\s*([A-Z_][A-Z0-9_]*)\s*=\s*"?([^"\n]*)"?\s*$/.exec(l);
      if(m)env[m[1]]=m[2];
    });
    if(card.id==='resource'){
      var cpu=document.getElementById('nsThrCpu');
      if(cpu)cpu.value=env.NOTIFY_CPU_THRESHOLD||90;
      var mem=document.getElementById('nsThrMem');
      if(mem)mem.value=env.NOTIFY_MEM_THRESHOLD||90;
      nsPaintChips('nsDiskLevels', nsSplitLevels(env.NOTIFY_DISK_FREE_LEVELS,'30,20,15,10,5'));
    }else{
      nsPaintChips('nsSslLevels', nsSplitLevels(env.NOTIFY_SSL_WARN_DAYS,'7,3,1'));
    }
  });
}
function nsSplitLevels(val,def){
  var arr=(val===undefined||val===null||val===''?def:val).split(',');
  return arr.map(function(x){return String(x).trim()}).filter(function(x){return x!==''});
}
function nsPaintChips(boxId, vals){
  var box=document.getElementById(boxId);
  if(!box)return;
  box.querySelectorAll('.ns-chip').forEach(function(c){
    c.classList.toggle('on', vals.indexOf(c.getAttribute('data-v'))>=0);
  });
}
function nsToggleChip(btn){ btn.classList.toggle('on'); }
function nsChipValues(boxId){
  var out=[];
  var box=document.getElementById(boxId);
  if(!box)return out;
  box.querySelectorAll('.ns-chip.on').forEach(function(c){out.push(c.getAttribute('data-v'));});
  return out;
}

/* 保存阈值（CPU / 内存 / 存储空间档位） */
function nsSaveThresholds(){
  var cpu=document.getElementById('nsThrCpu');
  var mem=document.getElementById('nsThrMem');
  var parts=[];
  if(cpu)parts.push('NOTIFY_CPU_THRESHOLD='+encodeURIComponent(cpu.value||90));
  if(mem)parts.push('NOTIFY_MEM_THRESHOLD='+encodeURIComponent(mem.value||90));
  parts.push('NOTIFY_DISK_FREE_LEVELS='+encodeURIComponent(nsChipValues('nsDiskLevels').join(',')));
  nsSaveEnv(parts.join('&'),'告警阈值已保存');
}
/* 保存 SSL 到期提醒档位 */
function nsSaveSslLevels(){
  nsSaveEnv('NOTIFY_SSL_WARN_DAYS='+encodeURIComponent(nsChipValues('nsSslLevels').join(',')),'到期提醒档位已保存');
}
function nsSaveEnv(body, okMsg){
  fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body})
  .then(function(r){if(r.status===401){window.location.href='/login';throw new Error('expired');}return r.json()})
  .then(function(d){
    if(d&&d.success)showPopup(okMsg,'success');
    else showPopup('保存失败: '+((d&&(d.msg||d.error))||'未知错误'),'error');
  })
  .catch(function(e){ if(e.message!=='expired')showPopup('保存失败: '+e.message,'error'); });
}

/* 轻量 DOM 构造器：文本一律走 textContent，杜绝 XSS */
function nsEl(tag, cls, text){
  var el=document.createElement(tag);
  if(cls)el.className=cls;
  if(text!==null&&text!==undefined)el.textContent=text;
  return el;
}

/* 顶部全局卡片：通知格式（点击后用弹窗展示可拖拽的格式行） */
function renderGlobalCard(){
  var box=document.getElementById('nsGlobal');
  if(!box)return;
  var card=nsEl('div','ns-card global');
  card.setAttribute('role','button');
  card.tabIndex=0;
  card.title='查看并拖动调整通知正文的行顺序，改动自动保存';
  card.appendChild(nsEl('span','ns-card-ic','🧾'));
  var tx=nsEl('span','ns-card-tx');
  tx.appendChild(nsEl('span','ns-card-name','通知格式'));
  tx.appendChild(nsEl('span','ns-card-desc','标题 [机器名]类别名通知 · 点击查看并调整正文各行顺序'));
  card.appendChild(tx);
  card.appendChild(nsEl('span','ns-card-action','配置 ›'));
  card.onclick=nsOpenFormatModal;
  card.onkeydown=function(e){
    if(e.key==='Enter'||e.key===' '){e.preventDefault();nsOpenFormatModal();}
  };
  box.replaceChildren(card);
}

/* 通知格式弹窗：展示可拖拽的正文格式行（纯 DOM 构建，无 innerHTML） */
function nsBuildFmtList(){
  var fields=tagData.format_fields||[];
  var order=(tagData.format_order&&tagData.format_order.length)
    ?tagData.format_order
    :((tagData.order&&tagData.order.format)||[]);
  var list=nsEl('div','ns-fmt-list');
  list.setAttribute('role','list');
  list.setAttribute('aria-label','通知正文格式行（可拖动排序）');
  order.forEach(function(fid){
    var f=null;
    for(var i=0;i<fields.length;i++){if(fields[i].id===fid){f=fields[i];break}}
    if(!f)return;
    var item=nsEl('div','ns-fmt-item');
    item.setAttribute('role','listitem');
    item.setAttribute('aria-label',f.label||'');
    item.setAttribute('data-fmt',fid);
    item.ondragover=function(e){fmtDragOver(e,this)};
    item.ondrop=function(e){fmtDrop(e,this)};
    var grab=nsEl('span','tg-grab','⠇');
    grab.setAttribute('role','button');
    grab.tabIndex=0;
    grab.draggable=true;
    grab.title='拖动调整正文行顺序';
    grab.setAttribute('aria-label','拖动调整「'+(f.label||'')+'」行顺序');
    grab.ondragstart=function(e){fmtDragStart(e,fid)};
    grab.ondragend=fmtDragEnd;
    item.appendChild(grab);
    item.appendChild(nsEl('span','ns-fmt-ic',f.icon||''));
    item.appendChild(nsEl('span','ns-fmt-label',f.label||''));
    item.appendChild(nsEl('span','ns-fmt-desc',f.desc||''));
    list.appendChild(item);
  });
  return list;
}
function nsOpenFormatModal(){
  if(typeof mtModal!=='function')return;
  var box=nsEl('div','ns-modal');
  box.style.whiteSpace='normal';
  box.appendChild(nsBuildFmtList());
  box.appendChild(nsEl('div','ns-note',
    '拖动每行左侧的 ⋮ 手柄调整正文行顺序，改动自动保存；结果为空时该行整行省略。「通知格式」只影响正文行顺序，其他渠道共用同一份正文。'));
  mtModal('🧾 通知格式','',null,{node:box, okText:'完成'});
}

/* 拖拽排序后，就地刷新弹窗里的格式行列表（不关闭弹窗） */
function nsRefreshFmtList(){
  var list=document.querySelector('.modal-overlay.show .ns-fmt-list');
  if(!list||!list.parentNode)return;
  list.parentNode.replaceChild(nsBuildFmtList(),list);
}

/* ── 格式行拖拽排序（正文各行的先后顺序）── */
var fmtDragState=null;

function fmtDragStart(e,fid){
  fmtDragState={fid:fid};
  try{
    e.dataTransfer.effectAllowed='move';
    e.dataTransfer.setData('text/plain','fmt:'+fid);
  }catch(err){}
  var node=e.target.closest?e.target.closest('.ns-fmt-item'):null;
  if(node)node.classList.add('dragging');
}
function fmtDragEnd(e){
  fmtDragState=null;
  document.querySelectorAll('.ns-fmt-item.dragging,.ns-fmt-item.drop-before,.ns-fmt-item.drop-after').forEach(function(el){
    el.classList.remove('dragging','drop-before','drop-after');
  });
}
function fmtDragOver(e,el){
  if(!fmtDragState)return;
  e.preventDefault();e.stopPropagation();
  document.querySelectorAll('.ns-fmt-item.drop-before,.ns-fmt-item.drop-after').forEach(function(x){
    x.classList.remove('drop-before','drop-after');
  });
  el.classList.add(tagDropSide(e,el)==='before'?'drop-before':'drop-after');
}
function fmtDrop(e,el){
  if(!fmtDragState)return;
  e.preventDefault();e.stopPropagation();
  var src=fmtDragState.fid, dst=el.getAttribute('data-fmt');
  if(src===dst){fmtDragEnd(e);return}
  var o=tagData.order;
  if(!o){fmtDragEnd(e);return}
  var arr=o.format;
  if(!arr||!arr.length){
    arr=(tagData.format_order||[]).slice();
    if(!arr.length)arr=(tagData.default_order&&tagData.default_order.format||[]).slice();
    o.format=arr;
  }
  var si=arr.indexOf(src), di=arr.indexOf(dst);
  if(si<0||di<0){fmtDragEnd(e);return}
  arr.splice(si,1);
  di=arr.indexOf(dst);
  arr.splice(tagDropSide(e,el)==='before'?di:di+1,0,src);
  tagData.format_order=arr.slice();
  fmtDragEnd(e);
  renderGlobalCard();
  nsRefreshFmtList();
  tagMarkDirty();
}

/* 右栏：主题下的事件列表（右侧拨动开关 = 变更了是否要发送） */
function renderEventDetail(tid){
  var t=themeById(tid);
  if(!t||!t.ev.length)return '';
  var q=(evSearchQ||'').trim().toLowerCase();
  var items=(tagData.events||[]).filter(function(e){
    if(t.ev.indexOf(e.group)<0)return false;
    if(!q)return true;
    return ((e.name||'')+(e.id||'')+(e.desc||'')).toLowerCase().indexOf(q)>=0;
  });
  var html='<div class="ct-table">';
  html+='<div class="ct-table-head"><span class="ct-th-lv">通知事件</span><span class="ct-th-ev">说明</span><span class="ct-th-sw">发送</span></div>';
  if(!items.length){
    html+='<div class="rec-empty">没有匹配的事件</div></div>';
    return html;
  }
  items.forEach(function(e){
    var on=(e.enabled!==false);
    var lv=e.severity==='critical'?'lv-crit':(e.severity==='warning'?'lv-warn':'');
    html+='<div class="ct-row'+(e.id===currentEv?' active':'')+'" data-key="'+esc(e.id)+'" onclick="selectEvent(\''+e.id+'\')">';
    html+='<span class="ct-row-lv">';
    html+='<span class="ct-row-dot '+lv+'"></span>';
    html+='<span class="ct-row-ico">'+(e.icon||'')+'</span>';
    html+='<span class="ct-row-nm">'+esc(e.name)+'</span>';
    html+='<span class="ct-row-tag">'+esc(e.severity_label||'信息')+'</span>';
    html+='</span>';
    html+='<span class="ct-row-desc">'+esc(e.desc||'')+' · 实际会带 '+tagEvItemCount(e.id)+' 项内容</span>';
    html+='<span class="ct-row-sw"><label class="ct-sw" onclick="event.stopPropagation()" title="变更了是否要发送">'+
          '<input type="checkbox"'+(on?' checked':'')+' onchange="tagSetEventSend(\''+e.id+'\',this.checked)"><span class="slider"></span></label></span>';
    html+='</div>';
  });
  html+='</div>';
  return html;
}

/* 右栏：主题下的正文内容（全局共用一份，可拖拽排序） */
function renderContentDetail(tid){
  var t=themeById(tid);
  if(!t||!t.ct.length)return '';
  var html='';
  t.ct.forEach(function(gid){
    if(selCtSub && selCtSub.indexOf(gid+'/')!==0)return;
    var g=null;
    tagTreeAll().forEach(function(x){if(x.id===gid)g=x});
    if(!g)return;
    html+='<div class="ct-subtree">';
    var secSub='';
    if(selCtSub)g.subgroups.forEach(function(sg){if(gid+'/'+sg.id===selCtSub)secSub=sg.name;});
    var secName=selCtSub?('正文内容 · '+secSub):(t.ct.length===1?'正文内容':('正文内容 · '+g.name));
    html+='<div class="ct-sec">'+secName+(g.shared?'（全局共用）':'')+'</div>';
    if(g.shared){
      html+='<div class="ct-shared-note">该大类全局共用：所有事件都适用，勾一次即可，不用每个事件单独配。</div>';
    }
    g.subgroups.forEach(function(sg){
    if(selCtSub && selCtSub!==gid+'/'+sg.id)return;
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
      html+='<div class="tg-item-main" onclick="tagToggleMain(this)" title="点击切换该内容项">';
      html+='<span class="tg-item-row">';
      html+='<span class="tg-item-ic">'+(it.icon||'')+'</span><span class="tg-item-label">'+esc(it.label)+'</span>'+
            (it.unit?'<span class="tg-item-unit">'+esc(it.unit)+'</span>':'')+
            '<span class="tg-item-scope" title="适用事件：'+esc(tagScopeText(it))+'">'+esc(tagScopeText(it))+'</span>';
      html+='</span>';
      if(it.desc)html+='<span class="tg-item-desc">'+esc(it.desc)+'</span>';
      html+='</div>';
      html+='<span class="tg-item-sw"><label class="ct-sw" onclick="event.stopPropagation()" title="是否随通知发送该内容">'+
            '<input type="checkbox" data-tag="'+esc(it.id)+'"'+(on?' checked':'')+' onchange="tagToggle(this)"><span class="slider"></span></label></span>';
      html+='</div>';
    });
    html+='</div></div></div>';
    });
    html+='</div>';
  });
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

/* 自动保存：勾选、开关、静默时间或顺序改动后 500ms 落盘 */
function scheduleTagSave(){
  tagSaveHint='正在保存…';
  updateTagTip();
  clearTimeout(tagSaveTimer);
  tagSaveTimer=setTimeout(function(){saveTagSelection(true);},500);
}

function updateTagTip(){
  var tipText='通知标题固定为 [机器名]类别名通知；点「通知格式」卡片在弹窗中拖动排列正文各行（级别 / 服务名 / 事项 / 结果 / 内容 / 时间），'+
    '结果为空时整行省略，内容项平铺在「内容：」之后 · '+tagSaveHint;
  var tip=document.getElementById('tgTip');
  if(tip)tip.textContent=tipText;

  var badge=document.getElementById('tagSaveStatus');
  if(!badge)return;
  var cls='save-status';
  if(tagSaveHint.indexOf('正在保存')===0)cls+=' saving';
  else if(tagSaveHint.indexOf('已自动保存')===0)cls+=' ok';
  else if(tagSaveHint.indexOf('保存失败')===0)cls+=' err';
  badge.className=cls;
  badge.textContent=tagSaveHint;
}

/* 标记顺序已改动 */
function tagMarkDirty(){ scheduleTagSave(); }

/* 保存内容项勾选（全局一份）+ 事件开关/静默分钟 + 三级顺序 */
function saveTagSelection(silent){
  clearTimeout(tagSaveTimer);
  fetch('/api/notify_tags',{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({selection:selList(), events:tagData.event_cfg, order:tagData.order})
  }).then(function(r){return r.json()}).then(function(d){
    if(d.success){
      tagSaveHint='已自动保存 '+new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
      updateTagTip();
      if(!silent)showPopup('发送配置已保存','success');
      if(typeof loadNotifyStats==='function')loadNotifyStats();
    }else{
      tagSaveHint='保存失败：'+(d.msg||'未知错误');
      updateTagTip();
      showPopup('保存失败: '+(d.msg||'未知错误'),'error');
    }
  }).catch(function(e){
    tagSaveHint='保存失败：'+e.message;
    updateTagTip();
    showPopup('保存失败: '+e.message,'error');
  });
}

/* 恢复默认顺序（取目录定义的原始顺序，而不是当前已保存的顺序） */
function tagResetOrder(){
  var def=tagData.default_order;
  if(def&&def.groups){
    tagData.order={groups:def.groups.slice(),
                   subgroups:JSON.parse(JSON.stringify(def.subgroups||{})),
                   items:JSON.parse(JSON.stringify(def.items||{})),
                   format:(def.format&&def.format.length)?def.format.slice():(tagData.format_order||[]).slice()};
  }else{
    var groups=[],subgroups={},items={};
    (tagData.groups||[]).forEach(function(g){
      groups.push(g.id);
      subgroups[g.id]=(g.subgroups||[]).map(function(s){return s.id});
      (g.subgroups||[]).forEach(function(s){
        items[g.id+'/'+s.id]=(s.items||[]).map(function(it){return it.id});
      });
    });
    tagData.order={groups:groups,subgroups:subgroups,items:items,
                   format:(tagData.format_order||[]).slice()};
  }
  tagData.format_order=(tagData.order.format||[]).slice();
  renderContentPanel();
  renderEventChips();
  scheduleTagSave();
  showPopup('已恢复默认顺序，正在自动保存','success');
}

/* 点击内容项文字区域 = 切换右侧开关 */
function tagToggleMain(el){
  var row=el.closest?el.closest('.tg-item'):null;
  if(!row)return;
  var cb=row.querySelector('input[data-tag]');
  if(cb)cb.click();
}

/* 勾选/取消一个内容项（全局共用一份；就地更新计数，不整树重渲染） */
function tagToggle(cb){
  var tag=cb.getAttribute('data-tag');
  if(cb.checked) selAdd(tag);
  else selDel(tag);
  tagRefreshCounts();
  scheduleTagSave();
}

/* 重算子组计数与主题行的「事件/正文」计数 */
function tagRefreshCounts(){
  var tree=tagTreeAll();
  tree.forEach(function(g){
    g.subgroups.forEach(function(sg){
      var sp=0;
      sg.items.forEach(function(it){if(selHas(it.id))sp++;});
      var node=document.querySelector('#evPanel .tg-node.sub[data-gid="'+g.id+'"][data-sid="'+sg.id+'"] .tg-node-count');
      if(node)node.textContent=sp+'/'+sg.items.length;
    });
  });
  TAG_THEMES.forEach(function(t){
    var node=document.querySelector('#evChips .ct-lv[data-theme="'+t.id+'"] .ct-lv-cnt');
    if(!node)return;
    var all=(tagData.events||[]).filter(function(e){return t.ev.indexOf(e.group)>=0;});
    var on=all.filter(function(e){return e.enabled!==false;}).length;
    var cp=0,ca=0;
    t.ct.forEach(function(gid){
      var g=null;
      tree.forEach(function(x){if(x.id===gid)g=x});
      if(g)g.subgroups.forEach(function(sg){sg.items.forEach(function(it){ca++;if(selHas(it.id))cp++;})});
    });
    node.textContent=(all.length?(on+'/'+all.length):'—')+' · '+cp+'/'+ca;
  });
  document.querySelectorAll('#evChips .ct-sub[data-subkey]').forEach(function(node){
    var key=node.getAttribute('data-subkey')||'';
    if(key.indexOf('/')<0)return;
    var p=key.split('/'), picked=0, total=0;
    tree.forEach(function(g){
      if(g.id!==p[0])return;
      g.subgroups.forEach(function(sg){
        if(sg.id!==p[1])return;
        sg.items.forEach(function(it){total++;if(selHas(it.id))picked++;});
      });
    });
    var c=node.querySelector('.ct-lv-cnt');
    if(c)c.textContent=picked+'/'+total;
  });
  updateTagTip();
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
  scheduleTagSave();
}

/* 事件级设置（静默分钟） */
function tagSetEventCfg(k, field, val){
  var ev=tagEventById(k); if(ev)ev[field]=val;
  var cfg=tagData.event_cfg[k]=tagData.event_cfg[k]||{};
  cfg[field]=val;
  renderEventChips();
  scheduleTagSave();
}

/* 单个事件：变更了是否要发送 */
function tagSetEventSend(k, on){
  var ev=tagEventById(k); if(ev)ev.enabled=!!on;
  var cfg=tagData.event_cfg[k]=tagData.event_cfg[k]||{};
  cfg.enabled=!!on;
  renderEventChips();
  renderContentPanel();
  if(typeof loadNotifyStats==='function') loadNotifyStats();
  scheduleTagSave();
}

/* 主题整组开关：启用/停用该主题下的所有事件 */
function tagSetGroupSend(tid, on){
  var t=themeById(tid);
  if(!t)return;
  (tagData.events||[]).forEach(function(e){
    if(t.ev.indexOf(e.group)<0)return;
    e.enabled=!!on;
    var cfg=tagData.event_cfg[e.id]=tagData.event_cfg[e.id]||{};
    cfg.enabled=!!on;
  });
  renderEventChips();
  renderContentPanel();
  if(typeof loadNotifyStats==='function') loadNotifyStats();
  scheduleTagSave();
}

/* 恢复默认勾选（全局一份） */
function tagResetCurrent(){
  var def=tagData.defaults;
  if(!Array.isArray(def)||!def.length){showPopup('没有默认勾选','error');return}
  tagData.selection=def.slice();
  renderContentPanel();
  renderEventChips();
  scheduleTagSave();
  showPopup('已恢复默认勾选，正在自动保存','success');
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
    // 首次进入默认展示第一个主题，之后保持用户当前主题
    if(!selTheme){
      var t=(ev?themeByEventGroup(ev.group):null)||TAG_THEMES[0];
      selTheme=t.id;
      if(!ev){
        var first=(tagData.events||[]).filter(function(e){return t.ev.indexOf(e.group)>=0;})[0];
        currentEv=first?first.id:'';
      }
    }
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
