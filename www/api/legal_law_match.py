# -*- coding: utf-8 -*-
"""关键词 → 法律法规 确定性匹配引擎（零依赖）。

根据微信聊天记录检索命中的关键词，匹配本地 legal_laws.json 中相关法条，
并给出投诉/仲裁/法援路径与证据要件提示。不依赖大模型，结果稳定、可复现。

规则用法条编号（law_ids）匹配原文，不依赖 common 数组的数字下标，
因此法规库顺序调整或增删条文都不会导致错配。
"""
import json
import os

LAWS_JSON = os.path.join(os.path.dirname(__file__), '..', 'config', 'data', 'legal_laws.json')

# 关键词 → 法条编号 + 处理路径 + 证据要件
# law_ids: 在 common 条文里查找包含这些编号/关键词的条文
KEYWORD_RULES = [
    # ── 劳动报酬类 ──
    {'keys': ['工资', '欠薪', '拖欠', '薪资', '报酬', '工钱', '不发工资', '扣工资', '降薪', '工资条'],
     'tags': ['劳动报酬', '欠薪'],
     'law_ids': ['第三十八条', '第八十五条', '保障农民工工资支付条例', '欠薪/劳动监察投诉路径'],
     'path': '劳动保障监察大队投诉（责令限期支付，逾期可加付50%-100%赔偿金）或申请劳动仲裁',
     'evidence': ['劳动合同/入职登记', '工资条或银行流水', '催要工资的微信聊天记录', '考勤记录']},
    {'keys': ['最低工资', '低于最低', '底薪'],
     'tags': ['最低工资'],
     'law_ids': ['第四十八条', '第八十五条', '最低工资规定'],
     'path': '向劳动监察投诉要求补足最低工资差额；注意加班费/特殊津贴需剔除后再比较',
     'evidence': ['工资流水', '当地最低工资标准公告', '工资构成明细']},
    {'keys': ['十三薪', '年终奖', '奖金', '提成', '绩效'],
     'tags': ['奖金提成'],
     'law_ids': ['第八十五条'],
     'path': '有明确约定或规章制度依据的奖金/提成属于劳动报酬，可仲裁主张',
     'evidence': ['劳动合同或offer中奖金约定', '绩效考核结果', '往期发放记录']},
    # ── 工时休假类 ──
    {'keys': ['加班', '延长工时', '周末上班', '休息日', '996', '夜班', '节假日上班'],
     'tags': ['加班费'],
     'law_ids': ['第四十四条', '第八十五条', '第三十六条、第三十八条'],
     'path': '主张加班费需提供考勤/排班记录；工作日150%、休息日200%、法定节假日300%',
     'evidence': ['考勤打卡记录', '排班表', '加班审批记录', '加班期间工作沟通记录']},
    {'keys': ['年休假', '年假', '带薪休假', '休假'],
     'tags': ['带薪年休假'],
     'law_ids': ['职工带薪年休假条例'],
     'path': '未安排年休假可主张300%年休假工资报酬，向劳动监察投诉或仲裁',
     'evidence': ['累计工作年限证明（社保记录）', '未休年休假的考勤记录']},
    # ── 合同类 ──
    {'keys': ['合同', '未签', '不签合同', '书面合同', '二倍工资', '双倍工资'],
     'tags': ['未签劳动合同'],
     'law_ids': ['第十条', '第八十二条', '欠薪/劳动监察投诉路径'],
     'path': '主张未签书面劳动合同二倍工资差额，申请劳动仲裁（时效一年）',
     'evidence': ['入职时间证明', '工作证/工牌', '工资发放记录', '同事证言']},
    {'keys': ['试用期', '试用'],
     'tags': ['试用期'],
     'law_ids': ['第十九条', '第二十条'],
     'path': '试用期需签合同、工资不低于正式工资80%且不低于最低工资；试用期期限有法定上限',
     'evidence': ['劳动合同中的试用期条款', '试用期工资流水', '岗位最低档工资标准']},
    {'keys': ['押金', '保证金', '扣证件', '扣押身份证', '担保'],
     'tags': ['违法收取财物'],
     'law_ids': ['第九条'],
     'path': '向劳动监察投诉要求返还押金/证件；用人单位不得要求担保或以其他名义收取财物',
     'evidence': ['押金收据或转账记录', '被扣押证件的沟通记录']},
    {'keys': ['培训', '服务期', '违约金', '竞业', '保密协议'],
     'tags': ['服务期/竞业限制'],
     'law_ids': ['第二十二条', '第二十三条、第二十四条'],
     'path': '违约金不得超过培训费用未履行部分；竞业限制须按月支付补偿且不超过2年，否则可主张无效',
     'evidence': ['培训费用凭证', '竞业限制协议', '未收到补偿的银行流水']},
    # ── 社保公积金类 ──
    {'keys': ['社保', '五险一金', '不缴社保', '医保', '养老保险'],
     'tags': ['社会保险'],
     'law_ids': ['第五十八条', '第八十六条', '社保/公积金投诉路径'],
     'path': '2024-07后新欠费向参保地税务机关投诉（12366）；历史欠费找人社稽核',
     'evidence': ['社保缴费记录（掌上12333）', '劳动合同', '工资流水']},
    {'keys': ['公积金', '住房基金'],
     'tags': ['住房公积金'],
     'law_ids': ['住房公积金管理条例', '社保/公积金投诉路径'],
     'path': '向当地住房公积金管理中心投诉，逾期可申请法院强制执行',
     'evidence': ['公积金账户查询记录', '工资流水', '劳动合同']},
    # ── 解除终止类 ──
    {'keys': ['辞退', '开除', '解除', '裁员', '不要我了', '劝退', '逼我离职'],
     'tags': ['违法解除'],
     'law_ids': ['第三十六条、第三十九条、第四十条', '第四十八条、第八十七条', '第四十七条', '仲裁路径'],
     'path': '主张违法解除赔偿金（2N）或经济补偿（N），申请劳动仲裁',
     'evidence': ['解除通知（书面/微信）', '劳动合同', '工资流水', '工作年限证明']},
    {'keys': ['经济补偿', '赔偿金', '补偿金', 'N+1', '2N', '赔偿'],
     'tags': ['经济补偿'],
     'law_ids': ['第四十七条', '第四十八条、第八十七条'],
     'path': '按工作年限计算：每满一年一个月工资，违法解除双倍（2N）',
     'evidence': ['入职离职时间证明', '近12个月工资流水', '解除通知']},
    {'keys': ['离职证明', '退工单', '档案转移', '不给办离职'],
     'tags': ['离职手续'],
     'law_ids': ['第五十条'],
     'path': '用人单位应在解除/终止时出具证明并在15日内办理档案和社保转移；可向监察投诉',
     'evidence': ['离职申请记录', '未出具证明的沟通记录']},
    # ── 特殊保护类 ──
    {'keys': ['工伤', '受伤', '上班受伤', '职业病', '工厂受伤'],
     'tags': ['工伤赔偿'],
     'law_ids': ['工伤保险条例', '仲裁路径', '法援路径'],
     'path': '先申请工伤认定（人社局，单位30日内/个人1年内），再做劳动能力鉴定，主张工伤待遇',
     'evidence': ['事故现场照片/视频', '就医记录与诊断证明', '目击者证言', '劳动合同或事实劳动关系证明']},
    {'keys': ['产假', '怀孕', '孕期', '哺乳', '生育', '女职工', '宝妈'],
     'tags': ['女职工保护'],
     'law_ids': ['女职工劳动保护特别规定'],
     'path': '产假不少于98天；不得因怀孕生育哺乳降薪辞退。侵权可向监察投诉或仲裁',
     'evidence': ['医院诊断/生育证明', '劳动合同', '降薪或解除通知']},
    {'keys': ['童工', '未成年工', '不满16岁'],
     'tags': ['未成年工保护'],
     'law_ids': ['女职工劳动保护特别规定'],
     'path': '禁止招用未满16周岁未成年人；未成年工有特殊保护规定，可向劳动监察举报',
     'evidence': ['身份年龄证明', '用工记录']},
    # ── 刑事/程序类 ──
    {'keys': ['拒不支付', '老板跑路', '恶意欠薪', '逃匿', '转移财产'],
     'tags': ['拒不支付劳动报酬罪'],
     'law_ids': ['第二百七十六条之一'],
     'path': '经政府有关部门责令支付仍不支付、数额较大的可报警追究刑责（3年以下，严重3-7年）',
     'evidence': ['劳动监察责令支付文书', '欠薪金额明细', '老板逃匿的证据']},
    {'keys': ['仲裁', '申请仲裁', '劳动仲裁', '时效', '超过一年'],
     'tags': ['仲裁路径'],
     'law_ids': ['仲裁路径', '第二十七条'],
     'path': '向用人单位所在地或合同履行地仲裁委申请，时效一年；拖欠报酬存续期间不受一年限制',
     'evidence': ['仲裁申请书', '身份证明', '劳动关系证据', '争议事项证据清单']},
    {'keys': ['举证', '证据', '聊天记录', '录音', '转账记录', '考勤', '工牌'],
     'tags': ['证据指引'],
     'law_ids': ['证据指引', '第六条'],
     'path': '谁主张谁举证；用人单位掌握的证据不提供应承担不利后果',
     'evidence': ['微信聊天记录（保留原始载体）', '转账记录', '考勤', '工牌', '工资条']},
    {'keys': ['法律援助', '法援', '12348', '免费律师'],
     'tags': ['法律援助'],
     'law_ids': ['法援路径'],
     'path': '向当地司法局法律援助中心或12348热线申请，农民工讨薪/工伤通常绿色通道',
     'evidence': ['经济困难证明', '身份材料', '案件基本材料']},
    {'keys': ['劳动监察', '投诉', '举报', '人社局'],
     'tags': ['行政投诉'],
     'law_ids': ['欠薪/劳动监察投诉路径', '劳动保障监察条例'],
     'path': '向用人单位所在地或合同履行地劳动保障监察大队投诉；违法行为2年内未被发现不再查处',
     'evidence': ['投诉申请书', '身份材料', '劳动关系与违法事实证据']},
    {'keys': ['退休', '达到退休年龄', '超龄', '返聘'],
     'tags': ['退休年龄用工'],
     'law_ids': ['第四十四条', '仲裁路径'],
     'path': '达到法定退休年龄后用工关系认定存在地区差异，建议先咨询当地仲裁委或法律援助中心',
     'evidence': ['身份证年龄证明', '退休证', '用工协议']},
    {'keys': ['工时', '综合工时', '不定时工时', '上班时间'],
     'tags': ['工时制度'],
     'law_ids': ['第三十六条、第三十八条'],
     'path': '标准工时每日不超8小时、每周不超44小时、每周至少休息1日；特殊工时需经审批',
     'evidence': ['考勤记录', '排班表', '工时制度审批文件（如适用）']},
]


