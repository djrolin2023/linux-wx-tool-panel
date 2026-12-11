/* ============================================================
   乾明Linux微信运维管理面板 - 管理后台核心框架
   作者：乾明工作室 
   ============================================================ */

// ── 全局状态 ──
var currentNetworkData = {};
var chartMain = null;
var monitorTimerId = null;
var chartHistory = {labels:[], cpu:[], mem:[], disk:[]};
var MAX_CHART_POINTS = 60;
var tplData = {};
var proxyData = null;
var gPorts = {};
var lastCmd = null;
var _statusDebounce = null;   // loadStatus 防抖
var _statusLastFetch = 0;     // loadStatus 上次请求时间

// ── 全局 fetch 包装：统一 401/session 过期处理 + 网络错误提示 ──
// 用法：fetchAPI(url, opts?) 返回 Promise<Response>，已处理 401
// 被 6 个模块 16 处分散判断替换，一处集中维护
var _sessionRedirecting = false;  // 防抖：多个并发 fetch 同时 401 只跳一次
function fetchAPI(url, opts){
  // CSRF double-submit：自动读取 csrf_token cookie 并注入 X-CSRF-Token header
  var headers = Object.assign({}, opts ? (opts.headers || {}) : {});
  var cookieParts = document.cookie.split(';').map(function(s){ return s.trim(); });
  var csrfEntry = cookieParts.filter(function(s){ return s.indexOf('csrf_token=') === 0; })[0];
  var csrf = csrfEntry ? csrfEntry.split('=')[1] : '';
  if(csrf){ headers['X-CSRF-Token'] = csrf; }
  opts = opts || {};
  opts.headers = headers;

  return fetch(url, opts).then(function(r){
    if(r.status === 401){
      if(!_sessionRedirecting){
        _sessionRedirecting = true;
        showAlert('登录已过期，请重新登录', 'warning');
        setTimeout(function(){ window.location.href = '/login'; }, 800);
      }
      throw new Error('session_expired');
    }
    return r;
  }).catch(function(e){
    // 网络层错误（非 401）：统一提示
    if(e.message !== 'session_expired' && !e._silent){
      showAlert('网络请求失败: ' + (e.message || '连接异常'), 'error');
    }
    throw e;
  });
}

// ── CSRF：所有同源写请求自动注入 X-CSRF-Token ──
// fetchAPI 已注入；这里兜住各页面直接调用 fetch 的写请求。
(function(){
  if(window.__csrfFetchWrapped)return;
  window.__csrfFetchWrapped=true;
  var origFetch=window.fetch.bind(window);
  window.fetch=function(input,init){
    try{
      var url=typeof input==='string'?input:(input&&input.url)||'';
      var sameOrigin=url.indexOf('/')===0||url.indexOf(location.origin)===0;
      var method=((init&&init.method)||(input&&input.method)||'GET').toUpperCase();
      if(sameOrigin&&['GET','HEAD','OPTIONS'].indexOf(method)<0){
        var m=document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
        if(m){
          var h=new Headers((init&&init.headers)||(input instanceof Request?input.headers:undefined));
          if(!h.has('X-CSRF-Token')){
            h.set('X-CSRF-Token',decodeURIComponent(m[1]));
            init=Object.assign({},init||{},{headers:h});
          }
        }
      }
    }catch(e){}
    return origFetch(input,init);
  };
})();

// ── confirm_() 统一替代：返回 Promise<boolean>
function confirm_(msg, title){
  return new Promise(function(resolve){
    showPopup(msg, 'info', {
      title: title || '请确认',
      buttons: [{
        text: '取消',
        cls: 'btn-cancel',
        onClick: function(){ resolve(false); }
      }, {
        text: '确认',
        cls: 'btn-primary',
        danger: title === '危险操作' || /删除|清空|重置/.test(msg),
        onClick: function(){ resolve(true); }
      }]
    });
  });
}

// ── 主题管理 ──
function initTheme(){
  // 先用本地值即时应用（首屏已由服务端注入，这里兜底），随后以服务端为准同步（跨域名共享）
  var local = localStorage.getItem('admin_theme');
  if(local) applyTheme(local);
  fetchAPI('/api/theme', {cache:'no-store'})
    .then(function(r){return r.json()})
    .then(function(d){
      if(d && d.theme){
        localStorage.setItem('admin_theme', d.theme);
        applyTheme(d.theme);
      }
    })
    .catch(function(){});
}

function setTheme(theme){
  localStorage.setItem('admin_theme', theme);
  applyTheme(theme);
  // 持久化到服务端，跨域名 / 刷新均生效
  try{
    fetchAPI('/api/theme', {
      method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'theme='+encodeURIComponent(theme)
    }).catch(function(){});
  }catch(e){}
}

function applyTheme(theme){
  document.documentElement.setAttribute('data-theme', theme);
  // Update active button
  document.querySelectorAll('.theme-btn').forEach(function(b){
    b.classList.toggle('active', b.getAttribute('data-theme') === theme);
  });
}

// ── 页面路径 ←→ section 映射（扁平化一级路径路由）──
// section 名即左侧菜单 data-section；地址栏用一级路径
var sectionToPath = {
  'dashboard':'/', 'services':'/services', 'basic':'/basic', 'network':'/network', 'domain':'/domain',
  'ssl':'/ssl', 'notify':'/notify', 'ddns':'/ddns', 'openclaw':'/openclaw',
  'tools':'/diagnostic', 'memotrace':'/memotrace',
  'backup':'/backup', 'about':'/about', 'legal':'/legal', 'memos':'/memos',
  'appbuild':'/appbuild'
};
var pathToSection = {};
Object.keys(sectionToPath).forEach(function(sec){
  var p = sectionToPath[sec];
  pathToSection[p === '/' ? '/' : p.replace(/\/$/,'')] = sec;
});
// 旧菜单/书签路径别名（与后端 CONFIG_SECTIONS 的 tools/memotrace-page 兼容，避免直接访问 404）
pathToSection['/tools'] = 'tools';
pathToSection['/memotrace-page'] = 'memotrace';

// 根据当前地址栏 pathname 解析出应显示的 section（无匹配则仪表盘）
function sectionFromPath(){
  var p = location.pathname || '/';
  if(p.length > 1 && p.charAt(p.length-1) === '/') p = p.slice(0, -1);
  if(p === '' || p === '/') return 'dashboard';
  return pathToSection[p] || 'dashboard';
}

// 根据 section 得到地址栏路径
function pathFromSection(sec){
  return sectionToPath[sec] || '/';
}

// ── 清除浏览器缓存并强制刷新（等效 Ctrl+F5），停留在当前页（沿用当前地址栏路径）──
// 注意：不在 URL 上追加时间戳参数（避免地址栏出现 ?_cc=xxx），
// 改为先清掉地址栏上可能残留的 _cc，再 location.reload() 重新加载。
// 配合服务端对 HTML/CSS/JS 的 no-store / 文件 mtime 版本号，reload 即会重新拉取最新资源。
function clearPanelCache(){
  var btn = document.getElementById('clearCacheBtn');
  if(btn){ btn.disabled = true; btn.innerHTML = '&#x231B; 清理中…'; }
  function reloadBust(){
    // 清理地址栏中可能残留的 _cc 时间戳，保持 URL 干净
    var cleanSearch = (location.search || '').replace(/[?&]_cc=\d+/g, '');
    if(cleanSearch === '?') cleanSearch = '';
    try{
      history.replaceState(null, '', location.pathname + cleanSearch + location.hash);
    }catch(e){}
    // 强制从服务器重新加载（绕过本地文档缓存）
    location.reload(true);
  }
  try{
    if('caches' in window && window.caches && typeof caches.keys === 'function'){
      caches.keys().then(function(ks){
        return Promise.all(ks.map(function(k){ return caches.delete(k); }));
      }).then(reloadBust).catch(reloadBust);
    } else {
      reloadBust();
    }
  }catch(e){
    reloadBust();
  }
}

