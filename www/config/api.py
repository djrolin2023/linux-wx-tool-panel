#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
乾明Linux微信运维管理面板 - 配置面板后端API 入口
实际逻辑已拆分为 www/api/ 模块
"""
import sys
sys.path.insert(0, '/wechat/www')
from api.server import main
if __name__ == '__main__':
    main()
