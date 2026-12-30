"""规则引擎小样本评测：示例合同故意埋入的风险类别检出率 + 干净合同误报。

样本极小（2 份埋点合同 + 1 份对照），结果仅用于回归检查，不代表真实合同表现。
运行：python3 eval/run_eval.py（写入 eval/results.json 并打印）
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contract_review.parser import split_clauses
from contract_review.rules import review_clauses, summarize
from contract_review.samples import CLEAN_CONTRACT, GROUND_TRUTH, SAMPLE_1_V1, SAMPLE_1_V2, SAMPLE_2

CASES = {"sample_1_v1": SAMPLE_1_V1, "sample_2": SAMPLE_2, "clean": CLEAN_CONTRACT}


def main():
    results = {"note": "小样本评测（2 份虚构埋点合同 + 1 份干净对照），仅作回归检查，不代表真实表现",
               "cases": {}}
    total_expected = total_detected = 0
    for name, text in CASES.items():
        findings = review_clauses(split_clauses(text))
        found = {f.category for f in findings}
        expected = GROUND_TRUTH[name]
        detected = expected & found
        total_expected += len(expected)
        total_detected += len(detected)
        results["cases"][name] = {
            "expected_categories": sorted(expected),
            "detected_categories": sorted(detected),
            "missed_categories": sorted(expected - found),
            "extra_categories": sorted(found - expected),
            "findings_total": len(findings),
            "high_or_critical": sum(1 for f in findings if f.severity in ("high", "critical")),
            "health_score": summarize(findings)["health_score"],
        }
    # v2 修订版应比 v1 风险少、健康分高
    v1 = review_clauses(split_clauses(SAMPLE_1_V1))
    v2 = review_clauses(split_clauses(SAMPLE_1_V2))
    results["revision_improvement"] = {
        "v1_findings": len(v1), "v2_findings": len(v2),
        "v1_health": summarize(v1)["health_score"], "v2_health": summarize(v2)["health_score"],
    }
    results["planted_category_recall"] = (
        round(total_detected / total_expected, 3) if total_expected else None)
    out = Path(__file__).parent / "results.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
