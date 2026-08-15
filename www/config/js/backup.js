/* ============================================================
   备份管理模块 - 配置备份 + 微信聊天记录备份
   ============================================================ */

// ── 加载当前配置总览 ──
function loadBackupCurrentConfig() {
  var grid = document.getElementById('backupConfigGrid');
  if (!grid) return;

  // 状态读取统一从面板快照各功能表获取（单接口后端组装）
  // 并行读取：overview.env / domain / ssl / notify.templates / config_overview
  var envVals = {};
  getJSON('/api/dashboard_snapshot?module=overview', function(ov){
    var e = (ov && ov.env) || {};
    for (var k in e) envVals[k] = e[k];
    getJSON('/api/dashboard_snapshot?module=domain', function(domainData){
      var proxyData = (domainData && domainData.servers) ? {servers: domainData.servers} : null;
      getJSON('/api/dashboard_snapshot?module=ssl', function(sslData){
        getJSON('/api/dashboard_snapshot?module=notify', function(ntf){
          var tplData = (ntf && ntf.templates) || {};
          getJSON('/api/dashboard_snapshot?module=config_overview', function(overview){
            overview = overview || {};
            renderBackupConfigGrid(grid, envVals, proxyData, sslData, tplData, overview);
          });
        });
      });
    });
  });
}

