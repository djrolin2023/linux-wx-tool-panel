import os.path
import random
import sqlite3
import threading
import hashlib
import traceback
from datetime import datetime, date
from typing import Tuple

from app.log import logger
from app.util.compress_content import parser_reply
from app.util.protocbuf.msg_pb2 import MessageBytesExtra

db_path = "./app/Database/Msg/MSG.db"
lock = threading.RLock()


def is_database_exist():
    return os.path.exists(db_path)


def convert_to_timestamp_(time_input) -> int:
    if isinstance(time_input, (int, float)):
        return int(time_input)
    elif isinstance(time_input, str):
        try:
            dt_object = datetime.strptime(time_input, '%Y-%m-%d %H:%M:%S')
            return int(dt_object.timestamp())
        except ValueError:
            print("Error: Unsupported date format")
            return -1
    elif isinstance(time_input, date):
        dt_object = datetime.combine(time_input, datetime.min.time())
        return int(dt_object.timestamp())
    else:
        print("Error: Unsupported input type")
        return -1


def convert_to_timestamp(time_range) -> Tuple[int, int]:
    if not time_range:
        return 0, 0
    else:
        return convert_to_timestamp_(time_range[0]), convert_to_timestamp_(time_range[1])


def parser_chatroom_message(messages):
    from app.DataBase import micro_msg_db, misc_db
    from app.util.protocbuf.msg_pb2 import MessageBytesExtra
    from app.person import Contact, Me, ContactDefault
    updated_messages = []
    for row in messages:
        message = list(row)
        wxid = ''
        if message[4] == 1:
            message.append(Me())
            updated_messages.append(tuple(message))
            continue
        if message[10] is None:
            message.append(ContactDefault(wxid))
            updated_messages.append(tuple(message))
            continue
        try:
            msgbytes = MessageBytesExtra()
            msgbytes.ParseFromString(message[10])
        except Exception:
            message.append(ContactDefault(wxid))
            updated_messages.append(tuple(message))
            continue
        for tmp in msgbytes.message2:
            if tmp.field1 != 1:
                continue
            wxid = tmp.field2
        if wxid == "":
            message.append(ContactDefault(wxid))
            updated_messages.append(tuple(message))
            continue
        if ':' in wxid:
            wxid = wxid.split(':')[0]
        contact_info_list = micro_msg_db.get_contact_by_username(wxid)
        if contact_info_list is None:
            message.append(ContactDefault(wxid))
            updated_messages.append(tuple(message))
            continue
        contact_info = {
            'UserName': contact_info_list[0],
            'Alias': contact_info_list[1],
            'Type': contact_info_list[2],
            'Remark': contact_info_list[3],
            'NickName': contact_info_list[4],
            'smallHeadImgUrl': contact_info_list[7]
        }
        contact = Contact(contact_info)
        contact.smallHeadImgBLOG = misc_db.get_avatar_buffer(contact.wxid)
        contact.set_avatar(contact.smallHeadImgBLOG)
        message.append(contact)
        updated_messages.append(tuple(message))
    return updated_messages


def singleton(cls):
    _instance = {}
    def inner():
        if cls not in _instance:
            _instance[cls] = cls()
        return _instance[cls]
    return inner


class MsgType:
    TEXT = 1
    IMAGE = 3
    EMOJI = 47


def _strip_wxid_prefix(content, wxid):
    """去除群聊 StrContent 中的 'sender_wxid:\\n' 前缀"""
    if not content or not wxid:
        return content
    prefix = wxid + ':\n'
    if content.startswith(prefix):
        return content[len(prefix):]
    # 兼容没有换行符的情况
    prefix2 = wxid + ':'
    if content.startswith(prefix2):
        return content[len(prefix2):]
    return content


def decompress_msg_rows(rows, username):
    """解压单会话查询结果里的 zstd 长文本；只在查看聊天记录时调用，避免全局开销。"""
    if not rows:
        return rows
    from app.util.compress_content import zstd_decompress
    is_room = '@chatroom' in (username or '')
    out = []
    for row in rows:
        row = list(row)
        content = row[7]
        if isinstance(content, bytes):
            plain = zstd_decompress(content)
            if plain is not content:
                content = plain.decode('utf-8', 'replace')
                if is_room and content.startswith('wxid_'):
                    i = content.find('\n')
                    if i != -1:
                        content = content[i + 1:]
                row[7] = content
        out.append(tuple(row))
    return out


