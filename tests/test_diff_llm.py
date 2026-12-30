import os
import unittest
from unittest.mock import patch

from contract_review.diffing import diff_clauses
from contract_review.llm import DeepSeekClient, MockLLM, get_reviewer, parse_llm_json
from contract_review.parser import split_clauses
from contract_review.samples import SAMPLE_1_V1, SAMPLE_1_V2


class TestDiff(unittest.TestCase):
    def test_sample_v1_to_v2(self):
        result = diff_clauses(split_clauses(SAMPLE_1_V1), split_clauses(SAMPLE_1_V2))
        self.assertGreaterEqual(result["summary"]["added"], 2)     # 保密/争议/不可抗力等
        self.assertGreaterEqual(result["summary"]["modified"], 3)
        self.assertEqual(sum(result["summary"].values()), len(result["entries"]))

    def test_identical_is_unchanged(self):
        clauses = split_clauses(SAMPLE_1_V1)
        result = diff_clauses(clauses, split_clauses(SAMPLE_1_V1))
        self.assertEqual(result["summary"]["modified"], 0)
        self.assertEqual(result["summary"]["added"], 0)

    def test_removed_clause(self):
        old = split_clauses("第一条 甲\n内容甲。\n第二条 乙\n完全不同的内容乙。")
        new = split_clauses("第一条 甲\n内容甲。")
        result = diff_clauses(old, new)
        self.assertEqual(result["summary"]["removed"], 1)

    def test_modified_has_segments(self):
        old = split_clauses("第一条 付款\n甲方预付 100% 价款。")
        new = split_clauses("第一条 付款\n甲方分期支付价款，验收后付清。")
        result = diff_clauses(old, new)
        modified = [e for e in result["entries"] if e["type"] == "modified"]
        self.assertTrue(modified and modified[0]["segments"])
        types = {s["type"] for s in modified[0]["segments"]}
        self.assertTrue(types & {"insert", "delete"})


class TestLLM(unittest.TestCase):
    def test_mock_llm_structured(self):
        findings = MockLLM().review(split_clauses(SAMPLE_1_V1))
        self.assertTrue(findings)
        for f in findings:
            self.assertEqual(f["source"], "mock_llm")
            self.assertIn(f["severity"], ("low", "medium", "high", "critical"))

    def test_parse_llm_json_with_fence(self):
        raw = '```json\n[{"category":"x","severity":"high","title":"t","clause_idx":2}]\n```'
        parsed = parse_llm_json(raw)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["clause_idx"], 2)

    def test_parse_llm_json_garbage(self):
        self.assertEqual(parse_llm_json("不是 JSON"), [])
        self.assertEqual(parse_llm_json('[{"severity":"weird","title":"t"}]')[0]["severity"], "medium")

    def test_no_key_falls_back_to_mock(self):
        with patch.dict(os.environ, {}, clear=True):
            reviewer, is_real = get_reviewer(prefer_llm=True)
            self.assertFalse(is_real)
            self.assertIsInstance(reviewer, MockLLM)

    def test_deepseek_client_requires_key(self):
        client = DeepSeekClient(api_key="")
        self.assertFalse(client.configured)
        with self.assertRaises(RuntimeError):
            client.review(split_clauses(SAMPLE_1_V1))

    def test_deepseek_defaults(self):
        with patch.dict(os.environ, {}, clear=True):
            client = DeepSeekClient(api_key="placeholder")
            self.assertEqual(client.model, "deepseek-flash")


if __name__ == "__main__":
    unittest.main()
