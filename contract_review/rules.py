"""规则引擎：可解释的风险标注（等级 + 证据 + 依据 + 建议）。

规则是启发式检查，不构成法律意见；每条命中都给出 evidence 原文片段，
方便人工确认/驳回。严重程度：low < medium < high < critical。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

SEVERITIES = ["low", "medium", "high", "critical"]

# 必备条款主题：(主题, 关键词组, 缺失时等级, 建议)
REQUIRED_TOPICS = [
    ("违约责任", ["违约责任", "违约金", "赔偿责任"], "high", "补充违约情形、违约金计算方式与赔偿范围。"),
    ("争议解决", ["争议解决", "仲裁", "诉讼", "管辖法院", "人民法院"], "high", "明确争议解决方式与管辖地，避免维权成本不确定。"),
    ("保密义务", ["保密"], "medium", "补充保密范围、期限与泄密责任。"),
    ("解除与终止", ["解除", "终止"], "medium", "明确解除/终止条件、通知期与善后处理。"),
    ("付款与价款", ["付款", "价款", "费用", "租金", "报酬"], "medium", "明确金额、付款节点、发票与逾期处理。"),
    ("交付与验收", ["交付", "验收", "交货"], "medium", "明确交付标准、验收期限与不合格处理。"),
    ("不可抗力", ["不可抗力"], "low", "补充不可抗力的通知、减损与解除安排。"),
]

_VAGUE = ["视情况", "尽快", "原则上", "适当", "合理期限", "另行协商", "有关部门", "等等", "及时处理", "酌情"]
_UNILATERAL = ["单方解除", "单方调整", "单方变更", "有权单方", "无需通知", "无须通知", "最终解释权",
               "任意解除", "单方面", "随时解除", "随时终止"]
_EXEMPTION = ["不承担任何责任", "不承担任何赔偿", "免除一切责任", "概不负责", "不负任何责任"]
_UNCAPPED = ["赔偿无上限", "无上限赔偿", "全部损失", "一切损失", "无限责任"]


@dataclass
class RiskFinding:
    category: str
    severity: str
    title: str
    evidence: str
    basis: str
    suggestion: str
    clause_idx: int | None = None
    source: str = "rule"

    def to_dict(self):
        return asdict(self)


def _snippet(text: str, keyword: str, width: int = 60) -> str:
    i = text.find(keyword)
    if i < 0:
        return text[:width]
    start, end = max(0, i - 25), min(len(text), i + len(keyword) + 35)
    return ("…" if start else "") + text[start:end].replace("\n", " ") + ("…" if end < len(text) else "")


def _penalty_percent(clause_text: str) -> float | None:
    """提取与违约金/滞纳金相邻的百分比（同一句内）。"""
    best = None
    for sentence in re.split(r"[。；;\n]", clause_text):
        if any(k in sentence for k in ("违约金", "滞纳金", "罚金")):
            for pct in re.findall(r"(\d+(?:\.\d+)?)\s*%", sentence):
                best = max(best or 0, float(pct))
    return best


_CN_NUM = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _parse_number(token: str) -> float:
    if token in _CN_NUM:
        return float(_CN_NUM[token])
    if token.startswith("十") and len(token) == 2:  # 十一~十九
        return 10 + _CN_NUM.get(token[1], 0)
    return float(token)


def _daily_rate_per_mille(clause_text: str) -> float | None:
    num = r"([\d.]+|[零一二三四五六七八九十]{1,3})"
    m = re.search(rf"(?:每日|每天|按日|日)[^。；]{{0,12}}千分之{num}", clause_text)
    if m:
        return _parse_number(m.group(1))
    m = re.search(rf"千分之{num}[^。；]{{0,8}}(?:每日|每天|按日)", clause_text)
    return _parse_number(m.group(1)) if m else None


def review_clauses(clauses) -> list[RiskFinding]:
    """clauses: 含 .idx/.heading/.text 的对象列表。"""
    findings: list[RiskFinding] = []
    full_text = "\n".join(c.text for c in clauses)

    # 1) 缺失必备条款（全文级）
    for topic, keywords, severity, suggestion in REQUIRED_TOPICS:
        if not any(k in full_text for k in keywords):
            findings.append(RiskFinding(
                "missing_clause", severity, f"缺失必备条款：{topic}",
                f"全文未检出「{'/'.join(keywords)}」相关表述",
                f"必备主题清单要求合同包含{topic}约定，缺失会使权利义务不确定。",
                suggestion, None))

    for clause in clauses:
        text = clause.text
        # 2) 模糊表述
        vague_hits = [w for w in _VAGUE if w in text]
        if vague_hits:
            findings.append(RiskFinding(
                "vague_language", "medium" if len(vague_hits) >= 2 else "low",
                f"模糊表述：{'、'.join(vague_hits[:3])}",
                _snippet(text, vague_hits[0]),
                "模糊措辞缺少可量化标准，履约与验收时易产生争议。",
                "改为明确期限/数量/标准，如「5 个工作日内」「按附件清单」。",
                clause.idx))
        # 3) 单方权利
        for kw in _UNILATERAL:
            if kw in text:
                findings.append(RiskFinding(
                    "unilateral_right", "high", f"单方权利条款：{kw}",
                    _snippet(text, kw),
                    "一方可单方变更/解除且缺少通知与补偿约束，权利义务不对等。",
                    "增加提前通知期、对等解除权与已履行部分的结算/补偿。",
                    clause.idx))
                break
        # 4) 免责/责任失衡
        for kw in _EXEMPTION:
            if kw in text:
                findings.append(RiskFinding(
                    "liability_imbalance", "high", f"责任失衡：{kw}",
                    _snippet(text, kw),
                    "一方被完全免责而另一方承担风险，条款可能被认定显失公平。",
                    "按过错划分责任，保留故意/重大过失不可免责的底线。",
                    clause.idx))
                break
        # 5) 赔偿无上限
        for kw in _UNCAPPED:
            if kw in text:
                findings.append(RiskFinding(
                    "uncapped_liability", "high", f"赔偿范围无上限：{kw}",
                    _snippet(text, kw),
                    "赔偿未设上限且未限定可预见损失，敞口不可控。",
                    "设置赔偿上限（如合同总价的约定比例）并排除间接损失。",
                    clause.idx))
                break
        # 6) 违约金过高
        pct = _penalty_percent(text)
        if pct is not None and pct > 20:
            findings.append(RiskFinding(
                "excessive_penalty", "critical" if pct > 30 else "high",
                f"违约金比例过高：{pct:g}%",
                _snippet(text, "违约金") if "违约金" in text else _snippet(text, "滞纳金"),
                "违约金超过合同金额 20% 通常明显高于实际损失预期，"
                "司法实践中过高部分可能被调减，且签约方现金流风险大。",
                "结合实际损失预期下调至合理比例，并约定调减/封顶机制。",
                clause.idx))
        daily = _daily_rate_per_mille(text)
        if daily is not None and daily >= 1:
            annual = daily / 1000 * 365 * 100
            findings.append(RiskFinding(
                "excessive_penalty", "critical" if daily >= 5 else "high",
                f"日滞纳金过高：千分之{daily:g}/日（年化约 {annual:.0f}%）",
                _snippet(text, "千分之"),
                "按日计收的滞纳金年化后远超常规资金成本，易滚雪球。",
                "降低日费率并设置累计上限。",
                clause.idx))
        # 7) 预付比例过高
        m = re.search(r"预付(?:款)?[^。；]{0,16}?(\d+(?:\.\d+)?)\s*%", text)
        if m and float(m.group(1)) >= 80:
            findings.append(RiskFinding(
                "payment_risk", "high", f"预付比例过高：{float(m.group(1)):g}%",
                _snippet(text, "预付"),
                "交付/验收前支付绝大部分价款，买方失去履约制衡手段。",
                "改为分期付款并与里程碑/验收挂钩，保留尾款。",
                clause.idx))
        # 8) 付款期限异常长
        m = re.search(r"(?:付款|支付)[^。；]{0,20}?(\d+)\s*天(?:内|后)", text)
        if m and int(m.group(1)) > 180:
            findings.append(RiskFinding(
                "payment_risk", "medium", f"付款期限过长：{m.group(1)} 天",
                _snippet(text, "付款"),
                "账期超过 180 天显著占用收款方现金流。",
                "缩短账期或增加逾期利息与暂停履行权。",
                clause.idx))
        # 9) 自动续期无通知
        if "自动续" in text and not any(k in text for k in ("提前", "通知", "异议")):
            findings.append(RiskFinding(
                "auto_renewal", "medium", "自动续期且无异议/通知机制",
                _snippet(text, "自动续"),
                "到期自动续期且未约定提前通知或异议期，易被动续约。",
                "增加到期前提醒与异议期，异议期内可无责不续。",
                clause.idx))
        # 10) 期限异常
        for value, unit in re.findall(r"(?:期限|有效期|租期)[^。；]{0,10}?(\d+(?:\.\d+)?)\s*(年)", text):
            if float(value) > 10:
                findings.append(RiskFinding(
                    "term_anomaly", "medium", f"合同期限异常长：{float(value):g} 年",
                    _snippet(text, "期限") if "期限" in text else _snippet(text, "有效期"),
                    "超长固定期限锁定价格与合作关系，缺少调整/退出机制时风险高。",
                    "缩短首期或加入价格调整与中途退出条款。",
                    clause.idx))
        if "永久" in text and any(k in text for k in ("授权", "使用", "转让")):
            findings.append(RiskFinding(
                "term_anomaly", "medium", "永久授权/转让表述",
                _snippet(text, "永久"),
                "永久性权利让渡不可逆，应确认范围与对价是否匹配。",
                "限定授权范围、地域与期限，或明确对价构成。",
                clause.idx))
        # 11) 知识产权一揽子转让
        if "知识产权" in text and any(k in text for k in ("全部归", "均归", "放弃", "无偿转让")):
            findings.append(RiskFinding(
                "ip_transfer", "medium", "知识产权一揽子归属/放弃",
                _snippet(text, "知识产权"),
                "未区分背景知识产权与项目成果即全部转让，可能波及既有资产。",
                "区分背景 IP 与交付成果，明确许可回授与署名安排。",
                clause.idx))
        # 12) 押金/保证金不退
        if any(k in text for k in ("押金", "保证金")) and any(k in text for k in ("不予退还", "不退", "没收")):
            findings.append(RiskFinding(
                "payment_risk", "high", "押金/保证金不退条款",
                _snippet(text, "押金") if "押金" in text else _snippet(text, "保证金"),
                "不区分违约程度一律没收押金，比例失衡。",
                "按实际损失抵扣并约定退还期限与明细。",
                clause.idx))
        # 13) 单方管辖
        if "甲方所在地" in text and any(k in text for k in ("法院", "管辖", "诉讼")):
            findings.append(RiskFinding(
                "jurisdiction", "low", "约定甲方所在地管辖",
                _snippet(text, "甲方所在地"),
                "管辖地单方倾斜会增加另一方维权成本。",
                "协商为被告所在地或合同履行地等中立管辖。",
                clause.idx))

    # 去重（同条款同类别同标题只留一条），按严重程度排序
    seen, unique = set(), []
    for f in findings:
        key = (f.clause_idx, f.category, f.title)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    unique.sort(key=lambda f: -SEVERITIES.index(f.severity))
    return unique


def summarize(findings) -> dict:
    by_severity = {s: 0 for s in SEVERITIES}
    by_category: dict[str, int] = {}
    for f in findings:
        sev = f["severity"] if isinstance(f, dict) else f.severity
        cat = f["category"] if isinstance(f, dict) else f.category
        by_severity[sev] = by_severity.get(sev, 0) + 1
        by_category[cat] = by_category.get(cat, 0) + 1
    score = round(max(0, 100 - by_severity["critical"] * 12 - by_severity["high"] * 6
                      - by_severity["medium"] * 2 - by_severity["low"] * 0.5))
    return {"total": len(findings), "by_severity": by_severity,
            "by_category": by_category, "health_score": score}
