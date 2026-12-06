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
  if(!container){if(typeof loadAllBackups==='function')loadAllBackups();return}
  container.innerHTML='<div class="empty-state">加载中...</div>';
  // 直接读取备份 API，避免 60 秒快照导致创建/删除后看不到变化
  getJSON('/api/backup_list?t='+Date.now(), function(d){
    var backups=(d&&d.backups)||[];
    if(!backups.length){
      container.innerHTML='<div class="empty-state">暂无备份，点击上方按钮创建</div>';
      return;
    }
    var html='<div class="table-wrap"><table class="data-table"><thead><tr><th style="width:32px"><input type="checkbox" id="bkCfgAll" onchange="bkCfgToggleAll(this.checked)"></th><th>备份时间</th><th>文件名</th><th>大小</th><th class="actions-cell">操作</th></tr></thead><tbody>';
    backups.forEach(function(b){
      html+='<tr>'+
        '<td><input type="checkbox" class="bkCfgItem" value="'+escapeJs(b.name)+'"></td>'+
        '<td>'+b.time+'</td>'+
        '<td style="font-family:monospace;font-size:.78rem">'+b.label+'</td>'+
        '<td>'+b.size_str+'</td>'+
        '<td class="actions-cell">'+
          '<button class="btn btn-default btn-sm" title="下载至本地硬盘" onclick="backupDownload(\''+escapeJs(b.name)+'\')">下载</button> '+
          '<button class="btn btn-default btn-sm ndUploadBtn" title="上传至云盘" onclick="netdiskUpload(\''+escapeJs(b.name)+'\')">上传</button> '+
          '<button class="btn btn-default btn-sm" onclick="backupRestoreFile(\''+escapeJs(b.name)+'\')">恢复</button> '+
          '<button class="btn btn-danger btn-sm" onclick="backupDelete(\''+escapeJs(b.name)+'\')">删除</button>'+
        '</td></tr>';
    });
    html+='</tbody></table></div>';
    container.innerHTML=html;
    if(typeof updateNetdiskHint==='function')updateNetdiskHint();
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
    fetchAPI('/api/backup_create?t='+Date.now()+'&pwd='+encodeURIComponent(pwd)).then(function(r){return r.json()}).then(function(d){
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
  confirm_('确定要恢复此备份吗？当前配置将被覆盖！').then(function(ok){
    if(!ok) return;
    backupPromptPwd(function(pwd){
      showAlert('正在解密恢复...','info');
      fetchAPI('/api/backup_download?name='+encodeURIComponent(name))
        .then(function(r){return r.blob()})
        .then(function(blob){
          var fd=new FormData();fd.append('file',blob,name);fd.append('pwd',pwd);
          return fetchAPI('/api/backup_import?t='+Date.now(),{method:'POST',body:fd});
        })
        .then(function(r){return r.json()})
        .then(function(d){
          showAlert(d.msg||'完成',d.success?'success':'error');
          if(d.success){loadConfig();loadBackups();}
        })
        .catch(function(){showAlert('恢复失败','error')});
    },'输入备份密码以解密');
  });
}

function backupDelete(name){
  confirm_('确定删除备份 '+name+' 吗？').then(function(ok){
    if(!ok) return;
    fetchAPI('/api/backup_delete?name='+encodeURIComponent(name)+'&t='+Date.now())
      .then(function(r){return r.json()})
      .then(function(d){
        showAlert(d.msg||'完成',d.success?'success':'error');
        if(d.success) loadBackups();
      })
      .catch(function(){showAlert('网络错误','error')});
  });
}

function backupImport(input){
  var f=input.files[0];if(!f)return;
  if(!f.name.endsWith('.bin')){showAlert('仅支持 .bin 格式的备份文件','error');input.value='';return;}
  confirm_('确定要导入 '+f.name+' 恢复配置吗？当前配置将被覆盖！').then(function(ok){
    if(!ok) return;
    backupPromptPwd(function(pwd){
      var fd=new FormData();fd.append('file',f);fd.append('pwd',pwd);
      showAlert('正在解密导入...','info');
      fetchAPI('/api/backup_import?t='+Date.now(),{method:'POST',body:fd})
        .then(function(r){return r.json()})
        .then(function(d){
          showAlert(d.msg||'完成',d.success?'success':'error');
          if(d.success){loadConfig();loadBackups();loadNetwork();}
        })
        .catch(function(){showAlert('导入失败','error')});
    },'输入备份密码以解密');
    input.value='';
  });
}

// ── 微信聊天记录备份 ──
function loadWechatBackups(){
  var container=document.getElementById('wechatBackupList');
  if(!container){if(typeof loadAllBackups==='function')loadAllBackups();return}
  container.innerHTML='<div class="empty-state">加载中...</div>';
  // 直接读取聊天备份 API，创建 MemoTrace 备份后立即可见
  getJSON('/api/chat_backup_list?t='+Date.now(), function(d){
    var backups=(d&&d.backups)||[];
    if(!backups.length){
      container.innerHTML='<div class="empty-state">暂无聊天记录备份，点击上方按钮创建</div>';
      return;
    }
    var html='<div class="table-wrap"><table class="data-table"><thead><tr><th style="width:32px"><input type="checkbox" id="bkChatAll" onchange="bkChatToggleAll(this.checked)"></th><th>备份时间</th><th>文件名</th><th>大小</th><th class="actions-cell">操作</th></tr></thead><tbody>';
    backups.forEach(function(b){
      html+='<tr>'+
        '<td><input type="checkbox" class="bkChatItem" value="'+escapeJs(b.name)+'"></td>'+
        '<td>'+b.time+'</td>'+
        '<td style="font-family:monospace;font-size:.78rem">'+b.label+'</td>'+
        '<td>'+b.size_str+'</td>'+
        '<td class="actions-cell">'+
          '<button class="btn btn-default btn-sm" title="下载至本地硬盘" onclick="wechatBackupDownload(\''+escapeJs(b.name)+'\')">下载</button> '+
          '<button class="btn btn-default btn-sm ndUploadBtn" title="上传至云盘" onclick="netdiskUpload(\''+escapeJs(b.name)+'\')">上传</button> '+
          '<button class="btn btn-warning btn-sm" onclick="wechatBackupRestore(\''+escapeJs(b.name)+'\')">恢复</button> '+
          '<button class="btn btn-danger btn-sm" onclick="wechatBackupDelete(\''+escapeJs(b.name)+'\')">删除</button>'+
        '</td></tr>';
    });
    html+='</tbody></table></div>';
    container.innerHTML=html;
    if(typeof updateNetdiskHint==='function')updateNetdiskHint();
  }, function(){container.innerHTML='<div class="empty-state" style="color:var(--danger)">加载失败</div>'});
}

function wechatBackupCreate(){
  var btn=(typeof event!=='undefined'&&event.target)?event.target:null;
  var orig=btn?btn.textContent:'';
  if(btn){btn.disabled=true;btn.textContent='打包中...';}
  showAlert('正在备份聊天记录...','info');
  fetchAPI('/api/chat_backup_create?t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(btn){btn.disabled=false;btn.textContent=orig;}
    showAlert(d.msg||'完成',d.success?'success':'error');
    if(d.success)loadWechatBackups();
  }).catch(function(e){if(btn){btn.disabled=false;btn.textContent=orig;}showAlert('备份失败: '+e.message,'error')});
}

function memotraceBackupCreate(){
  var btn=(typeof event!=='undefined'&&event.target)?event.target:null;
  if(btn){btn.disabled=true;btn.textContent='打包中...';}
  showAlert('正在备份 MemoTrace 留痕数据...','info');
  fetchAPI('/api/memotrace_backup_create?t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(btn){btn.disabled=false;btn.textContent='备份留痕数据';}
    showAlert(d.msg||'完成',d.success?'success':'error');
    if(typeof loadWechatBackups==='function')loadWechatBackups();
  }).catch(function(e){if(btn){btn.disabled=false;btn.textContent='备份留痕数据';}showAlert('备份失败: '+e.message,'error')});
}

function wechatBackupDownload(name){
  window.open('/api/chat_backup_download?name='+encodeURIComponent(name),'_blank');
}

function wechatBackupRestore(name){
  var isMemo=String(name).indexOf('memotrace_backup_')===0;
  var tip=isMemo?('确定要恢复 MemoTrace 备份 '+name+' 吗？\n\n仅恢复留痕数据与密钥，不会清空聊天记录。')
                :('确定要恢复聊天记录备份 '+name+' 吗？\n\n恢复前会自动备份当前记录。');
  confirm_(tip).then(function(ok){
    if(!ok) return;
    var btn=(typeof event!=='undefined'&&event.target)?event.target:null;
    if(btn)btn.disabled=true;
    showAlert(isMemo?'正在恢复 MemoTrace 数据...':'正在恢复聊天记录...','info');
    fetchAPI('/api/chat_backup_restore?name='+encodeURIComponent(name)+'&t='+Date.now())
      .then(function(r){return r.json()})
      .then(function(d){
        if(btn)btn.disabled=false;
        showAlert(d.msg||'完成',d.success?'success':'error');
        if(d.success) loadWechatBackups();
      })
      .catch(function(){if(btn)btn.disabled=false;showAlert('恢复失败','error')});
  });
}

function wechatBackupDelete(name){
  confirm_('确定删除备份 '+name+' 吗？').then(function(ok){
    if(!ok) return;
    fetchAPI('/api/chat_backup_delete?name='+encodeURIComponent(name)+'&t='+Date.now())
      .then(function(r){return r.json()})
      .then(function(d){
        showAlert(d.msg||'完成',d.success?'success':'error');
        if(d.success) loadWechatBackups();
      })
      .catch(function(){showAlert('删除失败','error')});
  });
}

function wechatBackupImport(input){
  var f=input.files[0];if(!f)return;
  if(!f.name.endsWith('.zip')){showAlert('仅支持 .zip 格式的备份文件','error');input.value='';return;}
  confirm_('确定要导入 '+f.name+' 恢复聊天记录吗？\n\n导入前会自动备份当前记录。').then(function(ok){
    if(!ok) return;
    var fd=new FormData();fd.append('file',f);
    showAlert('正在上传并恢复...','info');
    fetchAPI('/api/chat_backup_import?t='+Date.now(),{method:'POST',body:fd})
      .then(function(r){return r.json()})
      .then(function(d){
        showAlert(d.msg||'完成',d.success?'success':'error');
        if(d.success) loadWechatBackups();
      })
      .catch(function(){showAlert('导入失败','error')});
    input.value='';
  });
}

// ── 备份恢复页：本地 / 异地 TAB ──
function backupTab(tab){
  var local=document.getElementById('bkPaneLocal');
  var remote=document.getElementById('bkPaneRemote');
  var tl=document.getElementById('bkTabLocal');
  var tr=document.getElementById('bkTabRemote');
  if(local)local.style.display=tab==='remote'?'none':'block';
  if(remote)remote.style.display=tab==='remote'?'block':'none';
  if(tl)tl.className='btn '+(tab==='remote'?'btn-default':'btn-primary')+' btn-sm';
  if(tr)tr.className='btn '+(tab==='remote'?'btn-primary':'btn-default')+' btn-sm';
  if(tab==='remote'){
    renderNetdiskCards();
  }else{
    if(typeof loadAllBackups==='function')loadAllBackups();updateNetdiskHint();
    if(typeof sysSchedRefresh==='function')sysSchedRefresh();
    if(typeof loadBackupCurrentConfig==='function')loadBackupCurrentConfig();
  }
}

// ── OpenAList Lite: 多网盘可视化管理（统一走 rclone） ──
var _rcloneSchema=null;
var _RCLONE_HELP = [
  {icon:'☁️', name:'阿里云盘', hint:'国内主流，需阿里云开放平台 App ID/Secret + Refresh Token'},
  {icon:'🟦', name:'百度网盘', hint:'需百度开放平台 App ID/Secret + Refresh Token'},
  {icon:'📄', name:'OneDrive', hint:'微软云盘，需 Azure App Client ID/Secret + Refresh Token'},
  {icon:'🔗', name:'WebDAV（通用）', hint:'坚果云/天翼云/群晖/自建 WebDAV 都行，填 URL+用户名+密码'},
  {icon:'🪣', name:'S3 兼容', hint:'腾讯云 COS / 阿里云 OSS / MinIO，选供应商 + Endpoint + AccessKey'},
  {icon:'💾', name:'Backblaze B2', hint:'海外性价比高的对象存储'},
  {icon:'📦', name:'Dropbox', hint:'国际主流云盘，需 App Key + Secret'},
];
function renderNetdiskCards(){
  var box=document.getElementById('netdiskCards');if(!box)return;
  box.innerHTML='<div style="font-size:.78rem;color:var(--text-muted);padding:12px;text-align:center">加载中...</div>';
  // 并行请求 schema + remotes（之前是串行 await，慢两倍）
  Promise.all([
    fetchAPI('/api/rclone_schema').then(function(r){return r.json()}),
    fetchAPI('/api/rclone_remotes').then(function(r){return r.json()}),
  ]).then(function(results){
    var s=results[0]||{};
    var d=results[1]||{};
    _rcloneSchema=s.types||{};
    var remotes=d.remotes||[];
    var html='<div id="remoteList" style="border:1px solid var(--border);border-radius:10px;overflow:hidden">';
    if(!remotes.length){
      html+='<div style="padding:20px;text-align:center;color:var(--text-muted)">'+
        '<div style="font-size:1.4rem;margin-bottom:6px">📂</div>'+
        '<div style="font-size:.82rem;margin-bottom:12px">尚未配置任何云盘</div>'+
        '<button class="btn btn-primary btn-sm" onclick="rcloneAdd()">+ 添加网盘</button></div>';
    }else{
      // 表头
      html+='<div style="display:grid;grid-template-columns:1fr 100px 100px 160px;padding:8px 12px;font-size:.72rem;color:var(--text-muted);background:var(--bg-soft)">'+
        '<div>Remote 名称</div><div>类型</div><div>状态</div><div style="text-align:right">操作</div></div>';
      remotes.forEach(function(rm){
        html+='<div style="display:grid;grid-template-columns:1fr 100px 100px 160px;padding:10px 12px;align-items:center;border-top:1px solid var(--border)">'+
          '<div><span style="font-size:.9rem">'+(rm.icon||'📂')+'</span> <b>'+rbEsc(rm.name)+'</b></div>'+
          '<div style="font-size:.78rem;color:var(--text-muted)">'+rbEsc(rm.label||rm.type)+'</div>'+
          '<div id="rmStat_'+rm.name+'"><button class="btn btn-default btn-xs" onclick="rcloneTest(\''+rm.name+'\')">测试连接</button></div>'+
          '<div style="text-align:right"><button class="btn btn-default btn-xs" onclick="rcloneTest(\''+rm.name+'\')">测</button> '+
          '<button class="btn btn-danger btn-xs" onclick="rcloneDelete(\''+rm.name+'\')">删</button></div></div>';
      });
    }
    html+='</div>';
    // ── 支持的网盘说明（折叠卡片） ──
    html+='<details style="margin-top:14px;border:1px dashed var(--border);border-radius:8px;padding:10px 14px;background:var(--bg-soft)">'+
      '<summary style="cursor:pointer;font-size:.78rem;font-weight:600;color:var(--text-sub)">📖 支持哪些网盘？（统一通过 rclone 实现）</summary>'+
      '<div style="margin-top:10px;font-size:.74rem;color:var(--text-muted);line-height:1.9">';
    _RCLONE_HELP.forEach(function(h){
      html+='<div>• '+h.icon+' <b style="color:var(--text)">'+h.name+'</b> — '+h.hint+'</div>';
    });
    html+='<div style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--border);font-size:.72rem">'+
      '💡 高级用户：也可以直接在终端运行 <code>rclone config</code> 手动配置，面板和终端共用同一份配置<br>'+
      '🎯 备份场景只需 1 个 remote 上传即可；需要多网盘分散备份可在终端配多个 remote 后逐一点选测试</div>'+
      '</div></details>';
    // 默认备份目标
    html+='<div style="margin-top:16px;display:flex;gap:10px;align-items:center">'+
      '<div style="font-size:.8rem;font-weight:600">备份上传目标：</div>'+
      '<select id="bkDefaultRemote" style="flex:1;font-size:.78rem;padding:7px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg)">'+
      '<option value="">不自动上传（仅保留本地）</option>';
    remotes.forEach(function(rm){
      html+='<option value="'+rbEsc(rm.name)+':">'+(rm.icon||'📂')+' '+rbEsc(rm.name)+'</option>';
    });
    html+='</select>'+
      '<button class="btn btn-primary btn-sm" onclick="rcloneAdd()">+ 添加网盘</button>'+
      '<button class="btn btn-default btn-sm" onclick="rcloneSaveDefault()">保存目标</button></div>';
    // 帮助按钮
    html+='<div style="margin-top:12px;font-size:.7rem;color:var(--text-muted)">💡 高级用户也可以直接在终端运行 <code>rclone config</code> 手动配置，面板和终端共用同一份配置</div>';
    box.innerHTML=html;
    // 同步 env.sh 里的 BACKUP_RCLONE_REMOTE 到下拉
    fetchAPI('/api/backup_config').then(function(r){return r.json()}).then(function(b){
      var cur=(b.config&&b.config.BACKUP_RCLONE_REMOTE)||'';
      if(cur){
        var s=document.getElementById('bkDefaultRemote');
        if(s){
          // 只匹配 remote 名部分（冒号前）
          var rn=cur.split(':')[0];
          for(var i=0;i<s.options.length;i++){
            if(s.options[i].value.replace(':','')===rn){s.value=s.options[i].value;break;}
          }
        }
      }
    }).catch(function(){});
    updateNetdiskHint();
  }).catch(function(e){box.textContent='加载失败: '+e.message});
}

function rcloneAdd(){
  var types=_rcloneSchema||{};
  var names=Object.keys(types);
  if(!names.length){showAlert('rclone schema 未加载','error');return;}
  var html='<div style="margin-bottom:12px;font-size:.82rem"><b>① 选择网盘类型：</b></div>'+
    '<select id="rcloneAddType" onchange="rcloneRenderFields()" style="width:100%;font-size:.85rem;padding:9px 12px;border:1px solid var(--border);border-radius:6px;background:var(--bg)">';
  names.forEach(function(n){html+='<option value="'+n+'">'+(types[n].icon||'📂')+' '+types[n].label+'</option>';});
  html+='</select>'+
    '<div id="rcloneAddFields" style="margin-top:14px"></div>';
  // 初始渲染第一个 type 的字段
  setTimeout(rcloneRenderFields,0);
  var onOk=function(){return rcloneSubmitAdd();};
  if(typeof mtModal==='function'){
    mtModal('+ 添加网盘', html, onOk, {html:true, okText:'创建', cancelText:'取消'});
  }else{
    showPopup('面板框架未加载（mtModal）','error');
  }
}

function rcloneRenderFields(){
  var type=document.getElementById('rcloneAddType');if(!type)return;
  var t=type.value;var s=_rcloneSchema[t];if(!s)return;
  var container=document.getElementById('rcloneAddFields');if(!container)return;
  // 图文教程区块
  var guideHtml='<details open style="margin-bottom:14px;border:1px solid var(--border);border-radius:6px;padding:10px 12px;background:var(--bg-soft)">'+
    '<summary style="cursor:pointer;font-size:.78rem;font-weight:600">📘 授权配置教程</summary>'+
    '<div style="margin-top:8px;font-size:.73rem;color:var(--text-muted);line-height:1.9">';
  (s.guide||[]).forEach(function(g){guideHtml+='<div>'+g+'</div>';});
  if(s.auth_url){guideHtml+='<div style="margin-top:6px"><a href="'+s.auth_url+'" target="_blank" rel="noopener" style="color:var(--primary);font-size:.72rem">🔗 官方授权页面 →</a></div>';}
  guideHtml+='</div></details>';
  // 一键 OAuth 授权按钮（只有需要 refresh_token 的类型才显示）
  var needsOAuth=(s.fields||[]).some(function(f){return f.key==='refresh_token'});
  var oauthHtml='';
  if(needsOAuth){
    oauthHtml='<div id="rcloneOAuthBox" style="margin-bottom:14px;padding:14px;border:1px dashed var(--primary);border-radius:10px;background:rgba(var(--primary-rgb,66,133,244),0.06)">'+
      // 步骤指示
      '<div id="oauthSteps" style="display:flex;gap:0;font-size:.7rem;color:var(--text-muted);margin-bottom:12px">'+
      '<div id="step1" style="flex:1;text-align:center;padding:6px 0;border-radius:4px;background:var(--primary);color:#fff">① 启动</div>'+
      '<div style="flex:0 0 6px;align-self:center;height:1px;background:var(--primary)"></div>'+
      '<div id="step2" style="flex:1;text-align:center;padding:6px 0;border-radius:4px;border:1px dashed var(--border)">② 浏览器授权</div>'+
      '<div style="flex:0 0 6px;align-self:center;height:1px;background:var(--border)"></div>'+
      '<div id="step3" style="flex:1;text-align:center;padding:6px 0;border-radius:4px;border:1px dashed var(--border)">③ 完成</div>'+
      '</div>'+
      // 状态文字
      '<div id="rcloneOAuthBody" style="font-size:.74rem;color:var(--text-muted);line-height:1.8">'+
      '💡 如果手动填 Refresh Token 太麻烦，点下面按钮让 rclone 帮你自动走完整流程。</div>'+
      // 授权 URL + 复制按钮（默认隐藏，启动后显示）
      '<div id="oauthUrlRow" style="display:none;margin-top:10px;background:var(--bg-soft);border-radius:6px;padding:8px 10px">'+
      '<div style="font-size:.7rem;color:var(--text-muted);margin-bottom:4px">🔗 授权链接（浏览器未自动打开请复制）：</div>'+
      '<div style="display:flex;gap:6px">'+
      '<code id="oauthUrlText" style="flex:1;font-size:.7rem;padding:4px 8px;background:var(--bg);border-radius:4px;word-break:break-all"></code>'+
      '<button class="btn btn-default btn-xs" onclick="rcloneCopyOAuthUrl()">📋 复制</button>'+
      '</div></div>'+
      // 进度条（默认隐藏）
      '<div id="oauthProgressRow" style="display:none;margin-top:10px">'+
      '<div style="display:flex;justify-content:space-between;font-size:.68rem;color:var(--text-muted);margin-bottom:4px">'+
      '<span id="oauthProgressText">等待授权中...</span><span id="oauthCountdown">180s</span></div>'+
      '<div style="height:4px;background:var(--bg-soft);border-radius:2px;overflow:hidden">'+
      '<div id="oauthProgressBar" style="height:100%;width:0;background:var(--primary);transition:width .4s"></div></div>'+
      '</div>'+
      // 操作按钮
      '<div style="margin-top:12px;display:flex;gap:8px">'+
      '<button id="oauthBtnStart" class="btn btn-primary btn-sm" onclick="rcloneOAuthStart()">🔗 一键授权</button>'+
      '<button id="oauthBtnCancel" class="btn btn-warning btn-sm" onclick="rcloneOAuthCancel()" style="display:none">⛔ 取消</button>'+
      '<button id="oauthBtnManual" class="btn btn-default btn-sm" onclick="rcloneOAuthManual()">📘 手动填</button>'+
      '</div></div>';
  }
  // 表单
  var html='<div style="margin-bottom:10px"><label style="font-size:.72rem;color:var(--text-muted)">Remote 名称（英文数字短横线，如 my_cloud）</label>'+
    '<input id="rcloneAddName" style="width:100%;font-size:.85rem;padding:8px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg)" placeholder="my_cloud"></div>';
  s.fields.forEach(function(f){
    var ph=f.placeholder||'';
    var hint=f.hint?'<div style="font-size:.68rem;color:var(--text-muted);margin-top:3px">'+f.hint+'</div>':'';
    if(f.type==='select'){
      html+='<div style="margin-bottom:10px"><label style="font-size:.72rem;color:var(--text-muted)">'+(f.required?'* ':'')+f.label+'</label>'+
        '<select id="rcloneAdd_'+f.key+'" style="width:100%;font-size:.85rem;padding:8px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg)">';
      (f.options||[]).forEach(function(o){html+='<option value="'+o+'">'+o+'</option>';});
      html+='</select>'+hint+'</div>';
    }else{
      html+='<div style="margin-bottom:10px"><label style="font-size:.72rem;color:var(--text-muted)">'+(f.required?'* ':'')+f.label+'</label>'+
        '<input id="rcloneAdd_'+f.key+'" type="'+(f.type==='password'?'password':'text')+'" style="width:100%;font-size:.85rem;padding:8px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg)" placeholder="'+ph+'">'+hint+'</div>';
    }
  });
  container.innerHTML=guideHtml+oauthHtml+html;
}

// ── 一键 OAuth 授权流程（完整版：步骤/进度/按钮状态/复制/自动填） ──
var _rclonePolling=false;
var _rclonePollTimer=null;
var _rcloneMaxPolls=90;  // 每 2 秒 × 90 = 3 分钟

function _oauthStep(n){
  for(var i=1;i<=3;i++){
    var el=document.getElementById('step'+i);if(!el)continue;
    if(i<n){el.style.background='var(--primary)';el.style.color='#fff';el.style.border='none';}
    else if(i===n){el.style.background='var(--primary)';el.style.color='#fff';el.style.border='none';}
    else{el.style.background='transparent';el.style.color='var(--text-muted)';el.style.border='1px dashed var(--border)';}
  }
}
function _oauthUI(state){
  // state: 'idle' | 'starting' | 'authorizing' | 'done' | 'failed' | 'timeout'
  var start=document.getElementById('oauthBtnStart');
  var cancel=document.getElementById('oauthBtnCancel');
  var manual=document.getElementById('oauthBtnManual');
  var body=document.getElementById('rcloneOAuthBody');
  var urlRow=document.getElementById('oauthUrlRow');
  var progRow=document.getElementById('oauthProgressRow');
  if(state==='idle'){
    if(start){start.disabled=false;start.textContent='🔗 一键授权';start.style.display='';}
    if(cancel){cancel.style.display='none';}
    if(progRow)progRow.style.display='none';
    if(urlRow)urlRow.style.display='none';
    if(body)body.innerHTML='💡 如果手动填 Refresh Token 太麻烦，点上面按钮让 rclone 帮你自动走完整流程。';
    _oauthStep(0);
  }else if(state==='starting'){
    if(start){start.disabled=true;start.textContent='⏳ 启动中...';}
    if(cancel){cancel.style.display='none';}
    if(body)body.innerHTML='⏳ 正在启动 rclone authorize 子进程，请稍候（约 2 秒）...';
    _oauthStep(1);
  }else if(state==='authorizing'){
    if(start){start.disabled=true;start.textContent='🔄 授权中...';}
    if(cancel){cancel.style.display='';}
    if(progRow)progRow.style.display='';
    _oauthStep(2);
  }else if(state==='done'){
    if(start){start.disabled=true;start.textContent='✅ 已授权';}
    if(cancel){cancel.style.display='none';}
    if(progRow)progRow.style.display='none';
    if(body)body.innerHTML='🎉 <b style="color:var(--ok)">授权成功！</b> Refresh Token 已自动填入下方表单。';
    _oauthStep(3);
  }else if(state==='failed'){
    if(start){start.disabled=false;start.textContent='🔗 重新授权';}
    if(cancel){cancel.style.display='none';}
    if(progRow)progRow.style.display='none';
    _oauthStep(0);
  }else if(state==='timeout'){
    if(start){start.disabled=false;start.textContent='🔗 重试';}
    if(cancel){cancel.style.display='none';}
    if(progRow)progRow.style.display='none';
    _oauthStep(0);
  }
}
function rcloneOAuthStart(){
  var typeEl=document.getElementById('rcloneAddType');if(!typeEl)return;
  var t=typeEl.value;
  _oauthUI('starting');
  fetchAPI('/api/rclone_authorize?type='+encodeURIComponent(t)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(!d.success){
      _oauthUI('failed');
      var body=document.getElementById('rcloneOAuthBody');
      if(body)body.innerHTML='❌ 启动失败: '+(d.msg||'rclone 未安装或不支持此类型');
      showAlert(d.msg||'启动失败','error');return;
    }
    // 授权 URL
    if(d.auth_url){
      var urlRow=document.getElementById('oauthUrlRow');
      var urlText=document.getElementById('oauthUrlText');
      if(urlRow)urlRow.style.display='';
      if(urlText)urlText.textContent=d.auth_url;
      // 尝试浏览器自动打开（可能被拦截）
      var w=window.open(d.auth_url,'_blank','noopener,noreferrer,width=600,height=700');
      var body=document.getElementById('rcloneOAuthBody');
      if(w===null){
        if(body)body.innerHTML='⚠️ <b>浏览器拦截了弹窗</b>，请点上面「📋 复制」按钮复制链接，手动粘贴到浏览器打开。';
      }else{
        if(body)body.innerHTML='✅ 授权窗口已打开，请在浏览器里完成授权；如果没自动打开，点上面「📋 复制」手动粘贴。';
      }
    }
    // 进入授权中状态
    _oauthUI('authorizing');
    _rclonePolling=true;
    _rcloneOAuthPoll(d.poll_id, 0);
  }).catch(function(e){
    _oauthUI('failed');
    var body=document.getElementById('rcloneOAuthBody');
    if(body)body.innerHTML='❌ 网络错误: '+e.message;
    showAlert('网络错误: '+e.message,'error');
  });
}
function _rcloneOAuthPoll(poll_id, n){
  if(!_rclonePolling)return;
  var bar=document.getElementById('oauthProgressBar');
  var countdown=document.getElementById('oauthCountdown');
  var text=document.getElementById('oauthProgressText');
  var pct=Math.min(100, Math.round((n/_rcloneMaxPolls)*100));
  if(bar)bar.style.width=pct+'%';
  var remain=Math.max(0, Math.round((_rcloneMaxPolls-n)*2));
  if(countdown)countdown.textContent=remain+'s';
  if(text)text.textContent='等待云端授权完成...';
  setTimeout(function(){
    fetchAPI('/api/rclone_authorize_result?poll_id='+poll_id+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
      if(!d.success){return _rcloneOAuthPoll(poll_id,n+1);}
      if(d.status==='done'){
        _rclonePolling=false;
        var tokens=d.tokens||{};
        // 自动填 refresh_token（最关键）
        var rtEl=document.getElementById('rcloneAdd_refresh_token');
        var hasRT=false;
        if(rtEl&&tokens.refresh_token){
          rtEl.value=tokens.refresh_token;
          // 高亮闪烁效果
          rtEl.style.boxShadow='0 0 0 2px var(--ok)';
          rtEl.style.transition='boxShadow 1.2s ease';
          setTimeout(function(){rtEl.style.boxShadow='none';},1200);
          hasRT=true;
        }
        // 某些类型还有 access_token
        var atEl=document.getElementById('rcloneAdd_access_token');
        if(atEl&&tokens.access_token){atEl.value=tokens.access_token;}
        // 如果 client_id 还是空的，自动 focus 过去（引导下一步）
        var nextField=null;
        var s=_rcloneSchema[document.getElementById('rcloneAddType').value]||{};
        (s.fields||[]).some(function(f){
          if(f.key==='refresh_token')return false;
          var el=document.getElementById('rcloneAdd_'+f.key);
          if(el&&!el.value){nextField=el;return true;}
          return false;
        });
        _oauthUI('done');
        showAlert('✅ 授权成功！Refresh Token 已自动填入表单','success');
        if(hasRT&&nextField){
          setTimeout(function(){nextField.focus();nextField.select&&nextField.select();},400);
        }
      }else if(d.status==='failed'){
        _rclonePolling=false;
        _oauthUI('failed');
        var body=document.getElementById('rcloneOAuthBody');
        if(body)body.innerHTML='❌ 授权失败: '+(d.msg||'未完成授权或授权被拒绝');
        showAlert(d.msg||'授权失败','error');
      }else{
        _rcloneOAuthPoll(poll_id,n+1);
      }
    }).catch(function(){_rcloneOAuthPoll(poll_id,n+1);});
  }, 2000);
}
function rcloneOAuthCancel(){
  _rclonePolling=false;
  _oauthUI('idle');
  var body=document.getElementById('rcloneOAuthBody');
  if(body)body.innerHTML='⏸️ 已取消授权流程。你可以手动填 Refresh Token 字段，或者重新点「🔗 一键授权」。';
}
function rcloneOAuthManual(){
  var box=document.getElementById('rcloneOAuthBox');
  if(box){box.style.opacity='.4';box.style.pointerEvents='none';}
  showAlert('好的，你直接填下面的字段即可。如果填到 Refresh Token 卡住了，随时点「🔗 一键授权」。','info');
}
function rcloneCopyOAuthUrl(){
  var url=document.getElementById('oauthUrlText');if(!url)return;
  var text=url.textContent;
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(function(){showAlert('✅ 已复制到剪贴板','success');}).catch(function(){
      // fallback
      var ta=document.createElement('textarea');ta.value=text;document.body.appendChild(ta);ta.select();
      try{document.execCommand('copy');showAlert('✅ 已复制','success');}catch(e){showAlert('复制失败，请手动选择','error');}
      document.body.removeChild(ta);
    });
  }else{
    var ta=document.createElement('textarea');ta.value=text;document.body.appendChild(ta);ta.select();
    try{document.execCommand('copy');showAlert('✅ 已复制','success');}catch(e){showAlert('复制失败，请手动选择','error');}
    document.body.removeChild(ta);
  }
}

