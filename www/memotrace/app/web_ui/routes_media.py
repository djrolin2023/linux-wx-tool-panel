#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MemoTrace 留痕 Web 服务 — 媒体文件直读路由（fallback）

当预览导出目录中缺少已解码的图片/语音/视频文件时，
这些路由可直接从【原始 xwechat 目录】读取源文件并实时解码返回。

外部访问路径为 /memotrace/media/...；Caddy 的 handle_path 会剥离
/memotrace 前缀，因此后端同时注册 /media/... 与 /memotrace/media/...：
  /media/image/<md5>       图片（.dat -> jpg/png/gif）
  /media/voice/<reserved0> 语音（silk -> mp3）
  /media/video/<md5>       视频缩略图（msg/video/*/_thumb.jpg）

图片解密支持两种格式：
  - 旧版 Windows 微信（单字节 XOR）：使用 app.util.image.decode_dat
  - xwechat 4.0 V2 格式（AES-ECB + XOR）：使用 app.util.image_decrypt
"""

import os
import time
import traceback
import logging

from flask import Blueprint, send_file, jsonify, abort

import app.web_ui.gv as gv
from app.web_ui.config import MEMOTRACE_DIR, DATA_DIR
from app.DataBase import hard_link_db, media_msg_db
from app.person import Me
from app.util.image import decode_dat
from app.util import image_decrypt

logger = logging.getLogger(__name__)
media_bp = Blueprint('media', __name__)
_last_key_check = 0.0  # 上次密钥有效性校验时间戳


def _media_root():
    """媒体文件根目录：优先原始 xwechat 目录（MEDIA_ROOT），回退 Me().wx_dir"""
    return gv.MEDIA_ROOT or getattr(Me(), 'wx_dir', '') or ''


def _guess_mime(path):
    ext = os.path.splitext(path)[1].lower()
    return {
        '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
        '.png': 'image/png', '.gif': 'image/gif',
        '.mp3': 'audio/mpeg', '.mp4': 'video/mp4',
        '.webp': 'image/webp',
    }.get(ext, 'application/octet-stream')


def _get_image_key():
    """加载并校验 AES 密钥；失效时触发离线推导，必要时回退尾部推导 XOR。"""
    global _last_key_check
    now = time.time()
    if now - _last_key_check >= 300:
        image_decrypt.ensure_keys_valid(force=True)
        _last_key_check = now
    else:
        image_decrypt._load_key_file()

    if image_decrypt._KEY_CACHE['xor_key'] is None:
        root = _media_root()
        if root:
            attach_dir = os.path.join(root, 'msg', 'attach')
            if os.path.isdir(attach_dir):
                xor = image_decrypt.auto_derive_xor_key(attach_dir)
                if xor is not None:
                    image_decrypt.set_xor_key(xor)
    return image_decrypt._KEY_CACHE['aes_key']


# =========================== 图片直读 ===========================

def _serve_decoded_image(src_path):
    """解密并返回图片文件。

    先尝试 V2 解密（AES-ECB + XOR），回退到旧版单字节 XOR decode_dat。
    若 AES 密钥不可用，V2 解密仅做 XOR 部分（尾部数据可恢复）。
    """
    try:
        with open(src_path, 'rb') as f:
            head = f.read(15)
    except Exception as e:
        logger.warning("[Media] 读取图片源文件失败 %s: %s", src_path, e)
        abort(404)

    cache_dir = os.path.join(DATA_DIR, 'media_cache', 'image')
    os.makedirs(cache_dir, exist_ok=True)

    # V2 格式检测
    if image_decrypt.is_v2(head):
        aes_key = _get_image_key()
        xor_key = image_decrypt.get_xor_key()
        if aes_key:
            # 完整解密
            data = image_decrypt.decrypt_v2_file(src_path, aes_key=aes_key, xor_key=xor_key)
        else:
            # 仅 XOR 解密（AES 部分保留密文 — 结果可能无法正常显示）
            data = image_decrypt.decrypt_v2_file(src_path, aes_key=None, xor_key=xor_key)
            if image_decrypt._KEY_CACHE.get('_warned') is not True:
                logger.warning("[Media] AES key unavailable — V2 images partially decrypted (XOR only)")
                image_decrypt._KEY_CACHE['_warned'] = True

        # 推断输出格式
        ext = '.jpg'  # 默认 JPEG
        for magic, e in [(b'\xff\xd8\xff', '.jpg'), (b'\x89PNG', '.png'),
                         (b'GIF8', '.gif'), (b'RIFF', '.webp'), (b'wxgf', '.hevc')]:
            if data[:len(magic)] == magic:
                ext = e
                break

        import hashlib
        name = hashlib.md5(data).hexdigest()
        out_path = os.path.join(cache_dir, f"{name}{ext}")
        if not os.path.exists(out_path):
            with open(out_path, 'wb') as f:
                f.write(data)
        return send_file(out_path, mimetype=_guess_mime(out_path))

    # 旧版格式：使用原有 decode_dat
    out = decode_dat(src_path, cache_dir)
    if out and os.path.exists(out):
        return send_file(out, mimetype=_guess_mime(out))
    abort(404)


@media_bp.route('/media/image/<md5>')
@media_bp.route('/media/image/<md5>/<int:thumb>')
@media_bp.route('/memotrace/media/image/<md5>')
@media_bp.route('/memotrace/media/image/<md5>/<int:thumb>')
def media_image(md5, thumb=0):
    if not hard_link_db.open_flag:
        abort(404)
    try:
        root = _media_root()
        if not root:
            abort(404)
        rel = hard_link_db.get_image_by_md5(md5, thumb=bool(thumb))
        if not rel:
            if not thumb:
                abort(404)
            rel = hard_link_db.get_image_by_md5(md5, thumb=False)
            if not rel:
                abort(404)
        src = os.path.join(root, rel)
        if not os.path.exists(src):
            abort(404)
        return _serve_decoded_image(src)
    except Exception as e:
        logger.warning("[Media] 图片解码失败 md5=%s thumb=%s: %s", md5, thumb, e)
        traceback.print_exc()
        abort(404)


# =========================== 语音直读 ===========================

@media_bp.route('/media/voice/<reserved0>')
@media_bp.route('/memotrace/media/voice/<reserved0>')
def media_voice(reserved0):
    try:
        if not media_msg_db.open_flag:
            abort(404)
        out_dir = os.path.join(DATA_DIR, 'media_cache', 'voice')
        os.makedirs(out_dir, exist_ok=True)
        mp3 = media_msg_db.get_audio(reserved0, output_path=out_dir)
        if not mp3 or not os.path.exists(mp3):
            abort(404)
        return send_file(mp3, mimetype='audio/mpeg')
    except Exception as e:
        logger.warning("[Media] 语音解码失败 reserved0=%s: %s", reserved0, e)
        traceback.print_exc()
        abort(404)


# =========================== 视频缩略图直读 ===========================

@media_bp.route('/media/video/<md5>')
@media_bp.route('/memotrace/media/video/<md5>')
def media_video(md5):
    try:
        root = _media_root()
        if not root:
            abort(404)
        # 优先真实视频文件，否则回退到缩略图
        rel = hard_link_db.get_video_by_md5(md5, thumb=False)
        if not rel:
            rel = hard_link_db.get_video_by_md5(md5, thumb=True)
        if not rel:
            rel = hard_link_db._scan_video_thumb(md5, thumb=True)
        if not rel:
            abort(404)
        src = os.path.join(root, rel)
        if not os.path.exists(src):
            abort(404)
        return send_file(src, mimetype=_guess_mime(src))
    except Exception as e:
        logger.warning("[Media] 视频读取失败 md5=%s: %s", md5, e)
        traceback.print_exc()
        abort(404)


@media_bp.route('/media/status')
@media_bp.route('/memotrace/media/status')
def media_status():
    image_decrypt._load_key_file()
    aes_ok = image_decrypt._KEY_CACHE.get('aes_key') is not None
    xor_key = image_decrypt.get_xor_key()
    key_source = image_decrypt._KEY_CACHE.get('source') or ('none' if not aes_ok else 'unknown')
    return jsonify({
        'hard_link_open': hard_link_db.open_flag,
        'media_msg_open': media_msg_db.open_flag,
        'schema_v4': getattr(hard_link_db, '_schema_v4', False),
        'dir2id_count': len(getattr(hard_link_db, '_dir_map', [])),
        'media_root': _media_root(),
        'image_aes_key': 'available' if aes_ok else 'missing',
        'image_xor_key': f'0x{xor_key:02x}' if xor_key is not None else 'missing',
        'key_source': key_source,
    })
