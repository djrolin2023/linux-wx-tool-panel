import binascii
import os
import re
import sqlite3
import threading
import traceback
import xml.etree.ElementTree as ET

from app.log import log, logger
from app.util.protocbuf.msg_pb2 import MessageBytesExtra

# 使用可重入锁：get_image_by_md5 在持有锁的情况下会调用 _get_image_by_md5_v4，
# 后者同样会加锁，普通 Lock 会导致同一线程死锁。
image_db_lock = threading.RLock()
video_db_lock = threading.RLock()
# 自动适配文件名：Windows WeChat 用 HardLinkImage.db，本地导出可能是 HardLink.db，新版 xwechat 用 hardlink.db
_IMAGE_DB_CANDIDATES = [
    "./app/Database/Msg/HardLinkImage.db",
    "./app/Database/Msg/HardLink.db",
    "./app/Database/Msg/hardlink.db",
]
_VIDEO_DB_CANDIDATES = [
    "./app/Database/Msg/HardLinkVideo.db",
    "./app/Database/Msg/HardLink.db",
    "./app/Database/Msg/hardlink.db",
]
root_path = "FileStorage/MsgAttach/"
video_root_path = "FileStorage/Video/"

# ---------- xwechat 4.x 图片/视频：按消息哈希扫描磁盘定位 .dat ----------
# xwechat 没有 HardLinkImage.db 硬链接表，图片/视频直接存于
#   msg/attach/{hash}/{date}/Img/{md5}.dat  /  msg/video/{date}/{file}.dat
# 文件名即消息里的 md5/newmd5 哈希。这里递归解析 protobuf(BytesExtra/message_content)
# 提取 32 位 hex 候选哈希，再在磁盘上按文件名匹配。
_IMG_SCAN_CACHE = {}    # up_dir -> {hash_lower: relpath(相对 up_dir)}
_VIDEO_SCAN_CACHE = {}


def _varint(buf, i):
    shift = 0
    result = 0
    while i < len(buf):
        b = buf[i]
        i += 1
        result |= (b & 0x7f) << shift
        if not (b & 0x80):
            return result, i
        shift += 7
    raise ValueError('varint')


def _pb_parse_strings(buf, out):
    """递归提取 protobuf 中所有 length-delimited 的 32 位 hex 字符串(候选 md5/newmd5)"""
    i = 0
    n = len(buf)
    while i < n:
        try:
            key, i = _varint(buf, i)
        except Exception:
            break
        wt = key & 7
        if wt == 0:
            try:
                _, i = _varint(buf, i)
            except Exception:
                break
        elif wt == 2:
            try:
                ln, i = _varint(buf, i)
            except Exception:
                break
            if i + ln > n:
                break
            val = buf[i:i + ln]
            i += ln
            try:
                s = val.decode('ascii')
                if re.fullmatch(r'[0-9a-f]{32}', s):
                    out.append(s)
            except Exception:
                pass
            if 0 < ln < 256:
                _pb_parse_strings(val, out)
        elif wt == 5:
            i += 4
        elif wt == 1:
            i += 8
        else:
            break


