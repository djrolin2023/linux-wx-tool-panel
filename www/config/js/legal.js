/* ============================================================
   牛马护权 - 微信聊天证据整理与固化（最小可用原型）
   数据来源：MemoTrace 留痕接口
     - GET  /memotrace/api/contact_list  -> 联系人列表
     - POST /memotrace/api/search_messages -> 关键词检索
   法律边界：仅做证据整理与固化，不构成法律意见；
            法律依据列表标注"仅供参考"，导出文件附免责声明与 SHA256 校验码。
   ============================================================ */

var legalLoaded = false;
var legalCurrent = { wxid: '', name: '', keyword: '', rows: [] };

// 分步向导状态
var LEGAL_STEP_TITLES = ['法律依据','资格自测','对象与关键词','证据时间线','AI证据梳理','文书生成','法援指引','书面证据'];
var legalStep = 1;
var legalMaxStep = 1;        // 已解锁到的最大步
var legalQuizPassed = false; // 第②步自测是否已通过
var legalQuizConclusion = ''; // 第②步社保/公积金投诉结论（纯文本，回填进⑥文书）

function loadLegal(){
  if(!legalLoaded){
    legalLoaded = true;
    bindLegalEvents();
  }
  legalInitProvinceSelect();
  legalOnRelationChange(); // 初始按空关系隐藏缴纳选填区
  refreshLegalContacts();
  legalLoadEvidence();
  initLegalWizard();
}

// 省市区数据从 data/legal_regions.json 加载（支持在线更新/下发替换），不硬编码
var legalRegionsCache = null;   // { provinces:[{name,children}] }
var legalLawsCache = null;      // { common:[], provinces:{}, disputeTypes:{} }

// 初始化省份下拉（异步加载 JSON；失败回退内置最小集）
function legalInitProvinceSelect(){
  var sel = document.getElementById('legalQProvince');
  if(!sel) return;
  if(legalRegionsCache){ legalOnProvinceChange(); return; }
  sel.innerHTML = '<option value="">— 加载中… —</option>';
  fetch('/config/data/legal_regions.json', { cache:'no-store' })
    .then(function(r){ if(!r.ok) throw new Error('http '+r.status); return r.json(); })
    .then(function(d){
      legalRegionsCache = d;
      sel.innerHTML = '<option value="">— 请选择 —</option>';
      (d.provinces || []).forEach(function(p){
        var o = document.createElement('option'); o.value = p.name; o.textContent = p.name; sel.appendChild(o);
      });
      legalOnProvinceChange(); legalLoadLaws();
    })
    .catch(function(){
      sel.innerHTML = '<option value="">— 请选择 —</option>';
      ['北京市','上海市','广东省','江苏省','浙江省','四川省'].forEach(function(p){
        var o = document.createElement('option'); o.value = p; o.textContent = p; sel.appendChild(o);
      });
      legalOnProvinceChange(); legalLoadLaws();
    });
}

// 省份变化时刷新「城市」下拉（基于已加载的 legalRegionsCache）
function legalOnProvinceChange(){
  var prov = document.getElementById('legalQProvince');
  var region = document.getElementById('legalQRegion');
  if(!prov || !region) return;
  var p = prov.value;
  region.innerHTML = '';
  if(!p){ region.innerHTML = '<option value="">请先选择省份</option>'; legalOnCityChange(); return; }
  var hit = ((legalRegionsCache && legalRegionsCache.provinces) || []).filter(function(x){ return x.name === p; })[0];
  var cities = hit ? (hit.children || []) : [];
  if(!cities.length){ region.innerHTML = '<option value="">（该市/省直辖无细分）</option>'; }
  else { region.appendChild(new Option('请选择城市…', '')); cities.forEach(function(c){ region.appendChild(new Option(c.name, c.name)); }); }
  legalOnCityChange();
}

// 城市变化时刷新「县/区」下拉（四级联动第3级）
function legalOnCityChange(){
  var region = document.getElementById('legalQRegion');
  var county = document.getElementById('legalQCounty');
  if(!county) return;
  var prov = (document.getElementById('legalQProvince') || {}).value || '';
  var city = region ? region.value : '';
  county.innerHTML = '';
  if(!city){ county.innerHTML = '<option value="">请先选择城市</option>'; legalOnCountyChange(); return; }
  // 取该市下辖区县
  var counties = [];
  var hit = ((legalRegionsCache && legalRegionsCache.provinces) || []).filter(function(x){ return x.name === prov; })[0];
  if(hit){
    var ch = (hit.children || []).filter(function(x){ return x.name === city; })[0];
    counties = ch ? (ch.children || []) : [];
  }
  if(!counties.length){ county.innerHTML = '<option value="">（该市无细分区县，可不填）</option>'; }
  else { county.appendChild(new Option('请选择县/区…', '')); counties.forEach(function(c){ county.appendChild(new Option(c.name, c.name)); }); }
  legalOnCountyChange();
}

// 县/区变化时：填充「镇/街道」下拉（数据含 children 则可选，否则提示可手填）
function legalOnCountyChange(){
  var county = document.getElementById('legalQCounty');
  var town = document.getElementById('legalQTown');
  if(!town) return;
  var prov = (document.getElementById('legalQProvince') || {}).value || '';
  var city = (document.getElementById('legalQRegion') || {}).value || '';
  var countyVal = county ? county.value : '';
  town.innerHTML = '';
  // 取该县下镇/街道
  var towns = [];
  var hit = ((legalRegionsCache && legalRegionsCache.provinces) || []).filter(function(x){ return x.name === prov; })[0];
  if(hit){
    var ch = (hit.children || []).filter(function(x){ return x.name === city; })[0];
    if(ch){
      var co = (ch.children || []).filter(function(x){ return x.name === countyVal; })[0];
      towns = co ? (co.children || []) : [];
    }
  }
  if(!towns.length){ town.innerHTML = '<option value="">（该区县无细分，可手填）</option>'; return; }
  town.appendChild(new Option('请选择镇/街道…', ''));
  towns.forEach(function(t){ town.appendChild(new Option(t.name, t.name)); });
}

// 法规库加载（本地预置 json 优先，不占用模型/联网）
function legalLoadLaws(){
  if(legalLawsCache) return Promise.resolve(legalLawsCache);
  return fetch('/config/data/legal_laws.json', { cache:'no-store' })
    .then(function(r){ if(!r.ok) throw new Error('http '+r.status); return r.json(); })
    .then(function(d){ legalLawsCache = d; legalOnCityChange(); return d; })
    .catch(function(){ legalLawsCache = { common:[], provinces:{}, disputeTypes:{} }; return legalLawsCache; });
}

// 按 省→市→县/区→镇/街道 四级回退合并本地法规要点（越具体越后附加）
function legalLookupLaws(province, city, county, town){
  var laws = legalLawsCache || { common:[], provinces:{} };
  var out = [];
  if(laws.common) out = out.concat(laws.common);
  var p = province && laws.provinces ? laws.provinces[province] : null;
  if(p && p.laws) out = out.concat(p.laws);
  if(p && p.cities && city && p.cities[city]){
    var c = p.cities[city];
    if(c.laws) out = out.concat(c.laws);
    if(c.counties && county && c.counties[county]){
      var co = c.counties[county];
      if(co.laws) out = out.concat(co.laws);
    }
    if(c.towns && town && c.towns[town] && c.towns[town].laws) out = out.concat(c.towns[town].laws);
  }
  var seen = {}; var uniq = [];
  out.forEach(function(s){ if(s && !seen[s]){ seen[s]=1; uniq.push(s); } });
  return uniq;
}

