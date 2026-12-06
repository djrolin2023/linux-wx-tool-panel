/* ============================================================
   留痕统一 TAB 导航 + 三主题同步
   - 主题与运维面板共用 localStorage['admin_theme']
     （深色 / 浅色 / 自动），同源 localStorage 共享
   - 内嵌模式 (?embed=1，由面板 TAB 控制) 下不渲染自身导航
   ============================================================ */
(function () {
  /* ---------- 三主题同步 ---------- */
  function applyTheme() {
    var t = localStorage.getItem('admin_theme') || 'dark';
    document.documentElement.setAttribute('data-theme', t);
  }
  applyTheme();
  window.addEventListener('storage', function (e) {
    if (e.key === 'admin_theme') applyTheme();
  });

  /* ---------- 内嵌模式：仅同步主题，不渲染返回条 ---------- */
  /* 嵌入态（?embed=1 / ?hideNav=1）下面板 TAB 本身就是总览/工具/导出的导航入口，
     在页面顶部再渲染一个「← 返回总览」条属于冗余（且与父级面板的暗色顶栏风格冲突）。
     因此只保留主题同步，不再创建 .mt-embed-bar 悬浮条。 */
  var embed = /[?&](embed|hideNav)=1\b/.test(location.search);
  if (embed) {
    return;
  }

  /* ---------- 导航定义 ---------- */
  var wxid0 = window.__mtWxid || null;

  function resolveWxid(cb) {
    if (wxid0) { cb(wxid0); return; }
    fetch('/memotrace/api/contact_list?t=' + Date.now())
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var l = (d && d.contacts) || [];
        cb(l.length ? l[0].wxid : null);
      })
      .catch(function () { cb(null); });
  }

  function goto(type) {
    if (type === 'overview') { location.href = '/memotrace/'; return; }
    if (type === 'export')   { location.href = '/memotrace/export'; return; }
    if (type === 'tools')    { location.href = '/memotrace/tools'; return; }
    if (type === 'health')   { location.href = '/memotrace/health'; return; }
    var base = {
      charts:   '/memotrace/charts/',
      wordcloud:'/memotrace/wordcloud_page/',
      report:   '/memotrace/christmas/'
    }[type];
    if (!base) return;
    resolveWxid(function (wxid) {
      if (!wxid) {
        alert('暂无可分析的联系人，请先在配置面板连接数据库并输入解密密钥。');
        return;
      }
      location.href = base + encodeURIComponent(wxid);
    });
  }

  var tabs = [
    { t: 'overview', label: '总览' },
    { t: 'tools',    label: '工具' },
    { t: 'export',   label: '导出' },
    { t: 'health',   label: '自检' }
  ];

  function current() {
    var p = location.pathname;
    if (p.indexOf('/memotrace/charts/')   >= 0) return 'charts';
    if (p.indexOf('/memotrace/wordcloud') >= 0) return 'wordcloud';
    if (p.indexOf('/memotrace/christmas/') >= 0) return 'report';
    if (p.indexOf('/memotrace/export')   >= 0) return 'export';
    if (p.indexOf('/memotrace/tools')    >= 0) return 'tools';
    return 'overview';
  }

  function build() {
    var box = document.getElementById('mtNav');
    if (!box) return;
    box.className = 'mt-nav';
    box.innerHTML = '';
    var brand = document.createElement('a');
    brand.className = 'mt-brand';
    brand.href = '/memotrace/';
    brand.textContent = '留痕';
    box.appendChild(brand);
    var cur = current();
    tabs.forEach(function (tab) {
      var b = document.createElement('button');
      b.className = 'mt-tab' + (tab.t === cur ? ' mt-active' : '');
      b.textContent = tab.label;
      b.onclick = function () { goto(tab.t); };
      box.appendChild(b);
    });
  }

  build();
})();
