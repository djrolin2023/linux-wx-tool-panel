/* ============================================================
   留痕模块 - MemoTrace 微信聊天记录分析
   数据安全策略：
     - 始终以只读模式直连微信原始数据库
     - 不复制、不写入、不影响微信运行
     - 自动搜索 wxid_* 目录定位数据库路径
   支持多账号切换
   ============================================================ */

var memotraceLoaded = false;
var memotraceStarting = false;
var memotraceStopped = false;

// ---- 标签切换：分析 / 导出 / 工具 ----
function switchMemotraceTab(tab){
  var frame = document.getElementById('memotraceFrame');
  if(!frame) return;

  // 服务被手动停止后，切换标签时自动重新拉起
  if(memotraceStopped){
    memotraceStopped = false;
    ensureMemotraceStarted(function(ok){ if(ok) switchMemotraceTab(tab); });
    return;
  }

  // 更新菜单项高亮（active 类）
  document.querySelectorAll('#memotraceTabs [data-mtab]').forEach(function(btn){
    btn.classList.toggle('active', btn.getAttribute('data-mtab') === tab);
  });

  // 无需 wxid 的页面
  if(tab === 'overview'){ setMemotraceFrame('/memotrace/?embed=1'); return; }
  if(tab === 'export'){   setMemotraceFrame('/memotrace/export?embed=1'); return; }
  if(tab === 'tools'){    setMemotraceFrame('/memotrace/tools?embed=1'); return; }

  // 需要 wxid 的页面：分析的是"和某位联系人的聊天"，
  // 所以必须取联系人（按消息量排序的首位），而非当前登录账号自己的 wxid。
  var base = {charts:'/memotrace/charts/', wordcloud:'/memotrace/wordcloud_page/', report:'/memotrace/christmas/'}[tab];
  if(!base) return;
  fetch('/memotrace/api/contact_list?t=' + Date.now())
    .then(function(r){ return r.json(); })
    .then(function(d){
      var l = (d && d.contacts) || [];
      if(l.length){ setMemotraceFrame(base + encodeURIComponent(l[0].wxid) + '?embed=1'); }
      else { showAlert('暂无可分析的联系人，请先连接数据库','error'); }
    })
    .catch(function(){ showAlert('获取联系人失败','error'); });
}

function setMemotraceFrame(src){
  var frame = document.getElementById('memotraceFrame');
  if(!frame) return;
  // 不再追加时间戳（避免 iframe URL 出现 ?t=）；首页已设 no-store，直接加载即最新
  if(frame.src !== src){ frame.src = src; }
}

// ---- 留痕服务按需启动 / 停止 ----
function memotraceServiceUp(){
  return fetch('/memotrace/api/status', {cache:'no-store'}).then(function(r){
    return r.ok;
  }).catch(function(){ return false; });
}

function memotraceServiceCmd(cmd){
  return fetch('/api/' + cmd, {method:'POST', cache:'no-store'}).then(function(r){
    return r.text();
  }).catch(function(){ return ''; });
}

function ensureMemotraceStarted(cb){
  memotraceServiceUp().then(function(up){
    if(up){ memotraceStopped = false; cb(true); return; }
    if(memotraceStarting){
      // 已有启动流程在进行，等待其结束后回调
      var wait = setInterval(function(){
        if(!memotraceStarting){
          clearInterval(wait);
          memotraceServiceUp().then(cb);
        }
      }, 500);
      return;
    }
    memotraceStarting = true;
    var st = document.getElementById('memotraceActionStatus');
    if(st) st.textContent = '正在启动留痕服务…';
    memotraceServiceCmd('svc_start_memotrace').then(function(){
      var tries = 0;
      var timer = setInterval(function(){
        memotraceServiceUp().then(function(ok){
          tries++;
          if(ok || tries > 30){
            clearInterval(timer);
            memotraceStarting = false;
            if(st) st.textContent = ok ? '' : '留痕服务启动超时，请稍后重试';
            if(ok) memotraceStopped = false;
            cb(ok);
          }
        });
      }, 1000);
    });
  });
}

function memotraceStopService(){
  if(!confirm('停止留痕服务后页面将不可用，再次进入本页会自动启动。确定停止吗？')) return;
  memotraceServiceCmd('svc_stop_memotrace').then(function(){
    memotraceLoaded = false;
    memotraceStopped = true;
    stopMemotraceInfoTimer();
    var frame = document.getElementById('memotraceFrame');
    if(frame){ frame.removeAttribute('src'); }
    var st = document.getElementById('memotraceActionStatus');
    if(st) st.textContent = '留痕服务已停止，重新进入本页会自动启动';
  });
}

function loadMemotrace(){
  // 按需启动：进入留痕页时检查服务，未运行则自动拉起
  ensureMemotraceStarted(function(ok){
    if(!ok) return;
    if(!memotraceLoaded){
      memotraceLoaded = true;
      var frame = document.getElementById('memotraceFrame');
      if(frame && !frame.src){
        frame.src = '/memotrace/';
      }
    }
    // 每次进入留痕页面都刷新微信信息（并启动 30s 定时刷新）
    startMemotraceInfoTimer();
    // 默认激活总览标签
    switchMemotraceTab('overview');
  });
}