// ── 初始化 ──
document.addEventListener('DOMContentLoaded',function(){
  initTheme();
  updateTime();
  var _clockTimer = null;
  function _startClock(){
    if(_clockTimer) clearInterval(_clockTimer);
    _clockTimer = setInterval(updateTime, 1000);
  }
  _startClock();
  document.addEventListener('visibilitychange', function(){
    if(document.hidden){ if(_clockTimer){ clearInterval(_clockTimer); _clockTimer = null; } }
    else{ _startClock(); if(_statusTimer){ clearInterval(_statusTimer); _statusTimer=null; _statusTimer=setInterval(function(){ loadStatus(false); }, 30000); } }
  });
  document.addEventListener('pagehide', function(){
    if(_clockTimer){ clearInterval(_clockTimer); _clockTimer = null; }
    if(_statusTimer){ clearInterval(_statusTimer); _statusTimer = null; }
  });
  initSidebar();

  // 根据地址栏 pathname 立即显示对应 section（不依赖数据加载，避免先闪仪表盘/停留在错误页）
  function showSectionByPath(){
    var sec = sectionFromPath();
    // 统一由 <html data-section> 驱动 CSS 显隐（首帧已由服务端 CSS 控制，此处同步保持一致）
    document.documentElement.setAttribute('data-section', sec);
    // 兼容：保留对个别非标准节点的兜底（CSS 已覆盖，这里仅作保险）
    var dashEl = document.getElementById('dashboard');
    if(dashEl) dashEl.style.display = (sec==='dashboard') ? 'block' : 'none';
    // 同步左侧菜单高亮
    document.querySelectorAll('.nav-item').forEach(function(x){
      x.classList.toggle('active', x.getAttribute('data-section')===sec);
    });
    document.querySelectorAll('.submenu-item').forEach(function(x){
      x.classList.toggle('active', x.getAttribute('data-section')===sec);
    });
    setBreadcrumb(breadcrumbMap[sec]||'仪表盘');
    if(sec!=='dashboard') switchSection(sec, true);
    return sec;
  }

  // 浏览器前进/后退：按地址栏路径恢复对应 section
  window.addEventListener('popstate', showSectionByPath);

  // 立即按当前路径渲染（刷新/清除缓存停留在当前页，不会跳回仪表盘）
  showSectionByPath();

  // 并行加载：配置 + 状态（互不依赖）
  Promise.all([loadConfig(), loadStatus()])
    .then(function(){
      // 数据到了再确保一次当前 section 正确（防止竞态）
      var sec = sectionFromPath();
      if(sec!=='dashboard') switchSection(sec, true);
      setTimeout(function(){
        initChart();
        loadHistory();
        refreshMonitor();
        startMonitorTimer();
      }, 50);
    })
    .catch(function(){
      // 即使数据加载失败，也确保停在地址栏对应的页面
      showSectionByPath();
    });

  var _statusTimer = null;
  _statusTimer = setInterval(function(){ loadStatus(false); }, 30000);
  // 初始加载一次（首屏渲染后立即拉状态）
  loadStatus(false);
});

// ── 侧边栏导航 ──
var breadcrumbMap = {
  'dashboard':'仪表盘','services':'服务配置','basic':'基础配置','network':'网络端口',
  'domain':'域名反代','ssl':'SSL证书','notify':'通知配置',
  'ddns':'DDNS','tools':'诊断工具',  'memotrace':'留痕','backup':'备份管理','overview':'系统概况',
  'openclaw':'小龙虾 · AI 智能体','about':'关于系统','legal':'维权助手',
  'memos':'Memos 笔记','appbuild':'APP 打包'
};

function initSidebar(){
  var items=document.querySelectorAll('.nav-item');
  items.forEach(function(item){
    item.addEventListener('click',function(){
      // 后台多页模式：.nav-item 已是 <a href> 真实链接，直接放行跳转
      if(this.tagName === 'A' && this.getAttribute('href')) return;
      // 如果是 has-submenu 类型，切换子菜单展开 + 导航到默认子项
      if(this.classList.contains('has-submenu')){
        var submenu=this.nextElementSibling;
        if(submenu && submenu.classList.contains('submenu')){
          var wasOpen = submenu.classList.contains('open');
          if(wasOpen){
            // 已展开：折叠
            this.classList.remove('open');
            submenu.classList.remove('open');
          } else {
            // 未展开：展开 + 导航到第一个活跃子菜单
            this.classList.add('open');
            this.classList.add('active');
            submenu.classList.add('open');
            // 找到第一个 .submenu-item 并触发其导航
            var defaultItem = submenu.querySelector('.submenu-item.active') || submenu.querySelector('.submenu-item');
            if(defaultItem){
              // 更新面包屑并切换 section
              var section = defaultItem.getAttribute('data-section');
              switchSection(section);
            }
          }
        }
        return;
      }

      items.forEach(function(x){x.classList.remove('active')});
      this.classList.add('active');

      // 同时激活父级 has-submenu
      var parentSubmenu=this.closest('.submenu');
      if(parentSubmenu){
        var parentItem=parentSubmenu.previousElementSibling;
        if(parentItem && parentItem.classList.contains('has-submenu')){
          parentItem.classList.add('active');
        }
        // 同级 submenu-item 去激活
        parentSubmenu.querySelectorAll('.submenu-item').forEach(function(s){s.classList.remove('active')});
        this.classList.add('active');
      }

      var section=this.getAttribute('data-section');
      switchSection(section);
      if(window.innerWidth<=768) toggleSidebar(false);
    });
  });

  // submenu-item 点击
  document.querySelectorAll('.submenu-item').forEach(function(si){
    si.addEventListener('click',function(e){
      e.stopPropagation();
      // deactivate all nav-items
      document.querySelectorAll('.nav-item').forEach(function(x){x.classList.remove('active')});
      // deactivate all submenu-items first
      document.querySelectorAll('.submenu-item').forEach(function(s){s.classList.remove('active')});
      this.classList.add('active');
      // activate parent + ensure submenu is open
      var parentSubmenu=this.closest('.submenu');
      if(parentSubmenu){
        var parentItem=parentSubmenu.previousElementSibling;
        if(parentItem && parentItem.classList.contains('has-submenu')){
          parentItem.classList.add('active');
          parentItem.classList.add('open');
          parentSubmenu.classList.add('open');
        }
      }
      var section=this.getAttribute('data-section');
      switchSection(section);
      if(window.innerWidth<=768) toggleSidebar(false);
    });
  });

  var btn=document.getElementById('mobileMenuBtn');
  if(btn) btn.addEventListener('click',function(){toggleSidebar();});
  var overlay=document.getElementById('sidebarOverlay');
  if(overlay) overlay.addEventListener('click',function(){toggleSidebar(false);});
}

function toggleSidebar(force){
  var sb=document.getElementById('sidebar');
  if(typeof force==='boolean'){sb.classList.toggle('open',force)}
  else{sb.classList.toggle('open')}
}

function setBreadcrumb(title){
  var el=document.getElementById('breadcrumbTitle');
  if(el)el.textContent=title;
}