function rcloneSubmitAdd(){
  var nameEl=document.getElementById('rcloneAddName');var typeEl=document.getElementById('rcloneAddType');
  if(!nameEl||!typeEl)return false;
  var name=nameEl.value.trim();var t=typeEl.value;
  if(!name){showAlert('请填 Remote 名称','error');return false;}
  var s=_rcloneSchema[t];var payload={name:name,type:t};
  s.fields.forEach(function(f){payload[f.key]=(document.getElementById('rcloneAdd_'+f.key)||{}).value||'';});
  fetchAPI('/api/rclone_create',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:Object.keys(payload).map(function(k){return encodeURIComponent(k)+'='+encodeURIComponent(payload[k]);}).join('&')})
    .then(function(r){return r.json()}).then(function(d){
      showAlert(d.msg||(d.success?'创建成功':'创建失败'),d.success?'success':'error');
      if(d.success)renderNetdiskCards();
    }).catch(function(e){showAlert('网络错误: '+e.message,'error');});
  return true;
}

function rcloneTest(name){
  var stat=document.getElementById('rmStat_'+name);
  if(stat)stat.innerHTML='<span style="font-size:.72rem;color:var(--text-muted)">测试中...</span>';
  fetchAPI('/api/rclone_test?name='+encodeURIComponent(name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(stat)stat.innerHTML='<span style="font-size:.72rem;color:'+(d.success?'var(--ok)':'var(--warn)')+'">'+d.msg+'</span>';
  }).catch(function(){if(stat)stat.innerHTML='<span style="font-size:.72rem;color:var(--err)">测试失败</span>';});
}

