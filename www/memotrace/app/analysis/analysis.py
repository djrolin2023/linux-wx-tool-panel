import os
import re
from collections import Counter
import sys
from datetime import datetime
from typing import List
from functools import lru_cache

import jieba
import jieba.posseg as pseg

from app.DataBase import msg_db, MsgType
from pyecharts import options as opts
from pyecharts.charts import WordCloud, Calendar, Bar, Line, Pie, Map

from app.person import Contact
from app.util.region_conversion import conversion_province_to_chinese

os.makedirs('./data/聊天统计/', exist_ok=True)

# XML/HTML 不允许的控制字符
_XML_INVALID_RE = re.compile(
    '[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]'
)


def _safe_str(item):
    """兼容 xwechat 的 StrContent：zstd 压缩 bytes 先解压，再清控制字符。

    4.x 中长文本/图片等消息以 zstd 压缩(bytes)存储，直接 decode 会得到乱码，
    会把「总计字数」和词云统计撑大数倍(实测 121 万 -> 真实 72 万)。
    """
    val = item[7]
    if isinstance(val, (bytes, bytearray)):
        try:
            from app.util.compress_content import zstd_decompress
            plain = zstd_decompress(bytes(val))
            if plain is not val and isinstance(plain, bytes):
                s = plain.decode('utf-8', errors='replace')
            else:
                s = val.decode('utf-8', errors='replace')
        except Exception:
            s = val.decode('utf-8', errors='replace')
        return _XML_INVALID_RE.sub('', s)
    s = str(val) if val else ''
    return _XML_INVALID_RE.sub('', s)


# ============ 聊天热词词云：内容清洗 ============
# 只保留“聊天内容”（文字、表情），剔除 @提及 与 高频出现的好友昵称
_EMOJI_RE = re.compile(
    '['
    '\U0001F300-\U0001FAFF'   # 符号与表情
    '\U0001F1E6-\U0001F1FF'   # 国旗
    '\U00002600-\U000027BF'   # 杂项符号
    '\U00002B00-\U00002BFF'   # 箭头类符号
    '\U00002190-\U000021FF'   # 箭头
    '\uFE0F\u200d\u20E3'      # 变体选择符 / 零宽连字 / 键帽
    ']'
)
# 微信 @提及：@后跟昵称（中文/字母/数字，直到空白或标点）
_AT_RE = re.compile(r'@[^\s@，。！？、；：,!?;:]{1,20}')
# 群聊残留的发送者前缀（理论上 VIEW 已剥离，这里兜底）
_SENDER_PREFIX_RE = re.compile(r'(?m)^\s*wxid_[a-z0-9]+:\s*')


def _get_exclude_names(wxid=None):
    """返回需要剔除的“人名/昵称/微信号”集合（好友备注、昵称、微信号、自己）。"""
    names = set()
    try:
        from app.web_ui import gv
        me = getattr(gv, '_me', None)
        if me is not None:
            for v in (getattr(me, 'name', ''), getattr(me, 'wxid', ''), getattr(me, 'nickName', '')):
                if v:
                    names.add(v)
    except Exception:
        pass
    try:
        from app.DataBase import micro_msg_db
        contacts = micro_msg_db.get_contact()
        for c in contacts:
            for f in (getattr(c, 'remark', ''), getattr(c, 'nickName', ''), getattr(c, 'alias', '')):
                if f:
                    names.add(f)
    except Exception:
        pass
    if wxid:
        try:
            from app.DataBase import micro_msg_db
            c = micro_msg_db.get_contact_by_username(wxid)
            if c is not None:
                for f in (getattr(c, 'remark', ''), getattr(c, 'nickName', ''), getattr(c, 'alias', '')):
                    if f:
                        names.add(f)
        except Exception:
            pass
    # 群聊成员显示名（也是好友）也一并剔除，避免“艾特/提到谁谁谁”出现在词云
    try:
        names.update(_get_all_people_names())
    except Exception:
        pass
    # 仅剔除长度 >= 2 的名称，避免误伤常见单字词
    return set(n for n in names if n and len(n) >= 2)