function switchSection(section, skipPush){
  // 更新地址栏路径（菜单点击时改路径；初始化/前进后退时已对则跳过）
  if(!skipPush){
    var target = pathFromSection(section);
    if(target && target !== location.pathname){
      history.pushState({section:section}, '', target);
    }
  }
  // 统一由 <html data-section> 驱动 CSS 显隐（与服务端注入的首帧 CSS 一致，避免与 !important 冲突）
  document.documentElement.setAttribute('data-section', section);
  var realSection = section;
  setBreadcrumb(breadcrumbMap[section]||section);
  switch(realSection){
    case 'dashboard': refreshMonitor();break;
    case 'services': if(window.initServices) window.initServices(); break;
    case 'basic': loadRdpBasic(); break;
    case 'network': loadNetwork();break;
    case 'domain': fillEnvToggles(['DOMAIN_ENABLED','NGINX_ENABLED']); loadProxy();break;
    case 'ssl': fillEnvToggles(['SSL_ENABLED','SSL_AUTO_RENEW']); loadSSLInfo();break;
    case 'notify': fillEnvToggles(['NOTIFY_ENABLED']); loadChannels(); loadTemplates();break;
    case 'ddns': fillEnvToggles(['DDNS_ENABLED']); loadNetwork();break;
    case 'tools': loadTools();break;
    case 'memotrace':
      loadMemotrace();
      break;
    case 'backup': loadBackups();loadWechatBackups();loadBackupCurrentConfig();if(typeof loadBackupConfig==='function')loadBackupConfig();if(typeof sysSchedRefresh==='function')sysSchedRefresh();if(typeof backupTab==='function')backupTab('local');if(typeof loadRemoteBackups==='function')loadRemoteBackups();break;
    case 'overview': loadOverview();break;
    case 'openclaw': loadOpenclaw();break;
    case 'about': break;
    case 'legal': loadLegal(); break;
    case 'memos': if(typeof loadMemosPage==='function') loadMemosPage(); break;
    case 'appbuild': if(typeof loadAppBuild==='function') loadAppBuild(); break;
  }
}

// ── UI 工具 ──
function updateTime(){
  var el=document.getElementById('timeDisplay');
  if(el)el.textContent=new Date().toLocaleString('zh-CN');
}

function showAlert(msg,type){
  var old=document.querySelector('.toast-container');if(old)old.remove();
  var wrap=document.createElement('div');wrap.className='toast-container';
  var t=document.createElement('div');t.className='toast toast-'+(type||'info');
  t.textContent=msg;wrap.appendChild(t);document.body.appendChild(wrap);
  setTimeout(function(){wrap.remove()},3000);
}

/* 居中模态弹层：
   - 普通 info/success：点击“关闭”关闭
   - error：停留需手动关闭，支持复制错误信息
   - opts.buttons 存在 → confirm 模式：用自定义按钮（支持 danger 样式），不自动关闭
   - opts.title 可设置标题栏文字（默认：confirm 时取 buttons[最后一个].text 或 icon+type）
*/
function showPopup(msg, type, opts){
  opts = opts || {};
  var old = document.querySelector('.modal-overlay-msg'); if (old) old.remove();
  var overlay = document.createElement('div');
  overlay.className = 'modal-overlay-msg';
  var card = document.createElement('div');
  card.className = 'modal-card modal-' + (type || 'info');
  var isError = (type === 'error');
  var icon = isError ? '❌' : (type === 'success' ? '✅' : 'ℹ️');
  var isConfirm = !!(opts.buttons && opts.buttons.length);
  var m = document.createElement('div'); m.className = 'modal-msg'; m.textContent = msg;
  var actions = document.createElement('div'); actions.className = 'modal-actions';

  if (isConfirm) {
    // confirm 模式：用 opts.buttons 自定义按钮，不自动关闭
    opts.buttons.forEach(function(b){
      var btn = document.createElement('button');
      btn.textContent = b.text;
      if (b.danger) {
        btn.className = 'btn btn-danger btn-sm';
      } else {
        btn.className = 'btn btn-sm ' + (b.cls || 'btn-primary');
      }
      btn.onclick = function(){
        if (b.onClick) b.onClick();
        if (overlay.parentNode) overlay.remove();
      };
      actions.appendChild(btn);
    });
  } else if (isError) {
    // error 模式：复制 + 关闭
    var copyBtn = document.createElement('button');
    copyBtn.className = 'btn btn-primary btn-sm'; copyBtn.textContent = '复制错误信息';
    copyBtn.onclick = function(){
      var copyIt = function(){ copyBtn.textContent = '已复制 ✓'; setTimeout(function(){ copyBtn.textContent = '复制错误信息'; }, 1500); };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(msg).then(copyIt).catch(function(){ if (!fallbackCopy(msg)) alert('复制失败，请手动选择文本复制'); });
      } else if (!fallbackCopy(msg)) {
        alert('复制失败，请手动选择文本复制');
      }
    };
    var closeBtn = document.createElement('button');
    closeBtn.className = 'btn btn-default btn-sm'; closeBtn.textContent = '关闭';
    closeBtn.onclick = function(){ overlay.remove(); };
    actions.appendChild(copyBtn);
    actions.appendChild(closeBtn);
  } else {
    // 普通 info/success：仅通过关闭按钮关闭
    var closeBtn2 = document.createElement('button');
    closeBtn2.className = 'btn btn-default btn-sm'; closeBtn2.textContent = '关闭';
    closeBtn2.onclick = function(){ overlay.remove(); };
    actions.appendChild(closeBtn2);
  }

  card.innerHTML = '<div class="modal-icon">' + icon + '</div>';
  if (opts.title) {
    card.innerHTML += '<div class="modal-title">' + opts.title + '</div>';
  }
  card.appendChild(m);
  card.appendChild(actions);
  overlay.appendChild(card);
  document.body.appendChild(overlay);
}