function rcloneDelete(name){
  if(!confirm('删除 rclone remote「'+name+'」？\n（只删面板记录，不会删除网盘里的文件）'))return;
  fetchAPI('/api/rclone_delete',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:'name='+encodeURIComponent(name)}).then(function(r){return r.json()}).then(function(d){
    showAlert(d.msg||(d.success?'删除成功':'删除失败'),d.success?'success':'error');
    if(d.success)renderNetdiskCards();
  }).catch(function(e){showAlert('网络错误: '+e.message,'error');});
}

function rcloneSaveDefault(){
  var sel=document.getElementById('bkDefaultRemote');
  if(!sel)return;
  fetchAPI('/api/rclone_set_default',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:'remote='+encodeURIComponent(sel.value)}).then(function(r){return r.json()}).then(function(d){
    showAlert(d.msg||(d.success?'保存成功':'保存失败'),d.success?'success':'error');
  }).catch(function(e){showAlert('网络错误: '+e.message,'error');});
}

function updateNetdiskHint(){
  fetchAPI('/api/rclone_remotes').then(function(r){return r.json()}).then(function(d){
    var n=(d.remotes||[]).length;
    document.querySelectorAll('.ndUploadBtn').forEach(function(b){b.disabled=n===0;b.title=n===0?'未配置云盘':'上传至云盘'});
  }).catch(function(){document.querySelectorAll('.ndUploadBtn').forEach(function(b){b.disabled=true})});
}
function netdiskUpload(name){
  fetchAPI('/api/netdisk?action=upload&name='+encodeURIComponent(name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(typeof mtModal==='function')mtModal('上传至云盘',d.output||'无输出',null,{okText:'关闭'});
    else showAlert(d.output||'完成',d.success?'success':'error');
  }).catch(function(e){showAlert('上传失败: '+e.message,'error')});
}

