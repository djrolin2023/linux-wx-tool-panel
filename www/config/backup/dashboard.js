// ============================================================
// 仪表盘大屏（dashboard）— ECharts 版，接入真实接口
// 数据来源：/api/monitor、/api/status、/api/network_info、/config/notify_channels.json
// ============================================================
(function(){
  'use strict';
  // 即使 echarts 未加载（CDN 慢/失败），数据卡片（系统服务/通知/留痕数字）也应正常渲染
  var hasEcharts = !!window.echarts;
  if(!hasEcharts) console.warn('echarts 未加载，仅渲染数据卡片，图表暂不显示');

  var charts = {};
  var notifyChannels = null;   // 通知渠道数据（loadNotify 填充，openNotifyDetail 读取）
  function mk(id){
    if(typeof window.echarts==='undefined'){ return null; }
    var el=document.getElementById(id); if(!el) return null;
    var c=echarts.init(el); charts[id]=c; return c;
  }
  // ECharts 未就绪时，给图表容器显示「加载中…」占位；就绪后自动渲染
  function waitEchartsRender(){
    if(typeof window.echarts!=='undefined'){
      renderCharts();
      loadAppDisk();          // ECharts 就绪后补一次应用磁盘渲染（避免早于此处的 fetch 落空）
      return;
    }
    var ids=['c-trend','c-core','app-disk-list','c-net'];
    ids.forEach(function(id){ var el=document.getElementById(id); if(el && !charts[id]) el.innerHTML='<div class="chart-loading">加载中…</div>'; });
    setTimeout(waitEchartsRender, 200);
  }

  // ── 主题配色（深/浅随 data-theme）──
  function getTheme(){
    var t=document.documentElement.getAttribute('data-theme');
    if(t==='auto') return matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
    return t||'light';
  }
  function CC(){
    var dark=getTheme()==='dark';
    var palette=dark
      ? ['#22d3ee','#07C160','#3b82f6','#f59e0b','#ef4444','#a855f7','#ec4899','#14b8a6','#6366f1','#84cc16']
      : ['#0891b2','#07a04a','#2563eb','#b45309','#dc2626','#9333ea','#db2777','#0f766e','#4338ca','#65a30d'];
    return dark
      ? {txt:'#cfe3ff',leg:'#9fb6dd',axis:'#2a4a78',split:'rgba(64,160,255,.12)',
         cyan:'#22d3ee',green:'#07C160',blue:'#3b82f6',cyanDk:'#0e7490',disk2:'#1e3a5f',
         areaC:'rgba(34,211,238,.15)',areaG:'rgba(7,193,96,.15)',areaC2:'rgba(34,211,238,.12)',palette:palette}
      : {txt:'#3a4252',leg:'#6b7488',axis:'#cfd6e0',split:'rgba(120,140,170,.14)',
         cyan:'#0891b2',green:'#07a04a',blue:'#2563eb',cyanDk:'#0e7490',disk2:'#c7d2e0',
         areaC:'rgba(8,145,178,.14)',areaG:'rgba(7,160,74,.14)',areaC2:'rgba(8,145,178,.12)',palette:palette};
  }

  // ── 图表绘制（可被主题重绘调用）──
  var trendData = {x:[],cpu:[],mem:[],disk:[]};

  function renderCharts(){
    if(typeof window.echarts==='undefined'){
      var ids=['c-trend','c-core','app-disk-list','c-net'];
      ids.forEach(function(id){ var el=document.getElementById(id); if(el) el.innerHTML='<div class="chart-loading">加载中…</div>'; });
      return;
    }
    var c=CC();
    // 资源趋势：平滑面积，图例显示在顶部（说明颜色含义）
    var t=mk('c-trend'); if(t) t.setOption({backgroundColor:'transparent',textStyle:{color:c.txt},
      tooltip:{trigger:'axis',axisPointer:{type:'cross',label:{backgroundColor:'#1b2330'}}},
      legend:{data:['CPU','内存','磁盘'],textStyle:{color:c.leg},show:true,top:0,right:6,itemWidth:14,itemHeight:8,itemGap:10,textStyle:{fontSize:10}},
      grid:{left:42,right:18,top:24,bottom:22},
      xAxis:{type:'category',data:trendData.x,axisLine:{lineStyle:{color:c.axis}},axisLabel:{color:c.leg,fontSize:10,formatter:function(v){var m=v.match(/\d{2}:\d{2}/);return m?m[0]:v;}},boundaryGap:false},
      yAxis:{type:'value',min:0,max:100,splitLine:{lineStyle:{color:c.split}},axisLabel:{color:c.leg,fontSize:10,formatter:'{value}%'}},
      series:[
        {name:'CPU',type:'line',smooth:true,symbol:'none',sampling:'lttb',data:trendData.cpu,lineStyle:{width:2},areaStyle:{color:c.areaC,opacity:.55},itemStyle:{color:c.cyan}},
        {name:'内存',type:'line',smooth:true,symbol:'none',sampling:'lttb',data:trendData.mem,lineStyle:{width:2},areaStyle:{color:c.areaG,opacity:.55},itemStyle:{color:c.green}},
        {name:'磁盘',type:'line',smooth:true,symbol:'none',sampling:'lttb',data:trendData.disk,lineStyle:{width:2},itemStyle:{color:c.blue}}
      ]},true);

    // CPU 核心：心电图模式（每个核心一条滚动波形折线，平滑流动）
    var core=mk('c-core'); if(core){
      var nLabels=coreData.labels.length;
      var coreSeriesArr=[];
      for(var ci=0;ci<nLabels;ci++){
        var col=c.palette[ci%c.palette.length];
        coreSeriesArr.push({
          name:coreData.labels[ci], type:'line', smooth:false, symbol:'none',
          data:coreHist[coreData.labels[ci]]||[],
          lineStyle:{width:1.6,color:col},
          areaStyle:{color:col,opacity:.10},
          itemStyle:{color:col},
          animationDurationUpdate:300, animationEasingUpdate:'linear'
        });
      }
      var nm = core._cfgInited ? false : true;  // 首次全量(true)，之后增量合并(false) 降低开销
      core._cfgInited = true;
      core.setOption({backgroundColor:'transparent',textStyle:{color:c.txt},color:c.palette,
        tooltip:{trigger:'axis',formatter:function(p){var s='';for(var i=0;i<p.length;i++){s+=p[i].marker+p[i].seriesName+': <b>'+p[i].value+'%</b><br/>';}return s;}},
        legend:{show:true,top:0,right:6,itemWidth:14,itemHeight:8,itemGap:8,textStyle:{color:c.leg,fontSize:10}},
        grid:{left:32,right:10,top:22,bottom:16},
        xAxis:{type:'category',data:coreX,boundaryGap:false,axisLine:{lineStyle:{color:c.axis}},axisLabel:{show:false},axisTick:{show:false}},
        yAxis:{type:'value',min:0,max:100,splitLine:{lineStyle:{color:c.split}},axisLabel:{color:c.leg,fontSize:10,formatter:'{value}%'}},
        series:coreSeriesArr
      },nm);
    }

    // 网络流量：图例放顶部（说明入站/出站颜色）
    var net=mk('c-net'); if(net) net.setOption({backgroundColor:'transparent',textStyle:{color:c.txt},
      tooltip:{trigger:'axis',axisPointer:{type:'cross',label:{backgroundColor:'#1b2330'}},
        formatter:function(ps){var s='';ps.forEach(function(p){var v=p.value==null?0:p.value;s+=p.marker+p.seriesName+' '+fmtRate(v)+'<br/>';});return s;}},
      legend:{show:true,top:0,right:6,itemWidth:14,itemHeight:8,itemGap:10,textStyle:{color:c.leg,fontSize:10}},
      grid:{left:52,right:14,top:22,bottom:20},
      xAxis:{type:'category',data:netData.x,axisLine:{lineStyle:{color:c.axis}},axisLabel:{color:c.leg,fontSize:10,formatter:function(v){var m=v.match(/\d{2}:\d{2}/);return m?m[0]:v;}},boundaryGap:false},
      yAxis:{type:'value',min:0,splitLine:{lineStyle:{color:c.split}},axisLabel:{color:c.leg,fontSize:10,formatter:function(v){return fmtRate(v);}}},
      series:[
        {name:'入站',type:'line',smooth:true,symbol:'none',sampling:'lttb',data:netData.in,lineStyle:{width:2},areaStyle:{color:c.areaC2,opacity:.30},itemStyle:{color:c.cyan}},
        {name:'出站',type:'line',smooth:true,symbol:'none',sampling:'lttb',data:netData.out,lineStyle:{width:2},areaStyle:{color:c.areaG,opacity:.30},itemStyle:{color:c.green}}
      ]},true);

  }

  // 模拟兜底数据
  var coreData={labels:['C1','C2','C3','C4'],values:[35,52,28,61]};
  var diskData=[{name:'/',value:38,itemStyle:{color:'#07C160'}},{name:'/data',value:62,itemStyle:{color:'#1e3a5f'}}];
  var CORE_MAX=20;               // CPU 核心波形缓冲点数（5s × 20 = 100s 窗口，启动后快速填满）
  var coreHist={};               // {核心名: [历史值...]}
  var coreX=[];                  // 波形 X 轴（相对刻度）
  var NET_MAX=60;
  var netData={x:[],'in':[],out:[]};

  // ── 工具 ──
  function fmtUptime(secs){
    // secs: 已运行秒数（动态计算，带秒）
    if(!secs || secs<0) return '—';
    var d=Math.floor(secs/86400);
    var h=Math.floor((secs%86400)/3600);
    var m=Math.floor((secs%3600)/60);
    var s=Math.floor(secs%60);
    var pad=function(n){return (n<10?'0':'')+n;};
    var out=[];
    if(d>0) out.push(d+'天');
    if(h>0||d>0) out.push(h+'小时');
    out.push(m+'分'+pad(s)+'秒');
    return out.join(' ');
  }
  function parseGB(str){
    if(!str) return null;
    var m=str.trim().match(/^([\d.]+)\s*([A-Za-z]?)/);
    if(!m) return null;
    var v=parseFloat(m[1]), u=m[2];
    if(u==='T') return Math.round(v*1024);
    if(u==='M') return Math.round(v/1024*10)/10;
    if(u==='G'||u==='') return v;
    return v;
  }

  // 速率自适应单位（宝塔风格：B/s → KB/s → MB/s → GB/s）
  function fmtRate(bps){
    var n = bps==null ? 0 : Math.max(0, Number(bps));
    if(n < 1) return '0 B/s';
    var units=['B/s','KB/s','MB/s','GB/s','TB/s'];
    var i=0;
    while(n>=1024 && i<units.length-1){ n/=1024; i++; }
    return (i===0?Math.round(n):n.toFixed(2))+' '+units[i];
  }
  function fmtSize(bytes){
    var n = bytes==null ? 0 : Math.max(0, Number(bytes));
    if(n < 1) return '0 B';
    var units=['B','KB','MB','GB','TB'];
    var i=0;
    while(n>=1024 && i<units.length-1){ n/=1024; i++; }
    return (i===0?Math.round(n):n.toFixed(2))+' '+units[i];
  }

  // ── 数据拉取 ──
  function loadMonitor(){
    fetch('/api/monitor', {credentials:'same-origin', cache:'no-store'}).then(r=>r.json()).then(d=>{
      if(d && d.need_login){ window.location.href='/login'; return; }
      // 资源概览
      setText('m-cpu', d.cpu!=null?d.cpu:'--');
      document.getElementById('m-cpu-sub').textContent = (d.cpu_detail?'负载 '+d.load:'')||'—';
      if(d.mem_total){
        var mt=parseGB(d.mem_total);
        setText('m-mem', d.mem||'--');
        setText('m-mem-total', mt!=null?mt:'--');
        document.getElementById('m-mem-sub').textContent='已用 '+(d.mem||0)+'%';
      }
      if(d.disk_total){
        var dt=parseGB(d.disk_total);
        setText('m-disk', d.disk||'--');
        setText('m-disk-total', dt!=null?dt:'--');
        document.getElementById('m-disk-sub').textContent='剩余 '+(d.disk_avail||'—');
      }
      // 系统运行（动态秒：以本地计时器每秒递增，loadMonitor 负责校准基准）
      _syncUptime(d);
      document.getElementById('m-uptime-sub').textContent='进程 '+ (d.process_count||0) +' 个';
      // 系统负载（1/5/15 分钟）与进程数（新增宫格）
      var loadTxt = d.load || (d.load_avg ? d.load_avg.join(' ') : '—');
      if(loadTxt && loadTxt!=='—' && loadTxt.split(/\s+/).length>=3){
        document.getElementById('m-load').textContent = loadTxt;
        document.getElementById('m-load-sub').textContent='1/5/15 分钟';
      } else {
        document.getElementById('m-load').textContent = '—';
      }
      document.getElementById('m-proc').textContent = d.process_count!=null ? d.process_count : '—';

      // 趋势（真实历史数据）：固定 TREND_MAX 个点，真实数据右对齐，左侧不足补 null，避免右侧留白
      var TREND_MAX=60;
      var hist=(d.history||[]).slice(-TREND_MAX);
      var pad=TREND_MAX-hist.length;
      trendData.x=new Array(pad).fill('').concat(hist.map(h=>h.time));
      trendData.cpu=new Array(pad).fill(null).concat(hist.map(h=>h.cpu));
      trendData.mem=new Array(pad).fill(null).concat(hist.map(h=>h.mem));
      trendData.disk=new Array(pad).fill(null).concat(hist.map(h=>h.disk));

      // CPU 核心（真实每核使用率）：固定 CORE_MAX 个点，真实数据右对齐，左侧不足补 null，避免右侧留白
      if(d.cpu_cores && d.cpu_cores.length){
        coreData.labels=d.cpu_cores.map(c=>'C'+(parseInt(c.core,10)+1));
        coreData.values=d.cpu_cores.map(c=>Math.round(c.usage||0));
        coreX.push('');
        while(coreX.length>CORE_MAX){ coreX.shift(); }
        coreData.labels.forEach(function(name,idx){
          if(!coreHist[name]) coreHist[name]=[];
          coreHist[name].push(coreData.values[idx]);
          while(coreHist[name].length>CORE_MAX){ coreHist[name].shift(); }
        });
        // 清理已不存在的核心历史
        Object.keys(coreHist).forEach(function(k){ if(coreData.labels.indexOf(k)<0) delete coreHist[k]; });
        // 左补 null，让真实波形从右侧开始铺满
        Object.keys(coreHist).forEach(function(k){
          var pad=CORE_MAX-coreHist[k].length;
          for(var i=0;i<pad;i++){ coreHist[k].unshift(null); }
        });
        var cxPad=CORE_MAX-coreX.length;
        for(var i=0;i<cxPad;i++){ coreX.unshift(''); }
      }

      // 磁盘分区（真实 df 多分区）
      if(d.disk_partitions && d.disk_partitions.length){
        var seen={};
        diskData=d.disk_partitions.filter(function(p){
          // 过滤掉伪文件系统/重复挂载点，保留真实磁盘分区
          if(!p.mount) return false;
          if(seen[p.mount]) return false;
          seen[p.mount]=true;
          return p.mount==='/' || p.mount.indexOf('/')===0;
        }).map(function(p){
          return {name:p.mount, value:Math.round(p.use_pct||p.percent||0)};
        });
      }

      // 网络流量（真实速率，固定 NET_MAX 个点，真实数据右对齐，左侧不足补 null，避免右侧留白）
      if(d.net_traffic){
        var now=new Date();
        var ts=String(now.getHours()).padStart(2,'0')+':'+String(now.getMinutes()).padStart(2,'0')+':'+String(now.getSeconds()).padStart(2,'0');
        var bis=Math.round(d.net_traffic.bytes_in||0);   // 字节/秒原始值
        var bos=Math.round(d.net_traffic.bytes_out||0);
        netData.x.push(ts); netData.in.push(bis); netData.out.push(bos);
        if(netData.x.length>NET_MAX){ netData.x.shift(); netData.in.shift(); netData.out.shift(); }
        var netPad=NET_MAX-netData.x.length;
        for(var q=0;q<netPad;q++){ netData.x.unshift(''); netData.in.unshift(null); netData.out.unshift(null); }
      }

      // 系统基础信息（真实字段）
      var si=d.system_info||{};
      setText('i-host', si.hostname||'—');
      setText('i-os', si.os||'—');
      setText('i-kernel', si.kernel||'—');
      var cpuTxt=[];
      if(si.cpu_cores) cpuTxt.push(si.cpu_cores+' 核');
      if(si.cpu_model) cpuTxt.push(si.cpu_model);
      setText('i-cpu', cpuTxt.length?cpuTxt.join(' · '):'—');
      setText('i-arch', si.arch||'—');

      renderCharts();
    }).catch(e=>{ console.warn('monitor 加载失败，使用模拟兜底',e);
      setText('m-cpu',32); document.getElementById('m-cpu-sub').textContent='负载 0.48';
      setText('m-mem',53); setText('m-mem-total',4); document.getElementById('m-mem-sub').textContent='已用 53%';
      setText('m-disk',46); setText('m-disk-total',40); document.getElementById('m-disk-sub').textContent='剩余 21.6 GB';
      setText('m-uptime','8天12h'); document.getElementById('m-uptime-sub').textContent='进程 142 个';
      setText('i-host','wechat-server'); setText('i-os','Debian 12 (Bookworm)'); setText('i-kernel','6.x');
      setText('i-cpu','4 核 (x86_64)'); setText('i-arch','amd64');
      trendData.x=['10:25','10:26','10:27','10:28','10:29','10:30'];
      trendData.cpu=[40,42,38,45,41,43]; trendData.mem=[58,60,61,59,62,61]; trendData.disk=[37,38,38,39,38,38];
      renderCharts();
    });
  }

  function loadStatus(){
    fetch('/api/status').then(r=>r.json()).then(d=>{
      // 系统服务列表（order: [状态字段key, 显示名, 服务管理id(用于 svc_<动作>_<id>)])
      var order=[['wechat_proc','微信主程序','wechat_proc'],['memotrace','留痕 MemoTrace','memotrace'],['api','面板 API','api'],['caddy','反向代理','caddy'],
                 ['openclaw','OpenClaw','openclaw'],['heart','心跳守护','heart'],['ddns','DDNS','ddns'],
                 ['rdp','RDP/xrdp','rdp'],['vnc','VNC 服务','vnc'],['novnc','noVNC','novnc']];
      var grid=document.getElementById('svc-grid'); if(!grid) return;
      grid.innerHTML='';
      var on=0,warn=0,off=0;
      order.forEach(function(it){
        var key=it[0], name=it[1], svcId=it[2];
        var s=d[key]; if(!s) return;
        var running=!!s.running;
        var cls=running?'on':'off';
        if(running) on++; else off++;
        var div=document.createElement('div');
        div.className='svc-box '+cls; div.tabIndex=0;
        div.setAttribute('data-svc', svcId);
        div.dataset.pid = s.pid!=null ? s.pid : '';
        div.dataset.process = s.process ? s.process : '';
        div.dataset.start = s.start_time ? s.start_time : '';
        div.dataset.uptime = s.uptime ? s.uptime : '';
        div.dataset.detail = s.detail || '';
        div.innerHTML='<span class="dot '+cls+'"></span><div class="svc-body">'
          +'<div class="sn">'+name+'</div>'
          +'<div class="ss">'+esc(s.detail||'')+'</div>'
        +'</div>';
        grid.appendChild(div);
      });
      setText('sv-on',on); setText('sv-warn',warn); setText('sv-off',off);
      // 顶部告警横幅：仅在关键服务离线时填充并显示（不弹 toast）
      try {
        var keySvcs=[['wechat_proc','微信主程序'],['api','面板 API'],['caddy','反向代理'],['openclaw','OpenClaw'],['memotrace','MemoTrace'],['ddns','DDNS']];
        var down=[];
        keySvcs.forEach(function(p){ var s=d[p[0]]; if(s && !s.running) down.push(p[1]); });
        var bar=document.getElementById('dash-alert');
        if(bar){
          if(down.length){
            bar.innerHTML='<span class="dot dot-off"></span>当前异常服务：'+down.join('、')+'（详见下方「系统服务」卡片）';
            bar.style.display='';
          } else {
            bar.style.display='none';
          }
        }
      } catch(_){}
      bindCardClicks();
    }).catch(e=>{ console.warn('status 加载失败，模拟兜底',e);
      var svc=[['微信主程序','wechat.service','wechat_proc','on'],['留痕 MemoTrace','wechat-memotrace','memotrace','on'],['面板 API','wechat-api','api','on'],
        ['反向代理','caddy','caddy','on'],['OpenClaw','openclaw-gateway','openclaw','on'],['心跳守护','wechat-heart','heart','on'],
        ['DDNS','ddns-go','ddns','on'],['RDP/xrdp','xrdp','rdp','on'],['VNC 直连','wechat-vnc','vnc','on'],['noVNC','wechat-novnc','novnc','on'],['备份服务','wechat-backup','backup','off']];
      var g=document.getElementById('svc-grid'); g.innerHTML=''; var on=8,off=1,warn=1;
      svc.forEach(function(s){var d=document.createElement('div');d.className='svc-box '+s[3];d.tabIndex=0;d.setAttribute('data-svc',s[2]);
        d.innerHTML='<span class="dot '+s[3]+'"></span><div><div class="sn">'+s[0]+'</div><div class="ss">'+s[1]+'</div></div>';g.appendChild(d);});
      setText('sv-on',on);setText('sv-warn',warn);setText('sv-off',off);
      // status 失败也保持 banner 隐藏，避免误报
      var bar=document.getElementById('dash-alert'); if(bar) bar.style.display='none';
      bindCardClicks();
    });
  }

  function loadNetwork(){
    fetch('/api/network_info').then(r=>r.json()).then(d=>{
      setText('n-domain', (d.main_domain||'—'));
      setText('n-ipv4', (d.lan||'—'));
      setText('n-ipv6', (d.ipv6||'—'));
      setText('n-pub', (d.public||'—'));
      setText('n-net', (d.proto||'—'));
      setText('n-gw', (d.gateway||'—'));
    }).catch(e=>{ console.warn('network 加载失败，模拟兜底',e);
      setText('n-domain','wx.wl.gd.cn / wechat.wl.gd.cn');
      setText('n-ipv4','192.168.1.20');
      setText('n-ipv6','240e:xxx:xxx::12');
      setText('n-pub','113.x.x.x');
      setText('n-net','双栈 (IPv4+IPv6)');
      setText('n-gw','—');
    });
  }

  function loadNotify(){
    // 主接口 /api/channels（8090 面板接口，返回各渠道 {enabled,config}）；加 no-store 绕开缓存
    fetch('/api/channels', {credentials:'same-origin', cache:'no-store'}).then(r=>r.json()).then(d=>{
      if(d && d.need_login){ window.location.href='/login'; return; }
      if(d && d.error) throw new Error(d.error);
      var keys = (d && typeof d==='object') ? Object.keys(d) : [];
      if(keys.length===0){ throw new Error('无渠道数据'); }
      var labels={openclaw:'OpenClaw 微信',email:'邮箱 SMTP',iyuu:'爱语飞飞 IYUU',smsbao:'短信宝',
        serverchan:'Server 酱',bark:'Bark',dingtalk:'钉钉机器人',feishu:'飞书机器人',telegram:'Telegram',
        pushplus:'PushPlus',discord:'Discord',webhook:'自定义 Webhook'};
      var icons={email:'✉',iyuu:'🐟',smsbao:'✆',serverchan:'🍮',bark:'🔔',dingtalk:'📌',feishu:'🕊',
        openclaw:'🦐',telegram:'✈',pushplus:'📨',discord:'🎮',webhook:'🔗'};
      var grid=document.getElementById('notify-grid'); if(!grid) return;
      grid.innerHTML='';
      var total=0,en=0;
      notifyChannels={channels:[]};
      keys.forEach(function(key){
        var ch=d[key]; if(!ch||typeof ch!=='object') return;
        total++;
        var enabled=!!ch.enabled;
        if(enabled) en++;
        var ic=icons[key]||'🔔';
        var nm=labels[key]||key;
        notifyChannels.channels.push({key:key, name:nm, enabled:enabled, ico:ic, testable:true});
        var div=document.createElement('div');
        div.className='ch-item '+(enabled?'on':'off'); div.tabIndex=0;
        div.setAttribute('data-ch', key);
        var st=enabled?'已启用':'未配置';
        div.innerHTML='<div class="ico">'+ic+'</div><div class="txt"><div class="nm">'+esc(nm)+'</div><div class="st"><span class="bdot"></span>'+st+'</div></div>';
        grid.appendChild(div);
      });
      setText('nt-count',en); setText('nt-total',total);
      bindCardClicks();
    }).catch(function(e){
      console.warn('[notify] /api/channels 失败，回退 /api/config_overview:', e);
      // 兜底：config_overview 始终可用，至少展示已启用渠道
      fetch('/api/config_overview', {credentials:'same-origin', cache:'no-store'}).then(r=>r.json()).then(function(co){
        if(co && co.need_login){ window.location.href='/login'; return; }
        var grid=document.getElementById('notify-grid'); if(!grid) return;
        var chs=(co&&co.channels)||[];
        grid.innerHTML='';
        notifyChannels={channels:chs.map(function(c){return {key:c.id,name:c.name,enabled:true,ico:c.icon||'🔔',testable:true};})};
        chs.forEach(function(c){
          var div=document.createElement('div');
          div.className='ch-item on'; div.tabIndex=0; div.setAttribute('data-ch', c.id);
          div.innerHTML='<div class="ico">'+(c.icon||'🔔')+'</div><div class="txt"><div class="nm">'+esc(c.name||c.id)+'</div><div class="st"><span class="bdot"></span>已启用</div></div>';
          grid.appendChild(div);
        });
        setText('nt-count',chs.length); setText('nt-total',chs.length);
        bindCardClicks();
      }).catch(function(e2){
        var grid=document.getElementById('notify-grid');
        if(grid) grid.innerHTML='<div class="empty-hint">通知渠道加载失败：'+(e2&&e2.message?e2.message:e2)+'</div>';
        setText('nt-count','—'); setText('nt-total','—');
      });
    });
  }
  // 当 /api/channels 无数据或失败时，用 /api/channel_defs 兜底渲染全部可用渠道（未配置）
  function renderNotifyFromDefs(){
    fetch('/api/channel_defs').then(r=>r.json()).then(function(defs){
      if(!defs || typeof defs!=='object' || !Object.keys(defs).length){ setText('nt-count','0'); setText('nt-total','0'); return; }
      var grid=document.getElementById('notify-grid'); if(!grid) return;
      grid.innerHTML=''; var total=0;
      notifyChannels={channels:[]};
      Object.keys(defs).forEach(function(key){
        var def=defs[key]||{}; total++;
        var nm=def.name||key; var ic=def.icon||'🔔';
        notifyChannels.channels.push({key:key, name:nm, enabled:false, ico:ic, testable:true});
        var div=document.createElement('div');
        div.className='ch-item off'; div.tabIndex=0; div.setAttribute('data-ch', key);
        div.innerHTML='<div class="ico">'+ic+'</div><div class="txt"><div class="nm">'+esc(nm)+'</div><div class="st"><span class="bdot"></span>未配置</div></div>';
        grid.appendChild(div);
      });
      setText('nt-count',0); setText('nt-total',total);
      bindCardClicks();
    }).catch(function(e){ var grid=document.getElementById('notify-grid'); if(grid) grid.innerHTML='<div class="empty-hint">渠道定义加载失败</div>'; setText('nt-count','—'); setText('nt-total','—'); });
  }

  function setText(id,v){ var el=document.getElementById(id); if(el) el.textContent=v; }
  function esc(s){ return String(s==null?'':s).replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];}); }

  // 系统运行时长（动态秒）
  // 系统运行时长：本地计时器每秒递增，loadMonitor 校准基准（避免 boot_time 缺失时卡住）
  var _uptimeBaseSecs=0, _uptimeBaseTs=0, _uptimeTimer=null;
  function _parseUptimeStr(s){
    // 兼容 "up 8 days,  3:20" / "up 3:20" / "12:30:45 up 8 days, ..." 等 uptime 输出
    if(typeof s!=='string') return null;
    var days=0, h=0, m=0, sec=0;
    var dm=s.match(/up\s+(\d+)\s*day/i); if(dm) days=parseInt(dm[1],10);
    var tm=s.match(/(\d+):(\d+)(?::(\d+))?/);
    if(tm){
      if(tm[3]!==undefined){ h=+tm[1]; m=+tm[2]; sec=+tm[3]; }
      else { h=+tm[1]; m=+tm[2]; }
    }
    if(!dm && !tm) return null;
    return ((days*24+h)*60+m)*60+sec;
  }
  function _syncUptime(d){
    if(d && d.boot_time && d.boot_time>0){
      _uptimeBaseSecs=Math.floor(Date.now()/1000)-d.boot_time;
    } else if(d && d.uptime){
      var s=_parseUptimeStr(d.uptime);
      if(s!=null) _uptimeBaseSecs=s;
    }
    _uptimeBaseTs=Date.now();
    _renderUptime();
  }
  function _renderUptime(){
    if(_uptimeBaseSecs>0){
      var live=_uptimeBaseSecs+Math.floor((Date.now()-_uptimeBaseTs)/1000);
      setText('m-uptime', fmtUptime(live));
      setText('i-uptime', fmtUptime(live));   // 系统基础信息卡同步显示运行时长
    }
  }

  // ── 卡片交互 ──
  function toast(msg){
    var el=document.getElementById('toast');
    if(!el){ el=document.createElement('div'); el.id='toast';
      el.style.cssText='position:fixed;left:50%;bottom:28px;transform:translateX(-50%) translateY(20px);'+
      'background:var(--toast-bg);color:var(--toast-fg);border:1px solid var(--toast-border);padding:10px 18px;'+
      'border-radius:10px;font-size:.8rem;z-index:99;opacity:0;transition:.25s;box-shadow:0 6px 24px rgba(0,0,0,.4)';
      document.body.appendChild(el); }
    el.textContent=msg; el.style.opacity='1'; el.style.transform='translateX(-50%) translateY(0)';
    clearTimeout(el._t); el._t=setTimeout(function(){el.style.opacity='0';el.style.transform='translateX(-50%) translateY(20px)';},1800);
  }
  function openModal(id){ var m=document.getElementById(id); if(m) m.classList.add('show'); }
  function closeModal(id){ var m=document.getElementById(id); if(m) m.classList.remove('show'); }
  document.addEventListener('click', function(e){
    if(e.target.classList && e.target.classList.contains('modal')) e.target.classList.remove('show');
  });

  // ── 服务管理弹窗（复用 /api/action?action=svc_<动作>_<id>）──
  var SVC_NAMES={wechat_proc:'微信主程序',memotrace:'留痕 MemoTrace',api:'面板 API',caddy:'反向代理',
                 openclaw:'OpenClaw',heart:'心跳守护',ddns:'DDNS',rdp:'RDP/xrdp',vnc:'VNC 直连',novnc:'noVNC',backup:'备份服务'};
  function openSvcModal(svcId){
    var running=!!document.querySelector('.svc-box[data-svc="'+svcId+'"]:not(.off)');
    var name=SVC_NAMES[svcId]||svcId;
    document.getElementById('svcModalTitle').textContent='服务管理 · '+name;
    document.getElementById('svcModalSub').innerHTML='状态：<span class="dot '+(running?'on':'off')+'"></span>'+(running?'运行中':'已停止');
    // 概要：PID/进程/启动/运行（点击卡片即展示，非“详情”按钮）
    var box=document.querySelector('.svc-box[data-svc="'+svcId+'"]');
    var sum=document.getElementById('svcSummary');
    if(sum){
      var pid=box&&box.dataset.pid?box.dataset.pid:'—';
      var proc=box&&box.dataset.process?box.dataset.process:'—';
      var stime=box&&box.dataset.start?box.dataset.start:'—';
      var ut=box&&box.dataset.uptime?box.dataset.uptime:'—';
      sum.innerHTML='<div class="ss-item"><span class="ss-k">PID</span><span class="ss-v">'+esc(pid)+'</span></div>'
        +'<div class="ss-item"><span class="ss-k">进程</span><span class="ss-v">'+esc(proc)+'</span></div>'
        +'<div class="ss-item"><span class="ss-k">启动时间</span><span class="ss-v">'+esc(stime)+'</span></div>'
        +'<div class="ss-item"><span class="ss-k">运行时间</span><span class="ss-v">'+esc(ut)+'</span></div>';
    }
    resetSvcLog();
    var acts=document.getElementById('svcActions');
    acts.innerHTML='';
    var btns=[];
    if(running) btns.push(['重启','restart']);
    else btns.push(['启动','start']);
    btns.push(['停止','stop']);
    btns.push(['详情','detail']);
    btns.forEach(function(b){
      var btn=document.createElement('button');
      btn.className='svc-btn '+(b[1]==='stop'?'danger':'primary');
      btn.textContent=b[0];
      btn.onclick=function(){ svcAction(svcId, b[1], this); };
      acts.appendChild(btn);
    });
    openModal('svcModal');
  }
  function svcAction(svcId, action, btn){
    if(btn){ btn.disabled=true; btn.textContent='处理中…'; }
    fetch('/api/action?action=svc_'+action+'_'+svcId).then(function(r){return r.json();}).then(function(d){
      if(d && d.error){ toast('操作失败：'+d.error); }
      else if(action!=='detail'){ toast((SVC_NAMES[svcId]||svcId)+'：'+action+' 成功'); }
      if(action==='detail'){
        showSvcLog(d && d.detail ? d.detail : (d && d.output ? d.output : '（无输出）'));
      }
      setTimeout(loadStatus, 1200); // 刷新服务卡片状态
      // 详情不关闭模态框（交由用户手动关闭）；其他操作执行后关闭
      if(action!=='detail'){ closeModal('svcModal'); }
    }).catch(function(e){ toast('操作异常：'+e.message); closeModal('svcModal'); });
  }
  function closeSvcModal(){ closeModal('svcModal'); }
  // 详情：点击「详情」按钮后，从 /api/action?action=svc_detail_<id> 取运行日志展示
  function resetSvcLog(){
    var wrap=document.getElementById('svcDetailWrap');
    if(wrap) wrap.style.display='none';
    var pre=document.getElementById('svcDetail');
    if(pre) pre.textContent='';
  }
  function showSvcLog(text){
    var wrap=document.getElementById('svcDetailWrap');
    var pre=document.getElementById('svcDetail');
    if(!wrap||!pre) return;
    pre.textContent = text || '（无输出）';
    wrap.style.display='block';
  }

  // ── 通知配置弹窗（点击某渠道 → 显示该渠道详情）──
  function openNotifyDetail(key){
    if(!notifyChannels||!notifyChannels.channels) return;
    var ch=notifyChannels.channels.find(function(c){return c.key===key;});
    if(!ch) return;
    // 先用已知数据填充，再从 /api/channels 取真实配置刷新
    fillNotifyDetail(ch);
    openModal('notifyCfgModal');
    fetch('/api/channels', {credentials:'same-origin'}).then(function(r){return r.json();}).then(function(d){
      if(d && d.need_login){ window.location.href='/login'; return; }
      if(d && typeof d==='object' && d[key]){
        var real=d[key];
        var merged={key:key, name:ch.name, ico:ch.ico, testable:ch.testable,
          enabled:!!real.enabled, config:real.config||{}};
        fillNotifyDetail(merged);
      }
    }).catch(function(){});
  }
  // 脱敏：对敏感字段（密码/令牌/密钥/Webhook 等）做掩码处理
  function maskSensitive(obj){
    if(!obj||typeof obj!=='object') return obj;
    var SENS=/pass|smtp_pass|token|secret|key|sendkey|bot_token|webhook|url|auth|access_key|api_key|pwd|cookie|sign/i;
    var out=Array.isArray(obj)?[]:{};
    for(var k in obj){
      var v=obj[k];
      if(SENS.test(k) && typeof v==='string' && v.length){
        out[k] = v.length<=4 ? '****' : v.slice(0,2)+'****'+v.slice(-2);
      } else if(v && typeof v==='object'){
        out[k] = maskSensitive(v);
      } else {
        out[k] = v;
      }
    }
    return out;
  }
  function fillNotifyDetail(ch){
    document.getElementById('notifyCfgTitle').textContent=ch.name+' · 通知渠道';
    document.getElementById('notifyCfgModal').setAttribute('data-ch', ch.key||'');
    var detail=document.getElementById('notifyCfgDetail');
    var stHtml = ch.enabled
      ? '<span style="color:var(--ok,#07C160)">● 已启用</span>'
      : '<span style="color:var(--err,#e5484d)">● 已禁用</span>';
    var cur={};
    try{ cur=JSON.parse(JSON.stringify(ch)); }catch(e){}
    delete cur.key;
    cur=maskSensitive(cur);   // 脱敏后展示
    var testBtn = ch.testable
      ? '<button class="svc-btn primary" id="notifyCfgTest">发送测试</button>' : '';
    detail.innerHTML=
      '<div class="notify-ch-row" style="margin-bottom:14px">'+
        '<div class="notify-ch-info"><span class="ico">'+(ch.ico||'🔔')+'</span>'+
          '<div class="notify-ch-text"><div class="nm">'+esc(ch.name||ch.key)+'</div><div class="st">'+stHtml+'</div></div>'+
        '</div>'+
        '<div class="notify-ch-actions">'+
          '<button class="svc-btn '+(ch.enabled?'':'primary')+'" id="notifyCfgToggle">'+(ch.enabled?'停用':'启用')+'</button>'+
          testBtn+
        '</div>'+
      '</div>'+
      '<div class="form-group"><label>当前配置信息（已脱敏）</label>'+
        '<div class="result-box"><pre>'+esc(JSON.stringify(cur,null,2))+'</pre></div>'+
      '</div>';
    var tog=document.getElementById('notifyCfgToggle');
    tog.onclick=function(){ toggleChannel(ch.key, ch.enabled?'false':'true', tog); };
    var test=document.getElementById('notifyCfgTest');
    if(test) test.onclick=function(){ openNotifyTest(ch.key, ch.name); };
  }
  function closeNotifyCfgModal(){ closeModal('notifyCfgModal'); }
  function toggleChannel(key, curEnabled, btn){
    btn.disabled=true; btn.textContent='处理中…';
    fetch('/api/channels?channel='+encodeURIComponent(key),{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({enabled:!curEnabled})}).then(function(r){return r.json();}).then(function(d){
      if(d&&d.error) toast('失败：'+d.error); else { toast((curEnabled?'已停用':'已启用')+' '+key); openNotifyDetail(key); loadNotify(); }
    }).catch(function(e){ toast('失败：'+e.message); btn.disabled=false; });
  }

  // ── 通知测试弹窗 ──
  function openNotifyTest(key, name){
    closeModal('notifyCfgModal');
    document.getElementById('notifyTestTitle').textContent='通知测试 · '+(name||key);
    document.getElementById('notifyTestResult').textContent='';
    document.getElementById('notifyTestModal').setAttribute('data-ch', key||'');
    openModal('notifyTestModal');
  }
  function closeNotifyTest(){ closeModal('notifyTestModal'); }
  function sendNotifyTest(){
    var key=document.getElementById('notifyTestModal').getAttribute('data-ch')||'';
    var content=document.getElementById('notifyTestContent').value||'';
    var box=document.getElementById('notifyTestResult');
    box.textContent='发送中…';
    fetch('/api/test_channel?channel='+encodeURIComponent(key),{method:'GET'}).then(function(r){return r.json();}).then(function(d){
      // test_channel 用统一 msg；若传入测试内容，可走 test_notify（按事件群发）。此处优先单渠道测试。
      if(d&&d.success) box.innerHTML='<span style="color:var(--ok,#07C160)">✓ 发送成功</span>'+(d.msg?'：'+esc(d.msg):'');
      else box.innerHTML='<span style="color:var(--err,#e5484d)">✗ 发送失败：'+esc(d&&d.msg||d&&d.error||'未知错误')+'</span>';
    }).catch(function(e){ box.innerHTML='<span style="color:var(--err,#e5484d)">✗ 异常：'+esc(e.message)+'</span>'; });
  }

  function bindCardClicks(){
    document.querySelectorAll('.dash-proto .ch-item').forEach(function(it){
      it.onclick=function(){ openNotifyDetail(it.getAttribute('data-ch')); };
    });
    document.querySelectorAll('.dash-proto .svc-box').forEach(function(it){
      it.onclick=function(){ var id=it.getAttribute('data-svc'); if(id) openSvcModal(id); };
    });
    document.querySelectorAll('.dash-proto .card').forEach(function(card){
      if(card.querySelector('.ch-item')||card.querySelector('.svc-box')) return;
      card.classList.add('clickable'); card.tabIndex=0;
      var toggle=function(){ var already=card.classList.contains('sel');
        document.querySelectorAll('.dash-proto .card.sel').forEach(function(c){c.classList.remove('sel');});
        if(!already) card.classList.add('sel'); };
      card.onclick=toggle;
      card.onkeydown=function(e){ if(e.key==='Enter'||e.key===' '){e.preventDefault();toggle();} };
    });
  }

  // ── 模态框按钮绑定（闭包内函数，必须用 JS 绑定而非 inline onclick）──
  function bindModalButtons(){
    var on=function(id,fn){ var el=document.getElementById(id); if(el) el.onclick=fn; };
    on('svcModalClose', closeSvcModal);
    on('notifyCfgClose', closeNotifyCfgModal);
    on('notifyCfgTest', function(){
      var key=document.getElementById('notifyCfgModal').getAttribute('data-ch')||'';
      var name=document.getElementById('notifyCfgTitle').textContent.replace(' · 通知渠道','');
      openNotifyTest(key, name);
    });
    on('notifyTestClose', closeNotifyTest);
    on('notifyTestClose2', closeNotifyTest);
    on('notifyTestSend', sendNotifyTest);
  }

  // ── 应用磁盘占用（留痕/小龙虾等目录，来自 /api/monitor/app_disk，带缓存）──
  function fmtBytes(n){
    if(!n || n<=0) return '0 B';
    var u=['B','KB','MB','GB','TB','PB'];
    var i=Math.floor(Math.log(n)/Math.log(1024));
    if(i<0) i=0; if(i>=u.length) i=u.length-1;
    var v=n/Math.pow(1024,i);
    return (i===0?n:(Math.round(v*10)/10))+' '+u[i];
  }
  function parseSize(str){
    if(!str || typeof str!=='string') return 0;
    var m=str.trim().match(/^([\d.]+)\s*([KMGTPE]?B?)$/i);
    if(!m) return 0;
    var n=parseFloat(m[1]); var u=(m[2]||'').toUpperCase().replace('B','');
    var f={'':1,'K':1024,'M':1048576,'G':1073741824,'T':1099511627776,'P':1125899906842624}[u]||1;
    return n*f;
  }
  var appDiskChart=null;
  var lastAppDisk={rows:[],total:0};
  function renderAppDiskBar(){
    if(!appDiskChart || !lastAppDisk.rows.length) return;
    var c2=CC();
    var names=lastAppDisk.rows.map(function(r){return r.name;});
    var maxV=Math.max.apply(null, lastAppDisk.rows.map(function(r){return r.value;}).concat([1]));
    // 取与 maxV 同数量级的 1.2 倍作为 X 轴上限（避免默认大一档导致条形过窄）
    var yMax=Math.max(1, Math.ceil(maxV*1.2));
    appDiskChart.setOption({
      backgroundColor:'transparent', textStyle:{color:c2.txt}, color:c2.palette,
      tooltip:{trigger:'axis', axisPointer:{type:'shadow'}, formatter:function(p){
        var r=p[0];
        var pct=lastAppDisk.total?((r.value/lastAppDisk.total)*100).toFixed(1):'0.0';
        return r.name+'<br/>大小: <b>'+fmtBytes(r.value)+'</b> ('+pct+'%)';
      }},
      grid:{left:78,right:36,top:6,bottom:6,containLabel:false},
      xAxis:{type:'value',min:0,max:Math.ceil(yMax),splitLine:{lineStyle:{color:c2.split}},
        axisLabel:{color:c2.leg,fontSize:9,formatter:function(v){return v<=0?'0':fmtBytes(v).replace(' ','');}},
        axisLine:{show:false}, axisTick:{show:false}},
      yAxis:{type:'category',data:names,axisLine:{show:false},axisTick:{show:false},
        axisLabel:{color:c2.txt,fontSize:10,interval:0,formatter:function(v){return v.length>8?v.slice(0,7)+'…':v;}}},
      series:[{
        type:'bar', data:lastAppDisk.rows.map(function(r,i){return {value:r.value,itemStyle:{color:c2.palette[i%c2.palette.length]}};}),
        barWidth:'50%',
        label:{show:true,position:'right',color:c2.txt,fontSize:9,formatter:function(p){return fmtBytes(p.value).replace(' ','');}},
        itemStyle:{borderRadius:[0,4,4,0]}
      }]
    }, true);
  }
  function loadAppDisk(){
    fetch('/api/monitor/app_disk', {credentials:'same-origin', cache:'no-store'})
      .then(r=>r.json())
      .then(d=>{
        var box=document.getElementById('app-disk-list');
        if(!box) return;
        // 接口返回未登录/错误（如 session 刚建立的竞态）：明确提示并 5 秒后重试
        if(d && (d.need_login || d.error)){
          box.innerHTML='<div class="empty">'+(d.error||'未登录，正在重试…')+'</div>';
          if(!loadAppDisk._retry){
            loadAppDisk._retry=true;
            setTimeout(function(){ loadAppDisk._retry=false; loadAppDisk(); }, 5000);
          }
          return;
        }
        var apps=(d&&d.apps)||[];
        apps=apps.filter(function(a){return a&&a.bytes>0;});
        if(!apps.length){ box.innerHTML='<div class="empty">暂无数据（磁盘读取中或目录为空）</div>'; return; }
        // 取 Top 10，其余合并为「其他」；按大小降序，用饼图展示
        var limit=10, total=apps.reduce(function(s,a){return s+(a.bytes||0);},0);
        apps.sort(function(a,b){return (b.bytes||0)-(a.bytes||0);});
        var top=apps.slice(0,limit), otherBytes=apps.slice(limit).reduce(function(s,a){return s+(a.bytes||0);},0);
        var rows=top.map(function(a){return {name:a.name||a.path, value:a.bytes};});
        if(otherBytes>0) rows.push({name:'其他', value:otherBytes});
        if(typeof echarts==='undefined'){ box.innerHTML='<div class="empty">图表库未加载</div>'; return; }
        box.innerHTML='';
        if(!appDiskChart){
          try{ appDiskChart=echarts.init(box); }
          catch(err){
            console.warn('appDiskChart init 失败',err);
            box.innerHTML='<div class="empty">图表初始化失败：'+ (err&&err.message||err) +'</div>';
            return;
          }
        }
        lastAppDisk={rows:rows,total:total};
        renderAppDiskBar();
        // 容器可能在 layout 未完成时为 0 高度，连续 resize 直到稳定（最多 1s）
        var _resTries=0;
        function _retryResize(){
          if(!appDiskChart) return;
          var rect=box.getBoundingClientRect();
          if(rect.width>0 && rect.height>0){ try{ appDiskChart.resize(); }catch(e){} return; }
          if(++_resTries>20) return;
          setTimeout(_retryResize, 50);
        }
        _retryResize();
      })
      .catch(function(e){
        console.warn('app_disk 加载失败',e);
        var box2=document.getElementById('app-disk-list');
        if(box2) box2.innerHTML='<div class="empty">读取失败：'+ (e&&e.message||e) +'</div>';
      });
  }

  // ── 主题跟随（页头 data-theme 变化）──
  function applyTheme(){ if(window.echarts){ Object.values(charts).forEach(function(c){c.clear();}); renderCharts(); renderAppDiskBar(); } }
  // 统一 resize：3 个实时趋势图 + 应用磁盘图
  function resizeAllCharts(){
    Object.values(charts).forEach(function(c){try{c.resize();}catch(e){}});
    if(appDiskChart){try{appDiskChart.resize();}catch(e){}}
  }
  window.addEventListener('resize', resizeAllCharts);
  window.addEventListener('storage',function(e){ if(e.key==='admin_theme'){ applyTheme(); setTimeout(resizeAllCharts,30); } });
  // 主题切换时也会重设容器尺寸（CSS 变量变化），再加一次 resize
  if(window.MutationObserver){ new MutationObserver(function(){applyTheme(); setTimeout(resizeAllCharts,30);}).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']}); }
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change',function(){applyTheme(); setTimeout(resizeAllCharts,30);});

  // ── 各数据卡片初始「加载中…」占位（页面骨架先出，数据异步填充）──
  var LOADING='加载中…';
  function markLoading(){
    ['m-cpu','m-mem','m-disk','m-uptime','i-host','i-uptime','n-domain','n-ipv4','n-ipv6',
     'nt-count','nt-total','sv-on','sv-warn','sv-off'].forEach(function(id){ var el=document.getElementById(id); if(el) el.textContent=LOADING; });
    var grid=document.getElementById('notify-grid'); if(grid) grid.innerHTML='<div class="empty-hint">加载中…</div>';
    var sgrid=document.getElementById('svc-grid'); if(sgrid) sgrid.innerHTML='<div class="empty-hint">加载中…</div>';
    // 应用磁盘占用：fetch 完成前显示空状态占位，避免空白卡片
    var adl=document.getElementById('app-disk-list'); if(adl) adl.innerHTML='<div class="empty">读取中…</div>';
  }

  // 第一行三个图表卡（.g-top）动态对齐到第三行信息卡（.g-3）的自然高度
  function syncTopChartsHeight(){
    try{
      var info=document.querySelector('.dash-proto .g-3 > .card');
      var tops=document.querySelectorAll('.dash-proto .g-top > .card');
      if(!info || !tops.length) return;
      var h=info.getBoundingClientRect().height;
      if(h>0){ tops.forEach(function(c){ c.style.minHeight=h+'px'; }); }
    }catch(e){}
  }
  window.addEventListener('resize', syncTopChartsHeight);
  // ── 启动 ──
  function init(){
    bindModalButtons();
    markLoading();
    waitEchartsRender(); // 图表：ECharts 就绪前显示「加载中…」，就绪后自动渲染    loadMonitor(); loadStatus(); loadNetwork(); loadNotify(); loadAppDisk();
    setInterval(loadMonitor, 5000);          // 实时指标（趋势/网络/CPU/概览）5 秒刷新
    setInterval(loadAppDisk, 60000);         // 磁盘占用较重，60 秒刷新一次
    // 系统运行时长每秒动态刷新
    if(_uptimeTimer) clearInterval(_uptimeTimer);
    _uptimeTimer=setInterval(_renderUptime, 1000);
    // 布局稳定后做一次 resize（处理 flex/grid 还没完成首次布局的情况）
    requestAnimationFrame(function(){ requestAnimationFrame(resizeAllCharts); });
    setTimeout(resizeAllCharts, 300);
    // 首屏布局稳定后，让第一行图表卡高度对齐信息卡
    requestAnimationFrame(function(){ requestAnimationFrame(syncTopChartsHeight); });
    setTimeout(syncTopChartsHeight, 400);
  }
  if(document.readyState!=='loading') init();
  else document.addEventListener('DOMContentLoaded',init);
})();

// 兼容 admin.js 旧调用（dashboard 已自包含初始化，以下为安全空壳，避免 ReferenceError）
window.initChart=function(){};
window.loadHistory=function(){};
window.loadStatus=loadStatus;
window.refreshMonitor=function(){};
window.startMonitorTimer=function(){};