function renderBackupConfigGrid(grid, envVals, proxyData, sslData, tplData, overview) {
    var html = '';

    // 基础配置卡片
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">⚙️ 基础配置</div>';
    var basicKeys = [
      ['VNC_RESOLUTION', 'VNC分辨率'],
      ['VNC_PORT', 'VNC端口'],
      ['NOVNC_PORT', 'noVNC端口'],
      ['API_PORT', '面板端口'],
      ['LOG_RETENTION_DAYS', '日志保留'],
      ['HEARTBEAT_INTERVAL', '心跳间隔']
    ];
    basicKeys.forEach(function(kv) {
      var val = envVals[kv[0]] || '--';
      html += '<div style="display:flex;justify-content:space-between;font-size:.72rem;padding:2px 0;border-bottom:1px solid var(--border)">';
      html += '<span style="color:var(--text-secondary)">' + kv[1] + '</span>';
      html += '<span style="font-family:monospace;color:var(--text)">' + val + '</span>';
      html += '</div>';
    });
    html += '</div>';

    // SSL 证书卡片
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">🔒 SSL 证书</div>';
    if (sslData && sslData.exists) {
      html += '<div style="font-size:.72rem;line-height:1.7">';
      html += '<span style="color:var(--text-secondary)">域名：</span>' + (sslData.domain || '--') + '<br>';
      var daysLeft = sslData.days_left || 0;
      var daysColor = daysLeft < 7 ? 'var(--danger)' : daysLeft < 30 ? 'var(--warning)' : 'var(--success)';
      html += '<span style="color:var(--text-secondary)">到期：</span>' + (sslData.expire_date || '--') + ' <span style="color:' + daysColor + ';font-weight:600">(' + daysLeft + ' 天)</span><br>';
      html += '<span style="color:var(--text-secondary)">颁发：</span>' + (sslData.issuer || '--') + '</div>';
    } else {
      html += '<div style="font-size:.72rem;color:var(--text-muted)">未上传证书</div>';
    }
    html += '</div>';

    // 域名反代卡片
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">🔗 域名反代</div>';
    var domainEnabled = envVals['DOMAIN_ENABLED'] === 'true';
    var domainName = envVals['DOMAIN_NAME'] || '';
    html += '<div style="font-size:.72rem;line-height:1.7">';
    html += '<span style="color:var(--text-secondary)">状态：</span>' + (domainEnabled ? '<span style="color:var(--success);font-weight:600">已启用</span>' : '<span style="color:var(--text-muted)">未启用</span>') + '<br>';
    html += '<span style="color:var(--text-secondary)">域名：</span>' + (domainName || '未配置');
    if (proxyData && proxyData.servers && proxyData.servers.length > 0) {
      html += '<br><span style="color:var(--text-secondary)">规则：</span>' + proxyData.servers.length + ' 条';
    }
    html += '</div>';
    html += '</div>';

    // 通知配置卡片
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">📢 通知配置</div>';
    var notifyEnabled = envVals['NOTIFY_ENABLED'] === 'true';
    html += '<div style="font-size:.72rem;line-height:1.7">';
    html += '<span style="color:var(--text-secondary)">状态：</span>' + (notifyEnabled ? '<span style="color:var(--success);font-weight:600">已启用</span>' : '<span style="color:var(--text-muted)">未启用</span>') + '<br>';
    if (tplData) {
      var tplCount = Object.keys(tplData).length;
      var tplEnabledCount = 0;
      for (var k in tplData) { if (tplData[k].enabled) tplEnabledCount++; }
      html += '<span style="color:var(--text-secondary)">模板：</span>' + tplEnabledCount + '/' + tplCount + ' 个启用<br>';
    }
    var notifyToken = envVals['NOTIFY_TOKEN'] || '';
    html += '<span style="color:var(--text-secondary)">Token：</span>' + (notifyToken ? (notifyToken.substring(0, 8) + '****') : '未配置') + '</div>';
    html += '</div>';

    // DDNS 卡片
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px;grid-column:1/-1">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">📡 DDNS 配置</div>';
    var ddnsEnabled = envVals['DDNS_ENABLED'] === 'true';
    html += '<div style="font-size:.72rem;line-height:1.7">';
    html += '<span style="color:var(--text-secondary)">状态：</span>' + (ddnsEnabled ? '<span style="color:var(--success);font-weight:600">已启用</span>' : '<span style="color:var(--text-muted)">未启用</span>') + '<br>';
    html += '<span style="color:var(--text-secondary)">端口：</span>' + (envVals['DDNS_PORT'] || '9876') + '</div>';
    html += '</div>';

    // ── 新增：通知渠道详情卡片 ──
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px;grid-column:1/-1">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">🔑 通知渠道配置（含 API Key / Token / 密码）</div>';
    var channels = overview.channels || [];
    if (channels.length > 0) {
      html += '<div style="font-size:.72rem;line-height:1.8">';
      channels.forEach(function(ch) {
        html += '<div style="display:flex;align-items:center;gap:6px;padding:3px 0;border-bottom:1px solid var(--border)">';
        html += '<span style="min-width:90px;font-weight:600;color:var(--text)">' + (ch.icon || '') + ' ' + ch.name + '</span>';
        var fieldParts = [];
        for (var fk in ch.fields) {
          fieldParts.push(fk + '=' + ch.fields[fk]);
        }
        html += '<span style="color:var(--text-secondary);flex:1;word-break:break-all;font-family:monospace">' + (fieldParts.length > 0 ? fieldParts.join(', ') : '(已启用)') + '</span>';
        html += '</div>';
      });
      html += '</div>';
    } else {
      html += '<div style="font-size:.72rem;color:var(--text-muted)">无已启用的通知渠道</div>';
    }
    html += '</div>';

    // ── 系统密钥/密码卡片 ──
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">🔐 密钥与密码</div>';
    html += '<div style="font-size:.72rem;line-height:1.8">';
    html += '<div><span style="color:var(--text-secondary)">面板密码：</span>' + (overview.panel_password_set ? '<span style="color:var(--success);font-weight:600">已自定义</span>' : '<span style="color:var(--warning)">默认密码</span>') + '</div>';
    html += '<div><span style="color:var(--text-secondary)">图片解密密钥：</span>' + (overview.has_image_key ? '<span style="color:var(--success);font-weight:600">已配置</span>' : '<span style="color:var(--text-muted)">未找到</span>') + '</div>';
    html += '</div>';
    html += '</div>';

    // ── OpenClaw AI 配置卡片 ──
    html += '<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:8px;padding:10px">';
    html += '<div style="font-weight:600;font-size:.78rem;margin-bottom:6px;color:var(--primary)">🤖 OpenClaw AI</div>';
    html += '<div style="font-size:.72rem;line-height:1.8">';
    html += '<div><span style="color:var(--text-secondary)">模型/API Key：</span>' + (overview.has_openclaw_config ? '<span style="color:var(--success);font-weight:600">已配置</span>' : '<span style="color:var(--text-muted)">未配置</span>') + '</div>';
    html += '<div><span style="color:var(--text-secondary)">认证配置：</span>' + (overview.has_openclaw_auth ? '<span style="color:var(--success);font-weight:600">已配置</span>' : '<span style="color:var(--text-muted)">未配置</span>') + '</div>';
    html += '</div>';
    html += '</div>';

    grid.innerHTML = html;
}

