/* ============================================================
   DDNS模块 - DDNS-GO 管理
   ============================================================ */

function toggleDDNS(save){
  var on=document.getElementById('DDNS_ENABLED').checked;
  document.getElementById('ddnsConfigArea').style.display=on?'block':'none';
  if(on){loadNetwork();loadDDNSConfig();}
  if(save){ // 用户手动切换开关：立即持久化。不弹全屏 toast，避免干扰；在开关旁 hint 区显示一次即可
    var hint=document.getElementById('ddns-toggle-hint');
    var txt=on?'DDNS 已启用':'DDNS 已停用';
    if(hint){
      hint.className='svc-hint '+(on?'hint-on':'hint-off');
      hint.textContent=txt;
      hint.style.display='block';
      clearTimeout(hint._t);
      hint._t=setTimeout(function(){hint.style.display='none';}, 3000);
    }
    saveEnvFirst();
  }
}

// 取当前可访问的 DDNS 面板地址：优先用已配置的主域名（与面板访问方式一致），
// 否则回退到局域网 IP。绝不写死 192.168.x.x。
function getDDNSBaseUrl(){
  var port=document.getElementById('DDNS_PORT')?document.getElementById('DDNS_PORT').value:'9876';
  var host=window.location.hostname;          // 当前面板实际访问的主机名
  // 若当前已通过域名访问，则 DDNS 面板也用该域名（同机、走 443 反代亦可）
  if(host && host!=='localhost' && !/^127\./.test(host) && !/^192\.168\./.test(host) && !/^10\./.test(host) && !/^172\.(1[6-9]|2\d|3[01])\./.test(host)){
    return (window.location.protocol+'//'+host+':'+port);
  }
  // 回退：有配置主域名则用域名，否则用检测到的局域网 IP
  var domain=(currentNetworkData.main_domain||'').split(',')[0].trim();
  var lan=currentNetworkData.lan||'127.0.0.1';
  var useHost=domain||lan;
  var proto=(currentNetworkData.ssl||currentNetworkData.proto==='https')?'https':'http';
  return proto+'://'+useHost+':'+port;
}

function updateDDNSUrl(){
  var el=document.getElementById('ddnsUrl');
  if(el)el.textContent=getDDNSBaseUrl();
}

function openDDNS(){
  window.open(getDDNSBaseUrl(),'_blank');
}

// 根据 gettype 切换 URL / 网卡 / 命令 输入区的显隐
function toggleIpMode(ver){
  var t=document.getElementById('ddns_'+ver+'_gettype').value;
  document.getElementById('ddns_'+ver+'_url_grp').style.display = (t==='url')?'block':'none';
  document.getElementById('ddns_'+ver+'_net_grp').style.display = (t==='interface')?'block':'none';
  document.getElementById('ddns_'+ver+'_cmd_grp').style.display = (t==='cmd')?'block':'none';
}

function gv(id){var el=document.getElementById(id);return el?el.value.trim():'';}