def _load_laws():
    try:
        with open(LAWS_JSON, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {'common': []}


def _find_laws(common, law_ids):
    """按法条编号/关键词在 common 中查找原文（不依赖数组下标）。"""
    found = []
    for lid in law_ids:
        for law in common:
            if lid in law and law not in found:
                found.append(law)
                break
    return found


def match(keywords, province=None, city=None, town=None):
    """根据关键词列表匹配相关法条、处理路径与证据要件。

    返回 {'hits':[{keyword, tags, laws, path, evidence}], 'laws':[去重法条],
          'area_laws':[...], 'evidence_checklist':[...]}
    """
    laws_data = _load_laws()
    common = laws_data.get('common', [])
    if isinstance(keywords, str):
        keywords = [keywords]

    hits = []
    law_set = set()
    evidence_set = []
    for kw in keywords:
        kw = str(kw).strip()
        if not kw:
            continue
        kw_hit = None
        kw_l = kw.lower()
        for rule in KEYWORD_RULES:
            # 匹配规则：规则词出现在输入中，或输入词出现在规则词中且输入词足够长(>=3字)
            # 避免"工资"误命中"最低工资"这类短词反向包含
            def _rule_hit():
                for k in rule['keys']:
                    kl = k.strip().lower()
                    if kl in kw_l:
                        return True
                    if len(kw_l) >= 3 and kw_l in kl:
                        return True
                return False
            if not _rule_hit():
                continue
            matched_laws = _find_laws(common, rule['law_ids'])
            for law in matched_laws:
                law_set.add(law)
            for ev in rule.get('evidence', []):
                if ev not in evidence_set:
                    evidence_set.append(ev)
            hit = {
                'keyword': kw,
                'tags': rule['tags'],
                'laws': matched_laws,
                'path': rule['path'],
                'evidence': rule.get('evidence', []),
            }
            if kw_hit is None:
                kw_hit = hit
                hits.append(hit)
            else:
                # 同一关键词命中多条规则：合并
                for t in rule['tags']:
                    if t not in kw_hit['tags']:
                        kw_hit['tags'].append(t)
                for l in matched_laws:
                    if l not in kw_hit['laws']:
                        kw_hit['laws'].append(l)
                kw_hit['path'] += '；' + rule['path']
        # 未命中任何规则时保留占位，提示用户
        if kw_hit is None:
            hits.append({'keyword': kw, 'tags': ['未匹配'], 'laws': [],
                         'path': '未匹配到法条，可在第①步查看完整法律依据或补充关键词', 'evidence': []})

    # 地区法条（省→市/区→镇/街道 三级回退合并）
    area_laws = []
    provinces = laws_data.get('provinces', {})
    if province and province in provinces:
        pdata = provinces[province]
        area_laws.extend(pdata.get('laws', []))
        if city and city in pdata.get('cities', {}):
            cdata = pdata['cities'][city]
            area_laws.extend(cdata.get('laws', []))
            if town and town in cdata.get('towns', {}):
                area_laws.extend(cdata['towns'][town].get('laws', []))

    return {
        'hits': hits,
        'laws': list(law_set),
        'area_laws': area_laws,
        'evidence_checklist': evidence_set,
    }