// ---- 分步向导 ----
function initLegalWizard(){
  legalStep = 1; legalMaxStep = 1; legalQuizPassed = false;
  renderLegalSteps();
  showLegalStep(1);
}
function renderLegalSteps(){
  var box = document.getElementById('legalSteps');
  if(!box) return;
  // 步骤条只列可走流程 ②~⑧（对应卡片 data-step 2..8）；①为法律依据速查入口，不在条内
  var steps = [2,3,4,5,6,7,8];
  box.innerHTML = steps.map(function(n){
    var t = LEGAL_STEP_TITLES[n - 2] || ('第'+n+'步');
    var cls = 'legal-step-item';
    if(n === legalStep) cls += ' active';
    else if(n < legalStep) cls += ' done';
    if(n > legalMaxStep) cls += ' locked';
    return '<span class="'+cls+'" data-go="'+n+'" onclick="legalGoStep('+n+')">'
      + '<span class="num">'+n+'</span>'+t+'</span>';
  }).join('');
}
function showLegalStep(n){
  if(n < 1 || n > LEGAL_STEP_TITLES.length) return;
  legalStep = n;
  document.querySelectorAll('.legal-card[data-step]').forEach(function(c){
    c.classList.toggle('show', c.getAttribute('data-step') === String(n));
  });
  // 导航按钮状态
  var prev = document.getElementById('legalPrevBtn');
  var next = document.getElementById('legalNextBtn');
  if(prev) prev.style.display = (n === 1) ? 'none' : '';
  if(next) next.textContent = (n === LEGAL_STEP_TITLES.length) ? '完成' : '下一步 →';
  renderLegalSteps();
  // 进入第④步时若有已检索结果，带参重新渲染（关键词正确显示）
  if(n === 4 && legalCurrent.rows && legalCurrent.rows.length){ renderLegalTimeline(legalCurrent.rows, legalCurrent.keyword); }
  // 进入第⑥步：把第②步的社保/公积金投诉结论与待遇要素回填，避免重复填写
  if(n === 6){
    legalFillDocFromQuiz();
    legalComputeDocAmounts();
  }
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
function legalGoStep(n){
  if(n > legalMaxStep) return;   // 未解锁不可跳
  showLegalStep(n);
}
function legalPrev(){ if(legalStep > 1) showLegalStep(legalStep - 1); }
function legalNext(){
  // 校验当前步
  if(legalStep === 2){
    if(!legalQuizPassed){ showAlert('请先在第②步点「开始判断」并通过自测（系统判断可申请仲裁/法援）后再继续','error'); return; }
  } else if(legalStep === 3){
    if(!collectLegalWxids().length){ showAlert('请先在③选择对方当事人','error'); return; }
  } else if(legalStep === 4){
    if(!legalCurrent.rows.length){ showAlert('请先在④点「检索时间线」获取聊天记录','error'); return; }
  } else if(legalStep === 6){
    var ap = document.getElementById('legalDocApplicant');
    var re = document.getElementById('legalDocRespondent');
    if(ap && !ap.value.trim()){ showAlert('请填写文书「申请人姓名/名称」','error'); return; }
    if(re && !re.value.trim()){ showAlert('请填写文书「被申请人（单位）名称」','error'); return; }
  }
  if(legalStep < LEGAL_STEP_TITLES.length){
    legalMaxStep = Math.max(legalMaxStep, legalStep + 1);
    showLegalStep(legalStep + 1);
  } else {
    showAlert('已到最后一步。可在此上传书面证据或返回前序步骤补充。','info');
  }
}

function bindLegalEvents(){
  // 关键词快捷标签：多选切换
  document.getElementById('legalChips').addEventListener('click', function(e){
    var chip = e.target.closest('.legal-chip');
    if(!chip) return;
    chip.classList.toggle('active');
    renderLegalSelected();
  });
  // 手动输入框：输入/清空时同步已选展示（逗号/空格分词）
  document.getElementById('legalKeyword').addEventListener('input', renderLegalSelected);
  // 当事人浮层开关
  var cBtn = document.getElementById('legalContactBtn');
  var cPop = document.getElementById('legalContactPop');
  cBtn.addEventListener('click', function(e){
    e.stopPropagation();
    cPop.style.display = (cPop.style.display === 'none' || !cPop.style.display) ? 'block' : 'none';
  });
  cPop.addEventListener('click', function(e){ e.stopPropagation(); });
  cPop.addEventListener('change', function(e){
    if(e.target.matches('input[type=checkbox]')) renderLegalContactSelected();
  });
  document.getElementById('legalContactSearch').addEventListener('input', function(e){
    renderLegalContactList(e.target.value);
  });
  // 点击空白处关闭浮层
  document.addEventListener('click', function(){ cPop.style.display = 'none'; });
  // 已选当事人取消
  document.getElementById('legalContactSelected').addEventListener('click', function(e){
    var del = e.target.getAttribute('data-del-c');
    if(!del) return;
    var cb = document.querySelector('#legalContactPop input[data-wxid="'+escAttr(del)+'"]');
    if(cb) cb.checked = false;
    renderLegalContactSelected();
  });
  document.getElementById('legalSearchBtn').addEventListener('click', legalSearch);
  document.getElementById('legalDirFilter').addEventListener('change', applyLegalDirFilter);
  document.getElementById('legalExportHtml').addEventListener('click', legalExportHtml);
  document.getElementById('legalExportPdf').addEventListener('click', legalExportPdf);
  document.getElementById('legalCopy').addEventListener('click', legalCopyText);
  document.getElementById('legalAiBtn').addEventListener('click', legalAiSummarize);
  document.getElementById('legalAiCopy').addEventListener('click', legalCopyAi);
  var memoSave = document.getElementById('legalMemoSaveBtn');
  if(memoSave) memoSave.addEventListener('click', legalMemoSave);
  var memoSearch = document.getElementById('legalMemoSearchBtn');
  if(memoSearch) memoSearch.addEventListener('click', legalMemoSearch);
  var memoRefresh = document.getElementById('legalMemoRefreshBtn');
  if(memoRefresh) memoRefresh.addEventListener('click', function(){ legalMemoSearch(true); });
  document.getElementById('legalDocBtn').addEventListener('click', legalGenerateDoc);
  document.getElementById('legalDocCopy').addEventListener('click', legalCopyDoc);
  var docType = document.getElementById('legalDocType');
  function updateDocTip(){ var t = LEGAL_DOC_TEMPLATES[docType.value]; var tip = document.getElementById('legalDocTip'); if(t&&tip) tip.textContent = t.tip; }
  docType.addEventListener('change', updateDocTip);
  updateDocTip();
}

// 收集所有关键词：快捷标签已选项 + 输入框手动词（逗号/空格/顿号分隔），去重
function collectLegalKeywords(){
  var set = {};
  document.querySelectorAll('#legalChips .legal-chip.active').forEach(function(c){
    var k = (c.getAttribute('data-k')||'').trim();
    if(k) set[k] = true;
  });
  var typed = document.getElementById('legalKeyword').value.trim();
  if(typed){
    typed.split(/[,，\s、]+/).forEach(function(p){
      p = p.trim();
      if(p) set[p] = true;
    });
  }
  return Object.keys(set);
}

// 已选词展示（含可点 × 取消）
function renderLegalSelected(){
  var box = document.getElementById('legalSelected');
  var wrap = document.getElementById('legalSelWrap');
  var keys = collectLegalKeywords();
  if(!keys.length){ wrap.style.display = 'none'; box.innerHTML = ''; return; }
  wrap.style.display = '';
  box.innerHTML = keys.map(function(k){
    return '<span class="legal-chip active" data-sel="'+escAttr(k)+'">'+escHtml(k)+' <b style="cursor:pointer" data-del="'+escAttr(k)+'">×</b></span>';
  }).join('');
}
// 取消某已选词
document.getElementById('legalSelected').addEventListener('click', function(e){
  var del = e.target.getAttribute('data-del');
  if(!del) return;
  // 若是快捷标签则取消其 active；否则从输入框移除该词
  var chip = document.querySelector('#legalChips .legal-chip[data-k="'+escAttr(del)+'"]');
  if(chip){ chip.classList.remove('active'); }
  else {
    var inp = document.getElementById('legalKeyword');
    var parts = inp.value.split(/[,，\s、]+/).filter(function(p){ return p.trim() && p.trim() !== del; });
    inp.value = parts.join('，');
  }
  renderLegalSelected();
});

// ---- 拉取联系人（多选）----
var legalContactList = [];
function refreshLegalContacts(){
  var pop = document.getElementById('legalContactPop');
  var btn = document.getElementById('legalContactBtn');
  var listBox = document.getElementById('legalContactListBox');
  listBox.innerHTML = '加载联系人中…';
  fetch('/memotrace/api/contact_list?t=' + Date.now())
    .then(function(r){ return r.json(); })
    .then(function(d){
      var list = (d && d.contacts) || [];
      legalContactList = list;
      if(!list.length){
        listBox.innerHTML = '<div style="padding:8px;color:var(--text-secondary)">暂无联系人（请先在「留痕」连接数据库）</div>';
        document.getElementById('legalContactStat').textContent = '';
        return;
      }
      renderLegalContactList('');
      document.getElementById('legalContactStat').textContent = '共 '+list.length+' 位（可多选）';
    })
    .catch(function(){ listBox.innerHTML = '<div style="padding:8px;color:#e55">获取失败</div>'; });
}

// 渲染联系人复选列表（可按关键词过滤）
function renderLegalContactList(filter){
  var listBox = document.getElementById('legalContactListBox');
  var f = (filter||'').trim().toLowerCase();
  var list = legalContactList.filter(function(c){
    if(!f) return true;
    return (c.name||'').toLowerCase().indexOf(f) >= 0 || (c.wxid||'').toLowerCase().indexOf(f) >= 0;
  });
  if(!list.length){ listBox.innerHTML = '<div style="padding:8px;color:var(--text-secondary)">无匹配联系人</div>'; return; }
  listBox.innerHTML = list.map(function(c){
    return '<label class="legal-chk"><input type="checkbox" data-wxid="'+escAttr(c.wxid)+'" data-name="'+escAttr(c.name)+'"> '+escHtml(c.name)+'（'+c.msg_count+'条）</label>';
  }).join('');
  // 恢复已勾选状态
  var checked = collectLegalWxids();
  checked.forEach(function(w){
    var cb = listBox.querySelector('input[data-wxid="'+escAttr(w)+'"]');
    if(cb) cb.checked = true;
  });
}

// 收集已选当事人 wxid（空数组表示全部对话）
function collectLegalWxids(){
  var set = {};
  document.querySelectorAll('#legalContactPop input[type=checkbox]:checked').forEach(function(cb){
    var w = cb.getAttribute('data-wxid');
    if(w) set[w] = true;
  });
  return Object.keys(set);
}

// 已选当事人展示
function renderLegalContactSelected(){
  var box = document.getElementById('legalContactSelected');
  var wrap = document.getElementById('legalContactSelWrap');
  var wxids = collectLegalWxids();
  var label = document.getElementById('legalContactBtn');
  if(!wxids.length){
    wrap.style.display = 'none'; box.innerHTML = '';
    label.textContent = '选择对方当事人（可多选）▾';
    return;
  }
  wrap.style.display = '';
  label.textContent = '已选 '+wxids.length+' 位对方 ▾';
  box.innerHTML = wxids.map(function(w){
    var cb = document.querySelector('#legalContactPop input[data-wxid="'+escAttr(w)+'"]');
    var nm = cb ? cb.getAttribute('data-name') : w;
    return '<span class="legal-chip active" data-wxid="'+escAttr(w)+'">'+escHtml(nm)+' <b style="cursor:pointer" data-del-c="'+escAttr(w)+'">×</b></span>';
  }).join('');
}

// ---- 检索时间线 ----
function legalSearch(){
  var wxids = collectLegalWxids();
  var kws = collectLegalKeywords();
  if(!kws.length){ showAlert('请选择或输入至少一个关键词','error'); return; }
  var num = parseInt(document.getElementById('legalNum').value, 10) || 50;
  var btn = document.getElementById('legalSearchBtn');
  btn.disabled = true; btn.textContent = '检索中…';
  fetch('/memotrace/api/search_messages', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({ wxids: wxids, keywords: kws, num: num, max_len: 500 })
  })
    .then(function(r){ return r.json(); })
    .then(function(d){
      btn.disabled = false; btn.textContent = '检索时间线';
      if(d.error){ showAlert(d.error,'error'); return; }
      var rows = (d.dialogs || []).slice();
      // 按时间排序（字符串 YYYY-MM-DD HH:MM:SS 可直接比较）
      rows.sort(function(a,b){ return (a.time||'').localeCompare(b.time||''); });
      var partyNames = wxids.length ? wxids.map(function(w){ return selName(w); }).join('、') : '全部对话';
      legalCurrent = { wxids: wxids, name: partyNames, keyword: kws.join(' / '), rows: rows, _perNum: num,
                       dispute: (document.getElementById('legalQType')||{}).value || '',
                       prov: (document.getElementById('legalQProvince')||{}).value || '',
                       city: (document.getElementById('legalQRegion')||{}).value || '',
                       county: (document.getElementById('legalQCounty')||{}).value || '',
                       town: (document.getElementById('legalQTown')||{}).value || '' };
      renderLegalTimeline(rows, kws);
      legalRenderLawMatch(kws, legalCurrent.prov, legalCurrent.city);
      var memoBtn = document.getElementById('legalMemoSaveBtn');
      if(memoBtn) memoBtn.disabled = !rows.length;
    })
    .catch(function(){ btn.disabled=false; btn.textContent='检索时间线'; showAlert('检索失败','error'); });
}

// 关键词 → 法律法规确定性匹配（本地库，不依赖大模型）
function legalRenderLawMatch(kws, prov, city){
  var box = document.getElementById('legalLawMatch');
  if(!box) return;
  box.style.display = 'block';
  box.innerHTML = '<h4>⚖ 关键词命中的法律依据（自动匹配）</h4><div class="lm-law">正在匹配…</div>';
  fetch('/api/legal_law_match', {
    method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: 'keywords=' + encodeURIComponent(kws.join(',')) + '&province=' + encodeURIComponent(prov||'') + '&city=' + encodeURIComponent(city||'') + '&town=' + encodeURIComponent((legalCurrent&&legalCurrent.town)||'')
  })
  .then(function(r){ return r.json(); })
  .then(function(d){
    if(!d || !d.hits || !d.hits.length){
      box.innerHTML = '<h4>⚖ 关键词命中的法律依据（自动匹配）</h4><div class="lm-law">未匹配到相关法条，请尝试「工资/加班/社保/合同/辞退」等关键词，或在第①步查看完整法律依据。</div>';
      return;
    }
    var html = '<h4>⚖ 关键词命中的法律依据（自动匹配）</h4>';
    d.hits.forEach(function(h){
      html += '<div style="margin:8px 0"><span class="lm-kw">' + escHtml(h.keyword) + '</span> ';
      (h.tags||[]).forEach(function(t){ html += '<span class="lm-tag">' + escHtml(t) + '</span>'; });
      (h.laws||[]).forEach(function(l){ html += '<div class="lm-law">' + escHtml(l) + '</div>'; });
      if(h.path) html += '<div class="lm-path">➜ 处理路径：' + escHtml(h.path) + '</div>';
      html += '</div>';
    });
    if(d.area_laws && d.area_laws.length){
      html += '<div class="lm-path">📍 当地补充：' + escHtml(d.area_laws.slice(0,3).join(' ')) + '</div>';
    }
    if(d.evidence_checklist && d.evidence_checklist.length){
      html += '<div class="lm-path"><b>📎 建议准备的证据：</b><ul style="margin:6px 0 0 18px;padding:0">';
      d.evidence_checklist.forEach(function(ev){ html += '<li style="margin:2px 0">' + escHtml(ev) + '</li>'; });
      html += '</ul></div>';
    }
    box.innerHTML = html;
  })
  .catch(function(){ box.innerHTML = '<h4>⚖ 关键词命中的法律依据</h4><div class="lm-law">匹配服务暂不可用</div>'; });
}

function selName(wxid){
  var hit = legalContactList.filter(function(c){ return c.wxid === wxid; })[0];
  return hit ? hit.name : wxid;
}

function renderLegalTimeline(rows, kw){
  var box = document.getElementById('legalTimeline');
  var stat = document.getElementById('legalResultStat');
  var exportBar = document.getElementById('legalExportBar');
  var hashBox = document.getElementById('legalHashBox');
  var filterRow = document.getElementById('legalFilterRow');
  var visStat = document.getElementById('legalVisibleStat');
  hashBox.style.display = 'none'; hashBox.textContent = '';
  var kwLabel = Array.isArray(kw) ? kw.join(' / ') : kw;
  if(!rows.length){
    box.innerHTML = '<div class="legal-empty">未检索到含「'+escHtml(kwLabel)+'」的对话记录。</div>';
    stat.textContent = ''; exportBar.style.display = 'none'; filterRow.style.display = 'none';
    return;
  }
  // 多当事人时才显示归属标签
  var multiParty = (legalCurrent && legalCurrent.wxids && legalCurrent.wxids.length > 1);
  box.innerHTML = rows.map(function(r){
    var dir = (r.is_send == 1 || r.is_send === true) ? 'me' : 'other';
    var who = dir === 'me' ? '我方' : escHtml(r.contact || r.wxid || '对方');
    var party = (multiParty && dir === 'other') ? '<span class="legal-party" title="'+escAttr(r.contact||r.wxid||'')+'">'+escHtml(r.contact||r.wxid||'对方')+'</span>' : '';
    var mk = r.matched_keyword ? '<span class="legal-kw">'+escHtml(r.matched_keyword)+'</span>' : '';
    return '<div class="legal-msg" data-dir="'+dir+'">'+
      '<span class="who '+dir+'">'+who+'</span>'+
      party +
      '<span class="tm">'+escHtml(r.time||'')+'</span>'+
      '<span class="tx">'+escHtml(r.text||'')+mk+'</span>'+
    '</div>';
  }).join('');
  var perNum = (legalCurrent && legalCurrent._perNum) ? legalCurrent._perNum : '';
  var kwCount = Array.isArray(kw) ? kw.length : (kw ? 1 : 0);
  var partyCount = (legalCurrent && legalCurrent.wxids) ? legalCurrent.wxids.length : 0;
  var partyLabel = partyCount ? (partyCount + ' 位对方') : '全部对话';
  stat.textContent = '合并命中 '+rows.length+' 条（每词条数 '+perNum+'，'+partyLabel+'，'+kwCount+' 个词）';
  exportBar.style.display = 'flex';
  filterRow.style.display = 'flex';
  visStat.textContent = '显示 '+rows.length+' 条';
  var aiBtn = document.getElementById('legalAiBtn');
  aiBtn.disabled = false; aiBtn.textContent = 'AI 证据梳理';
  document.getElementById('legalAiResult').style.display = 'none';
  document.getElementById('legalAiResult').innerHTML = '';
  var docBtn = document.getElementById('legalDocBtn');
  docBtn.disabled = false; docBtn.textContent = '生成文书';
  document.getElementById('legalDocResult').style.display = 'none';
  document.getElementById('legalDocResult').innerHTML = '';
}

// 发送方筛选
function applyLegalDirFilter(){
  var f = document.getElementById('legalDirFilter').value;
  var msgs = document.querySelectorAll('#legalTimeline .legal-msg');
  var n = 0;
  msgs.forEach(function(el){
    var show = (f === 'all') || (f === el.getAttribute('data-dir'));
    el.style.display = show ? '' : 'none';
    if(show) n++;
  });
  var vs = document.getElementById('legalVisibleStat');
  if(vs) vs.textContent = '显示 '+n+' 条';
}

