/* ============================================================
   面板版本号 —— 单一数据源
   改版本只需修改下面的 APP_VERSION，所有显示位置自动同步。
   格式：YY.MM.DD（与面板历史版本日期格式一致）
   ============================================================ */
(function () {
  'use strict';

  var APP_VERSION = '26.12.06';
  window.APP_VERSION = APP_VERSION;
  window.APP_VERSION_FULL = 'V ' + APP_VERSION;

  function fill(root) {
    var nodes = (root || document).querySelectorAll('[data-app-version]');
    for (var i = 0; i < nodes.length; i++) {
      if (nodes[i].textContent !== window.APP_VERSION_FULL) {
        nodes[i].textContent = window.APP_VERSION_FULL;
      }
    }
  }
  window.applyAppVersion = fill;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { fill(document); });
  } else {
    fill(document);
  }

  // 内容区（about.html 等片段）由 JS 动态注入，自动补齐新插入的节点
  if (typeof MutationObserver !== 'undefined') {
    var observer = new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var added = records[i].addedNodes;
        for (var j = 0; j < added.length; j++) {
          if (added[j].nodeType === 1) {
            if (added[j].hasAttribute && added[j].hasAttribute('data-app-version') &&
                added[j].textContent !== window.APP_VERSION_FULL) {
              added[j].textContent = window.APP_VERSION_FULL;
            }
            fill(added[j]);
          }
        }
      }
    });
    observer.observe(document.documentElement, { childList: true, subtree: true });
  }
})();