// ── 刷新留痕 iframe ──
function refreshMemotraceIframe(){
  var frame = document.getElementById('memotraceFrame');
  if(frame){
    // 优先调用 iframe 内的 hardRefresh（清 CacheStorage + reload，且不污染 URL）
    try{
      if(frame.contentWindow && typeof frame.contentWindow.hardRefresh === 'function'){
        frame.contentWindow.hardRefresh();
      } else {
        frame.contentWindow.location.reload(true);
      }
    }catch(e){
      // 跨域等异常时退回：直接 reload iframe 文档（首页 no-store，必拉最新）
      try{ frame.contentWindow.location.reload(true); }catch(_){}
    }
    // 刷新微信信息
    refreshMemotraceWxInfo();
    showAlert('留痕数据已刷新', 'success');
  }
}

// ── 增强工具：增量刷新 / 防撤回 / Markdown ──
var _memotraceSince = {};
function memotraceSetActionStatus(text, isError){
  var el = document.getElementById('memotraceActionStatus');
  if(el){ el.textContent = text || ''; el.style.color = isError ? '#a8071a' : 'var(--text-secondary,#666)'; }
}
function memotraceCurrentWxid(){
  return new Promise(function(resolve, reject){
    var frame = document.getElementById('memotraceFrame');
    var match = null;
    try { match = ((frame && frame.src) || '').match(/\/preview\/([^/?]+)\//); } catch(e){}
    if(match){ resolve(decodeURIComponent(match[1])); return; }
    fetch('/memotrace/api/contact_list?t=' + Date.now())
      .then(function(r){ return r.json(); })
      .then(function(d){
        var list = (d && d.contacts) || [];
        if(list.length){ resolve(list[0].wxid); } else { reject(new Error('暂无可分析的联系人')); }
      })
      .catch(function(){ reject(new Error('获取联系人失败')); });
  });
}
function memotraceIncrementalRefresh(){
  memotraceCurrentWxid().then(function(wxid){
    var since = _memotraceSince[wxid] || 0;
    memotraceSetActionStatus('正在拉取 ' + wxid + ' 的新消息...');
    return fetch('/memotrace/api/messages/incremental', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({wxid: wxid, since: since, limit: 200})
    }).then(function(r){ return r.json(); }).then(function(d){
      if(d.error) throw new Error(d.error);
      _memotraceSince[wxid] = d.next_since || since;
      memotraceSetActionStatus('新增 ' + (d.total || 0) + ' 条，since=' + (d.next_since || since));
      if(d.recalled && d.recalled.length){
        var lines = d.recalled.map(function(x){ return x.original_time + ' [' + x.wxid + '] ' + x.original_text; }).slice(0, 10);
        var msg = '检测到 ' + d.recalled.length + ' 条撤回，已保留原文：\n' + lines.join('\n');
        if(typeof showPopup === 'function') showPopup(msg, 'info'); else showAlert(msg, 'info');
      }
    });
  }).catch(function(e){
    memotraceSetActionStatus('失败：' + e.message, true);
    showAlert(e.message, 'error');
  });
}
function memotraceShowRecalled(){
  memotraceSetActionStatus('正在读取防撤回快照...');
  fetch('/memotrace/api/revoke/list?t=' + Date.now())
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(d.error) throw new Error(d.error);
      var items = d.items || [];
      var msg;
      if(!items.length){
        msg = '暂无撤回快照。先点「增量刷新」拉取消息，之后被撤回的原文会被保留。';
      } else {
        msg = '共 ' + items.length + ' 条撤回原文：\n' + items.slice(0, 10).map(function(x){
          return x.original_time + ' [' + x.wxid + '] ' + x.original_text;
        }).join('\n');
      }
      if(typeof showPopup === 'function') showPopup(msg, 'info'); else showAlert(msg, 'info');
      memotraceSetActionStatus('防撤回快照 ' + items.length + ' 条');
    })
    .catch(function(e){
      memotraceSetActionStatus('失败：' + e.message, true);
      showAlert(e.message, 'error');
    });
}
function memotraceExportMarkdown(){
  memotraceCurrentWxid().then(function(wxid){
    memotraceSetActionStatus('正在导出 ' + wxid + ' 的 Markdown...');
    var a = document.createElement('a');
    a.href = '/memotrace/export/md/' + encodeURIComponent(wxid);
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function(){ memotraceSetActionStatus('Markdown 下载已触发'); }, 500);
  }).catch(function(e){
    memotraceSetActionStatus('失败：' + e.message, true);
    showAlert(e.message, 'error');
  });
}

// ---- 微信用户信息：统一从面板快照 memotrace 表读取（单接口后端组装）----
// 状态读取型数据已收敛到 /api/dashboard_snapshot?module=memotrace 的 wx_info 字段
var _memotraceInfoTimer = null;
function refreshMemotraceWxInfo(){
  getJSON('/api/dashboard_snapshot?module=memotrace', function(d){
    var wx = (d && d.wx_info) || {};
    // 密钥输入：仅当数据库已加密且尚未连接时显示
    setKeyInputVisible(!!wx.need_key);
    // 多账号切换器
    renderAccountSwitcher(wx);
  }, function(e){
  });
}