// ---- 导出 HTML（带 SHA256 校验 + 免责声明）----
function legalExportHtml(){
  if(!legalCurrent.rows.length){ return; }
  var html = buildLegalHtml(legalCurrent);
  var blob = new Blob([html], {type:'text/html;charset=utf-8'});
  var url = URL.createObjectURL(blob);
  var a = document.createElement('a');
  var safeName = (legalCurrent.name + '_' + legalCurrent.keyword).replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 80) || '证据';
  a.href = url; a.download = '维权证据_'+safeName+'_'+stamp()+'.html';
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
  // 计算 SHA256 展示
  crypto.subtle.digest('SHA-256', new TextEncoder().encode(html)).then(function(buf){
    var hex = buf2hex(buf);
    var hb = document.getElementById('legalHashBox');
    hb.style.display = 'block';
    hb.textContent = '✅ 已导出。本文件 SHA256 校验码（用于证明导出后未被篡改）：\n'+hex;
  });
}

// ---- 导出 PDF（调用浏览器打印）----
function legalExportPdf(){
  if(!legalCurrent.rows.length){ return; }
  // 打开新窗口打印，避免污染当前页面样式
  var w = window.open('', '_blank');
  if(!w){ showAlert('浏览器拦截了打印窗口，请允许弹出','error'); return; }
  w.document.open();
  w.document.write(buildLegalHtml(legalCurrent, true));
  w.document.close();
  setTimeout(function(){ w.focus(); w.print(); }, 400);
}

// ---- 复制纯文本 ----
function legalCopyText(){
  if(!legalCurrent.rows.length){ return; }
  var lines = legalCurrent.rows.map(function(r){
    var dir = (r.is_send==1||r.is_send===true) ? '我方' : (r.contact||r.wxid||'对方');
    return '['+(r.time||'')+'] '+dir+'：'+(r.text||'');
  });
  if(legalEvidenceList.length){
    lines.push('');
    lines.push('—————— 书面证据清单（独立证据）——————');
    legalEvidenceList.forEach(function(e, i){
      lines.push((i+1)+'. '+e.filename+(e.note?('（'+e.note+'）'):'')+
        '，大小'+legalFmtSize(e.size)+'，SHA256:'+e.sha256);
    });
  }
  navigator.clipboard.writeText(lines.join('\n')).then(function(){
    showAlert('已复制 '+legalCurrent.rows.length+' 条聊天记录'+(legalEvidenceList.length?(' + '+legalEvidenceList.length+' 项书面证据'):'')+' 到剪贴板','success');
  }).catch(function(){ showAlert('复制失败，请手动选择','error'); });
}

// ---- 构造独立 HTML ----
function buildLegalHtml(data, forPrint){
  var rowsHtml = data.rows.map(function(r){
    var dir = (r.is_send==1||r.is_send===true) ? '我方' : escHtml(r.contact||r.wxid||'对方');
    return '<div class="m"><span class="who">'+(r.is_send==1||r.is_send===true?'我方':escHtml(dir))+
      '</span><span class="tm">'+escHtml(r.time||'')+'</span><span class="tx">'+escHtml(r.text||'')+'</span></div>';
  }).join('');
  var eviHtml = '';
  if(legalEvidenceList.length){
    eviHtml = '<h2 style="font-size:16px;margin:28px 0 10px">书面证据清单（独立证据）</h2>'+
      '<table class="evi" style="width:100%;border-collapse:collapse;font-size:13px">'+
      '<thead><tr style="background:#fafafa;text-align:left"><th style="border:1px solid #eee;padding:6px 8px">序号</th>'+
      '<th style="border:1px solid #eee;padding:6px 8px">文件名</th><th style="border:1px solid #eee;padding:6px 8px">说明</th>'+
      '<th style="border:1px solid #eee;padding:6px 8px">大小</th><th style="border:1px solid #eee;padding:6px 8px">SHA256 校验码</th></tr></thead><tbody>'+
      legalEvidenceList.map(function(e, i){
        return '<tr><td style="border:1px solid #eee;padding:6px 8px">'+(i+1)+'</td>'+
          '<td style="border:1px solid #eee;padding:6px 8px">'+escHtml(e.filename)+'</td>'+
          '<td style="border:1px solid #eee;padding:6px 8px">'+escHtml(e.note||'—')+'</td>'+
          '<td style="border:1px solid #eee;padding:6px 8px">'+legalFmtSize(e.size)+'</td>'+
          '<td style="border:1px solid #eee;padding:6px 8px;font-family:monospace;font-size:11px;word-break:break-all">'+escHtml(e.sha256)+'</td></tr>';
      }).join('')+'</tbody></table>'+
      '<p style="font-size:12px;color:#874d00;margin-top:6px">※ 上述书面证据为独立于微信聊天记录的材料（如公司未交付的劳动合同、自愿放弃社保承诺书等）。'+
      '提交时请附对应原件/照片，SHA256 校验码用于证明「自导出后未被替换」。</p>';
  }
  var now = new Date().toLocaleString('zh-CN');
  return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'+
    '<title>微信聊天证据 - '+escHtml(data.name)+' - '+escHtml(data.keyword)+'</title>'+
    '<style>body{font-family:-apple-system,"Microsoft YaHei",sans-serif;max-width:900px;margin:20px auto;padding:0 16px;color:#222}'+
    '.head{background:#fafafa;border:1px solid #eee;border-radius:8px;padding:14px 18px;margin-bottom:16px}'+
    '.head h1{font-size:18px;margin:0 0 8px}.meta{font-size:13px;color:#666;line-height:1.8}'+
    '.disc{background:#fffbe6;border:1px solid #ffe58f;border-left:4px solid #faad14;padding:10px 14px;font-size:12.5px;color:#874d00;border-radius:6px;margin-bottom:16px}'+
    '.m{display:flex;gap:10px;padding:7px 0;border-bottom:1px dashed #eee;font-size:14px;align-items:flex-start}'+
    '.who{font-weight:600;min-width:90px}.who.me{color:#1677ff}.tm{color:#999;font-size:12px;min-width:140px}.tx{flex:1;word-break:break-all}'+
    '@media print{.disc{break-inside:avoid}}'+
    '</style></head><body>'+
    '<div class="head"><h1>微信聊天记录证据（固化导出）</h1>'+
    '<div class="meta">对方当事人 / 对话对象：'+escHtml(data.name)+'<br>'+
    '检索关键词：'+escHtml(data.keyword)+'<br>'+
    '命中条目：'+data.rows.length+' 条'+(legalEvidenceList.length?('；书面证据 '+legalEvidenceList.length+' 项'):'')+'<br>导出时间：'+now+'</div></div>'+
    '<div class="disc"><b>免责声明：</b>本文件由「维权助手」工具自动导出，仅用于聊天证据的<b>整理与固化</b>，'+
    '不构成法律意见。内容真实性由聊天记录原始数据决定，所列法律依据仅供参考，建议就个案咨询专业律师。'+
    '本文件 SHA256 校验码可证明「自导出后未被篡改」。</div>'+
    '<div class="list">'+rowsHtml+'</div>'+ eviHtml +
    '<p style="margin-top:24px;font-size:12px;color:#999">本导出文件由 乾明Linux微信运维管理面板 · 维权助手 生成</p>'+
    '</body></html>';
}

// ---- AI 证据梳理（小龙虾）----
function legalAiSummarize(){
  if(!legalCurrent.rows.length){ return; }
  var btn = document.getElementById('legalAiBtn');
  var box = document.getElementById('legalAiResult');
  var stat = document.getElementById('legalAiStat');
  var copyBtn = document.getElementById('legalAiCopy');
  btn.disabled = true; btn.textContent = 'AI 梳理中…（约 10-60s）';
  stat.textContent = '调用小龙虾中…';
  // 构造证据文本：限量（最多60条，优先对方发言），每条截断 180 字，避免免费模型超时
  var rows = legalCurrent.rows.slice();
  if(rows.length > 60){
    var others = rows.filter(function(r){ return !(r.is_send==1||r.is_send===true); });
    var mes = rows.filter(function(r){ return (r.is_send==1||r.is_send===true); });
    rows = others.slice(0, 60);
    if(rows.length < 60){ rows = rows.concat(mes.slice(0, 60 - rows.length)); }
  }
  var evidence = rows.map(function(r){
    var dir = (r.is_send==1||r.is_send===true) ? '我方' : (r.contact||r.wxid||'对方');
    var t = (r.text||'').slice(0, 180);
    return '['+(r.time||'')+'] '+dir+'：'+t;
  }).join('\n');
  var eviText = legalEvidenceText();
  if(eviText){ evidence += '\n\n【另附书面证据（独立于聊天记录）】\n' + eviText; }
  var prompt = '你是劳动仲裁证据整理助手。以下是从微信聊天记录中检索关键词「'+legalCurrent.keyword+
    '」命中的 '+rows.length+' 条对话（对方：'+legalCurrent.name+'）。\n\n'+
    '请完成一份「证据梳理草稿」，用中文、分三段（用###小标题）：\n'+
    '### 一、争议事实归纳\n概括这些对话反映的核心事实（如欠薪、违法解除、加班未付酬等）。\n'+
    '### 二、证据与要件对应\n逐条说明哪些对话能佐证哪个事实，并指出可援引的法律方向（如《劳动合同法》相关条文，不下确定结论）。\n'+
    '### 三、提交仲裁注意事项\n提示此类电子证据在真实性、完整性、时间戳方面的注意点。\n\n'+
    '结尾必须写明：「以上内容仅供参考，建议咨询专业律师」。\n\n'+
    '证据如下：\n'+evidence;
  fetch('/api/openclaw/ask', {
    method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: 'prompt=' + encodeURIComponent(prompt) + '&timeout=180'
  })
    .then(function(r){ return r.json(); })
    .then(function(d){
      btn.disabled = false; btn.textContent = 'AI 证据梳理';
      stat.textContent = '基于小龙虾（OpenClaw）';
      if(!d.success){ box.style.display='block'; box.innerHTML = '<div class="legal-empty" style="color:var(--danger)">AI 调用失败：'+(d.error||'未知错误')+'</div>'; copyBtn.style.display='none'; return; }
      box.style.display = 'block';
      box.innerHTML = '<div class="legal-ai-out">'+markedText(d.text||'（无返回内容）')+'</div>';
      copyBtn.style.display = ''; copyBtn.dataset.txt = d.text || '';
    })
    .catch(function(){ btn.disabled=false; btn.textContent='AI 证据梳理'; stat.textContent='基于小龙虾（OpenClaw）';
      box.style.display='block'; box.innerHTML='<div class="legal-empty" style="color:var(--danger)">请求异常，请检查小龙虾网关状态</div>'; copyBtn.style.display='none'; });
}

// 复制 AI 结果
function legalCopyAi(){
  var t = document.getElementById('legalAiCopy').dataset.txt || '';
  if(!t) return;
  navigator.clipboard.writeText(t).then(function(){ showAlert('已复制 AI 梳理结果','success'); })
    .catch(function(){ showAlert('复制失败，请手动选择','error'); });
}

