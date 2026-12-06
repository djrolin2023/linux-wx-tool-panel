# -*- coding: utf-8 -*-
"""Markdown 聊天记录导出器。"""
import os

from app.DataBase import msg_db
from app.config import OUTPUT_DIR
from app.util.exporter.exporter import safe_str
from app.util.exporter.exporter_txt import TxtExporter
from app.util.compress_content import parser_reply, share_card


class MarkdownExporter(TxtExporter):
    def _head(self, doc, message):
        name = self.get_display_name(message[4], message)
        doc.write(f"#### {safe_str(message[8])} {safe_str(name)}\n\n")

    def text(self, doc, message):
        self._head(doc, message)
        doc.write(safe_str(message[7]) + "\n\n")

    def image(self, doc, message):
        self._head(doc, message)
        doc.write("![图片](image/)\n\n")

    def audio(self, doc, message):
        self._head(doc, message)
        doc.write("[语音](voice/)\n\n")

    def video(self, doc, message):
        self._head(doc, message)
        doc.write("[视频](video/)\n\n")

    def emoji(self, doc, message):
        self._head(doc, message)
        doc.write("[表情包](emoji/)\n\n")

    def file(self, doc, message):
        self._head(doc, message)
        doc.write("[文件](file/)\n\n")

    def music_share(self, doc, message):
        self._head(doc, message)
        doc.write("[音乐分享]\n\n")

    def refermsg(self, doc, message):
        self._head(doc, message)
        content = parser_reply(message[11])
        refer = content.get('refer') or {}
        doc.write(f"{content.get('title') or ''}\n\n> 引用 {refer.get('displayname', '')}: {refer.get('content', '')}\n\n")

    def share_card(self, doc, message):
        self._head(doc, message)
        card = share_card(message[10], message[11])
        doc.write(f"[{card.get('title') or '链接'}]({card.get('url') or ''})\n\n{card.get('description') or ''}\n\n")

    def system_msg(self, doc, message):
        text = safe_str(message[7]).replace('<![CDATA[', '').replace(' <a href="weixin://revoke_edit_click">重新编辑</a>]]>', '')
        doc.write(f"*{text}*\n\n")

    def export(self):
        origin_path = os.path.join(os.getcwd(), OUTPUT_DIR, '聊天记录', f"{self.contact.remark}({self.contact.wxid})")
        os.makedirs(origin_path, exist_ok=True)
        filename = os.path.join(origin_path, self.contact.remark + '.md')
        messages = msg_db.get_messages(self.contact.wxid, time_range=self.time_range) or []
        with open(filename, mode='w', encoding='utf-8') as f:
            f.write(f"# {self.contact.remark} 聊天记录\n\n")
            for message in messages:
                type_ = message[2]
                sub_type = message[3]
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
        self.okSignal.emit(1)