_ALL_PEOPLE_CACHE = None
def _get_all_people_names():
    """所有群聊成员的群内显示名（同样属于“好友”），用于词云剔除人名。"""
    global _ALL_PEOPLE_CACHE
    if _ALL_PEOPLE_CACHE is not None:
        return _ALL_PEOPLE_CACHE
    names = set()
    try:
        from app.DataBase import micro_msg_db
        try:
            micro_msg_db.cursor.execute("SELECT username FROM chat_room")
            rooms = [r[0] for r in micro_msg_db.cursor.fetchall()]
        except Exception:
            rooms = []
        from app.util.protocbuf.roomdata_pb2 import ChatRoomData
        for room in rooms:
            try:
                info = micro_msg_db.get_chatroom_info(room)
                if not info:
                    continue
                crd = ChatRoomData()
                crd.ParseFromString(info[1])
                for mem in crd.members:
                    if mem.displayName:
                        names.add(mem.displayName)
            except Exception:
                continue
    except Exception:
        pass
    _ALL_PEOPLE_CACHE = names
    return names


def _analyze_text_for_wordcloud(text, wxid=None):
    """把聊天文本转成词频字典：剔除 @提及、好友昵称，单独统计表情，保留文字。"""
    if not text:
        return None
    exclude = _get_exclude_names(wxid)
    # 1) 去掉 @提及
    cleaned = _AT_RE.sub(' ', text)
    # 2) 去掉群聊发送者前缀兜底
    cleaned = _SENDER_PREFIX_RE.sub('', cleaned)
    # 3) 去掉好友昵称/备注（整词剔除，避免其出现在词云里）
    for nm in exclude:
        if nm:
            cleaned = cleaned.replace(nm, ' ')
    # 4) 表情单独统计（从原始文本提取，避免被 jieba 拆碎）
    emoji_tokens = _EMOJI_RE.findall(text)
    # 5) 文字分词（顺便用语义标注剔除“人名”，避免好友名称混入词云）
    wc = {}
    for word, flag in pseg.cut(re.sub(_EMOJI_RE, ' ', cleaned)):
        word = word.strip()
        if not word or len(word) < 2:
            continue
        if word in exclude:
            continue
        # 过滤 wxid 类(字母+数字混合, 如 xiaoluo7232)，避免把账号 id 当关键词
        if re.fullmatch(r'[A-Za-z0-9_]+', word) and re.search(r'[A-Za-z]', word) and re.search(r'\d', word):
            continue
        if flag in ('nr', 'nrt', 'nrfg'):  # 人名 / 音译人名 / 人名(姓+名)
            continue
        wc[word] = wc.get(word, 0) + 1
    for em in emoji_tokens:
        wc[em] = wc.get(em, 0) + 1
    if not wc:
        return None
    return wc


def wordcloud_(wxid, time_range=None):
    import jieba
    txt_messages = msg_db.get_messages_by_type(wxid, MsgType.TEXT, time_range=time_range)
    if not txt_messages:
        return {
            'chart_data': None,
            'keyword': "没有聊天你想分析啥",
            'max_num': "0",
            'dialogs': []
        }
    text = ''.join(map(_safe_str, txt_messages))  # 1"我"说的话，0"Ta"说的话

    word_count = _analyze_text_for_wordcloud(text, wxid)
    if not word_count:
        return {
            'chart_data': None,
            'keyword': "没有聊天你想分析啥",
            'max_num': "0",
            'dialogs': []
        }

    # 转换为词云数据格式
    data = [(word, count) for word, count in word_count.items()]
    data.sort(key=lambda x: x[1], reverse=True)

    text_data = data[:100] if len(data) > 100 else data
    # 创建词云图
    keyword, max_num = text_data[0]
    w = (
        WordCloud(init_opts=opts.InitOpts())
        .add(series_name="聊天文字", data_pair=text_data, word_size_range=[5, 100])
    )
    # return w.render_embed()
    return {
        'chart_data': w.dump_options_with_quotes(),
        'keyword': keyword,
        'max_num': str(max_num),
        'dialogs': msg_db.get_messages_by_keyword(wxid, keyword, num=5)
    }


