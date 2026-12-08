#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 入口文件
模块拆分参见 app/web_ui/ 目录:
  config.py      — 路径常量
  gv.py          — 全局可变状态
  db_init.py     — 数据库初始化 / Mock 注入
  helpers.py     — 工具函数 / 消息类型配置
  routes_pages.py — 页面路由 (首页/年度报告/词云/图表...)
  routes_api.py   — API 路由 (状态/账号/联系人/分析...)
  routes_export.py — 导出路由 (HTML/CSV/TXT/DOCX/JSON...)
"""
import os
import sys
import mimetypes

# 修复 Linux 上 mimetypes 尝试读取 Windows 注册表的问题
if sys.platform.startswith('linux'):
    mimetypes.init([])

from app.web_ui.config import MEMOTRACE_DIR, PORT

# 确保 app 模块可被导入
sys.path.insert(0, MEMOTRACE_DIR)

# ---- 数据库初始化 ----
from app.web_ui.db_init import bootstrap as _db_bootstrap
_me, db_status = _db_bootstrap()

# ---- 自动解密: 启动后台调度线程 ----
from app.web_ui.auto_decrypt import start_scheduler
start_scheduler()

# ---- 创建 Flask 应用 ----
from flask import Flask, request
from werkzeug.middleware.proxy_fix import ProxyFix

app = Flask(__name__,
    template_folder=f'{MEMOTRACE_DIR}/app/web_ui/templates',
    static_folder=f'{MEMOTRACE_DIR}/app/web_ui/static')
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)


# ---- 兼容 /memotrace 前缀 ----
# 历史原因：页面路由(pages_bp)带 /memotrace 前缀，而 api/export 路由不带；
# 前端又混用 /memotrace/api/... 与 /api/... 两种写法。
# 本中间件保证：以 /memotrace 开头的请求若 404，则去掉前缀重试一次，
# 使页面(带前缀)与 api/export(无前缀)在任意反代方式下都能命中。
class _MemotracePrefixMiddleware:
    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        if not path.startswith('/memotrace'):
            return self.app(environ, start_response)
        # 先按带前缀尝试（页面路由多带 /memotrace）
        status_holder = {}
        captured = {}
        body_chunks = []

        def _capture(status, headers, exc_info=None):
            status_holder['status'] = status
            captured['headers'] = headers
            return body_chunks.append

        iterable = self.app(environ, _capture)
        try:
            for chunk in iterable:
                body_chunks.append(chunk)
        finally:
            if hasattr(iterable, 'close'):
                iterable.close()

        if not status_holder.get('status', '').startswith('404'):
            start_response(status_holder['status'], captured['headers'])
            return body_chunks

        # 404：去掉 /memotrace 前缀重试（api/export 路由不带前缀）
        new_env = environ.copy()
        new_path = path[len('/memotrace'):]
        if not new_path.startswith('/'):
            new_path = '/' + new_path
        new_env['PATH_INFO'] = new_path
        return self.app(new_env, start_response)


app.wsgi_app = _MemotracePrefixMiddleware(app.wsgi_app)

# ---- 静态文件 gzip 压缩（无额外依赖，减少 MemoTrace 首屏资源体积）----
import gzip as _gzip
_COMPRESS_MIMETYPES = {
    'text/html', 'text/css', 'text/javascript',
    'application/javascript', 'application/json', 'application/xml',
    'text/xml', 'text/plain', 'application/xhtml+xml',
    'application/rss+xml', 'image/svg+xml',
}
@app.after_request
def _gzip_static(response):
    if response.status_code != 200:
        return response
    ct = response.mimetype or ''
    if ct not in _COMPRESS_MIMETYPES:
        return response
    # 仅压缩声明支持 gzip 的客户端；服务端到服务端调用（如面板 urllib）未声明时返回明文，
    # 否则调用方会把 gzip 字节当 JSON 解码，触发 UnicodeDecodeError。
    if 'gzip' not in (request.headers.get('Accept-Encoding') or '').lower():
        return response
    # 已带 Content-Encoding 或 太小跳过
    if response.headers.get('Content-Encoding') or response.content_length and response.content_length < 512:
        return response
    if response.direct_passthrough:
        return response
    try:
        resp = response.get_data()
    except RuntimeError:
        return response
    if not resp:
        return response
    compressed = _gzip.compress(resp, compresslevel=6)
    if len(compressed) >= len(resp):
        return response
    response.set_data(compressed)
    response.headers['Content-Encoding'] = 'gzip'
    response.headers['Content-Length'] = str(len(compressed))
    response.headers['Vary'] = 'Accept-Encoding'
    return response

# ---- 导入数据库模块（供模板中用到的全局变量）----
from app.DataBase import msg_db, micro_msg_db
from app.DataBase.hard_link import decodeExtraBuf
from app.analysis import analysis
from app.web_ui.web import contact, run_flag, wxid as web_wxid

# ---- 注册蓝图 ----
from app.web_ui.routes_pages import pages_bp
from app.web_ui.routes_api import api_bp
from app.web_ui.routes_export import export_bp
from app.web_ui.routes_media import media_bp
from app.web_ui.auto_decrypt import auto_decrypt_bp
from app.web_ui.export_tasks import export_tasks_bp
from app.web_ui.health import health_bp

app.register_blueprint(pages_bp)
app.register_blueprint(api_bp)
app.register_blueprint(export_bp)
app.register_blueprint(media_bp)
app.register_blueprint(auto_decrypt_bp)
app.register_blueprint(export_tasks_bp)
app.register_blueprint(health_bp)

# ---- 向后兼容：导出 prepare_workspace_data ----
from app.web_ui.helpers import prepare_workspace_data  # noqa: F401 - 供外部动态导入

# ---- 主入口 ----
def run_server(port=None):
    p = port or PORT
    # 原生层（SQLite/ffmpeg）崩溃时把 Python 调用栈写入 journal，便于定位
    import faulthandler
    faulthandler.enable()
    print(f"[MemoTrace] 服务启动: http://127.0.0.1:{p}（公网仅经 Caddy 反代）")
    # 多线程运行：底层 SQLite/SQLCipher 的 C 连接非线程安全，并发访问会触发
    # SEGV。防崩溃策略改为「各 DB 模块内部用 threading.Lock 串行化自己的 cursor
    # 查询」，路由层所有直接 cursor 操作也必须加对应模块的锁（见 routes_api）。
    # 这样既支持并发请求并行进入（静态资源/轻量接口不被拖垮），又避免共享连接
    # 被并发访问。此前 threaded=False 全局串行虽不崩但导致前端加载雪崩卡死，已弃用。
    app.run(debug=False, host='127.0.0.1', port=p, use_reloader=False, threaded=True)

if __name__ == '__main__':
    run_server()
