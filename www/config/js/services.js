/* ============================================================
   服务配置聚合页 - 左侧竖向菜单切换右侧面板（仿 demo.html settings 风格）
   依赖 admin.js 全局函数：loadNetwork / loadProxy / fillEnvToggles
   loadSSLInfo / loadChannels / loadTemplates
   ============================================================ */
(function(){
  // 每个面板激活时按需触发对应子页面的数据加载
  var panelLoaders = {
    basic: function(){}, // 静态表单，loadConfig 已在初始化时回填
    network: function(){ if(typeof loadNetwork==='function') loadNetwork(); },
    domain: function(){
      if(typeof fillEnvToggles==='function') fillEnvToggles(['DOMAIN_ENABLED','NGINX_ENABLED']);
      if(typeof loadProxy==='function') loadProxy();
    },
    ssl: function(){
      if(typeof fillEnvToggles==='function') fillEnvToggles(['SSL_ENABLED','SSL_AUTO_RENEW']);
      if(typeof loadSSLInfo==='function') loadSSLInfo();
    },
    notify: function(){
      if(typeof fillEnvToggles==='function') fillEnvToggles(['NOTIFY_ENABLED']);
      if(typeof loadChannels==='function') loadChannels();
      if(typeof loadTemplates==='function') loadTemplates();
    },
    ddns: function(){
      if(typeof fillEnvToggles==='function') fillEnvToggles(['DDNS_ENABLED']);
      if(typeof loadNetwork==='function') loadNetwork();
    },
    im: function(){
      if(typeof loadShurufa==='function') loadShurufa();
    }
  };

  function switchSvcPanel(panel){
    // 切换左侧菜单高亮
    document.querySelectorAll('#svcNav .nav-btn').forEach(function(b){
      b.classList.toggle('active', b.getAttribute('data-panel')===panel);
    });
    // 切换右侧面板
    document.querySelectorAll('#section-services .panel').forEach(function(p){
      p.classList.toggle('active', p.id==='panel-'+panel);
    });
    // 通知配置页自带三标签页导航，独占全宽（不套这层二级菜单）
    var layout=document.querySelector('#section-services .settings-layout');
    if(layout)layout.classList.toggle('svc-wide', panel==='notify');
    // 触发该面板的数据加载
    if(panelLoaders[panel]) panelLoaders[panel]();
  }

  function bindSvcNav(){
    document.querySelectorAll('#svcNav .nav-btn').forEach(function(btn){
      btn.onclick=function(){
        var p=btn.getAttribute('data-panel');
        switchSvcPanel(p);
        try{ history.replaceState(null,'','/services#'+p); }catch(e){}
      };
    });
  }

  // 进入服务配置页时调用：绑定菜单 + 加载默认/锚点对应的面板
  window.initServices = function(){
    bindSvcNav();
    var hash=(location.hash||'').replace('#','');
    if(hash && panelLoaders[hash]) switchSvcPanel(hash);
    else switchSvcPanel('basic');
  };

})();
