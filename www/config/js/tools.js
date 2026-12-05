/* ============================================================
   工具模块 - 快捷诊断 + 输入法管理
   ============================================================ */

// ── 输入法管理 ──
var shurufaInstalled = false;
var shurufaPollTimer = null;

function loadShurufa(){
  if(shurufaPollTimer){clearInterval(shurufaPollTimer);shurufaPollTimer=null;}
  // 状态读取统一从面板快照 diagnostic 表获取（shurufa 子块）
  getJSON('/api/dashboard_snapshot?module=diagnostic', function(d){
    var box=document.getElementById('shurufaBox');
    if(!box) return; // 输入法面板尚未打开
    var s = (d && d.shurufa) || {};
    var output=((s.output)||'').replace(/\x1b\[[0-9;]*m/g,'').replace(/\[INFO\]|\[WARN\]|\[ERROR\]/g,'');
    shurufaInstalled = output.indexOf('IM_STATUS:INSTALLED')>=0;
    var html='<div style="font-size:.78rem;line-height:1.8;white-space:pre-wrap;max-height:200px;overflow-y:auto">'+output.replace('IM_STATUS:INSTALLED','').replace('IM_STATUS:NOT_INSTALLED','')+'</div>';
    html+='<div class="btn-group" style="margin-top:10px">';
    if(shurufaInstalled){
      html+='<button class="btn btn-danger btn-sm" onclick="startInstall(\'shurufa_remove\',\'卸载\')">卸载输入法</button>';
      html+='<button class="btn btn-default btn-sm" onclick="shurufaAction(\'shurufa_start\',\'重启\')">重启输入法</button>';
    } else {
      html+='<button class="btn btn-primary btn-sm" onclick="document.getElementById(\'shurufaModal\').classList.add(\'show\')">安装中文输入法</button>';
    }
    html+='<button class="btn btn-default btn-sm" onclick="loadShurufa()">刷新状态</button>';
    html+='<button class="btn btn-default btn-sm" onclick="shurufaAction(\'shurufa_restart_vnc\',\'重启VNC\')">重启VNC服务</button>';
    html+='</div>';
    html+='<div style="margin-top:8px;font-size:.7rem;color:var(--text-muted)">💡 安装后需<b>重启VNC服务</b>才能生效。远程桌面中按 <b>Ctrl+空格</b> 切换中文输入。</div>';
    box.innerHTML=html;
  }, function(e){ console.log('loadShurufa error', e); });
}

function shurufaAction(cmd, label){
  var btn=(typeof window.event!=='undefined'&&window.event)?window.event.target:null;
  if(!btn||!btn.tagName)return;
  btn.disabled=true;
  var origText=btn.textContent;
  btn.textContent='执行中...';
  fetch('/api/action?action='+cmd+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    btn.disabled=false;btn.textContent=origText;
    showAlert(d.msg||'完成',d.success?'success':'error');
    setTimeout(loadShurufa,1500);
  });
}

function startInstall(cmd, name){
  document.getElementById('shurufaModal').classList.remove('show');
  var isUninstall = cmd==='shurufa_remove';
  showAlert(isUninstall ? '正在卸载输入法...' : '正在安装 '+name+' 输入法...','info');

  var box=document.getElementById('shurufaBox');
  var oldLog=document.getElementById('shurufaLog');if(oldLog)oldLog.remove();
  if(shurufaPollTimer){clearInterval(shurufaPollTimer);shurufaPollTimer=null;}

  var btns=box.querySelectorAll('button');
  btns.forEach(function(b){if(b.textContent.indexOf('安装')>=0 || b.textContent.indexOf('卸载')>=0){b.disabled=true;b.textContent='执行中...';}});

  var logDiv=document.createElement('div');
  logDiv.id='shurufaLog';
  logDiv.style.cssText='margin-top:10px;background:#1a1a2e;color:#0f0;padding:10px;border-radius:6px;font-family:monospace;font-size:.7rem;max-height:300px;overflow-y:auto';
  var pre=document.createElement('pre');
  pre.id='shurufaLogContent';
  pre.style.cssText='white-space:pre-wrap;word-break:break-all;margin:0';
  pre.textContent='';
  logDiv.appendChild(pre);
  box.appendChild(logDiv);

  var done=false;
  var tick=function(){
    fetch('/api/action?action=shurufa_log&t='+Date.now()).then(function(r){return r.json()}).then(function(rd){
      var el=document.getElementById('shurufaLogContent');if(!el)return;
      var txt=(rd.output||'').replace(/\x1b\[[0-9;]*m/g,'').replace(/\[INFO\]|\[WARN\]|\[ERROR\]/g,'');
      if(!txt) txt='正在初始化...\n';
      el.textContent=txt;
      logDiv.scrollTop=logDiv.scrollHeight;
      if(txt.indexOf('IM_DONE:OK')>=0 && !done){
        done=true;
        if(shurufaPollTimer){clearInterval(shurufaPollTimer);shurufaPollTimer=null;}
        showAlert(isUninstall ? '输入法已卸载' : name+' 安装完成','success');
        loadShurufa();
        el.textContent+= '\n\n>>> 自动重启VNC服务...';
        logDiv.scrollTop=logDiv.scrollHeight;
        fetch('/api/action?action=shurufa_restart_vnc&t='+Date.now()).then(function(r){return r.json()}).then(function(){
          el.textContent+= '\n>>> VNC服务已重启！';
          logDiv.scrollTop=logDiv.scrollHeight;
        }).catch(function(){
          el.textContent+= '\n>>> VNC重启失败，请手动重启';
          logDiv.scrollTop=logDiv.scrollHeight;
        });
      }
    });
  };
  tick();
  shurufaPollTimer=setInterval(tick,1500);
  fetch('/api/action?action='+cmd+'&t='+Date.now());
}

// ── 快捷诊断 ──
// 数据驱动的诊断卡片（现代状态卡片 + 模态框输出）
var diagItems=[
  {group:'系统资源'},
  {cmd:'disk_check',  icon:'&#x1F4BE;', title:'磁盘检查',    desc:'查看磁盘空间使用'},
  {cmd:'memory_check',icon:'&#x1F4CA;', title:'内存检查',    desc:'查看内存占用情况'},
  {cmd:'process_check',icon:'&#x1F4CB;', title:'进程检查',    desc:'查看关键进程存活'},
  {group:'网络与端口'},
  {cmd:'network_check',icon:'&#x1F4E1;', title:'网络检查',   desc:'检测内外网连通性'},
  {cmd:'port_check',  icon:'&#x1F310;', title:'端口检查',    desc:'检测监听端口占用'},
  {cmd:'firewall',    icon:'&#x1F512;', title:'防火墙放行', desc:'检查并放行所需端口'},
  {cmd:'rdp_check',   icon:'&#x1F5A5;', title:'RDP 诊断',    desc:'检查 RDP 3389 端口与 xrdp 状态'},
  {group:'服务状态'},
  {cmd:'systemctl_status',icon:'&#x2699;', title:'服务状态',  desc:'查看各服务运行状态'},
  {cmd:'openclaw_check',icon:'&#x1F980;', title:'小龙虾诊断', desc:'检查 OpenClaw 网关与微信绑定'},
  {cmd:'memotrace_check',icon:'&#x1F4C4;', title:'留痕诊断',  desc:'检查 MemoTrace 留痕服务与 DB'},
  {cmd:'restart_all', icon:'&#x1F504;', title:'重启所有服务', desc:'一键重启全部服务', danger:true},
  {group:'运行日志'},
  {cmd:'log_vnc',     icon:'&#x1F5A5;', title:'VNC 日志',    desc:'查看虚拟桌面运行日志'},
  {cmd:'log_wechat',  icon:'&#x1F4AC;', title:'微信日志',    desc:'查看微信客户端日志'},
  {cmd:'log_heartbeat',icon:'&#x1F499;', title:'心跳日志',    desc:'查看守护心跳日志'},
  {cmd:'log_novnc',   icon:'&#x1F4BB;', title:'noVNC 日志',  desc:'查看网页 VNC 日志'}
];

function renderDiagGrid(){
  var grid=document.getElementById('diagGrid');
  if(!grid) return;
  var html='';
  diagItems.forEach(function(it){
    if(it.group){
      html+='<div style="grid-column:1/-1;font-size:.78rem;font-weight:600;color:var(--text-muted);padding:6px 0 2px;border-bottom:1px solid var(--border)">'+it.group+'</div>';
      return;
    }
    html+='<button type="button" class="diag-item'+(it.danger?' danger':'')+'" onclick="quickCmd(\''+it.cmd+'\')">'
        + '<span class="diag-icon">'+it.icon+'</span>'
        + '<span class="diag-meta"><span class="diag-title">'+it.title+'</span>'
        + '<span class="diag-desc">'+it.desc+'</span></span>'
        + '<span class="diag-go">&#x203A;</span>'
        + '</button>';
  });
  grid.innerHTML=html;
}

function openCmdModal(cmd){
  var it=diagItems.filter(function(x){return x.cmd===cmd})[0];
  document.getElementById('cmdModalTitle').textContent=it?it.title:cmd;
  document.getElementById('cmdOutputContent').textContent='执行中...';
  document.getElementById('cmdModal').classList.add('show');
}

function closeCmdModal(){
  document.getElementById('cmdModal').classList.remove('show');
}

function clearCmd(){
  document.getElementById('cmdOutputContent').textContent='';
  closeCmdModal();
  lastCmd=null;
}

// ── 留痕清理（工具箱卡片） ──
var mtCleanupData=null;
function mtFmtBytes(n){
  n=Number(n)||0;
  if(n>=1073741824) return (n/1073741824).toFixed(2)+' GB';
  if(n>=1048576) return (n/1048576).toFixed(1)+' MB';
  if(n>=1024) return (n/1024).toFixed(1)+' KB';
  return n+' B';
}
function mtSelectedCats(){
  var out=[];
  document.querySelectorAll('.mtCat').forEach(function(cb){if(cb.checked)out.push(cb.value)});
  return out;
}
function mtUpdateAfter(){
  if(!mtCleanupData)return;
  var sel=0;
  document.querySelectorAll('.mtCat').forEach(function(cb){
    if(cb.checked) sel+=parseInt(cb.getAttribute('data-bytes')||'0',10);
  });
  var el=document.getElementById('mtCleanupAfter');
  if(el) el.textContent=mtFmtBytes(mtCleanupData.disk.free+sel);
}
function mtCleanupStats(){
  if(!document.getElementById('mtCleanupList'))return;
  fetch('/api/memotrace_proxy?path='+encodeURIComponent('/api/cleanup/stats')+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(d.error){document.getElementById('mtCleanupSummary').textContent='统计失败: '+d.error;return}
    mtCleanupData=d;
    var total=0;
    (d.categories||[]).forEach(function(c){total+=c.bytes||0});
    document.getElementById('mtCleanupSummary').innerHTML=
      '磁盘分区：<b>'+mtFmtBytes(d.disk.total)+'</b> ｜ 已用 <b>'+mtFmtBytes(d.disk.used)+'</b> ｜ 当前剩余 <b>'+mtFmtBytes(d.disk.free)+'</b><br>'+
      '可清理合计：<b style="color:var(--warning)">'+mtFmtBytes(total)+'</b> ｜ 清理后预计剩余 <b id="mtCleanupAfter" style="color:var(--success)">'+mtFmtBytes(d.disk.free)+'</b>';
    var html='';
    var mtMax=Math.max.apply(null,(d.categories||[]).map(function(c){return c.bytes||0}).concat([1]));
    (d.categories||[]).forEach(function(c){
      var bytes=c.bytes||0, files=c.files||0;
      // 占比条：按占最大项的比例；为 0 的项不画
      var bar='';
      if(bytes>0){
        var pct=Math.max(2,bytes/mtMax*100);
        bar='<span class="clean-card-bar"><span style="width:'+pct.toFixed(1)+'%;background:var(--primary,#07C160)"></span></span>';
      }
      html+='<label class="clean-card">'+
        '<span class="clean-card-top">'+
          '<input type="checkbox" class="mtCat" value="'+diagEsc(c.id)+'" data-bytes="'+bytes+'" onchange="mtUpdateAfter()">'+
          '<span class="clean-card-name">'+diagEsc(c.name)+'</span>'+
          '<span class="clean-card-size">'+mtFmtBytes(bytes)+'</span>'+
        '</span>'+bar+
        '<span class="clean-card-desc">'+diagEsc(c.desc)+'</span>'+
        '<span class="clean-card-path">'+diagEsc(c.path)+'　·　'+files+' 个文件</span>'+
        '</label>';
    });
    document.getElementById('mtCleanupList').innerHTML=html;
    var all=document.getElementById('mtCleanupAll');if(all)all.checked=false;
  }).catch(function(e){
    document.getElementById('mtCleanupSummary').textContent='统计请求失败: '+(e&&e.message?e.message:e);
  });
}
function mtToggleAll(on){
  document.querySelectorAll('.mtCat').forEach(function(cb){cb.checked=on});
  mtUpdateAfter();
}
function mtCleanupSelected(){
  var cats=mtSelectedCats();
  if(!cats.length){mtNotice('请先勾选要清理的内容（或点“全选”）。','error');return}
  var wxid=(document.getElementById('mtCleanupWxid')||{}).value||'';
  var body={categories:cats,wxid:wxid.trim(),dry_run:true};
  fetch('/api/memotrace_proxy?path='+encodeURIComponent('/api/cleanup/exports')+'&method=POST',{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }).then(function(r){return r.json()}).then(function(d){
    if(d.error){mtNotice('统计失败: '+d.error,'error');return}
    if(!d.files){mtNotice('所选范围内没有可清理文件。','info');return}
    var detail=(d.results||[]).map(function(x){return '· '+x.name+'：'+mtFmtBytes(x.bytes)+'（'+x.files+' 个）'}).join('\n');
    var msg='预计清理 '+d.files+' 个文件 / '+mtFmtBytes(d.bytes)+'\n'+detail+'\n\n'+
      '当前剩余 '+mtFmtBytes((mtCleanupData&&mtCleanupData.disk.free)||0)+
      ' → 清理后约 '+mtFmtBytes(d.free_after||0)+'\n\n'+
      '示例：\n'+(d.preview||[]).slice(0,5).join('\n')+'\n\n确认删除？此操作不可撤销。';
    mtConfirm('确认清理生成文件', msg, function(){
      fetch('/api/memotrace_proxy?path='+encodeURIComponent('/api/cleanup/exports_async')+'&method=POST',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({categories:cats,wxid:wxid.trim()})
      }).then(function(r){return r.json()}).then(function(d){
        if(!d.success){mtNotice(d.error||'启动清理失败','error');return}
        mtProgressModal('正在清理留痕生成文件',
          '/api/memotrace_proxy?path='+encodeURIComponent('/api/cleanup/progress')+'&id='+encodeURIComponent(d.task),
          function(res){
            mtCleanupStats();
            if(res&&res.result&&res.result.files!==undefined){
              mtNotice('已清理 '+res.result.files+' 个文件，释放约 '+mtFmtBytes(res.result.bytes)+'。','success');
            }
          });
      }).catch(function(e){mtNotice('清理请求失败: '+(e&&e.message?e.message:e),'error')});
    });
  }).catch(function(e){mtNotice('预览请求失败: '+(e&&e.message?e.message:e),'error')});
}