def get_wordcloud(text, wxid=None):
    try:
        jieba.load_userdict('./app/data/new_words.txt')
    except Exception:
        pass
    word_count = _analyze_text_for_wordcloud(text, wxid)
    if not word_count:
        return {
            'chart_data_wordcloud': None,
            'keyword': "没有聊天你想分析啥",
            'keyword_max_num': 0,
        }
    # 转换为词云数据格式
    data = [(word, count) for word, count in word_count.items()]
    data.sort(key=lambda x: x[1], reverse=True)

    text_data = data[:100] if len(data) > 100 else data
    # 创建词云图
    if text_data:
        keyword, max_num = text_data[0]
    else:
        keyword, max_num = '', 0
    w = (
        WordCloud()
        .add(series_name="聊天文字", data_pair=text_data, word_size_range=[5, 40])
    )
    return {
        'chart_data_wordcloud': w.dump_options_with_quotes(),
        'keyword': keyword,
        'keyword_max_num': max_num,
    }


def wordcloud_christmas(wxid,time_range=None, year='2023'):
    import jieba

    txt_messages = msg_db.get_messages_by_type(wxid, MsgType.TEXT, time_range=time_range)
    if not txt_messages:
        return {
            'wordcloud_chart_data': None,
            'keyword': "没有聊天你想分析啥",
            'max_num': '0',
            'dialogs': [],
            'total_num': 0,
        }
    text = ''.join(map(_safe_str, txt_messages))
    total_msg_len = len(text)
    wordcloud_data = get_wordcloud(text, wxid=wxid)
    # return w.render_embed()
    keyword = wordcloud_data.get('keyword')
    max_num = wordcloud_data.get('keyword_max_num')
    dialogs = msg_db.get_messages_by_keyword(wxid, keyword, num=3, time_range=time_range)

    return {
        'wordcloud_chart_data': wordcloud_data.get('chart_data_wordcloud'),
        'keyword': keyword,
        'keyword_max_num': str(max_num),
        'dialogs': dialogs,
        'total_num': total_msg_len,
    }


def calendar_chart(wxid, time_range=None):
    calendar_data = msg_db.get_messages_by_days(wxid, time_range)
    if not calendar_data:
        return {
            'chart_data': None,
            'calendar_chart_data': None,
            'chat_days': 0,
            # 'chart':c,
        }
    min_ = min(map(lambda x: x[1], calendar_data))
    max_ = max(map(lambda x: x[1], calendar_data))
    start_date_ = calendar_data[0][0]
    end_date_ = calendar_data[-1][0]
    print(start_date_, '---->', end_date_)
    calendar_days = (start_date_, end_date_)
    calendar_title = '和Ta的聊天情况'
    c = (
        Calendar()
        .add(
            "",
            calendar_data,
            calendar_opts=opts.CalendarOpts(range_=calendar_days)
        )
        .set_global_opts(
            visualmap_opts=opts.VisualMapOpts(
                max_=max_,
                min_=min_,
                orient="horizontal",
                pos_bottom="0px",
                pos_left="0px",
            ),
            legend_opts=opts.LegendOpts(is_show=False)
        )
    )
    return {
        'chart_data': c.dump_options_with_quotes(),
        'calendar_chart_data': c.dump_options_with_quotes(),
        'chat_days': len(calendar_data),
        # 'chart':c,
    }


def month_count(wxid, time_range=None):
    """
    每月聊天条数
    """
    msg_data = msg_db.get_messages_by_month(wxid, time_range)
    y_data = list(map(lambda x: x[1], msg_data))
    x_axis = list(map(lambda x: x[0], msg_data))
    m = (
        Bar(init_opts=opts.InitOpts())
        .add_xaxis(x_axis)
        .add_yaxis("消息数量", y_data,
                   label_opts=opts.LabelOpts(is_show=True),
                   itemstyle_opts=opts.ItemStyleOpts(color="#ffae80"),
                   )
        .set_global_opts(
            title_opts=opts.TitleOpts(title="逐月统计", subtitle=None),
            datazoom_opts=opts.DataZoomOpts(),
            toolbox_opts=opts.ToolboxOpts(),
            yaxis_opts=opts.AxisOpts(
                name="消息数",
                type_="value",
                axistick_opts=opts.AxisTickOpts(is_show=True),
                splitline_opts=opts.SplitLineOpts(is_show=True),
            ),
            visualmap_opts=opts.VisualMapOpts(
                min_=min(y_data),
                max_=max(y_data),
                dimension=1,  # 根据第2个维度（y 轴）进行映射
                is_piecewise=False,  # 是否分段显示
                range_color=["#ffbe7a", "#fa7f6f"],  # 设置颜色范围
                type_="color",
                pos_right="0%",
            ),
        )
    )
    return {
        'chart_data': m.dump_options_with_quotes(),
        # 'chart': m,
    }


