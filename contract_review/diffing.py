"""条款级版本 diff：贪心最佳匹配对齐 + difflib 词级差异片段。"""
from __future__ import annotations

import difflib
import re


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _word_segments(old: str, new: str) -> list[dict]:
    """按字符级 opcodes 生成 delete/insert/equal 片段（中文无空格分词）。"""
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    segments = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            segments.append({"type": "equal", "text": old[i1:i2]})
        if tag in ("delete", "replace") and old[i1:i2]:
            segments.append({"type": "delete", "text": old[i1:i2]})
        if tag in ("insert", "replace") and new[j1:j2]:
            segments.append({"type": "insert", "text": new[j1:j2]})
    return segments


def diff_clauses(old_clauses, new_clauses, threshold: float = 0.45) -> dict:
    """old/new: 含 idx/heading/text 的对象或 dict。返回分类结果与汇总。"""
    def get(c, key):
        return c[key] if isinstance(c, dict) else getattr(c, key)

    unmatched_new = list(range(len(new_clauses)))
    entries = []
    for old in old_clauses:
        best_j, best_ratio = None, 0.0
        for j in unmatched_new:
            ratio = difflib.SequenceMatcher(
                None, _normalize(get(old, "text")),
                _normalize(get(new_clauses[j], "text")), autojunk=False).ratio()
            # 标题相同给予加成，处理正文大改但条款同一的情形
            if get(old, "heading") == get(new_clauses[j], "heading"):
                ratio = min(1.0, ratio + 0.15)
            if ratio > best_ratio:
                best_j, best_ratio = j, ratio
        if best_j is None or best_ratio < threshold:
            entries.append({"type": "removed", "old_idx": get(old, "idx"), "new_idx": None,
                            "heading": get(old, "heading"), "similarity": 0.0,
                            "old_text": get(old, "text"), "new_text": "", "segments": []})
            continue
        unmatched_new.remove(best_j)
        new = new_clauses[best_j]
        same = _normalize(get(old, "text")) == _normalize(get(new, "text"))
        entries.append({
            "type": "unchanged" if same else "modified",
            "old_idx": get(old, "idx"), "new_idx": get(new, "idx"),
            "heading": get(new, "heading"), "similarity": round(best_ratio, 3),
            "old_text": get(old, "text"), "new_text": get(new, "text"),
            "segments": [] if same else _word_segments(get(old, "text"), get(new, "text")),
        })
    for j in unmatched_new:
        new = new_clauses[j]
        entries.append({"type": "added", "old_idx": None, "new_idx": get(new, "idx"),
                        "heading": get(new, "heading"), "similarity": 0.0,
                        "old_text": "", "new_text": get(new, "text"), "segments": []})
    summary = {t: sum(1 for e in entries if e["type"] == t)
               for t in ("added", "removed", "modified", "unchanged")}
    return {"entries": entries, "summary": summary}