// ── 面板内模态框（替代浏览器原生 confirm/prompt/alert） ──
function mtModal(title, message, onOk, opts){
  opts = opts || {};
  var overlay=document.createElement('div');
  overlay.className='modal-overlay show';
  overlay.style.zIndex='300';
  var box=document.createElement('div');
  box.className='modal-box';
  box.style.cssText='max-width:680px;width:92%;max-height:86vh;overflow:auto';
  box.onclick=function(e){e.stopPropagation()};
  function close(){ if(overlay.parentNode) overlay.parentNode.removeChild(overlay); }
  overlay.onclick=function(e){ if(e.target===overlay) close(); };
  var head=document.createElement('div');
  head.style.cssText='display:flex;justify-content:space-between;align-items:center;margin-bottom:12px';
  var h=document.createElement('h4'); h.style.margin='0'; h.textContent=title;
  var x=document.createElement('button'); x.className='btn btn-sm btn-default'; x.textContent='✕'; x.onclick=close;
  head.appendChild(h); head.appendChild(x);
  var body=document.createElement('div');
  body.style.cssText='font-size:.85rem;line-height:1.8;white-space:pre-wrap;word-break:break-word;max-height:52vh;overflow:auto;background:var(--bg-secondary);padding:12px;border-radius:8px';
  if(opts.node) body.appendChild(opts.node);
  else if(opts.html) body.innerHTML=message; else body.textContent=message;
  var input=null;
  if(opts.input){
    input=document.createElement('input');
    input.type='text'; input.value=opts.input||'';
    input.style.cssText='width:100%;margin-top:12px;font-size:.85rem;padding:8px';
    body.appendChild(input);
  }
  var foot=document.createElement('div');
  foot.style.cssText='display:flex;justify-content:flex-end;gap:8px;margin-top:14px';
  var cancel=document.createElement('button'); cancel.className='btn btn-default btn-sm'; cancel.textContent='取消'; cancel.onclick=close;
  var ok=document.createElement('button'); ok.className='btn btn-primary btn-sm'; ok.textContent=opts.okText||'确定';
  ok.onclick=function(){ var val=input?input.value:null; close(); if(onOk) onOk(val); };
  foot.appendChild(cancel); foot.appendChild(ok);
  box.appendChild(head); box.appendChild(body); box.appendChild(foot);
  overlay.appendChild(box); document.body.appendChild(overlay);
  if(input){ input.focus(); input.select(); }
}
function mtConfirm(title,msg,onOk){ mtModal(title,msg,onOk); }
function mtPrompt(title,msg,def,onOk){ mtModal(title,msg,onOk,{input:def||''}); }
function mtNotice(msg,type){
  if(typeof window.showAlert==='function') showAlert(msg,type||'info'); else alert(msg);
}

/* ── Windows 风格进度弹窗 ──────────────────────────────────────
   pollUrl 返回 task_progress 状态；done 后自动切换为结果视图并回调 onDone。
   样式内联，避免依赖页面 CSS；不提供关闭按钮（执行中不允许中断后台任务）。
*/
function mtProgressModal(title, pollUrl, onDone){
  var overlay=document.createElement('div');
  overlay.className='modal-overlay show';
  overlay.style.zIndex='320';
  var box=document.createElement('div');
  box.className='modal-box';
  box.style.cssText='max-width:560px;width:92%;padding:22px 24px;box-sizing:border-box';
  var h=document.createElement('h4');
  h.style.cssText='margin:0 0 16px;font-size:1.02rem';
  h.textContent=title;
  var stage=document.createElement('div');
  stage.style.cssText='font-size:.82rem;color:var(--text,#333);margin-bottom:10px;min-height:1.4em';
  stage.textContent='准备中...';
  var track=document.createElement('div');
  track.style.cssText='height:18px;border:1px solid var(--border,#d0d0d0);border-radius:3px;overflow:hidden;background:var(--bg-secondary,#f0f0f0);position:relative';
  var bar=document.createElement('div');
  bar.style.cssText='height:100%;width:0%;background:linear-gradient(90deg,#07C160,#52c41a);transition:width .25s ease';
  var pct=document.createElement('div');
  pct.style.cssText='position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:.7rem;font-weight:700;color:#111;text-shadow:0 1px 1px rgba(255,255,255,.6)';
  pct.textContent='0%';
  track.appendChild(bar); track.appendChild(pct);
  var detail=document.createElement('div');
  detail.style.cssText='font-size:.72rem;color:var(--text-muted,#888);margin-top:9px;min-height:1.3em';
  var foot=document.createElement('div');
  foot.style.cssText='display:flex;justify-content:flex-end;gap:8px;margin-top:18px';
  var closeBtn=document.createElement('button');
  closeBtn.className='btn btn-primary btn-sm';
  closeBtn.textContent='完成';
  closeBtn.style.display='none';
  closeBtn.onclick=function(){ if(overlay.parentNode)overlay.parentNode.removeChild(overlay); };
  foot.appendChild(closeBtn);
  box.appendChild(h); box.appendChild(stage); box.appendChild(track);
  box.appendChild(detail); box.appendChild(foot);
  overlay.appendChild(box);
  document.body.appendChild(overlay);

  var timer=null, lastError='';
  function done(data){
    if(timer)clearInterval(timer);
    var ok=data && data.success!==false && !data.error;
    stage.textContent=ok?'清理完成':'清理未完成';
    bar.style.background=ok?'linear-gradient(90deg,#07C160,#52c41a)':'linear-gradient(90deg,#ff9800,#f5222d)';
    detail.textContent=data&&data.error?data.error:(data&&data.stage?data.stage:'');
    closeBtn.style.display='';
    if(onDone)onDone(data||{});
  }
  function poll(){
    fetch(pollUrl+'&t='+Date.now(),{credentials:'same-origin'})
      .then(function(r){return r.json()})
      .then(function(d){
        if(!d||d.error){ lastError=(d&&d.error)||'进度查询失败'; done({error:lastError,success:false}); return; }
        stage.textContent=d.stage||'处理中...';
        var p=Math.max(0,Math.min(100,Number(d.percent)||0));
        bar.style.width=p+'%';
        pct.textContent=p+'%';
        detail.textContent=(d.detail||'')+(d.total?('   ·   第 '+d.current+' / '+d.total+' 步'):'');
        if(d.done)done(d);
      })
      .catch(function(e){ lastError=e&&e.message||'网络错误'; done({error:lastError,success:false}); });
  }
  poll();
  timer=setInterval(poll,600);
}

