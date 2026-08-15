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
  var btn=event.target;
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
  {cmd:'firewall',    icon:'&#x1F512;', title:'防火墙放行', desc:'检查并放行所需端口'},
  {cmd:'log_vnc',     icon:'&#x1F5A5;', title:'VNC 日志',    desc:'查看虚拟桌面运行日志'},
  {cmd:'log_wechat',  icon:'&#x1F4AC;', title:'微信日志',    desc:'查看微信客户端日志'},
  {cmd:'log_heartbeat',icon:'&#x1F499;', title:'心跳日志',    desc:'查看守护心跳日志'},
  {cmd:'log_novnc',   icon:'&#x1F4BB;', title:'noVNC 日志',  desc:'查看网页 VNC 日志'},
  {cmd:'systemctl_status',icon:'&#x2699;', title:'服务状态',  desc:'查看各服务运行状态'},
  {cmd:'port_check',  icon:'&#x1F310;', title:'端口检查',    desc:'检测监听端口占用'},
  {cmd:'process_check',icon:'&#x1F4CB;', title:'进程检查',    desc:'查看关键进程存活'},
  {cmd:'disk_check',  icon:'&#x1F4BE;', title:'磁盘检查',    desc:'查看磁盘空间使用'},
  {cmd:'memory_check',icon:'&#x1F4CA;', title:'内存检查',    desc:'查看内存占用情况'},
  {cmd:'network_check',icon:'&#x1F4E1;', title:'网络检查',   desc:'检测内外网连通性'},
  {cmd:'rdp_check',   icon:'&#x1F5A5;', title:'RDP 诊断',    desc:'检查 RDP 3389 端口与 xrdp 状态'},

  {cmd:'openclaw_check',icon:'&#x1F980;', title:'小龙虾诊断', desc:'检查 OpenClaw 网关与微信绑定'},
  {cmd:'memotrace_check',icon:'&#x1F4C4;', title:'留痕诊断',  desc:'检查 MemoTrace 留痕服务与 DB'},
  {cmd:'restart_all', icon:'&#x1F504;', title:'重启所有服务', desc:'一键重启全部服务', danger:true}
];

function renderDiagGrid(){
  var grid=document.getElementById('diagGrid');
  if(!grid) return;
  var html='';
  diagItems.forEach(function(it){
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

// 页面切入「诊断工具」时渲染卡片网格
function loadTools(){
  renderDiagGrid();
}

function quickCmd(cmd){
  lastCmd=cmd;
  openCmdModal(cmd);
  var c=document.getElementById('cmdOutputContent');
  fetch('/api/action?action='+cmd+'&cmd='+cmd+'&t='+Date.now()).then(function(r){return r.json()}).then(function(d){
    if(d.need_login){window.location.href='/login';return}
    var out=(d.output||d.msg||'完成').replace(/\x1b\[[0-9;]*m/g,'');
    if(out.charAt(0)==='<') c.innerHTML=out; else c.textContent=out;
  }).catch(function(e){document.getElementById('cmdOutputContent').textContent='失败: '+e});
}