function loadDDNSConfig(){
  // 状态读取统一从面板快照 ddnsgo 表获取（load_ddns_config 结果）
  getJSON('/api/dashboard_snapshot?module=ddnsgo', function(res){
    if(!res||res.error||!res.success||!res.data)return;
    var d=res.data;
    if(d.provider)document.getElementById('ddns_provider').value=d.provider;
    document.getElementById('ddns_secret_id').value=d.secret_id||'';
    document.getElementById('ddns_secret_key').value=d.secret_key||'';
    document.getElementById('ddns_ipv4').value=(d.ipv4_domains||[]).join('\n');
    document.getElementById('ddns_ipv6').value=(d.ipv6_domains||[]).join('\n');
    document.getElementById('ddns_ipv4_gettype').value=d.ipv4_gettype||'url';
    document.getElementById('ddns_ipv4_url').value=d.ipv4_url||'';
    document.getElementById('ddns_ipv4_net').value=d.ipv4_netinterface||'';
    document.getElementById('ddns_ipv4_cmd').value=d.ipv4_cmd||'';
    document.getElementById('ddns_ipv6_gettype').value=d.ipv6_gettype||'url';
    document.getElementById('ddns_ipv6_url').value=d.ipv6_url||'';
    document.getElementById('ddns_ipv6_net').value=d.ipv6_netinterface||'';
    document.getElementById('ddns_ipv6_cmd').value=d.ipv6_cmd||'';
    document.getElementById('ddns_webhooks').value=(d.webhooks||[]).join('\n');
    // 回填启用开关（单一数据源：后端 DDNS_ENABLED）；先卸掉 onchange 避免触发提示
    var sw=document.getElementById('DDNS_ENABLED');
    if(sw){
      var oc=sw.getAttribute('onchange');
      sw.removeAttribute('onchange');
      sw.checked=!!d.enabled;
      // 只同步显隐，绝不调 toggleDDNS()——它会在开关为开时再次调 loadDDNSConfig()，
      // 形成「回调→toggleDDNS→loadDDNSConfig→回调」死循环（65 次/秒请求风暴）
      var area=document.getElementById('ddnsConfigArea');
      if(area) area.style.display=sw.checked?'block':'none';
      if(oc) sw.setAttribute('onchange', oc);
    }
    toggleIpMode('ipv4');toggleIpMode('ipv6');
  }, function(e){ console.warn('loadDDNSConfig failed', e); });
}

// 先写 env（开关+端口），再写 YAML
function saveEnvFirst(){
  return new Promise(function(resolve){
    var data={};
    data.DDNS_ENABLED=document.getElementById('DDNS_ENABLED').checked?'true':'false';
    data.DDNS_PORT=document.getElementById('DDNS_PORT').value||'9876';
    var parts=[];for(var k in data)parts.push(encodeURIComponent(k)+'='+encodeURIComponent(data[k]));
    fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:parts.join('&')})
      .then(function(r){return r.json();}).then(function(){resolve();}).catch(function(){resolve();});
  });
}

function saveDDNSConfig(){
  var msg=document.getElementById('ddnsSaveMsg');
  msg.textContent='保存中…';msg.style.color='';
  var payload={
    provider:document.getElementById('ddns_provider').value,
    secret_id:gv('ddns_secret_id'),
    secret_key:gv('ddns_secret_key'),
    ipv4_domains:document.getElementById('ddns_ipv4').value.split('\n').map(function(s){return s.trim();}).filter(Boolean),
    ipv4_gettype:document.getElementById('ddns_ipv4_gettype').value,
    ipv4_url:document.getElementById('ddns_ipv4_url').value,
    ipv4_netinterface:gv('ddns_ipv4_net'),
    ipv4_cmd:gv('ddns_ipv4_cmd'),
    ipv6_domains:document.getElementById('ddns_ipv6').value.split('\n').map(function(s){return s.trim();}).filter(Boolean),
    ipv6_gettype:document.getElementById('ddns_ipv6_gettype').value,
    ipv6_url:document.getElementById('ddns_ipv6_url').value,
    ipv6_netinterface:gv('ddns_ipv6_net'),
    ipv6_cmd:gv('ddns_ipv6_cmd'),
    webhooks:document.getElementById('ddns_webhooks').value.split('\n').map(function(s){return s.trim();}).filter(Boolean)
  };
  saveEnvFirst().then(function(){
    fetch('/api/ddns_config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
      .then(function(r){return r.json();}).then(function(res){
        msg.textContent=res.msg||(res.success?'已保存':'保存失败');
        msg.style.color=res.success?'var(--primary)':'#e74c3c';
        if(res.success)setTimeout(function(){msg.textContent='';},3000);
      }).catch(function(e){
        msg.textContent='请求失败: '+e.message;msg.style.color='#e74c3c';
      });
  });
}
