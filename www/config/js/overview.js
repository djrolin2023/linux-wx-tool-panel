/* ============================================================
   系统概况模块
   ============================================================ */

function loadOverview(){
  // 状态读取统一从面板快照 overview 表获取（含 env / status / network 三个子块）
  getJSON('/api/dashboard_snapshot?module=overview', function(snap){
    if(!snap||snap.error)return;
    var d = snap.network || {};
    var html='';
    function row(label,val){
      return '<div class="info-label" style="font-weight:500">'+label+'</div><div style="word-break:break-all;font-family:monospace;font-size:.75rem">'+val+'</div>';
    }
    html+=row('局域网',d.lan||'未检测到');
    html+=row('公网IP',d.public||'未检测到');
    html+=row('IPv6',d.ipv6||'未检测到');
    var mainDomains=[];if(d.main_domain)mainDomains=d.main_domain.split(',').map(function(x){return x.trim()}).filter(Boolean);
    if(mainDomains.length>0){
      html+='<div class="info-label" style="font-weight:500">主域名</div><div>';
      mainDomains.forEach(function(dm,i){html+=(i>0?'<br>':'')+'<code style="background:var(--primary-bg);padding:1px 6px;border-radius:3px;font-size:.7rem">'+dm+'</code>';});
      html+='</div>';
    }
    document.getElementById('overviewNetwork').innerHTML='<div style="display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:.78rem">'+html+'</div>'||'<span style="color:var(--text-muted)">无数据</span>';

    var epHtml='';
    if(d.ports&&d.ports.length){
      d.ports.forEach(function(p){
        var proto='http';if(d.ssl)proto='https';
        epHtml+='<div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;flex-wrap:wrap">'+
          '<span style="font-weight:500;min-width:100px">'+p.name+'</span>'+
          '<code style="background:var(--placeholder-bg);padding:2px 6px;border-radius:3px;font-size:.7rem">:'+p.port+'</code>';
        if(p.name!=='VNC WebSocket')epHtml+=' <span style="font-size:.68rem;color:var(--text-muted)">'+proto+'://'+(d.lan||'--')+':'+p.port+'</span>';
        epHtml+='</div>';
      });
    }
    document.getElementById('overviewEndpoints').innerHTML=epHtml||'<span style="color:var(--text-muted)">无端点</span>';

    // 通知配置（来自 env 子块）
    var env=snap.env||{};
    function getVal(k){return (env[k]!=null)?String(env[k]):'--';}
    var enabled=getVal('NOTIFY_ENABLED')==='true';
    var token=getVal('NOTIFY_TOKEN')||'未配置';
    var masked=token.length>8?token.substr(0,8)+'****':token;
    var title=getVal('NOTIFY_TITLE')||'未配置';
    var nHtml='<div style="display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:.78rem">';
    nHtml+='<div class="info-label" style="font-weight:500">状态</div><div>'+ (enabled?'<span style="color:var(--success);font-weight:600">已启用 ✓</span>':'<span style="color:var(--text-muted)">未启用 ✗</span>') +'</div>';
    nHtml+='<div class="info-label" style="font-weight:500">Token</div><div style="font-family:monospace;font-size:.7rem">'+masked+'</div>';
    nHtml+='<div class="info-label" style="font-weight:500">标题</div><div style="font-size:.72rem">'+title+'</div>';
    nHtml+='</div>';
    document.getElementById('overviewNotify').innerHTML=nHtml;

    // 服务状态（来自 status 子块）
    var st=snap.status||{};
    var sh='<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:6px">';
    for(var k in st){
      var sv=st[k],cls=sv.running?'online':'offline';
      sh+='<div style="padding:6px 10px;background:var(--primary-bg);border-radius:6px;font-size:.72rem">'+
        '<span class="status-dot '+cls+'"></span><strong>'+sv.name+'</strong> '+
        '<span style="font-size:.65rem;color:'+(sv.running?'var(--success)':'var(--danger)')+'">'+(sv.running?'运行中':'已停止')+'</span>'+
      '</div>';
    }
    sh+='</div>';
    document.getElementById('overviewServices').innerHTML=sh||'<span style="color:var(--text-muted)">无数据</span>';
  }, function(e){ console.log('loadOverview error', e); });
}