def hour_count(wxid, is_Annual_report=False, year='2023'):
    """
    小时计数聊天条数
    """
    msg_data = msg_db.get_messages_by_hour(wxid, is_Annual_report, year)
    print(msg_data)
    y_data = list(map(lambda x: x[1], msg_data))
    x_axis = list(map(lambda x: x[0], msg_data))
    h = (
        Line(init_opts=opts.InitOpts())
        .add_xaxis(xaxis_data=x_axis)
        .add_yaxis(
            series_name="聊天频率",
            y_axis=y_data,
            markpoint_opts=opts.MarkPointOpts(
                data=[
                    opts.MarkPointItem(type_="max", name="最大值"),
                    opts.MarkPointItem(type_="min", name="最小值", value=int(10)),
                ]
            ),
            markline_opts=opts.MarkLineOpts(
                data=[opts.MarkLineItem(type_="average", name="平均值")]
            ),
        )
        .set_global_opts(
            title_opts=opts.TitleOpts(title="聊天时段", subtitle=None),
            # datazoom_opts=opts.DataZoomOpts(),
            # toolbox_opts=opts.ToolboxOpts(),
        )
        .set_series_opts(
            label_opts=opts.LabelOpts(
                is_show=False
            )
        )
    )

    return {
        'chart_data': h
    }


types = {
    '文本': 1,
    '图片': 3,
    '语音': 34,
    '视频': 43,
    '表情包': 47,
    '音乐与音频': 4903,
    '文件': 4906,
    '分享卡片': 4905,
    '转账': 492000,
    '音视频通话': 50,
    '拍一拍等系统消息': 10000,
}
types_ = {
    1: '文本',
    3: '图片',
    34: '语音',
    43: '视频',
    47: '表情包',
    4957: '引用消息',
    4903: '音乐与音频',
    4906: '文件',
    4905: '分享卡片',
    492000: '转账',
    50: '音视频通话',
    10000: '拍一拍等系统消息',
}


def get_weekday(timestamp):
    # 将时间戳转换为日期时间对象
    dt_object = datetime.fromtimestamp(timestamp)

    # 获取星期几，0代表星期一，1代表星期二，以此类推
    weekday = dt_object.weekday()
    weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
    return weekdays[weekday]


