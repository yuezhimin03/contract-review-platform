"""SQLite 持久化层（标准库 sqlite3，零依赖）。"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone

_SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
  contract_type TEXT DEFAULT '', party_a TEXT DEFAULT '', party_b TEXT DEFAULT '',
  status TEXT DEFAULT 'reviewing', owner TEXT DEFAULT '',
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, contract_id INTEGER NOT NULL,
  version_no INTEGER NOT NULL, label TEXT DEFAULT '', raw_text TEXT NOT NULL,
  created_by TEXT DEFAULT '', created_at TEXT,
  UNIQUE(contract_id, version_no));
CREATE TABLE IF NOT EXISTS clauses(
  id INTEGER PRIMARY KEY AUTOINCREMENT, version_id INTEGER NOT NULL,
  idx INTEGER NOT NULL, heading TEXT, text TEXT,
  start_offset INTEGER DEFAULT 0, end_offset INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS risks(
  id INTEGER PRIMARY KEY AUTOINCREMENT, contract_id INTEGER NOT NULL,
  version_id INTEGER NOT NULL, clause_id INTEGER, clause_idx INTEGER,
  category TEXT, severity TEXT, title TEXT, evidence TEXT, basis TEXT,
  suggestion TEXT, source TEXT DEFAULT 'rule', status TEXT DEFAULT 'open',
  reviewed_by TEXT DEFAULT '', created_at TEXT);
CREATE TABLE IF NOT EXISTS annotations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, contract_id INTEGER NOT NULL,
  clause_id INTEGER, clause_idx INTEGER, parent_id INTEGER,
  author TEXT, role TEXT, body TEXT, mentions TEXT DEFAULT '[]',
  status TEXT DEFAULT 'open', created_at TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, contract_id INTEGER,
  actor TEXT, role TEXT, action TEXT, detail TEXT, created_at TEXT);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path: str = ":memory:"):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def _execute(self, sql, params=()):
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur.lastrowid

    def _query(self, sql, params=()):
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def _query_one(self, sql, params=()):
        rows = self._query(sql, params)
        return rows[0] if rows else None

    # --- contracts / versions / clauses ---
    def create_contract(self, title, contract_type, party_a, party_b, owner):
        return self._execute(
            "INSERT INTO contracts(title,contract_type,party_a,party_b,owner,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (title, contract_type, party_a, party_b, owner, _now(), _now()))

    def get_contract(self, contract_id):
        return self._query_one("SELECT * FROM contracts WHERE id=?", (contract_id,))

    def list_contracts(self):
        return self._query(
            "SELECT c.*, (SELECT COUNT(*) FROM versions v WHERE v.contract_id=c.id) AS version_count,"
            " (SELECT COUNT(*) FROM risks r WHERE r.contract_id=c.id AND r.status='open'"
            "   AND r.version_id=(SELECT MAX(v2.id) FROM versions v2 WHERE v2.contract_id=c.id)) AS open_risks,"
            " (SELECT COUNT(*) FROM risks r WHERE r.contract_id=c.id AND r.severity IN ('high','critical')"
            "   AND r.status='open'"
            "   AND r.version_id=(SELECT MAX(v3.id) FROM versions v3 WHERE v3.contract_id=c.id)) AS high_risks"
            " FROM contracts c ORDER BY c.updated_at DESC, c.id DESC")

    def delete_contract(self, contract_id):
        version_ids = [v["id"] for v in self.list_versions(contract_id)]
        for vid in version_ids:
            self._execute("DELETE FROM clauses WHERE version_id=?", (vid,))
        for table in ("versions", "risks", "annotations"):
            self._execute(f"DELETE FROM {table} WHERE contract_id=?", (contract_id,))
        self._execute("DELETE FROM contracts WHERE id=?", (contract_id,))

    def add_version(self, contract_id, label, raw_text, created_by, clauses):
        row = self._query_one(
            "SELECT COALESCE(MAX(version_no),0)+1 AS n FROM versions WHERE contract_id=?",
            (contract_id,))
        version_no = row["n"]
        version_id = self._execute(
            "INSERT INTO versions(contract_id,version_no,label,raw_text,created_by,created_at)"
            " VALUES(?,?,?,?,?,?)", (contract_id, version_no, label, raw_text, created_by, _now()))
        clause_ids = {}
        for clause in clauses:
            cid = self._execute(
                "INSERT INTO clauses(version_id,idx,heading,text,start_offset,end_offset)"
                " VALUES(?,?,?,?,?,?)",
                (version_id, clause.idx, clause.heading, clause.text,
                 clause.start_offset, clause.end_offset))
            clause_ids[clause.idx] = cid
        self._execute("UPDATE contracts SET updated_at=? WHERE id=?", (_now(), contract_id))
        return version_id, version_no, clause_ids

    def list_versions(self, contract_id):
        return self._query(
            "SELECT id,contract_id,version_no,label,created_by,created_at,"
            " length(raw_text) AS text_length FROM versions WHERE contract_id=? ORDER BY version_no",
            (contract_id,))

    def get_version(self, version_id):
        return self._query_one("SELECT * FROM versions WHERE id=?", (version_id,))

    def latest_version(self, contract_id):
        return self._query_one(
            "SELECT * FROM versions WHERE contract_id=? ORDER BY version_no DESC LIMIT 1",
            (contract_id,))

    def list_clauses(self, version_id):
        return self._query("SELECT * FROM clauses WHERE version_id=? ORDER BY idx", (version_id,))

    # --- risks ---
    def replace_risks(self, contract_id, version_id, findings, clause_ids):
        """重跑审查时替换该版本未处理的风险；已确认/驳回的保留人工结论。"""
        self._execute("DELETE FROM risks WHERE version_id=? AND status='open'", (version_id,))
        ids = []
        for f in findings:
            clause_idx = f.get("clause_idx")
            ids.append(self._execute(
                "INSERT INTO risks(contract_id,version_id,clause_id,clause_idx,category,severity,"
                "title,evidence,basis,suggestion,source,status,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,'open',?)",
                (contract_id, version_id, clause_ids.get(clause_idx), clause_idx,
                 f["category"], f["severity"], f["title"], f.get("evidence", ""),
                 f.get("basis", ""), f.get("suggestion", ""), f.get("source", "rule"), _now())))
        return ids

    def list_risks(self, contract_id, version_id=None):
        if version_id:
            return self._query("SELECT * FROM risks WHERE contract_id=? AND version_id=?"
                               " ORDER BY id", (contract_id, version_id))
        return self._query("SELECT * FROM risks WHERE contract_id=? ORDER BY id", (contract_id,))

    def get_risk(self, risk_id):
        return self._query_one("SELECT * FROM risks WHERE id=?", (risk_id,))

    def update_risk(self, risk_id, status=None, severity=None, reviewed_by=""):
        risk = self.get_risk(risk_id)
        if not risk:
            return None
        self._execute("UPDATE risks SET status=?,severity=?,reviewed_by=? WHERE id=?",
                      (status or risk["status"], severity or risk["severity"], reviewed_by, risk_id))
        return self.get_risk(risk_id)

    # --- annotations ---
    def add_annotation(self, contract_id, clause_id, clause_idx, parent_id,
                       author, role, body, mentions):
        return self._execute(
            "INSERT INTO annotations(contract_id,clause_id,clause_idx,parent_id,author,role,body,"
            "mentions,status,created_at) VALUES(?,?,?,?,?,?,?,?, 'open',?)",
            (contract_id, clause_id, clause_idx, parent_id, author, role, body,
             json.dumps(mentions, ensure_ascii=False), _now()))

    def list_annotations(self, contract_id):
        rows = self._query("SELECT * FROM annotations WHERE contract_id=? ORDER BY id",
                           (contract_id,))
        for row in rows:
            row["mentions"] = json.loads(row.get("mentions") or "[]")
        return rows

    def get_annotation(self, annotation_id):
        row = self._query_one("SELECT * FROM annotations WHERE id=?", (annotation_id,))
        if row:
            row["mentions"] = json.loads(row.get("mentions") or "[]")
        return row

    def set_annotation_status(self, annotation_id, status):
        self._execute("UPDATE annotations SET status=? WHERE id=?", (status, annotation_id))
        return self.get_annotation(annotation_id)

    # --- audit ---
    def audit(self, contract_id, actor, role, action, detail=""):
        return self._execute(
            "INSERT INTO audit(contract_id,actor,role,action,detail,created_at) VALUES(?,?,?,?,?,?)",
            (contract_id, actor, role, action, detail, _now()))

    def list_audit(self, contract_id, limit=100):
        return self._query("SELECT * FROM audit WHERE contract_id=? ORDER BY id DESC LIMIT ?",
                           (contract_id, limit))
