import io
import unittest
import zipfile

from contract_review.parser import decode_document, extract_entities, split_clauses
from contract_review.rules import review_clauses, summarize
from contract_review.samples import CLEAN_CONTRACT, SAMPLE_1_V1, SAMPLE_1_V2, SAMPLE_2


def categories(text):
    return {f.category for f in review_clauses(split_clauses(text))}


class TestParser(unittest.TestCase):
    def test_split_by_article_headings(self):
        clauses = split_clauses(SAMPLE_1_V1)
        self.assertEqual(len(clauses), 8)  # 标题段 + 第一条~第七条
        self.assertIn("第一条", clauses[1].heading)

    def test_split_by_numbered_headings(self):
        clauses = split_clauses("1. 总则\n内容一。\n2.1 付款\n内容二。\n三、其他\n内容三。")
        self.assertEqual(len(clauses), 3)

    def test_split_paragraph_fallback(self):
        clauses = split_clauses("第一段内容。\n\n第二段内容。\n\n第三段内容。")
        self.assertEqual(len(clauses), 3)

    def test_empty_text(self):
        self.assertEqual(split_clauses("  \n "), [])

    def test_markdown_heading_cleaned(self):
        clauses = split_clauses("# 合同\n\n## 第一条 范围\n正文。")
        self.assertTrue(any("第一条" in c.heading for c in clauses))

    def test_docx_extraction(self):
        xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
               'wordprocessingml/2006/main"><w:body>'
               '<w:p><w:r><w:t>第一条 范围</w:t></w:r></w:p>'
               '<w:p><w:r><w:t>乙方提供服务。</w:t></w:r></w:p></w:body></w:document>')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", xml)
        text = decode_document(buf.getvalue(), "a.docx")
        self.assertIn("第一条 范围", text)
        self.assertIn("乙方提供服务", text)

    def test_unsupported_extension(self):
        with self.assertRaises(ValueError):
            decode_document(b"hello", "a.pdf")

    def test_extract_entities(self):
        entities = extract_entities("总价 30 万元，预付 50%，期限 2 年，签订于 2026年1月2日。")
        self.assertEqual(entities["max_amount_yuan"], 300000)
        self.assertIn(50.0, entities["percents"])
        self.assertEqual(entities["dates"], ["2026-01-02"])


class TestRules(unittest.TestCase):
    def test_sample1_planted_risks_detected(self):
        found = categories(SAMPLE_1_V1)
        for expected in ("vague_language", "payment_risk", "unilateral_right",
                         "excessive_penalty", "uncapped_liability", "missing_clause",
                         "auto_renewal", "term_anomaly", "ip_transfer",
                         "liability_imbalance"):
            self.assertIn(expected, found)

    def test_sample2_planted_risks_detected(self):
        found = categories(SAMPLE_2)
        for expected in ("vague_language", "payment_risk", "unilateral_right",
                         "excessive_penalty", "term_anomaly", "missing_clause"):
            self.assertIn(expected, found)

    def test_clean_contract_no_high_risks(self):
        findings = review_clauses(split_clauses(CLEAN_CONTRACT))
        self.assertFalse([f for f in findings if f.severity in ("high", "critical")])

    def test_revised_v2_fewer_risks_than_v1(self):
        v1 = review_clauses(split_clauses(SAMPLE_1_V1))
        v2 = review_clauses(split_clauses(SAMPLE_1_V2))
        self.assertLess(len(v2), len(v1))
        self.assertGreater(summarize(v2)["health_score"], summarize(v1)["health_score"])

    def test_excessive_penalty_severity(self):
        findings = review_clauses(split_clauses(
            "第一条 违约责任\n违约方支付合同总价 50% 的违约金。"))
        penalty = [f for f in findings if f.category == "excessive_penalty"]
        self.assertTrue(penalty and penalty[0].severity == "critical")

    def test_reasonable_penalty_not_flagged(self):
        findings = review_clauses(split_clauses(
            "第一条 违约责任\n违约金为合同总价的 5%。"))
        self.assertFalse([f for f in findings if f.category == "excessive_penalty"])

    def test_missing_clause_is_global(self):
        findings = review_clauses(split_clauses("第一条 内容\n提供服务。"))
        missing = [f for f in findings if f.category == "missing_clause"]
        self.assertTrue(missing)
        self.assertTrue(all(f.clause_idx is None for f in missing))

    def test_finding_has_evidence_and_suggestion(self):
        for f in review_clauses(split_clauses(SAMPLE_1_V1)):
            self.assertTrue(f.evidence and f.basis and f.suggestion)


if __name__ == "__main__":
    unittest.main()