def _build_hash_map(up_dir, sub, cache):
    """扫描磁盘,构建 {md5_lower: 相对 up_dir 的路径}。
    sub='Img'  : 扫描 msg/attach 下所有 Img 目录里的 {md5}.dat。
    sub='Video': 扫描 msg/video,{md5}.mp4 -> 全视频; {md5}_thumb.jpg -> 缩略图。
    返回 (full_map, thumb_map);Img 的 thumb_map 为空。仅首次全量遍历,后续走缓存。
    """
    if up_dir in cache:
        return cache[up_dir]
    full = {}
    thumb = {}
    if sub == 'Img':
        base = os.path.join(up_dir, 'msg', 'attach')
        if os.path.isdir(base):
            for root, _, files in os.walk(base):
                if not (os.sep + 'Img' + os.sep in root or root.endswith(os.sep + 'Img')):
                    continue
                for f in files:
                    if not f.endswith('.dat'):
                        continue
                    h = f[:-4]
                    # 缩略图形如 {md5}_t.dat
                    if h.endswith('_t'):
                        hh = h[:-2]
                        if re.fullmatch(r'[0-9a-fA-F]{32}', hh):
                            thumb[hh.lower()] = os.path.relpath(os.path.join(root, f), up_dir)
                    elif re.fullmatch(r'[0-9a-fA-F]{32}', h):
                        full[h.lower()] = os.path.relpath(os.path.join(root, f), up_dir)
    else:  # Video
        base = os.path.join(up_dir, 'msg', 'video')
        if os.path.isdir(base):
            for root, _, files in os.walk(base):
                for f in files:
                    name, ext = os.path.splitext(f)
                    if ext.lower() == '.mp4' and re.fullmatch(r'[0-9a-fA-F]{32}', name):
                        full[name.lower()] = os.path.relpath(os.path.join(root, f), up_dir)
                    elif name.endswith('_thumb') and ext.lower() in ('.jpg', '.jpeg', '.png'):
                        hh = name[:-6]
                        if re.fullmatch(r'[0-9a-fA-F]{32}', hh):
                            thumb[hh.lower()] = os.path.relpath(os.path.join(root, f), up_dir)
    cache[up_dir] = (full, thumb)
    return cache[up_dir]


def _xwechat_relpath(up_dir, content, bytesExtra, sub, cache, thumb=False):
    """xwechat: 从 protobuf 提取哈希并在磁盘上按文件名匹配,返回相对 up_dir 的路径"""
    if not up_dir:
        return None
    cands = []
    if bytesExtra:
        _pb_parse_strings(bytesExtra, cands)
    if content:
        _pb_parse_strings(content, cands)
    full_map, thumb_map = _build_hash_map(up_dir, sub, cache)
    # 严格按请求类型匹配:原图/原视频只认 full_map,缩略图只认 thumb_map。
    # 不再双向回退——否则原视频缺失时会被缩略图 jpg 冒充,浏览器当成视频无法播放。
    target = thumb_map if thumb else full_map
    for h in cands:
        key = h.lower()
        if key in target:
            return target[key]
    return None



@log
def get_md5_from_xml(content, type_="img"):
    try:
        # 解析XML
        root = ET.fromstring(content)
        if type_ == "img":
            # 提取md5的值
            md5_value = root.find(".//img").get("md5")
        elif type_ == "video":
            md5_value = root.find(".//videomsg").get("md5")
        # print(md5_value)
        return md5_value
    except ET.ParseError:
        return None


def decodeExtraBuf(extra_buf_content: bytes):
    if not extra_buf_content:
        return {
            "region": ('', '', ''),
            "signature": '',
            "telephone": '',
            "gender": 0,
        }
    trunkName = {
        b"\x46\xCF\x10\xC4": "个性签名",
        b"\xA4\xD9\x02\x4A": "国家",
        b"\xE2\xEA\xA8\xD1": "省份",
        b"\x1D\x02\x5B\xBF": "市",
        # b"\x81\xAE\x19\xB4": "朋友圈背景url",
        # b"\xF9\x17\xBC\xC0": "公司名称",
        # b"\x4E\xB9\x6D\x85": "企业微信属性",
        # b"\x0E\x71\x9F\x13": "备注图片",
        b"\x75\x93\x78\xAD": "手机号",
        b"\x74\x75\x2C\x06": "性别",
    }
    res = {"手机号": ""}
    off = 0
    try:
        for key in trunkName:
            trunk_head = trunkName[key]
            try:
                off = extra_buf_content.index(key) + 4
            except Exception:
                import traceback; traceback.print_exc()
                pass
            char = extra_buf_content[off: off + 1]
            off += 1
            if char == b"\x04":  # 四个字节的int，小端序
                intContent = extra_buf_content[off: off + 4]
                off += 4
                intContent = int.from_bytes(intContent, "little")
                res[trunk_head] = intContent
            elif char == b"\x18":  # utf-16字符串
                lengthContent = extra_buf_content[off: off + 4]
                off += 4
                lengthContent = int.from_bytes(lengthContent, "little")
                strContent = extra_buf_content[off: off + lengthContent]
                off += lengthContent
                res[trunk_head] = strContent.decode("utf-16").rstrip("\x00")
        return {
            "region": (res["国家"], res["省份"], res["市"]),
            "signature": res["个性签名"],
            "telephone": res["手机号"],
            "gender": res["性别"],
        }
    except:
        logger.error(f'联系人解析错误:\n{traceback.format_exc()}')
        return {
            "region": ('', '', ''),
            "signature": '',
            "telephone": '',
            "gender": 0,
        }