// ---- 文书生成（小龙虾）----
var LEGAL_DOC_TEMPLATES = {
  arbitration: { title:'劳动仲裁申请书', tip:'含申请人/被申请人信息、仲裁请求、事实与理由，供向劳动争议仲裁委员会提交。' },
  resign: { title:'被迫解除劳动合同通知书', tip:'适用于用人单位欠薪、未缴社保、违法调岗等情形，依据《劳动合同法》第38条提出解除。' },
  complaint: { title:'劳动保障监察投诉书', tip:'向劳动监察大队投诉用人单位违法行为，促其责令整改/处罚。' },
  appeal: { title:'补发工资/赔偿金催告函', tip:'发给用人单位的催告函，作为后续主张权利、中断时效的书面证据。' },
  legalaid: { title:'法律援助申请表', tip:'向法律援助机构申请免费律师代理，附经济困难说明与证据材料清单（农民工讨薪等情形可免经济困难核查）。' }
};
// ---- 本地兜底文书模板（OpenClaw AI 不可用时使用）----
function _fmtDate(d){ d = d || new Date(); return d.getFullYear()+'-'+('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2); }

function genArbitrationDoc(f){
  var today = f.today || _fmtDate();
  var pos = f.fact && /担任[^，,。\n]{2,20}/.exec(f.fact);
  var position = pos ? pos[0].replace(/^担任/, '') : '【岗位，如：客服、车间工人等】';
  var addrLine = (f.areaTxt || '').trim() || '【申请人住址】';
  var claims = f.claims ? f.claims.trim() : '【仲裁请求，如：1. 裁决支付拖欠工资 XX 元；2. 裁决支付经济补偿金 XX 元；…】';
  var amountLine = f.baseSalary ? '月工资 ' + f.baseSalary + ' 元' : '月工资 【X】 元';
  var factBody = f.fact ? f.fact.trim() : '（请在此处简述入职岗位、工资发放、争议发生经过等事实）';
  return '仲裁申请书\n'
    + '\n'
    + '申请人：' + f.applicant + (f.applicantId ? '，身份证号：' + f.applicantId : '') + '\n'
    + '住址：' + addrLine + '    联系电话：【请填写联系电话】\n'
    + '\n'
    + '被申请人：' + f.respondent + (f.credit ? '（统一社会信用代码：' + f.credit + '）' : '') + '\n'
    + '住所地：' + (f.addr || '【公司住所地/注册地址】') + '    法定代表人：【法定代表人姓名】\n'
    + '\n'
    + '仲裁请求：\n'
    + claims + '\n'
    + '\n'
    + '事实与理由：\n'
    + '申请人于 ' + (f.hireDate || '【入职日期】') + ' 入职被申请人处，担任 ' + position + ' 职务，' + amountLine + '。\n'
    + (f.leaveDate ? '于 ' + f.leaveDate + ' 离开公司。\n' : '')
    + '\n'
    + factBody + '\n'
    + '\n'
    + '综上，被申请人的行为已违反劳动法律法规，损害了申请人的合法权益。\n'
    + '现依法申请劳动仲裁，恳请仲裁委员会依法裁决。\n'
    + '\n'
    + '此致\n'
    + '【劳动人事争议仲裁委员会，如：XX 市劳动人事争议仲裁委员会】\n'
    + '\n'
    + '申请人（签名）：______________\n'
    + '日期：' + today + '\n'
    + '\n'
    + '（注：本草稿为本地模板，未经过 AI 润色。正式提交前请核对事实并咨询当地法律援助机构。）\n';
}

function genResignDoc(f){
  var today = f.today || _fmtDate();
  var pos = f.fact && /担任[^，,。\n]{2,20}/.exec(f.fact);
  var position = pos ? pos[0].replace(/^担任/, '') : '【岗位】';
  var factBody = f.fact ? f.fact.trim() : '（请在此处简述欠薪/未缴社保/违法调岗等具体事实，例如：贵司自 2025 年 X 月 X 日起拖欠工资，至今已累计拖欠 XX 元）';
  return '被迫解除劳动合同通知书\n'
    + '\n'
    + '致 ' + f.respondent + '：\n'
    + '\n'
    + '本人 ' + f.applicant + (f.applicantId ? '，身份证号 ' + f.applicantId : '') + '，于 ' + (f.hireDate || '【入职日期】')
    + ' 入职贵司，担任 ' + position + ' 职务。\n'
    + '\n'
    + '因贵司存在以下严重违反劳动法律法规的情形，现依据《中华人民共和国劳动合同法》\n'
    + '第三十八条之规定，正式通知贵司：本人被迫于 ' + today + ' 解除与贵司的劳动合同。\n'
    + '\n'
    + '一、事实陈述：\n'
    + '  ' + factBody + '\n'
    + '\n'
    + '二、解除依据：\n'
    + '  《劳动合同法》第三十八条第（二）项：未及时足额支付劳动报酬的，劳动者可以解除劳动合同。\n'
    + '  （如涉及未依法缴纳社会保险费，请同步引用第（三）项）\n'
    + '\n'
    + '三、后续权利主张：\n'
    + '  本人保留就拖欠工资、经济补偿金等事项申请劳动仲裁的权利。\n'
    + '\n'
    + '请贵司于 ' + today + ' 前为本人办理离职交接及社保转移手续。\n'
    + '\n'
    + '通知人（签名）：' + f.applicant + '\n'
    + '日期：' + today + '\n'
    + '\n'
    + '（注：本草稿为本地模板，正式提交前请核对事实并咨询专业律师或当地法律援助机构。）\n';
}

function genComplaintDoc(f){
  var today = f.today || _fmtDate();
  var addrLine = (f.areaTxt || '').trim() || '【申请人住址】';
  var pos = f.fact && /担任[^，,。\n]{2,20}/.exec(f.fact);
  var position = pos ? pos[0].replace(/^担任/, '') : '【岗位】';
  var factBody = f.fact ? f.fact.trim() : '（请在此处简述入职时间、岗位、欠薪/未签合同/未缴社保/违法辞退等具体事实，附相关证据清单）';
  var claims = f.claims ? f.claims.trim() : '1. 责令被投诉单位支付拖欠工资 【X】 元；\n2. 责令被投诉单位支付经济补偿金 【X】 元；\n3. 对被投诉单位的违法行为依法作出处理。';
  return '劳动保障监察投诉书\n'
    + '\n'
    + '投诉人：' + f.applicant + '\n'
    + '身份证号：' + (f.applicantId || '【请填写】') + '\n'
    + '住址：' + addrLine + '    联系电话：【请填写联系电话】\n'
    + '\n'
    + '被投诉单位：' + f.respondent + (f.credit ? '（统一社会信用代码：' + f.credit + '）' : '') + '\n'
    + '住所地：' + (f.addr || '【公司住所地/注册地址】') + '    法定代表人：【法定代表人姓名】\n'
    + '\n'
    + '投诉事项：\n'
    + '请求依法查处被投诉单位 【请填写：拖欠工资 / 未签合同 / 未缴社保 / 违法辞退 等】 违法行为。\n'
    + '\n'
    + '事实与理由：\n'
    + '投诉人于 ' + (f.hireDate || '【入职日期】') + ' 入职被投诉单位，担任 ' + position + ' 职务。\n'
    + (f.leaveDate ? '于 ' + f.leaveDate + ' 离开单位。\n' : '')
    + '\n'
    + factBody + '\n'
    + '\n'
    + '投诉请求：\n'
    + claims + '\n'
    + '\n'
    + '此致\n'
    + '【XX 市/县 人力资源和社会保障局劳动保障监察大队】\n'
    + '\n'
    + '投诉人（签名）：' + f.applicant + '\n'
    + '日期：' + today + '\n'
    + '\n'
    + '附：证据材料清单（如有）\n'
    + '（1）身份证复印件；\n'
    + '（2）劳动合同 / 工资条 / 银行流水 / 社保缴费记录等；\n'
    + '（3）相关聊天记录截图（可从本工具导出）。\n'
    + '\n'
    + '（注：本草稿为本地模板，正式提交前请核对事实并咨询当地法律援助机构。）\n';
}

// ---- 被申请人统一社会信用代码：自动带出 + 记忆 ----
function legalAutoCredit(){
  var name = document.getElementById('legalDocRespondent').value.trim();
  var codeBox = document.getElementById('legalDocCredit');
  if(!name || codeBox.value.trim()){ return; }
  fetch('/api/legal_credit_get', { method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: 'name=' + encodeURIComponent(name) })
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(d.success && d.code){
        codeBox.value = d.code;
        showAlert('已自动带出统一社会信用代码：'+d.code,'success');
      }
    }).catch(function(){});
}

function legalSaveCredit(){
  var name = document.getElementById('legalDocRespondent').value.trim();
  var code = document.getElementById('legalDocCredit').value.trim().toUpperCase();
  if(!name || !code){ return; }
  fetch('/api/legal_credit_save', { method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body: 'name=' + encodeURIComponent(name) + '&code=' + encodeURIComponent(code) })
    .catch(function(){});
}

function legalGenerateDoc(){
  if(!legalCurrent.rows.length){ return; }
  var type = document.getElementById('legalDocType').value;
  var tpl = LEGAL_DOC_TEMPLATES[type] || LEGAL_DOC_TEMPLATES.arbitration;
  var applicant = document.getElementById('legalDocApplicant').value.trim();
  var applicantId = document.getElementById('legalDocApplicantId').value.trim();
  var respondent = document.getElementById('legalDocRespondent').value.trim();
  var credit = document.getElementById('legalDocCredit').value.trim();
  var addr = document.getElementById('legalDocAddr').value.trim();
  var claims = document.getElementById('legalDocClaims').value.trim();
  var hireDate = document.getElementById('legalDocHireDate').value.trim();
  var leaveDate = document.getElementById('legalDocLeaveDate').value.trim();
  var baseSalary = document.getElementById('legalDocBaseSalary').value.trim();
  var mealAllow = document.getElementById('legalDocMealAllow').value.trim();
  var otherAllow = document.getElementById('legalDocOtherAllow').value.trim();
  var fact = document.getElementById('legalDocFact').value.trim();
  if(!applicant || !respondent){
    showAlert('请至少填写申请人与被申请人（单位全称）','error'); return;
  }
  var btn = document.getElementById('legalDocBtn');
  var box = document.getElementById('legalDocResult');
  var stat = document.getElementById('legalDocStat');
  var copyBtn = document.getElementById('legalDocCopy');
  btn.disabled = true; btn.textContent = '生成中…（约 10-90s）'; stat.textContent = '调用小龙虾中…';
  // 限量证据（最多60条，优先对方发言）
  var rows = legalCurrent.rows.slice();
  if(rows.length > 60){
    var others = rows.filter(function(r){ return !(r.is_send==1||r.is_send===true); });
    var mes = rows.filter(function(r){ return (r.is_send==1||r.is_send===true); });
    rows = others.slice(0, 60);
    if(rows.length < 60){ rows = rows.concat(mes.slice(0, 60 - rows.length)); }
  }
  var evidence = rows.map(function(r){
    var dir = (r.is_send==1||r.is_send===true) ? '我方' : (r.contact||r.wxid||'对方');
    return '['+(r.time||'')+'] '+dir+'：'+((r.text||'').slice(0, 180));
  }).join('\n');
  var eviText = legalEvidenceText();
  if(eviText){ evidence += '\n\n【另附书面证据（独立于聊天记录）】\n' + eviText; }
  // 当事人所在地（来自第②步），用于本地法规查表 + 让 OpenClaw 检索当地法规
  var prov = (document.getElementById('legalQProvince') || {}).value || '';
  var region = (document.getElementById('legalQRegion') || {}).value || '';
  var county = (document.getElementById('legalQCounty') || {}).value || '';
  var town = (document.getElementById('legalQTown') || {}).value || '';
  var areaTxt = (prov + ' ' + region + ' ' + county + ' ' + town).replace(/\s+/g,' ').trim();
  var info = '申请人所在地：'+(areaTxt || '（未填写，请按一般规定处理）')+'\n'+
             '申请人：'+applicant+(applicantId?'（身份证：'+applicantId+'）':'')+'\n'+
             '被申请人：'+respondent+(credit?'（统一社会信用代码：'+credit+'）':'')+(addr?'（地址：'+addr+'）':'')+'\n'+
             (claims?('仲裁/主张请求：\n'+claims+'\n'):'')+
             (hireDate?('入职日期：'+hireDate+'\n'):'')+
             (leaveDate?('离职日期：'+leaveDate+'\n'):'')+
             (legalWorkYearsText(hireDate, leaveDate)?('在职时长：'+legalWorkYearsText(hireDate, leaveDate)+'\n'):'')+
             (baseSalary?('基本工资：'+baseSalary+'\n'):'')+
             (mealAllow?('伙食补助：'+mealAllow+'\n'):'')+
             (otherAllow?('其他补贴/扣款：'+otherAllow+'\n'):'')+
             (fact?('争议经过：\n'+fact+'\n'):'');
  var promptTail = '';
  if(type === 'legalaid'){
    // 法律援助申请表：强调申请事项与法援依据
    promptTail = '另请注意：这是一份《法律援助申请表》，除申请人基本信息外，还应包含：\n'+
      '（1）"申请事项"：明确写明"请求指派律师提供法律援助，代理与【'+respondent+'】的劳动争议（如劳动仲裁 / 追讨劳动报酬 / 确认劳动关系等）"；\n'+
      '（2）"申请理由 / 经济困难及事实依据"：简要说明争议事实、为什么需要法律援助，并提示"农民工请求支付劳动报酬等情形依法免予核查经济困难状况"；\n'+
      '（3）"提交的材料清单"：列出身份证、经济困难证明（如适用）、以及与本案相关的证据材料（本工具整理 / 上传的微信聊天记录及书面证据）。\n'+
      '文书须符合法律援助机构受理要求，结尾注明「本草稿由 AI 辅助生成，仅供参考，正式提交前请核对事实并咨询当地法律援助机构」。\n';
  }
  // 本地预置法规查表（不占模型/联网），OpenClaw 联网检索降为兜底核验
  legalLoadLaws().then(function(){
    var dispute = legalCurrent.dispute || '';
    var localLaws = legalLookupLaws(prov, region, county, town);
    var lawBlock = localLaws.length
      ? '【本地预置法规要点（起草时优先引用；如与最新规定冲突以官方为准）】\n' + localLaws.map(function(s){ return '· '+s; }).join('\n') + '\n'
      : '（本地法规库暂无匹配条目，请在下方联网检索部分核验当地规定）\n';
    // 联网兜底：本地库无覆盖或需核验最新时效时，由 OpenClaw 调用 web_search 检索
    var webSearchTail = '\n【联网核验要求（兜底，非必填）】\n'+
      '本地已预置常用法规要点，起草时应优先引用上文「本地预置法规要点」。\n'+
      (areaTxt
        ? ('如涉及当地具体标准（如【'+areaTxt+'】最低工资标准档位、当地工资支付条例、社保/公积金投诉管辖、仲裁委管辖与时限、法援条件），请调用 web_search 工具联网核验「现行有效」版本，并标注来源链接。\n')
        : ('如涉及地域性规定，请调用 web_search 工具检索通用劳动法规（含《劳动合同法》《劳动争议调解仲裁法》《工资支付暂行规定》及现行司法解释）并标注来源。\n'))+
      '若 web_search 不可用或被拦截，请明确注明「联网核验失败，以所在地最新官方发布为准，提交前请再行核验」，不得编造条文。\n';
    var prompt = '你是法律文书起草助手，已接入小龙虾（OpenClaw，支持 web_search 联网检索）。请根据下方「当事人信息」与「微信聊天证据」，起草一份《'+tpl.title+'》的正式草稿。\n'+
      '要求：\n'+
      '1. 使用规范文书格式（标题、当事人基本信息、请求事项、事实与理由、落款/此致 敬礼、具状人、日期占位）。\n'+
      '2. 事实与理由部分须结合证据中的具体对话内容（可引对话摘要），点明对应法律方向；优先引用「本地预置法规要点」中的现行法规条款，必要时再用 web_search 联网核验当地规定（见末尾「联网核验要求」）。\n'+
      '3. 金额、日期等空白处用【】标注由申请人自行填实。\n'+
      '4. 文末注明：「本草稿由 AI 辅助生成，仅供参考，正式提交前请核对事实并咨询专业律师」。\n'+
      '5. 全部用中文。\n\n'+
      '当事人信息：\n'+info+'\n\n'+
      '检索关键词：'+legalCurrent.keyword+'（对方当事人：'+legalCurrent.name+'）\n\n'+
      '微信聊天证据（节选）：\n'+evidence+'\n'+
      (promptTail || '') + lawBlock + webSearchTail;
    // 20 秒超时兜底 OpenClaw 网关异常时自动 fallback 本地模板
    var _fetchTimer = null;
    var fetchPromise = fetch('/api/openclaw/ask', {
      method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body: 'prompt=' + encodeURIComponent(prompt) + '&timeout=240'
    });
    var timeoutPromise = new Promise(function(_, rej){
      _fetchTimer = setTimeout(function(){ rej(new Error('OpenClaw 网关超时')); }, 20000);
    });
    Promise.race([fetchPromise, timeoutPromise])
      .then(function(r){
        if(_fetchTimer){ clearTimeout(_fetchTimer); _fetchTimer = null; }
        return r.json();
      })
      .then(function(d){
        btn.disabled = false; btn.textContent = '生成文书';
        stat.textContent = '基于小龙虾（OpenClaw）' + (localLaws.length ? ' + 本地法规库' : '');
        if(!d.success){
          // OpenClaw 返回业务失败 → 尝试本地兜底
          _tryLocalFallback(type, {
            applicant: applicant, applicantId: applicantId,
            respondent: respondent, credit: credit, addr: addr,
            claims: claims, hireDate: hireDate, leaveDate: leaveDate,
            baseSalary: baseSalary, mealAllow: mealAllow, otherAllow: otherAllow,
            fact: fact, areaTxt: areaTxt
          }, btn, box, stat, copyBtn);
          return;
        }
        box.style.display = 'block';
        box.innerHTML = '<div class="legal-ai-out">'+markedText(d.text||'（无返回内容）')+'</div>';
        copyBtn.style.display = ''; copyBtn.dataset.txt = d.text || '';
      })
      .catch(function(err){
        if(_fetchTimer){ clearTimeout(_fetchTimer); _fetchTimer = null; }
        btn.disabled = false; btn.textContent = '生成文书';
        // OpenClaw 不可用（超时/网络/404/500） → 本地兜底
        var used = _tryLocalFallback(type, {
          applicant: applicant, applicantId: applicantId,
          respondent: respondent, credit: credit, addr: addr,
          claims: claims, hireDate: hireDate, leaveDate: leaveDate,
          baseSalary: baseSalary, mealAllow: mealAllow, otherAllow: otherAllow,
          fact: fact, areaTxt: areaTxt
        }, btn, box, stat, copyBtn);
        if(!used){
          stat.textContent = '请求异常';
          box.style.display='block';
          box.innerHTML='<div class="legal-empty" style="color:var(--danger)">请求异常，请稍后重试</div>';
          copyBtn.style.display='none';
        }
      });
  });
}

