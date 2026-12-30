"""HTTP 端到端测试：真实启动标准库服务器，走完整审查协作流程。"""
import json
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

from contract_review.samples import SAMPLE_1_V1, SAMPLE_1_V2
from contract_review.server import create_server


class TestServerE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server("127.0.0.1", 0, db_path=":memory:", seed=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def call(self, method, path, body=None, role="owner", user="demo-owner", raw=None):
        data = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
            headers={"X-User": user, "X-Role": role, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = resp.read().decode()
                return resp.status, json.loads(payload) if payload.startswith(("{", "[")) else payload
        except urllib.error.HTTPError as exc:
            payload = exc.read().decode()
            try:
                return exc.code, json.loads(payload)
            except json.JSONDecodeError:
                return exc.code, payload

    def test_health_and_seeded_list(self):
        status, health = self.call("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertIn(health["llm_mode"], ("mock", "deepseek"))
        status, data = self.call("GET", "/api/contracts", role="viewer")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["contracts"]), 2)

    def test_static_frontend_served(self):
        status, body = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("合同审查", body)

    def test_full_flow_create_annotate_diff_report(self):
        status, detail = self.call("POST", "/api/contracts",
                                   {"title": "E2E合同（虚构）", "text": SAMPLE_1_V1})
        self.assertEqual(status, 201)
        cid = detail["contract"]["id"]
        self.assertTrue(detail["risks"])

        status, ann = self.call("POST", f"/api/contracts/{cid}/annotations",
                                {"body": "请 @demo-owner 复核", "clause_idx": 6},
                                role="reviewer", user="demo-reviewer")
        self.assertEqual(status, 201)
        self.assertEqual(ann["mentions"], ["demo-owner"])

        risk_id = detail["risks"][0]["id"]
        status, risk = self.call("POST", f"/api/risks/{risk_id}/review",
                                 {"action": "dismiss"}, role="reviewer")
        self.assertEqual(risk["status"], "dismissed")

        status, detail2 = self.call("POST", f"/api/contracts/{cid}/versions",
                                    {"text": SAMPLE_1_V2, "label": "v2"}, role="reviewer")
        self.assertEqual(status, 201)
        versions = detail2["versions"]
        status, diff = self.call(
            "GET", f"/api/contracts/{cid}/diff?from={versions[0]['id']}&to={versions[1]['id']}",
            role="viewer")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(diff["summary"]["added"], 2)

        status, report = self.call("GET", f"/api/contracts/{cid}/report?format=md",
                                   role="reviewer")
        self.assertEqual(status, 200)
        self.assertIn("审查报告", report)

    def test_permission_and_404(self):
        status, _ = self.call("POST", "/api/contracts",
                              {"title": "x", "text": SAMPLE_1_V1}, role="viewer")
        self.assertEqual(status, 403)
        status, _ = self.call("GET", "/api/contracts/99999")
        self.assertEqual(status, 404)

    def test_upload_txt(self):
        status, detail = self.call(
            "POST", "/api/contracts/upload?filename=demo.txt&title="
            + urllib.parse.quote("上传合同（虚构）"),
            raw=SAMPLE_1_V1.encode())
        self.assertEqual(status, 201)
        self.assertTrue(detail["clauses"])


if __name__ == "__main__":
    unittest.main()