// ── 本地备份统一入口 ──
function localBackupStart(){
  var checked=document.querySelector('input[name=lbKind]:checked');
  var kind=checked?checked.value:'config';
  var pw=document.getElementById('lbPassword').value;
  if((kind==='config'||kind==='full')&&pw.length<4){mtNotice('该备份类型需要至少4位密码','error');return}
  var el=document.getElementById('lbStatus');if(el)el.textContent='正在备份...';
  var fd=new FormData();fd.append('kind',kind);fd.append('password',pw);fd.append('upload','0');
  fetchAPI('/api/local_backup',{method:'POST',body:fd}).then(function(r){return r.json()}).then(function(d){
    if(el)el.textContent=(d.success?'✓ ':'✗ ')+(d.output||'完成');
    if(typeof mtModal==='function')mtModal('本地备份结果',d.output||'无输出',null,{okText:'关闭'});
    if(d.success){if(typeof loadAllBackups==='function')loadAllBackups()}
  }).catch(function(e){if(el)el.textContent='失败: '+e.message});
}
function rbEsc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function loadRemoteBackups(){
  var list=document.getElementById('remoteBackupList');
  if(list)list.innerHTML='<div class="empty-state">加载中...</div>';
  fetchAPI('/api/remote_backup?t='+Date.now()).then(function(r){return r.json()}).then(function(d){    var remoteNames={}, localNames={};
    (d.items||[]).forEach(function(x){remoteNames[x.name]=x});
    (d.local||[]).forEach(function(x){localNames[x.name]=x});
    var names=Object.keys(remoteNames).concat(Object.keys(localNames).filter(function(n){return !remoteNames[n]}));
    names.sort().reverse();
    if(!names.length){
      if(list)list.innerHTML='<div class="empty-state">'+(d.success?'暂无异地备份':'读取失败：'+rbEsc(d.output||'未知错误'))+'</div>';
      return;
    }
    var html='<div class="table-wrap"><table class="data-table"><thead><tr><th style="width:32px"><input type="checkbox" id="remoteBkAll" onchange="remoteBkToggleAll(this.checked)"></th><th>备份时间</th><th>文件名</th><th>位置</th><th class="actions-cell">操作</th></tr></thead><tbody>';
    names.forEach(function(n){
      var r=remoteNames[n], l=localNames[n];
      var where=(r&&l)?'网盘 + 本机':(r?'网盘':'本机');
      var enc=((r&&r.encrypted)||(l&&l.encrypted))?' 🔒':'';
      html+='<tr><td><input type="checkbox" class="remoteBkItem" value="'+escapeJs(n)+'"></td><td>'+rbEsc((r||l).time)+'</td><td style="font-family:monospace;font-size:.76rem">'+rbEsc(n)+enc+'</td>'+
        '<td>'+where+'</td><td class="actions-cell">'+
        '<button class="btn btn-default btn-sm" onclick="remoteFetch(\''+escapeJs(n)+'\')">拉取到本机</button> '+
        '<button class="btn btn-primary btn-sm" onclick="remoteRestore(\''+escapeJs(n)+'\')">恢复</button></td></tr>';
    });
    html+='</tbody></table></div>';
    if(list)list.innerHTML=html;
  }).catch(function(e){if(list)list.innerHTML='<div class="empty-state" style="color:var(--danger)">加载失败: '+rbEsc(e.message)+'</div>'});
}
function remoteFetch(name){
  if(typeof mtNotice==='function')mtNotice('正在拉取 '+name+' ...','info');else showAlert('正在拉取...','info');
  fetchAPI('/api/remote_backup?action=fetch&name='+encodeURIComponent(name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(typeof mtModal==='function')mtModal('拉取结果',d.output||'无输出',null,{okText:'关闭'});
    else showAlert(d.output||'完成',d.success?'success':'error');
    if(d.success)loadRemoteBackups();
  }).catch(function(e){showAlert('拉取失败: '+e.message,'error')});
}
function remoteRestore(name){
  var token='RESTORE:'+name;
  var msg='将用备份 '+name+' 覆盖当前配置。\n\n恢复前会自动快照现有文件到 /wechat/backup/remote_restore_before_*。\n请输入确认令牌（区分大小写）：';
  function doIt(t){
    if(!t)return;
    if(typeof mtNotice==='function')mtNotice('正在恢复，请稍候...','info');else showAlert('正在恢复...','info');
    var fd=new FormData();fd.append('name',name);fd.append('token',t);
    fetchAPI('/api/remote_backup/restore?t='+Date.now(),{method:'POST',body:fd}).then(function(r){return r.json()}).then(function(d){
      if(typeof mtModal==='function')mtModal('异地恢复结果',d.output||'无输出',null,{okText:'关闭'});
      else showAlert(d.output||'完成',d.success?'success':'error');
      if(d.success){loadRemoteBackups();if(typeof loadConfig==='function')loadConfig()}
    }).catch(function(e){showAlert('恢复失败: '+e.message,'error')});
  }
  if(typeof mtPrompt==='function')mtPrompt('高危操作：异地恢复',msg,token,doIt);
  else{var t=prompt(msg,token);if(t)doIt(t)}
}
function bkCfgToggleAll(on){document.querySelectorAll('.bkCfgItem').forEach(function(cb){cb.checked=on})}
function bkChatToggleAll(on){document.querySelectorAll('.bkChatItem').forEach(function(cb){cb.checked=on})}
function remoteBkToggleAll(on){document.querySelectorAll('.remoteBkItem').forEach(function(cb){cb.checked=on})}
function bkCfgDeleteSelected(){
  var names=[];document.querySelectorAll('.bkCfgItem').forEach(function(cb){if(cb.checked)names.push(cb.value)});
  if(!names.length){showAlert('请先勾选要删除的备份','error');return}
  mtConfirm('批量删除配置备份','确认删除选中的 '+names.length+' 个配置备份？此操作不可撤销。',function(){
    var done=0,fail=0;
    names.forEach(function(n){
      fetchAPI('/api/backup_delete?name='+encodeURIComponent(n)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
        d.success?done++:fail++;
        if(done+fail===names.length){showAlert('已删除 '+done+' 个'+(fail?'，失败 '+fail+' 个':''),fail?'error':'success');loadBackups()}
      }).catch(function(){fail++;if(done+fail===names.length)loadBackups()});
    });
  });
}
function bkChatDeleteSelected(){
  var names=[];document.querySelectorAll('.bkChatItem').forEach(function(cb){if(cb.checked)names.push(cb.value)});
  if(!names.length){showAlert('请先勾选要删除的备份','error');return}
  mtConfirm('批量删除聊天记录备份','确认删除选中的 '+names.length+' 个备份？此操作不可撤销。',function(){
    var done=0,fail=0;
    names.forEach(function(n){
      fetchAPI('/api/chat_backup_delete?name='+encodeURIComponent(n)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
        d.success?done++:fail++;
        if(done+fail===names.length){showAlert('已删除 '+done+' 个'+(fail?'，失败 '+fail+' 个':''),fail?'error':'success');loadWechatBackups()}
      }).catch(function(){fail++;if(done+fail===names.length)loadWechatBackups()});
    });
  });
}
function remoteDeleteSelected(){
  var names=[];document.querySelectorAll('.remoteBkItem').forEach(function(cb){if(cb.checked)names.push(cb.value)});
  if(!names.length){mtNotice('请先勾选要删除的备份','error');return}
  mtConfirm('批量删除备份','确认删除选中的 '+names.length+' 个备份？\n本机副本与远程备份都会删除，此操作不可撤销。',function(){
    if(typeof mtNotice==='function')mtNotice('正在删除 '+names.length+' 个备份...','info');
    fetchAPI('/api/remote_backup?action=delete&names='+encodeURIComponent(names.join(','))+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
      if(typeof mtModal==='function')mtModal('批量删除结果',d.output||'无输出',null,{okText:'关闭'});
      else showAlert(d.output||'完成',d.success?'success':'error');
      loadRemoteBackups();
    }).catch(function(e){showAlert('删除失败: '+e.message,'error')});
  });
}

