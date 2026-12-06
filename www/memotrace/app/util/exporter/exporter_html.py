import os
import re
import shutil
import sqlite3
import sys
import traceback
from functools import lru_cache
from re import findall

from PyQt5.QtCore import pyqtSignal, QThread

from app.DataBase import msg_db, hard_link_db, media_msg_db
from app.util.exporter.exporter import ExporterBase, escape_js_and_html, safe_str
from app.config import OUTPUT_DIR
from app.log import logger
from app.person import Me
from app.util import path
from app.util.compress_content import parser_reply, share_card, music_share, file, transfer_decompress, call_decompress
from app.util.emoji import get_emoji_url, get_emoji
from app.util.image import get_image
from app.util.music import get_music_path

icon_files = {
    './icon/word.png': ['doc', 'docx'],
    './icon/excel.png': ['xls', 'xlsx'],
    './icon/csv.png': ['csv'],
    './icon/txt.png': ['txt'],
    './icon/zip.png': ['zip', '7z', 'rar'],
    './icon/ppt.png': ['ppt', 'pptx'],
    './icon/pdf.png': ['pdf'],
}


class HtmlExporter(ExporterBase):
    def _save_and_get_avatar(self, is_send, message):
        """保存头像到本地并返回相对路径；优先从 4.x head_image.db 读取真实头像，缺失时生成占位图。"""
        avatar_dir = os.path.join(self.origin_path, 'avatar')
        os.makedirs(avatar_dir, exist_ok=True)

        if self.contact.is_chatroom:
            person = message[13] if len(message) > 13 else None
            if person is None:
                return ''
        else:
            person = Me() if is_send else self.contact

        wxid = getattr(person, 'wxid', '') or 'default'
        avatar_file = os.path.join(avatar_dir, f'{wxid}.png')

        got_real = False

        # 1) 尝试联系人对象自带的小头像字节（部分 3.x/4.x 初始化路径会填充）
        blob_attr = getattr(person, 'smallHeadImgBLOG', None)
        if blob_attr:
            try:
                buf = bytes(blob_attr)
                if len(buf) > 0:
                    with open(avatar_file, 'wb') as f:
                        f.write(buf)
                    got_real = True
                    try:
                        person.set_avatar(buf)
                    except Exception:
                        pass
            except Exception:
                pass

        # 2) 尝试从 4.x head_image.db 读取真实头像
        if not got_real:
            buf = self._get_avatar_bytes_from_db(wxid)
            if buf:
                try:
                    with open(avatar_file, 'wb') as f:
                        f.write(buf)
                    got_real = True
                    try:
                        person.set_avatar(buf)
                    except Exception:
                        pass
                except Exception:
                    pass

        # 3) 仍无真实头像时，尝试 person.avatar（PyQt QPixmap）保存；仅当看起来不是默认空图时才接受
        if not got_real:
            avatar_obj = getattr(person, 'avatar', None)
            if avatar_obj is not None and not getattr(avatar_obj, 'isNull', lambda: False)():
                try:
                    person.save_avatar(avatar_file)
                    if os.path.exists(avatar_file) and os.path.getsize(avatar_file) > 100:
                        got_real = True
                except Exception:
                    pass

        # 4) 兜底占位图
        if not got_real:
            self._make_placeholder_avatar(avatar_file, wxid)

        return f'./avatar/{wxid}.png'

    @staticmethod
    @lru_cache(maxsize=256)
    def _get_avatar_bytes_from_db(wxid):
        """从 4.x 解密后的 head_image.db 读取头像二进制；兼容 wxid 目录后缀差异。"""
        if not wxid or wxid == 'default':
            return None
        wx_dir = getattr(Me(), 'wx_dir', '') or ''
        if not wx_dir:
            try:
                from app.web_ui import gv
                wx_dir = gv.SOURCE_DB_PATHS.get('wx_dir', '') or gv.WX_INFO.get('db_dir', '')
            except Exception:
                pass
        if not wx_dir:
            return None
        db_path = os.path.join(wx_dir, 'db_storage', 'decrypted', 'head_image', 'head_image.db')
        if not os.path.exists(db_path):
            return None
        # head_image.db 的 username 可能不带目录后缀（如 wxid_xxx_a0ca -> wxid_xxx）
        candidates = [wxid]
        if '_' in wxid:
            base = wxid.rsplit('_', 1)[0]
            if base and base not in candidates:
                candidates.append(base)
        try:
            con = sqlite3.connect(db_path)
            for cand in candidates:
                cur = con.execute('SELECT image_buffer FROM head_image WHERE username = ?', (cand,))
                row = cur.fetchone()
                if row and row[0]:
                    con.close()
                    return bytes(row[0])
            con.close()
        except Exception:
            pass
        return None

    @staticmethod
    def _make_placeholder_avatar(path, label):
        """生成纯色圆形占位头像（不依赖字体，避免中文/emoji 裂图）。"""
        try:
            import hashlib
            from colorsys import hls_to_rgb
            from PIL import Image, ImageDraw
            size = 96
            seed = int(hashlib.md5((label or 'x').encode('utf-8')).hexdigest(), 16)
            hue = seed % 360
            r, g, b = [int(255 * c) for c in hls_to_rgb(hue / 360.0, 0.6, 0.5)]
            img = Image.new('RGB', (size, size), (r, g, b))
            d = ImageDraw.Draw(img)
            d.ellipse([size * 0.18, size * 0.18, size * 0.82, size * 0.82], fill=(255, 255, 255))
            d.ellipse([size * 0.30, size * 0.30, size * 0.70, size * 0.70], fill=(r, g, b))
            img.save(path)
        except Exception:
            pass

    def text(self, doc, message):
        type_ = message[2]
        str_content = message[7]
        str_time = message[8]
        is_send = message[4]
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0

        display_name = self.get_display_name(is_send, message)
        avatar = self._save_and_get_avatar(is_send, message)
        # 4.x 下 type=1 的 StrContent 可能是 bytes（UTF-8 中文被原样存储），
        # 也可能是混入了引用消息 protobuf 残余的字符串。先统一还原为文本：
        # bytes 用 utf-8 容错解码（非法字节变 \ufffd），str 直接使用。
        if isinstance(str_content, bytes):
            try:
                raw_text = str_content.decode('utf-8', errors='replace')
            except Exception:
                raw_text = str_content.decode('latin1', errors='replace')
        else:
            raw_text = str_content
        # 清洗掉不可显示的字符（替换符 \ufffd 与控制字符，合法换行/制表符除外），保留可读中文
        cleaned = ''.join(
            c for c in raw_text if (ord(c) >= 0x20 or c in '\r\n\t') and c != '\ufffd'
        ).strip()
        garbage = sum(1 for c in raw_text if c == '\ufffd' or (ord(c) < 0x20 and c not in '\r\n\t'))
        readable = sum(1 for c in cleaned if ord(c) >= 0x20)
        if readable == 0 and garbage > 0:
            str_content = '[不支持的消息内容]'
        else:
            str_content = escape_js_and_html(cleaned) if cleaned else escape_js_and_html(raw_text)
        doc.write(
            f'''{{ type:{1}, text: '{str_content}',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
        )

    def image(self, doc, message):
        base_path = os.path.join(OUTPUT_DIR, '聊天记录', self.export_subdir, 'image')
        type_ = message[2]
        str_content = message[7]
        if isinstance(str_content, bytes):
            str_content = str_content.decode('utf-8', errors='replace')
        str_time = message[8]
        is_send = message[4]
        BytesExtra = message[10]
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        str_content = safe_str(str_content)
        image_path = hard_link_db.get_image(str_content, BytesExtra, up_dir=Me().wx_dir, thumb=False)
        image_path = get_image(image_path, base_path=base_path)
        doc.write(
            f'''{{ type:{type_}, text: '{image_path}',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
        )

    def audio(self, doc, message):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        str_content = safe_str(message[7])
        str_time = message[8]
        is_send = message[4]
        msgSvrId = message[9]
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        try:
            # 先尝试转换 silk → mp3
            mp3_path = media_msg_db.get_audio(msgSvrId, output_path=origin_path + "/voice")
            if mp3_path and os.path.exists(mp3_path):
                audio_path = "./voice/" + os.path.basename(mp3_path)
            else:
                # 回退：获取预期路径
                audio_path = media_msg_db.get_audio_path(msgSvrId, output_path=origin_path + "/voice")
                audio_path = "./voice/" + os.path.basename(audio_path)
        except:
            logger.error(traceback.format_exc())
            return
        voice_to_text = media_msg_db.get_audio_text(str_content)
        if voice_to_text and voice_to_text != "":
            voice_to_text = escape_js_and_html(voice_to_text)
        doc.write(
            f'''{{ type:34, text:'{audio_path}',is_send:{is_send},avatar_path:'{avatar}',voice_to_text:'{voice_to_text}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
        )

    def emoji(self, doc, message):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        emoji_dir = os.path.join(origin_path, 'emoji')
        os.makedirs(emoji_dir, exist_ok=True)
        str_content = message[7]
        if isinstance(str_content, bytes):
            str_content = str_content.decode('utf-8', errors='replace')
        str_time = message[8]
        is_send = message[4]
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        # 优先把表情下载到本地 ./emoji/，保证离线/URL 过期也能显示；失败再回退远程 URL
        emoji_path = ''
        try:
            local = get_emoji(str_content, thumb=True, output_path=emoji_dir)
            if local and os.path.exists(local) and os.path.basename(local) != '404.png':
                emoji_path = './emoji/' + os.path.basename(local)
        except Exception:
            emoji_path = ''
        if not emoji_path:
            remote = get_emoji_url(str_content, thumb=True)
            emoji_path = remote if remote else './emoji/404.png'
        doc.write(
            f'''{{ type:{3}, text: '{emoji_path}',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
        )

    def file(self, doc, message):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        bytesExtra = message[10]
        compress_content = message[11]
        str_time = message[8]
        is_send = message[4]
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        file_info = file(bytesExtra, compress_content, output_path=origin_path + '/file')
        if file_info.get('is_error') == False:
            icon_path = None
            for icon, extensions in icon_files.items():
                if file_info.get('file_ext') in extensions:
                    icon_path = icon
                    break
            if icon_path is None:
                icon_path = './icon/file.png'
            file_path = file_info.get('file_path')
            if file_path != "":
                file_path = './file/' + escape_js_and_html(file_info.get('file_name'))
            doc.write(
                f'''{{ type:49, text: '{file_path}',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}',icon_path: '{icon_path}',sub_type:6,file_name: '{escape_js_and_html(file_info.get('file_name'))}',file_size: '{escape_js_and_html(file_info.get('file_len'))}',app_name: '{escape_js_and_html(file_info.get('app_name'))}'}},'''
            )

    def refermsg(self, doc, message):
        str_time = message[8]
        is_send = message[4]
        content = parser_reply(message[11])
        refer_msg = content.get('refer')
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        contentText = escape_js_and_html(content.get('title'))
        if refer_msg:
            referText = f"{escape_js_and_html(refer_msg.get('displayname'))}：{escape_js_and_html(refer_msg.get('content'))}"
            doc.write(
                f'''{{ type:49, text: '{contentText}',is_send:{is_send},sub_type:{content.get('type')},refer_text: '{referText}',avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
            )
        else:
            doc.write(
                f'''{{ type:49, text: '{contentText}',is_send:{is_send},sub_type:{content.get('type')},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
            )

    def system_msg(self, doc, message):
        raw_content = message[7]
        is_send = message[4]
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0

        # 4.x 下 StrContent 可能是 bytes，先统一按 utf-8 解码
        if isinstance(raw_content, bytes):
            try:
                text = raw_content.decode('utf-8', errors='replace')
            except Exception:
                text = raw_content.decode('latin1', errors='replace')
        else:
            text = raw_content or ''

        display_text = ''
        if 'revokemsg' in text or '撤回了一条消息' in text:
            # 优先从撤回 XML 中提取人名："XXX" 撤回了一条消息 / 你撤回了一条消息
            m = re.search(
                r'(?:"|&quot;)([^"&<>]*?)(?:"|&quot;)\s*撤回了一条消息',
                text,
                flags=re.S,
            )
            if m:
                name = m.group(1).strip()
                display_text = f'{name} 撤回了一条消息' if name else '对方撤回了一条消息'
            else:
                m = re.search(r'你\s*撤回了一条消息', text)
                if m:
                    display_text = '你撤回了一条消息'
                else:
                    # 兜底：去掉 XML 标签/CDATA/控制字符
                    no_tags = re.sub(r'<[^>]+>', '', text)
                    no_tags = no_tags.replace('<![CDATA[', '').replace(']]>', '').replace('&quot;', '"')
                    no_tags = re.sub(r'<\?xml[^?]*\?>', '', no_tags, flags=re.I)
                    no_tags = re.sub(r'sysmsg\s+type="revokemsg"', '', no_tags, flags=re.I)
                    no_tags = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', no_tags)
                    no_tags = no_tags.replace('重新编辑', '').strip().strip('"').strip()
                    display_text = no_tags
        else:
            # 其它系统消息：去掉 XML 标签和 CDATA
            display_text = re.sub(r'<[^>]+>', '', text)
            display_text = display_text.replace('<![CDATA[', '').replace(']]>', '').strip()

        if not display_text:
            display_text = '[系统消息]'

        display_text = escape_js_and_html(display_text)
        doc.write(
            f'''{{ type:0, text: '{display_text}',is_send:{is_send},avatar_path:'',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:''}},'''
        )

    def video(self, doc, message):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        type_ = message[2]
        str_content = message[7]
        str_time = message[8]
        is_send = message[4]
        BytesExtra = message[10]
        timestamp = message[5]
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        video_path = hard_link_db.get_video(str_content, BytesExtra, thumb=False)
        image_path = hard_link_db.get_video(str_content, BytesExtra, thumb=True)
        if video_path is None and image_path is not None:
            # 本机未下载原视频：仅缩略图存在。仍渲染为视频消息(type:43)，
            # 用缩略图做封面，并打 not_downloaded 标志，前端叠加未下载提示。
            image_path = path.get_relative_path(image_path, base_path=f'/data/聊天记录/{self.export_subdir}/image')
            try:
                print(origin_path + image_path[1:])
                os.utime(origin_path + image_path[1:], (timestamp, timestamp))
                doc.write(
                    f'''{{ type:43, text: '{image_path}',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}',not_downloaded:true,thumb_path:'{image_path}'}},'''
                )
            except Exception:
                import traceback; traceback.print_exc()
                doc.write(
                    f'''{{ type:1, text: '视频丢失',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
                )
            return
        if video_path is None and image_path is None:
            return
        # web 环境 Me().wx_dir 可能为空，使用 hard_link_db 的真实媒体根拼接原始视频路径
        media_root = getattr(hard_link_db, '_media_root', '') or getattr(Me(), 'wx_dir', '') or ''
        raw_video_path = video_path
        if not os.path.isabs(raw_video_path):
            raw_video_path = os.path.join(media_root, video_path) if media_root else video_path
        raw_video_path = raw_video_path.replace('\\', '/')
        new_path = origin_path + '/video/' + os.path.basename(video_path)
        if os.path.exists(raw_video_path):
            if not os.path.exists(new_path):
                shutil.copy(raw_video_path, os.path.join(origin_path, 'video'))
            os.utime(new_path, (timestamp, timestamp))
        # 原始视频可能已不在本机，但导出目录已有此前缓存的 mp4——仍用相对路径引用，
        # 避免写出 msg/video/... 这类前端无法访问的原始路径。
        if os.path.exists(new_path):
            video_path = f'./video/{os.path.basename(video_path)}'
        doc.write(
            f'''{{ type:{type_}, text: '{video_path}',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}'}},'''
        )

    def music_share(self, doc, message):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        is_send = message[4]
        timestamp = message[5]
        content = music_share(message[11])
        music_path = ''
        if content.get('is_error') == False:
            if content.get('audio_url') != '':
                music_path = get_music_path(content.get('audio_url'), content.get('title'),
                                            output_path=origin_path + '/music')
                if music_path != '':
                    music_path = f'./music/{os.path.basename(music_path)}'
                    music_path = music_path.replace('\\', '/')
            is_chatroom = 1 if self.contact.is_chatroom else 0
            avatar = self._save_and_get_avatar(is_send, message)
            display_name = self.get_display_name(is_send, message)
            music_path = escape_js_and_html(music_path)
            doc.write(
                f'''{{ type:49, text:'{music_path}',is_send:{is_send},avatar_path:'{avatar}',link_url:'{escape_js_and_html(content.get('link_url', ''))}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}',sub_type:3,title:'{escape_js_and_html(content.get('title', ''))}',artist:'{escape_js_and_html(content.get('artist', ''))}', website_name:'{escape_js_and_html(content.get('website_name', ''))}'}},'''
            )

    def share_card(self, doc, message):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        is_send = message[4]
        timestamp = message[5]
        bytesExtra = message[10]
        compress_content_ = message[11]
        card_data = share_card(bytesExtra, compress_content_)
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        thumbnail = ''
        if card_data.get('thumbnail'):
            thumbnail = os.path.join(Me().wx_dir, card_data.get('thumbnail'))
            if os.path.exists(thumbnail):
                shutil.copy(thumbnail, os.path.join(origin_path, 'image', os.path.basename(thumbnail)))
                thumbnail = './image/' + os.path.basename(thumbnail)
            else:
                thumbnail = ''
        app_logo = ''
        if card_data.get('app_logo'):
            app_logo = os.path.join(Me().wx_dir, card_data.get('app_logo'))
            if os.path.exists(app_logo):
                shutil.copy(app_logo, os.path.join(origin_path, 'image', os.path.basename(app_logo)))
                app_logo = './image/' + os.path.basename(app_logo)
            else:
                app_logo = card_data.get('app_logo')
        doc.write(
            f'''{{ type:49,sub_type:5, text:'',is_send:{is_send},avatar_path:'{avatar}',url:'{escape_js_and_html(card_data.get('url', ''))}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}',title:'{escape_js_and_html(card_data.get('title', ''))}',description:'{escape_js_and_html(card_data.get('description', ''))}',thumbnail:'{thumbnail}',app_logo:'{escape_js_and_html(app_logo)}',app_name:'{escape_js_and_html(card_data.get('app_name', ''))}'}},\n'''
        )

    def transfer(self, doc, message):
        is_send = message[4]
        timestamp = message[5]
        compress_content_ = message[11]
        transfer_detail = transfer_decompress(compress_content_)
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        try:
            text_info_map = {
                1: transfer_detail["pay_memo"] or "发起转账",
                3: "已收款",
                4: "已退还",
                5: "非实时转账收款",
                7: "发起非实时转账",
                8: "未知",
                9: "未知",
            }
            doc.write(
                f"""{{ type:49,sub_type:2000,text:'{escape_js_and_html(text_info_map.get(transfer_detail["paysubtype"], "未知"))}',is_send:{is_send},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}',paysubtype:{transfer_detail["paysubtype"]},pay_memo:'{escape_js_and_html(transfer_detail.get("pay_memo", ""))}',feedesc:'{escape_js_and_html(transfer_detail.get("feedesc", ""))}',}},\n""")
        except Exception as e:
            logger.error(f'转账解析错误：{transfer_detail}\n{traceback.format_exc()}')
    def call(self, doc, message):
        is_send = message[4]
        timestamp = message[5]
        str_content = message[7]
        bytes_extra = message[10]
        display_content = message[12]
        call_detail = call_decompress(
            is_send, bytes_extra, display_content, str_content
        )
        is_chatroom = 1 if self.contact.is_chatroom else 0
        avatar = self._save_and_get_avatar(is_send, message)
        display_name = self.get_display_name(is_send, message)
        doc.write(
            f"""{{ type:50, text:'{escape_js_and_html(call_detail["display_content"])}',call_type:{call_detail["call_type"]},avatar_path:'{avatar}',timestamp:{timestamp},is_chatroom:{is_chatroom},displayname:'{display_name}',}},\n""")

    def export(self):
        export_subdir = getattr(self, 'export_subdir', f"{self.contact.remark}({self.contact.wxid})")
        print(f"【开始导出 HTML {export_subdir}】")
        messages = msg_db.get_messages(self.contact.wxid, time_range=self.time_range)
        filename = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', export_subdir,
                                'index.html')
        file_path = './app/resources/data/template.html'
        if not os.path.exists(file_path):
            resource_dir = getattr(sys, '_MEIPASS', os.path.abspath(os.path.dirname(__file__)))
            file_path = os.path.join(resource_dir, 'app', 'resources', 'data', 'template.html')

        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            html_head, html_end = content.split('/*注意看这是分割线*/')
        f = open(filename, 'w', encoding='utf-8')
        html_head = html_head.replace("<title>出错了</title>", f"<title>{escape_js_and_html(export_subdir)}</title>")
        html_head = html_head.replace("<p id=\"title\">出错了</p>", f"<p id=\"title\">{escape_js_and_html(export_subdir)}</p>")
        f.write(html_head)
        self.rangeSignal.emit(len(messages))
        for index, message in enumerate(messages):
            type_ = message[2]
            sub_type = message[3]
            timestamp = message[5]
            if (type_ == 3 and self.message_types.get(3)) or (type_ == 34 and self.message_types.get(34)) or (
                    type_ == 47 and self.message_types.get(47)):
                pass
            else:
                self.progressSignal.emit(1)

            if type_ == 1 and self.message_types.get(type_):
                self.text(f, message)
            elif type_ == 3 and self.message_types.get(type_):
                self.image(f, message)
            elif type_ == 34 and self.message_types.get(type_):
                self.audio(f, message)
            elif type_ == 43 and self.message_types.get(type_):
                self.video(f, message)
            elif type_ == 47 and self.message_types.get(type_):
                self.emoji(f, message)
            elif type_ == 10000 and self.message_types.get(type_):
                self.system_msg(f, message)
            elif type_ == 49 and sub_type == 57 and self.message_types.get(1):
                self.refermsg(f, message)
            elif type_ == 49 and sub_type == 6 and self.message_types.get(4906):
                self.file(f, message)
            elif type_ == 49 and sub_type == 3 and self.message_types.get(4903):
                self.music_share(f, message)
            elif type_ == 49 and sub_type == 5 and self.message_types.get(4905):
                self.share_card(f, message)
            elif type_ == 49 and sub_type == 2000 and self.message_types.get(492000):
                self.transfer(f, message)
            elif type_ == 50 and self.message_types.get(50):
                self.call(f, message)
            if index % 2000 == 0:
                print(f"【导出 HTML {self.contact.remark}】{index}/{len(messages)}")
        f.write(html_end)
        f.close()
        print(f"【完成导出 HTML {self.contact.remark}】{len(messages)}")
        self.count_finish_num(1)

    def count_finish_num(self, num):
        """
        记录子线程完成个数
        @param num:
        @return:
        """
        self.num += 1
        print("子线程完成", self.num, "/", self.total_num)
        if self.num == self.total_num:
            # 所有子线程都完成之后就发送完成信号
            self.okSignal.emit(1)


class OutputMedia(QThread):
    """
    导出语音消息
    """

    okSingal = pyqtSignal(int)
    progressSignal = pyqtSignal(int)

    def __init__(self, contact):
        super().__init__()
        self.contact = contact

    def run(self):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        messages = msg_db.get_messages_by_type(self.contact.wxid, 34)
        for message in messages:
            is_send = message[4]
            msgSvrId = message[9]
            try:
                audio_path = media_msg_db.get_audio(
                    msgSvrId, output_path=origin_path + "/voice"
                )
            except:
                logger.error(traceback.format_exc())
            finally:
                self.progressSignal.emit(1)
        self.okSingal.emit(34)


class OutputEmoji(QThread):
    """
    导出表情包
    """

    okSingal = pyqtSignal(int)
    progressSignal = pyqtSignal(int)

    def __init__(self, contact):
        super().__init__()
        self.contact = contact

    def run(self):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        messages = msg_db.get_messages_by_type(self.contact.wxid, 47)
        for message in messages:
            str_content = message[7]
            try:
                pass
                # emoji_path = get_emoji(str_content, thumb=True, output_path=origin_path + '/emoji')
            except:
                logger.error(traceback.format_exc())
            finally:
                self.progressSignal.emit(1)
        self.okSingal.emit(47)


class OutputImage(QThread):
    """
    导出图片
    """

    okSingal = pyqtSignal(int)
    progressSignal = pyqtSignal(int)

    def __init__(self, contact):
        super().__init__()
        self.contact = contact
        self.child_thread_num = 2
        self.child_threads = [0] * (self.child_thread_num + 1)
        self.num = 0

    def count1(self, num):
        self.num += 1
        print("图片导出完成一个")
        if self.num == self.child_thread_num:
            self.okSingal.emit(47)
            print("图片导出完成")

    def run(self):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        messages = msg_db.get_messages_by_type(self.contact.wxid, 3)
        base_path = os.path.join(OUTPUT_DIR, '聊天记录', self.export_subdir, 'image')
        for message in messages:
            str_content = message[7]
            BytesExtra = message[10]
            timestamp = message[5]
            try:
                image_path = hard_link_db.get_image(
                    str_content, BytesExtra, thumb=False
                )
                if not os.path.exists(os.path.join(Me().wx_dir, image_path)):
                    image_thumb_path = hard_link_db.get_image(
                        str_content, BytesExtra, thumb=True
                    )
                    if not os.path.exists(os.path.join(Me().wx_dir, image_thumb_path)):
                        continue
                    image_path = image_thumb_path
                image_path = get_image(
                    image_path, base_path=base_path
                )
                try:
                    os.utime(origin_path + image_path[1:], (timestamp, timestamp))
                except Exception:
                    import traceback; traceback.print_exc()
                    pass
            except:
                logger.error(traceback.format_exc())
            finally:
                self.progressSignal.emit(1)
        self.okSingal.emit(47)


class OutputImageChild(QThread):
    okSingal = pyqtSignal(int)
    progressSignal = pyqtSignal(int)

    def __init__(self, contact, messages):
        super().__init__()
        self.contact = contact
        self.messages = messages

    def run(self):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', self.export_subdir)
        for message in self.messages:
            str_content = message[7]
            BytesExtra = message[10]
            timestamp = message[5]
            try:
                image_path = hard_link_db.get_image(
                    str_content, BytesExtra, thumb=False
                )
                if not os.path.exists(os.path.join(Me().wx_dir, image_path)):
                    image_thumb_path = hard_link_db.get_image(
                        str_content, BytesExtra, thumb=True
                    )
                    if not os.path.exists(os.path.join(Me().wx_dir, image_thumb_path)):
                        continue
                    image_path = image_thumb_path
                image_path = get_image(
                    image_path, base_path=f"/data/聊天记录/{self.export_subdir}/image"
                )
                try:
                    os.utime(origin_path + image_path[1:], (timestamp, timestamp))
                except Exception:
                    import traceback; traceback.print_exc()
                    pass
            except:
                logger.error(traceback.format_exc())
            finally:
                self.progressSignal.emit(1)
        self.okSingal.emit(47)
        print("图片子线程完成")