function fallbackCopy(text){
  try {
    var ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.top = '-9999px'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.focus(); ta.select();
    var ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch (e) { return false; }
}

function esc(s){return (s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}
function escapeJs(s){return s.replace(/\\/g,'\\\\').replace(/'/g,"\\'");}

// ── 配置加载/保存 ──
// 进入具体页面时，按 key 列表从 /env.sh 重新回填开关（兜底 loadConfig，避免显示状态与实际不符）
function fillEnvToggles(keys){
  if(!keys || !keys.length) return;
  fetch('/env.sh?t='+Date.now()).then(function(r){return r.text()}).then(function(text){
    var m={};
    text.split('\n').forEach(function(line){
      var mm=line.match(/^(\w+)=["']?(.*?)["']?\s*$/);if(mm)m[mm[1]]=mm[2];
    });
    // 程序化回填期间置标志：change 监听器（如 notify 的即时存盘 toggleNotify）应跳过网络保存、
    // 只保留 UI 联动（修复 BUG-1：页面一打开就自动 POST 写配置、静默覆盖）
    window.__envFill = true;
    try {
      keys.forEach(function(id){
        var el=document.getElementById(id);if(!el)return;
        var v=m[id]||'false';
        if(el.type==='checkbox'){el.checked=(v==='true');el.dispatchEvent(new Event('change'));}
        else{el.value=v;}
      });
    } finally { window.__envFill = false; }
  }).catch(function(e){console.log('fillEnvToggles error',e)});
}

function loadConfig(){
  return fetch('/env.sh?t='+Date.now()).then(function(r){return r.text()}).then(function(text){
    var lines=text.split('\n');
    // 程序化回填：同 fillEnvToggles，防止触发 checkbox 即时存盘监听（BUG-1）
    window.__envFill = true;
    try {
      lines.forEach(function(line){
        var m=line.match(/^(\w+)=["']?(.*?)["']?\s*$/);if(!m)return;
        var k=m[1],v=m[2],el=document.getElementById(k);
        if(el){if(el.type==='checkbox'){el.checked=(v==='true');el.dispatchEvent(new Event('change'))}else el.value=v}
      });
    } finally { window.__envFill = false; }
    var h=text.match(/^VNC_PORT.*?(\d+)/m);
    var hd=document.getElementById('hostnameDisplay');
    if(hd)hd.textContent='VNC:'+(h?h[1]:'5901');
  }).catch(function(e){console.log(e)});
}

// 基础配置页 RDP 卡片：填充域名/IPv6/端口/登录用户
function loadRdpBasic(){
  fetchAPI('/api/rdp_info?t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    var port=d.rdp_port||'3389';
    var dom=d.domain||'';
    var set=function(id,v){var el=document.getElementById(id);if(el)el.textContent=v;};
    set('rdpPortBasic',port);
    set('rdpDomainBasic',(dom?dom:'(未配置域名)'));
    set('rdpIpv6Basic',(d.ipv6?('['+d.ipv6+']'):'未分配（仅 IPv4）'));
    var ru=document.getElementById('RDP_USER');
    if(ru && !ru.value) ru.value=(d.rdp_user||'Administrator');
  }).catch(function(e){console.log('loadRdpBasic error',e)});
}

// ── 两步验证 TOTP 管理 ──
var _qrCodePromise=null;
function _ensureQRCode(){
  if(window.QRCode)return Promise.resolve();
  if(!_qrCodePromise){
    _qrCodePromise=new Promise(function(res,rej){
      var s=document.createElement('script');
      s.src='https://cdn.jsdelivr.net/npm/qrcodejs@1.0.0/qrcode.min.js';
      s.onload=res;s.onerror=function(){rej(new Error('qrcode.js 加载失败'))};
      document.head.appendChild(s);
    });
  }
  return _qrCodePromise;
}
function totpStatusRefresh(){
  fetchAPI('/api/totp_status').then(function(r){return r.json()}).then(function(d){
    var badge=document.getElementById('totpStatusBadge');
    var bindBtn=document.getElementById('totpBindBtn');
    var unbindBtn=document.getElementById('totpUnbindBtn');
    if(d.bound){
      if(badge){badge.textContent='已启用 ✓';badge.style.background='rgba(34,197,94,.18)';badge.style.color='var(--ok)';}
      if(bindBtn)bindBtn.style.display='none';
      if(unbindBtn)unbindBtn.style.display='';
    }else{
      if(badge){badge.textContent='未启用';badge.style.background='rgba(148,163,184,.15)';badge.style.color='var(--text-muted)';}
      if(bindBtn)bindBtn.style.display='';
      if(unbindBtn)unbindBtn.style.display='none';
    }
    var gen=document.getElementById('recoveryGenBtn');
    if(gen)gen.style.display=d.bound?'':'none';
    recoveryStatusRefresh();
  }).catch(function(){});
}
function recoveryStatusRefresh(){
  var badge=document.getElementById('recoveryBadge');
  var hint=document.getElementById('recoveryHint');
  var gen=document.getElementById('recoveryGenBtn');
  fetchAPI('/api/totp_recovery_status').then(function(r){return r.json()}).then(function(d){
    if(!d||!d.success)return;
    if(!d.enabled){
      if(badge){badge.textContent='未启用';badge.className='mfa-badge off';}
      if(hint)hint.textContent='需要先启用两步验证（TOTP）。';
      if(gen)gen.style.display='none';
      return;
    }
    if(badge){
      badge.textContent=d.remaining>0?('剩余 '+d.remaining+' 个'):'未生成';
      badge.className='mfa-badge '+(d.remaining>0?'ok':'need');
    }
    if(hint)hint.textContent=d.remaining>0
      ?('已生成 '+d.total+' 个，剩余 '+d.remaining+' 个可用。重新生成会使旧码立即失效。')
      :'尚未生成恢复码。建议生成并保存在离线位置。';
    if(gen)gen.style.display='';
  }).catch(function(){});
}
function recoveryShowGen(){
  var area=document.getElementById('recoveryGenArea');
  var msg=document.getElementById('recoveryMsg');
  if(area)area.style.display='';
  if(msg){msg.textContent='';}
  var i=document.getElementById('recoveryTotpCode');
  if(i){i.value='';i.focus();}
}
function recoveryHideGen(){
  var area=document.getElementById('recoveryGenArea');
  var msg=document.getElementById('recoveryMsg');
  if(area)area.style.display='none';
  if(msg)msg.textContent='';
}
function recoveryGenerate(){
  var input=document.getElementById('recoveryTotpCode');
  var msg=document.getElementById('recoveryMsg');
  var code=input?input.value.trim():'';
  if(!/^\d{6}$/.test(code)){
    if(msg){msg.textContent='请输入当前 6 位验证码';msg.style.color='var(--err)';}
    return;
  }
  if(msg){msg.textContent='生成中…';msg.style.color='var(--text-muted)';}
  fetchAPI('/api/totp_recovery_generate',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'code='+encodeURIComponent(code)})
  .then(function(r){return r.json()}).then(function(d){
    if(!d.success){
      if(msg){msg.textContent=d.msg||d.error||'生成失败';msg.style.color='var(--err)';}
      return;
    }
    recoveryHideGen();
    window.__recoveryPlain=d.codes.join('\n');
    var box=document.getElementById('recoveryCodes');
    if(box){
      box.style.display='';
      box.innerHTML='<div style="font-size:.75rem;color:var(--err);margin-bottom:8px">⚠️ 只显示这一次，请立即保存到离线位置</div>'+
        '<pre style="margin:0;padding:10px;background:var(--bg-light);border:1px solid var(--border);border-radius:6px;font-size:.8rem;line-height:1.8;overflow:auto">'+d.codes.join('\n')+'</pre>'+
        '<div class="mfa-actions" style="justify-content:flex-end;margin-top:8px"><button type="button" class="btn btn-default btn-sm" onclick="recoveryCopy()">复制全部</button></div>';
    }
    if(msg){msg.textContent='已生成，旧恢复码已失效';msg.style.color='var(--ok)';}
    recoveryStatusRefresh();
  }).catch(function(){
    if(msg){msg.textContent='网络请求失败';msg.style.color='var(--err)';}
  });
}
function recoveryCopy(){
  var text=window.__recoveryPlain||'';
  if(!text)return;
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(function(){showAlert('已复制恢复码','success');})
      .catch(function(){showAlert('复制失败，请手动选择','error');});
  }else{
    showAlert('请手动选择复制','warning');
  }
}
function _totpCodeInputs(){
  return Array.prototype.slice.call(document.querySelectorAll('.totp-code-digit'));
}
function totpCodeClear(){
  var inputs=_totpCodeInputs();
  inputs.forEach(function(input){input.value='';});
  if(inputs[0])inputs[0].focus();
}
function totpCodeValue(){
  return _totpCodeInputs().map(function(input){return input.value;}).join('');
}
function totpCodeInput(e,index){
  var input=e.target;
  var digits=input.value.replace(/\D/g,'');
  var inputs=_totpCodeInputs();
  if(digits.length>1){
    digits=digits.slice(0,6);
    inputs.forEach(function(item,i){item.value=digits[i]||'';});
    inputs[Math.min(digits.length,6)-1].focus();
    return;
  }
  input.value=digits;
  if(digits&&index<5)inputs[index+1].focus();
}
function totpCodeKeydown(e,index){
  var inputs=_totpCodeInputs();
  if(e.key==='Backspace'&&!e.target.value&&index>0){
    inputs[index-1].value='';inputs[index-1].focus();e.preventDefault();
  }else if(e.key==='Enter'){
    e.preventDefault();totpConfirm();
  }
}
function totpCodePaste(e){
  var text=(e.clipboardData||window.clipboardData).getData('text');
  var digits=text.replace(/\D/g,'').slice(0,6);
  if(!digits)return;
  e.preventDefault();
  var inputs=_totpCodeInputs();
  inputs.forEach(function(input,i){input.value=digits[i]||'';});
  inputs[Math.min(digits.length,6)-1].focus();
}
function totpStartBind(){
  fetchAPI('/api/totp_bind_start',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:''}).then(function(r){return r.json()}).then(function(d){
    if(!d.success){showAlert(d.msg||d.error||'启动失败','error');return;}
    var area=document.getElementById('totpBindArea');
    area.style.display='';
    document.getElementById('totpBindMsg').textContent='';
    document.getElementById('totpSecret').textContent=d.secret;
    totpCodeClear();
    _ensureQRCode().then(function(){
      var qr=document.getElementById('totpQr');qr.innerHTML='';
      new QRCode(qr,{text:d.uri,width:220,height:220,correctLevel:QRCode.CorrectLevel.M});
    }).catch(function(){
      var qr=document.getElementById('totpQr');
      qr.innerHTML='<div style="padding:20px;background:var(--bg);border-radius:8px;color:var(--text-muted);text-align:center;font-size:.78rem">二维码库加载失败<br>请手动输入密钥：<code>'+d.secret+'</code></div>';
    });
  }).catch(function(e){showAlert('请求失败: '+e.message,'error');});
}
function totpConfirm(){
  var code=totpCodeValue();
  if(!/^\d{6}$/.test(code)){showAlert('请输入完整的 6 位数字验证码','error');return;}
  fetchAPI('/api/totp_bind_confirm',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'code='+code}).then(function(r){return r.json()}).then(function(d){
    var msg=document.getElementById('totpBindMsg');
    if(d.success){
      msg.textContent='✅ 绑定成功！下次登录就需要两步验证了';msg.style.color='var(--ok)';
      setTimeout(function(){
        document.getElementById('totpBindArea').style.display='none';
        totpStatusRefresh();
      },1200);
    }else{
      msg.textContent=d.msg||d.error||'验证失败';msg.style.color='var(--err)';
      var inputs=_totpCodeInputs();if(inputs[0])inputs[0].focus();
    }
  }).catch(function(e){showAlert('请求失败','error');});
}
function totpUnbind(){
  confirm_('禁用后，下次登录将只需要密码。确定禁用两步验证吗？','禁用两步验证').then(function(ok){
    if(!ok)return;
    fetchAPI('/api/totp_unbind',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:''}).then(function(r){return r.json()}).then(function(d){
      if(d.success){showAlert('已禁用两步验证','success');}
      else{showAlert(d.msg||d.error||'禁用失败','error');}
      totpStatusRefresh();
    });
  });
}
function totpCancel(){
  document.getElementById('totpBindArea').style.display='none';
}

// ── 账号管理：密码、手机号、邮箱 ──
function loadAccount(){
  smsRefresh();
  emailRefresh();
}

// ── 安全中心：二次验证与登录策略 ──
function loadMfa(){
  totpStatusRefresh();
  webauthnRefresh();
  loginSecRefresh();
}

// ── 登录验证策略（MFA 触发阈值 / 短信登录 / 扫码登录开关）──
function loginSecRefresh(){
  fetchAPI('/api/login_security',{cache:'no-store'}).then(function(r){return r.json()}).then(function(d){
    if(!d || !d.success) return;
    var thr=document.getElementById('mfaFailThreshold');
    if(thr && typeof d.mfa_fail_threshold!=='undefined') thr.value=d.mfa_fail_threshold;
    var s=document.getElementById('enableSmsLogin'); if(s) s.checked=!!d.enable_sms_login;
    var c=document.getElementById('enableScanLogin'); if(c) c.checked=!!d.enable_scan_login;
  }).catch(function(){});
}
function loginSecSave(){
  var msg=document.getElementById('loginSecMsg');
  var thr=parseInt(document.getElementById('mfaFailThreshold').value,10);
  if(isNaN(thr)||thr<0||thr>5){ showAlert('阈值需为 0~5 的整数','error'); return; }
  var body='mfa_fail_threshold='+thr
    +'&enable_sms_login='+(document.getElementById('enableSmsLogin').checked?'1':'0')
    +'&enable_scan_login='+(document.getElementById('enableScanLogin').checked?'1':'0');
  fetchAPI('/api/login_security',{method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body})
    .then(function(r){return r.json()}).then(function(d){
      if(d && d.success){
        if(msg){msg.textContent='已保存';msg.style.color='var(--success)';}
        showAlert('登录策略已保存','success');
        setTimeout(function(){ if(msg){msg.textContent='';} },2500);
      } else {
        showAlert((d&&d.error)||'保存失败','error');
      }
    }).catch(function(){ showAlert('保存失败（网络错误）','error'); });
}

// ── 登录密码修改（安全中心独立入口，必须验证当前密码）──
function panelPasswordChange(){
  var current=document.getElementById('panelCurrentPassword').value;
  var next=document.getElementById('panelNewPassword').value;
  var confirm=document.getElementById('panelConfirmPassword').value;
  if(!current){showAlert('请输入当前登录密码','error');return;}
  if(next.length<8){showAlert('新密码至少需要 8 位','error');return;}
  if(next!==confirm){showAlert('两次输入的新密码不一致','error');return;}
  var btn=document.getElementById('panelPasswordBtn');
  btn.disabled=true;btn.textContent='保存中...';
  var body='current_password='+encodeURIComponent(current)
    +'&new_password='+encodeURIComponent(next)
    +'&confirm_password='+encodeURIComponent(confirm);
  fetchAPI('/api/panel_password_change',{method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body})
    .then(function(r){return r.json()}).then(function(d){
      if(d&&d.success){
        document.getElementById('panelCurrentPassword').value='';
        document.getElementById('panelNewPassword').value='';
        document.getElementById('panelConfirmPassword').value='';
        showAlert('登录密码已修改，请使用新密码重新登录','success');
        setTimeout(function(){window.location.href='/login';},1200);
      }else{
        btn.disabled=false;btn.textContent='确认修改';
        showAlert((d&&d.error)||'密码修改失败','error');
      }
    }).catch(function(){btn.disabled=false;btn.textContent='确认修改';});
}

// ── WebAuthn / Passkey ──
function webauthnRefresh(){
  fetchAPI('/api/webauthn_status').then(function(r){return r.json()}).then(function(d){
    var list=document.getElementById('webauthnList');
    var badge=document.getElementById('webauthnBadge');
    var btn=document.getElementById('webauthnBindBtn');
    if(!d.success){
      // 依赖缺失 → 换成安装按钮
      badge.className='mfa-badge need';badge.textContent='依赖缺失';
      btn.classList.remove('disabled');btn.disabled=false;
      btn.onclick=function(){installWebauthn()};
      btn.innerHTML='<span class="ico">📦</span> 安装相关依赖';
      list.innerHTML='';return;
    }
    var creds=d.credentials||[];
    if(creds.length===0){
      badge.className='mfa-badge off';badge.textContent='未绑定';
      btn.classList.remove('disabled');btn.disabled=false;
      btn.onclick=webauthnRegister;
      btn.innerHTML='<span class="ico">🔑</span> 新增 Passkey';
    }else{
      badge.className='mfa-badge ok';badge.textContent='已绑定 '+creds.length+' 个';
      btn.classList.remove('disabled');btn.disabled=false;
      btn.onclick=webauthnRegister;
      btn.innerHTML='<span class="ico">🔑</span> 新增 Passkey';
      list.innerHTML=creds.map(function(c){
        return '<div class="mfa-list-item"><span>🔑 '+c.nickname+' <small style="color:var(--text-muted)">'+(c.alg===-7?'ES256':'RS256')+'</small></span>'+
          '<button class="btn btn-default btn-sm" onclick="webauthnDelete(\''+encodeURIComponent(c.nickname)+'\')">删除</button></div>';
      }).join('');
    }
  }).catch(function(){});
}
function installWebauthn(){
  var btn=document.getElementById('webauthnBindBtn');
  confirm_('将下载并安装 Passkey 所需依赖，首次安装约需 2 MB。安装期间请保持页面打开，是否继续？','安装 Passkey 依赖').then(function(ok){
    if(!ok)return;
    btn.disabled=true;btn.innerHTML='<span class="ico">⏳</span> 正在准备安装...';
    fetchAPI('/api/install_webauthn',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:''}).then(function(r){return r.json()}).then(function(d){
      if(!d.success){
        btn.disabled=false;btn.innerHTML='<span class="ico">❌</span> 安装失败（点击重试）';btn.onclick=installWebauthn;
        showAlert(d.msg||d.error||'安装任务启动失败','error');return;
      }
      if(d.already){
        btn.disabled=false;btn.innerHTML='<span class="ico">✅</span> 已安装';btn.onclick=webauthnRegister;
        webauthnRefresh();return;
      }
      mtProgressModal('安装 Passkey 依赖','/api/task_progress?id='+encodeURIComponent(d.task),function(progress){
        btn.disabled=false;
        if(progress.success){
          btn.innerHTML='<span class="ico">✅</span> 已安装';
          btn.classList.remove('disabled');btn.onclick=webauthnRegister;
          setTimeout(function(){webauthnRefresh();},500);
        }else{
          btn.innerHTML='<span class="ico">❌</span> 安装失败（点击重试）';btn.onclick=installWebauthn;
          var result=progress.result||{};
          showAlert(result.error||progress.error||'安装失败，请检查网络后重试','error');
        }
      },{successStage:'安装完成',failureStage:'安装失败',successDetail:'Passkey 依赖已安装并通过验证'});
    }).catch(function(e){
      btn.disabled=false;btn.innerHTML='<span class="ico">❌</span> 请求失败（点击重试）';btn.onclick=installWebauthn;
      showAlert('请求失败: '+e.message,'error');
    });
  });
}
function webauthnRegister(){
  if(typeof navigator==='undefined'||!navigator.credentials){
    showAlert('当前浏览器不支持 Passkey / WebAuthn','error');return;
  }
  fetchAPI('/api/webauthn_reg_options',{method:'POST',body:''}).then(function(r){return r.json()}).then(function(d){
    if(!d.success){showAlert(d.msg||'启动失败','error');return;}
    var opts=_webauthnCreationOptions(d.options);
    return navigator.credentials.create({publicKey:opts}).then(function(cred){
      // credential 是浏览器对象，要手动 JSON 序列化（rawId/response 是 ArrayBuffer）
      var credObj={
        type:cred.type,id:cred.id,rawId:_bufToB64(cred.rawId),
        response:{
          attestationObject:_bufToB64(cred.response.attestationObject),
          clientDataJSON:_bufToB64(cred.response.clientDataJSON),
        }
      };
      var nickname=prompt('给这个 Passkey 起个名字（如：我的 Mac Touch ID）','Passkey');
      if(!nickname)return;
      return fetchAPI('/api/webauthn_reg_verify',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
        body:'challenge='+encodeURIComponent(d.challenge)+'&nickname='+encodeURIComponent(nickname)+'&credential='+encodeURIComponent(JSON.stringify(credObj))}).then(function(r){return r.json()});
    }).then(function(d){
      if(d&&d.success){showAlert('✅ Passkey 绑定成功！','success');webauthnRefresh();}
      else if(d)showAlert(d.msg||'验证失败','error');
    }).catch(function(e){if(e&&e.name==='NotAllowedError')showAlert('用户取消','warning');else showAlert('注册失败: '+(e.message||e),'error');});
  }).catch(function(e){showAlert('请求失败','error');});
}
function webauthnDelete(nickname){
  confirm_('删除后，该设备将无法继续用于 Passkey 登录。确定删除这个 Passkey 吗？','删除 Passkey').then(function(ok){
    if(!ok)return;
    fetchAPI('/api/webauthn_delete',{method:'POST',body:'nickname='+nickname}).then(function(r){return r.json()}).then(function(d){
      if(d.success){showAlert('已删除','success');webauthnRefresh();}else showAlert(d.msg||d.error||'删除失败','error');
    });
  });
}
function _bufToB64(buf){
  var bytes=new Uint8Array(buf||new ArrayBuffer(0));
  var bin='';for(var i=0;i<bytes.length;i++)bin+=String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
}
function _b64ToBuf(value){
  if(typeof value!=='string')return value;
  var base64=value.replace(/-/g,'+').replace(/_/g,'/');
  while(base64.length%4)base64+='=';
  var binary=atob(base64);
  var bytes=new Uint8Array(binary.length);
  for(var i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
  return bytes;
}
function _webauthnCreationOptions(options){
  if(!options||typeof options!=='object')throw new Error('Passkey 注册参数无效');
  var converted=Object.assign({},options);
  converted.challenge=_b64ToBuf(options.challenge);
  if(options.user)converted.user=Object.assign({},options.user,{id:_b64ToBuf(options.user.id)});
  converted.excludeCredentials=(options.excludeCredentials||[]).map(function(credential){
    return Object.assign({},credential,{id:_b64ToBuf(credential.id)});
  });
  return converted;
}

// ── SMS 短信验证码 ──
function smsOpen(){
  var modal=document.getElementById('smsConfig');
  modal.classList.add('open');
  smsRefresh();
  smsProviderOnChange();
  setTimeout(function(){document.getElementById('smsProvider').focus();},30);
}
function smsClose(){
  document.getElementById('smsConfig').classList.remove('open');
}
var _smsSavedProvider='';
var _smsHasSecret=false;
function accountMsg(id,text,ok){
  var el=document.getElementById(id);if(!el)return;
  el.textContent=text||'';el.style.color=ok?'var(--success)':'var(--danger,#f85149)';
}
function smsRefresh(){
  fetchAPI('/api/sms_status').then(function(r){return r.json()}).then(function(d){
    var providerSelect=document.getElementById('smsProvider');
    if(!providerSelect||!d.success)return;
    _smsSavedProvider=d.provider||'';
    var c=d.config||{};_smsHasSecret=!!c.has_secret;
    if(d.provider&&providerSelect.querySelector('option[value="'+d.provider+'"]'))providerSelect.value=d.provider;
    smsProviderOnChange();
    var values={smsAK:c.access_key,smsSign:c.sign_name,smsTpl:c.template_code,smsSdkApp:c.sdk_app_id,
      smsCustomEndpoint:c.endpoint,smsCustomParams:c.params,smsCustomHeaders:c.headers,
      smsCustomSuccessField:c.success_field,smsCustomSuccessValue:c.success_value};
    Object.keys(values).forEach(function(id){var el=document.getElementById(id);if(el&&typeof values[id]==='string')el.value=values[id];});
    if(c.request_type==='json')document.getElementById('smsCustomMethod').value='POST_JSON';
    else if(c.request_type==='form')document.getElementById('smsCustomMethod').value='POST_FORM';
    else if(c.method==='GET')document.getElementById('smsCustomMethod').value='GET';
    var sk=document.getElementById('smsSK');sk.value='';sk.placeholder=_smsHasSecret?'已保存，留空则不修改':'请输入密钥或密码';
    var badge=document.getElementById('smsBadge');
    badge.className='mfa-badge '+(d.phone_bound?'ok':'need');
    badge.textContent=d.phone_bound?'已绑定':(d.configured?'待绑定':'待配置');
    document.getElementById('accountPhoneBound').style.display=d.phone_bound?'':'none';
    document.getElementById('accountPhoneForm').style.display=d.phone_bound?'none':'';
    document.getElementById('accountPhoneText').textContent='已绑定：'+(d.phone_masked||'');
    document.getElementById('accountPhoneSendBtn').disabled=!d.configured;
    document.getElementById('accountPhoneBindBtn').disabled=!d.configured;
    document.getElementById('smsMsg').textContent=d.configured?'配置已保存，可发送测试':'请完整填写并保存服务商配置';
    accountMsg('accountPhoneMsg',d.configured?'':'请先配置短信服务商',false);
  }).catch(function(){});
}
var _phoneTimer=null;
function accountPhoneChange(){
  document.getElementById('accountPhoneBound').style.display='none';
  document.getElementById('accountPhoneForm').style.display='';
  document.getElementById('accountPhone').value='';document.getElementById('accountPhoneCode').value='';
  accountMsg('accountPhoneMsg','');document.getElementById('accountPhone').focus();
}
function smsBindPhone(){
  var phone=document.getElementById('accountPhone').value.trim();
  if(!/^1[3-9]\d{9}$/.test(phone)){accountMsg('accountPhoneMsg','手机号格式不正确');return;}
  var btn=document.getElementById('accountPhoneSendBtn');btn.disabled=true;btn.textContent='发送中...';
  fetchAPI('/api/sms_bind_start',{method:'POST',body:'phone='+encodeURIComponent(phone)}).then(function(r){return r.json()}).then(function(d){
    if(!d.success){btn.disabled=false;btn.textContent='获取验证码';accountMsg('accountPhoneMsg',d.msg||d.error||'发送失败');return;}
    accountMsg('accountPhoneMsg','验证码已发送，10 分钟内有效',true);document.getElementById('accountPhoneCode').focus();
    var cd=60;if(_phoneTimer)clearInterval(_phoneTimer);
    _phoneTimer=setInterval(function(){cd--;if(cd<=0){clearInterval(_phoneTimer);_phoneTimer=null;btn.disabled=false;btn.textContent='获取验证码';}else btn.textContent=cd+'s 后重发';},1000);
    btn.textContent=cd+'s 后重发';
  }).catch(function(){btn.disabled=false;btn.textContent='获取验证码';});
}
function smsBindConfirm(){
  var phone=document.getElementById('accountPhone').value.trim();
  var code=document.getElementById('accountPhoneCode').value.trim();
  if(!/^1[3-9]\d{9}$/.test(phone)){accountMsg('accountPhoneMsg','手机号格式不正确');return;}
  if(!/^\d{6}$/.test(code)){accountMsg('accountPhoneMsg','请输入 6 位数字验证码');return;}
  var btn=document.getElementById('accountPhoneBindBtn');btn.disabled=true;btn.textContent='绑定中...';
  fetchAPI('/api/sms_bind_confirm',{method:'POST',body:'phone='+encodeURIComponent(phone)+'&code='+encodeURIComponent(code)}).then(function(r){return r.json()}).then(function(d){
    accountMsg('accountPhoneMsg',d.msg||d.error||(d.success?'绑定成功':'绑定失败'),!!d.success);
    if(d.success){document.getElementById('accountPhoneCode').value='';smsRefresh();showAlert('手机号已绑定','success');}
  }).catch(function(){}).finally(function(){btn.disabled=false;btn.textContent='确认绑定';});
}
function smsUnbindPhone(){
  confirm_('解绑后，短信登录和短信找回密码将不可用。确定解绑手机号吗？','解绑手机号').then(function(ok){
    if(!ok)return;
    fetchAPI('/api/sms_unbind',{method:'POST',body:''}).then(function(r){return r.json()}).then(function(d){
      showAlert(d.success?'已解绑':(d.msg||d.error||'解绑失败'),d.success?'success':'error');
      if(d.success)smsRefresh();
    });
  });
}
function smsProviderOnChange(){
  var provider=document.getElementById('smsProvider').value;
  var builtin=document.getElementById('smsBuiltinFields');
  var custom=document.getElementById('smsCustomFields');
  var isCustom=provider==='custom';
  builtin.style.display=isCustom?'none':'';
  custom.style.display=isCustom?'':'none';
  document.getElementById('smsTencentRow').style.display=(provider==='qcloud'?'grid':'none');
  if(isCustom){
    document.getElementById('smsProviderHelp').textContent='接口地址和请求参数支持 {phone}、{code} 占位符。成功字段与成功值需同时填写；都不填时，HTTP 2xx 即视为发送成功。';
    return;
  }
  var schemas={
    aliyun:{
      ak:'AccessKey ID（必填）',sk:'AccessKey Secret（必填）',sign:'短信签名（必填）',tpl:'模板 CODE（必填）',
      akPh:'如：LTAI...',skPh:'请输入 AccessKey Secret',signPh:'已审核通过的短信签名',tplPh:'如：SMS_1234567',
      help:'填写阿里云短信服务的 AccessKey、已审核签名和模板 CODE。模板需包含验证码变量。'
    },
    qcloud:{
      ak:'SecretId（必填）',sk:'SecretKey（必填）',sign:'短信签名（必填）',tpl:'模板 ID（必填）',
      akPh:'请输入腾讯云 SecretId',skPh:'请输入腾讯云 SecretKey',signPh:'已审核通过的短信签名',tplPh:'如：1234567',
      help:'填写腾讯云 API 密钥、短信应用 SmsSdkAppId、已审核签名和模板 ID。模板第一个参数会填入验证码。'
    },
    dxbao:{
      ak:'短信宝用户名（必填）',sk:'短信宝密码（必填）',sign:'短信签名（可选）',tpl:'短信内容模板（可选）',
      akPh:'请输入短信宝用户名',skPh:'请输入短信宝密码',signPh:'留空使用默认签名',tplPh:'如：您的验证码是{code}，10分钟内有效',
      help:'内容模板可使用 {code} 占位符；不写占位符时，验证码会自动追加到内容末尾。签名和内容模板均可留空。'
    }
  };
  var schema=schemas[provider]||schemas.aliyun;
  document.getElementById('smsAKLabel').textContent=schema.ak;
  document.getElementById('smsSKLabel').textContent=schema.sk;
  document.getElementById('smsSignLabel').textContent=schema.sign;
  document.getElementById('smsTplLabel').textContent=schema.tpl;
  document.getElementById('smsAK').placeholder=schema.akPh;
  document.getElementById('smsSK').placeholder=schema.skPh;
  document.getElementById('smsSign').placeholder=schema.signPh;
  document.getElementById('smsTpl').placeholder=schema.tplPh;
  document.getElementById('smsProviderHelp').textContent=schema.help;
}
function smsSave(){
  var provider=document.getElementById('smsProvider').value;
  var body=new URLSearchParams();
  body.set('provider',provider);
  if(provider==='custom'){
    var endpoint=document.getElementById('smsCustomEndpoint').value.trim();
    var method=document.getElementById('smsCustomMethod').value;
    var requestParams=document.getElementById('smsCustomParams').value.trim();
    var requestHeaders=document.getElementById('smsCustomHeaders').value.trim();
    var successField=document.getElementById('smsCustomSuccessField').value.trim();
    var successValue=document.getElementById('smsCustomSuccessValue').value.trim();
    try{
      var parsedEndpoint=new URL(endpoint);
      if(parsedEndpoint.protocol!=='http:'&&parsedEndpoint.protocol!=='https:')throw new Error('protocol');
    }catch(e){showAlert('请输入以 http:// 或 https:// 开头的有效接口地址','error');return;}
    try{
      var parsedParams=JSON.parse(requestParams||'{}');
      if(!parsedParams||Array.isArray(parsedParams)||typeof parsedParams!=='object')throw new Error('object');
    }catch(e){showAlert('请求参数必须是有效的 JSON 对象','error');return;}
    if(requestHeaders){
      try{
        var parsedHeaders=JSON.parse(requestHeaders);
        if(!parsedHeaders||Array.isArray(parsedHeaders)||typeof parsedHeaders!=='object')throw new Error('object');
      }catch(e){showAlert('请求头必须是有效的 JSON 对象','error');return;}
    }
    if((successField&&!successValue)||(!successField&&successValue)){
      showAlert('成功字段和成功值需同时填写，或同时留空','error');return;
    }
    body.set('endpoint',endpoint);
    body.set('method',method==='GET'?'GET':'POST');
    body.set('request_type',method==='POST_JSON'?'json':'form');
    body.set('params',requestParams||'{}');
    body.set('headers',requestHeaders);
    body.set('success_field',successField);
    body.set('success_value',successValue);
  }else{
    var ak=document.getElementById('smsAK').value.trim();
    var sk=document.getElementById('smsSK').value.trim();
    var sign=document.getElementById('smsSign').value.trim();
    var tpl=document.getElementById('smsTpl').value.trim();
    var sdkApp=document.getElementById('smsSdkApp').value.trim();
    var missing=[];
    if(!ak)missing.push(provider==='dxbao'?'短信宝用户名':(provider==='qcloud'?'SecretId':'AccessKey ID'));
    if(!sk&&!(provider===_smsSavedProvider&&_smsHasSecret))missing.push(provider==='dxbao'?'短信宝密码':(provider==='qcloud'?'SecretKey':'AccessKey Secret'));
    if(provider!=='dxbao'&&!sign)missing.push('短信签名');
    if(provider!=='dxbao'&&!tpl)missing.push(provider==='qcloud'?'模板 ID':'模板 CODE');
    if(provider==='qcloud'&&!sdkApp)missing.push('SmsSdkAppId');
    if(missing.length){showAlert('请填写：'+missing.join('、'),'error');return;}
    body.set('access_key',ak);
    body.set('secret',sk);
    body.set('sign_name',sign);
    body.set('template_code',tpl);
    if(provider==='qcloud')body.set('sdk_app_id',sdkApp);
  }
  var saveBtn=document.getElementById('smsSaveBtn');saveBtn.disabled=true;saveBtn.textContent='保存中...';
  fetchAPI('/api/sms_save',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body.toString()}).then(function(r){return r.json()}).then(function(d){
    showAlert(d.success?'短信服务商配置已保存':(d.msg||d.error||'保存失败'),d.success?'success':'error');
    if(d.success){_smsHasSecret=true;smsRefresh();}
  }).catch(function(){}).finally(function(){saveBtn.disabled=false;saveBtn.textContent='保存配置';});
}
function smsTest(){
  var phone=document.getElementById('smsTestPhone').value.trim();
  if(!/^1[3-9]\d{9}$/.test(phone)){showAlert('请输入正确的测试接收手机号','error');return;}
  var btn=document.getElementById('smsTestBtn');btn.disabled=true;btn.textContent='发送中...';
  fetchAPI('/api/sms_send',{method:'POST',body:'phone='+encodeURIComponent(phone)}).then(function(r){return r.json()}).then(function(d){
    showAlert(d.success?'测试验证码已发送':(d.msg||d.error||'发送失败'),d.success?'success':'error');
  }).catch(function(){}).finally(function(){btn.disabled=false;btn.textContent='发送测试';});
}