// 本地兜底：当 OpenClaw 不可用时，用纯文本模板生成文书；返回 true 表示成功生成
function _tryLocalFallback(type, fields, btn, box, stat, copyBtn){
  var fnMap = { arbitration: genArbitrationDoc, resign: genResignDoc, complaint: genComplaintDoc };
  var fn = fnMap[type];
  if(!fn){ return false; }
  var doc = fn(fields);
  stat.textContent = '本地模板（OpenClaw 不可用）';
  box.style.display = 'block';
  box.innerHTML = '<div class="legal-ai-out" style="white-space:pre-wrap;font-family:monospace;font-size:13px">'+escHtml(doc)+'</div>';
  copyBtn.style.display = ''; copyBtn.dataset.txt = doc;
  showAlert('OpenClaw 暂时不可用，已为您生成本地模板草稿（可点击"复制文书"复制全文）', 'info');
  return true;
}

// 复制生成的文书
function legalCopyDoc(){
  var t = document.getElementById('legalDocCopy').dataset.txt || '';
  if(!t) return;
  navigator.clipboard.writeText(t).then(function(){ showAlert('已复制文书','success'); })
    .catch(function(){ showAlert('复制失败，请手动选择','error'); });
}

// 极简 Markdown 渲染（标题/加粗/换行），避免引入第三方库
function markedText(t){
  return escHtml(t)
    .replace(/^###+\s*(.*)$/gm, '<h4>$1</h4>')
    .replace(/^##\s*(.*)$/gm, '<h3>$1</h3>')
    .replace(/^#\s*(.*)$/gm, '<h3>$1</h3>')
    .replace(/\*\*(.*?)\*\*/g, '<b>$1</b>')
    .replace(/\n/g, '<br>');
}

// ---- 工具函数 ----
function escHtml(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
function escAttr(s){ return String(s==null?'':s).replace(/"/g,'&quot;'); }
function buf2hex(buf){ return Array.prototype.map.call(new Uint8Array(buf),function(b){return ('0'+b.toString(16)).slice(-2);}).join(''); }
function stamp(){ var d=new Date(); var p=function(n){return ('0'+n).slice(-2);}; return ''+d.getFullYear()+p(d.getMonth()+1)+p(d.getDate())+p(d.getHours())+p(d.getMinutes())+p(d.getSeconds()); }

// ---- 书面证据上传（⑥）----
var legalEvidenceList = [];          // 服务端已存清单
var legalEvidencePending = [];        // 本次待上传文件 {name,size}

function legalFmtSize(n){
  if(n < 1024) return n + ' B';
  if(n < 1024*1024) return (n/1024).toFixed(1) + ' KB';
  return (n/1024/1024).toFixed(2) + ' MB';
}

function legalOnEvidenceSelected(input){
  legalEvidencePending = [];
  for(var i=0;i<input.files.length;i++){
    legalEvidencePending.push({ name: input.files[i].name, size: input.files[i].size });
  }
  var cnt = document.getElementById('legalEvidenceCount');
  cnt.textContent = legalEvidencePending.length ? ('已选 '+legalEvidencePending.length+' 个文件，点击「＋ 选择文件上传」可追加，确认后请点下方上传') : '';
  renderLegalEvidenceList();
}

function renderLegalEvidenceList(){
  var box = document.getElementById('legalEvidenceList');
  var html = '';
  // 待上传
  if(legalEvidencePending.length){
    html += '<div class="legal-evi-block"><div class="legal-evi-head">待上传（'+legalEvidencePending.length+'）</div>';
    legalEvidencePending.forEach(function(f, i){
      html += '<div class="legal-evi-item">'
        + '<span class="legal-evi-name">'+escHtml(f.name)+'</span>'
        + '<span class="legal-evi-size">'+legalFmtSize(f.size)+'</span>'
        + '<button class="legal-evi-del" onclick="legalDropPending('+i+')">移除</button>'
        + '</div>';
    });
    html += '<button class="legal-btn" id="legalEvidenceUploadBtn" onclick="legalDoUpload()">上传以上 '+legalEvidencePending.length+' 个文件</button></div>';
  }
  // 已上传
  if(legalEvidenceList.length){
    html += '<div class="legal-evi-block"><div class="legal-evi-head">已存证据（'+legalEvidenceList.length+'）</div>';
    legalEvidenceList.forEach(function(e){
      html += '<div class="legal-evi-item">'
        + '<span class="legal-evi-name">'+escHtml(e.filename)+'</span>'
        + '<span class="legal-evi-size">'+legalFmtSize(e.size)+'</span>'
        + (e.note ? '<span class="legal-evi-note">'+escHtml(e.note)+'</span>' : '')
        + '<span class="legal-evi-hash" title="'+escAttr(e.sha256)+'">SHA256:'+escHtml(e.sha256.slice(0,16))+'…</span>'
        + '<span class="legal-evi-time">'+escHtml(e.time)+'</span>'
        + '<button class="legal-evi-del" onclick="legalDelEvidence(\''+escAttr(e.id)+'\')">删除</button>'
        + '</div>';
    });
    html += '</div>';
  }
  if(!html){
    html = '<div class="legal-empty">尚未上传任何书面证据。</div>';
  }
  box.innerHTML = html;
}

function legalDropPending(i){
  legalEvidencePending.splice(i, 1);
  renderLegalEvidenceList();
}

function legalDoUpload(){
  var input = document.getElementById('legalEvidenceInput');
  var note = document.getElementById('legalEvidenceNote').value.trim();
  if(!input.files.length){ showAlert('请先选择文件','error'); return; }
  var fd = new FormData();
  for(var i=0;i<input.files.length;i++){ fd.append('file', input.files[i]); }
  if(note) fd.append('note', note);
  var btn = document.getElementById('legalEvidenceUploadBtn');
  if(btn){ btn.disabled = true; btn.textContent = '上传中…'; }
  fetch('/api/legal_upload', { method:'POST', body: fd })
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(d.success){
        legalEvidencePending = [];
        document.getElementById('legalEvidenceInput').value = '';
        document.getElementById('legalEvidenceNote').value = '';
        document.getElementById('legalEvidenceCount').textContent = '';
        legalEvidenceList = d.list || [];
        renderLegalEvidenceList();
        showAlert('已上传 '+(d.saved||[]).length+' 个证据','success');
      } else {
        showAlert('上传失败：'+(d.error||'未知错误'),'error');
      }
    })
    .catch(function(){ showAlert('上传失败，请重试','error'); })
    .finally(function(){ if(btn){ btn.disabled=false; } });
}

function legalDelEvidence(id){
  var fd = new FormData(); fd.append('id', id);
  fetch('/api/legal_evidence_delete', { method:'POST', body: fd })
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(d.success){ legalEvidenceList = d.files || []; renderLegalEvidenceList(); showAlert('已删除','success'); }
      else { showAlert('删除失败：'+(d.error||''),'error'); }
    })
    .catch(function(){ showAlert('删除失败，请重试','error'); });
}

function legalLoadEvidence(){
  // 后端仅在 POST 分支注册该端点（GET 会落到 handle_cmd 返回未知命令）
  fetch('/api/legal_evidence_list', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'})
    .then(function(r){ return r.json(); })
    .then(function(d){ legalEvidenceList = (d.files||[]); renderLegalEvidenceList(); })
    .catch(function(){ legalEvidenceList = []; });
}

// 争议类型自动预填：根据「与单位关系」推断；用户手动改过后不再覆盖
var legalDisputeTouched = false;
function legalAutoDispute(){
  var sel = document.getElementById('legalQType');
  if(!sel) return;
  if(legalDisputeTouched) return; // 用户已手动选择，保留其选择
  var rel = document.getElementById('legalQRelation').value;
  var v = '';
  if(rel === 'labor_full') v = '';                  // 社保公积金都正常缴，无单值争议，留空由用户选
  else if(rel === 'labor_soc') v = 'fund';          // 只缴社保没公积金 → 公积金争议
  else if(rel === 'labor_fund') v = 'social';       // 只缴公积金没社保 → 社保争议
  else if(rel === 'labor_nosoc') v = 'social';      // 社保公积金都没缴 → 社保争议
  else if(rel === 'flex') v = 'confirm';            // 关系不清 → 确认劳动关系
  else if(rel === 'none') v = 'other';              // 无劳动关系 → 其他
  sel.value = v;
}

// 关系变化：同步显示/隐藏「缴纳情况」选填区，并触发争议预填 + 足额判断
function legalOnRelationChange(){
  var rel = document.getElementById('legalQRelation').value;
  var payBlock = document.getElementById('legalPayBlock');
  var hasPay = (rel === 'labor_full' || rel === 'labor_soc' || rel === 'labor_fund');
  if(payBlock) payBlock.style.display = hasPay ? '' : 'none';
  if(!hasPay){ // 无缴纳则清空金额与提示
    var sa = document.getElementById('legalQSocAmt'); if(sa) sa.value = '';
    var fa = document.getElementById('legalQFundAmt'); if(fa) fa.value = '';
    var tip = document.getElementById('legalSuffTip'); if(tip) tip.textContent = '';
  }
  legalAutoDispute();
  legalCheckSufficient();
}

// 足额缴纳初步判断（仅给提示，不构成专业核算）
function legalCheckSufficient(){
  var rel = document.getElementById('legalQRelation').value;
  var tip = document.getElementById('legalSuffTip');
  if(!tip) return;
  var baseEl = document.getElementById('legalQBaseSalary');
  var base = baseEl ? parseFloat(baseEl.value) : NaN;
  var socEl = document.getElementById('legalQSocAmt');
  var soc = socEl ? parseFloat(socEl.value) : NaN;
  var fundEl = document.getElementById('legalQFundAmt');
  var fund = fundEl ? parseFloat(fundEl.value) : NaN;
  var msg = '', cls = '';
  // 个人缴费比例参考：养老8%+医疗2%=10%社保；公积金5%~12%（取最低5%作参考）
  if(rel === 'labor_full'){
    if(!isNaN(base)){
      var socMin = base * 0.10, fundMin = base * 0.05;
      if(!isNaN(soc) && soc < socMin - 0.5){ msg = '⚠ 社保月缴存额('+soc+')低于按工资10%估算的约'+socMin.toFixed(0)+'，可能未足额'; cls='warn'; }
      else if(!isNaN(fund) && fund < fundMin - 0.5){ msg = '⚠ 公积金月缴存额('+fund+')低于按工资5%估算的约'+fundMin.toFixed(0)+'，可能未足额'; cls='warn'; }
      else if(!isNaN(soc) && !isNaN(fund)){ msg = '✓ 按工资估算，社保/公积金缴存额未见明显不足'; cls='ok'; }
    }
  } else if(rel === 'labor_soc'){
    if(!isNaN(base) && !isNaN(soc) && soc < base * 0.10 - 0.5){ msg = '⚠ 社保月缴存额可能未足额（按工资10%估算约'+(base*0.10).toFixed(0)+'）'; cls='warn'; }
    else if(!isNaN(soc)){ msg = '✓ 社保缴存额已填（公积金未缴，见下方投诉渠道）'; cls='ok'; }
  } else if(rel === 'labor_fund'){
    if(!isNaN(base) && !isNaN(fund) && fund < base * 0.05 - 0.5){ msg = '⚠ 公积金月缴存额可能未足额（按工资5%估算约'+(base*0.05).toFixed(0)+'）'; cls='warn'; }
    else if(!isNaN(fund)){ msg = '✓ 公积金缴存额已填（社保未缴，见下方投诉渠道）'; cls='ok'; }
  }
  tip.textContent = msg;
  tip.style.color = cls === 'warn' ? 'var(--danger)' : (cls === 'ok' ? '#2e9e5b' : '');
}

// 书面证据文本化（接入 AI / 文书）
function legalEvidenceText(){
  if(!legalEvidenceList.length) return '';
  return legalEvidenceList.map(function(e){
    return '【书面证据】'+e.filename+(e.note?('（'+e.note+'）'):'')+'，大小'+legalFmtSize(e.size)+'，SHA256:'+e.sha256;
  }).join('\n');
}

// ---- 维权资格自测（⑦）----
// 争议类型中文标签（用于法援自动判定提示）
function legalTypeLabel(t){
  var m = {'wage':'请求支付劳动报酬','social':'社保待遇','fund':'住房公积金待遇','dismiss':'解除/终止劳动合同补偿','overtime':'加班费','injury':'工伤事故赔偿','confirm':'确认劳动关系','other':'其他法定事项'};
  return m[t] || '该法定事项';
}
// 申请人身份中文标签
function legalIdentityLabel(idn){
  var m = {'migrant':'跨省市外出务工人员','local_rural':'本地农民工','general':'城镇/其他就业人员','intern':'实习生','rehire':'离退休人员','female':'孕期/产期/哺乳期女职工','disabled':'残疾人等困难群体','dispatch':'劳务派遣工','platform':'平台新业态从业者'};
  return m[idn] || '该身份';
}

function legalRunQuiz(){
  var r = document.getElementById('legalQRelation').value;
  var t = document.getElementById('legalQType').value;
  var idn = document.getElementById('legalQIdentity').value;
  var tm = document.getElementById('legalQTime').value;
  var prov = document.getElementById('legalQProvince').value.trim();
  legalAutoDispute(); // 提交时若用户未手动改过，确保争议类型已自动带出
  t = document.getElementById('legalQType').value || t;
  if(!r || !prov){
    showAlert('请先填写标 * 的必填项（所属省份 / 与单位关系 / 上班时间）','error'); return;
  }
  var arb = { ok:false, level:'', reasons:[], warns:[] };
  var aid = { ok:false, free:false, reasons:[], warns:[] };

  // 1) 劳动仲裁受理判断
  if(r === 'labor_full' || r === 'labor_soc' || r === 'labor_fund' || r === 'labor_nosoc'){
    arb.ok = true; arb.level = '符合';
    arb.reasons.push('你与单位存在劳动关系，属于《劳动争议调解仲裁法》第2条规定的劳动争议受案范围。');
    if(r === 'labor_nosoc'){
      arb.reasons.push('你已签合同/实际用工但单位未依法缴纳社保、公积金，劳动关系本身成立，仲裁可受理与劳动关系挂钩的争议（如欠薪、解除补偿）。');
      arb.warns.push('但"补缴/缴纳社保、公积金"一般不属于仲裁的"支付"请求，应另向<strong>用工所在地劳动保障监察大队</strong>投诉，或由社保征收机构/税务部门责令单位补缴（见下方社保/公积金投诉渠道）。');
    } else if(r === 'labor_soc'){
      arb.reasons.push('你已签合同/实际用工且单位缴纳了社保，但<strong>未依法缴存住房公积金</strong>。');
      arb.warns.push('"补缴公积金"不属于仲裁受案范围，应另向<strong>住房公积金管理中心</strong>投诉（见下方公积金投诉渠道）。');
    } else if(r === 'labor_fund'){
      arb.reasons.push('你已签合同/实际用工且单位缴存了住房公积金，但<strong>未依法缴纳社保</strong>。');
      arb.warns.push('"补缴社保"一般不属于仲裁的"支付"请求，应另向<strong>劳动保障监察大队</strong>或社保征收机构/税务部门投诉（见下方社保投诉渠道）。');
    }
  } else if(r === 'flex'){
    arb.ok = true; arb.level = '需先确认';
    arb.reasons.push('灵活用工/承揽关系是否构成劳动关系需先确认；若能证明接受单位管理、按月发薪等，仍可申请仲裁确认劳动关系。');
    arb.warns.push('建议先通过本工具的证据（工资转账、考勤、工作群聊天）证明事实劳动关系。');
  } else {
    arb.ok = false; arb.level = '不符合';
    arb.reasons.push('你选择"无劳动关系"，一般劳动争议仲裁不予受理；若为个人之间的劳务/承揽纠纷，应直接向法院起诉。');
  }
  // 时效
  if(tm === 'out'){
    arb.warns.push('你选择已超过 1 年。仲裁时效为《劳动争议调解仲裁法》第27条的一年，超期可能丧失胜诉权（存在中断/中止情形的除外）。');
  } else   if(tm === 'unknown'){
    arb.warns.push('时效尚未确认；仲裁申请应在知道权利被侵害之日起一年内提出，请尽快。');
  }
  if(t === 'fund'){
    arb.warns.push('你选择"未依法缴存住房公积金"：<strong>住房公积金不属于劳动争议，不能申请劳动仲裁</strong>；该事项应直接向当地住房公积金管理中心投诉（见下方公积金投诉渠道）。若你同时还有欠薪等可仲裁事项，可就欠薪部分单独申请仲裁。');
  }

  // 2) 法律援助判断（基于《法律援助法》第31、32条）
  var aidScope = ['wage','social','fund','dismiss','overtime','injury','confirm','other'];
  if(aidScope.indexOf(t) >= 0){
    // 自动判定经济困难审查：依据《法律援助法》第42条（免核查）与第31条（需经济困难）
    var free = false, econTxt = '';
    if(idn === 'migrant' && (t === 'wage' || t === 'injury' || t === 'social' || t === 'fund' || t === 'overtime' || t === 'dismiss')){
      // 第42条(三)：进城务工人员申请支付劳动报酬/工伤事故赔偿等 → 免核查
      aid.ok = true; aid.free = true;
      econTxt = '✓ 免经济困难审查（跨省市外出务工人员 + ' + legalTypeLabel(t) + '，依《法律援助法》第42条自动豁免）';
      aid.reasons.push('你为跨省市外出务工人员，且争议属"请求支付劳动报酬/工伤/社保/公积金待遇/解除补偿"等，依《法律援助法》第42条第(三)项<strong>免予核查经济困难状况</strong>，可直接申请法律援助。');
    } else if(idn === 'disabled' || idn === 'female' || idn === 'rehire'){
      // 第42条(一)(二)：残疾人/无固定生活来源的特定群体、社会救助优抚对象 → 免核查
      aid.ok = true; aid.free = true;
      econTxt = '✓ 免经济困难审查（' + legalIdentityLabel(idn) + '，依《法律援助法》第42条自动豁免）';
      aid.reasons.push('你属于' + legalIdentityLabel(idn) + '，属《法律援助法》第42条规定的特定群体，<strong>免予核查经济困难状况</strong>，可直接申请法律援助。');
    } else {
      // 第31条：因经济困难没代理人 + 法定事项 → 需进行经济困难审查
      aid.ok = true; aid.free = false;
      econTxt = '需进行经济困难审查（依《法律援助法》第31条，需证明"因经济困难没有委托代理人"）';
      aid.reasons.push('你的争议事项属《法律援助法》第31条范围（' + legalTypeLabel(t) + '），但因你当前身份未命中第42条免核查情形，申请时需<strong>证明因经济困难没有委托代理人</strong>（即进行经济困难审查）。');
    }
    var er = document.getElementById('legalEconResult');
    if(er){ er.textContent = econTxt; er.style.color = aid.free ? '#2e9e5b' : 'var(--text-secondary)'; }
  } else {
    aid.ok = false;
    aid.reasons.push('所选争议类型不在常见法援事项列举范围内，申请可能被要求补充其他依据。');
    var er2 = document.getElementById('legalEconResult');
    if(er2) er2.textContent = '';
  }
  if(aid.ok && arb.ok === false){
    aid.warns.push('注意：法律援助可覆盖"请求确认劳动关系"等事项，但若你当前无任何劳动关系，建议优先通过仲裁确认劳动关系后再主张报酬。');
  }

  // 社保 / 公积金未缴投诉渠道
  var prov = document.getElementById('legalQProvince').value.trim();
  var region = document.getElementById('legalQRegion').value.trim();
  var county = (document.getElementById('legalQCounty')||{}).value || '';
  var areaTxt = (prov || region || county) ? ('<strong>' + (prov ? prov : '') + (region ? region : '') + (county ? county : '') + '</strong>的') : '用工所在地的';
  var socialTip = '';
  if(r === 'labor_nosoc' || r === 'labor_fund' || t === 'social'){
    socialTip += '<h3>三、社保未缴纳的投诉渠道</h3>'
      + '<ul class="legal-law" style="margin-top:8px">'
      + '<li><strong>先分清欠费所属期</strong>：社保费征管职责已划转税务。以<strong>2024年7月1日</strong>为界（各地略有差异，如上海为2023年12月、哈尔滨为2024年4月1日）：<br>'
      + '· <strong>2024年7月1日之后</strong>的欠费 → 向' + areaTxt + '<strong>主管税务机关（社保费征收机构）</strong>投诉 / 举报（可走 12366、办税厅或电子税务局），税务机关可责令限缴、按日加收万分之五滞纳金并处罚（《社会保险法》第63、86条）；<br>'
      + '· <strong>之前的</strong>历史欠费 → 向' + areaTxt + '<strong>人社 / 医保部门（社保中心）</strong>反映，由其依职责受理追缴。</li>'
      + '<li>单位<strong>根本不办理社保登记</strong>的，可向' + areaTxt + '<strong>劳动保障监察大队</strong>投诉，由社保行政部门责令限期改正，逾期不改正处以罚款（《社会保险法》第84条）。</li>'
      + '<li>涉及欠薪 + 未缴社保的，可一并向劳动监察投诉；农民工讨薪依《法律援助法》第42条可申请<strong>免核查经济困难</strong>的法律援助。</li>'
      + '<li class="note">⚠ "补缴社保"通常<strong>不属于劳动仲裁的"支付"请求范围</strong>，请优先走上述税务 / 行政投诉渠道；仲裁更适合处理欠薪、经济补偿、工伤赔偿等争议。</li>'
      + '</ul>';
  }
  if(r === 'labor_nosoc' || r === 'labor_soc' || t === 'fund'){
    socialTip += '<h3>四、住房公积金未缴存的投诉渠道</h3>'
      + '<ul class="legal-law" style="margin-top:8px">'
      + '<li>向' + areaTxt + '<strong>住房公积金管理中心</strong>投诉 / 举报：单位逾期不缴或者少缴住房公积金的，由住房公积金管理中心责令限期缴存；逾期仍不缴存的，可申请人民法院强制执行（《住房公积金管理条例》第38条）。</li>'
      + '<li class="note">⚠ <strong>住房公积金不属于劳动争议，不能申请劳动仲裁</strong>，也不在劳动仲裁受案范围；请直接向单位缴存所在地的住房公积金管理中心（可走 12329 服务热线 / 官网）投诉。</li>'
      + '</ul>';
  }

  // 全国根治欠薪线索反映平台（人社部官方线上欠薪渠道）
  if(t === 'wage'){
    socialTip += '<h3>五、欠薪线索线上反映（全国根治欠薪线索反映平台）</h3>'
      + '<ul class="legal-law" style="margin-top:8px">'
      + '<li><strong>全国根治欠薪线索反映平台</strong>（国务院根治拖欠农民工工资工作领导小组办公室开通，承接原"根治欠薪进行时"专栏）：<br>'
      + '· 微信关注 <strong>「人力资源和社会保障部」公众号</strong> → 底部"人社服务" → "根治欠薪"，按指引在线反映欠薪线索；<br>'
      + '· 或用微信扫描人社部"根治欠薪"专栏二维码在线反映。</li>'
      + '<li>也可向<strong>用工所在地劳动保障监察机构</strong>举报投诉（各省 / 市均有专门渠道，可查当地人社部门官网"根治欠薪"专题的"维权渠道"栏目获取举报投诉方式）。</li>'
      + '<li class="note">⚠ 该平台专用于<strong>拖欠工资线索反映</strong>；涉及工伤赔偿、社保 / 公积金、解除补偿等其他争议，请走上方对应的仲裁 / 监察 / 法援渠道。</li>'
      + '</ul>';
  }

  // 自测是否通过，决定向导能否进入下一步
  legalQuizPassed = arb.ok;
  if(legalQuizPassed){ legalMaxStep = Math.max(legalMaxStep, 3); }

  // 渲染结果（后续卡片是否展示由底部"下一步"的向导控制，自测通过才放行）
  var box = document.getElementById('legalQuizResult');
  box.style.display = 'block';
  var badge = function(b, cls){
    return '<span style="display:inline-block;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:600;color:#fff;background:'+cls+'">'+b+'</span>';
  };
  var arbCls = arb.ok ? (arb.level==='需先确认'?'#faad14':'#52c41a') : '#ff4d4f';
  var aidCls = aid.ok ? (aid.free?'#1677ff':'#52c41a') : '#ff4d4f';
  var html = '';
  html += '<div class="legal-ai-out">';
  html += '<h3>一、能否申请劳动仲裁</h3>';
  html += badge(arb.level, arbCls) + '<ul class="legal-law" style="margin-top:8px">'
        + arb.reasons.map(function(x){return '<li>'+x+'</li>';}).join('')
        + (arb.warns.length?arb.warns.map(function(x){return '<li class="note">⚠ '+x+'</li>';}).join(''):'')
        + '</ul>';
  html += '<h3>二、能否申请法律援助（免费律师）</h3>';
  html += badge(aid.free?'符合（免核查经济困难）':(aid.ok?'符合':'暂不符合'), aidCls) + '<ul class="legal-law" style="margin-top:8px">'
        + aid.reasons.map(function(x){return '<li>'+x+'</li>';}).join('')
        + (aid.warns.length?aid.warns.map(function(x){return '<li class="note">⚠ '+x+'</li>';}).join(''):'')
        + '</ul>';
  if(socialTip){
    html += socialTip;
    // 把社保/公积金投诉结论存成纯文本，用于回填第⑥步「争议经过 / 事实」
    var plain = socialTip.replace(/<[^>]+>/g, '').replace(/&[a-z]+;/g, ' ').replace(/\s+\n/g, '\n').replace(/\n{2,}/g, '\n').trim();
    legalQuizConclusion = plain;
  }
  if(!arb.ok){
    html += '<p style="font-size:13px;color:#ff4d4f;margin-top:8px">⚠ 当前判断为「不符合申请劳动仲裁」，本工具后续的③~⑧（检索 / 时间线 / 文书 / 法援 / 证据）暂未展开。若你认为实际存在劳动关系，可重新选择"与单位关系"再判断；纯个人纠纷建议直接向法院起诉。</p>';
  }
  html += '<p style="font-size:12px;color:var(--text-secondary)">※ 以上为系统依据法条规则的初步判断，<strong>不构成法律意见</strong>，最终以法律援助机构、劳动人事争议仲裁委员会认定为准。可结合本工具的⑥文书生成（法律援助申请表 / 仲裁申请书 / 劳动保障监察投诉书）与⑧书面证据进一步准备。</p>';
  html += '</div>';
  box.innerHTML = html;
}

function legalResetQuiz(){
  ['legalQRelation','legalQType','legalQIdentity','legalQTime',
   'legalQProvince','legalQRegion','legalQCounty','legalQTown','legalQHireDate','legalQLeaveDate','legalQWorkTime',
   'legalQBaseSalary'].forEach(function(id){
    var el = document.getElementById(id);
    if(!el) return;
    if(el.tagName === 'SELECT'){ el.selectedIndex = 0; }
    else { el.value = ''; }
  });
  document.getElementById('legalBenefitList').innerHTML = '';
  var er = document.getElementById('legalEconResult'); if(er) er.textContent = '';
  legalDisputeTouched = false; // 允许重置后重新自动推断
  legalOnProvinceChange(); // 重置地区下拉为「请先选择省份」
  legalOnRelationChange(); // 清空缴纳金额并隐藏选填区
  var box = document.getElementById('legalQuizResult');
  box.style.display = 'none'; box.innerHTML = '';
  legalQuizPassed = false;
  legalQuizConclusion = '';
  legalMaxStep = Math.max(legalMaxStep, 2);
}

// 其他补助：动态增删行
function legalAddBenefit(){
  var list = document.getElementById('legalBenefitList');
  var row = document.createElement('div');
  row.className = 'legal-benefit-row';
  row.style.cssText = 'display:flex;gap:8px;margin-bottom:6px;align-items:center';
  row.innerHTML = '<input class="legal-input benefit-name" placeholder="补助名称（如：伙食补助）" style="flex:1;max-width:200px" />'
    + '<input class="legal-input benefit-amt" placeholder="金额/说明（如：500元/月）" style="flex:1;max-width:200px" />'
    + '<button type="button" class="legal-btn ghost" style="padding:4px 10px" onclick="this.parentNode.remove()">删除</button>';
  list.appendChild(row);
}

// 读取其他补助，返回 "名称：金额" 数组
function legalGetBenefits(){
  var out = [];
  document.querySelectorAll('#legalBenefitList .legal-benefit-row').forEach(function(row){
    var n = row.querySelector('.benefit-name').value.trim();
    var a = row.querySelector('.benefit-amt').value.trim();
    if(n || a){ out.push((n || '补助') + (a ? '：' + a : '')); }
  });
  return out;
}

// 根据入职/离职日期自动计算在职时长（离职为空则算至今日）
function legalWorkYearsText(hire, leave){
  if(!hire) return '';
  var h = new Date(hire); if(isNaN(h)) return '';
  var l = leave ? new Date(leave) : new Date();
  if(isNaN(l)) return '';
  if(l < h) return '（离职日期早于入职日期，请核对）';
  var months = (l.getFullYear() - h.getFullYear()) * 12 + (l.getMonth() - h.getMonth());
  var days = l.getDate() - h.getDate();
  if(days < 0){ months -= 1; days += new Date(l.getFullYear(), l.getMonth(), 0).getDate(); }
  var years = Math.floor(months / 12);
  var remMonths = months % 12;
  var txt = (years ? years + '年' : '') + (remMonths ? remMonths + '个月' : '') + (days ? days + '天' : '');
  if(!txt) txt = '不足1个月';
  var totalMonths = months + (days / 30);
  var approx = (totalMonths / 12).toFixed(1);
  return txt + '（约' + approx + '年）';
}

// 离职日期变化时自动计算并显示在职时长
function legalCalcLeave(){
  var hire = document.getElementById('legalDocHireDate').value.trim();
  var leave = document.getElementById('legalDocLeaveDate').value.trim();
  var box = document.getElementById('legalDocWorkYears');
  if(box){
    var t = legalWorkYearsText(hire, leave);
    box.textContent = t ? ('在职时长：' + t) : '';
  }
}

// 进入第⑥步时，把第②步的社保/公积金投诉结论与待遇要素回填，减少重复填写
function legalFillDocFromQuiz(){
  // 1) 争议经过：仅当为空时回填第②步结论
  var fact = document.getElementById('legalDocFact');
  if(fact && !fact.value.trim() && legalQuizConclusion){
    fact.value = legalQuizConclusion;
  }
  // 2) 基本工资：从第②步搬运（避免重复录入）
  var base = document.getElementById('legalDocBaseSalary');
  var qBase = document.getElementById('legalQBaseSalary');
  if(base && !base.value.trim() && qBase && qBase.value.trim()){
    base.value = qBase.value.trim();
  }
  // 3) 其他补贴：把第②步「其他补助」自由行合并搬入（若⑥未填）
  var other = document.getElementById('legalDocOtherAllow');
  if(other && !other.value.trim()){
    var benefits = legalGetBenefits();
    if(benefits.length){
      other.value = benefits.map(function(b){
        return (b.name ? (b.name + '：') : '') + b.amount + (b.note ? ('（' + b.note + '）') : '');
      }).join('；\n');
    }
  }
}

// 从文本中提取金额（按「数字+元/月」或「数字+元」逐行解析）
function legalExtractMonthly(text){
  if(!text) return 0;
  var sum = 0;
  var lines = String(text).split(/[\n;；,，]/);
  lines.forEach(function(line){
    var m = line.match(/(\d+(?:\.\d+)?)\s*元\s*\/\s*月|(\d+(?:\.\d+)?)\s*元\s*每月|(\d+(?:\.\d+)?)\s*元\s*每月|(\d+(?:\.\d+)?)\s*元/);
    if(m){
      sum += parseFloat(m[1] || m[2] || m[3] || m[4]);
    }
  });
  return sum;
}

// 自动计算⑥文书的金额汇总（基本工资 + 伙食补助 + 其他补贴），并刷新显示
function legalComputeDocAmounts(){
  var base = document.getElementById('legalDocBaseSalary');
  var meal = document.getElementById('legalDocMealAllow');
  var other = document.getElementById('legalDocOtherAllow');
  var box = document.getElementById('legalDocAmountSummary');
  if(!box) return;
  var baseV = legalExtractMonthly(base ? base.value : '');
  var mealV = legalExtractMonthly(meal ? meal.value : '');
  var otherV = legalExtractMonthly(other ? other.value : '');
  var total = baseV + mealV + otherV;
  if(total <= 0){
    box.innerHTML = '<span style="color:#999">填写工资/补助（含「元/月」）后自动汇总月应发合计</span>';
    box.dataset.total = '0';
    return;
  }
  var parts = [];
  if(baseV) parts.push('基本工资 ' + baseV + ' 元/月');
  if(mealV) parts.push('伙食补助 ' + mealV + ' 元/月');
  if(otherV) parts.push('其他补贴 ' + otherV + ' 元/月');
  box.innerHTML = parts.join(' + ') + ' = <strong style="color:#cf1322">月应发合计约 ' + total.toFixed(2) + ' 元</strong>'
    + '（年约 ' + (total * 12).toFixed(2) + ' 元）';
  box.dataset.total = String(total);
}

// ---- 生成完整证据包 ZIP（合并：时间线 + 文书 + 书面证据）----
function legalCrc32(buf){
  var c, crc = 0xFFFFFFFF;
  for(var i = 0; i < buf.length; i++){
    c = (crc ^ buf[i]) & 0xFF;
    for(var k = 0; k < 8; k++){
      c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
    }
    crc = (crc >>> 8) ^ c;
  }
  return (crc ^ 0xFFFFFFFF) >>> 0;
}

// 生成 store-only（不压缩）ZIP 的 Blob，files: [{name, content(text)}]
function legalMakeZip(files){
  var enc = new TextEncoder();
  var chunks = [];
  var central = [];
  var offset = 0;
  function u16(n){ return new Uint8Array([n & 0xFF, (n >>> 8) & 0xFF]); }
  function u32(n){ return new Uint8Array([n & 0xFF, (n >>> 8) & 0xFF, (n >>> 16) & 0xFF, (n >>> 24) & 0xFF]); }
  files.forEach(function(f){
    var data = enc.encode(f.content);
    var nameBytes = enc.encode(f.name);
    var crc = legalCrc32(data);
    // 本地文件头
    var local = [
      u32(0x04034b50), u16(20), u16(0), u16(0), u16(0), u16(0),
      u32(crc), u32(data.length), u32(data.length), u16(nameBytes.length), u16(0)
    ];
    local.forEach(function(a){ chunks.push(a); });
    chunks.push(nameBytes);
    chunks.push(data);
    // 中央目录
    var cd = [
      u32(0x02014b50), u16(20), u16(20), u16(0), u16(0), u16(0), u16(0),
      u32(crc), u32(data.length), u32(data.length), u16(nameBytes.length), u16(0), u16(0), u16(0), u16(0),
      u32(0), u32(offset)
    ];
    cd.forEach(function(a){ central.push(a); });
    central.push(nameBytes);
    offset += local.reduce(function(s,a){ return s + a.length; }, 0) + nameBytes.length + data.length;
  });
  // 中央目录结尾
  var cenLen = central.reduce(function(s,a){ return s + a.length; }, 0);
  var end = [u32(0x06054b50), u16(0), u16(0), u16(files.length), u16(files.length), u32(cenLen), u32(offset), u16(0)];
  var all = chunks.concat(central, end);
  return new Blob(all, {type: 'application/zip'});
}

// 生成完整证据包（时间线 + 文书 + 书面证据），下载为 ZIP
function legalGenerateZip(){
  if(!legalCurrent.rows.length){ showAlert('请先在③步选择对象、④步生成时间线后再打包。', 'info'); return; }
  var name = legalCurrent.name || '对方当事人';
  var kw = (legalCurrent.keyword || '').trim();
  var now = new Date().toLocaleString('zh-CN');

  // 1) 时间线 HTML（复用独立导出 HTML 构造器）
  var timelineHtml = buildLegalHtml({
    name: name, keyword: kw, rows: legalCurrent.rows
  });

  // 2) 文书 HTML（优先取已 AI 生成的；否则用结构化「当事人信息 + 争议事实」草稿）
  var docHtml = '';
  var docBox = document.getElementById('legalDocOutput');
  if(docBox && docBox.style.display !== 'none' && docBox.innerHTML.trim()){
    docHtml = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>维权文书草稿</title>'
      + '<style>body{font-family:-apple-system,"Microsoft YaHei",sans-serif;max-width:820px;margin:20px auto;padding:0 16px;color:#222;line-height:1.7}pre{white-space:pre-wrap;font-family:inherit;font-size:14px}</style>'
      + '</head><body>' + docBox.innerHTML + '</body></html>';
  } else {
    var g = function(id){ var e = document.getElementById(id); return e ? e.value.trim() : ''; };
    var hire = g('legalDocHireDate'), leave = g('legalDocLeaveDate');
    var infoLines = [];
    if(g('legalDocApplicant')) infoLines.push('申请人：' + g('legalDocApplicant') + (g('legalDocApplicantId') ? ('（身份证：' + g('legalDocApplicantId') + '）') : ''));
    if(g('legalDocRespondent')) infoLines.push('被申请人：' + g('legalDocRespondent') + (g('legalDocCredit') ? ('（统一社会信用代码：' + g('legalDocCredit') + '）') : '') + (g('legalDocAddr') ? ('（地址：' + g('legalDocAddr') + '）') : ''));
    if(g('legalDocClaims')) infoLines.push('仲裁/主张请求：\n' + g('legalDocClaims'));
    if(hire) infoLines.push('入职日期：' + hire);
    if(leave) infoLines.push('离职日期：' + leave);
    var wy = legalWorkYearsText(hire, leave); if(wy) infoLines.push('在职时长：' + wy);
    if(g('legalDocBaseSalary')) infoLines.push('基本工资：' + g('legalDocBaseSalary'));
    if(g('legalDocMealAllow')) infoLines.push('伙食补助：' + g('legalDocMealAllow'));
    if(g('legalDocOtherAllow')) infoLines.push('其他补贴/扣款：' + g('legalDocOtherAllow'));
    if(g('legalDocFact')) infoLines.push('争议经过：\n' + g('legalDocFact'));
    infoLines.push('\n（此为「维权助手」导出的当事人信息草稿，正式文书请在⑥步点击「生成维权文书」由 AI 起草后重新打包。）');
    docHtml = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>维权文书草稿（信息表）</title>'
      + '<style>body{font-family:-apple-system,"Microsoft YaHei",sans-serif;max-width:820px;margin:20px auto;padding:0 16px;color:#222;line-height:1.7}pre{white-space:pre-wrap;font-family:inherit;font-size:14px}</style>'
      + '</head><body><h1>维权文书草稿（当事人信息表）</h1><pre>' + escHtml(infoLines.join('\n')) + '</pre></body></html>';
  }

  // 3) 书面证据 HTML（独立证据清单）
  var eviTextBody = legalEvidenceText();
  var eviHtml = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>书面证据清单</title>'
    + '<style>body{font-family:-apple-system,"Microsoft YaHei",sans-serif;max-width:820px;margin:20px auto;padding:0 16px;color:#222;line-height:1.7}pre{white-space:pre-wrap;font-family:monospace;font-size:12px}</style>'
    + '</head><body><h1>书面证据清单（独立证据）</h1>'
    + (eviTextBody ? ('<pre>'+escHtml(eviTextBody)+'</pre>') : '<p>尚未上传任何书面证据。</p>')
    + '<p style="font-size:12px;color:#874d00">※ 上述书面证据为独立于微信聊天记录的材料（如公司未交付的劳动合同、自愿放弃社保承诺书等）。提交时请附对应原件/照片，SHA256 校验码用于证明「自导出后未被替换」。</p>'
    + '</body></html>';

  // 4) 金额与社保结论汇总
  legalComputeDocAmounts();
  var summaryBox = document.getElementById('legalDocAmountSummary');
  var quizBox = document.getElementById('legalQuizResult');
  var summaryHtml = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>金额与社保投诉结论汇总</title>'
    + '<style>body{font-family:-apple-system,"Microsoft YaHei",sans-serif;max-width:820px;margin:20px auto;padding:0 16px;color:#222;line-height:1.7}</style></head><body>'
    + '<h1>金额与社保投诉结论汇总</h1>'
    + '<p><b>月应发合计：</b>' + (summaryBox ? summaryBox.textContent : '未计算') + '</p>'
    + '<h2>第②步社保/公积金投诉结论</h2><pre style="white-space:pre-wrap">' + escHtml(legalQuizConclusion || '（第②步未触发社保/公积金投诉结论）') + '</pre>'
    + (quizBox && quizBox.style.display !== 'none' ? ('<h2>第②步自测结果</h2>' + quizBox.innerHTML) : '')
    + '</body></html>';

  // 5) 说明文件
  var readme = '维权完整证据包（由「维权助手」自动生成）\n'
    + '================================\n'
    + '生成时间：' + now + '\n'
    + '对方当事人：' + name + '\n'
    + '检索关键词：' + (kw || '（无）') + '\n'
    + '命中聊天条目：' + legalCurrent.rows.length + ' 条\n'
    + '书面证据：' + legalEvidenceList.length + ' 项\n\n'
    + '本证据包包含：\n'
    + '  1. 聊天时间线.html —— 微信聊天记录证据（固化导出）\n'
    + '  2. 维权文书草稿.html —— 法律援助申请表 / 仲裁申请书 / 监察投诉书\n'
    + '  3. 书面证据清单.html —— 独立于聊天的书面材料及其 SHA256 校验码\n'
    + '  4. 金额与社保结论汇总.html —— 月应发合计与社保/公积金投诉要点\n\n'
    + '※ 本文件由工具自动整理与固化，不构成法律意见；内容真实性以原始数据为准。\n';

  var safe = (name + (kw ? ('_' + kw) : '')).replace(/[^\w一-龥-]/g, '_').slice(0, 40);
  var zip = legalMakeZip([
    { name: '聊天时间线.html', content: timelineHtml },
    { name: '维权文书草稿.html', content: docHtml || '<p>文书未生成</p>' },
    { name: '书面证据清单.html', content: eviHtml || '<p>无书面证据</p>' },
    { name: '金额与社保结论汇总.html', content: summaryHtml },
    { name: '证据包说明.txt', content: readme }
  ]);
  var a = document.createElement('a');
  a.href = URL.createObjectURL(zip);
  a.download = '维权证据包_' + safe + '.zip';
  document.body.appendChild(a); a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}

// ===================== 日期选择器（模态框日历） =====================
var legalDpTarget = null;     // 当前绑定回填的 input id
var legalDpYear = 0, legalDpMonth = 0;  // 当前显示的年/月(0-11)

function legalOpenDatepicker(targetId){
  legalDpTarget = targetId;
  var el = document.getElementById(targetId);
  var d = new Date();
  // 若已有值，定位到该年月
  if(el && el.value){
    var m = el.value.match(/(\d{4})-(\d{2})-(\d{2})/);
    if(m){ d = new Date(parseInt(m[1],10), parseInt(m[2],10)-1, parseInt(m[3],10)); }
  }
  legalDpYear = d.getFullYear();
  legalDpMonth = d.getMonth();
  legalRenderCalendar();
  var modal = document.getElementById('legalDateModal');
  modal.style.display = 'flex';
}

function legalCloseDatepicker(){
  document.getElementById('legalDateModal').style.display = 'none';
  legalDpTarget = null;
}

function legalShiftMonth(delta){
  legalDpMonth += delta;
  if(legalDpMonth < 0){ legalDpMonth = 11; legalDpYear--; }
  else if(legalDpMonth > 11){ legalDpMonth = 0; legalDpYear++; }
  legalRenderCalendar();
}

function legalDpToday(){
  var d = new Date();
  legalDpYear = d.getFullYear();
  legalDpMonth = d.getMonth();
  legalRenderCalendar();
  // 直接选中今天
  legalDpPick(d.getFullYear(), d.getMonth(), d.getDate());
}

function legalRenderCalendar(){
  var title = document.getElementById('legalDpTitle');
  var grid = document.getElementById('legalDpGrid');
  var y = legalDpYear, mo = legalDpMonth;
  title.textContent = y + ' 年 ' + (mo + 1) + ' 月';
  grid.innerHTML = '';

  var first = new Date(y, mo, 1);
  var startWeekday = first.getDay();           // 0=周日
  var daysInMonth = new Date(y, mo + 1, 0).getDate();
  var prevDays = new Date(y, mo, 0).getDate(); // 上月天数

  // 取已选值（若有）
  var selVal = '';
  if(legalDpTarget){
    var el = document.getElementById(legalDpTarget);
    if(el && el.value) selVal = el.value;
  }

  // 前置补白（上月）
  for(var i = startWeekday - 1; i >= 0; i--){
    var c = document.createElement('div');
    c.className = 'legal-dp-cell muted';
    c.textContent = prevDays - i;
    grid.appendChild(c);
  }
  // 当月
  for(var d = 1; d <= daysInMonth; d++){
    var c = document.createElement('div');
    c.className = 'legal-dp-cell';
    c.textContent = d;
    var val = y + '-' + String(mo + 1).padStart(2,'0') + '-' + String(d).padStart(2,'0');
    if(val === selVal) c.className += ' selected';
    (function(vv){ c.onclick = function(){ legalDpPickStr(vv); }; })(val);
    grid.appendChild(c);
  }
  // 后置补白到 6 行
  var total = startWeekday + daysInMonth;
  var tail = (7 - (total % 7)) % 7;
  for(var k = 1; k <= tail; k++){
    var c = document.createElement('div');
    c.className = 'legal-dp-cell muted';
    c.textContent = k;
    grid.appendChild(c);
  }
}

function legalDpPickStr(val){
  var el = legalDpTarget ? document.getElementById(legalDpTarget) : null;
  if(el) el.value = val;
  if(el && typeof el.onchange === 'function'){ el.onchange(); }
  else if(el){ var ev = document.createEvent('HTMLEvents'); ev.initEvent('change', true, true); el.dispatchEvent(ev); }
  legalCloseDatepicker();
}

function legalDpPick(y, mo, d){
  var val = y + '-' + String(mo + 1).padStart(2,'0') + '-' + String(d).padStart(2,'0');
  legalDpPickStr(val);
}

/* ==================== Memos 云笔记 ==================== */
function legalMemoStatus(){
  return fetch('/api/memos_status').then(function(r){ return r.json(); });
}

function legalMemoBuildContent(){
  var lines = [];
  var now = new Date().toLocaleString('zh-CN');
  lines.push('# 维权工单 · ' + now);
  lines.push('');
  lines.push('对方当事人：' + (legalCurrent.name || '—'));
  lines.push('检索关键词：' + (legalCurrent.keyword || '—'));
  lines.push('命中聊天记录：' + (legalCurrent.rows ? legalCurrent.rows.length : 0) + ' 条');
  if(legalCurrent.dispute) lines.push('争议类型：' + legalCurrent.dispute);
  if(legalCurrent.prov || legalCurrent.city || legalCurrent.county){
    lines.push('地区：' + [legalCurrent.prov, legalCurrent.city, legalCurrent.county, legalCurrent.town]
      .filter(Boolean).join(' '));
  }
  var rel = document.getElementById('legalRelation');
  if(rel && rel.value) lines.push('与单位关系：' + rel.value);
  lines.push('');
  if(legalCurrent.rows && legalCurrent.rows.length){
    lines.push('## 聊天证据时间线');
    legalCurrent.rows.forEach(function(r){
      var dir = (r.is_send==1||r.is_send===true) ? '我方' : (r.contact||r.wxid||'对方');
      lines.push('- [' + (r.time||'') + '] ' + dir + '：' + (r.text||'').replace(/\s+/g,' ').slice(0,500));
    });
    lines.push('');
  }
  if(legalEvidenceList.length){
    lines.push('## 书面证据清单');
    legalEvidenceList.forEach(function(e, i){
      lines.push((i+1) + '. ' + e.filename + (e.note?('（'+e.note+'）'):'') +
        ' · ' + legalFmtSize(e.size) + ' · SHA256:' + e.sha256);
    });
    lines.push('');
  }
  var lawBox = document.getElementById('legalLawMatch');
  if(lawBox && lawBox.textContent && lawBox.style.display !== 'none'){
    lines.push('## 法规匹配');
    lines.push(lawBox.textContent.replace(/\s+/g,' ').slice(0,2000));
    lines.push('');
  }
  var ai = document.getElementById('legalAiResult');
  if(ai && ai.textContent && ai.style.display !== 'none'){
    lines.push('## AI 证据梳理（仅供参考）');
    lines.push(ai.textContent.replace(/\s+/g,' ').slice(0,4000));
    lines.push('');
  }
  lines.push('---');
  lines.push('由 乾明Linux微信运维管理面板 · 维权助手 保存到 Memos');
  return lines.join('\n');
}

function legalMemoSave(){
  var btn = document.getElementById('legalMemoSaveBtn');
  if(!btn || btn.disabled) return;
  if(!legalCurrent.rows || !legalCurrent.rows.length){
    showAlert('请先检索时间线，再保存到 Memos','error'); return;
  }
  var content = legalMemoBuildContent();
  btn.disabled = true; var orig = btn.textContent; btn.textContent = '保存中...';
  fetch('/api/memos_create', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({content: content})
  }).then(function(r){ return r.json(); }).then(function(d){
    btn.disabled = false; btn.textContent = orig;
    if(d.success){
      showAlert('已保存到 Memos 云笔记','success');
      legalMemoSearch(true);
    } else {
      showAlert('保存失败: ' + (d.error||'未知错误'),'error');
    }
  }).catch(function(e){
    btn.disabled = false; btn.textContent = orig;
    showAlert('请求失败: ' + (e && e.message ? e.message : e),'error');
  });
}

function legalMemoSearch(refresh){
  var input = document.getElementById('legalMemoSearchInput');
  var box = document.getElementById('legalMemoList');
  var kw = (input && !refresh) ? input.value.trim() : '';
  if(box) box.innerHTML = '<span style="color:var(--text-secondary)">加载中...</span>';
  fetch('/api/memos_list?limit=50&keyword=' + encodeURIComponent(kw))
    .then(function(r){ return r.json(); }).then(function(d){
      if(!box) return;
      if(!d.success){
        box.innerHTML = '<span style="color:var(--danger)">加载失败: '+escHtml(d.error||'')+'</span>';
        return;
      }
      var list = d.memos || [];
      if(!list.length){
        box.innerHTML = '<span style="color:var(--text-secondary)">'+(kw?'未找到匹配的 Memos 笔记':'暂无 Memos 笔记')+'</span>';
        return;
      }
      window._legalMemoCache = list;
      box.innerHTML = list.map(function(m, i){
        var short = (m.snippet || m.content || '').replace(/\s+/g,' ').slice(0,120);
        var time = (m.create_time || '').replace('T',' ').slice(0,16);
        return '<div class="legal-msg" style="align-items:center">'
          + '<span class="tm">'+escHtml(time)+'</span>'
          + '<span class="tx">'+escHtml(short)+'</span>'
          + '<button class="legal-btn ghost" style="padding:3px 8px;font-size:11px" onclick="legalMemoQuote('+i+')">引用</button>'
          + '<button class="legal-btn ghost" style="padding:3px 8px;font-size:11px" onclick="legalMemoDelete('+i+')">删除</button>'
          + '</div>';
      }).join('');
    }).catch(function(e){
      if(box) box.innerHTML = '<span style="color:var(--danger)">请求失败: '+escHtml(e && e.message ? e.message : e)+'</span>';
    });
}

function legalMemoQuote(index){
  var item = (window._legalMemoCache || [])[index];
  if(!item) return;
  var ta = document.getElementById('legalMemoResult');
  if(!ta) return;
  ta.style.display = 'block';
  ta.innerHTML = '<div style="font-size:12.5px;color:var(--text-secondary);margin-bottom:6px">引用内容（可复制）：</div>'
    + '<textarea class="legal-input" style="width:100%;min-height:120px" readonly>'+escHtml(item.content||'')+'</textarea>';
}

function legalMemoDelete(index){
  var item = (window._legalMemoCache || [])[index];
  var name = item ? item.name : '';
  if(!name || !confirm_('确定删除这条 Memos 笔记吗？')) return;
  fetch('/api/memos_delete', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({name: name})
  }).then(function(r){ return r.json(); }).then(function(d){
    showAlert(d.success?'已删除':'删除失败: '+(d.error||''), d.success?'success':'error');
    legalMemoSearch(true);
  }).catch(function(e){ showAlert('请求失败: '+e.message,'error'); });
}