class Msg:
    def __init__(self):
        self.DB = None
        self.cursor = None
        self.open_flag = False
        self.is_xwechat = False
        self.xwechat_table_map = {}       # {contact_username: table_name}
        self.xwechat_reverse_map = {}     # {table_name: contact_username}
        self.xwechat_user_rid = 5         # 当前用户的 real_sender_id（默认5）
        self.xwechat_table_name = 'MSG'   # 实际使用的表名（windows=MSG, xwechat=MSG）
        self.init_database()

    def _detect_xwechat(self, path=None):
        """检测是否为 xwechat (Linux) 数据库格式"""
        effective_path = path or db_path
        if not os.path.exists(effective_path):
            return False
        try:
            conn = sqlite3.connect(effective_path, check_same_thread=False)
            cursor = conn.cursor()
            # xwechat 特征: 有 Name2Id 表，没有 MSG 表（只有 Msg_ 分表）
            # 注意: 必须 type='table' 排除之前可能创建的 MSG VIEW
            tables = [r[0] for r in cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()]
            tables_lower = [t.lower() for t in tables]
            has_name2id = 'name2id' in tables_lower
            has_msg_table = any(t.lower() == 'msg' for t in tables)
            has_msg_hash = any(t.lower().startswith('msg_') for t in tables)
            conn.close()
            return has_name2id and has_msg_hash and not has_msg_table
        except Exception:
            return False

    def _build_xwechat_view(self):
        """为 xwechat 构建一个与 Windows MSG 兼容的 SQL VIEW"""
        try:
            msg_tables = [r[0] for r in self.cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%'"
            ).fetchall()]
            name_rows = self.cursor.execute("SELECT * FROM Name2Id").fetchall()
        except Exception:
            return False

        # 构建 username → table_name 映射 (通过 MD5)
        name_to_table = {}
        table_to_name = {}
        for username, table_idx in name_rows:
            hash_val = hashlib.md5(username.encode()).hexdigest()
            table_name = 'Msg_' + hash_val
            if table_name in msg_tables:
                name_to_table[username] = table_name
                table_to_name[table_name] = username

        if not table_to_name:
            return False

        self.xwechat_table_map = name_to_table
        self.xwechat_reverse_map = table_to_name

        # 尝试确定当前用户的 real_sender_id
        # 策略：在所有单聊表中统计每个 rid 出现的表数，出现最多的即是当前用户
        rid_table_count = {}
        for tbl, username in table_to_name.items():
            if '@chatroom' in username:
                continue
            try:
                rids = self.cursor.execute(
                    "SELECT DISTINCT real_sender_id FROM '{}'".format(tbl)
                ).fetchall()
                for (rid,) in rids:
                    rid_table_count[rid] = rid_table_count.get(rid, 0) + 1
            except Exception:
                pass

        if rid_table_count:
            # 选择出现在最多单聊表中的 real_sender_id 作为当前用户
            self.xwechat_user_rid = max(rid_table_count, key=rid_table_count.get)
            logger.info("[xwechat] detected user real_sender_id={}".format(self.xwechat_user_rid))
        else:
            self.xwechat_user_rid = 5  # fallback

        # 为没有出现在反向映射中的 Msg_ 表也尝试匹配（可能有数据库残留表）
        for tbl in msg_tables:
            if tbl not in table_to_name:
                # 尝试反向匹配：计算 Name2Id 中所有用户名的 MD5
                for username in [r[0] for r in name_rows]:
                    if hashlib.md5(username.encode()).hexdigest() == tbl[4:]:
                        table_to_name[tbl] = username
                        name_to_table[username] = tbl
                        break

        self.xwechat_table_map = name_to_table
        self.xwechat_reverse_map = table_to_name

        # 构建 UNION ALL VIEW
        union_parts = []
        my_rid = self.xwechat_user_rid

        for tbl, username in table_to_name.items():
            is_chatroom = '@chatroom' in username
            is_sender_expr = 'CASE WHEN real_sender_id = {} THEN 1 ELSE 0 END'.format(my_rid)

            part = (
                "SELECT "
                "local_id AS localId, "
                "'{username}' AS TalkerId, "
                "local_type AS Type, "
                "0 AS SubType, "
                "{is_sender_expr} AS IsSender, "
                "create_time AS CreateTime, "
                "status AS Status, "
                "CASE WHEN '{username}' LIKE '%@chatroom' AND message_content LIKE 'wxid_%' "
                "THEN substr(message_content, instr(message_content, char(10)) + 1) "
                "ELSE COALESCE(message_content, '') END AS StrContent, "
                "server_id AS MsgSvrID, "
                "server_seq AS MsgSeq, "
                "packed_info_data AS BytesExtra, "
                "compress_content AS CompressContent, "
                "'' AS DisplayContent, "
                "'{username}' AS StrTalker, "
                "0 AS Reserved1 "
                "FROM '{tbl}'"
            ).format(username=username.replace("'", "''"),
                     tbl=tbl.replace("'", "''"),
                     is_sender_expr=is_sender_expr)
            union_parts.append(part)

        if not union_parts:
            return False

        view_sql = "CREATE VIEW IF NOT EXISTS MSG AS " + " UNION ALL ".join(union_parts)

        try:
            # 删除已存在的 VIEW 并重建
            self.cursor.execute("DROP VIEW IF EXISTS MSG")
            self.cursor.execute(view_sql)
            self.DB.commit()
            logger.info("[xwechat] 已创建 MSG VIEW，包含 {} 个分表，{} 个联系人".format(
                len(union_parts), len(table_to_name)))
            return True
        except Exception as e:
            logger.error("[xwechat] 创建 VIEW 失败: {}".format(e))
            return False

    def init_database(self, path=None):
        global db_path
        if not self.open_flag:
            if path:
                db_path = path
            if os.path.exists(db_path):
                # 连接创建与视图构建必须在模块锁内完成。旧代码用
                # `if lock.locked(): lock.release()` 强行解锁，可能释放别的线程
                # 持有的锁，导致两个线程同时操作同一 SQLite 连接并触发原生层 SEGV。
                with lock:
                    self.DB = sqlite3.connect(db_path, check_same_thread=False)
                    self.cursor = self.DB.cursor()
                    self.open_flag = True

                    # 检测 xwechat 格式并构建兼容视图
                    if self._detect_xwechat(path or db_path):
                        self.is_xwechat = True
                        self.xwechat_table_name = 'MSG'  # VIEW 名称就是 MSG
                        success = self._build_xwechat_view()
                        if success:
                            logger.info("[xwechat] 适配成功，VIEW MSG 已就绪")
                        else:
                            logger.warning("[xwechat] VIEW 构建失败，部分功能不可用")

    def add_sender(self, messages):
        new_messages = []
        for message in messages:
            is_sender = message[4]
            wxid = ''
            if is_sender:
                pass
            else:
                try:
                    msgbytes = MessageBytesExtra()
                    msgbytes.ParseFromString(message[10])
                    for tmp in msgbytes.message2:
                        if tmp.field1 != 1:
                            continue
                        wxid = tmp.field2
                except Exception:
                    wxid = ''
            new_message = (*message, wxid)
            new_messages.append(new_message)
        return new_messages

    def get_messages(
            self,
            username_,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ):
        if not self.open_flag:
            return None
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = '''
            select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                   MsgSvrID,BytesExtra,CompressContent,DisplayContent
            from MSG
            where StrTalker=?
            {}
            order by CreateTime
        '''.format(
            'AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_])
            result = self.cursor.fetchall()
        finally:
            lock.release()
        result = decompress_msg_rows(result, username_)
        return parser_chatroom_message(result) if username_.__contains__('@chatroom') else result

    def get_messages_since(self, username_, since_local_id=0, limit=200):
        """增量拉取某会话 localId 大于 since_local_id 的消息，供实时/防撤回接口使用。"""
        if not self.open_flag:
            return None
        try:
            limit = max(1, min(int(limit), 1000))
            since_local_id = int(since_local_id or 0)
        except Exception:
            limit, since_local_id = 200, 0
        sql = '''
            select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                   MsgSvrID,BytesExtra,CompressContent,DisplayContent
            from MSG
            where StrTalker=? and localId>?
            order by localId
            limit ?
        '''
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_, since_local_id, limit])
            result = self.cursor.fetchall()
        finally:
            lock.release()
        result = decompress_msg_rows(result, username_)
        return parser_chatroom_message(result) if username_.__contains__('@chatroom') else result

    def get_messages_all(self, time_range=None):
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = '''
            select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                   MsgSvrID,BytesExtra,StrTalker,Reserved1,CompressContent
            from MSG
            {}
            order by CreateTime
        '''.format(
            'WHERE CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql)
            result = self.cursor.fetchall()
        finally:
            lock.release()
        result.sort(key=lambda x: x[5])
        return result

    def get_messages_length(self):
        sql = '''
            select count(*)
            from MSG
        '''
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql)
            result = self.cursor.fetchone()
        except Exception as e:
            result = None
        finally:
            lock.release()
        return result[0] if result else 0

    def get_message_by_num(self, username_, local_id):
        sql = '''
            select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                   MsgSvrID,BytesExtra,CompressContent,DisplayContent
            from MSG
            where StrTalker = ? and localId < ? and (Type=1 or Type=3)
            order by CreateTime desc 
            limit 20
        '''
        result = None
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_, local_id])
            result = self.cursor.fetchall()
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        result = decompress_msg_rows(result, username_)
        return parser_chatroom_message(result) if username_.__contains__('@chatroom') else result

    def get_context_messages(self, username_, local_id, before=10, after=10):
        """取指定消息前后各 N 条，用于搜索结果查看上下文。"""
        if not self.open_flag:
            return []
        try:
            before = max(0, min(int(before), 50))
            after = max(0, min(int(after), 50))
        except Exception:
            before, after = 10, 10
        before_sql = '''
            select localId,Type,IsSender,CreateTime,StrContent,MsgSvrID,BytesExtra,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime
            from MSG
            where StrTalker=? and localId<=? and Type in (1,3)
            order by localId desc limit ?
        '''
        after_sql = '''
            select localId,Type,IsSender,CreateTime,StrContent,MsgSvrID,BytesExtra,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime
            from MSG
            where StrTalker=? and localId>? and Type in (1,3)
            order by localId asc limit ?
        '''
        try:
            lock.acquire(True)
            try:
                self.cursor.execute(before_sql, [username_, local_id, before + 1])
                prev_rows = self.cursor.fetchall()
                self.cursor.execute(after_sql, [username_, local_id, after])
                next_rows = self.cursor.fetchall()
            finally:
                lock.release()
        except Exception:
            return []
        rows = list(reversed(prev_rows)) + list(next_rows)
        rows = decompress_msg_rows(rows, username_)
        out = []
        for r in rows:
            content = r[4]
            if isinstance(content, bytes):
                content = content.decode('utf-8', 'replace')
            out.append({
                'local_id': r[0],
                'type': r[1],
                'is_send': r[2],
                'time': r[7] or '',
                'text': content[:500],
            })
        return out

    def get_messages_by_type(
            self,
            username_,
            type_,
            year_='all',
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ):
        if not self.open_flag:
            return None
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        if year_ == 'all':
            sql = '''
                select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                       strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                       MsgSvrID,BytesExtra,CompressContent,DisplayContent
                from MSG
                where StrTalker=? and Type=?
                {}
                order by CreateTime
            '''.format(
                'AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
            )
            try:
                lock.acquire(True)
                self.cursor.execute(sql, [username_, type_])
                result = self.cursor.fetchall()
            finally:
                lock.release()
        else:
            sql = '''
                select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                       strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                       MsgSvrID,BytesExtra,CompressContent,DisplayContent
                from MSG
                where StrTalker=? and Type=? and strftime('%Y', CreateTime, 'unixepoch', 'localtime') = ?
                order by CreateTime
            '''
            try:
                lock.acquire(True)
                self.cursor.execute(sql, [username_, type_, year_])
                result = self.cursor.fetchall()
            finally:
                lock.release()
        return decompress_msg_rows(result, username_)


    def get_messages_by_keyword(self, username_, keyword, num=5, max_len=500, time_range=None, year_='all'):
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = '''
            select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                   MsgSvrID,BytesExtra
            from MSG
            where StrTalker=? and Type=1 and LENGTH(StrContent)<? and StrContent like ?
            {}
            order by CreateTime desc
        '''.format(
            'AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        temp = []
        try:
            lock.acquire(True)
            params = [username_, max_len, '%{}%'.format(keyword)]
            if year_ != "all":
                params.append(year_)
            self.cursor.execute(sql, params)
            messages = self.cursor.fetchall()
        finally:
            lock.release()
        if len(messages) > 5:
            messages = random.sample(messages, num)
        try:
            lock.acquire(True)
            for msg in messages:
                local_id = msg[0]
                is_send = msg[4]
                sql2 = '''
                    select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                           strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,MsgSvrID
                    from MSG
                    where localId > ? and StrTalker=? and Type=1 and IsSender=?
                    limit 1
                '''
                self.cursor.execute(sql2, [local_id, username_, 1 - is_send])
                temp.append((msg, self.cursor.fetchone()))
        finally:
            lock.release()
        # 群聊成员名解析缓存（跨对话复用，避免重复查库）
        _chatroom_cache = {}
        res = []
        for dialog in temp:
            msg1 = dialog[0]
            msg2 = dialog[1]
            m1_content = msg1[7]
            if isinstance(m1_content, bytes):
                try:
                    m1_content = m1_content.decode('utf-8', 'ignore')
                except Exception:
                    m1_content = ''
            m2_content = msg2[7] if msg2 else ''
            if isinstance(m2_content, bytes):
                try:
                    m2_content = m2_content.decode('utf-8', 'ignore')
                except Exception:
                    m2_content = ''
            # 群聊消息：解析具体发送成员昵称（is_send=0 时），作为第五个元素返回
            m1_sender = _resolve_chatroom_sender(self, msg1, username_, _chatroom_cache)
            m2_sender = _resolve_chatroom_sender(self, msg2, username_, _chatroom_cache) if msg2 else ''
            try:
                res.append((
                    (msg1[4], msg1[5], m1_content.split(keyword), msg1[8], m1_sender),
                    (msg2[4] if msg2 else '', msg2[5] if msg2 else '', m2_content, msg2[8] if msg2 else '', m2_sender)
                ))
            except (TypeError, AttributeError):
                res.append((
                    ('', '', ['', ''], '', ''),
                    ('', '', '', '', '')
                ))
        return res

    def _resolve_sender_display_name(self, bytes_extra, chatroom_wxid, str_content, cache):
        """解析群聊消息发送者的显示名称（带缓存）
        优先级: ChatRoomData 群内显示名 > Contact 表备注 > Contact 表昵称 > 无
        返回 (sender_name, sender_wxid) 元组，sender_name 为 None 表示未解析
        """
        sender_wxid = ''
        if bytes_extra:
            try:
                from app.util.protocbuf.msg_pb2 import MessageBytesExtra
                msgbytes = MessageBytesExtra()
                msgbytes.ParseFromString(bytes_extra)
                for tmp in msgbytes.message2:
                    if tmp.field1 == 1:
                        sender_wxid = tmp.field2
                        if ':' in sender_wxid:
                            sender_wxid = sender_wxid.split(':')[0]
                        break
            except Exception:
                pass
        # 回退方案：从 StrContent 前缀提取发送者 wxid
        # WeChat 群聊消息格式: sender_wxid:\nmessage_content
        if not sender_wxid and str_content and ':\n' in str_content:
            sender_wxid = str_content.split(':\n')[0]
        if not sender_wxid:
            return None, None
        sender_display = None
        try:
            from app.DataBase import micro_msg_db
            # 第一级：尝试从 ChatRoomData 获取群内显示名
            if chatroom_wxid not in cache:
                try:
                    chatroom_info = micro_msg_db.get_chatroom_info(chatroom_wxid)
                    if chatroom_info:
                        from app.util.protocbuf.roomdata_pb2 import ChatRoomData
                        crd = ChatRoomData()
                        crd.ParseFromString(chatroom_info[1])
                        cache[chatroom_wxid] = {}
                        for mem in crd.members:
                            if mem.displayName and len(mem.displayName) > 0:
                                cache[chatroom_wxid][mem.wxID] = mem.displayName
                except Exception:
                    cache[chatroom_wxid] = {}
            member_map = cache.get(chatroom_wxid, {})
            if sender_wxid in member_map:
                sender_display = member_map[sender_wxid]
                # 群内显示名也写入全局名称缓存
                try:
                    from app.DataBase.name_cache import set_name as cache_set
                    cache_set(sender_wxid, sender_display, save=False)
                except Exception:
                    pass
            # 第二级：Contact 表备注/昵称
            if not sender_display:
                try:
                    cinfo = micro_msg_db.get_contact_by_username(sender_wxid)
                    if cinfo and len(cinfo) > 4:
                        sender_display = cinfo[3] if cinfo[3] else cinfo[4]
                        # Contact 查询到的名称也写入缓存
                        if sender_display and sender_display != sender_wxid:
                            from app.DataBase.name_cache import set_name as cache_set
                            cache_set(sender_wxid, sender_display, save=False)
                except Exception:
                    pass
        except Exception:
            pass
        return sender_display, sender_wxid

    def search_all_contacts_by_keyword(self, keyword, num=30, max_len=50, time_range=None):
        """全局搜索所有联系人的消息（不限制 StrTalker）"""
        if not self.open_flag:
            return None
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = '''
            select localId,TalkerId,Type,SubType,IsSender,CreateTime,Status,StrContent,
                   strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
                   MsgSvrID,BytesExtra,StrTalker
            from MSG
            where Type=1 and StrContent like ?
            {}
            order by CreateTime desc
            limit 500
        '''.format(
            'AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        try:
            lock.acquire(True)
            self.cursor.execute(sql, ['%{}%'.format(keyword)])
            messages = self.cursor.fetchall()
        finally:
            lock.release()
        if not messages:
            return []
        if len(messages) > num:
            messages = random.sample(messages, num)
        res = []
        # 缓存群成员列表，避免重复解析 ChatRoomData
        _chatroom_member_cache = {}
        for msg in messages:
            try:
                is_send = msg[4]
                timestamp = msg[5]
                str_content = msg[7]
                if isinstance(str_content, bytes):
                    str_content = str_content.decode('utf-8', errors='replace')
                str_time = msg[8]
                talker = msg[12] if len(msg) > 12 else msg[1]
                contact_name = talker
                try:
                    from app.DataBase import micro_msg_db
                    info = micro_msg_db.get_contact_by_username(talker)
                    if info and len(info) > 4:
                        contact_name = info[3] if info[3] else info[4] if len(info) > 4 else talker
                except Exception:
                    pass
                # contact.db 未查到 → 走名称缓存
                if contact_name == talker:
                    try:
                        from app.DataBase.name_cache import resolve as cache_resolve
                        cached = cache_resolve(talker)
                        if cached:
                            contact_name = cached
                    except Exception:
                        pass
                # 群聊消息：尝试解析发送者显示名称
                clean_content = str_content
                sender_label = ''
                if talker and '@chatroom' in talker and is_send != 1:
                    sender_name, sender_wxid = self._resolve_sender_display_name(
                        msg[10] if len(msg) > 10 else None,
                        talker, str_content,
                        _chatroom_member_cache
                    )
                    if sender_name:
                        # 解析成功：去除 StrContent 中的 wxid:\n 前缀
                        clean_content = _strip_wxid_prefix(str_content, sender_wxid)
                        sender_label = sender_name + ': '
                    elif sender_wxid:
                        # 解析到 wxid 但无显示名：也去除前缀，只显示内容
                        clean_content = _strip_wxid_prefix(str_content, sender_wxid)
                if sender_label:
                    display_text = sender_label + clean_content[:200]
                else:
                    display_text = clean_content[:200]
                res.append({
                    'wxid': talker,
                    'contact': contact_name,
                    'is_send': is_send,
                    'time': str_time,
                    'text': display_text,
                })
            except Exception:
                pass
        # 保存名称缓存到磁盘（搜索过程中可能写入多条新名称）
        try:
            from app.DataBase.name_cache import save as cache_save
            cache_save()
        except Exception:
            pass
        return res

    def get_contact(self, contacts):
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            sql = '''select StrTalker, MAX(CreateTime) from MSG group by StrTalker'''
            self.cursor.execute(sql)
            res = self.cursor.fetchall()
        finally:
            lock.release()
        res = {StrTalker: CreateTime for StrTalker, CreateTime in res}
        contacts = [list(cur_contact) for cur_contact in contacts]
        for i, cur_contact in enumerate(contacts):
            if cur_contact[0] in res:
                contacts[i].append(res[cur_contact[0]])
            else:
                contacts[i].append(0)
        contacts.sort(key=lambda cur_contact: cur_contact[-1], reverse=True)
        return contacts

    def get_messages_calendar(self, username_):
        sql = '''
            SELECT strftime('%Y-%m-%d',CreateTime,'unixepoch','localtime') as days
            from (
                SELECT MsgSvrID, CreateTime
                FROM MSG
                WHERE StrTalker = ?
                ORDER BY CreateTime
            )
            group by days
        '''
        if not self.open_flag:
            print('')
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_])
            result = self.cursor.fetchall()
        finally:
            lock.release()
        return [date[0] for date in result]

    def get_messages_by_days(
            self,
            username_,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ):
        if not self.open_flag:
            return None
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = '''
            SELECT strftime('%Y-%m-%d',CreateTime,'unixepoch','localtime') as days,count(MsgSvrID)
            from (
                SELECT MsgSvrID, CreateTime
                FROM MSG
                WHERE StrTalker = ?
                {}
            )
            group by days
        '''.format(
            'AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_])
            result = self.cursor.fetchall()
        finally:
            lock.release()
        return result

    def get_messages_by_month(
            self,
            username_,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ):
        if not self.open_flag:
            return None
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = '''
            SELECT strftime('%Y-%m',CreateTime,'unixepoch','localtime') as days,count(MsgSvrID)
            from (
                SELECT MsgSvrID, CreateTime
                FROM MSG
                WHERE StrTalker = ?
                {}
            )
            group by days
        '''.format(
            'AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_])
            result = self.cursor.fetchall()
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        return result

    def get_messages_by_hour(self, username_, time_range=None, year_='all'):
        result = []
        if not self.open_flag:
            return result
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = '''
            SELECT strftime('%H:00',CreateTime,'unixepoch','localtime') as hours,count(MsgSvrID)
            from (
                SELECT MsgSvrID, CreateTime
                FROM MSG
                where StrTalker = ?
                {}
            )
            group by hours
        '''.format(
            'AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_])
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
            result = self.cursor.fetchall()
        return result

    def get_first_time_of_message(self, username_=''):
        if not self.open_flag:
            return None
        sql = '''
            select StrContent,strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime
            from MSG
            {}
            order by CreateTime
            limit 1
        '''.format("where StrTalker=?" if username_ else "")
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_] if username_ else [])
            result = self.cursor.fetchone()
        finally:
            lock.release()
        return result

    def get_latest_time_of_message(self, username_='', time_range=None, year_='all'):
        if not self.open_flag:
            return None
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        cond = "StrTalker = ? AND " if username_ else ""
        sql = '''
            SELECT isSender,StrContent,strftime('%Y-%m-%d %H:%M:%S',CreateTime,'unixepoch','localtime') as StrTime,
            strftime('%H:%M:%S', CreateTime,'unixepoch','localtime') as hour
            FROM MSG
            WHERE Type=1 AND {cond}
            hour BETWEEN '00:00:00' AND '05:00:00'
            {time_filter}
            ORDER BY hour DESC
            LIMIT 20;
        '''.format(
            cond=cond,
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        try:
            lock.acquire(True)
            params = [username_] if username_ else []
            if year_ != "all":
                params.append(year_)
            self.cursor.execute(sql, params)
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
            result = self.cursor.fetchall()
        if not result:
            return []
        res = []
        is_sender = result[0][0]
        res.append(result[0])
        for msg in result[1:]:
            if msg[0] != is_sender:
                res.append(msg)
                break
        return res

    def get_send_messages_type_number(
            self,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ) -> list:
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = """
            SELECT type, subtype, Count(MsgSvrID)
            from MSG
            where isSender = 1
            {time_filter}
            group by type, subtype
            order by Count(MsgSvrID) desc
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        result = None
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql)
            result = self.cursor.fetchall()
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        return result

    def get_messages_number(
            self,
            username_,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ) -> int:
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = """
            SELECT Count(MsgSvrID)
            from MSG
            where StrTalker = ?
            {time_filter}
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        result = 0
        if not self.open_flag:
            return 0
        try:
            lock.acquire(True)
            self.cursor.execute(sql, [username_])
            result = self.cursor.fetchone()
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        return result[0] if result else 0

    def get_chatted_top_contacts(
            self,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
            contain_chatroom=False,
            top_n=10
    ) -> list:
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = """
            SELECT strtalker, Count(MsgSvrID)
            from MSG
            where strtalker != "filehelper" and strtalker != "notifymessage" and strtalker not like "gh_%"
            {chatroom_filter}
            {time_filter}
            group by strtalker
            order by Count(MsgSvrID) desc
            limit {top_n}
        """.format(
            chatroom_filter="and strtalker not like '%@chatroom'" if not contain_chatroom else "",
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else '',
            top_n=top_n
        )
        result = None
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql)
            result = self.cursor.fetchall()
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        return result

    def get_send_messages_length(
            self,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ) -> int:
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql_type_1 = """
            SELECT sum(length(strContent))
            from MSG
            where isSender = 1 and type = 1
            {time_filter}
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        sql_type_49 = """
            SELECT CompressContent
            from MSG
            where isSender = 1 and type = 49 and subtype = 57
            {time_filter}
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        sum_type_1 = None
        result_type_49 = None
        sum_type_49 = 0
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql_type_1)
            sum_type_1 = self.cursor.fetchall()[0][0]
            self.cursor.execute(sql_type_49)
            result_type_49 = self.cursor.fetchall()
            for message in result_type_49:
                message = message[0]
                content = parser_reply(message)
                if content["is_error"]:
                    continue
                sum_type_49 += len(content["title"])
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        return (sum_type_1 or 0) + sum_type_49

    def get_send_messages_number_sum(
            self,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ) -> int:
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = """
            SELECT count(1)
            from MSG
            where isSender = 1
            {time_filter}
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        result = None
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql)
            result = self.cursor.fetchall()[0][0]
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        return result

    def get_send_messages_number_by_hour(
            self,
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ) -> list:
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql = """
            SELECT strftime('%H', CreateTime, 'unixepoch', 'localtime') as hour,count(MsgSvrID)
            from (
                SELECT MsgSvrID, CreateTime
                FROM MSG
                where isSender = 1
                    {time_filter}
            )
            group by hour
            order by count(MsgSvrID) desc
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        result = None
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql)
            result = self.cursor.fetchall()
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        return result

    def get_message_length(
            self,
            username_='',
            time_range: Tuple[int | float | str | date, int | float | str | date] = None,
    ) -> int:
        if time_range:
            start_time, end_time = convert_to_timestamp(time_range)
        sql_type_1 = """
            SELECT sum(length(strContent))
            from MSG
            where StrTalker = ? and type = 1
            {time_filter}
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        sql_type_49 = """
            SELECT CompressContent
            from MSG
            where StrTalker = ? and type = 49 and subtype = 57
            {time_filter}
        """.format(
            time_filter='AND CreateTime>' + str(start_time) + ' AND CreateTime<' + str(end_time) if time_range else ''
        )
        sum_type_1 = 0
        result_type_1 = 0
        result_type_49 = 0
        sum_type_49 = 0
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            self.cursor.execute(sql_type_1, [username_])
            result_type_1 = self.cursor.fetchall()[0][0]
            self.cursor.execute(sql_type_49, [username_])
            result_type_49 = self.cursor.fetchall()
        except sqlite3.DatabaseError:
            logger.error('{}\n'.format(traceback.format_exc()))
        finally:
            lock.release()
        for message in result_type_49:
            message = message[0]
            content = parser_reply(message)
            if content["is_error"]:
                continue
            sum_type_49 += len(content["title"])
        sum_type_1 = result_type_1 if result_type_1 else 0
        return sum_type_1 + sum_type_49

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
    db_path = "./Msg/MSG.db"
    msg = Msg()
    msg.init_database()
    wxid = 'wxid_0o18ef858vnu22'
    wxid = '24521163022@chatroom'
    wxid = 'wxid_vtz9jk9ulzjt22'
    print()
    time_range = ('2023-01-01 00:00:00', '2024-01-01 00:00:00')
    print(msg.get_messages_calendar(wxid))
    print(msg.get_first_time_of_message())
    print(msg.get_latest_time_of_message())
    top_n = msg.get_chatted_top_contacts(time_range=time_range, top_n=9999999)
    print(top_n)
    print(len(top_n))


def _resolve_chatroom_sender(msg_db, msg, chatroom_wxid, cache):
    """群聊消息解析具体发送成员昵称。非群聊 / 我发的消息返回空串。"""
    if not msg or '@chatroom' not in chatroom_wxid or not chatroom_wxid:
        return ''
    if msg[4] == 1:  # 自己发的，无需标注成员
        return ''
    bytes_extra = msg[10] if len(msg) > 10 else None
    try:
        sender_name, _ = msg_db._resolve_sender_display_name(
            bytes_extra, chatroom_wxid, msg[7] if isinstance(msg[7], str) else '', cache
        )
        return sender_name or ''
    except Exception:
        return ''
