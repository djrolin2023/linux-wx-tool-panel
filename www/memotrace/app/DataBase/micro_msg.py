import os.path
import sqlite3
import threading
import traceback

lock = threading.RLock()
db_path = "./app/Database/Msg/MicroMsg.db"


def singleton(cls):
    _instance = {}
    def inner():
        if cls not in _instance:
            _instance[cls] = cls()
        return _instance[cls]
    return inner


def is_database_exist():
    return os.path.exists(db_path)


class MicroMsg:
    def __init__(self):
        self.DB = None
        self.cursor = None
        self.open_flag = False
        self.is_xwechat = False
        self.init_database()

    def _detect_xwechat(self):
        """检测是否为 xwechat 格式"""
        try:
            tables = [r[0] for r in self.cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()]
            return 'name2id' in tables and 'EncryptName2Id' not in tables
        except Exception:
            return False

    def init_database(self):
        global db_path
        if not self.open_flag:
            if os.path.exists(db_path):
                # 与 msg.py 同理：禁止释放可能属于其他线程的锁
                with lock:
                    self.DB = sqlite3.connect(db_path, check_same_thread=False)
                    self.cursor = self.DB.cursor()
                    self.open_flag = True
                    self.is_xwechat = self._detect_xwechat()

    def get_contact(self):
        if not self.open_flag:
            return []
        try:
            lock.acquire(True)
            if self.is_xwechat:
                sql = '''
                    SELECT username, alias, local_type, remark, nick_name,
                           '', '', small_head_url, big_head_url, '', 'None'
                    FROM contact
                    WHERE nick_name != ''
                    AND local_type = 1
                    AND username NOT LIKE '%@chatroom'
                    AND username NOT LIKE 'gh_%'
                    AND username NOT IN (
                        'qqmail','fmessage','qmessage','floatbottle','medianote','notifymessage',
                        'exmail_tool','mphelper','weixinguanhaozhushou','newsapp','tmessage'
                    )
                    ORDER BY 
                        CASE WHEN remark != '' THEN remark
                             ELSE nick_name
                        END ASC
                '''
            else:
                sql = '''SELECT UserName, Alias, Type, Remark, NickName, PYInitial, RemarkPYInitial,
                                ContactHeadImgUrl.smallHeadImgUrl, ContactHeadImgUrl.bigHeadImgUrl,
                                ExTraBuf, COALESCE(ContactLabel.LabelName, 'None') AS labelName
                         FROM Contact
                         INNER JOIN ContactHeadImgUrl ON Contact.UserName = ContactHeadImgUrl.usrName
                         LEFT JOIN ContactLabel ON Contact.LabelIDList = ContactLabel.LabelId
                         WHERE (Type!=4 AND VerifyFlag=0) AND NickName != ''
                         ORDER BY 
                             CASE WHEN RemarkPYInitial = '' THEN PYInitial
                                  ELSE RemarkPYInitial
                             END ASC
                '''
            self.cursor.execute(sql)
            result = self.cursor.fetchall()
        except Exception as e:
            if self.is_xwechat:
                try:
                    sql = '''
                        SELECT username, alias, local_type, remark, nick_name,
                               '', '', '', '', '', 'None'
                        FROM contact
                        WHERE nick_name != ''
                        AND local_type = 1
                        AND username NOT LIKE '%@chatroom'
                        AND username NOT LIKE 'gh_%'
                        AND username NOT IN (
                            'qqmail','fmessage','qmessage','floatbottle','medianote','notifymessage',
                            'exmail_tool','mphelper','weixinguanhaozhushou','newsapp','tmessage'
                        )
                    '''
                    self.cursor.execute(sql)
                    result = self.cursor.fetchall()
                except Exception:
                    result = []
            else:
                try:
                    sql = '''
                        SELECT UserName, Alias, Type, Remark, NickName, PYInitial, RemarkPYInitial,
                               ContactHeadImgUrl.smallHeadImgUrl, ContactHeadImgUrl.bigHeadImgUrl,
                               ExTraBuf, "None"
                        FROM Contact
                        INNER JOIN ContactHeadImgUrl ON Contact.UserName = ContactHeadImgUrl.usrName
                        WHERE (Type!=4 AND VerifyFlag=0) AND NickName != ''
                        ORDER BY 
                            CASE WHEN RemarkPYInitial = '' THEN PYInitial
                                 ELSE RemarkPYInitial
                            END ASC
                    '''
                    self.cursor.execute(sql)
                    result = self.cursor.fetchall()
                except Exception:
                    result = []
        finally:
            lock.release()
        from app.DataBase import msg_db
        return msg_db.get_contact(result)

    def get_contact_by_username(self, username):
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            if self.is_xwechat:
                sql = '''
                    SELECT username, alias, local_type, remark, nick_name,
                           '', '', small_head_url, big_head_url, '', ''
                    FROM contact
                    WHERE username = ?
                '''
            else:
                sql = '''
                    SELECT UserName, Alias, Type, Remark, NickName, PYInitial, RemarkPYInitial,
                           ContactHeadImgUrl.smallHeadImgUrl, ContactHeadImgUrl.bigHeadImgUrl,
                           ExTraBuf, ContactLabel.LabelName
                    FROM Contact
                    INNER JOIN ContactHeadImgUrl ON Contact.UserName = ContactHeadImgUrl.usrName
                    LEFT JOIN ContactLabel ON Contact.LabelIDList = ContactLabel.LabelId
                    WHERE UserName = ?
                '''
            self.cursor.execute(sql, [username])
            result = self.cursor.fetchone()
        except Exception:
            if self.is_xwechat:
                try:
                    sql = '''
                        SELECT username, alias, local_type, remark, nick_name,
                               '', '', '', '', '', ''
                        FROM contact
                        WHERE username = ?
                    '''
                    self.cursor.execute(sql, [username])
                    result = self.cursor.fetchone()
                except Exception:
                    result = None
            else:
                try:
                    sql = '''
                        SELECT UserName, Alias, Type, Remark, NickName, PYInitial, RemarkPYInitial,
                               ContactHeadImgUrl.smallHeadImgUrl, ContactHeadImgUrl.bigHeadImgUrl,
                               ExTraBuf, "None"
                        FROM Contact
                        INNER JOIN ContactHeadImgUrl ON Contact.UserName = ContactHeadImgUrl.usrName
                        WHERE UserName = ?
                    '''
                    self.cursor.execute(sql, [username])
                    result = self.cursor.fetchone()
                except Exception:
                    result = None
        finally:
            lock.release()
        return result

    def get_chatroom_info(self, chatroomname):
        if not self.open_flag:
            return None
        try:
            lock.acquire(True)
            if self.is_xwechat:
                sql = '''SELECT username, ext_buffer FROM chat_room WHERE username = ?'''
            else:
                sql = '''SELECT ChatRoomName, RoomData FROM ChatRoom WHERE ChatRoomName = ?'''
            self.cursor.execute(sql, [chatroomname])
            result = self.cursor.fetchone()
        except Exception:
            result = None
        finally:
            lock.release()
        return result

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
    db_path = "./app/database/Msg/MicroMsg.db"
    msg = MicroMsg()
    msg.init_database()
    contacts = msg.get_contact()
