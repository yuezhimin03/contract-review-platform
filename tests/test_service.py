import unittest

from contract_review.samples import SAMPLE_1_V1, SAMPLE_1_V2
from contract_review.service import ContractService, NotFoundError, can, extract_mentions
from contract_review.store import Store


def make_service():
    return ContractService(Store(":memory:"))


class TestPermissions(unittest.TestCase):
    def test_permission_matrix(self):
        self.assertTrue(can("viewer", "read"))
        self.assertFalse(can("viewer", "annotate"))
        self.assertTrue(can("reviewer", "annotate"))
        self.assertFalse(can("reviewer", "delete"))
        self.assertTrue(can("owner", "delete"))
        self.assertFalse(can("nobody", "read"))

    def test_viewer_cannot_create(self):
        svc = make_service()
        with self.assertRaises(PermissionError):
            svc.create_contract("v", "viewer", "标题", SAMPLE_1_V1)

    def test_unknown_role_rejected(self):
        svc = make_service()
        with self.assertRaises(PermissionError):
            svc.list_contracts("admin")


class TestServiceFlow(unittest.TestCase):
    def setUp(self):
        self.svc = make_service()
        self.detail = self.svc.create_contract("owner1", "owner", "测试合同（虚构）", SAMPLE_1_V1)
        self.cid = self.detail["contract"]["id"]

    def test_create_runs_review(self):
        self.assertTrue(self.detail["risks"])
        self.assertTrue(self.detail["clauses"])
        self.assertIn("health_score", self.detail["summary"])

    def test_add_version_and_diff(self):
        detail = self.svc.add_version(self.cid, "rev1", "reviewer", SAMPLE_1_V2, "v2")
        self.assertEqual(detail["version"]["version_no"], 2)
        versions = detail["versions"]
        diff = self.svc.diff_versions(self.cid, "viewer", versions[0]["id"], versions[1]["id"])
        self.assertGreaterEqual(diff["summary"]["added"], 2)

    def test_risk_confirm_dismiss_reseverity(self):
        risk = self.detail["risks"][0]
        updated = self.svc.review_risk(risk["id"], "rev1", "reviewer", "confirm")
        self.assertEqual(updated["status"], "confirmed")
        updated = self.svc.review_risk(risk["id"], "rev1", "reviewer", "set_severity", "low")
        self.assertEqual(updated["severity"], "low")
        with self.assertRaises(ValueError):
            self.svc.review_risk(risk["id"], "rev1", "reviewer", "bogus")

    def test_viewer_cannot_review_risk(self):
        risk = self.detail["risks"][0]
        with self.assertRaises(PermissionError):
            self.svc.review_risk(risk["id"], "v", "viewer", "confirm")

    def test_annotation_reply_mention_resolve(self):
        ann = self.svc.add_annotation(self.cid, "rev1", "reviewer",
                                      "请 @owner1 确认违约金比例", clause_idx=6)
        self.assertEqual(ann["mentions"], ["owner1"])
        reply = self.svc.add_annotation(self.cid, "owner1", "owner", "已确认，下调中",
                                        parent_id=ann["id"])
        self.assertEqual(reply["clause_idx"], 6)  # 回复继承父批注条款
        resolved = self.svc.set_annotation_status(ann["id"], "rev1", "reviewer", "resolved")
        self.assertEqual(resolved["status"], "resolved")

    def test_annotation_bad_clause(self):
        with self.assertRaises(ValueError):
            self.svc.add_annotation(self.cid, "rev1", "reviewer", "x", clause_idx=999)

    def test_extract_mentions(self):
        self.assertEqual(extract_mentions("@张三 请看 @rev1"), ["张三", "rev1"])

    def test_report_export_md_and_html(self):
        md, ctype = self.svc.export_report(self.cid, "rev1", "reviewer", "md")
        self.assertIn("合同审查报告", md)
        self.assertIn("不构成法律意见", md)
        html_text, _ = self.svc.export_report(self.cid, "rev1", "reviewer", "html")
        self.assertIn("<table>", html_text)
        with self.assertRaises(PermissionError):
            self.svc.export_report(self.cid, "v", "viewer", "md")

    def test_audit_log_recorded(self):
        actions = {a["action"] for a in self.svc.get_detail(self.cid)["audit"]}
        self.assertTrue({"create_contract", "add_version", "run_review"} <= actions)

    def test_delete_requires_owner(self):
        with self.assertRaises(PermissionError):
            self.svc.delete_contract(self.cid, "rev1", "reviewer")
        self.svc.delete_contract(self.cid, "owner1", "owner")
        with self.assertRaises(NotFoundError):
            self.svc.get_detail(self.cid)

    def test_seed_samples_idempotent(self):
        svc = make_service()
        self.assertEqual(svc.seed_samples(), 2)
        self.assertEqual(svc.seed_samples(), 0)
        contracts = svc.list_contracts("viewer")
        self.assertEqual(len(contracts), 2)
        first = svc.get_detail(contracts[-1]["id"])
        self.assertTrue(first["annotations"])  # 演示批注


if __name__ == "__main__":
    unittest.main()