// ── 账号邮箱绑定 ──
var _emailTimer=null;
function emailRefresh(){
  fetchAPI('/api/email_status').then(function(r){return r.json()}).then(function(d){
    var badge=document.getElementById('emailBadge');if(!badge||!d.success)return;
    badge.className='mfa-badge '+(d.email_bound?'ok':'need');badge.textContent=d.email_bound?'已绑定':'未绑定';
    document.getElementById('accountEmailBound').style.display=d.email_bound?'':'none';
    document.getElementById('accountEmailForm').style.display=d.email_bound?'none':'';
    document.getElementById('accountEmailText').textContent=d.email_masked||'';
    document.getElementById('accountEmailSendBtn').disabled=!d.configured;
    accountMsg('accountEmailMsg',d.configured?'':'请先在通知配置中设置邮箱发送服务',false);
  }).catch(function(){});
}
function accountEmailChange(){
  document.getElementById('accountEmailBound').style.display='none';
  document.getElementById('accountEmailForm').style.display='';
  document.getElementById('accountEmail').value='';document.getElementById('accountEmailCode').value='';
  accountMsg('accountEmailMsg','');document.getElementById('accountEmail').focus();
}
function emailBindStart(){
  var email=document.getElementById('accountEmail').value.trim();
  if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)){accountMsg('accountEmailMsg','邮箱格式不正确');return;}
  var btn=document.getElementById('accountEmailSendBtn');btn.disabled=true;btn.textContent='发送中...';
  fetchAPI('/api/email_bind_start',{method:'POST',body:'email='+encodeURIComponent(email)}).then(function(r){return r.json()}).then(function(d){
    if(!d.success){btn.disabled=false;btn.textContent='获取验证码';accountMsg('accountEmailMsg',d.msg||d.error||'发送失败');return;}
    accountMsg('accountEmailMsg','验证码已发送，10 分钟内有效',true);document.getElementById('accountEmailCode').focus();
    var cd=60;if(_emailTimer)clearInterval(_emailTimer);
    _emailTimer=setInterval(function(){cd--;if(cd<=0){clearInterval(_emailTimer);_emailTimer=null;btn.disabled=false;btn.textContent='获取验证码';}else btn.textContent=cd+'s 后重发';},1000);
    btn.textContent=cd+'s 后重发';
  }).catch(function(){btn.disabled=false;btn.textContent='获取验证码';});
}
function emailBindConfirm(){
  var email=document.getElementById('accountEmail').value.trim();
  var code=document.getElementById('accountEmailCode').value.trim();
  if(!/^\d{6}$/.test(code)){accountMsg('accountEmailMsg','请输入 6 位数字验证码');return;}
  var btn=document.getElementById('accountEmailForm').querySelector('.btn-primary');btn.disabled=true;btn.textContent='绑定中...';
  fetchAPI('/api/email_bind_confirm',{method:'POST',body:'email='+encodeURIComponent(email)+'&code='+encodeURIComponent(code)}).then(function(r){return r.json()}).then(function(d){
    accountMsg('accountEmailMsg',d.msg||d.error||(d.success?'绑定成功':'绑定失败'),!!d.success);
    if(d.success){document.getElementById('accountEmailCode').value='';emailRefresh();showAlert('邮箱已绑定','success');}
  }).catch(function(){}).finally(function(){btn.disabled=false;btn.textContent='确认绑定';});
}
function emailUnbind(){
  confirm_('确定解绑当前邮箱吗？','解绑邮箱').then(function(ok){
    if(!ok)return;
    fetchAPI('/api/email_unbind',{method:'POST',body:''}).then(function(r){return r.json()}).then(function(d){
      showAlert(d.success?'邮箱已解绑':(d.msg||d.error||'解绑失败'),d.success?'success':'error');
      if(d.success)emailRefresh();
    });
  });
}

