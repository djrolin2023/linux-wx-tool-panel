# -*- coding: utf-8 -*-
"""关键词 → 法律法规 确定性匹配引擎（零依赖）。

根据微信聊天记录检索命中的关键词，匹配本地 legal_laws.json 中相关法条，
并给出投诉/仲裁/法援路径。不依赖大模型，结果稳定、可复现。
"""
import json
import os

LAWS_JSON = os.path.join(os.path.dirname(__file__), '..', 'config', 'data', 'legal_laws.json')

# 关键词 → 法条索引（匹配 legal_laws.json common 里的条文）
KEYWORD_RULES = [
    {'keys': ['工资', '欠薪', '拖欠', '薪资', '报酬', '工钱', '不发工资', '扣工资', '降薪'],
     'tags': ['劳动报酬', '欠薪'],
     'law_idx': [4, 7, 10, 14],  # 劳动合同法38/85、保障农民工工资支付条例、欠薪监察路径
     'path': '劳动保障监察大队投诉（责令限期支付，逾期可加付50%-100%赔偿金）或申请劳动仲裁'},
    {'keys': ['加班', ' overtime', '延长工时', '周末上班', '休息日', '996', '夜班'],
     'tags': ['加班费'],
     'law_idx': [8],  # 劳动法44条
     'path': '主张加班费需提供考勤/排班记录，向劳动监察投诉或仲裁'},
    {'keys': ['合同', '未签', '不签合同', '书面合同', '二倍工资', '双倍工资'],
     'tags': ['未签劳动合同'],
     'law_idx': [3, 6],  # 劳动合同法10条、82条
     'path': '主张未签书面劳动合同二倍工资差额，申请劳动仲裁（时效一年）'},
    {'keys': ['社保', '五险一金', '不缴社保', '医保'],
     'tags': ['社会保险'],
     'law_idx': [10, 11, 15],  # 社保法58/63、86条、社保投诉路径
     'path': '2024-07后新欠费向参保地税务机关投诉（12366）；历史欠费找人社稽核'},
    {'keys': ['公积金', '住房基金'],
     'tags': ['住房公积金'],
     'law_idx': [12, 15],
     'path': '向当地住房公积金管理中心投诉，逾期可申请法院强制执行'},
    {'keys': ['辞退', '开除', '解除', '裁员', '辞退我', '不要我了'],
     'tags': ['违法解除'],
     'law_idx': [5, 10],  # 47条经济补偿、仲裁路径
     'path': '主张违法解除赔偿金（2N）或经济补偿（N），申请劳动仲裁'},
    {'keys': ['经济补偿', '赔偿金', '补偿金', 'N+1', '赔偿'],
     'tags': ['经济补偿'],
     'law_idx': [5],
     'path': '按工作年限计算：每满一年一个月工资，违法解除双倍'},
    {'keys': ['工伤', '受伤', '上班受伤', '职业病'],
     'tags': ['工伤赔偿'],
     'law_idx': [16, 17],  # 仲裁路径、法援路径
     'path': '先申请工伤认定（人社局），再做劳动能力鉴定，主张工伤待遇；可申请法援'},
    {'keys': ['最低工资', '低于最低'],
     'tags': ['最低工资'],
     'law_idx': [8, 9],  # 劳动法48条、85条
     'path': '向劳动监察投诉要求补足最低工资差额'},
    {'keys': ['试用期', '试用'],
     'tags': ['试用期'],
     'law_idx': [3],
     'path': '试用期也需签劳动合同，试用期工资不得低于本单位相同岗位最低档工资的80%'},
    {'keys': ['证据', '聊天记录', '录音', '转账记录', '考勤'],
     'tags': ['证据指引'],
     'law_idx': [18],
     'path': '保留微信聊天记录、转账、考勤、工牌、工资条；建议记录单位全称与信用代码'},
    {'keys': ['仲裁', '申请仲裁', '劳动仲裁'],
     'tags': ['仲裁路径'],
     'law_idx': [16],
     'path': '向用人单位所在地或合同履行地劳动人事争议仲裁委员会申请，时效一年'},
    {'keys': ['法律援助', '法援', '12348', '免费律师'],
     'tags': ['法律援助'],
     'law_idx': [17],
     'path': '向当地司法局法律援助中心或12348热线申请，农民工讨薪/工伤通常绿色通道'},
]


def _load_laws():
    try:
        with open(LAWS_JSON, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {'common': []}


def match(keywords, province=None, city=None):
    """根据关键词列表匹配相关法条与路径。

    返回 {'hits':[{keyword, tags, laws, path}], 'laws':[去重法条], 'area_laws':[...]}
    """
    laws_data = _load_laws()
    common = laws_data.get('common', [])
    if isinstance(keywords, str):
        keywords = [keywords]

    hits = []
    law_set = set()
    for kw in keywords:
        kw = str(kw).strip()
        if not kw:
            continue
        for rule in KEYWORD_RULES:
            if any(k.strip().lower() in kw.lower() or kw.lower() in k.strip().lower()
                   for k in rule['keys']):
                matched_laws = []
                for idx in rule['law_idx']:
                    if 0 <= idx < len(common):
                        law = common[idx]
                        matched_laws.append(law)
                        law_set.add(law)
                hits.append({
                    'keyword': kw,
                    'tags': rule['tags'],
                    'laws': matched_laws,
                    'path': rule['path'],
                })
                break  # 每个关键词只取第一条命中的规则

    # 地区法条
    area_laws = []
    provinces = laws_data.get('provinces', {})
    if province and province in provinces:
        pdata = provinces[province]
        area_laws.extend(pdata.get('laws', []))
        if city and city in pdata.get('cities', {}):
            area_laws.extend(pdata['cities'][city].get('laws', []))

    return {
        'hits': hits,
        'laws': list(law_set),
        'area_laws': area_laws,
    }
