"""审查报告导出：Markdown / HTML（风险汇总、条款清单、批注、审计摘要）。"""
from __future__ import annotations

import html

from .rules import summarize

_SEV_LABEL = {"critical": "严重", "high": "高", "medium": "中", "low": "低"}
_STATUS_LABEL = {"open": "待处理", "confirmed": "已确认", "dismissed": "已驳回",
                 "resolved": "已解决"}


def _summary_lines(detail: dict):
    risks = detail["risks"]
    stats = summarize(risks)
    return stats


def render_markdown(detail: dict) -> str:
    contract, stats = detail["contract"], _summary_lines(detail)
    lines = [
        f"# 合同审查报告：{contract['title']}",
        "",
        "> 个人项目演示报告，示例合同为虚构内容；本报告为辅助审查结果，不构成法律意见。",
        "",
        f"- 合同类型：{contract.get('contract_type') or '未填写'}",
        f"- 甲方：{contract.get('party_a') or '未填写'} / 乙方：{contract.get('party_b') or '未填写'}",
        f"- 当前版本：v{detail['version']['version_no']}（{detail['version'].get('label') or ''}）",
        f"- 健康分（启发式）：{stats['health_score']}/100",
        f"- 风险总数：{stats['total']}（严重 {stats['by_severity']['critical']} / "
        f"高 {stats['by_severity']['high']} / 中 {stats['by_severity']['medium']} / "
        f"低 {stats['by_severity']['low']}）",
        "",
        "## 风险清单",
        "",
        "| 等级 | 类别 | 条款 | 标题 | 状态 | 来源 |",
        "|---|---|---|---|---|---|",
    ]
    for r in detail["risks"]:
        clause = f"第{r['clause_idx']}条" if r.get("clause_idx") else "全文"
        lines.append(f"| {_SEV_LABEL.get(r['severity'], r['severity'])} | {r['category']} | "
                     f"{clause} | {r['title']} | {_STATUS_LABEL.get(r['status'], r['status'])} | {r['source']} |")
    lines += ["", "## 风险详情", ""]
    for r in detail["risks"]:
        lines += [f"### [{_SEV_LABEL.get(r['severity'], r['severity'])}] {r['title']}",
                  f"- 证据：{r.get('evidence') or '—'}",
                  f"- 依据：{r.get('basis') or '—'}",
                  f"- 建议：{r.get('suggestion') or '—'}", ""]
    lines += ["## 条款清单", ""]
    for c in detail["clauses"]:
        lines.append(f"{c['idx']}. {c['heading']}")
    lines += ["", "## 批注", ""]
    if detail["annotations"]:
        for a in detail["annotations"]:
            where = f"条款{a['clause_idx']}" if a.get("clause_idx") else "全文"
            reply = "（回复）" if a.get("parent_id") else ""
            lines.append(f"- [{where}]{reply} {a['author']}（{a['role']}）：{a['body']} "
                         f"[{_STATUS_LABEL.get(a['status'], a['status'])}]")
    else:
        lines.append("- 无批注")
    lines += ["", "## 审计日志（最近）", ""]
    for entry in detail.get("audit", [])[:20]:
        lines.append(f"- {entry['created_at']} {entry['actor']}（{entry['role']}）"
                     f" {entry['action']} {entry.get('detail') or ''}")
    return "\n".join(lines) + "\n"


def render_html(detail: dict) -> str:
    contract, stats = detail["contract"], _summary_lines(detail)
    esc = html.escape
    risk_rows = "".join(
        f"<tr><td>{esc(_SEV_LABEL.get(r['severity'], r['severity']))}</td>"
        f"<td>{esc(r['category'])}</td><td>{esc(r['title'])}</td>"
        f"<td>{esc(r.get('evidence') or '')}</td>"
        f"<td>{esc(r.get('suggestion') or '')}</td>"
        f"<td>{esc(_STATUS_LABEL.get(r['status'], r['status']))}</td></tr>"
        for r in detail["risks"])
    clause_items = "".join(f"<li>{esc(c['heading'])}</li>" for c in detail["clauses"])
    annotation_items = "".join(
        f"<li>{esc(a['author'])}：{esc(a['body'])}"
        f"（{_STATUS_LABEL.get(a['status'], a['status'])}）</li>"
        for a in detail["annotations"]) or "<li>无批注</li>"
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>合同审查报告：{esc(contract['title'])}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;line-height:1.6}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:.4rem;text-align:left}}
.notice{{background:#fff8e1;padding:.6rem 1rem;border-radius:6px}}</style></head>
<body><h1>合同审查报告：{esc(contract['title'])}</h1>
<p class="notice">个人项目演示报告，示例合同为虚构内容；辅助审查结果，不构成法律意见。</p>
<p>健康分（启发式）：{stats['health_score']}/100 · 风险总数：{stats['total']}
（严重 {stats['by_severity']['critical']} / 高 {stats['by_severity']['high']} /
中 {stats['by_severity']['medium']} / 低 {stats['by_severity']['low']}）</p>
<h2>风险清单</h2>
<table><tr><th>等级</th><th>类别</th><th>标题</th><th>证据</th><th>建议</th><th>状态</th></tr>
{risk_rows}</table>
<h2>条款清单</h2><ol>{clause_items}</ol>
<h2>批注</h2><ul>{annotation_items}</ul>
</body></html>
"""