def sender(wxid, time_range, my_name='', ta_name=''):
    msg_data = msg_db.get_messages(wxid, time_range)

    types_count = {}
    send_num = 0  # 发送消息的数量
    weekday_count = {}
    for message in msg_data:
        type_ = message[2]
        is_sender = message[4]
        subType = message[3]
        timestamp = message[5]
        weekday = get_weekday(timestamp)
        str_time = message[8]
        send_num += is_sender
        type_ = f'{type_}{subType:0>2d}' if subType != 0 else type_
        type_ = int(type_)
        if type_ in types_count:
            types_count[type_] += 1
        else:
            types_count[type_] = 1
        if weekday in weekday_count:
            weekday_count[weekday] += 1
        else:
            weekday_count[weekday] = 1
    receive_num = len(msg_data) - send_num
    data = [[types_.get(key), value] for key, value in types_count.items() if key in types_]
    if not data:
        return {
            'chart_data_sender': None,
            'chart_data_types': None,
            'chart_data_weekday': None,
        }
    p1 = (
        Pie()
        .add(
            "",
            data,
            center=["40%", "50%"],
        )
        .set_global_opts(
            datazoom_opts=opts.DataZoomOpts(),
            toolbox_opts=opts.ToolboxOpts(),
            title_opts=opts.TitleOpts(title="消息类型占比"),
            legend_opts=opts.LegendOpts(type_="scroll", pos_left="80%", pos_top="20%", orient="vertical"),
        )
        .set_series_opts(label_opts=opts.LabelOpts(formatter="{b}: {c}"))
        # .render("./data/聊天统计/types_pie.html")
    )
    p2 = (
        Pie()
        .add(
            "",
            [[my_name, send_num], [ta_name, receive_num]],
            center=["40%", "50%"],
        )
        .set_global_opts(
            datazoom_opts=opts.DataZoomOpts(),
            toolbox_opts=opts.ToolboxOpts(),
            title_opts=opts.TitleOpts(title="双方消息占比"),
            legend_opts=opts.LegendOpts(type_="scroll", pos_left="80%", pos_top="20%", orient="vertical"),
        )
        .set_series_opts(label_opts=opts.LabelOpts(formatter="{b}: {c}\n{d}%"))
        # .render("./data/聊天统计/pie_scroll_legend.html")
    )
    p3 = (
        Pie()
        .add(
            "",
            [[key, value] for key, value in weekday_count.items()],
            radius=["40%", "75%"],
        )
        .set_global_opts(
            datazoom_opts=opts.DataZoomOpts(),
            toolbox_opts=opts.ToolboxOpts(),
            title_opts=opts.TitleOpts(title="星期分布图"),
            legend_opts=opts.LegendOpts(orient="vertical", pos_top="15%", pos_left="2%"),
        )
        .set_series_opts(label_opts=opts.LabelOpts(formatter="{b}: {c}\n{d}%"))
        # .render("./data/聊天统计/pie_weekdays.html")
    )
    return {
        'chart_data_sender': p2.dump_options_with_quotes(),
        'chart_data_types': p1.dump_options_with_quotes(),
        'chart_data_weekday': p3.dump_options_with_quotes(),
    }


def contacts_analysis(contacts):
    man_contact_num = 0
    woman_contact_num = 0
    province_dict = {
        '北京': '北京市',
        '上海': '上海市',
        '天津': '天津市',
        '重庆': '重庆市',
        '新疆': '新疆维吾尔自治区',
        '广西': '广西壮族自治区',
        '内蒙古': '内蒙古自治区',
        '宁夏': '宁夏回族自治区',
        '西藏': '西藏自治区',
        '香港': '香港特别行政区',
        '澳门': '澳门特别行政区',
    }
    provinces = []
    for contact, num, text_length in contacts:
        if contact.detail.get('gender') == 1:
            man_contact_num += 1
        elif contact.detail.get('gender') == 2:
            woman_contact_num += 1
        province_py = contact.detail.get('region')
        if province_py:
            province = province_py[1]
            province = conversion_province_to_chinese(province)
            if province:
                if province in province_dict:
                    province = province_dict[province]
                else:
                    province += '省'
                provinces.append(province)
                print(province, contact.detail)
    data = Counter(provinces)
    data = [[k, v] for k, v in data.items()]
    print(data)
    max_ = max(list(map(lambda x:x[1],data)))
    c = (
        Map()
        .add("分布", data, "china")
        .set_series_opts(label_opts=opts.LabelOpts(is_show=False))
        .set_global_opts(
            title_opts=opts.TitleOpts(title="地区分布"),
            visualmap_opts=opts.VisualMapOpts(max_=max_, is_piecewise=True),
            legend_opts=opts.LegendOpts(is_show=False),
        )
    )
    return {
        'woman_contact_num': woman_contact_num,
        'man_contact_num': man_contact_num,
        'contact_region_map': c.dump_options_with_quotes(),
    }


