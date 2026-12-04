/* ============================================================
   仪表盘逻辑（重新设计 v3）
   数据来源（全部需登录，由面板统一鉴权）：
     /api/monitor            实时资源 + history + system_info + net_traffic
     /api/status             服务状态总览（含 memotrace / openclaw 扩展）
     /api/monitor/app_disk   应用磁盘占用
     /api/network_info       域名 / 网关 / 内外网 IP / SSL
     /api/openclaw/status    微信 ClawBot 状态
     /api/channels           通知渠道（启用状态，返回 dict）
     /api/notify_queue       告警时间线（新增，最近 20 条）
     /api/memotrace_overview 留痕总览（聚合，转发到 8091）
     /api/backup_list        配置备份列表
     /api/chat_backup_list   聊天记录备份列表
   刷新策略：资源 5s / 告警&备份 30~60s / 留痕概览 60s
   ============================================================ */
(function () {
  'use strict';

  var REFRESH_MS = 10000;         // 资源 & 服务（后端 60s 后台自动刷新快照，10s 轮询足够）
  var SLOW_MS = 30000;            // 告警队列
  var SLOWER_MS = 60000;         // 备份 & 留痕概览
  var MAX_LOCAL = 60;            // 本地累积点数（5min）
  var timer = null;
  var charts = {};
  var lastMonitor = null, lastStatus = null;
  // 本地累积历史（用于网络/CPU 实时心电图 + KPI sparkline）
  var localHist = [];            // {t, cpu, mem, disk, in, out}
  var lastAlerts = [];

  /* ---------------- 工具 ---------------- */
  function $(id) { return document.getElementById(id); }
  function set(id, v) { var e = $(id); if (e) e.innerHTML = (v == null ? '' : v); }
  function setText(id, v) { var e = $(id); if (e) e.textContent = (v == null ? '' : v); }
  function pct(n) { n = +n || 0; return n.toFixed(1) + '%'; }
  function fmtSize(b) {
    b = +b || 0;
    if (b >= 1073741824) return (b / 1073741824).toFixed(2) + ' GB';
    if (b >= 1048576)    return (b / 1048576).toFixed(1) + ' MB';
    if (b >= 1024)       return (b / 1024).toFixed(0) + ' KB';
    return b + ' B';
  }
  function fmtUptime(sec) {
    sec = +sec || 0;
    if (!sec || isNaN(sec)) return '—';
    var d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600),
        m = Math.floor((sec % 3600) / 60), s = Math.floor(sec % 60);
    var o = [];
    if (d) o.push(d + '天');
    o.push((h < 10 ? '0' : '') + h + '时');
    o.push((m < 10 ? '0' : '') + m + '分');
    o.push((s < 10 ? '0' : '') + s + '秒');
    return o.join(' ');
  }
  function uptimeFrom(m) {
    if (m && m.boot_time) {
      var now = Math.floor(Date.now() / 1000);
      return Math.max(0, now - (+m.boot_time || 0));
    }
    return null;
  }
  function humanRate(b) {
    b = +b || 0;
    if (b >= 1048576) return (b / 1048576).toFixed(2) + ' MB/s';
    if (b >= 1024)    return (b / 1024).toFixed(1) + ' KB/s';
    return b.toFixed(0) + ' B/s';
  }
  function parseSize(s) {
    if (typeof s === 'number') return s;
    if (!s) return 0;
    var m = String(s).trim().match(/^([\d.]+)\s*([KMGTPEkmgtpe]?)/);
    if (!m) return 0;
    var n = parseFloat(m[1]); if (isNaN(n)) return 0;
    var u = (m[2] || '').toUpperCase();
    var mul = { '': 1, 'K': 1024, 'M': 1048576, 'G': 1073741824, 'T': 1099511627776, 'P': 1125899906842624 };
    return n * (mul[u] || 1);
  }
  function nowLabel() {
    var d = new Date();
    return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2) + ':' + ('0' + d.getSeconds()).slice(-2);
  }
  // 相对时间：3 分钟前 / 1 小时前 / 2 天前
  function relTime(ts) {
    if (!ts) return '';
    var diff = Math.max(0, Math.floor(Date.now() / 1000) - (+ts || 0));
    if (diff < 60) return diff + ' 秒前';
    if (diff < 3600) return Math.floor(diff / 60) + ' 分钟前';
    if (diff < 86400) return Math.floor(diff / 3600) + ' 小时前';
    return Math.floor(diff / 86400) + ' 天前';
  }

  // --txt/--muted 等主题变量定义在 .dash-proto 类上（dashboard_proto.css），
  // 从 documentElement 读取会拿到空值、全走 fallback（深色主题下文字近黑看不清）。
  // 必须从 #dashProto 元素读，变量才真正随主题变化。
  function _themeRoot() {
    return document.getElementById('dashProto') || document.documentElement;
  }
  function themeColors() {
    var c = getComputedStyle(_themeRoot());
    return {
      txt: c.getPropertyValue('--txt').trim() || '#1f2733',
      muted: c.getPropertyValue('--muted').trim() || '#8a93a3',
      line: c.getPropertyValue('--line').trim() || '#e5e5e5',
      cyan: c.getPropertyValue('--cyan').trim() || '#0891b2',
      green: c.getPropertyValue('--green').trim() || '#07C160',
      panel: c.getPropertyValue('--panel').trim() || '#ffffff'
    };
  }
  function themeKey() {
    return (document.documentElement.getAttribute('data-theme') || 'light') + '|' +
      getComputedStyle(_themeRoot()).getPropertyValue('--txt').trim();
  }
  function debounce(fn, ms) { var t; return function () { var a = arguments, s = this; clearTimeout(t); t = setTimeout(function () { fn.apply(s, a); }, ms); }; }

  function getJSON(url, cb, errCb) {
    var _settled = false;
    var _done = function (d) { if (!_settled) { _settled = true; cb(d); } };
    var _fail = function (e) { if (!_settled) { _settled = true; if (typeof errCb === 'function') errCb(e); else cb(null); } };
    // 15 秒超时兜底：避免 fetch 卡死时 UI 永远停在「加载中」
    var _timer = setTimeout(function () { _fail(new Error('timeout')); }, 15000);
    fetch(url, { cache: 'no-store' })
      .then(function (r) { clearTimeout(_timer); return r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status)); })
      .then(function (d) { _done(d); }).catch(function (e) { clearTimeout(_timer); _fail(e); });
  }
  // 暴露到全局：其他页面脚本（openclaw.js/memotrace.js 等）为独立全局作用域，需复用此函数
  window.getJSON = getJSON;

  /* ---------------- ECharts ---------------- */
  function ensureEcharts(id) {
    if (!window.echarts) return null;
    if (!charts[id]) { var el = $(id); if (!el) return null; charts[id] = echarts.init(el); }
    return charts[id];
  }
  function safeDraw(id, fn) {
    var ch = ensureEcharts(id); if (!ch) return;
    var tryDraw = function (n) {
      var el = $(id); if (!el) return;
      if (el.offsetHeight < 30 && n < 10) { return setTimeout(function () { tryDraw(n + 1); }, 80); }
      fn(ch); ch.resize();
    };
    tryDraw(0);
  }
  function grid() { return { left: 42, right: 12, top: 16, bottom: 22 }; }
  function axisCommon(tc) {
    return {
      axisLine: { lineStyle: { color: tc.line } },
      axisLabel: { color: tc.muted, fontSize: 10 },
      splitLine: { lineStyle: { color: tc.line, opacity: .5 } }
    };
  }

  /* 趋势卡：CPU + 内存 + 磁盘（服务端 history，仅近 30 分钟） */
  function renderTrend(ch, m) {
    var tc = themeColors();
    var hist = (m && m.history) || [];
    // 只保留最近 30 分钟（每分钟 1 点），避免曲线被长历史压扁
    if (hist.length > 30) hist = hist.slice(-30);
    ch.setOption({
      color: [tc.cyan, tc.green, '#fa8c16'],
      grid: grid(),
      tooltip: { trigger: 'axis', backgroundColor: tc.panel, borderColor: tc.line, textStyle: { color: tc.txt } },
      legend: { data: ['CPU', '内存', '磁盘'], right: 6, top: 0, textStyle: { color: tc.muted, fontSize: 11 }, itemWidth: 12, itemHeight: 8 },
      xAxis: { type: 'category', data: hist.map(function (h) { return h.time; }), boundaryGap: false, ...axisCommon(tc), axisLabel: { color: tc.muted, fontSize: 10, showMaxLabel: true } },
      yAxis: { type: 'value', max: 100, axisLabel: { color: tc.muted, fontSize: 10, formatter: '{value}%' }, splitLine: { lineStyle: { color: tc.line, opacity: .5 } } },
      series: [
        { name: 'CPU', type: 'line', smooth: true, showSymbol: false, data: hist.map(function (h) { return +h.cpu || 0; }), areaStyle: { opacity: .1 } },
        { name: '内存', type: 'line', smooth: true, showSymbol: false, data: hist.map(function (h) { return +h.mem || 0; }), areaStyle: { opacity: .1 } },
        { name: '磁盘', type: 'line', smooth: true, showSymbol: false, data: hist.map(function (h) { return +h.disk || 0; }) }
      ]
    });
  }

  /* CPU 卡：本地累积 CPU 折线（心电图） */
  function renderCpuLine(ch) {
    var tc = themeColors();
    var data = localHist.map(function (p) { return +p.cpu || 0; });
    var times = localHist.map(function (p) { return p.t; });
    var cur = data.length ? data[data.length - 1] : 0;
    ch.setOption({
      color: [tc.cyan],
      grid: grid(),
      tooltip: { trigger: 'axis', backgroundColor: tc.panel, borderColor: tc.line, textStyle: { color: tc.txt }, formatter: '{b}<br/>CPU {c}%' },
      xAxis: { type: 'category', data: times, boundaryGap: false, ...axisCommon(tc), axisLabel: { color: tc.muted, fontSize: 10, showMaxLabel: true } },
      yAxis: { type: 'value', max: 100, axisLabel: { color: tc.muted, fontSize: 10, formatter: '{value}%' }, splitLine: { lineStyle: { color: tc.line, opacity: .5 } } },
      series: [{ type: 'line', smooth: true, showSymbol: false, data: data,
        lineStyle: { width: 2 }, areaStyle: { color: tc.cyan, opacity: .12 } }]
    });
    setText('cpuNow', pct(cur));
  }

  /* 网络卡：本地累积上下行折线（心电图） */
  function renderNetLine(ch) {
    var tc = themeColors();
    var tin = localHist.map(function (p) { return +(p['in'] || 0); });
    var tout = localHist.map(function (p) { return +(p.out || 0); });
    var times = localHist.map(function (p) { return p.t; });
    var last = localHist.length ? localHist[localHist.length - 1] : { 'in': 0, 'out': 0 };
    ch.setOption({
      color: [tc.cyan, tc.green],
      grid: grid(),
      tooltip: { trigger: 'axis', backgroundColor: tc.panel, borderColor: tc.line, textStyle: { color: tc.txt },
        formatter: function (ps) {
          var s = ps[0].axisValue + '<br/>';
          ps.forEach(function (p) { s += p.marker + p.seriesName + ' ' + humanRate(p.value) + '<br/>'; });
          return s;
        } },
      legend: { data: ['下行', '上行'], right: 6, top: 0, textStyle: { color: tc.muted, fontSize: 11 }, itemWidth: 12, itemHeight: 8 },
      xAxis: { type: 'category', data: times, boundaryGap: false, ...axisCommon(tc), axisLabel: { color: tc.muted, fontSize: 10, showMaxLabel: true } },
      yAxis: { type: 'value', axisLabel: { color: tc.muted, fontSize: 10, formatter: function (v) { return (v / 1024).toFixed(0) + 'K'; } }, splitLine: { lineStyle: { color: tc.line, opacity: .5 } } },
      series: [
        { name: '下行', type: 'line', smooth: true, showSymbol: false, data: tin, areaStyle: { opacity: .1 } },
        { name: '上行', type: 'line', smooth: true, showSymbol: false, data: tout, lineStyle: { color: tc.green }, areaStyle: { opacity: .1 } }
      ]
    });
    setText('netNow', '↓' + humanRate(last['in']) + ' ↑' + humanRate(last.out));
  }

  /* 留痕 TOP5 活跃联系人柱状图 */
  function renderMtTop5(ch, top5) {
    var tc = themeColors();
    var names = (top5 || []).map(function (c) { return c.name || c.contact || '—'; });
    var vals = (top5 || []).map(function (c) { return +c.count || +c.messages || 0; });
    ch.setOption({
      color: [tc.cyan],
      grid: { left: 8, right: 16, top: 8, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', backgroundColor: tc.panel, borderColor: tc.line, textStyle: { color: tc.txt }, axisPointer: { type: 'shadow' } },
      xAxis: { type: 'value', axisLabel: { color: tc.muted, fontSize: 9 }, splitLine: { lineStyle: { color: tc.line, opacity: .4 } } },
      yAxis: { type: 'category', data: names, inverse: true, axisLine: { lineStyle: { color: tc.line } },
        axisLabel: { color: tc.txt, fontSize: 10, width: 70, overflow: 'truncate', formatter: function (v) { return v.length > 8 ? v.slice(0, 7) + '…' : v; } } },
      series: [{ type: 'bar', data: vals, barWidth: '55%', itemStyle: { borderRadius: [0, 4, 4, 0], color: tc.cyan }, label: { show: true, position: 'right', color: tc.muted, fontSize: 10 } }]
    });
  }

  /* TOP5 纯 HTML 降级渲染（echarts 不可用时使用，样式复用详情抽屉的 .it/.track/.fill） */
  function renderMtTop5Html(el, top5) {
    if (!el) return;
    var maxv = top5.length ? Math.max.apply(null, top5.map(function (x) { return +x.count || 0; })) : 0;
    el.innerHTML = '<div class="dp-bar">' + top5.map(function (x) {
      var name = x.name || x.contact || '—';
      var pct = maxv ? (+(+x.count || 0) / maxv * 100).toFixed(1) : 0;
      return '<div class="it"><span class="nm">' + name + '</span><span class="vl">' + (+x.count || 0) + ' 条</span></div>' +
        '<div class="track"><div class="fill" style="width:' + pct + '%"></div></div>';
    }).join('') + '</div>';
  }

  function redrawAll() {
    safeDraw('c-trend', function (ch) { renderTrend(ch, lastMonitor || {}); });
    safeDraw('c-core',  function (ch) { renderCpuLine(ch); });
    safeDraw('c-net',   function (ch) { renderNetLine(ch); });
  }

  /* ---------------- KPI 速览条 ---------------- */
  function renderKpi(m, st) {
    // CPU / 内存 / 磁盘
    if (m) {
      set('k-cpu', pct(m.cpu));
      set('k-mem', pct(m.mem));
      set('k-disk', pct(m.disk));
      set('k-cpu-sub', (m.cpu_detail || '').split('\n')[0] || '使用率');
      set('k-mem-sub', m.mem_used ? (m.mem_used + ' / ' + m.mem_total) : '使用率');
      set('k-disk-sub', m.disk_used ? (m.disk_used + ' / ' + m.disk_total) : '使用率');
      drawSpark('k-cpu-spark', localHist.map(function (p) { return +p.cpu || 0; }), thresholdColor(m.cpu, 80, 90));
      drawSpark('k-mem-spark', localHist.map(function (p) { return +p.mem || 0; }), thresholdColor(m.mem, 80, 90));
      drawSpark('k-disk-spark', localHist.map(function (p) { return +p.disk || 0; }), thresholdColor(m.disk, 80, 90));
    }
    // 微信状态 + 服务在线
    if (st) {
      var wxOn = svcRunning(st.vnc);
      set('k-wechat', wxOn ? '在线' : '离线');
      var vncUp = (st.vnc && st.vnc.uptime) ? st.vnc.uptime : '';
      set('k-wechat-sub', wxOn ? (vncUp ? ('已运行 ' + vncUp) : '运行中') : '已掉线');
      var dot = $('k-wechat-dot'); if (dot) { dot.className = 'kpi-dot ' + (wxOn ? 'on' : 'off'); }
      var keys = ['vnc', 'novnc', 'rdp', 'api', 'heart', 'caddy', 'ddns', 'memotrace'];
      var onCnt = keys.filter(function (k) { return svcRunning(st[k]); }).length;
      set('k-svc', onCnt + '/' + keys.length);
      set('k-svc-sub', onCnt === keys.length ? '全部正常' : (keys.length - onCnt) + ' 个离线');
    }
    // 告警计数（来自最近队列，24h 内）
    renderAlertKpi();
  }

  function thresholdColor(v, warn, crit) {
    v = +v || 0;
    var tc = themeColors();
    if (v >= crit) return '#ff4d4f';
    if (v >= warn) return '#fa8c16';
    return tc.cyan;
  }

  // Canvas 迷你折线
  function drawSpark(id, data, color) {
    var cv = $(id); if (!cv) return;
    var ctx = cv.getContext && cv.getContext('2d'); if (!ctx) return;
    // 适配高分屏
    var dpr = window.devicePixelRatio || 1;
    var w = cv.clientWidth || +cv.getAttribute('width') || 48;
    var h = cv.clientHeight || +cv.getAttribute('height') || 28;
    if (cv.width !== w * dpr || cv.height !== h * dpr) { cv.width = w * dpr; cv.height = h * dpr; ctx.scale(dpr, dpr); }
    ctx.clearRect(0, 0, w, h);
    if (!data || data.length < 2) return;
    var max = Math.max.apply(null, data), min = Math.min.apply(null, data);
    if (max === min) { max = min + 1; }
    var pad = 2;
    var stepX = (w - pad * 2) / (data.length - 1);
    ctx.lineWidth = 1.4; ctx.strokeStyle = color || '#0891b2';
    ctx.beginPath();
    data.forEach(function (v, i) {
      var x = pad + i * stepX;
      var y = pad + (h - pad * 2) * (1 - (v - min) / (max - min));
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    // 末端高亮点
    var lastX = pad + (data.length - 1) * stepX;
    var lastY = pad + (h - pad * 2) * (1 - (data[data.length - 1] - min) / (max - min));
    ctx.fillStyle = color || '#0891b2';
    ctx.beginPath(); ctx.arc(lastX, lastY, 1.8, 0, Math.PI * 2); ctx.fill();
  }

  /* ---------------- 系统资源概览 ---------------- */
  function renderRes(m) {
    if (!m) return;
    set('r-cpu', pct(m.cpu));
    set('r-mem', pct(m.mem));
    set('r-disk', pct(m.disk));
    var ld = m.load; if (ld && ld.indexOf && ld.indexOf('/') > 0) ld = ld.split('/').map(function (x) { return x.trim(); }).join(' / ');
    set('r-load', ld || '—');
    set('r-uptime', fmtUptime(uptimeFrom(m)));
    set('r-proc', (m.process_count != null ? m.process_count : '—'));
  }

  /* ---------------- 应用磁盘占用 ---------------- */
  var lastAppDisk = [];
  var lastAppDiskObjs = [];
  function renderAppDisk(d, m) {
    var box = $('appDiskList'); if (!box) return;
    var rows = [];
    if (m && m.disk_total) {
      var used = parseSize(m.disk_used), total = parseSize(m.disk_total);
      var ratio = total > 0 ? (used / total) * 100 : 0;
      rows.push('<div class="app-disk-row sys">' +
        '<div class="ad-head"><span class="ad-name" title="系统磁盘 (/)">系统磁盘 /</span>' +
        '<span class="ad-size">' + fmtSize(used) + '<small>/ ' + fmtSize(total) + ' · ' + ratio.toFixed(1) + '%</small></span></div>' +
        '<div class="ad-path" title="' + (m.disk_mount || '/') + '">挂载点 ' + (m.disk_mount || '/') + '</div>' +
        '<div class="ad-bar"><i style="width:' + ratio.toFixed(1) + '%"></i></div></div>');
    }
    if (!d || !d.apps || !d.apps.length) {
      if (!lastAppDisk.length) box.innerHTML = rows.join('') + '<div class="empty-hint">应用目录暂无数据（可能需要登录）</div>';
      else box.innerHTML = rows.join('') + lastAppDisk;
      return;
    }
    lastAppDisk = d.apps.map(function (a) {
      var ratio = d.total_bytes > 0 ? (a.bytes / d.total_bytes) * 100 : 0;
      return '<div class="app-disk-row">' +
        '<div class="ad-head"><span class="ad-name" title="' + (a.name || '') + '">' + (a.name || '') + '</span>' +
        '<span class="ad-size">' + fmtSize(a.bytes) + '<small>· ' + ratio.toFixed(1) + '%</small></span></div>' +
        '<div class="ad-path" title="' + (a.path || '') + '">' + (a.path || '') + '</div>' +
        '<div class="ad-bar"><i style="width:' + ratio.toFixed(1) + '%"></i></div></div>';
    }).join('');
    lastAppDiskObjs = d.apps.map(function (a) { return { name: a.name, path: a.path, bytes: a.bytes, size: a.size }; });
    box.innerHTML = rows.join('') + lastAppDisk;
    var total = d.apps.reduce(function (s, a) { return s + (a.bytes || 0); }, 0);
    setText('appDiskTotal', '应用合计 ' + fmtSize(total));
  }

  /* ---------------- 系统基础信息 ---------------- */
  function renderSysInfo(m) {
    if (!m) return;
    set('i-host', m.hostname); set('i-os', m.os); set('i-kernel', m.kernel);
    set('i-arch', m.arch);
    set('i-cpu', (m.cpu_model || '—') + (m.cpu_cores ? ' ×' + m.cpu_cores : ''));
    set('i-uptime', fmtUptime(uptimeFrom(m)));
  }

  /* ---------------- 域名 & 网络 ---------------- */
  function renderNetInfo(n) {
    if (!n) return;
    set('n-domain', (n.main_domain || '—').split(',')[0] || '—');
    set('n-gw', n.gateway || '—');
    set('n-lan', n.lan || '—');
    set('n-wan', n.public || n.public_ipv6 || n.ipv6 || '—');
    set('n-ssl', n.ssl === true ? 'Caddy 已签发' : (n.ssl === false ? 'Caddy 待签发' : (n.ssl || '—')));
  }

  /* ---------------- 服务状态 ---------------- */
  var SVC_LABEL = { vnc: '微信', novnc: 'noVNC', rdp: 'RDP', api: '面板', heart: '心跳', caddy: 'Caddy', ddns: 'DDNS', memotrace: '留痕' };
  function svcRunning(s) { if (s == null) return false; if (typeof s === 'object') return !!s.running; return !!s; }

  function renderServices(st) {
    var grid = $('svcGrid'); if (!grid) return;
    if (!st) { grid.innerHTML = '<div class="empty-hint">暂无数据</div>'; return; }
    var keys = ['vnc', 'novnc', 'rdp', 'api', 'heart', 'caddy', 'ddns', 'memotrace'];
    var items = keys.map(function (k) {
      var s = st[k]; var on = svcRunning(s); var extra = '';
      if (k === 'memotrace' && s && s.running) extra = s.mt_xwechat ? (s.mt_decrypted ? '·已解密' : '·待解密') : (s.mt_msg_count ? '·' + (s.mt_msg_count | 0) + '条' : '');
      if (k === 'vnc' && s && s.running && s.uptime) extra = '·' + s.uptime;
      return '<div class="svc-box ' + (on ? 'on' : 'off') + '" data-k="' + k + '" title="' + (SVC_LABEL[k] || k) + ' · 点击管理">' +
        '<span class="dot ' + (on ? 'on' : 'off') + '"></span>' +
        '<span class="sn">' + (SVC_LABEL[k] || k) + '</span></div>';
    });
    grid.innerHTML = items.join('');
    var onCnt = keys.filter(function (k) { return svcRunning(st[k]); }).length;
    setText('svcCount', onCnt + '/' + keys.length + ' 在线');
    renderAlert(st, onCnt);
  }

  function renderAlert(st, onCnt) {
    var bar = $('alertBar'), txt = $('alertText'); if (!bar) return;
    var critical = [];
    if (st && !svcRunning(st.vnc)) critical.push('微信');
    if (st && !svcRunning(st.api)) critical.push('配置面板');
    if (st && st.memotrace && !svcRunning(st.memotrace)) critical.push('留痕');
    if (st && !svcRunning(st.caddy)) critical.push('Caddy');
    if (critical.length) { txt.textContent = '关键服务离线：' + critical.join(' / '); bar.style.display = 'flex'; }
    else bar.style.display = 'none';
  }

  /* ---------------- 告警时间线（新增） ---------------- */
  // 事件类型 -> emoji + 中文标签
  var EVT_META = {
    wechat_offline: { icon: '📴', name: '微信掉线', sev: 'crit' },
    wechat_restarted: { icon: '🔄', name: '自动重启', sev: 'warn' },
    cpu_high: { icon: '🔥', name: 'CPU 告警', sev: 'warn' },
    memory_high: { icon: '💧', name: '内存告警', sev: 'warn' },
    disk_high: { icon: '💾', name: '磁盘告警', sev: 'warn' },
    ssl_expiring: { icon: '🔒', name: 'SSL 到期', sev: 'warn' },
    password_changed: { icon: '🔑', name: '密码修改', sev: 'info' },
    openclaw_model_changed: { icon: '🦞', name: 'AI 模型', sev: 'info' },
    memotrace_decrypted: { icon: '🔓', name: '留痕解密', sev: 'info' },
    backup_done: { icon: '📦', name: '备份完成', sev: 'info' },
    backup_uploaded: { icon: '☁️', name: '网盘上传完成', sev: 'info' },
    backup_failed: { icon: '❌', name: '备份失败', sev: 'crit' },
    config_saved: { icon: '💾', name: '配置已保存', sev: 'info' },
    test: { icon: '🧪', name: '测试', sev: 'info' }
  };
  function evtMeta(id) { return EVT_META[id] || { icon: '🔔', name: id || '事件', sev: 'info' }; }

  function renderTimeline(data) {
    var box = $('alertTimeline'); if (!box) return;
    var items = (data && data.items) || [];
    lastAlerts = items;
    if (!items.length) {
      box.innerHTML = '<div class="empty-hint">最近无告警事件</div>';
      setText('alertTimelineCount', '0 条');
      return;
    }
    var html = items.map(function (it, idx) {
      var meta = evtMeta(it.id);
      var sevClass = meta.sev === 'crit' ? 'crit' : (meta.sev === 'warn' ? 'warn' : 'info');
      var testClass = it.is_test ? ' is-test' : '';
      var title = it.title || meta.name;
      // 去掉标题里的 emoji 前缀，保留可读文本
      var cleanTitle = title.replace(/^[\s\u2190-\u2BFF]+/, '').trim() || meta.name;
      return '<div class="tl-item ' + sevClass + testClass + '">' +
        '<div class="tl-rail"><span class="tl-ico">' + meta.icon + '</span>' +
        (idx < items.length - 1 ? '<span class="tl-line"></span>' : '') + '</div>' +
        '<div class="tl-body"><div class="tl-title">' + cleanTitle +
        (it.is_test ? '<span class="tl-test">测试</span>' : '') + '</div>' +
        '<div class="tl-meta"><span class="tl-name">' + meta.name + '</span>' +
        '<span class="tl-time" title="' + (it.time || '') + '">' + relTime(it.ts) + '</span></div></div></div>';
    }).join('');
    box.innerHTML = html;
    setText('alertTimelineCount', items.length + ' 条');
  }

  function renderAlertKpi() {
    // 24 小时内的告警计数
    var cutoff = Math.floor(Date.now() / 1000) - 86400;
    var recent = lastAlerts.filter(function (a) { return (+a.ts || 0) >= cutoff && !a.is_test; });
    set('k-alert', recent.length);
    set('k-alert-sub', recent.length ? '24 小时内' : '近期无告警');
    var dot = $('k-alert-dot');
    if (dot) {
      var hasCrit = recent.some(function (a) { return evtMeta(a.id).sev === 'crit'; });
      dot.className = 'kpi-dot ' + (recent.length ? (hasCrit ? 'off' : 'warn') : 'on');
    }
  }

  /* ---------------- 留痕总览（新增） + ClawBot 合并卡 ---------------- */
  function renderAiCard(st, mtOverview, claw) {
    // 卡片标题与状态：优先留痕，留痕不可用时退回 AI
    var mtRunning = st && st.memotrace && svcRunning(st.memotrace);
    var clawOn = claw && claw.gateway_running;
    var titleEl = $('aiCardTitle'), statusEl = $('aiStatus');
    var mtBox = $('mtSummary'), top5Title = document.querySelector('.mt-top5-title');
    var top5El = $('c-mt-top5'), clawRow = $('clawRow');
    var card = $('aiCard');

    if (mtRunning) {
      if (titleEl) titleEl.textContent = '留痕总览';
      // 概览数据：memotrace_overview 提供 total_messages / rank；
      // 联系人 / 群聊数从 /api/status 的扩展字段取（overview 不含这两项）
      var msg = 0, contact = 0, group = 0, top5 = [];
      if (mtOverview && !mtOverview.error) {
        msg = +mtOverview.total_messages || 0;
        var rank = mtOverview.rank || {};
        var nm = rank.names || [], vv = rank.vals || [];
        for (var i = 0; i < Math.min(nm.length, vv.length, 5); i++) {
          top5.push({ name: nm[i], count: vv[i] });
        }
      }
      if (st && st.memotrace) {
        if (!msg) msg = +st.memotrace.mt_msg_count || 0;
        contact = +st.memotrace.mt_contact_count || 0;
        group = +st.memotrace.mt_group_count || 0;
      }
      set('mt-msg', msg ? msg.toLocaleString() : '—');
      set('mt-contact', contact ? contact.toLocaleString() : '—');
      set('mt-group', group ? group.toLocaleString() : '—');
      if (statusEl) { statusEl.textContent = '留痕在线'; statusEl.className = 'card-tag green'; }
      if (mtBox) mtBox.style.display = '';
      if (top5Title) top5Title.style.display = '';
      if (top5El) top5El.style.display = '';
      // TOP5 渲染：优先 echarts 横条图；echarts 未就绪时降级为纯 HTML 进度条，
      // 避免 safeDraw 因 window.echarts 暂不可用时静默 return 导致 TOP5 永远空白。
      var el = $('c-mt-top5');
      if (top5 && top5.length) {
        if (window.echarts) {
          safeDraw('c-mt-top5', function (ch) { renderMtTop5(ch, top5); });
        } else {
          renderMtTop5Html(el, top5);
        }
      } else {
        if (el) el.innerHTML = '<div class="empty-hint" style="min-height:60px;padding:8px">暂无 TOP5 数据</div>';
      }
      // 留痕在线时隐藏 ClawBot 行（避免卡片过长）
      if (clawRow) clawRow.style.display = 'none';
      if (card) card.setAttribute('onclick', "openDetail('memotrace')");
      return;
    }

    // 留痕不可用：退化为 ClawBot 卡
    if (titleEl) titleEl.textContent = '微信 ClawBot';
    if (mtBox) mtBox.style.display = 'none';
    if (top5Title) top5Title.style.display = 'none';
    if (top5El) top5El.style.display = 'none';
    if (clawRow) clawRow.style.display = '';
    if (card) card.setAttribute('onclick', "openDetail('openclaw')");
    if (claw) {
      set('c-gw', claw.gateway_running ? '运行中' : '已停止');
      set('c-bound', claw.wechat_bound ? '已绑定' : '未绑定');
      set('c-model', claw.default_model || '未配置');
      if (statusEl) {
        if (clawOn) { statusEl.textContent = '在线'; statusEl.className = 'card-tag green'; }
        else { statusEl.textContent = claw.installed ? '离线' : '未安装'; statusEl.className = 'card-tag'; }
      }
    } else if (statusEl) {
      statusEl.textContent = '—'; statusEl.className = 'card-tag';
    }
  }

  /* ---------------- 通知渠道 ---------------- */
  var CH_NAME = { openclaw: 'ClawBot', email: '邮件', wechat: '微信', qywx: '企业微信', iyuu: 'IYUU', dingtalk: '钉钉', telegram: 'Telegram', webhook: 'Webhook', bark: 'Bark', serverchan: 'Server酱', pushplus: 'PushPlus', feishu: '飞书', discord: 'Discord', smsbao: '短信宝' };
  var CH_ICON = { openclaw: '🦞', email: '✉', wechat: '💬', qywx: '🏢', iyuu: '🌱', dingtalk: '🔔', telegram: '✈', webhook: '🔗', bark: '🍎', serverchan: '📢', pushplus: '📣', feishu: '🐦', discord: '🎮', smsbao: '📱' };

  function renderChannels(data) {
    var grid = $('chGrid'); if (!grid) return;
    var list = [];
    if (data && typeof data === 'object') {
      Object.keys(data).forEach(function (id) {
        var c = data[id] || {};
        list.push({ id: id, name: c.name || CH_NAME[id] || id, enabled: !!c.enabled, icon: CH_ICON[id] || '🔔' });
      });
    }
    if (!list.length) { grid.innerHTML = '<div class="empty-hint">未配置通知渠道</div>'; setText('chCount', '0 个'); return; }
    list.sort(function (a, b) { return (b.enabled ? 1 : 0) - (a.enabled ? 1 : 0); });
    grid.innerHTML = list.map(function (c) {
      return '<div class="ch-item ' + (c.enabled ? 'on' : '') + '" data-id="' + c.id + '" title="' + c.name + '">' +
        '<span class="ico">' + c.icon + '</span>' +
        '<div><div class="nm">' + c.name + '</div>' +
        '<div class="st">' + (c.enabled ? '已启用' : '已停用') + '</div></div></div>';
    }).join('');
    var onCnt = list.filter(function (c) { return c.enabled; }).length;
    setText('chCount', onCnt + '/' + list.length + ' 启用');
  }

  /* ---------------- 备份状态（新增） ---------------- */
  function renderBackup(cfgList, chatList) {
    function pick(list) { return (list && list.length) ? list[0] : null; }
    var cfg = pick(cfgList), chat = pick(chatList);
    set('bk-cfg-cnt', cfgList && cfgList.length ? (cfgList.length + ' 个') : '0 个');
    set('bk-chat-cnt', chatList && chatList.length ? (chatList.length + ' 个') : '0 个');
    if (cfg) {
      set('bk-cfg-time', cfg.time || '—');
      set('bk-cfg-size', cfg.size_str || (cfg.size ? fmtSize(cfg.size) : '—'));
    } else {
      set('bk-cfg-time', '尚未备份'); set('bk-cfg-size', '—');
    }
    if (chat) {
      set('bk-chat-time', chat.time || '—');
      set('bk-chat-size', chat.size_str || (chat.size ? fmtSize(chat.size) : '—'));
    } else {
      set('bk-chat-time', '尚未备份'); set('bk-chat-size', '—');
    }
    var tag = $('backupTag');
    if (tag) {
      var hasAny = cfg || chat;
      if (hasAny) { tag.textContent = '已备份'; tag.className = 'card-tag green'; }
      else { tag.textContent = '未备份'; tag.className = 'card-tag red'; }
    }
  }

  /* ---------------- 主题监听 ---------------- */
  function watchTheme() {
    var lastKey = themeKey();
    var obs = new MutationObserver(debounce(function () {
      if (themeKey() !== lastKey) {
        lastKey = themeKey();
        redrawAll();
        // sparkline 重绘（颜色随主题变）
        if (lastMonitor) {
          drawSpark('k-cpu-spark', localHist.map(function (p) { return +p.cpu || 0; }), thresholdColor(lastMonitor.cpu, 80, 90));
          drawSpark('k-mem-spark', localHist.map(function (p) { return +p.mem || 0; }), thresholdColor(lastMonitor.mem, 80, 90));
          drawSpark('k-disk-spark', localHist.map(function (p) { return +p.disk || 0; }), thresholdColor(lastMonitor.disk, 80, 90));
        }
        // TOP5 主题重绘：仅 resize 不会更新 axisLabel 颜色，必须重新 setOption
        var mtTop5 = $('c-mt-top5');
        var nmArr = (lastMtOverview && lastMtOverview.rank) ? (lastMtOverview.rank.names || []) : [];
        var vvArr = (lastMtOverview && lastMtOverview.rank) ? (lastMtOverview.rank.vals || []) : [];
        if (mtTop5 && nmArr.length && vvArr.length) {
          safeDraw('c-mt-top5', function (ch) {
            var tp = [];
            for (var i = 0; i < Math.min(nmArr.length, vvArr.length, 5); i++) tp.push({ name: nmArr[i], count: vvArr[i] });
            renderMtTop5(ch, tp);
          });
        } else if (charts['c-mt-top5']) charts['c-mt-top5'].resize();
      }
    }, 120));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  }

  /* ---------------- 主刷新（快：资源/服务/网络/AI/渠道） ---------------- */
  function pushLocal(m) {
    if (!m) return;
    var nt = m.net_traffic || {};
    localHist.push({ t: nowLabel(), cpu: +m.cpu || 0, mem: +m.mem || 0, disk: +m.disk || 0, 'in': +nt.bytes_in || 0, out: +nt.bytes_out || 0 });
    if (localHist.length > MAX_LOCAL) localHist.shift();
  }

  // 统一数据源：所有状态读取型数据一次拉取 /api/dashboard_snapshot（数据库为主、JSON为辅），
  // 再分发给原渲染函数，避免各页面散调多个接口。
  function loadSnapshot() {
    getJSON('/api/dashboard_snapshot', function (snap) {
      if (!snap) return;
      var sys = snap.system || {};
      var svc = snap.services || {};
      var mt = snap.memotrace || {};
      var claw = snap.openclaw || {};
      var notify = snap.notify || {};
      var backup = snap.backup || {};
      var net = snap.network || {};

      // 系统资源
      lastMonitor = sys;
      renderRes(sys); renderSysInfo(sys.system_info);
      pushLocal(sys);
      renderKpi(sys, svc);

      // 服务状态
      lastStatus = svc;
      renderServices(svc);

      // 留痕 / AI 卡片
      lastMtOverview = mt.overview || {};
      lastClaw = claw;
      renderAiCard(svc, lastMtOverview, claw);

      // Memos 笔记卡片（内部 60s 节流，避免高频打 Memos API）
      renderMemosStats();

      // 应用磁盘：apps_disk 为纯数组，包装成 renderAppDisk 期望的 {apps,total_bytes}
      var appArr = sys.apps_disk || [];
      var appDisk = {
        apps: appArr,
        total_bytes: appArr.reduce(function (s, a) { return s + (a.bytes || 0); }, 0)
      };
      lastAppDisk = appDisk;
      renderAppDisk(appDisk, sys);

      // 网络 / 域名
      lastNetInfo = net; renderNetInfo(net);

      // 通知渠道
      lastChannels = notify.channels || {}; renderChannels(lastChannels);

      // 告警时间线 + 备份
      renderTimeline(notify.queue || []);
      renderAlertKpi();
      lastBackupCfg = backup.list || [];
      lastBackupChat = backup.chat_list || [];
      renderBackup(lastBackupCfg, lastBackupChat);

      redrawAll();
    });
  }

  // 兼容旧调用名（admin.js 二级页初始化可能引用）
  function refresh() { loadSnapshot(); }
  function refreshSlow() { loadSnapshot(); }
  function refreshSlower() { loadSnapshot(); }

  var lastClaw = null, lastMtOverview = null;
  var lastChannels = null, lastBackupCfg = [], lastBackupChat = [];
  var lastNetInfo = {};
  var lastAppDisk = [];

  /* ---------------- 详情抽屉（点击卡片弹出，不离开仪表盘） ---------------- */
  var DETAIL_TITLE = {
    services: '服务状态详情', resource: '系统资源详情', diskapp: '应用磁盘占用详情',
    alerts: '告警时间线', sysinfo: '系统基础信息', netinfo: '域名 & 网络',
    memotrace: '留痕总览', openclaw: '微信 ClawBot 详情', channels: '通知渠道详情',
    backup: '备份状态详情', net: '网络流量详情', trend: '资源趋势详情'
  };
  var detailBound = false;
  function bindDetail() {
    if (detailBound) return; detailBound = true;
    var mask = $('detailMask'), close = $('detailClose');
    if (mask) mask.addEventListener('click', function (e) { if (e.target === mask) closeDetail(); });
    if (close) close.addEventListener('click', closeDetail);
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeDetail(); });
  }
  /* ---------------- 服务操作模态框 ---------------- */
  var svcModalBound = false;
  var _curSvcKey = null;
  function bindSvcModal() {
    if (svcModalBound) return; svcModalBound = true;
    var grid = $('svcGrid'), mask = $('svcMask'), close = $('svcClose');
    if (grid) grid.addEventListener('click', function (e) {
      var box = e.target && e.target.closest ? e.target.closest('.svc-box') : null;
      if (box) {
        // 阻止冒泡：点击小卡片只弹服务操作模态框，不再触发外层卡片的服务状态详情
        if (e.stopPropagation) e.stopPropagation();
        openSvcModal(box.getAttribute('data-k') || '');
      }
    });
    if (mask) mask.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('.svc-btn') : null;
      if (btn && _curSvcKey) { runSvcAction(_curSvcKey, btn.getAttribute('data-act') || ''); return; }
      if (e.target === mask) closeSvcModal();
    });
    if (close) close.addEventListener('click', closeSvcModal);
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      var m = $('svcMask');
      if (m && m.style.display !== 'none') closeSvcModal();
    });
  }
  function openSvcModal(k) {
    if (!k) return;
    _curSvcKey = k;
    var mask = $('svcMask'), title = $('svcTitle'), state = $('svcState'), out = $('svcOut');
    if (!mask) return;
    if (title) title.textContent = SVC_LABEL[k] || k;
    var st = (lastStatus && lastStatus[k]) || {};
    if (state) {
      var on = svcRunning(st);
      state.textContent = on ? '运行中' : '已停止';
      state.className = 'svc-state ' + (on ? 'on' : 'off');
    }
    if (out) out.textContent = '加载中…';
    mask.style.display = 'flex';
    document.body.style.overflow = 'hidden';
    runSvcAction(k, 'detail');
  }
  function closeSvcModal() {
    var mask = $('svcMask');
    if (mask) mask.style.display = 'none';
    document.body.style.overflow = '';
    _curSvcKey = null;
  }
  /* ---------------- 通知渠道详情模态框 ---------------- */
  var chanModalBound = false;
  var _curChanId = null;
  // 渠道配置字段 key → 中文标签（未知 key 原样显示）
  var CH_FIELD_LABEL = {
    provider: '邮箱服务商', smtp_host: 'SMTP 服务器', smtp_port: 'SMTP 端口',
    smtp_user: '发送邮箱账号', smtp_pass: 'SMTP 密码/授权码', to_email: '接收通知邮箱',
    token: 'Token', sendkey: 'SendKey', api_key: 'API Key', secret: 'Secret',
    password: '密码', app_id: 'AppID', client_secret: 'Client Secret',
    bot_token: 'Bot Token', user: '账号', phone: '手机号', webhook_url: 'Webhook URL',
    channel_id: '频道/群 ID', url: 'URL', method: '请求方法', headers: 'Headers',
    body_template: '请求体模板', key: 'Key', group_id: '群组 ID', chat_id: '会话 ID'
  };
  // 命中即视为敏感字段，值打码显示
  var CH_SECRET_RE = /pass|secret|token|api[_-]?key|sendkey|password|app_id|bot_token|auth/i;
  function _chanLabel(k) { return CH_FIELD_LABEL[k] || k; }
  function _chanMaskVal(k, v) {
    var s = String(v == null ? '' : v);
    if (!s) return '<span class="chan-unset">未设置</span>';
    if (CH_SECRET_RE.test(k)) {
      return s.length > 8 ? _resEsc(s.slice(0, 4) + '****' + s.slice(-4)) : '****';
    }
    return _resEsc(s);
  }
  function _chanCfgRows(cfg) {
    if (!cfg || !Object.keys(cfg).length) return '<div class="dp-empty">该渠道尚未配置参数，点击下方「打开通知配置」前往设置。</div>';
    var keys = Object.keys(cfg);
    return '<div class="res-tbl-wrap"><table class="res-tbl"><thead><tr><th>配置项</th><th>值</th></tr></thead><tbody>' +
      keys.map(function (k) {
        return '<tr><td>' + _resEsc(_chanLabel(k)) + '</td><td>' + _chanMaskVal(k, cfg[k]) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }
  function bindChanModal() {
    if (chanModalBound) return; chanModalBound = true;
    var grid = $('chGrid'), mask = $('chanMask'), close = $('chanClose');
    if (grid) grid.addEventListener('click', function (e) {
      var it = e.target && e.target.closest ? e.target.closest('.ch-item') : null;
      if (it) {
        // 阻止冒泡：点击渠道小卡片只弹渠道详情，不触发外层卡片的通知渠道详情抽屉
        if (e.stopPropagation) e.stopPropagation();
        openChanModal(it.getAttribute('data-id') || '');
      }
    });
    if (mask) mask.addEventListener('click', function (e) {
      if (e.target === mask) closeChanModal();
    });
    if (close) close.addEventListener('click', closeChanModal);
    var goto = $('chanGoto');
    if (goto) goto.addEventListener('click', function () {
      closeChanModal();
      try { history.replaceState(null, '', '/services#notify'); } catch (e) {}
      if (typeof window.switchSection === 'function') window.switchSection('services');
      else location.href = '/services#notify';
    });
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      var m = $('chanMask');
      if (m && m.style.display !== 'none') closeChanModal();
    });
  }
  function openChanModal(id) {
    if (!id) return;
    _curChanId = id;
    var mask = $('chanMask'), title = $('chanTitle'), state = $('chanState'), body = $('chanBody');
    if (!mask) return;
    var c = (lastChannels && lastChannels[id]) || {};
    if (title) title.textContent = (CH_NAME[id] || c.name || id) + '（' + id + '）';
    if (state) {
      state.textContent = c.enabled ? '已启用' : '已停用';
      state.className = 'svc-state ' + (c.enabled ? 'on' : 'off');
    }
    if (body) body.innerHTML = _chanCfgRows(c.config);
    mask.style.display = 'flex';
    document.body.style.overflow = 'hidden';
  }
  function closeChanModal() {
    var mask = $('chanMask');
    if (mask) mask.style.display = 'none';
    document.body.style.overflow = '';
    _curChanId = null;
  }
  // 卡片 key → 后端动作后缀映射："微信"卡片(vnc)操作的是微信进程(wechat)，
  // 而不是 VNC 服务(wechat-vnc)；其余卡片 key 与动作后缀一致
  var SVC_ACT_KEY = { vnc: 'wechat' };
  function runSvcAction(k, act) {
    if (!k || !act) return;
    var ak = SVC_ACT_KEY[k] || k;
    var out = $('svcOut');
    if (out) out.textContent = '执行中…';
    var btns = document.querySelectorAll('#svcMask .svc-btn');
    for (var i = 0; i < btns.length; i++) btns[i].disabled = true;
    fetch('/api/action?action=svc_' + act + '_' + ak + '&t=' + Date.now(), { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        for (var i = 0; i < btns.length; i++) btns[i].disabled = false;
        if (d && d.need_login) { window.location.href = '/login'; return; }
        var txt = (d && (d.output || d.msg)) || '无输出';
        txt = String(txt).replace(/\x1b\[[0-9;]*m/g, '');
        if (out) out.textContent = txt;
        refresh();
      })
      .catch(function (e) {
        for (var i = 0; i < btns.length; i++) btns[i].disabled = false;
        if (out) out.textContent = '请求失败: ' + e;
      });
  }

  var _uptimeTimer = null;
  function _startUptimeTimer() {
    if (_uptimeTimer) return;
    _uptimeTimer = setInterval(function () {
      var el = $('dp-uptime');
      if (!el) { _stopUptimeTimer(); return; }
      var m = lastMonitor || {};
      var sec = uptimeFrom(m);
      var dv = el.querySelector('.dv');
      if (dv && sec != null) dv.textContent = fmtUptime(sec);
    }, 1000);
  }
  function _stopUptimeTimer() {
    if (_uptimeTimer) { clearInterval(_uptimeTimer); _uptimeTimer = null; }
  }
  // 运行时长秒表：用本地时钟每秒刷新，保证“系统资源概览/系统基础信息”的
  // 运行时长秒数实时走动（不依赖 5s 轮询的快照刷新）
  var _uptimeTicker = null;
  function _startUptimeTicker() {
    if (_uptimeTicker) return;
    _uptimeTicker = setInterval(function () {
      var m = lastMonitor || {};
      if (!m.boot_time) return;
      var sec = Math.max(0, Math.floor(Date.now() / 1000) - (+m.boot_time || 0));
      var txt = fmtUptime(sec);
      var ru = $('r-uptime'); if (ru) ru.textContent = txt;
      var iu = $('i-uptime'); if (iu) iu.textContent = txt;
    }, 1000);
  }
  function openDetail(type) {
    bindDetail();
    var title = $('detailTitle'), body = $('detailBody'), mask = $('detailMask');
    if (!body || !mask) return;
    if (title) title.textContent = DETAIL_TITLE[type] || '详情';
    body.innerHTML = renderDetail(type) || '<div class="dp-empty">暂无数据</div>';
    mask.style.display = 'flex';
    document.body.style.overflow = 'hidden';
    if (type === 'resource' || type === 'sysinfo') _startUptimeTimer();
  }
  function closeDetail() {
    _stopUptimeTimer();
    var mask = $('detailMask');
    if (mask) mask.style.display = 'none';
    document.body.style.overflow = '';
  }

  /* ---------------- 系统资源概览：各格子点击详情 ---------------- */
  var RES_CELL_TITLE = { cpu: 'CPU 详情', mem: '内存详情', disk: '磁盘详情', load: '负载详情', uptime: '运行时长', proc: '进程管理' };
  function _resEsc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  // 打开资源格子详情（阻止冒泡：res-cell 位于可点击卡片内，避免触发卡片整体详情）
  function openResCell(type, ev) {
    if (ev && ev.stopPropagation) ev.stopPropagation();
    if (ev && ev.preventDefault) ev.preventDefault();
    bindDetail();
    var title = $('detailTitle'), body = $('detailBody'), mask = $('detailMask');
    if (!body || !mask) return;
    if (title) title.textContent = RES_CELL_TITLE[type] || '资源详情';
    mask.style.display = 'flex';
    document.body.style.overflow = 'hidden';
    _bindProcPane();
    if (type === 'uptime') _startUptimeTimer();
    renderResPane(type);
  }
  function renderResPane(type) {
    var body = $('detailBody'); if (!body) return;
    var m = lastMonitor || {}, si = m.system_info || {};
    if (type === 'cpu' || type === 'load') {
      var rows = [
        { k: 'CPU 使用率', v: pct(m.cpu) + (m.cpu_cores ? '（' + m.cpu_cores + ' 核）' : '') },
        { k: 'CPU 型号', v: si.cpu_model || '—' },
        { k: '负载 (1/5/15)', v: m.load || '—' },
        { k: '进程数', v: m.process_count != null ? m.process_count : '—' }
      ];
      if (type === 'load') rows.push({ k: '运行时长', v: uptimeFrom(m) != null ? fmtUptime(uptimeFrom(m)) : '—', id: 'dp-uptime' });
      body.innerHTML = secTitle(type === 'cpu' ? 'CPU 信息' : '系统负载') + dpRows(rows);
      return;
    }
    if (type === 'uptime') {
      body.innerHTML = secTitle('系统运行时长') + dpRows([
        { k: '运行时长', v: uptimeFrom(m) != null ? fmtUptime(uptimeFrom(m)) : '—', id: 'dp-uptime' },
        { k: '主机名', v: si.hostname || '—' },
        { k: '操作系统', v: si.os || '—' },
        { k: '内核版本', v: si.kernel || '—' },
        { k: '架构', v: si.arch || '—' },
        { k: 'CPU 型号', v: si.cpu_model || '—' },
        { k: '进程数', v: m.process_count != null ? m.process_count : '—' }
      ]);
      return;
    }
    if (type === 'mem') { _loadMemPane(body); return; }
    if (type === 'disk') { _loadDiskPane(body); return; }
    if (type === 'proc') { _loadProcPane(body); return; }
    body.innerHTML = '<div class="dp-empty">未知类型</div>';
  }
  function _loadMemPane(body) {
    body.innerHTML = '<div class="dp-empty">加载中…</div>';
    getJSON('/api/monitor/mem_detail?t=' + Date.now(), function (d) {
      if (!body) return;
      if (!d || d.need_login) { if (d && d.need_login) { window.location.href = '/login'; return; } body.innerHTML = '<div class="dp-empty">加载失败</div>'; return; }
      var html = secTitle('内存分布') + dpRows([
        { k: '总内存', v: d.total || '—' }, { k: '已用', v: d.used || '—' },
        { k: '空闲', v: d.free || '—' }, { k: '共享', v: d.shared || '—' },
        { k: '缓存/Buffer', v: d.buff_cache || '—' }, { k: '可用', v: d.available || '—' },
        { k: 'Swap 总量', v: d.swap_total || '—' }, { k: 'Swap 已用', v: d.swap_used || '—' },
        { k: 'Swap 空闲', v: d.swap_free || '—' }
      ]);
      var tp = d.top_processes || [];
      if (tp.length) {
        html += secTitle('内存占用 Top ' + tp.length) +
          '<div class="res-tbl-wrap"><table class="res-tbl"><thead><tr>' +
          '<th>PID</th><th>名称</th><th>用户</th><th>CPU%</th><th>MEM%</th><th>命令</th>' +
          '</tr></thead><tbody>' + tp.map(function (p) {
            return '<tr><td>' + (p.pid != null ? p.pid : '—') + '</td><td>' + _resEsc(p.name) + '</td><td>' + _resEsc(p.user) + '</td>' +
              '<td>' + p.cpu + '</td><td>' + p.mem + '</td><td class="cmd" title="' + _resEsc(p.command) + '">' + _resEsc(p.command) + '</td></tr>';
          }).join('') + '</tbody></table></div>';
      }
      if (d.mem_detail) html += secTitle('free -h 原始输出') + '<pre class="dp-pre">' + _resEsc(d.mem_detail) + '</pre>';
      body.innerHTML = html;
    });
  }
  function _loadDiskPane(body) {
    body.innerHTML = '<div class="dp-empty">加载中…</div>';
    getJSON('/api/monitor/disk_detail?t=' + Date.now(), function (d) {
      if (!body) return;
      if (!d || d.need_login) { if (d && d.need_login) { window.location.href = '/login'; return; } body.innerHTML = '<div class="dp-empty">加载失败</div>'; return; }
      var ps = d.partitions || [];
      var rows = ps.map(function (p) {
        var pctv = (+p.use_pct || 0);
        var cls = pctv >= 90 ? 'danger' : (pctv >= 75 ? 'hot' : '');
        var bar = '<div class="res-bar"><div class="res-bar-fill' + (cls ? ' ' + cls : '') + '" style="width:' + Math.min(100, pctv) + '%"></div></div>';
        return '<tr><td>' + _resEsc(p.filesystem) + '</td><td>' + _resEsc(p.size) + '</td><td>' + _resEsc(p.used) + '</td>' +
          '<td>' + _resEsc(p.avail) + '</td><td>' + pctv + '%</td><td>' + _resEsc(p.mount) + '</td><td class="bar">' + bar + '</td></tr>';
      }).join('');
      var html = secTitle('分区使用（' + ps.length + ' 个挂载点）') +
        '<div class="res-tbl-wrap"><table class="res-tbl"><thead><tr>' +
        '<th>文件系统</th><th>容量</th><th>已用</th><th>可用</th><th>使用率</th><th>挂载点</th><th style="min-width:90px">占用</th>' +
        '</tr></thead><tbody>' + (rows || '<tr><td colspan="7">无分区数据</td></tr>') + '</tbody></table></div>';
      if (d.disk_detail) html += secTitle('df -h 原始输出') + '<pre class="dp-pre">' + _resEsc(d.disk_detail) + '</pre>';
      body.innerHTML = html;
    });
  }
  /* ---- 进程管理 ---- */
  var _procState = { page: 1, per_page: 50, sort_by: 'cpu', sort_dir: 'desc', search: '' };
  function _loadProcPane(body) {
    var q = '/api/monitor/processes?page=' + _procState.page + '&per_page=' + _procState.per_page +
      '&sort_by=' + _procState.sort_by + '&sort_dir=' + _procState.sort_dir +
      '&search=' + encodeURIComponent(_procState.search || '') + '&t=' + Date.now();
    body.innerHTML = '<div class="dp-empty">加载中…</div>';
    getJSON(q, function (d) {
      if (!body) return;
      if (!d || d.need_login) { if (d && d.need_login) { window.location.href = '/login'; return; } body.innerHTML = '<div class="dp-empty">加载失败</div>'; return; }
      var procs = d.processes || [], total = +d.total || 0;
      var pages = Math.max(1, Math.ceil(total / _procState.per_page));
      var hdr = function (field, label) {
        var arrow = _procState.sort_by === field ? (_procState.sort_dir === 'desc' ? ' ▼' : ' ▲') : '';
        return '<th data-act="sort" data-field="' + field + '" title="点击排序">' + label + arrow + '</th>';
      };
      var rows = procs.map(function (p) {
        return '<tr><td>' + p.pid + '</td><td>' + _resEsc(p.name) + '</td><td>' + _resEsc(p.user) + '</td>' +
          '<td>' + p.cpu + '</td><td>' + p.mem + '</td><td>' + _resEsc(p.stat) + '</td><td>' + _resEsc(p.start) + '</td>' +
          '<td class="cmd" title="' + _resEsc(p.cmd) + '">' + _resEsc(p.cmd) + '</td>' +
          '<td><button class="res-kill" data-act="kill" data-pid="' + p.pid + '" data-name="' + _resEsc(p.name) + '" title="结束进程 PID=' + p.pid + '">结束</button></td></tr>';
      }).join('');
      var nav = '<div class="res-nav">' +
        '<span class="res-info">共 ' + total + ' 个进程 · 第 ' + _procState.page + '/' + pages + ' 页</span>' +
        '<span class="res-nav-btns">' +
        '<button data-act="page" data-page="1"' + (_procState.page <= 1 ? ' disabled' : '') + ' title="首页">«</button>' +
        '<button data-act="page" data-page="' + (_procState.page - 1) + '"' + (_procState.page <= 1 ? ' disabled' : '') + ' title="上一页">‹</button>' +
        '<button data-act="page" data-page="' + (_procState.page + 1) + '"' + (_procState.page >= pages ? ' disabled' : '') + ' title="下一页">›</button>' +
        '<button data-act="page" data-page="' + pages + '"' + (_procState.page >= pages ? ' disabled' : '') + ' title="末页">»</button>' +
        '</span></div>';
      var tools = '<div class="res-tools">' +
        '<input id="procSearch" class="res-search" type="text" placeholder="搜索 名称 / 用户 / 命令 / PID" value="' + _resEsc(_procState.search) + '">' +
        '<button class="res-refresh" data-act="reload" title="刷新进程列表">刷新</button></div>';
      body.innerHTML = secTitle('进程列表') + tools + nav +
        '<div class="res-tbl-wrap"><table class="res-tbl"><thead><tr>' +
        hdr('pid', 'PID') + hdr('name', '名称') + hdr('user', '用户') + hdr('cpu', 'CPU%') + hdr('mem', 'MEM%') +
        '<th>状态</th><th>启动</th><th>命令</th><th>操作</th>' +
        '</tr></thead><tbody>' + (rows || '<tr><td colspan="9" class="res-empty">无匹配进程</td></tr>') + '</tbody></table></div>';
    });
  }
  var _procPaneBound = false;
  function _bindProcPane() {
    if (_procPaneBound) return; _procPaneBound = true;
    var body = $('detailBody');
    if (!body) return;
    body.addEventListener('click', function (e) {
      var t = e.target && e.target.closest ? e.target.closest('[data-act]') : null;
      if (!t) return;
      var act = t.getAttribute('data-act');
      if (act === 'sort') {
        var f = t.getAttribute('data-field');
        if (_procState.sort_by === f) _procState.sort_dir = (_procState.sort_dir === 'desc' ? 'asc' : 'desc');
        else { _procState.sort_by = f; _procState.sort_dir = 'desc'; }
        _loadProcPane($('detailBody'));
      } else if (act === 'page') {
        _procState.page = Math.max(1, parseInt(t.getAttribute('data-page'), 10) || 1);
        _loadProcPane($('detailBody'));
      } else if (act === 'reload') {
        _loadProcPane($('detailBody'));
      } else if (act === 'kill') {
        var pid = t.getAttribute('data-pid');
        var nm = t.getAttribute('data-name');
        if (!pid || !window.confirm('确认结束进程 PID=' + pid + '（' + (nm || '') + '）？\n该操作不可撤销。')) return;
        _killProc(pid);
      }
    });
    body.addEventListener('input', function (e) {
      if (e.target && e.target.id === 'procSearch') {
        _procState.search = e.target.value;
        _procState.page = 1;
        _debouncedProcReload();
      }
    });
  }
  var _debouncedProcReload = debounce(function () { _loadProcPane($('detailBody')); }, 350);
  function _killProc(pid) {
    var body = $('detailBody');
    if (body) body.innerHTML = '<div class="dp-empty">正在结束进程 PID=' + pid + '…</div>';
    fetch('/api/monitor/process/kill', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pid: pid, sig: '15' }),
      cache: 'no-store'
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d && d.need_login) { window.location.href = '/login'; return; }
      if (body) body.innerHTML = '<div class="dp-empty">' + _resEsc((d && d.msg) || (d && d.success ? '已结束' : '操作失败')) + '</div>';
      setTimeout(function () { _loadProcPane($('detailBody')); }, 600);
    }).catch(function (e) {
      if (body) body.innerHTML = '<div class="dp-empty">请求失败: ' + _resEsc(e) + '</div>';
    });
  }

  function dpRows(pairs) {
    var rows = pairs.filter(function (p) { return p; }).map(function (p) {
      var v = (p.v == null || p.v === '') ? '—' : p.v;
      var idAttr = p.id ? ' id="' + p.id + '"' : '';
      return '<div class="dp-row"' + idAttr + '><span class="dk">' + p.k + '</span><span class="dv">' + v + '</span></div>';
    });
    return rows.length ? '<div class="dp-rows">' + rows.join('') + '</div>' : '<div class="dp-empty">暂无数据</div>';
  }
  function secTitle(t) { return '<div class="dp-sec-title">' + t + '</div>'; }

  function renderDetail(type) {
    var m = lastMonitor || {}, st = lastStatus || {};
    if (type === 'services') {
      var keys = ['vnc', 'novnc', 'rdp', 'api', 'heart', 'caddy', 'ddns', 'memotrace'];
      var SVC_LABEL = { vnc: '微信', novnc: 'noVNC', rdp: 'RDP', api: '面板', heart: '心跳', caddy: 'Caddy', ddns: 'DDNS', memotrace: '留痕' };
      var items = keys.map(function (k) {
        var s = st[k] || {}; var on = !!s.running;
        var meta = [];
        if (s.uptime) meta.push('运行 ' + s.uptime);
        if (s.process) meta.push('进程 ' + s.process);
        if (s.pid) meta.push('PID ' + s.pid);
        if (s.start_time) meta.push('启动 ' + s.start_time);
        if (s.version) meta.push('版本 ' + s.version);
        return '<div class="dp-svc ' + (on ? '' : 'bad') + '">' +
          '<div class="nm"><span class="dot ' + (on ? 'on' : 'off') + '"></span>' + (SVC_LABEL[k] || k) + '</div>' +
          '<div class="meta">' + (s.detail || (on ? '运行中' : '已停止')) + (meta.length ? '<br/>' + meta.join(' · ') : '') + '</div></div>';
      });
      return secTitle('全部服务（' + items.filter(function (_, i) { return st[keys[i]] && st[keys[i]].running; }).length + '/' + keys.length + ' 在线）') +
        '<div class="dp-rows" style="gap:10px">' + items.join('') + '</div>';
    }
    if (type === 'resource') {
      var si = m.system_info || {};
      return secTitle('实时资源') +
        dpRows([
          { k: 'CPU 使用率', v: pct(m.cpu) + (m.cpu_cores ? '（' + m.cpu_cores + ' 核）' : '') },
          { k: 'CPU 型号', v: si.cpu_model || '—' },
          { k: '内存使用率', v: pct(m.mem) },
          { k: '磁盘使用率', v: pct(m.disk) + (m.disk_used && m.disk_total ? '（' + fmtSize(parseSize(m.disk_used)) + ' / ' + fmtSize(parseSize(m.disk_total)) + '）' : '') },
          { k: '负载 (1/5/15)', v: m.load || '—' },
          { k: '进程数', v: m.process_count != null ? m.process_count : '—' },
          { k: '运行时长', v: uptimeFrom(m) != null ? fmtUptime(uptimeFrom(m)) : '—', id: 'dp-uptime' },
          { k: '主机名', v: si.hostname || '—' }
        ]);
    }
    if (type === 'diskapp') {
      var total = lastAppDiskObjs.reduce(function (s, a) { return s + (a.bytes || 0); }, 0);
      var sys = '';
      if (m.disk_used && m.disk_total) {
        var used = parseSize(m.disk_used), tot = parseSize(m.disk_total);
        var ratio = tot > 0 ? (used / tot) * 100 : 0;
        sys = '<div class="dp-row"><span class="dk">系统 /</span><span class="dv">' + fmtSize(used) + ' / ' + fmtSize(tot) + '（' + ratio.toFixed(1) + '%）</span></div>';
      }
      var appRows = lastAppDiskObjs.length ? lastAppDiskObjs.map(function (a) {
        var ratio = total > 0 ? (a.bytes / total) * 100 : 0;
        return '<div class="dp-row"><span class="dk">' + a.name + '</span><span class="dv">' + (a.size || fmtSize(a.bytes)) + '（' + ratio.toFixed(1) + '%）<br/><span style="opacity:.7;font-size:.72rem">' + a.path + '</span></span></div>';
      }).join('') : '<div class="dp-empty">应用目录暂无数据</div>';
      return secTitle('系统磁盘') + (sys || '') + secTitle('应用占用（合计 ' + fmtSize(total) + '）') + '<div class="dp-rows">' + appRows + '</div>';
    }
    if (type === 'alerts') {
      var items2 = (lastAlerts || []).map(function (a) {
        var meta = EVT_META[a.event] || {};
        return '<div class="dp-row"><span class="dk">' + (a.time || '—') + (a.is_test ? ' · 测试' : '') + '</span><span class="dv">' + (a.title || meta.label || a.event || '事件') + '</span></div>';
      });
      return secTitle('最近 ' + (lastAlerts.length || 0) + ' 条告警') + (items2.length ? '<div class="dp-rows">' + items2.join('') + '</div>' : '<div class="dp-empty">暂无告警记录</div>');
    }
    if (type === 'sysinfo') {
      var si2 = m.system_info || {};
      return secTitle('系统信息') + dpRows([
        { k: '主机名', v: si2.hostname }, { k: '操作系统', v: si2.os },
        { k: '内核版本', v: si2.kernel }, { k: '架构', v: si2.arch },
        { k: 'CPU 型号', v: si2.cpu_model }, { k: '运行时长', v: uptimeFrom(m) != null ? fmtUptime(uptimeFrom(m)) : '—', id: 'dp-uptime' }
      ]);
    }
    if (type === 'netinfo') {
      var n = lastNetInfo || {};
      return secTitle('网络与域名') + dpRows([
        { k: '访问域名', v: (n.main_domain || '').split(',')[0] },
        { k: '全部域名', v: n.main_domain || '—' },
        { k: '默认网关', v: n.gateway }, { k: '内网 IP', v: n.lan },
        { k: '外网 IP', v: n.public }, { k: 'SSL 证书', v: (n.ssl === true || n.ssl === 'true') ? 'Caddy 已签发' : (n.ssl === false || n.ssl === 'false' ? 'Caddy 待签发' : (n.ssl || '—')) }
      ]);
    }
    if (type === 'memotrace') {
      var mt = lastMtOverview || {}, mo = (st.memotrace) || {};
      var msg = (mt && !mt.error) ? (+mt.total_messages || 0) : (+mo.mt_msg_count || 0);
      var top5 = [];
      if (mt && mt.rank) { var nm = mt.rank.names || [], vv = mt.rank.vals || []; for (var i = 0; i < Math.min(nm.length, vv.length, 5); i++) top5.push({ name: nm[i], count: vv[i] }); }
      var maxv = top5.length ? Math.max.apply(null, top5.map(function (x) { return +x.count || 0; })) : 0;
      var bars = top5.length ? top5.map(function (x) {
        return '<div class="it"><span class="nm">' + x.name + '</span><span class="vl">' + x.count + ' 条</span></div>' +
          '<div class="track"><div class="fill" style="width:' + (maxv ? (+x.count / maxv * 100).toFixed(1) : 0) + '%"></div></div>';
      }).join('') : '<div class="dp-empty">暂无 TOP5 数据</div>';
      return secTitle('留痕总览') + dpRows([
        { k: '导出消息总数', v: msg ? msg.toLocaleString() : '—' },
        { k: '联系人', v: mo.mt_contact_count ? mo.mt_contact_count.toLocaleString() : '—' },
        { k: '群聊', v: mo.mt_group_count ? mo.mt_group_count.toLocaleString() : '—' },
        { k: '最近活跃时段', v: (mt.hour && mt.hour.length) ? ('0-23 时，峰值 ' + (mt.hour.indexOf(Math.max.apply(null, mt.hour)) ) + ' 时') : '—' }
      ]) + secTitle('活跃联系人 TOP5') + '<div class="dp-bar">' + bars + '</div>';
    }
    if (type === 'openclaw') {
      var o = lastClaw || {};
      return secTitle('微信 ClawBot') + dpRows([
        { k: '安装版本', v: o.version || '—' },
        { k: '网关状态', v: o.gateway_running ? '运行中' : '已停止' },
        { k: '健康检查', v: o.health_ok ? '正常' : '异常' },
        { k: '微信绑定', v: o.wechat_bound ? '已绑定' : '未绑定' },
        { k: 'QQ 机器人', v: o.qqbot_enabled ? (o.qqbot_bound ? '已绑定' : '已启用未绑定') : '未启用' },
        { k: '默认模型', v: o.default_model || '未配置' },
        { k: '已配置密钥', v: o.has_api_key ? '是' : '否' },
        { k: '可用供应商', v: (o.providers && o.providers.length) ? o.providers.join('、') : '—' },
        { k: '面板地址', v: o.dashboard_url || '—' }
      ]);
    }
    if (type === 'channels') {
      var chs = [];
      var data = lastChannels || {};
      Object.keys(data).forEach(function (id) {
        var c = data[id] || {};
        chs.push('<div class="dp-ch"><span class="ic">' + ((CH_ICON && CH_ICON[id]) || '🔔') + ' ' + (c.name || (CH_NAME && CH_NAME[id]) || id) + '</span><span class="tag ' + (c.enabled ? 'green' : '') + '">' + (c.enabled ? '已启用' : '已停用') + '</span></div>');
      });
      return secTitle('通知渠道（' + chs.length + ' 个）') + (chs.length ? '<div class="dp-rows" style="gap:8px">' + chs.join('') + '</div>' : '<div class="dp-empty">未配置通知渠道</div>');
    }
    if (type === 'backup') {
      function rowsOf(list, label) {
        if (!list || !list.length) return secTitle(label) + '<div class="dp-empty">暂无备份记录</div>';
        return secTitle(label + '（' + list.length + ' 个）') + '<div class="dp-rows">' + list.map(function (b) {
          return '<div class="dp-row"><span class="dk">' + (b.time || '—') + '</span><span class="dv">' + (b.name || '备份') + (b.size_str ? ' · ' + b.size_str : (b.size ? ' · ' + fmtSize(b.size) : '')) + (b.type ? ' · ' + b.type : '') + '</span></div>';
        }).join('') + '</div>';
      }
      return rowsOf(lastBackupCfg, '配置备份') + rowsOf(lastBackupChat, '聊天记录备份');
    }
    if (type === 'net') {
      var nt = m.net_traffic || {};
      var last = localHist.length ? localHist[localHist.length - 1] : { 'in': 0, 'out': 0 };
      return secTitle('当前流量') + dpRows([
        { k: '入站速率', v: humanRate(nt.bytes_in) },
        { k: '出站速率', v: humanRate(nt.bytes_out) },
        { k: '最近入站', v: humanRate(last['in']) },
        { k: '最近出站', v: humanRate(last.out) },
        { k: '采样点数', v: localHist.length + ' 点（本地 5 分钟）' }
      ]);
    }
    if (type === 'trend') {
      var hist = m.history || [];
      var tail = hist.slice(-1)[0] || {};
      return secTitle('最近一次采样（共 ' + hist.length + ' 点）') + dpRows([
        { k: '时间', v: tail.time || '—' },
        { k: 'CPU', v: tail.cpu != null ? pct(tail.cpu) : '—' },
        { k: '内存', v: tail.mem != null ? pct(tail.mem) : '—' },
        { k: '磁盘', v: tail.disk != null ? pct(tail.disk) : '—' }
      ]) + '<div class="dp-empty" style="text-align:left">完整趋势见上方「资源趋势」图表卡片</div>';
    }
    return '<div class="dp-empty">暂无数据</div>';
  }

  /* ---------------- 初始化 ---------------- */
  window.openDetail = openDetail;   // 供卡片 onclick 调用
  window.openResCell = openResCell; // 供系统资源概览格子 onclick 调用

  // ── Memos 笔记统计卡片（60s 节流） ──
  var _memosLastFetch = 0;
  function renderMemosStats(force){
    var now = Date.now();
    if(!force && now - _memosLastFetch < 60000) return;
    _memosLastFetch = now;
    var total = $('memo-total'), today = $('memo-today'), month = $('memo-month'), tag = $('memosTag');
    fetch('/api/memos_stats?t=' + now)
      .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status)); })
      .then(function (d) {
        if(!total) return;
        if(!d || !d.success){
          total.textContent = '—'; today.textContent = '—'; month.textContent = '—';
          if(tag){ tag.textContent = (d && d.error && d.error.indexOf('未配置') !== -1) ? '未配置' : '离线'; tag.className = 'card-tag red'; }
          return;
        }
        total.textContent = d.total; today.textContent = d.today; month.textContent = d.month;
        if(tag){ tag.textContent = '已接入'; tag.className = 'card-tag green'; }
      })
      .catch(function () {
        if(tag){ tag.textContent = '离线'; tag.className = 'card-tag red'; }
      });
  }
  window.renderMemosStats = renderMemosStats;

  // 全局兼容桩：admin.js 初始化会调用 window.loadStatus() 渲染服务状态网格，
  // 缺失会导致 Promise.all 抛 ReferenceError 使二级页面白屏。这里复用本仪表盘的 refresh()。
  window.loadStatus = function () { try { refresh(); } catch (e) {} };
  window.initChart = function () {};
  window.loadHistory = function () {};
  // admin.js switchSection('dashboard') 会调 refreshMonitor()：
  // 实装为立即拉一次快照并重绘图表，修复“切回仪表盘 echarts 不渲染/数据不刷新”（BUG-3）
  window.refreshMonitor = function () { try { refresh(); } catch (e) {} };
  window.startMonitorTimer = function () {};

  function init() {
    try { console.log('[dash v3] init start'); } catch (e) {}
    // 快照接口后端已聚合资源/告警/备份/留痕全部数据（带 30s 缓存），
    // 单一 5s 轮询即可，无需再挂 30s/60s 两个重复 interval（修复 BUG-2：
    // 旧代码 3 个 interval 全调 loadSnapshot，导致 /api/dashboard_snapshot 被狂打）
    refresh();
    timer = setInterval(refresh, REFRESH_MS);
    // 页面切后台暂停轮询、回前台立即刷新（避免长时间挂后台累计数千次无效请求）
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        if (timer) { clearInterval(timer); timer = null; }
      } else {
        refresh();
        if (!timer) timer = setInterval(refresh, REFRESH_MS);
      }
    });
    _startUptimeTicker();
    function resizeAll() {
      Object.keys(charts).forEach(function (k) { var c = charts[k]; if (c && c.resize) c.resize(); });
      // sparkline 跟随容器
      if (lastMonitor) {
        drawSpark('k-cpu-spark', localHist.map(function (p) { return +p.cpu || 0; }), thresholdColor(lastMonitor.cpu, 80, 90));
        drawSpark('k-mem-spark', localHist.map(function (p) { return +p.mem || 0; }), thresholdColor(lastMonitor.mem, 80, 90));
        drawSpark('k-disk-spark', localHist.map(function (p) { return +p.disk || 0; }), thresholdColor(lastMonitor.disk, 80, 90));
      }
    }
    window.addEventListener('resize', debounce(resizeAll, 150));
    setTimeout(resizeAll, 60);
    setTimeout(resizeAll, 250);
    setTimeout(resizeAll, 600);
    watchTheme();
    bindSvcModal();
    bindChanModal();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
