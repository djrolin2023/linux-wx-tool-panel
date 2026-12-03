/* ============================================================
   域名反代模块 - 多域名反向代理配置
   ============================================================ */

function loadProxy(){
  // 状态读取统一从面板快照 domain 表获取（proxy 规则）
  getJSON('/api/dashboard_snapshot?module=domain', function(d){
    if(!d||d.error)return;proxyData=d;
    var rows='';
    (d.servers||[]).forEach(function(s,i){
      var id=s.id||('s'+i);
      rows+='<tr>'+
        '<td style="padding:6px 10px">'+s.name+'</td>'+
        '<td style="padding:6px 10px"><span style="background:var(--primary-bg);padding:2px 8px;border-radius:4px;font-family:monospace">:'+s.port+'</span>&nbsp;<small style="color:var(--text-muted)">'+s.location+'</small></td>'+
        '<td style="padding:6px 10px"><input type="text" data-pid="'+id+'" class="proxy-domain" value="'+(s.domain||'')+'" placeholder="留空=主域名" style="width:180px;font-size:.8rem"></td>'+
        '<td style="padding:6px 10px;font-family:monospace;font-size:.78rem;color:var(--text-muted)">'+s.location+'</td>'+
        '<td style="padding:6px 10px;text-align:center"><label class="toggle" style="width:36px;height:20px"><input type="checkbox" data-pid="'+id+'" class="proxy-enable" onchange="proxyToggle(this)"'+(s.enabled?' checked':'')+'><span class="slider" style="width:36px;height:20px"></span></label></td>'+
        '</tr>';
    });
    var tbody=document.getElementById('proxyTbody');
    if(tbody)tbody.innerHTML=rows||'<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:20px">无代理规则</td></tr>';
  }, function(e){ console.log('domain snapshot error:', e); });
}

function proxyToggle(cb){
  var id=cb.getAttribute('data-pid');
  if(proxyData&&proxyData.servers)proxyData.servers.forEach(function(s){if(s.id===id)s.enabled=cb.checked;});
}

function collectProxy(){
  if(!proxyData)return null;
  document.querySelectorAll('#proxyTbody input[type=text]').forEach(function(inp){
    var id=inp.getAttribute('data-pid');
    if(proxyData.servers)proxyData.servers.forEach(function(s){if(s.id===id)s.domain=inp.value.trim();});
  });
  document.querySelectorAll('#proxyTbody input[type=checkbox]').forEach(function(cb){
    var id=cb.getAttribute('data-pid');
    if(proxyData.servers)proxyData.servers.forEach(function(s){if(s.id===id)s.enabled=cb.checked;});
  });
  return proxyData;
}

function saveProxyOnly(btn){
  if(!btn)btn=(typeof event!=='undefined'&&event)?event.target:null;if(!btn)return;
  var d=collectProxy();if(!d){btn=null;return;}
  btn.disabled=true;var orig=btn.textContent;btn.textContent='保存中...';
  fetch('/api/proxy',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)})
  .then(function(r){return r.json()}).then(function(r){
    btn.disabled=false;btn.textContent=orig;
    showAlert(r.success?('代理规则已保存 '+(r.msg||'')):('失败: '+(r.msg||'未知')),r.success?'success':'error');
  }).catch(function(e){btn.disabled=false;btn.textContent=orig;showAlert('网络错误','error')});
}

function saveAll(btn){
  var pd=collectProxy();
  var parts=[];
  if(pd)parts.push('proxy_data='+encodeURIComponent(JSON.stringify(pd)));
  var data={};
  document.querySelectorAll('#configForm input,#configForm select,#configForm textarea').forEach(function(el){
    if(!el.name)return;if(el.type==='checkbox')data[el.name]=el.checked?'true':'false';
    else data[el.name]=el.value;
  });
  ['DOMAIN_ENABLED','NGINX_ENABLED','SSL_ENABLED','DDNS_ENABLED','NOTIFY_ENABLED'].forEach(function(n){
    if(!(n in data)){var cb=document.getElementById(n);data[n]=(cb&&cb.checked)?'true':'false'}
  });
  if(data.DOMAIN_NAME) data.DOMAIN_NAME=data.DOMAIN_NAME.replace(/^https?:\/\//,'');
  for(var k in data)parts.push(encodeURIComponent(k)+'='+encodeURIComponent(data[k]));

  if(!btn||!btn.tagName)btn=(typeof window.event!=='undefined'&&window.event)?window.event.target:null;
  if(!btn||!btn.tagName)return;btn.disabled=true;var orig=btn.textContent;btn.textContent='保存并应用...';
  fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:parts.join('&')})
  .then(function(r){if(r.status===401){window.location.href='/login';throw new Error('expired')}return r.json()})
  .then(function(d){btn.disabled=false;btn.textContent=orig;
    showAlert(d.success?('已保存'+(' | '+(d.msg||''))):('失败: '+(d.error||d.msg||'未知')),d.success?'success':'error');
    if(d.success){loadNetwork();loadStatus()}})
  .catch(function(e){btn.disabled=false;btn.textContent=orig;if(e.message!=='expired')showAlert('网络错误: '+e.message,'error')});
}

function toggleDomain(){
  var a=document.getElementById('domainConfigArea');
  a.style.display=document.getElementById('DOMAIN_ENABLED').checked?'block':'none';
  if(a.style.display!=='none'&&!proxyData)loadProxy();
}

function toggleCaddy(){
  var a=document.getElementById('nginxConfigArea');
  a.style.display=document.getElementById('NGINX_ENABLED').checked?'block':'none';
  if(a.style.display!=='none'&&!proxyData)loadProxy();
}