// ── 系统工具：DNS / 缓存清理 / 磁盘扩容 ──
function sysTool(tool, mode, args, cb){
  var url='/api/sys_tool?tool='+encodeURIComponent(tool)+'&mode='+encodeURIComponent(mode)+'&args='+encodeURIComponent(args||'')+'&t='+Date.now();
  fetch(url).then(function(r){return r.json()}).then(function(d){
    if(d.need_login){window.location.href='/login';return}
    cb(d);
  }).catch(function(e){cb({success:false,output:'请求失败: '+(e&&e.message?e.message:e)})});
}
function sysDnsRefresh(){
  sysTool('dns','show','',function(d){
    var el=document.getElementById('sysDnsOut');if(el)el.textContent=d.output||'无输出';
  });
}
function sysDnsApply(){
  var a=document.getElementById('sysDns1').value.trim();
  var b=document.getElementById('sysDns2').value.trim();
  if(!a){mtNotice('请填写主 DNS','error');return}
  mtConfirm('确认修改 DNS','确认将 DNS 改为 '+a+(b?' / '+b:'')+'？原配置会自动备份。',function(){
    sysTool('dns','set',a+(b?' '+b:''),function(d){
      mtNotice(d.success?'DNS 已应用':'应用失败:\n'+d.output, d.success?'success':'error');
      sysDnsRefresh();
    });
  });
}
function sysDnsReset(){
  mtConfirm('恢复 DNS','确认恢复最近一次备份的 DNS 配置？',function(){
    sysTool('dns','reset','',function(d){mtNotice(d.output);sysDnsRefresh()});
  });
}
/* 清理项风险等级：safe 安全 / warn 警告 / danger 危险
   徽章与进度条按等级取色（绿 / 橙 / 红） */
var CLEAN_LEVELS={
  safe:{label:'安全',color:'#52c41a'},
  warn:{label:'警告',color:'#fa8c16'},
  danger:{label:'危险',color:'#f5222d'}
};
var CLEAN_INFO={
  apt:{level:'safe',impact:'只删已安装包的下载缓存，可随时重新下载，不影响系统运行'},
  autoremove:{level:'danger',impact:'移除不再被引用的依赖；若有手动需要的库会被移走，可能导致程序无法启动'},
  journal:{level:'safe',impact:'压缩至最近约200MB，仅影响历史日志查询'},
  logs:{level:'safe',impact:'只删30天前项目日志，不影响运行'},
  tmp:{level:'safe',impact:'只删7天前普通文件；极少数长期程序依赖/tmp旧文件'},
  pip:{level:'safe',impact:'只删下载缓存，之后安装变慢，不影响运行'},
  npm:{level:'safe',impact:'只删npm缓存，之后安装变慢，不影响运行'}
};
function sysCleanScan(){
  var box=document.getElementById('sysCleanOut');
  if(box)box.textContent='正在扫描缓存与日志...';
  sysTool('cleanup','scan','',function(d){
    if(d.success===false&&box){box.innerHTML='<span style="color:#f5222d">扫描失败：'+diagEsc(d.output||'未知错误')+'</span>';return}
    var out=d.output||'';
    var list=[], html='', total=0, avail='';
    out.split('\n').forEach(function(line){
      if(/^磁盘可用:/.test(line)) avail=line.replace(/^磁盘可用:\s*/,'');
      var p=line.split('|');
      if(p.length===4){ list.push(p); total+=parseInt(p[2],10)||0; }
    });
    if(box)box.innerHTML='磁盘可用：<b>'+diagEsc(avail)+'</b> ｜ 可清理合计：<b style="color:var(--warning)">'+mtFmtBytes(total)+'</b>（'+list.length+' 项）';
    var max=Math.max.apply(null,list.map(function(p){return parseInt(p[2],10)||0}).concat([1]));
    list.forEach(function(p){
      var bytes=parseInt(p[2],10)||0;
      var info=CLEAN_INFO[p[0]]||{level:'safe',impact:'不影响系统运行'};
      var lv=CLEAN_LEVELS[info.level]||CLEAN_LEVELS.safe;
      var badge='<span style="background:'+lv.color+';color:#fff;font-size:.62rem;padding:1px 6px;border-radius:10px;flex-shrink:0">'+lv.label+'</span>';
      // 进度条：按占最大项的比例；为 0 的项不画（无内容可释放，显示空条无意义）
      var bar='';
      if(bytes>0){
        var pct=Math.max(2,bytes/max*100);
        bar='<span class="clean-card-bar"><span style="width:'+pct.toFixed(1)+'%;background:'+lv.color+'"></span></span>';
      }
      html+='<label class="clean-card">'+
        '<span class="clean-card-top">'+
          '<input type="checkbox" class="sysCleanItem" value="'+diagEsc(p[0])+'" data-bytes="'+bytes+'">'+
          '<span class="clean-card-name">'+diagEsc(p[1])+'</span>'+badge+
          '<span class="clean-card-size">'+mtFmtBytes(bytes)+'</span>'+
        '</span>'+bar+
        '<span class="clean-card-desc">'+diagEsc(info.impact)+'</span>'+
        '<span class="clean-card-path">'+diagEsc(p[3])+'</span>'+
        '</label>';
    });
    var el=document.getElementById('sysCleanList');if(el)el.innerHTML=html||'<div style="color:var(--text-muted)">未找到可清理项</div>';
    var all=document.getElementById('sysCleanAll');if(all)all.checked=false;
  });
}
function sysCleanToggleAll(on){
  document.querySelectorAll('.sysCleanItem').forEach(function(cb){cb.checked=on});
}
function sysCleanSelected(){
  var ids=[];
  document.querySelectorAll('.sysCleanItem').forEach(function(cb){if(cb.checked)ids.push(cb.value)});
  if(!ids.length){mtNotice('请先勾选要清理的项目（或点“全选”）。','error');return}
  var bytes=0;
  document.querySelectorAll('.sysCleanItem').forEach(function(cb){if(cb.checked)bytes+=parseInt(cb.getAttribute('data-bytes')||'0',10)});
  mtConfirm('确认清理缓存','确认清理所选项目？预计释放约 '+mtFmtBytes(bytes)+'。此操作不可撤销。',function(){
    fetch('/api/sys_tool_async?args='+encodeURIComponent(ids.join(','))+'&t='+Date.now())
      .then(function(r){return r.json()})
      .then(function(d){
        if(!d.success){mtNotice(d.error||'启动清理失败','error');return}
        mtProgressModal('正在清理缓存与日志',
          '/api/task_progress?id='+encodeURIComponent(d.task),
          function(res){
            sysCleanScan();
            if(res&&res.result&&res.result.output)mtNotice(res.result.output,'success');
          });
      })
      .catch(function(e){mtNotice('启动清理失败: '+(e&&e.message||e),'error')});
  });
}
function diskBytes(s){
  var m=String(s||'').match(/([0-9.]+)\s*([KMGTP]?)/i);
  if(!m) return 0;
  var v=parseFloat(m[1]), u=(m[2]||'').toUpperCase();
  return v*({K:1024,M:1048576,G:1073741824,T:1099511627776}[u]||1);
}
function renderDiskMap(text){
  var lines=(text||'').split('\n').map(function(x){return x.replace(/^\s+|\s+$/g,'')});
  var inBlock=false, disks={}, current=null;
  lines.forEach(function(line){
    if(line.indexOf('=== 块设备')===0){inBlock=true;return}
    if(line.indexOf('===')===0){inBlock=false;return}
    if(!inBlock||!line||line.indexOf('NAME')===0)return;
    var p=line.split(/\s+/);
    var name=p[0].replace(/[├└│─]/g,'');
    var size=p[1]||'', fs=p[2]||'';
    var last=p[p.length-1]||'';
    var mnt=(p.length>=5 && /^\//.test(last))?last:'';
    if(last==='[SWAP]'){ fs='swap'; mnt=''; }
    if(/^(sd[a-z]|nvme[0-9]+n[0-9]+|vd[a-z]|mmcblk[0-9]+)$/.test(name)){
      disks[name]={name:name,size:diskBytes(size),parts:[],sizeText:size};
      current=name;
    } else if(current && disks[current] && p.length>=2){
      disks[current].parts.push({name:name,size:diskBytes(size),sizeText:size,fs:fs,mnt:mnt});
    }
  });
  var html='';
  Object.keys(disks).forEach(function(k){
    var d=disks[k];
    var segs=d.parts.map(function(p){
      var pct=d.size?Math.max(3,p.size/d.size*100):10;
      var color=p.mnt?'#52c41a':(p.fs?'#1890ff':'#fa8c16');
      var label=p.name+' '+p.sizeText+(p.mnt?' · '+p.mnt:(p.fs?' · '+p.fs:' · 未挂载'));
      // 太窄的色块不显示文字（会被裁成半个字），靠 title 提示与下方表格补充
      var text=pct>=8?diagEsc(p.name):'';
      return '<div class="disk-seg" data-dev="'+diagEsc(p.name)+'" title="'+diagEsc(label)+'（点击选中）" style="width:'+pct.toFixed(2)+'%;background:'+color+';height:34px;display:flex;align-items:center;justify-content:center;color:#fff;font-size:.68rem;overflow:hidden;white-space:nowrap;border-right:1px solid rgba(0,0,0,.25);cursor:pointer">'+text+'</div>';
    }).join('');
    html+='<div style="border:1px solid var(--border);border-radius:8px;padding:10px 12px;margin-bottom:8px;background:var(--bg-secondary)">'+
      '<div style="display:flex;justify-content:space-between;font-size:.82rem;margin-bottom:7px"><b>/dev/'+diagEsc(d.name)+'</b><span>'+diagEsc(d.sizeText)+'</span></div>'+
      '<div style="display:flex;background:rgba(0,0,0,.15);border-radius:5px;overflow:hidden">'+segs+'</div>'+
      '<div style="font-size:.7rem;color:var(--text-muted);margin-top:6px">'+
      d.parts.map(function(p){return diagEsc(p.name)+' '+diagEsc(p.sizeText)+(p.mnt?' → '+diagEsc(p.mnt):'（未挂载）')}).join(' ｜ ')+'</div></div>';
  });
  return html||'<div style="color:var(--text-muted)">未读取到磁盘信息</div>';
}
/* 结构化设备表格：设备 / 容量 / 类型 / 文件系统 / 挂载点 / 状态 */
function renderDiskTable(devices){
  if(!devices||!devices.length)return '<div style="font-size:.76rem;color:var(--text-muted)">未读取到设备</div>';
  var rows=devices.filter(function(d){return d.type==='disk'||d.type==='part'}).map(function(d){
    var badge=d.mounted?'<span style="color:#52c41a">已挂载</span>'
      :(d.type==='disk'?'<span style="color:#fa8c16">整盘</span>':'<span style="color:#1890ff">未挂载分区</span>');
    var sel=d.type==='part'&&!d.mounted&&d.fs!=='swap';
    return '<tr data-dev="'+diagEsc(d.name)+'" style="cursor:'+(sel?'pointer':'default')+'" title="'+(sel?'点击选中此分区':'')+'">'+
      '<td style="padding:5px 7px;border-bottom:1px solid var(--border,#eee)"><code>'+diagEsc(d.name)+'</code></td>'+
      '<td style="padding:5px 7px;border-bottom:1px solid var(--border,#eee)">'+diagEsc(d.size)+'</td>'+
      '<td style="padding:5px 7px;border-bottom:1px solid var(--border,#eee)">'+(d.type==='disk'?'磁盘':'分区')+'</td>'+
      '<td style="padding:5px 7px;border-bottom:1px solid var(--border,#eee)">'+diagEsc(d.fs||'—')+'</td>'+
      '<td style="padding:5px 7px;border-bottom:1px solid var(--border,#eee)">'+diagEsc(d.mnt||'—')+'</td>'+
      '<td style="padding:5px 7px;border-bottom:1px solid var(--border,#eee)">'+badge+'</td></tr>';
  }).join('');
  return '<table style="width:100%;border-collapse:collapse;font-size:.74rem">'+
    '<thead><tr style="color:var(--text-muted);text-align:left">'+
    '<th style="padding:5px 7px">设备</th><th style="padding:5px 7px">容量</th><th style="padding:5px 7px">类型</th>'+
    '<th style="padding:5px 7px">文件系统</th><th style="padding:5px 7px">挂载点</th><th style="padding:5px 7px">状态</th>'+
    '</tr></thead><tbody>'+rows+'</tbody></table>';
}

/* 点击磁盘色块或设备行 → 把它带入向导 */
function sysDiskPick(dev){
  if(!dev)return;
  sysDiskWizard(dev);
}

var diskDevices=[];
function parseDiskDevices(text){
  var out=[];
  (text||'').split('\n').forEach(function(line){
    var m=line.match(/^NAME="([^"]+)"\s+SIZE="([^"]+)"\s+FSTYPE="([^"]*)"\s+MOUNTPOINT="([^"]*)"\s+TYPE="([^"]+)"\s*$/);
    if(!m)return;
    out.push({name:'/dev/'+m[1],size:m[2],fs:m[3],mnt:m[4],type:m[5],mounted:!!m[4]&&m[4]!=='[SWAP]'});
  });
  return out;
}
function fillDiskSelect(devices){
  var sel=document.getElementById('sysDiskDev');if(!sel)return;
  diskDevices=devices||[];
  var parts=diskDevices.filter(function(d){return d.type==='part'&&!d.mounted&&d.fs!=='swap'});
  var disks=diskDevices.filter(function(d){return d.type==='disk'});
  var html='<option value="">请选择磁盘或分区</option>';
  if(parts.length){
    html+='<optgroup label="可挂载分区（未挂载）">';
    parts.forEach(function(d){
      html+='<option value="'+diagEsc(d.name)+'">'+diagEsc(d.name)+' · '+diagEsc(d.size)+(d.fs?' · '+diagEsc(d.fs):' · 无文件系统')+'</option>';
    });
    html+='</optgroup>';
  }
  if(disks.length){
    html+='<optgroup label="整盘（可创建新分区）">';
    disks.forEach(function(d){
      var hasPart=diskDevices.some(function(x){return x.name.indexOf(d.name)===0&&x.name!==d.name&&x.type==='part'});
      html+='<option value="'+diagEsc(d.name)+'" data-disk="1">'+diagEsc(d.name)+' · '+diagEsc(d.size)+(hasPart?' · 已有分区':' · 空白新盘')+'</option>';
    });
    html+='</optgroup>';
  }
  sel.innerHTML=html;
  sysDiskDevChange();
}
function sysDiskDevChange(){
  var sel=document.getElementById('sysDiskDev');if(!sel)return;
  var opt=sel.options[sel.selectedIndex];
  var isDisk=opt&&opt.getAttribute('data-disk')==='1';
  var btn=document.getElementById('sysDiskInitBtn');
  if(btn)btn.style.display=isDisk?'inline-block':'none';
}
function sysDiskScan(){
  var status=document.getElementById('sysDiskStatus');
  var map=document.getElementById('sysDiskMap');
  if(status)status.textContent='正在扫描磁盘，请稍候...';
  if(map)map.textContent='正在扫描磁盘，请稍候...';
  sysTool('disk','scan','',function(d){
    var out=d.output||'';
    if(d.success===false){
      if(status)status.innerHTML='<span style="color:#f5222d">扫描失败：'+diagEsc(out||'未知错误')+'</span>';
      if(map)map.innerHTML='<span style="color:#f5222d">扫描失败，请检查登录状态后重试。</span>';
      mtNotice('磁盘扫描失败：'+(out||'未知错误'),'error');
      return;
    }
    var devs=parseDiskDevices(out);
    diskDevices=devs||[];
    if(map){
      map.innerHTML=renderDiskMap(out);
      map.querySelectorAll('.disk-seg').forEach(function(el){
        el.onclick=function(){sysDiskPick(el.getAttribute('data-dev'))};
      });
    }
    var tbl=document.getElementById('sysDiskTable');
    if(tbl){
      tbl.innerHTML=renderDiskTable(devs);
      tbl.querySelectorAll('tr[data-dev]').forEach(function(tr){
        tr.onclick=function(){sysDiskPick(tr.getAttribute('data-dev'))};
      });
    }
    var now=new Date().toLocaleTimeString('zh-CN',{hour12:false});
    if(status)status.textContent='扫描完成 '+now+' ｜ 共 '+devs.length+' 个块设备（'+
      devs.filter(function(x){return x.type==='disk'}).length+' 块磁盘 / '+
      devs.filter(function(x){return x.type==='part'&&!x.mounted&&x.fs!=='swap'}).length+' 个未挂载分区）';
    var el=document.getElementById('sysDiskOut');if(el)el.textContent=out;
  });
}
function sysDiskInit(){
  var sel=document.getElementById('sysDiskDev');
  var dev=sel?sel.value.trim():'';
  if(!dev){mtNotice('请先下拉选择整盘','error');return}
  if(!/^\/dev\/(sd[a-z]|nvme[0-9]+n[0-9]+|vd[a-z]|mmcblk[0-9]+)$/.test(dev)){
    mtNotice('创建分区只能对整盘操作，请选「整盘（可创建新分区）」里的选项','error');return;
  }
  mtConfirm('创建分区',
    '将在 '+dev+' 上创建单一 GPT 分区（仅限空白新盘；已有分区会被安全拒绝）。\n确认继续？',
    function(){
      mtNotice('正在创建分区，请稍候...','info');
      sysTool('disk','init',dev+' INIT:'+dev.replace(/^\/dev\//,''),function(d){
        mtModal('创建分区结果',d.output||'无输出',null,{okText:'关闭'});
        sysDiskScan();
      });
    });
}
function sysDiskPlan(){
  var dev=document.getElementById('sysDiskDev').value.trim();
  var mnt=document.getElementById('sysDiskMnt').value.trim();
  if(!dev||!mnt){mtNotice('请先选择磁盘/分区并填写挂载点','error');return}
  mtNotice('正在生成扩容方案...','info');
  sysTool('disk','plan',dev+' '+mnt,function(d){
    mtModal('扩容方案（仅规划，未执行）',d.output||'无输出',null,{okText:'关闭'});
    var el=document.getElementById('sysDiskOut');if(el)el.textContent=d.output||'无输出';
  });
}
function sysDiskApply(){ sysDiskWizard(); }