// ── 统一备份列表（合并配置 / 聊天 / 全盘 / 留痕）──
function bkBackupDesc(name){
  if(/^wechat_full_.*\.bin$/.test(name))return '全盘备份';
  if(/^wechat_backup_.*\.bin$/.test(name))return '系统配置备份';
  if(/^wechat-config-.*\.tar\.gz$/.test(name))return '系统配置备份';
  if(/^memotrace_backup_.*\.zip$/.test(name))return 'MemoTrace 留痕数据';
  if(/^wechat_backup_.*\.zip$/.test(name))return '微信聊天记录';
  return '其他备份';
}
function loadAllBackups(){
  var el=document.getElementById('backupListAll');if(!el)return;
  el.innerHTML='<div class="empty-state">加载中...</div>';
  Promise.all([
    fetchAPI('/api/backup_list?t='+Date.now()).then(function(r){return r.json()}),
    fetchAPI('/api/chat_backup_list?t='+Date.now()).then(function(r){return r.json()}),
    fetchAPI('/api/auto_backup_list?t='+Date.now()).then(function(r){return r.json()})
  ]).then(function(rs){
    var cfg=(rs[0]&&rs[0].backups)||[],chat=(rs[1]&&rs[1].backups)||[],auto=(rs[2]&&rs[2].backups)||[];
    var all=cfg.map(function(b){b._kind='config';return b})
      .concat(chat.map(function(b){b._kind='chat';return b}))
      .concat(auto.map(function(b){b._kind='auto';return b}));
    all.sort(function(a,b){return (b.time||'').localeCompare(a.time||'')});
    if(!all.length){el.innerHTML='<div class="empty-state">暂无备份，请在上方创建</div>';return}
    var html='<div class="table-wrap"><table class="data-table"><thead><tr>'+
      '<th style="width:32px"><input type="checkbox" id="bkAll" onchange="bkToggleAll(this.checked)"></th>'+
      '<th>备份时间</th><th>来源</th><th>文件名</th><th>说明</th><th>大小</th><th class="actions-cell">操作</th></tr></thead><tbody>';
    all.forEach(function(b){
      var n=escapeJs(b.name),kind=b._kind;
      var dl=kind==='config'?"backupDownload('"+n+"')":(kind==='auto'?"autoBackupDownload('"+n+"')":"wechatBackupDownload('"+n+"')");
      var rsBtn=kind==='config'?"<button class=\"btn btn-default btn-sm\" onclick=\"backupRestoreFile('"+n+"')\">恢复</button> ":
                (kind==='chat'?"<button class=\"btn btn-warning btn-sm\" onclick=\"wechatBackupRestore('"+n+"')\">恢复</button> ":"");
      var del=kind==='config'?"backupDelete('"+n+"')":(kind==='auto'?"autoBackupDelete('"+n+"')":"wechatBackupDelete('"+n+"')");
      var src=kind==='auto'?'<span style="color:var(--primary)">自动</span>':'<span style="color:var(--text-muted)">手动</span>';
      html+='<tr><td><input type="checkbox" class="bkItem" data-kind="'+kind+'" value="'+n+'"></td>'+
        '<td>'+b.time+'</td><td>'+src+'</td><td style="font-family:monospace;font-size:.78rem">'+b.label+'</td>'+
        '<td style="font-size:.74rem;color:var(--text-secondary)">'+bkBackupDesc(b.name)+'</td>'+
        '<td>'+b.size_str+'</td><td class="actions-cell">'+
        '<button class="btn btn-default btn-sm" title="下载至本地硬盘" onclick="'+dl+'">下载</button> '+
        '<button class="btn btn-default btn-sm ndUploadBtn" title="上传至云盘" onclick="netdiskUpload(\''+n+'\')">上传</button> '+
        rsBtn+
        '<button class="btn btn-danger btn-sm" onclick="'+del+'">删除</button></td></tr>';
    });
    html+='</tbody></table></div>';
    el.innerHTML=html;
    if(typeof updateNetdiskHint==='function')updateNetdiskHint();
  }).catch(function(){el.innerHTML='<div class="empty-state" style="color:var(--danger)">加载失败</div>'});
}
function autoBackupDownload(name){window.open('/api/auto_backup_download?name='+encodeURIComponent(name),'_blank')}
function autoBackupDelete(name){
  confirm_('确定删除自动备份 '+name+' 吗？').then(function(ok){
    if(!ok) return;
    fetchAPI('/api/auto_backup_delete?name='+encodeURIComponent(name)+'&t='+Date.now())
      .then(function(r){return r.json()})
      .then(function(d){
        showAlert(d.msg||'完成',d.success?'success':'error');
        if(d.success) loadAllBackups();
      })
      .catch(function(){showAlert('删除失败','error')});
  });
}
function bkToggleAll(on){document.querySelectorAll('.bkItem').forEach(function(cb){cb.checked=on})}
function bkSelected(){
  var out=[];document.querySelectorAll('.bkItem:checked').forEach(function(cb){out.push({name:cb.value,kind:cb.dataset.kind})});
  return out;
}
function bkBulkDownload(){
  var items=bkSelected();if(!items.length){showAlert('请先勾选备份','error');return}
  items.forEach(function(it){
    var url=it.kind==='config'?'/api/backup_download?name=':(it.kind==='auto'?'/api/auto_backup_download?name=':'/api/chat_backup_download?name=');
    window.open(url+encodeURIComponent(it.name),'_blank');
  });
}
function bkBulkUpload(){
  var items=bkSelected();if(!items.length){showAlert('请先勾选备份','error');return}
  var done=0,fail=0;
  items.forEach(function(it){
    fetchAPI('/api/netdisk?action=upload&name='+encodeURIComponent(it.name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
      d.success?done++:fail++;if(done+fail===items.length)showAlert('上传完成 '+done+' 个'+(fail?'，失败 '+fail+' 个':''),fail?'error':'success');
    }).catch(function(){fail++;if(done+fail===items.length)showAlert('上传失败 '+fail+' 个','error')});
  });
}
function bkBulkDelete(){
  var items=bkSelected();if(!items.length){showAlert('请先勾选备份','error');return}
  mtConfirm('批量删除备份','确认删除选中的 '+items.length+' 个本机备份？网盘副本不受影响。',function(){
    var done=0,fail=0;
    items.forEach(function(it){
      var url=it.kind==='config'?'/api/backup_delete?name=':(it.kind==='auto'?'/api/auto_backup_delete?name=':'/api/chat_backup_delete?name=');
      fetch(url+encodeURIComponent(it.name)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
        d.success?done++:fail++;if(done+fail===items.length){showAlert('已删除 '+done+' 个'+(fail?'，失败 '+fail+' 个':''),fail?'error':'success');loadAllBackups()}
      }).catch(function(){fail++;if(done+fail===items.length){showAlert('删除失败 '+fail+' 个','error');loadAllBackups()}});
    });
  });
}