// 进入留痕页后定时（30s）刷新账号/密钥状态
function startMemotraceInfoTimer(){
  stopMemotraceInfoTimer();
  _memotraceInfoTimer = setInterval(refreshMemotraceWxInfo, 30000);
}
function stopMemotraceInfoTimer(){
  if(_memotraceInfoTimer){ clearInterval(_memotraceInfoTimer); _memotraceInfoTimer = null; }
}

// ---- 多账号切换器 ----
function renderAccountSwitcher(data){
  var container = document.getElementById('memotraceAccountSwitcher');
  if(!container) return;

  var accounts = data.accounts || [];
  var activeIdx = data.active_account_index || 0;

  if(accounts.length <= 1){
    container.style.display = 'none';
    return;
  }
  container.style.display = '';

  var html = '<span style="font-size:.7rem;color:var(--text-muted);margin-right:4px">账号:</span>';
  html += '<select id="memotraceAccountSelect" onchange="switchAccount(this.value)" style="font-size:.72rem;padding:2px 6px;border:1px solid #d9d9d9;border-radius:4px;max-width:180px;background:var(--white)">';

  for(var i = 0; i < accounts.length; i++){
    var acc = accounts[i];
    var label = acc.nickname || acc.display_name || acc.wxid || ('账号' + (i+1));
    var selected = (i === activeIdx) ? ' selected' : '';
    html += '<option value="' + i + '"' + selected + '>' + label + '</option>';
  }
  html += '</select>';
  container.innerHTML = html;
}

function switchAccount(index){
  var sel = document.getElementById('memotraceAccountSelect');
  var origText = sel ? sel.options[sel.selectedIndex].text : '';
  if(sel){ sel.disabled = true; }

  fetch('/memotrace/api/accounts/switch', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({index: parseInt(index)})
  })
  .then(function(r){ return r.json(); })
  .then(function(d){
    if(d.success){
      // 刷新 iframe 内容
      var frame = document.getElementById('memotraceFrame');
      if(frame && frame.src){
        // 重新加载 iframe 以显示新账号的数据
        frame.src = frame.src;
      }
      // 刷新信息
      setTimeout(refreshMemotraceWxInfo, 500);
    } else {
      showAlert('切换失败: ' + (d.error || '未知错误'), 'error');
      // 恢复选择
      refreshMemotraceWxInfo();
    }
  })
  .catch(function(e){
    showAlert('切换请求失败: ' + e, 'error');
    refreshMemotraceWxInfo();
  })
  .finally(function(){
    if(sel){ sel.disabled = false; }
  });
}

// ---- 数据库密钥设置 ----
function setKeyInputVisible(show){
  var el = document.getElementById('memotraceKeyInput');
  if(el) el.style.display = show ? '' : 'none';
  if(!show){
    var s = document.getElementById('memotraceKeyStatus');
    if(s) s.style.display = 'none';
  }
}

function submitDbKey(){
  var field = document.getElementById('memotraceKeyField');
  var stat = document.getElementById('memotraceKeyStatus');
  var btn = document.querySelector('#memotraceKeyInput button');
  var key = (field.value || '').trim();
  if(!key){ showAlert('请输入数据库密钥','error'); return; }

  if(btn) { btn.disabled = true; btn.textContent = '连接中...'; }
  if(stat){ stat.style.display = ''; stat.textContent = '正在尝试连接...'; }

  fetch('/memotrace/api/db_key', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({key: key})
  })
  .then(function(r){ return r.json(); })
  .then(function(d){
    if(btn){ btn.disabled = false; btn.textContent = '连接'; }
    if(d.success){
      if(stat){ stat.textContent = '连接成功！'; stat.style.color = '#237804'; }
      showAlert('数据库连接成功', 'success');
      // 刷新 iframe
      var frame = document.getElementById('memotraceFrame');
      if(frame && frame.src){ frame.src = frame.src; }
      setTimeout(refreshMemotraceWxInfo, 500);
    } else {
      if(stat){ stat.textContent = d.message || '连接失败'; stat.style.color = '#cf1322'; }
      showAlert(d.message || '密钥可能不正确', 'error');
    }
  })
  .catch(function(e){
    if(btn){ btn.disabled = false; btn.textContent = '连接'; }
    if(stat){ stat.textContent = '请求失败: ' + e; stat.style.color = '#cf1322'; }
    showAlert('请求失败: ' + e, 'error');
  });
}

// ── 冷启动预热：页面加载 2s 后预加载 iframe，减少首次打开 MemoTrace 的白屏时间 ──
// 2s 延迟避免占用首屏 DOM/资源，等主页面完全渲染后悄悄发起一次 /memotrace/ 请求
setTimeout(function(){
  var frame = document.getElementById('memotraceFrame');
  if(frame && !frame.src){
    // 只设到 memotrace 根路径即可，后续 loadMemotrace 会按标签切换设具体 URL
    frame.src = '/memotrace/';
  }
}, 2000);