/* ── 磁盘扩容向导（图形化分步）─────────────────────────────
   步骤：1 选设备 → 2 创建分区（仅空白整盘）→ 3 选挂载点 → 4 确认执行
   旧的 sysDiskInit/Plan 保留供脚本调用，UI 统一走此向导。
*/
var _diskWizardState={step:1,dev:'',mnt:'',needInit:false};
var MNT_PRESETS=['/wechat/www/memotrace/data','/wechat/data','/wechat/backups','/wechat/exports'];

function sysDiskWizard(preselect){
  if(!diskDevices||!diskDevices.length){mtNotice('请先扫描磁盘','error');return}
  _diskWizardState={step:1,dev:preselect||'',mnt:'',needInit:false};
  var overlay=document.createElement('div');
  overlay.className='modal-overlay show'; overlay.style.zIndex='310';
  var box=document.createElement('div');
  box.className='modal-box';
  box.style.cssText='max-width:720px;width:94%;max-height:88vh;overflow:auto;padding:20px 22px;box-sizing:border-box';
  var head=document.createElement('div');
  head.style.cssText='display:flex;justify-content:space-between;align-items:center;margin-bottom:14px';
  var h=document.createElement('h4'); h.style.margin='0'; h.textContent='💾 磁盘扩容向导';
  var x=document.createElement('button'); x.className='btn btn-sm btn-default'; x.textContent='✕';
  x.onclick=function(){if(overlay.parentNode)overlay.parentNode.removeChild(overlay)};
  head.appendChild(h); head.appendChild(x);
  var steps=document.createElement('div');
  steps.style.cssText='display:flex;gap:6px;margin-bottom:16px;font-size:.72rem';
  ['1 选设备','2 创建分区','3 挂载点','4 执行'].forEach(function(s,i){
    var el=document.createElement('span');
    el.style.cssText='flex:1;text-align:center;padding:6px 4px;border-radius:6px;background:var(--bg-secondary,#f0f0f0);color:var(--text-muted,#999)';
    el.textContent=s;
    steps.appendChild(el);
  });
  var body=document.createElement('div');
  body.style.cssText='min-height:180px;font-size:.82rem';
  var foot=document.createElement('div');
  foot.style.cssText='display:flex;justify-content:flex-end;gap:8px;margin-top:18px';
  box.appendChild(head); box.appendChild(steps); box.appendChild(body); box.appendChild(foot);
  overlay.appendChild(box); document.body.appendChild(overlay);

  function setStep(n){
    _diskWizardState.step=n;
    Array.prototype.forEach.call(steps.children,function(el,i){
      var on=i+1<=n;
      el.style.background=on?'var(--primary,#07C160)':'var(--bg-secondary,#f0f0f0)';
      el.style.color=on?'#fff':'var(--text-muted,#999)';
    });
    foot.innerHTML='';
    var back=document.createElement('button');
    back.className='btn btn-default btn-sm'; back.textContent='上一步';
    back.style.display=n===1?'none':'';
    back.onclick=function(){setStep(n-1)};
    var next=document.createElement('button');
    next.className='btn btn-primary btn-sm';
    next.textContent=n===4?'开始执行':'下一步';
    next.onclick=function(){
      if(n===1&&!_diskWizardState.dev){mtNotice('请先选择一个磁盘或分区','error');return}
      if(n===3&&!_diskWizardState.mnt){mtNotice('请选择或填写挂载点','error');return}
      if(n===4){doApply();return}
      setStep(n+1);
    };
    foot.appendChild(back); foot.appendChild(next);
    body.innerHTML='';
    if(n===1)renderDeviceStep(body);
    else if(n===2)renderInitStep(body);
    else if(n===3)renderMountStep(body);
    else renderConfirmStep(body);
  }
  function devCard(label,sub,dev){
    var selected=_diskWizardState.dev===dev;
    var el=document.createElement('div');
    el.style.cssText='border:1px solid '+(selected?'var(--primary,#07C160)':'var(--border,#ddd)')+
      ';border-radius:8px;padding:10px 12px;margin-bottom:8px;cursor:pointer;background:'+
      (selected?'rgba(7,193,96,.08)':'var(--card-bg,#fff)');
    var t=document.createElement('div'); t.style.cssText='font-weight:700'; t.textContent=label;
    var d=document.createElement('div'); d.style.cssText='font-size:.74rem;color:var(--text-muted,#999);margin-top:3px'; d.textContent=sub;
    el.appendChild(t); el.appendChild(d);
    el.onclick=function(){
      _diskWizardState.dev=dev;
      _diskWizardState.needInit=/^\/dev\/(sd[a-z]|nvme[0-9]+n[0-9]+|vd[a-z]|mmcblk[0-9]+)$/.test(dev);
      setStep(1);
    };
    return el;
  }
  function renderDeviceStep(c){
    var tip=document.createElement('div');
    tip.style.cssText='font-size:.74rem;color:var(--text-muted,#999);margin-bottom:10px';
    tip.textContent='选择要扩容的分区；若是空白新盘，选整盘后下一步会创建分区。';
    c.appendChild(tip);
    var parts=diskDevices.filter(function(d){return d.type==='part'&&!d.mounted&&d.fs!=='swap'});
    var disks=diskDevices.filter(function(d){return d.type==='disk'});
    parts.forEach(function(d){
      c.appendChild(devCard(d.name+'  ·  '+d.size+(d.fs?'  ·  '+d.fs:'  ·  无文件系统'),
        '未挂载分区 · 可直接扩容',d.name));
    });
    disks.forEach(function(d){
      var hasPart=diskDevices.some(function(x){return x.name.indexOf(d.name)===0&&x.name!==d.name&&x.type==='part'});
      c.appendChild(devCard('🆕 '+d.name+'  ·  '+d.size+(hasPart?'  ·  已有分区':'  ·  空白新盘'),
        '整盘 · '+(hasPart?'已有分区，创建分区会被拒绝':'可创建单一 GPT 分区'),d.name));
    });
    if(!parts.length&&!disks.length){c.textContent='没有可用设备，请插入新盘后重新扫描。'}
  }
  function renderInitStep(c){
    if(!_diskWizardState.needInit){
      var ok=document.createElement('div');
      ok.style.cssText='padding:18px;text-align:center;color:var(--primary,#07C160)';
      ok.textContent='✓ 已选择分区 '+_diskWizardState.dev+'，无需创建分区，直接进入下一步。';
      c.appendChild(ok); return;
    }
    var t=document.createElement('div'); t.style.cssText='font-size:.74rem;margin-bottom:10px';
    t.textContent='将在 '+_diskWizardState.dev+' 上创建单一 GPT 分区（仅限空白新盘）。这一步会清空整盘分区表，不可撤销。';
    c.appendChild(t);
    var b=document.createElement('button'); b.className='btn btn-default btn-sm'; b.textContent='⚒ 创建分区';
    b.onclick=function(){
      b.disabled=true; b.textContent='正在创建...';
      sysTool('disk','init',_diskWizardState.dev+' INIT:'+_diskWizardState.dev.replace(/^\/dev\//,''),function(d){
        b.disabled=false; b.textContent='⚒ 创建分区';
        if(!d.success){mtNotice('创建失败：'+(d.output||'未知错误'),'error');return}
        mtNotice('分区已创建，请重新扫描后选择新分区。','success');
        if(overlay.parentNode)overlay.parentNode.removeChild(overlay);
        sysDiskScan();
      });
    };
    c.appendChild(b);
  }
  function renderMountStep(c){
    var t=document.createElement('div'); t.style.cssText='font-size:.74rem;color:var(--text-muted,#999);margin-bottom:10px';
    t.textContent='选择常用挂载点，或填写自定义路径（必须以 /wechat 开头）。';
    c.appendChild(t);
    if(!_diskWizardState.mnt)_diskWizardState.mnt=MNT_PRESETS[0];
    var sel=document.createElement('select');
    sel.style.cssText='width:100%;padding:8px;margin-bottom:8px;font-size:.82rem';
    var opts=MNT_PRESETS.slice();
    if(opts.indexOf(_diskWizardState.mnt)<0)opts.push(_diskWizardState.mnt);
    opts.forEach(function(m){
      var o=document.createElement('option'); o.value=m; o.textContent=m;
      if(_diskWizardState.mnt===m)o.selected=true;
      sel.appendChild(o);
    });
    var custom=document.createElement('input');
    custom.type='text'; custom.value=_diskWizardState.mnt;
    custom.placeholder='或自定义挂载点，如 /wechat/www/memotrace/data';
    custom.style.cssText='width:100%;padding:8px;font-size:.82rem';
    sel.onchange=function(){_diskWizardState.mnt=sel.value;custom.value=sel.value};
    custom.oninput=function(){_diskWizardState.mnt=custom.value.trim()};
    c.appendChild(sel); c.appendChild(custom);
  }
  function renderConfirmStep(c){
    var lines=[
      ['设备',_diskWizardState.dev],
      ['挂载点',_diskWizardState.mnt],
      ['操作','格式化（如需）→ 挂载 → 写入 /etc/fstab → mount -a 验证'],
      ['安全','仅处理你选中的设备；挂载点非空目录会被拒绝，不会覆盖已有数据']
    ];
    lines.forEach(function(p){
      var row=document.createElement('div');
      row.style.cssText='display:flex;gap:10px;padding:7px 0;border-bottom:1px solid var(--border,#eee)';
      var k=document.createElement('span'); k.style.cssText='flex:0 0 70px;color:var(--text-muted,#999)'; k.textContent=p[0];
      var v=document.createElement('span'); v.style.flex='1'; v.textContent=p[1];
      row.appendChild(k); row.appendChild(v); c.appendChild(row);
    });
    var warn=document.createElement('div');
    warn.style.cssText='margin-top:12px;padding:9px 11px;border-radius:6px;background:rgba(255,152,0,.12);color:#ff9800;font-size:.76rem';
    warn.textContent='⚠ 这是高危操作。执行前请确认设备与挂载点正确；令牌由系统自动填写，点「开始执行」即表示确认。';
    c.appendChild(warn);
  }
  function doApply(){
    var token='EXPAND:'+_diskWizardState.dev.replace(/^\/dev\//,'');
    var next=foot.querySelector('.btn-primary');
    if(next){next.disabled=true; next.textContent='执行中...'}
    sysTool('disk','apply',_diskWizardState.dev+' '+_diskWizardState.mnt+' '+token,function(d){
      if(overlay.parentNode)overlay.parentNode.removeChild(overlay);
      mtModal('扩容结果',d.output||'无输出',null,{okText:'关闭'});
      sysDiskScan();
    });
  }
  setStep(1);
}

function schedPresetChange(){
  var s=document.getElementById('schedPreset'),box=document.getElementById('schedCustom');
  if(s&&box)box.style.display=s.value==='custom'?'flex':'none';
  schedPreview();
}
function schedPreview(){
  var s=document.getElementById('schedPreset'),el=document.getElementById('schedPreview');if(!s||!el)return;
  var v=s.value,label='',sec=0;
  if(v==='custom'){
    var y=parseInt(document.getElementById('schedY').value||'0',10)||0;
    var mo=parseInt(document.getElementById('schedMo').value||'0',10)||0;
    var d=parseInt(document.getElementById('schedD').value||'0',10)||0;
    var h=parseInt(document.getElementById('schedH').value||'0',10)||0;
    var m=parseInt(document.getElementById('schedM').value||'',10);
    if(isNaN(m)||m<1||m>59){el.textContent='';return}
    sec=y*31536000+mo*2592000+d*86400+h*3600+m*60;
    label=y+'年'+mo+'月'+d+'日'+h+'时'+m+'分';
  }else{
    sec={'1d':86400,'3d':259200,'7d':604800,'30d':2592000}[v]||0;
    label={'1d':'一天','3d':'三天','7d':'一星期','30d':'一个月'}[v]||v;
  }
  el.innerHTML='<b style="color:#f0b429">待应用：每隔 '+label+'（'+sec+' 秒）</b>';
}
function schedHi(text){
  return String(text||'').replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/(每隔 [^（]+（\d+ 秒）)/,'<b style="color:#f0b429;font-weight:700">$1</b>')
    .replace(/\n/g,'<br>');
}
function sysSchedRefresh(){
  sysTool('schedule','show','',function(d){
    var out=d.output||'无输出';
    var el=document.getElementById('sysSchedOut');if(el)el.innerHTML=schedHi(out);
    var cb=document.getElementById('schedEnabled');
    if(cb)cb.checked=/自动备份开关:\s*已启用/.test(out);
  });
}
function sysSchedToggle(cb){
  sysTool('schedule',cb.checked?'enable':'disable','',function(d){
    mtNotice(d.output||'设置完成', d.success?'success':'error');
    sysSchedRefresh();
  });
}
function sysSchedApply(){
  var preset=document.getElementById('schedPreset').value;
  var seconds=0,label=preset;
  if(preset==='custom'){
    var y=parseInt(document.getElementById('schedY').value||'0',10)||0;
    var mo=parseInt(document.getElementById('schedMo').value||'0',10)||0;
    var dd=parseInt(document.getElementById('schedD').value||'0',10)||0;
    var h=parseInt(document.getElementById('schedH').value||'0',10)||0;
    var m=parseInt(document.getElementById('schedM').value||'',10);
    if(isNaN(m)||m<1||m>59){mtNotice('分必须填写 1-59','error');return}
    if(y<0||y>5||mo<0||mo>11||dd<0||dd>31||h<0||h>23){mtNotice('年0-5、月0-11、日0-31、时0-23','error');return}
    seconds=y*31536000+mo*2592000+dd*86400+h*3600+m*60;
    label=y+'年'+mo+'月'+dd+'日'+h+'时'+m+'分';
  }else{
    seconds={ '1d':86400,'3d':259200,'7d':604800,'30d':2592000 }[preset];
  }
  var nd=document.getElementById('schedNextDay0').checked?'1':'0';
  mtConfirm('修改自动备份周期','确认设为「'+label+'」'+(nd==='1'?'，从次日0时开始':'，从上一次备份时刻算起')+'？',function(){
    sysTool('schedule','set',seconds+' '+nd,function(d){
      mtNotice(d.output||'设置完成', d.success?'success':'error');
      var pv=document.getElementById('schedPreview');if(pv)pv.innerHTML='';
      sysSchedRefresh();
    });
  });
}

