"""文档解析与条款切分：txt/md 必做，docx 用标准库 zipfile+xml。"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, asdict
from xml.etree import ElementTree as ET

_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?"
    r"(第[一二三四五六七八九十百零\d]+[条章节款]"
    r"|[一二三四五六七八九十]+、"
    r"|（[一二三四五六七八九十\d]+）"
    r"|\d+(?:\.\d+){0,2}[.、．]\s*"
    r"|Article\s+\d+)"
    r"\s*(.*)$",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(r"(?:人民币|￥|¥)?\s*([\d,]+(?:\.\d+)?)\s*(万元|元)")
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(年|个月|月|天|日)")


@dataclass
class Clause:
    idx: int
    heading: str
    text: str
    start_offset: int = 0
    end_offset: int = 0

    def to_dict(self):
        return asdict(self)


def extract_docx_text(data: bytes) -> str:
    """从 .docx（zip）中抽取 word/document.xml 的段落文本。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("不是有效的 docx 文件（zip 结构损坏）") from exc
    try:
        xml_bytes = zf.read("word/document.xml")
    except KeyError as exc:
        raise ValueError("docx 缺少 word/document.xml") from exc
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for para in root.iter(f"{{{ns['w']}}}p"):
        texts = [node.text or "" for node in para.iter(f"{{{ns['w']}}}t")]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    if not paragraphs:
        raise ValueError("docx 中未提取到文本")
    return "\n".join(paragraphs)


def decode_document(data: bytes, filename: str = "") -> str:
    name = (filename or "").lower()
    if name.endswith(".docx"):
        return extract_docx_text(data)
    if name and not name.endswith((".txt", ".md", ".markdown")):
        raise ValueError(f"不支持的文件类型：{filename}（支持 txt/md/docx）")
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法解码文档（尝试 utf-8/gb18030 均失败）")


def _clean_line(line: str) -> str:
    line = re.sub(r"^\s*#{1,6}\s*", "", line)          # markdown 标题
    line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)        # 粗体
    return line.rstrip()


def split_clauses(text: str) -> list[Clause]:
    """按 第X条 / 一、 / 1.1 等编号切分；无编号时按段落切分。"""
    if not text or not text.strip():
        return []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # 计算每行在原文中的偏移，便于高亮定位
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1

    clauses: list[Clause] = []
    current_heading, current_lines, current_start = None, [], 0

    def flush(end_offset: int):
        body = "\n".join(current_lines).strip()
        if not body and not current_heading:
            return
        heading = current_heading or (body.split("\n")[0][:40] if body else "未命名条款")
        full = (heading + "\n" + body).strip() if current_heading and body and not body.startswith(heading) else (body or heading)
        clauses.append(Clause(len(clauses) + 1, heading.strip(), full, current_start, end_offset))

    for i, raw in enumerate(lines):
        line = _clean_line(raw)
        match = _HEADING_RE.match(line)
        # 编号行且较短、或以 第X条 开头，视为新条款起点
        is_heading = bool(match) and (line.strip().startswith("第") or len(line.strip()) <= 80)
        if is_heading and (current_lines or current_heading):
            flush(offsets[i])
            current_lines = []
        if is_heading:
            current_heading = line.strip()
            current_start = offsets[i]
            # 标题行后同行正文也保留在 text 中（flush 时拼接），这里不重复加行
            current_lines = []
        elif line.strip():
            if current_heading is None and not current_lines:
                current_start = offsets[i]
            current_lines.append(line.strip())
        elif current_lines:
            current_lines.append("")  # 段落间隔
    flush(len(text))

    if len(clauses) <= 1:
        # 无编号结构：退回段落切分
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        if len(paragraphs) > 1:
            return [Clause(i + 1, p.split("\n")[0][:40], p) for i, p in enumerate(paragraphs)]
    return clauses


def extract_entities(text: str) -> dict:
    """抽取金额、百分比、日期、期限，供规则引擎与报告使用。"""
    amounts = []
    for value, unit in _AMOUNT_RE.findall(text or ""):
        num = float(value.replace(",", ""))
        amounts.append(num * 10000 if unit == "万元" else num)
    return {
        "amounts_yuan": amounts,
        "max_amount_yuan": max(amounts) if amounts else None,
        "percents": [float(p) for p in _PERCENT_RE.findall(text or "")],
        "dates": [f"{y}-{int(m):02d}-{int(d):02d}" for y, m, d in _DATE_RE.findall(text or "")],
        "durations": [{"value": float(v), "unit": u} for v, u in _DURATION_RE.findall(text or "")],
    }