// ── 配置备份 ──
function loadBackups(){
  var container=document.getElementById('backupList');
  container.innerHTML='<div class="empty-state">加载中...</div>';
  // 状态读取统一从面板快照 backup 表获取（list = 配置备份列表）
  getJSON('/api/dashboard_snapshot?module=backup', function(d){
    var backups=(d&&d.list)||[];
    if(!backups.length){
      container.innerHTML='<div class="empty-state">暂无备份，点击上方按钮创建</div>';
      return;
    }
    var html='<div class="table-wrap"><table class="data-table"><thead><tr><th>备份时间</th><th>文件名</th><th>大小</th><th class="actions-cell">操作</th></tr></thead><tbody>';
    backups.forEach(function(b){
      html+='<tr>'+
        '<td>'+b.time+'</td>'+
        '<td style="font-family:monospace;font-size:.78rem">'+b.label+'</td>'+
        '<td>'+b.size_str+'</td>'+
        '<td class="actions-cell">'+
          '<button class="btn btn-default btn-sm" onclick="backupDownload(\''+escapeJs(b.name)+'\')">下载</button> '+
          '<button class="btn btn-default btn-sm" onclick="backupRestoreFile(\''+escapeJs(b.name)+'\')">恢复</button> '+
          '<button class="btn btn-danger btn-sm" onclick="backupDelete(\''+escapeJs(b.name)+'\')">删除</button>'+
        '</td></tr>';
    });
    html+='</tbody></table></div>';
    container.innerHTML=html;
  }, function(){container.innerHTML='<div class="empty-state" style="color:var(--danger)">加载失败</div>'});
}

function backupPromptPwd(callback,title){
  title=title||'请输入密码';
  var pwd=prompt(title);
  if(!pwd||pwd.length<4){showAlert('密码至少需要4位','error');return;}
  callback(pwd);
}

function backupCreate(btn){
  if(!btn)btn=(typeof event!=='undefined'&&event)?event.target:null;
  backupPromptPwd(function(pwd){
    if(!btn)return;
    btn.disabled=true;var orig=btn.textContent;btn.textContent='加密中...';
    fetch('/api/backup_create?t='+Date.now()+'&pwd='+encodeURIComponent(pwd)).then(function(r){return r.json()}).then(function(d){
      btn.disabled=false;btn.textContent=orig;
      showAlert(d.msg||'完成',d.success?'success':'error');
      if(d.success)loadBackups();
    }).catch(function(e){btn.disabled=false;btn.textContent=orig;showAlert('网络错误','error')});
  },'设置备份密码（请牢记）');
}

function backupDownload(name){
  window.open('/api/backup_download?name='+encodeURIComponent(name),'_blank');
}

function backupRestoreFile(name){
  if(!confirm('确定要恢复此备份吗？当前配置将被覆盖！'))return;
  backupPromptPwd(function(pwd){
    showAlert('正在解密恢复...','info');
    fetch('/api/backup_download?name='+encodeURIComponent(name)).then(function(r){return r.blob()}).then(function(blob){
      var fd=new FormData();fd.append('file',blob,name);fd.append('pwd',pwd);
      return fetch('/api/backup_import?t='+Date.now(),{method:'POST',body:fd});
    }).then(function(r){return r.json()}).then(function(d){
      showAlert(d.msg||'完成',d.success?'success':'error');
      if(d.success){loadConfig();loadBackups();}
    }).catch(function(){showAlert('恢复失败','error')});
  },'输入备份密码以解密');
}

function backupDelete(name){
  if(!confirm('确定删除备份 '+name+' 吗？'))return;
  fetch('/api/backup_delete?name='+encodeURIComponent(name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    showAlert(d.msg||'完成',d.success?'success':'error');
    if(d.success)loadBackups();
  }).catch(function(){showAlert('网络错误','error')});
}

function backupImport(input){
  var f=input.files[0];if(!f)return;
  if(!f.name.endsWith('.bin')){showAlert('仅支持 .bin 格式的备份文件','error');input.value='';return;}
  if(!confirm('确定要导入 '+f.name+' 恢复配置吗？当前配置将被覆盖！')){input.value='';return;}
  backupPromptPwd(function(pwd){
    var fd=new FormData();fd.append('file',f);fd.append('pwd',pwd);
    showAlert('正在解密导入...','info');
    fetch('/api/backup_import?t='+Date.now(),{method:'POST',body:fd}).then(function(r){return r.json()}).then(function(d){
      showAlert(d.msg||'完成',d.success?'success':'error');
      if(d.success){loadConfig();loadBackups();loadNetwork();}
    }).catch(function(){showAlert('导入失败','error')});
  },'输入备份密码以解密');
  input.value='';
}

