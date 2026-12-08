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
        # 历史曲线按分钟聚合（save_monitor_history 同分钟覆盖），30 秒采样足够，
        # 无需每 10 秒重复 spawn df/uptime/ps 子进程。
        time.sleep(30)


class PanelHTTPServer(http.server.ThreadingHTTPServer):
    """面板 API 服务器。

    - request_queue_size：TCPServer 默认 backlog=5，浏览器页面加载时瞬时几十个
      并发连接会溢出 accept 队列，后到的连接排队/重试，浏览器端表现为请求
      「挂起」（pending 0 B）甚至 Failed to fetch。扩到 128 消除该瓶颈。
    - daemon_threads：主进程退出时不等请求线程。
    """
    request_queue_size = 128
    daemon_threads = True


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
    server = PanelHTTPServer(('127.0.0.1', port), APIHandler)
    print(f'配置面板API: http://127.0.0.1:{port}（公网仅经 Caddy 反代）')
    print(f'登录页面: http://{get_local_ip()}:{port}/login')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == '__main__':
    main()
