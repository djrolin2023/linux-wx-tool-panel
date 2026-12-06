import os.path
import subprocess
import sys
import traceback
from os import system
import sqlite3
import threading
import xml.etree.ElementTree as ET
from pilk import decode

from app.log import logger

lock = threading.RLock()
db_path = "./app/Database/Msg/MediaMSG.db"


def get_ffmpeg_path():
    """获取 ffmpeg 可执行文件路径。

    - Linux：优先使用系统 PATH 中的 ffmpeg（/usr/bin/ffmpeg）。
    - Windows：优先使用系统 ffmpeg，否则回退到打包资源目录的 ffmpeg.exe。
    返回的路径保证存在（系统或打包资源），否则为空字符串。
    """
    import shutil
    # 优先使用系统 ffmpeg（Linux / 已加入 PATH 的 Windows 均适用）
    system_ffmpeg = shutil.which('ffmpeg')
    if system_ffmpeg and os.path.exists(system_ffmpeg):
        return system_ffmpeg
    # 打包后的资源目录（仅 Windows PyInstaller）
    resource_dir = getattr(sys, '_MEIPASS', os.path.abspath(os.path.dirname(__file__)))
    ffmpeg_path = os.path.join(resource_dir, 'app', 'resources', 'data', 'ffmpeg.exe')
    if os.path.exists(ffmpeg_path):
        return ffmpeg_path
    return ''


def singleton(cls):
    _instance = {}

    def inner():
        if cls not in _instance:
            _instance[cls] = cls()
        return _instance[cls]

    return inner


@singleton
class MediaMsg:
    def __init__(self):
        self.DB = None
        self.cursor: sqlite3.Cursor = None
        self.open_flag = False
        self.is_xwechat = None  # None=未检测, True=xwechat(VoiceInfo), False=Windows(Media)
        self.init_database()

    def _detect_schema(self):
        if self.is_xwechat is not None:
            return
        if self.cursor is None:
            self.is_xwechat = False
            return
        try:
            cur = self.DB.cursor() if self.DB else self.cursor
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='VoiceInfo'")
            self.is_xwechat = bool(cur.fetchone())
        except Exception:
            self.is_xwechat = False

    def init_database(self):
        if not self.open_flag:
            if os.path.exists(db_path):
                self.DB = sqlite3.connect(db_path, check_same_thread=False)
                # '''创建游标'''
                self.cursor = self.DB.cursor()
                self.open_flag = True
                self._detect_schema()

    def get_media_buffer(self, reserved0):
        self._detect_schema()
        if self.is_xwechat:
            # xwechat：VoiceInfo(svr_id, voice_data, data_index)
            sql = '''
                SELECT voice_data
                FROM VoiceInfo
                WHERE svr_id = ?
                ORDER BY CAST(data_index AS INTEGER) ASC
                LIMIT 1
            '''
        else:
            # Windows WeChat：Media(Reserved0, Buf, ...)
            sql = '''
                SELECT Buf
                FROM Media
                WHERE Reserved0 = ?
            '''
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [reserved0])
            result = self.cursor.fetchone()
        finally:
            lock.release()
        return result[0] if result else None

    def get_audio(self, reserved0, output_path):
        # reserved0 会用于文件名，必须是纯标识，禁止路径分隔符与 shell 元字符
        import re
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', str(reserved0)):
            raise ValueError('无效的语音标识')
        buf = self.get_media_buffer(reserved0)
        if not buf:
            return ''
        os.makedirs(output_path, exist_ok=True)
        silk_path = os.path.join(output_path, f"{reserved0}.silk")
        pcm_path = os.path.join(output_path, f"{reserved0}.pcm")
        mp3_path = os.path.join(output_path, f"{reserved0}.mp3")
        if os.path.exists(mp3_path):
            return mp3_path
        with open(silk_path, "wb") as f:
            f.write(buf)
        ffmpeg_path = get_ffmpeg_path()
        try:
            decode(silk_path, pcm_path, 44100)
            if not ffmpeg_path:
                raise RuntimeError("未找到可用的 ffmpeg 可执行文件（请安装 ffmpeg 或放入资源目录）")
            # 用参数列表调用，避免 reserved0/路径中的字符被 shell 解释
            cmd = [ffmpeg_path, '-loglevel', 'quiet', '-y', '-f', 's16le', '-i', pcm_path,
                   '-ar', '44100', '-ac', '1', mp3_path]
            proc = subprocess.run(cmd, shell=False, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=120)
            if not os.path.exists(mp3_path):
                raise RuntimeError("ffmpeg 转换失败: " + (proc.stderr or b'').decode('utf-8', 'replace')[:300])
        except Exception as e:
            print(f"Error: {e}")
            logger.error(f'语音发送错误\n{traceback.format_exc()}')
            return ''
        finally:
            for p in (silk_path, pcm_path):
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass
        return mp3_path

    def get_audio_path(self, reserved0, output_path):
        """返回 mp3 的相对路径（统一正斜杠，兼容 Windows/Linux 路径拼接）"""
        mp3_path = os.path.join(output_path, f"{reserved0}.mp3")
        return mp3_path.replace("\\", "/")

    def get_audio_text(self, content):
        try:
            root = ET.fromstring(content)
            transtext = root.find(".//voicetrans").get("transtext")
            return transtext
        except Exception:
            import traceback; traceback.print_exc()
            return ""

    def close(self):
        if self.open_flag:
            try:
                lock.acquire(True)
                self.open_flag = False
                self.DB.close()
            finally:
                lock.release()

    def __del__(self):
        self.close()


if __name__ == '__main__':
    db_path = './Msg/MediaMSG.db'
    media_msg_db = MediaMsg()
    reserved = '2865682741418252473'
    path = media_msg_db.get_audio(reserved, r"D:\gou\message\WeChatMsg")
    print(path)