def singleton(cls):
    _instance = {}

    def inner():
        if cls not in _instance:
            _instance[cls] = cls()
        return _instance[cls]

    return inner


@singleton
class HardLink:
    def __init__(self):
        self.imageDB = None
        self.videoDB = None
        self.image_cursor = None
        self.video_cursor = None
        self.DB = None
        self.cursor = None
        self.open_flag = False
        self._schema_v4 = False  # Linux xwechat 新 schema
        self._schema_checked = False  # schema 是否已检测
        self._dir_map = []  # v4: rowid -> username(dir 名)
        self._media_root = ''  # 媒体文件根目录（原始 xwechat 目录）
        self.init_database()

    def _detect_schema(self, cur):
        """检测数据库 schema 版本（旧版 Windows WeChat vs 新版 xwechat v4）"""
        try:
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='image_hardlink_info_v4'")
            if cur.fetchone():
                self._schema_v4 = True
                return True
        except Exception:
            pass
        self._schema_v4 = False
        return False

    def _init_schema_v4(self):
        """初始化 v4 schema 的硬链接查找辅助数据"""
        if not self._schema_v4:
            self._dir_map = []
            return
        c = (self.image_cursor or self.video_cursor or getattr(self, 'cursor', None))
        if not c:
            return
        try:
            # 构建 dir2id 映射表：rowid → username（目录名/日期）
            c.execute("SELECT username FROM dir2id ORDER BY rowid")
            self._dir_map = [row[0] for row in c.fetchall()]
        except Exception:
            self._dir_map = []

    def _ensure_schema_init(self, cur):
        """确保 schema 已检测和初始化（只执行一次）"""
        if self._schema_checked:
            return
        self._detect_schema(cur)
        self._init_schema_v4()
        self._schema_checked = True

    @staticmethod
    def _normalize_md5(md5):
        """数据库 md5 列存的是十六进制字符串，统一转成字符串以便 TEXT 匹配"""
        if isinstance(md5, bytes):
            try:
                return md5.hex()
            except Exception:
                return md5
        return md5

    def attach_connection(self, conn, kind='both', media_root=''):
        """外部（Web 服务）注入连接，保持 image/video cursor 命名与类内部一致。

        kind='both' 表示同一个库同时包含 image/video 表（v4 hardlink.db 与
        旧版 HardLink.db 均如此）。media_root 为媒体文件所在的根目录
        （原始 xwechat 目录，而非仅含数据库的解密目录）。
        """
        if conn is None:
            return
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM sqlite_master")
        if kind in ('image', 'both'):
            self.imageDB = conn
            self.image_cursor = cur
        if kind in ('video', 'both'):
            self.videoDB = conn
            self.video_cursor = cur
        # 兼容字段
        self.DB = conn
        self.cursor = cur
        self.open_flag = True
        if media_root:
            self._media_root = media_root
        # 立即检测 schema（web 路径下 init_database 不会被调用）
        self._ensure_schema_init(cur)
        print(f"[MemoTrace] HardLink 已挂载连接，schema_v4={self._schema_v4}, "
              f"dir2id 共 {len(self._dir_map)} 条")

    def init_database(self):
        """尝试使用非加密路径初始化（作为 fallback），若文件为加密格式则跳过"""
        if self.open_flag:
            return
        actual_image_path = None
        for p in _IMAGE_DB_CANDIDATES:
            if os.path.exists(p):
                actual_image_path = p
                break
        if actual_image_path:
            try:
                db = sqlite3.connect(actual_image_path, check_same_thread=False)
                cur = db.cursor()
                cur.execute("SELECT count(*) FROM sqlite_master")
                self.imageDB = db
                self.image_cursor = cur
                self._detect_schema(cur)
                self._init_schema_v4()
                self.open_flag = True
            except sqlite3.DatabaseError:
                pass

        actual_video_path = None
        for p in _VIDEO_DB_CANDIDATES:
            if os.path.exists(p):
                actual_video_path = p
                break
        if actual_video_path:
            try:
                if actual_image_path and os.path.samefile(actual_video_path, actual_image_path):
                    self.videoDB = self.imageDB
                    self.video_cursor = self.image_cursor
                else:
                    db = sqlite3.connect(actual_video_path, check_same_thread=False)
                    cur = db.cursor()
                    cur.execute("SELECT count(*) FROM sqlite_master")
                    self.videoDB = db
                    self.video_cursor = cur
                self.open_flag = True
            except sqlite3.DatabaseError:
                pass

    def _ensure_schema_init(self, cur):
        """确保 schema 已检测和初始化（仅执行一次）"""
        if self._schema_checked:
            return
        self._detect_schema(cur)
        self._init_schema_v4()
        self._schema_checked = True

    def _get_image_by_md5_v4(self, md5):
        """v4 schema (Linux xwechat) 图片查找"""
        cur = self.image_cursor if self.image_cursor else getattr(self, 'cursor', None)
        if not cur:
            return None
        self._ensure_schema_init(cur)
        if not self._schema_v4:
            return None
        md5_hex = self._normalize_md5(md5)
        sql = """
            SELECT md5, file_name, dir1, dir2, type
            FROM image_hardlink_info_v4
            WHERE md5 = ?
            ORDER BY type DESC
            LIMIT 1
        """
        try:
            image_db_lock.acquire(True)
            try:
                cur.execute(sql, [md5_hex])
                row = cur.fetchone()
            except (AttributeError, sqlite3.OperationalError):
                return None
            finally:
                image_db_lock.release()
        except Exception:
            return None

        if not row:
            return None
        dir1_id, dir2_id = row[2], row[3]
        dir_map = getattr(self, '_dir_map', [])
        dir1_name = dir_map[dir1_id - 1] if 0 < dir1_id <= len(dir_map) else str(dir1_id)
        dir2_name = dir_map[dir2_id - 1] if 0 < dir2_id <= len(dir_map) else str(dir2_id)
        file_name = row[1]
        # Linux xwechat 图片路径: msg/attach/{hash}/{date}/Img/{filename}
        return f"msg/attach/{dir1_name}/{dir2_name}/Img/{file_name}" if not os.path.isabs(file_name) else file_name

    def _get_image_by_md5_legacy(self, md5):
        """旧版 schema (Windows WeChat) 图片查找"""
        cur = self.image_cursor if self.image_cursor else getattr(self, 'cursor', None)
        if not cur:
            return None
        md5_hex = self._normalize_md5(md5)
        sql = """
            select Md5Hash,MD5,FileName,HardLinkImageID.Dir as DirName1,HardLinkImageID2.Dir as DirName2
            from HardLinkImageAttribute
            join HardLinkImageID on HardLinkImageAttribute.DirID1 = HardLinkImageID.DirID
            join HardLinkImageID as HardLinkImageID2 on HardLinkImageAttribute.DirID2 = HardLinkImageID2.DirID
            where MD5 = ?;
            """
        try:
            image_db_lock.acquire(True)
            try:
                cur.execute(sql, [md5_hex])
            except (AttributeError, sqlite3.OperationalError):
                return None
            result = cur.fetchone()
            return result
        finally:
            image_db_lock.release()

    def get_image_by_md5(self, md5, thumb=False):
        """返回相对 wx_dir 的图片路径字符串（v4: msg/attach/.../Img/xxx.dat；
        legacy: FileStorage/MsgAttach/.../Image|Thumb/.../xxx.dat）。查不到返回 None。
        """
        if not md5:
            return None
        if not self.open_flag:
            return None

        cur = self.image_cursor if self.image_cursor else getattr(self, 'cursor', None)
        if not cur:
            return None

        self._ensure_schema_init(cur)
        md5_hex = self._normalize_md5(md5)

        if self._schema_v4:
            result = self._get_image_by_md5_v4(md5_hex)
            if result:
                return result
            # v4 表查不到时回退旧版表（部分混合库）
            legacy = self._get_image_by_md5_legacy(md5_hex)
        else:
            legacy = self._get_image_by_md5_legacy(md5_hex)

        # Legacy schema -> 拼装相对路径
        if legacy:
            dir1 = legacy[3]
            dir2 = legacy[4]
            data_image = legacy[2]
            dir0 = "Thumb" if thumb else "Image"
            return os.path.join(root_path, dir1, dir0, dir2, data_image)
        return None

    def _get_video_by_md5_v4(self, md5):
        """v4 schema (Linux xwechat) 视频查找。
        磁盘布局：msg/video/{date}/{file_name}（file_name 来自 video_hardlink_info_v4）。
        """
        cur = self.video_cursor if self.video_cursor else getattr(self, 'cursor', None)
        if not cur:
            return None
        self._ensure_schema_init(cur)
        if not self._schema_v4:
            return None
        md5_hex = self._normalize_md5(md5)
        sql = """
            SELECT md5, file_name, dir1, dir2, type
            FROM video_hardlink_info_v4
            WHERE md5 = ?
            ORDER BY type DESC
            LIMIT 1
        """
        try:
            video_db_lock.acquire(True)
            try:
                cur.execute(sql, [md5_hex])
                row = cur.fetchone()
            except (AttributeError, sqlite3.OperationalError):
                return None
            finally:
                video_db_lock.release()
        except Exception:
            return None

        if not row:
            return None
        dir2_id = row[3]
        dir_map = getattr(self, '_dir_map', [])
        dir2_name = dir_map[dir2_id - 1] if 0 < dir2_id <= len(dir_map) else str(dir2_id)
        file_name = row[1]
        # Linux xwechat 视频路径：msg/video/{date}/{filename}
        return f"msg/video/{dir2_name}/{file_name}" if not os.path.isabs(file_name) else file_name

    def get_video_by_md5(self, md5, thumb=False):
        """返回相对 wx_dir 的视频路径字符串；查不到返回 None。"""
        if not md5:
            return None
        if not self.open_flag:
            return None
        cur = self.video_cursor if self.video_cursor else getattr(self, 'cursor', None)
        if not cur:
            return None
        self._ensure_schema_init(cur)
        md5_hex = self._normalize_md5(md5)

        if self._schema_v4:
            result = self._get_video_by_md5_v4(md5_hex)
            if result:
                # v4 表存的是完整视频文件；缩略图同名加 _thumb
                if thumb:
                    base, _ = os.path.splitext(result)
                    return base + "_thumb.jpg"
                return result

        # Legacy schema -> 拼装相对路径
        sql = """
            select Md5Hash,MD5,FileName,HardLinkVideoID2.Dir as DirName2
            from HardLinkVideoAttribute
            join HardLinkVideoID as HardLinkVideoID2 on HardLinkVideoAttribute.DirID2 = HardLinkVideoID2.DirID
            where MD5 = ?;
            """
        try:
            video_db_lock.acquire(True)
            try:
                cur.execute(sql, [md5_hex])
            except sqlite3.OperationalError:
                return None
            except (AttributeError,):
                self.init_database()
                cur = self.video_cursor if self.video_cursor else getattr(self, 'cursor', None)
                if cur is None:
                    return None
                cur.execute(sql, [md5_hex])
            result = cur.fetchone()
        finally:
            video_db_lock.release()
        if not result:
            return None
        dir2 = result[3]
        data_image = result[2].split(".")[0] + ".jpg" if thumb else result[2]
        # 旧版 Windows WeChat 视频路径
        return os.path.join(video_root_path, dir2, data_image)

    def _scan_video_thumb(self, md5_hex, thumb=True):
        """xwechat 视频表为空时，按 md5 在 msg/video/*/ 目录扫描缩略图/视频文件。"""
        root = self._media_root or ''
        if not root:
            return None
        base = os.path.join(root, 'msg', 'video')
        if not os.path.isdir(base):
            return None
        # 视频/缩略图文件名前缀通常为 md5（或 newmd5）
        prefix = md5_hex
        suffix = "_thumb.jpg" if thumb else ".mp4"
        for date_dir in os.listdir(base):
            dd = os.path.join(base, date_dir)
            if not os.path.isdir(dd):
                continue
            for f in os.listdir(dd):
                name, ext = os.path.splitext(f)
                if name.startswith(prefix) and (f.endswith(suffix) or (not thumb and ext in ('.mp4', '.mov'))):
                    return os.path.join('msg', 'video', date_dir, f)
        return None

    def get_image_original(self, content, bytesExtra) -> str:
        msg_bytes = MessageBytesExtra()
        msg_bytes.ParseFromString(bytesExtra)
        result = ''
        for tmp in msg_bytes.message2:
            if tmp.field1 != 4:
                continue
            pathh = tmp.field2  # wxid\FileStorage\...
            pathh = "\\".join(pathh.split("\\")[1:])
            return pathh
        md5 = get_md5_from_xml(content)
        if md5:
            result = self.get_image_by_md5(binascii.unhexlify(md5), thumb=False) or ''
        return result

    def get_image_thumb(self, content, bytesExtra) -> str:
        msg_bytes = MessageBytesExtra()
        msg_bytes.ParseFromString(bytesExtra)
        result = ''
        for tmp in msg_bytes.message2:
            if tmp.field1 != 3:
                continue
            pathh = tmp.field2  # wxid\FileStorage\...
            pathh = "\\".join(pathh.split("\\")[1:])
            return pathh
        md5 = get_md5_from_xml(content)
        if md5:
            result = self.get_image_by_md5(binascii.unhexlify(md5), thumb=True) or ''
        return result

    def get_image(self, content, bytesExtra, up_dir="", thumb=False) -> str:
        msg_bytes = MessageBytesExtra()
        msg_bytes.ParseFromString(bytesExtra)

        def _norm(p):
            # 兼容 Windows 风格 \ 分隔与 wxid 前缀段
            p = p.replace("\\", "/")
            segs = [s for s in p.split("/") if s]
            if segs and segs[0].lower().startswith("wxid"):
                p = "/".join(segs[1:])
            return p

        if thumb:
            result = self.get_image_thumb(content, bytesExtra)
        else:
            result = self.get_image_original(content, bytesExtra)
        # protobuf 原始路径在 up_dir 下不存在时，显式回退按 md5 查硬链接表
        if result and not os.path.exists(os.path.join(up_dir, _norm(result))):
            md5 = get_md5_from_xml(content)
            if md5:
                r2 = self.get_image_by_md5(binascii.unhexlify(md5), thumb=thumb) or ''
                if r2:
                    result = r2
        # xwechat: 硬链接表/protobuf 路径无法命中真实文件时,按消息哈希扫描磁盘 msg/attach 定位 .dat
        if not (result and os.path.exists(os.path.join(up_dir or self._media_root, _norm(result)))):
            scan = _xwechat_relpath(up_dir or self._media_root, content, bytesExtra, 'Img', _IMG_SCAN_CACHE, thumb=thumb)
            if scan:
                result = scan
        if result:
            result = _norm(result)
        return result

    def get_video(self, content, bytesExtra, thumb=False, up_dir=""):
        base = up_dir or self._media_root

        def _norm(p):
            p = p.replace("\\", "/")
            segs = [s for s in p.split("/") if s]
            if segs and segs[0].lower().startswith("wxid"):
                p = "/".join(segs[1:])
            return p

        result = ''
        try:
            msg_bytes = MessageBytesExtra()
            msg_bytes.ParseFromString(bytesExtra)
            for tmp in msg_bytes.message2:
                if tmp.field1 != (3 if thumb else 4):
                    continue
                pathh = tmp.field2  # wxid\FileStorage\...
                pathh = "\\".join(pathh.split("\\")[1:])
                result = pathh
                break
        except Exception:
            pass
        # protobuf 路径命中真实文件则直接返回
        if result and base and os.path.exists(os.path.join(base, _norm(result))):
            return _norm(result)

        md5 = get_md5_from_xml(content, type_="video")
        if md5:
            md5_hex = self._normalize_md5(binascii.unhexlify(md5)) if isinstance(md5, bytes) else md5
            r2 = self.get_video_by_md5(md5_hex, thumb=thumb)
            if r2:
                return r2
            # xwechat 视频表为空时的回退：按 md5 扫描缩略图/视频
            scan = self._scan_video_thumb(md5_hex, thumb=thumb)
            if scan:
                return scan
        # xwechat: 按消息哈希扫描磁盘 msg/video 定位 mp4/缩略图
        xr = _xwechat_relpath(base, content, bytesExtra, 'Video', _VIDEO_SCAN_CACHE, thumb=thumb)
        if xr:
            return xr
        # 原视频/缩略图均定位不到时返回 None，让 exporter 降级为缩略图图片或跳过，
        # 而非返回空字符串导致浏览器拿到空 video 路径无法播放
        return None if not result else _norm(result)

    def close(self):
        if self.open_flag:
            try:
                image_db_lock.acquire(True)
                video_db_lock.acquire(True)
                self.open_flag = False
                if self.imageDB is not None:
                    self.imageDB.close()
                if self.videoDB is not None and self.videoDB is not self.imageDB:
                    self.videoDB.close()
            finally:
                image_db_lock.release()
                video_db_lock.release()
            self.imageDB = None
            self.videoDB = None
            self.image_cursor = None
            self.video_cursor = None
            self.DB = None
            self.cursor = None

    def __del__(self):
        self.close()


