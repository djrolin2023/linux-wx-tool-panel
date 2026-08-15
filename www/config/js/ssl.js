/* ============================================================
   SSL证书模块（反向代理已切换至 Caddy，证书由 Caddy 自动管理）
   ============================================================ */

function loadSSLInfo(btn){
  var orig='';
  if(btn){orig=btn.textContent;btn.disabled=true;btn.textContent='刷新中...';}
  // 状态读取统一从面板快照 ssl 表获取
  getJSON('/api/dashboard_snapshot?module=ssl', function(d){
    if(!d||d.error){ if(btn){btn.disabled=false;btn.textContent=orig;} return; }
    var box=document.getElementById('sslInfoBox');
    if(d.exists){
      box.style.display='block';
      document.getElementById('sslDomain').textContent='域名: '+d.domain;
      document.getElementById('sslIssuer').textContent=d.issuer;
      document.getElementById('sslType').textContent = d.managed_by || (d.auto_renew ? '自动续期' : '手动');
      document.getElementById('sslExpire').textContent=d.expire_date;
      var dl=d.days_left,color=dl<7?'red':dl<30?'orange':'green';
      document.getElementById('sslDays').innerHTML='<span style="color:'+color+'">剩余 '+dl+' 天</span>';
      document.getElementById('sslFinger').textContent=d.fingerprint||'--';
    }else{
      box.style.display='block';
      box.innerHTML='<b>证书由 Caddy 自动管理中</b> - 暂无可读取的证书信息';
    }
    if(btn){btn.disabled=false;btn.textContent=orig; if(typeof showAlert==='function')showAlert('证书信息已刷新','success');}
  }, function(e){
    console.log('loadSSLInfo error',e);
    if(btn){btn.disabled=false;btn.textContent=orig; if(typeof showAlert==='function')showAlert('刷新失败，请重试','error');}
  });
}