var BK_HELP={
  scp:'① 在备份服务器把本机 /root/.ssh/id_ed25519.pub 内容追加到 ~/.ssh/authorized_keys\n② 上方填 root@服务器IP:/备份目录\n③ 点「测试连接」验证免密登录',
  rclone:'本机已安装 rclone。\n① SSH 执行 rclone config → n → 选择 WebDAV / S3 / SFTP / OneDrive 等 → 命名为 remote\n② 上方填 remote:备份目录\n③ 适合自建网盘、MinIO/OSS 等',
  webdav:'① 填写 WebDAV 完整地址（含目录）、账号、密码\n② 点「测试连接」验证可访问\n③ 适用于任何支持 WebDAV 标准的网盘服务',
  aliyunpan:'① 点击下方状态行完成安装并「网页授权」\n② 授权后下拉框会自动列出网盘根目录目录，直接选择即可\n③ 需要进入更深层级时再点「浏览远程目录」',
  bypy:'① 点击下方状态行完成安装并「网页授权」\n② 授权后下拉框会自动列出网盘根目录目录，直接选择即可\n③ 需要进入更深层级时再点「浏览远程目录」'
};
var BK_INSTALL_LABEL={aliyunpan:'阿里云盘 CLI',bypy:'百度网盘 CLI(bypy)'};
function bkSetValue(id,value){
  var el=document.getElementById(id);if(!el)return;
  value=value||'';
  if(el.tagName==='SELECT'){
    var found=false;
    Array.prototype.forEach.call(el.options,function(op){if(op.value===value)found=true});
    if(!found&&value){var op=document.createElement('option');op.value=value;op.textContent=value;el.appendChild(op)}
  }
  el.value=value;
}
function bkUpdateRemoteDirBtn(t){
  var btn=document.getElementById('bkRemoteDirBtn');if(!btn)return;
  if(t==='aliyunpan'||t==='bypy'){
    fetch('/api/cloud_auth?action=status&provider='+t+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
      var ok=!!(d&&d.authorized);
      btn.style.display=ok?'':'none';btn.disabled=!ok;
      btn.title=ok?'':('请先完成 '+BK_INSTALL_LABEL[t]+' 网页授权');
      if(ok)bkAutoFillDirs(t);
    }).catch(function(){btn.style.display='none';btn.disabled=true});
  }else{
    btn.style.display='';btn.disabled=false;btn.title='';
    bkAutoFillDirs(t);
  }
}
function bkCloudStatus(cb){
  sysTool('installer','status','',function(d){
    var out=(d&&d.output)||'';
    cb({ok:!!d&&d.success!==false,aliyun:out.indexOf('阿里云盘 CLI：已安装')>=0,
        baidu:out.indexOf('百度网盘 CLI(bypy)：已安装')>=0,output:out});
  });
}
function bkCloudLink(t){
  return '未安装 · <span style="color:var(--primary);text-decoration:underline">安装'+BK_INSTALL_LABEL[t]+'</span>';
}
function bkRenderCloudStatus(){
  bkCloudStatus(function(s){
    var ea=document.getElementById('bkCloudLine_aliyunpan');
    var eb=document.getElementById('bkCloudLine_bypy');
    if(ea)ea.innerHTML=s.aliyun?'<span style="color:var(--success)">✓ 已安装</span>':bkCloudLink('aliyunpan');
    if(eb)eb.innerHTML=s.baidu?'<span style="color:var(--success)">✓ 已安装</span>':bkCloudLink('bypy');
    var sel=document.getElementById('bkTransport');if(sel)bkUpdateRemoteDirBtn(sel.value);
  });
}
function bkCloudModal(t){
  var name=BK_INSTALL_LABEL[t]||t;
  var overlay=document.createElement('div');
  overlay.className='modal-overlay show';overlay.style.zIndex='300';
  var box=document.createElement('div');
  box.className='modal-box';box.style.cssText='max-width:620px;width:92%;max-height:86vh;overflow:auto';
  box.onclick=function(e){e.stopPropagation()};
  function close(){if(overlay.parentNode)overlay.parentNode.removeChild(overlay)}
  overlay.onclick=function(e){if(e.target===overlay)close()};
  var head=document.createElement('div');
  head.style.cssText='display:flex;justify-content:space-between;align-items:center;margin-bottom:12px';
  var h=document.createElement('h4');h.style.margin='0';h.textContent=name+' 安装与授权';
  var x=document.createElement('button');x.className='btn btn-sm btn-default';x.textContent='✕';x.onclick=close;
  head.appendChild(h);head.appendChild(x);
  var body=document.createElement('div');
  body.style.cssText='font-size:.82rem;line-height:1.9;white-space:pre-wrap;word-break:break-word;background:var(--bg-secondary);padding:12px;border-radius:8px;max-height:50vh;overflow:auto';
  body.textContent='正在检查安装状态...';
  var foot=document.createElement('div');
  foot.style.cssText='display:flex;justify-content:flex-end;gap:8px;margin-top:14px';
  var cancel=document.createElement('button');cancel.className='btn btn-default btn-sm';cancel.textContent='关闭';cancel.onclick=close;
  foot.appendChild(cancel);
  box.appendChild(head);box.appendChild(body);box.appendChild(foot);
  overlay.appendChild(box);document.body.appendChild(overlay);
  function addAuthBtn(){
    var b=document.createElement('button');b.className='btn btn-primary btn-sm';b.textContent='网页授权';
    b.onclick=function(){bkCloudAuthFlow(t,body,foot,close)};
    foot.insertBefore(b,cancel);
  }
  bkCloudStatus(function(s){
    var installed=t==='aliyunpan'?s.aliyun:s.baidu;
    if(installed){
      body.textContent='✓ '+name+' 已安装\n\n'+s.output+'\n\n点「网页授权」可在本页完成扫码/授权；不需要时可点「卸载 CLI」。';
      addAuthBtn();
      var un=document.createElement('button');un.className='btn btn-danger btn-sm';un.textContent='卸载 CLI';
      un.onclick=function(){
        mtConfirm('卸载 '+name,'确认卸载 '+name+' 并删除其授权配置？卸载后该网盘将不可用于备份。',function(){
          body.textContent='正在卸载 '+name+' ...';
          sysTool('installer','uninstall_'+t,'',function(d){
            body.textContent=(d&&d.output)||'卸载完成';
            mtNotice(d&&d.success?'已卸载':'卸载失败',d&&d.success?'success':'error');
            bkRenderCloudStatus();
            setTimeout(close,1500);
          });
        });
      };
      foot.insertBefore(un,cancel);
      return;
    }
    body.textContent='未安装 '+name+'。\n\n'+s.output+'\n\n点「立即安装」自动下载安装（约 1-3 分钟）。';
    var install=document.createElement('button');
    install.className='btn btn-default btn-sm';install.textContent='立即安装';
    install.onclick=function(){
      install.disabled=true;install.textContent='安装中...';
      body.textContent='正在安装 '+name+'，请稍候（最长 3 分钟）...';
      sysTool('installer',t,'',function(d){
        install.style.display='none';
        body.textContent=(d&&d.output)||'无输出';
        if(d&&d.success){body.textContent+='\n\n安装完成，可点「网页授权」继续。';addAuthBtn()}
        bkRenderCloudStatus();
      });
    };
    foot.insertBefore(install,cancel);
  });
}
function bkCloudAuthFlow(t, body, foot, close){
  var timer=null, parentClose=close;
  close=function(){if(timer){clearInterval(timer);timer=null;}parentClose()};
  body.textContent='正在启动网页授权...';
  foot.innerHTML='';
  fetch('/api/cloud_auth?action=start&provider='+t+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(!d.success||!d.sid){body.textContent='❌ '+(d.output||'启动失败');return}
    var sid=d.sid, isBypy=t==='bypy';
    var m=(d.output||'').match(/https?:\/\/[^\s<>"']+/);
    var url=m?m[0]:'';
    var html='<div style="line-height:1.9">';
    html+='<b>网页授权步骤</b><br>';
    html+=url?('① <a href="'+diagEsc(url)+'" target="_blank" rel="noopener" style="color:var(--primary);word-break:break-all">点击打开授权页面</a><br>'):'① 授权链接见下方日志<br>';
    if(isBypy)html+='② 在百度页面完成授权，复制显示的<b>授权码</b><br>③ 粘贴到下方输入框并提交<br>';
    else html+='② 在浏览器完成授权，并用手机阿里云盘 App <b>扫码</b><br>③ 点下方「我已授权，继续」完成登录<br>';
    html+='</div>';
    html+='<div id="bkAuthLog" style="margin-top:10px;background:var(--bg-secondary);padding:10px;border-radius:6px;font-size:.72rem;white-space:pre-wrap;word-break:break-all;max-height:180px;overflow:auto"></div>';
    if(isBypy)html+='<input id="bkAuthCode" type="text" placeholder="粘贴百度授权码" style="width:100%;margin-top:10px;font-size:.8rem;padding:8px">';
    body.innerHTML=html;
    foot.innerHTML='';
    function submitCode(code,el){
      fetch('/api/cloud_auth/submit?t='+Date.now(),{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'sid='+encodeURIComponent(sid)+'&code='+encodeURIComponent(code||'')}).then(function(r){return r.json()}).then(function(r){
        mtNotice(r.output||'已提交',r.success?'success':'error');
        if(r.success&&el)el.value='';
      }).catch(function(e){mtNotice('提交失败: '+e.message,'error')});
    }
    if(isBypy){
      var sub=document.createElement('button');sub.className='btn btn-primary btn-sm';sub.textContent='提交授权码';
      sub.onclick=function(){
        var el=document.getElementById('bkAuthCode');
        var code=el?el.value.trim():'';
        if(!code){mtNotice('请先粘贴授权码','error');return}
        submitCode(code,el);
      };
      foot.appendChild(sub);
    } else {
      var cont=document.createElement('button');cont.className='btn btn-primary btn-sm';cont.textContent='我已授权，继续';
      cont.onclick=function(){submitCode('')};
      foot.appendChild(cont);
    }
    var cf=document.createElement('button');cf.className='btn btn-default btn-sm';cf.textContent='取消';
    cf.onclick=function(){fetch('/api/cloud_auth?action=cancel&sid='+encodeURIComponent(sid)+'&t='+Date.now());close()};
    foot.appendChild(cf);
    var timer=setInterval(function(){
      fetch('/api/cloud_auth?action=poll&sid='+encodeURIComponent(sid)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(p){
        if(!p.success){clearInterval(timer);return}
        var log=document.getElementById('bkAuthLog');
        if(log)log.textContent=p.output||'';
        if(p.done){
          clearInterval(timer);
          bkUpdateRemoteDirBtn(t);
          bkRenderCloudStatus();
          if(p.authorized){
            if(log)log.textContent+='\n\n✅ 授权成功！窗口将在 2 秒后自动关闭。';
            setTimeout(close,2000);
          } else if(log) {
            log.textContent+='\n\n授权流程已结束，但未检测到有效登录，请确认后重试。';
          }
        }
      }).catch(function(){});
    },2000);
  }).catch(function(e){body.textContent='启动授权失败: '+e.message});
}
var BK_PATH_FIELD={scp:'bkScp',rclone:'bkRclone',webdav:'bkWdavUrl',aliyunpan:'bkAliyun',bypy:'bkBaidu'};
function bkJSEnc(s){return encodeURIComponent(s==null?'':s).replace(/'/g,'%27')}
function bkPathFromInput(t,val){
  if(t==='scp'||t==='rclone'){var i=(val||'').indexOf(':');return i>=0?val.slice(i+1):(val||'')}
  if(t==='webdav'){
    try{
      var u=new URL(val),base=u.pathname.replace(/\/$/,'')||'/',p=u.pathname.replace(/\/$/,'')||'/';
      if(base&&(p===base||p.indexOf(base+'/')===0))p=p.slice(base.length)||'/';
      return p;
    }catch(e){return ''}
  }
  return val||'';
}
function bkPathToInput(t,val,path){
  if(t==='scp'||t==='rclone'){
    var i=(val||'').indexOf(':'),prefix=i>=0?val.slice(0,i+1):'';
    return prefix+(t==='rclone'?String(path).replace(/^\/+/,''):path);
  }
  if(t==='webdav'){
    if(/^https?:\/\//.test(path))return path;
    try{
      var u=new URL(val),base=u.pathname.replace(/\/$/,'')||'/',rel=String(path).replace(/^\/+/,'');
      u.pathname=(base==='/'?'/':base+'/')+rel;
      return u.toString();
    }catch(e){return val}
  }
  return path;
}
function bkDirQuery(t){
  function val(id){var el=document.getElementById(id);return el?el.value.trim():''}
  var q='&transport='+encodeURIComponent(t||'scp');
  if(t==='scp')q+='&remote='+encodeURIComponent(val('bkScp'));
  else if(t==='rclone')q+='&rclone='+encodeURIComponent(val('bkRclone'));
  else if(t==='webdav'){
    q+='&webdav_url='+encodeURIComponent(val('bkWdavUrl'));
    q+='&webdav_user='+encodeURIComponent(val('bkWdavUser'));
  } else if(t==='aliyunpan')q+='&aliyun='+encodeURIComponent(val('bkAliyun'));
  else if(t==='bypy')q+='&baidu='+encodeURIComponent(val('bkBaidu'));
  return q;
}
function bkFillDirSelect(t,dirs,current,basePath){
  var id=BK_PATH_FIELD[t],sel=document.getElementById(id);if(!sel||sel.tagName!=='SELECT')return;
  var old=sel.value||current||'',seen={},opts=[];
  if(old){opts.push([old,old]);seen[old]=1}
  var base=String(basePath||'').replace(/\/$/,'');
  (dirs||[]).forEach(function(d){
    var rel=(base&&base!=='/'?base+'/':'')+d;
    var full=bkPathToInput(t,current||old,rel);
    if(!seen[full]){opts.push([full,rel]);seen[full]=1}
  });
  sel.innerHTML=opts.map(function(o){return '<option value="'+diagEsc(o[0])+'">'+diagEsc(o[1])+'</option>'}).join('');
  if(old)sel.value=old;
}
function bkAutoFillDirs(t){
  var sel=document.getElementById(BK_PATH_FIELD[t]);if(!sel||sel.tagName!=='SELECT')return;
  var current=sel.value||'';
  // 网盘从根目录列起：若沿用已保存的路径当 path，一旦该目录为空，
  // 下拉框就只剩一个旧值，看起来「不完整且不能选择」。
  var listPath=(t==='aliyunpan'||t==='bypy')?'/':bkPathFromInput(t,current);
  fetch('/api/remote_dir?action=list&path='+encodeURIComponent(listPath)+bkDirQuery(t)+'&t='+Date.now())
    .then(function(r){return r.json()}).then(function(d){if(d.success)bkFillDirSelect(t,d.dirs,current,d.path||'/')})
    .catch(function(){});
}
function remoteDirBrowse(){
  var sel=document.getElementById('bkTransport');
  var t=sel?sel.value:'scp';
  var input=document.getElementById(BK_PATH_FIELD[t]);
  var current=input?input.value.trim():'';
  var startPath=(t==='aliyunpan'||t==='bypy')?'/':bkPathFromInput(t,current);
  var state={path:startPath,dirs:[],query:bkDirQuery(t)};
  var overlay=document.createElement('div');overlay.className='modal-overlay show';overlay.style.zIndex='300';
  var box=document.createElement('div');box.className='modal-box';box.style.cssText='max-width:620px;width:92%;max-height:86vh;overflow:auto';
  box.onclick=function(e){e.stopPropagation()};
  function close(){if(overlay.parentNode)overlay.parentNode.removeChild(overlay)}
  overlay.onclick=function(e){if(e.target===overlay)close()};
  var head=document.createElement('div');head.style.cssText='display:flex;justify-content:space-between;align-items:center;margin-bottom:12px';
  var h=document.createElement('h4');h.style.margin='0';h.textContent='远程目录浏览';
  var x=document.createElement('button');x.className='btn btn-sm btn-default';x.textContent='✕';x.onclick=close;
  head.appendChild(h);head.appendChild(x);
  var body=document.createElement('div');
  body.style.cssText='font-size:.8rem;line-height:1.8;background:var(--bg-secondary);padding:12px;border-radius:8px;max-height:52vh;overflow:auto';
  body.textContent='正在获取远程目录...';
  var foot=document.createElement('div');foot.style.cssText='display:flex;justify-content:flex-end;gap:8px;margin-top:14px';
  var cancel=document.createElement('button');cancel.className='btn btn-default btn-sm';cancel.textContent='取消';cancel.onclick=close;
  var pick=document.createElement('button');pick.className='btn btn-primary btn-sm';pick.textContent='选择当前目录';
  pick.onclick=function(){
    if(input)input.value=bkPathToInput(t,current,state.path);
    mtNotice('已填入：'+state.path,'success');close();
  };
  foot.appendChild(cancel);foot.appendChild(pick);
  box.appendChild(head);box.appendChild(body);box.appendChild(foot);
  overlay.appendChild(box);document.body.appendChild(overlay);
  function render(){
    var list=state.dirs.map(function(d){
      return '<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 8px;border-bottom:1px solid var(--border)">'+
        '<span>📁 '+diagEsc(d)+'</span>'+
        '<button class="btn btn-default btn-sm" onclick="remoteDirEnter(\''+bkJSEnc(d)+'\')">进入</button></div>';
    }).join('');
    body.innerHTML='<div style="margin-bottom:8px"><b>当前目录：</b><code>'+diagEsc(state.path||'/')+'</code></div>'+
      '<div style="display:flex;gap:8px;margin-bottom:8px">'+
      '<button class="btn btn-default btn-sm" onclick="remoteDirNav(\'up\')">↑ 返回上级</button>'+
      '<button class="btn btn-default btn-sm" onclick="remoteDirNav(\'refresh\')">刷新</button></div>'+
      '<div style="max-height:180px;overflow:auto;border:1px solid var(--border);border-radius:6px">'+(list||'<div style="padding:8px;color:var(--text-muted)">（空目录）</div>')+'</div>'+
      '<div style="display:flex;gap:8px;margin-top:10px;align-items:center">'+
      '<input id="bkNewDirName" type="text" placeholder="新建目录名（字母数字_-）" style="flex:1;font-size:.8rem;padding:6px 8px">'+
      '<button class="btn btn-primary btn-sm" onclick="remoteDirCreate()">新建并进入</button></div>';
  }
  window._bkDirState=state;window._bkDirRender=render;
  function load(path){
    body.textContent='正在获取远程目录...';
    fetch('/api/remote_dir?action=list&path='+encodeURIComponent(path||'')+bkDirQuery(t)+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
      if(d.need_login){window.location.href='/login';return}
      if(!d.success){body.textContent='获取失败：'+(d.output||'未知错误');return}
      state.path=d.path||'';state.dirs=d.dirs||[];render();
      bkFillDirSelect(t,state.dirs,current,state.path);
    }).catch(function(e){body.textContent='请求失败：'+e.message});
  }
  window._bkDirLoad=load;load(state.path);
}
function remoteDirNav(action){
  var s=window._bkDirState;if(!s)return;
  if(action==='refresh'){window._bkDirLoad(s.path);return}
  var p=String(s.path).replace(/\/$/,''),i=p.lastIndexOf('/');
  window._bkDirLoad(i>0?p.slice(0,i):'');
}
function remoteDirEnter(enc){
  var s=window._bkDirState;if(!s)return;
  window._bkDirLoad(String(s.path).replace(/\/$/,'')+'/'+decodeURIComponent(enc));
}
function remoteDirCreate(){
  var s=window._bkDirState;if(!s)return;
  var el=document.getElementById('bkNewDirName');var name=el?el.value.trim():'';
  if(!name){mtNotice('请填写目录名','error');return}
  fetch('/api/remote_dir?action=create&path='+encodeURIComponent(s.path||'')+'&name='+encodeURIComponent(name)+(s.query||'')+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    mtNotice(d.output||'完成',d.success?'success':'error');
    if(d.success&&el)el.value='';
    window._bkDirLoad(d.path||s.path);
  }).catch(function(e){mtNotice('新建失败: '+e.message,'error')});
}
function bkSelect(t){
  var sel=document.getElementById('bkTransport');if(sel)sel.value=t;
  document.querySelectorAll('.bkProvider,.ndCard').forEach(function(b){
    var isActive=b.getAttribute('data-t')===t;
    b.classList.toggle('active',isActive);
    b.classList.toggle('btn-primary',isActive&&b.classList.contains('bkProvider'));
    b.classList.toggle('btn-default',!isActive&&b.classList.contains('bkProvider'));
    if(b.classList.contains('ndCard'))b.style.borderColor=isActive?'var(--primary)':'var(--border)';
  });
  document.querySelectorAll('.bkFields').forEach(function(d){d.style.display='none'});
  var box=document.getElementById('bkFields_'+t);if(box)box.style.display='grid';
  var help=document.getElementById('bkHelp');if(help)help.textContent=BK_HELP[t]||'';
  if(t==='aliyunpan'||t==='bypy')bkRenderCloudStatus();else bkUpdateRemoteDirBtn(t);
}
function loadBackupConfig(){
  fetch('/api/backup_config?t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(d.need_login){window.location.href='/login';return}
    var c=d.config||{};
    var map={bkTransport:c.BACKUP_TRANSPORT||'scp',bkScp:c.BACKUP_REMOTE,bkRclone:c.BACKUP_RCLONE_REMOTE,
      bkWdavUrl:c.BACKUP_WEBDAV_URL,bkWdavUser:c.BACKUP_WEBDAV_USER,bkWdavPass:c.BACKUP_WEBDAV_PASS,
      bkAliyun:c.BACKUP_ALIYUNPAN_PATH,bkBaidu:c.BACKUP_BAIDU_PATH};
    Object.keys(map).forEach(function(id){bkSetValue(id,map[id]||'')});
    bkSelect(c.BACKUP_TRANSPORT||'scp');
    bkRenderCloudStatus();
  }).catch(function(e){mtNotice('读取备份配置失败: '+(e&&e.message?e.message:e),'error')});
}
/* 网盘卡片字段映射：传输方式 -> [[后端键, 前端元素 id], ...] */
var BK_CARD_FIELDS={
  scp:[['BACKUP_REMOTE','bkScp']],
  rclone:[['BACKUP_RCLONE_REMOTE','bkRclone']],
  webdav:[['BACKUP_WEBDAV_URL','bkWdavUrl'],['BACKUP_WEBDAV_USER','bkWdavUser'],['BACKUP_WEBDAV_PASS','bkWdavPass']],
  aliyunpan:[['BACKUP_ALIYUNPAN_PATH','bkAliyun']],
  bypy:[['BACKUP_BAIDU_PATH','bkBaidu']]
};
/* 每个网盘的必填项（保存前校验 + 「已配置」判定） */
var BK_CARD_REQUIRED={scp:'BACKUP_REMOTE',rclone:'BACKUP_RCLONE_REMOTE',webdav:'BACKUP_WEBDAV_URL',
  aliyunpan:'BACKUP_ALIYUNPAN_PATH',bypy:'BACKUP_BAIDU_PATH'};
var BK_CARD_LABEL={scp:'SSH / SCP',rclone:'rclone',webdav:'WebDAV',aliyunpan:'阿里云盘',bypy:'百度网盘'};

/* 单张网盘卡片独立保存：只提交该网盘的路径/账号与启用开关（不再有全局保存） */
function bkSaveCard(t){
  var payload={BACKUP_TRANSPORT:t};
  (BK_CARD_FIELDS[t]||[]).forEach(function(kv){
    var el=document.getElementById(kv[1]);
    payload[kv[0]]=el?el.value.trim():'';
  });
  var sw=document.querySelector('.ndEnable[data-t="'+t+'"]');
  if(sw)payload['enable_'+t]=sw.checked?'1':'';
  var req=BK_CARD_REQUIRED[t];
  if(req&&!payload[req]){
    mtNotice('请先填写「'+(BK_CARD_LABEL[t]||t)+'」的路径/地址再保存','error');
    return Promise.resolve({success:false,msg:'缺少必填项'});
  }
  return fetch('/api/backup_config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
    .then(function(r){return r.json()}).then(function(d){
      mtNotice(d.msg||'保存完成', d.success?'success':'error');
      if(d.success){
        var st=document.getElementById('ndStatus_'+t);
        if(st)st.innerHTML='✓ 已配置';
        if(typeof updateNetdiskHint==='function')updateNetdiskHint();
      }
      return d;
    }).catch(function(e){
      var msg='保存失败: '+(e&&e.message?e.message:e);
      mtNotice(msg,'error');
      return {success:false,msg:msg};
    });
}

/* 网盘启用开关（拨动开关）：切换后立即落盘，仅提交该网盘的启用状态 */
function ndEnableToggle(cb){
  var t=cb.dataset.t;
  var payload={};payload['enable_'+t]=cb.checked?'1':'';
  fetch('/api/backup_config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
    .then(function(r){return r.json()}).then(function(d){
      if(!d||!d.success){cb.checked=!cb.checked;mtNotice((d&&d.msg)||'启用状态保存失败','error');return}
      mtNotice((cb.checked?'已启用 ':'已停用 ')+(BK_CARD_LABEL[t]||t),'success');
      if(typeof updateNetdiskHint==='function')updateNetdiskHint();
    })
    .catch(function(){cb.checked=!cb.checked;mtNotice('网络错误，启用状态未保存','error')});
}
function backupConfigTest(){
  var sel=document.getElementById('bkTransport'),t=sel?sel.value:'scp';
  return fetch('/api/backup_config?action=test&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    mtModal('备份连通性测试', d.output||'无输出', null, {okText:'关闭'});
    if(d.success)bkAutoFillDirs(t);
    return d;
  }).catch(function(e){
    var msg='测试失败: '+(e&&e.message?e.message:e);
    mtNotice(msg,'error');
    return {success:false,msg:msg};
  });
}

// 页面切入「诊断工具」时渲染卡片网格
function loadTools(){
  renderDiagGrid();
  mtCleanupStats();
  sysDnsRefresh();
  sysCleanScan();
  sysDiskScan();
}

function diagEsc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
function diagCard(title, value, sub, level){
  level=level||'ok';
  var color=level==='danger'?'#f5222d':(level==='warn'?'#fa8c16':'#52c41a');
  return '<div style="border:1px solid var(--border);border-left:3px solid '+color+';border-radius:8px;padding:10px 12px;background:var(--bg-secondary)">'+
    '<div style="font-size:.74rem;color:var(--text-muted);margin-bottom:4px">'+diagEsc(title)+'</div>'+
    '<div style="font-size:.95rem;font-weight:600;color:'+color+'">'+diagEsc(value)+'</div>'+
    (sub?'<div style="font-size:.72rem;color:var(--text-muted);margin-top:5px;line-height:1.5">'+diagEsc(sub)+'</div>':'')+'</div>';
}
function renderDiagCards(cmd, text){
  var lines=(text||'').split('\n').map(function(x){return x.trim()}).filter(function(x){return x});
  var cards=[], i, p;
  if(!lines.length) return '<p style="color:var(--text-muted)">无数据</p>';
  if(cmd==='disk_check'){
    for(i=0;i<lines.length;i++){
      p=lines[i].split(/\s+/);
      if(p.length>=6 && p[0].charAt(0)==='/'){
        var pct=parseInt(p[4],10)||0;
        cards.push(diagCard(p[5]+' 磁盘', p[4]+' 已用', '总 '+p[1]+' / 可用 '+p[3], pct>=90?'danger':(pct>=75?'warn':'ok')));
      }
    }
  } else if(cmd==='memory_check'){
    for(i=0;i<lines.length;i++){
      if(/^Mem:|^Swap:/.test(lines[i])){
        p=lines[i].split(/\s+/);
        cards.push(diagCard(p[0]==='Mem:'?'物理内存':'交换分区', '已用 '+p[2], '总计 '+p[1]+' / 可用 '+(p[6]||p[3]),'ok'));
      }
    }
  } else if(cmd==='network_check'){
    for(i=0;i<lines.length;i++){
      var m=lines[i].match(/inet\s+([0-9.]+)/);
      if(m) cards.push(diagCard('本机 IP', m[1], '内网地址','ok'));
      if(lines[i].indexOf('可达')>=0) cards.push(diagCard('外网连通', lines[i],'','ok'));
      if(lines[i].indexOf('不可达')>=0) cards.push(diagCard('外网连通', lines[i],'','danger'));
    }
  } else if(cmd==='port_check'){
    for(i=0;i<lines.length && cards.length<30;i++){
      p=lines[i].split(/\s+/);
      if((p[0]==='tcp'||p[0]==='tcp6'||p[0]==='udp') && p.length>=5){
        cards.push(diagCard(p[0].toUpperCase()+' 监听', p[3], '状态 '+(p[5]||'-')+' · '+(p[6]||''),'ok'));
      }
    }
  } else if(cmd==='process_check'){
    for(i=0;i<lines.length && cards.length<20;i++){
      p=lines[i].split(/\s+/);
      if(p.length>=4 && /^\d+$/.test(p[1])){
        cards.push(diagCard(p[0]+' · PID '+p[1], 'CPU '+p[2]+'% / MEM '+p[3]+'%', p.slice(10).join(' ').slice(0,60),'ok'));
      }
    }
  } else if(cmd==='systemctl_status' || cmd.indexOf('svc_')===0){
    for(i=0;i<lines.length;i++){
      if(lines[i].indexOf('Active:')===0){
        var active=lines[i].indexOf('active (running)')>=0||lines[i].indexOf('active (exited)')>=0;
        var failed=lines[i].indexOf('failed')>=0;
        cards.push(diagCard('服务状态', lines[i].replace(/^Active:\s*/,''), lines[i-1]||'', failed?'danger':(active?'ok':'warn')));
      }
    }
  } else if(cmd.indexOf('log_')===0){
    for(i=0;i<lines.length && cards.length<25;i++){
      cards.push(diagCard('日志 '+(i+1), lines[i].slice(0,120),'','ok'));
    }
  }
  if(!cards.length){
    for(i=0;i<lines.length && cards.length<30;i++){
      if(/^===|^Active Internet/.test(lines[i])) continue;
      var kv=lines[i].match(/^([^:=]{2,40})[:=]\s*(.+)$/);
      if(kv) cards.push(diagCard(kv[1].trim(), kv[2].trim().slice(0,90),'','ok'));
      else cards.push(diagCard('信息 '+(i+1), lines[i].slice(0,120),'','ok'));
    }
  }
  return '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px">'+cards.join('')+'</div>';
}
function quickCmd(cmd){
  lastCmd=cmd;
  openCmdModal(cmd);
  var c=document.getElementById('cmdOutputContent');
  c.innerHTML='<p style="color:var(--text-muted)">诊断中...</p>';
  fetch('/api/action?action='+cmd+'&cmd='+cmd+'&raw=1&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(d.need_login){window.location.href='/login';return}
    var out=(d.output||d.msg||'完成').replace(/\x1b\[[0-9;]*m/g,'');
    c.innerHTML=renderDiagCards(cmd,out);
  }).catch(function(e){c.textContent='失败: '+e});
}
