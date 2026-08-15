#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
乾明Linux微信运维管理面板 - 配置面板服务入口
"""
import http.server
import os
import subprocess
import threading
import time

from .config import load_env
from .utils import get_local_ip
from .handler import APIHandler
from . import monitor as _monitor


def create_ddns_service():
    """创建 DDNS-GO systemd 服务文件"""
    env = load_env()
    ddns_port = env.get('DDNS_PORT', '9876')
    svc = f'''[Unit]
Description=DDNS-GO Dynamic DNS Service
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/ddns-go -l :{ddns_port} -f 300 -c /wechat/ddns-go/.ddns_go_config.yaml
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
'''
    with open('/etc/systemd/system/ddns-go.service', 'w') as f:
        f.write(svc)
    subprocess.run(['systemctl', 'daemon-reload'], timeout=5)


def _monitor_collector():
    """后台持续采集系统监控，保证历史曲线不依赖前端页面打开。"""
    while True:
        try:
            _monitor.save_monitor_history(_monitor.get_system_monitor())
        except Exception:
            pass
        time.sleep(10)


def main():
    # 首次运行：创建 DDNS 服务
    if not os.path.exists('/etc/systemd/system/ddns-go.service'):
        create_ddns_service()
    os.makedirs('/wechat/ddns-go', exist_ok=True)

    # 后台持续采集监控（每 10s 一条），独立于前端轮询
    t = threading.Thread(target=_monitor_collector, daemon=True)
    t.start()

    env = load_env()
    port = int(env.get('API_PORT', '8090'))
    # 并发安全：ThreadingHTTPServer 每请求一线程，避免 5 个并发请求被串行排队（原 HTTPServer 实测线性递增 16s）
    server = http.server.ThreadingHTTPServer(('0.0.0.0', port), APIHandler)
    print(f'配置面板API: http://0.0.0.0:{port}')
    print(f'登录页面: http://{get_local_ip()}:{port}/login')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == '__main__':
    main()
