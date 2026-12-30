"""零依赖 HTTP 服务：Python 标准库 http.server REST API + 静态前端。"""
from __future__ import annotations

import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .service import ContractService, NotFoundError
from .store import Store

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
_STATIC_FILES = {"/": ("index.html", "text/html; charset=utf-8"),
                 "/index.html": ("index.html", "text/html; charset=utf-8"),
                 "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                 "/styles.css": ("styles.css", "text/css; charset=utf-8")}


def make_handler(service: ContractService):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # 不记录请求头，避免密钥进日志
            pass

        # --- helpers ---
        def _actor_role(self):
            return (self.headers.get("X-User", "demo-user"),
                    self.headers.get("X-Role", "viewer"))

        def _send(self, status, body: bytes, content_type="application/json; charset=utf-8",
                  extra_headers=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, payload):
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if length else b""

        def _handle(self, method):
            parsed = urlparse(self.path)
            path, query = parsed.path, parse_qs(parsed.query)
            actor, role = self._actor_role()
            try:
                if method == "GET" and path in _STATIC_FILES:
                    filename, content_type = _STATIC_FILES[path]
                    self._send(200, (STATIC_DIR / filename).read_bytes(), content_type)
                    return
                if method == "GET" and path == "/api/health":
                    self._json(200, {"status": "ok", "llm_configured":
                                     bool(os.environ.get("DEEPSEEK_API_KEY")),
                                     "llm_mode": "deepseek" if os.environ.get("DEEPSEEK_API_KEY") else "mock"})
                    return
                if method == "GET" and path == "/api/contracts":
                    self._json(200, {"contracts": service.list_contracts(role)})
                    return
                if method == "POST" and path == "/api/contracts":
                    data = self._read_json()
                    detail = service.create_contract(
                        actor, role, data.get("title", ""), data.get("text", ""),
                        data.get("contract_type", ""), data.get("party_a", ""),
                        data.get("party_b", ""))
                    self._json(201, detail)
                    return
                if method == "POST" and path == "/api/contracts/upload":
                    filename = unquote(query.get("filename", ["contract.txt"])[0])
                    title = unquote(query.get("title", [""])[0])
                    detail = service.create_from_upload(actor, role, title,
                                                        self._read_body(), filename)
                    self._json(201, detail)
                    return

                m = re.fullmatch(r"/api/contracts/(\d+)", path)
                if m and method == "GET":
                    version_id = query.get("version_id", [None])[0]
                    self._json(200, service.get_detail(
                        int(m.group(1)), role, int(version_id) if version_id else None))
                    return
                if m and method == "DELETE":
                    service.delete_contract(int(m.group(1)), actor, role)
                    self._json(200, {"deleted": int(m.group(1))})
                    return
                m = re.fullmatch(r"/api/contracts/(\d+)/versions", path)
                if m and method == "POST":
                    data = self._read_json()
                    self._json(201, service.add_version(
                        int(m.group(1)), actor, role, data.get("text", ""),
                        data.get("label", "新版本")))
                    return
                m = re.fullmatch(r"/api/contracts/(\d+)/review", path)
                if m and method == "POST":
                    data = self._read_json()
                    self._json(200, service.run_review(
                        int(m.group(1)), actor, role,
                        prefer_llm=data.get("prefer_llm", True)))
                    return
                m = re.fullmatch(r"/api/contracts/(\d+)/annotations", path)
                if m and method == "POST":
                    data = self._read_json()
                    self._json(201, service.add_annotation(
                        int(m.group(1)), actor, role, data.get("body", ""),
                        data.get("clause_idx"), data.get("parent_id")))
                    return
                m = re.fullmatch(r"/api/contracts/(\d+)/diff", path)
                if m and method == "GET":
                    self._json(200, service.diff_versions(
                        int(m.group(1)), role,
                        int(query["from"][0]), int(query["to"][0])))
                    return
                m = re.fullmatch(r"/api/contracts/(\d+)/report", path)
                if m and method == "GET":
                    fmt = query.get("format", ["md"])[0]
                    content, content_type = service.export_report(
                        int(m.group(1)), actor, role, fmt)
                    self._send(200, content.encode("utf-8"), content_type,
                               {"Content-Disposition":
                                f'attachment; filename="contract-{m.group(1)}-report.{fmt}"'})
                    return
                m = re.fullmatch(r"/api/risks/(\d+)/review", path)
                if m and method == "POST":
                    data = self._read_json()
                    self._json(200, service.review_risk(
                        int(m.group(1)), actor, role, data.get("action", ""),
                        data.get("severity")))
                    return
                m = re.fullmatch(r"/api/annotations/(\d+)/status", path)
                if m and method == "POST":
                    data = self._read_json()
                    self._json(200, service.set_annotation_status(
                        int(m.group(1)), actor, role, data.get("status", "")))
                    return
                self._json(404, {"error": f"未找到路由：{method} {path}"})
            except NotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            except BrokenPipeError:
                pass

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_DELETE(self):
            self._handle("DELETE")

    return Handler


def create_server(host="127.0.0.1", port=8765, db_path=None, seed=True):
    store = Store(db_path or os.environ.get("CONTRACT_DB", "contracts.db"))
    service = ContractService(store)
    if seed:
        service.seed_samples()
    return ThreadingHTTPServer((host, port), make_handler(service))


def main():
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8765"))
    server = create_server(host, port)
    print(f"contract-review-platform 已启动：http://{host}:{port} "
          f"（LLM={'deepseek' if os.environ.get('DEEPSEEK_API_KEY') else '离线 mock'}）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