// ── 微信聊天记录备份 ──
function loadWechatBackups(){
  var container=document.getElementById('wechatBackupList');
  container.innerHTML='<div class="empty-state">加载中...</div>';
  // 状态读取统一从面板快照 backup 表获取（chat_list = 聊天记录备份列表）
  getJSON('/api/dashboard_snapshot?module=backup', function(d){
    var backups=(d&&d.chat_list)||[];
    if(!backups.length){
      container.innerHTML='<div class="empty-state">暂无聊天记录备份，点击上方按钮创建</div>';
      return;
    }
    var html='<div class="table-wrap"><table class="data-table"><thead><tr><th>备份时间</th><th>文件名</th><th>大小</th><th class="actions-cell">操作</th></tr></thead><tbody>';
    backups.forEach(function(b){
      html+='<tr>'+
        '<td>'+b.time+'</td>'+
        '<td style="font-family:monospace;font-size:.78rem">'+b.label+'</td>'+
        '<td>'+b.size_str+'</td>'+
        '<td class="actions-cell">'+
          '<button class="btn btn-default btn-sm" onclick="wechatBackupDownload(\''+escapeJs(b.name)+'\')">下载</button> '+
          '<button class="btn btn-warning btn-sm" onclick="wechatBackupRestore(\''+escapeJs(b.name)+'\')">恢复</button> '+
          '<button class="btn btn-danger btn-sm" onclick="wechatBackupDelete(\''+escapeJs(b.name)+'\')">删除</button>'+
        '</td></tr>';
    });
    html+='</tbody></table></div>';
    container.innerHTML=html;
  }, function(){container.innerHTML='<div class="empty-state" style="color:var(--danger)">加载失败</div>'});
}

function wechatBackupCreate(){
  var btn=event.target;btn.disabled=true;var orig=btn.textContent;btn.textContent='打包中...';
  showAlert('正在备份聊天记录...','info');
  fetch('/api/chat_backup_create?t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    btn.disabled=false;btn.textContent=orig;
    showAlert(d.msg||'完成',d.success?'success':'error');
    if(d.success)loadWechatBackups();
  }).catch(function(e){btn.disabled=false;btn.textContent=orig;showAlert('备份失败: '+e.message,'error')});
}

function wechatBackupDownload(name){
  window.open('/api/chat_backup_download?name='+encodeURIComponent(name),'_blank');
}

function wechatBackupRestore(name){
  if(!confirm('确定要恢复聊天记录备份 '+name+' 吗？\n\n恢复前会自动备份当前记录。'))return;
  var btn=event.target;btn.disabled=true;
  showAlert('正在恢复聊天记录...','info');
  fetch('/api/chat_backup_restore?name='+encodeURIComponent(name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    btn.disabled=false;
    showAlert(d.msg||'完成',d.success?'success':'error');
    if(d.success)loadWechatBackups();
  }).catch(function(){btn.disabled=false;showAlert('恢复失败','error')});
}

function wechatBackupDelete(name){
  if(!confirm('确定删除备份 '+name+' 吗？'))return;
  fetch('/api/chat_backup_delete?name='+encodeURIComponent(name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    showAlert(d.msg||'完成',d.success?'success':'error');
    if(d.success)loadWechatBackups();
  }).catch(function(){showAlert('删除失败','error')});
}

function wechatBackupImport(input){
  var f=input.files[0];if(!f)return;
  if(!f.name.endsWith('.zip')){showAlert('仅支持 .zip 格式的备份文件','error');input.value='';return;}
  if(!confirm('确定要导入 '+f.name+' 恢复聊天记录吗？\n\n导入前会自动备份当前记录。')){input.value='';return;}
  var fd=new FormData();fd.append('file',f);
  showAlert('正在上传并恢复...','info');
  fetch('/api/chat_backup_import?t='+Date.now(),{method:'POST',body:fd}).then(function(r){return r.json()}).then(function(d){
    showAlert(d.msg||'完成',d.success?'success':'error');
    if(d.success)loadWechatBackups();
  }).catch(function(){showAlert('导入失败','error')});
  input.value='';
}