@lru_cache(maxsize=4)
def my_message_counter(time_range, my_name='', with_wordcloud=True):
    msg_data = msg_db.get_messages_all(time_range=time_range)
    types_count = {}
    send_num = 0  # 发送消息的数量
    weekday_count = {}
    str_content_self = ''   # 我发送的文字
    str_content_other = ''  # Ta 发送的文字
    total_text_num = 0
    for message in msg_data:
        type_ = message[2]
        is_sender = message[4]
        subType = message[3]
        timestamp = message[5]
        weekday = get_weekday(timestamp)
        str_time = message[8]
        send_num += is_sender
        type_ = f'{type_}{subType:0>2d}' if subType != 0 else type_
        type_ = int(type_)
        if type_ in types_count:
            types_count[type_] += 1
        else:
            types_count[type_] = 1
        if weekday in weekday_count:
            weekday_count[weekday] += 1
        else:
            weekday_count[weekday] = 1
        if type_ == 1:
            content = _safe_str(message)
            total_text_num += len(content)
            # 词云文本仅在需要时累积（首页已关闭 with_wordcloud，年度报告走独立 wordcloud_christmas）。
            if with_wordcloud:
                if is_sender == 1:
                    if len(str_content_self) < 300000:
                        str_content_self += content
                else:
                    if len(str_content_other) < 300000:
                        str_content_other += content
    receive_num = len(msg_data) - send_num
    data = [[types_.get(key), value] for key, value in types_count.items() if key in types_]
    if not data:
        return {
            'chart_data_sender': None,
            'chart_data_types': None,
            'send_num': send_num,
            'receive_num': receive_num,
        }
    p1 = (
        Pie()
        .add(
            "",
            data,
            center=["40%", "50%"],
        )
        .set_global_opts(
            datazoom_opts=opts.DataZoomOpts(),
            legend_opts=opts.LegendOpts(type_="scroll", pos_left="70%", pos_top="10%", orient="vertical"),
        )
        .set_series_opts(label_opts=opts.LabelOpts(formatter="{b}: {c}"))
        # .render("./data/聊天统计/types_pie.html")
    )
    p2 = (
        Pie()
        .add(
            "",
            [['发送', send_num], ['接收', receive_num]],
            center=["40%", "50%"],
        )
        .set_global_opts(
            datazoom_opts=opts.DataZoomOpts(),
            legend_opts=opts.LegendOpts(type_="scroll", pos_left="70%", pos_top="20%", orient="vertical"),
        )
        .set_series_opts(label_opts=opts.LabelOpts(formatter="{b}: {c}\n{d}%", position='inside'))
        # .render("./data/聊天统计/pie_scroll_legend.html")
    )
    w = {'chart_data_wordcloud': None, 'keyword': [], 'keyword_max_num': 0}
    word_sender = {}
    if with_wordcloud:
        w = get_wordcloud(str_content_self + str_content_other)
        # 追踪每个热词的发送者分布（用于首页词云 tooltip）
        if str_content_self and str_content_other:
            words_self = Counter(jieba.cut(str_content_self))
            words_other = Counter(jieba.cut(str_content_other))
            combined = set(words_self.keys()) | set(words_other.keys())
            for word in combined:
                word_sender[word] = {'me': words_self.get(word, 0), 'ta': words_other.get(word, 0)}
    return {
        'chart_data_sender': p2.dump_options_with_quotes(),
        'chart_data_types': p1.dump_options_with_quotes(),
        'chart_data_wordcloud': w.get('chart_data_wordcloud'),
        'keyword': w.get('keyword'),
        'keyword_max_num': w.get('keyword_max_num'),
        'total_text_num': total_text_num,
        'send_num': send_num,
        'receive_num': receive_num,
        'word_sender_hints': word_sender,
    }


if __name__ == '__main__':
    msg_db.init_database(path='../DataBase/Msg/MSG.db')
    # w = wordcloud('wxid_0o18ef858vnu22')
    # w_data = wordcloud('wxid_27hqbq7vx5hf22', True, '2023')
    # # print(w_data)
    # w_data['chart_data'].render("./data/聊天统计/wordcloud.html")
    wxid = 'wxid_0o18ef858vnu22'
    # data = month_count(wxid, time_range=None)
    # data['chart'].render("./data/聊天统计/month_count.html")
    # data = calendar_chart(wxid, time_range=None)
    # data['chart'].render("./data/聊天统计/calendar_chart.html")
    data = sender(wxid, time_range=None, my_name='发送', ta_name='接收')
    print(data)