function saveConfig(btn){
  if(!btn)btn=(typeof event!=='undefined'&&event)?event.target:null;if(!btn)return;
  if(btn.tagName!=='BUTTON')btn=btn.closest('button');if(!btn)return;
  btn.disabled=true;var orig=btn.textContent;btn.textContent='保存中...';
  var data={};
  document.querySelectorAll('#configForm input,#configForm select,#configForm textarea').forEach(function(el){
    if(!el.name)return;if(el.type==='checkbox')data[el.name]=el.checked?'true':'false';
    else data[el.name]=el.value;
  });
  ['DOMAIN_ENABLED','NGINX_ENABLED','SSL_ENABLED','DDNS_ENABLED','NOTIFY_ENABLED'].forEach(function(n){
    if(!(n in data)){var cb=document.getElementById(n);data[n]=(cb&&cb.checked)?'true':'false'}
  });
  if(data.DOMAIN_NAME) data.DOMAIN_NAME=data.DOMAIN_NAME.replace(/^https?:\/\//,'');
  var parts=[];for(var k in data)parts.push(encodeURIComponent(k)+'='+encodeURIComponent(data[k]));
  fetchAPI('/api/save',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:parts.join('&')})
  .then(function(r){return r.json()})
  .then(function(d){btn.disabled=false;btn.textContent=orig;
    showAlert(d.success?('保存成功!'+(d.msg||'')):('失败: '+(d.error||d.msg||'未知')),d.success?'success':'error');
    if(d.success){ if(typeof loadNetwork==='function')loadNetwork(); if(typeof loadStatus==='function')loadStatus(); }})
  .catch(function(e){btn.disabled=false;btn.textContent=orig;if(e.message!=='expired')showAlert('网络错误: '+e.message,'error')});
}

// ── 通用 Action ──
function actionCall(action,btn){
  if(!btn)btn=(typeof event!=='undefined'&&event)?event.target:null;if(!btn)return;
  btn.disabled=true;
  fetchAPI('/api/action?action='+action+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    btn.disabled=false;    showAlert(d.msg||d.output||'完成',d.success?'success':'error');if(typeof loadStatus==='function')loadStatus();
  }).catch(function(e){btn.disabled=false;});
}
