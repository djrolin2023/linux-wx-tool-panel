/* ============================================================
   网络模块 - 网络地址 + 端口信息
   ============================================================ */

var gPorts={};

function loadNetwork(){
  // 状态读取统一从面板快照 network 表获取
  getJSON('/api/dashboard_snapshot?module=network', function(d){
    if(!d||d.error)return;
    currentNetworkData=d;gPorts=d;
    var hd=document.getElementById('hostnameDisplay');
    var vncEl=document.getElementById('VNC_PORT');
    var vncPort=vncEl?vncEl.value:'5901';
    var label=(d.lan||'...')+' | VNC:'+vncPort;
    if(d.main_domain){
      var fd=(d.main_domain||'').split(',')[0].trim();
      if(fd)label=fd+' | VNC:'+vncPort;
    }
    if(hd)hd.textContent=label;

    var html='';
    var mainDomains=[];
    if(d.main_domain)mainDomains=d.main_domain.split(',').map(function(x){return x.trim()}).filter(Boolean);
    var firstDomain=mainDomains[0]||'';

    var row=function(label,val,url,cls){
      var link='';
      if(url)link=' <a href="'+url+'" target="_blank" rel="noopener" style="color:var(--primary);font-size:.75rem;text-decoration:none;margin-left:4px">[&#x2197;]</a>';
      return '<div style="font-weight:500;color:#666">'+label+'</div><div style="font-family:monospace">'+val+link+'</div>';
    };

    html+=row('局域网IP',d.lan||'未检测到','http://'+(d.lan||'')+'/');
    html+=row('公网IP',d.public||'未检测到','');
    html+=row('IPv6',d.ipv6||'未检测到','');
    html+=row('&#9473;&#9473;&#9473;&#9473;&#9473;','&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;','');

    if(mainDomains.length>0){
      html+='<div style="font-weight:500;color:#666">主域名</div><div style="font-family:monospace;font-size:.75rem">';
      mainDomains.forEach(function(dm,i){html+=(i>0?', ':'')+'<span style="background:var(--primary-bg);padding:1px 6px;border-radius:3px">'+dm+'</span>';});
      html+='</div>';
      html+=row('&#9473;&#9473;&#9473;&#9473;&#9473;','&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;&#9473;','');
    }

    var proto='http';if(d.ssl)proto='https';
    if(d.ports)d.ports.forEach(function(p){
      var svcPath = '/';
      if(p.name=='VNC WebSocket') svcPath = '';
      else if(p.name=='配置面板') svcPath = '/';
      else if(p.name=='DDNS管理' || p.name.includes('DDNS')) svcPath = '';
      else if(p.name.includes('留痕') || p.name.includes('Memotrace')) svcPath = '/memotrace/';
      else if(p.name.includes('小龙虾') || p.name.includes('OpenClaw') || p.name.includes('Gateway')) svcPath = '/chat?session=main';
      else svcPath = '/vnc.html';

      var portHtml=proto+'://'+(d.lan||'--')+':'+p.port;
      var lanUrl=proto+'://'+(d.lan||'--')+':'+p.port+svcPath;
      var domainUrl='';
      if(p.domain&&p.enabled)domainUrl=proto+'://'+p.domain;
      else if(firstDomain)domainUrl=proto+'://'+firstDomain+svcPath;
      var links='';
      if(lanUrl)links+='<a href="'+lanUrl+'" target="_blank" rel="noopener" style="color:var(--success);font-size:.7rem;text-decoration:none">[&#x2197;]</a> ';
      if(domainUrl)links+='<a href="'+domainUrl+'" target="_blank" rel="noopener" style="color:var(--primary);font-size:.7rem;text-decoration:none">[&#x2197;]</a>';
      html+=row(p.name+'(端口'+p.port+')',portHtml,'',links);
      var fullLan=lanUrl;
      if(p.name=='DDNS管理')fullLan=(proto+'://'+(d.lan||'--')+':'+p.port);
      if(p.name=='VNC WebSocket')fullLan='ws://'+(d.lan||'--')+':'+p.port+'/websockify';
      html+='<div></div><div style="font-size:.7rem;color:var(--text-muted)">&#8594; '+fullLan+'</div>';
      if(mainDomains.length>0 && !(p.domain&&p.enabled)){
        mainDomains.forEach(function(dm){
          var dmUrl=proto+'://'+dm+svcPath;
          html+='<div></div><div style="font-size:.68rem;color:var(--primary)">&#8594; '+dmUrl+' <a href="'+dmUrl+'" target="_blank" rel="noopener" style="color:var(--primary);font-size:.65rem">[&#x2197;]</a></div>';
        });
      }
    });
    var grid=document.getElementById('networkGrid');
    if(grid)grid.innerHTML='<div style="display:grid;grid-template-columns:auto 1fr;gap:2px 12px">'+html+'</div>';
    updateDDNSUrl();
  }, function(e){ console.log('network snapshot error:', e); });
}