# 6b02292eecea118f06be3a5b20075afc_t

if __name__ == "__main__":
    msg_root_path = "./Msg/"
    image_db_path = "./Msg/HardLinkImage.db"
    video_db_path = "./Msg/HardLinkVideo.db"
    hard_link_db = HardLink()
    hard_link_db.init_database()
    # content = '''<?xml version="1.0"?><msg>\n\t<img aeskey="bc37a58c32cb203ee9ac587b068e5853" encryver="1" cdnthumbaeskey="bc37a58c32cb203ee9ac587b068e5853" cdnthumburl="3057020100044b30490201000204d181705002032f5405020428a7b4de02046537869d042462313532363539632d663930622d343463302d616636662d333837646434633061626534020401150a020201000405004c4c6d00" cdnthumblength="3097" cdnthumbheight="120" cdnthumbwidth="68" cdnmidheight="0" cdnmidwidth="0" cdnhdheight="0" cdnhdwidth="0" cdnmidimgurl="3057020100044b30490201000204d181705002032f5405020428a7b4de02046537869d042462313532363539632d663930622d343463302d616636662d333837646434633061626534020401150a020201000405004c4c6d00" length="57667" md5="6844b812d5d514eb6878657e0bf4cdbb" originsourcemd5="1dfdfa24922270ea1cb5daba103f45ca" />\n\t<platform_signature></platform_signature>\n\t<imgdatahash></imgdatahash>\n</msg>\n'''
    # print(hard_link_db.get_image(content))
    # print(hard_link_db.get_image(content, thumb=False))
    # result = get_md5_from_xml(content)
    # print(result)
    content = """<?xml version="1.0"?>
<msg>
	<videomsg aeskey="d635d2013d221dbd05a4eab3a8185f5a" cdnvideourl="3057020100044b304902010002040297cead02032f540502042ba7b4de020465673b74042438316562356530652d653764352d343263632d613531642d6464383661313330623965330204052400040201000405004c537500" cdnthumbaeskey="d635d2013d221dbd05a4eab3a8185f5a" cdnthumburl="3057020100044b304902010002040297cead02032f540502042ba7b4de020465673b74042438316562356530652d653764352d343263632d613531642d6464383661313330623965330204052400040201000405004c537500" length="25164270" playlength="60" cdnthumblength="7419" cdnthumbwidth="1920" cdnthumbheight="1080" fromusername="wxid_yt67eeoo4blm22" md5="95558f0e503651375b475636519d2285" newmd5="4ece19bcd92dc5b93b83f397461a1310" isplaceholder="0" rawmd5="d660ba186bb31126d94fa568144face8" rawlength="143850007" cdnrawvideourl="3052020100044b30490201000204d8cd585302032f540502040f6a42b7020465673b85042464666462306634342d653339342d343232302d613534392d3930633030646236306266610204059400040201000400" cdnrawvideoaeskey="5915b14ac8d121e0944d9e444aebb7ed" overwritenewmsgid="0" originsourcemd5="a1a567d8c170bca33d075b787a60dd3f" isad="0" />
</msg>
"""
    print(hard_link_db.get_video(content))
    print(hard_link_db.get_video(content, thumb=True))
