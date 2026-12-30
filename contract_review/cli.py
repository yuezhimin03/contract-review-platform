"""命令行：离线审查一份合同文件并输出 Markdown 报告（无需启动服务）。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .parser import decode_document, split_clauses
from .rules import review_clauses, summarize


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AI 合同审查（个人项目，辅助审查非法律意见）")
    parser.add_argument("file", help="合同文件路径（txt/md/docx）")
    parser.add_argument("--format", choices=("md", "summary"), default="summary")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        print(f"文件不存在：{path}", file=sys.stderr)
        return 2
    text = decode_document(path.read_bytes(), path.name)
    clauses = split_clauses(text)
    findings = review_clauses(clauses)
    stats = summarize(findings)
    print(f"文件：{path.name}，条款 {len(clauses)} 条，风险 {stats['total']} 项，"
          f"健康分 {stats['health_score']}/100")
    for f in findings:
        where = f"条款{f.clause_idx}" if f.clause_idx else "全文"
        print(f"- [{f.severity}] ({where}/{f.category}) {f.title}")
        if args.format == "md":
            print(f"  证据：{f.evidence}\n  建议：{f.suggestion}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
