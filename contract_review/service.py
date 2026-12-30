"""业务服务层：权限矩阵、审查编排、批注协作、审计日志、示例种子数据。"""
from __future__ import annotations

import re

from . import diffing, llm as llm_module, report as report_module, rules
from .parser import decode_document, extract_entities, split_clauses
from .samples import SAMPLES
from .store import Store

ROLES = ("owner", "reviewer", "viewer")

# 权限矩阵：viewer 只读；reviewer 可批注/处置风险/上传新版本/导出；
# owner 额外可建合同、删除。演示用角色头（X-Role/X-User），非生产鉴权。
PERMISSIONS = {
    "viewer": {"read"},
    "reviewer": {"read", "annotate", "review_risk", "add_version", "export", "run_review"},
    "owner": {"read", "annotate", "review_risk", "add_version", "export", "run_review",
              "create", "delete"},
}


def can(role: str, action: str) -> bool:
    return action in PERMISSIONS.get(role, set())


def extract_mentions(body: str) -> list[str]:
    return re.findall(r"@([\w\u4e00-\u9fff-]{1,30})", body or "")


class NotFoundError(Exception):
    pass


class ContractService:
    def __init__(self, store: Store | None = None):
        self.store = store or Store()

    def _require(self, role: str, action: str):
        if role not in ROLES:
            raise PermissionError(f"未知角色：{role}（可选 owner/reviewer/viewer）")
        if not can(role, action):
            raise PermissionError(f"角色 {role} 无权执行 {action}")

    def _contract_or_404(self, contract_id: int) -> dict:
        contract = self.store.get_contract(contract_id)
        if not contract:
            raise NotFoundError(f"合同不存在：{contract_id}")
        return contract

    # --- 合同与版本 ---
    def create_contract(self, actor, role, title, text, contract_type="",
                        party_a="", party_b="", label="v1 初稿") -> dict:
        self._require(role, "create")
        if not title.strip() or not text.strip():
            raise ValueError("标题与合同文本不能为空")
        contract_id = self.store.create_contract(title.strip(), contract_type, party_a, party_b, actor)
        self.store.audit(contract_id, actor, role, "create_contract", title.strip())
        self._add_version(contract_id, actor, role, text, label)
        self.run_review(contract_id, actor, role)
        return self.get_detail(contract_id, role)

    def create_from_upload(self, actor, role, title, data: bytes, filename: str, **kwargs) -> dict:
        text = decode_document(data, filename)
        return self.create_contract(actor, role, title or filename, text, **kwargs)

    def _add_version(self, contract_id, actor, role, text, label):
        clauses = split_clauses(text)
        if not clauses:
            raise ValueError("未能从文本中切分出条款")
        version_id, version_no, clause_ids = self.store.add_version(
            contract_id, label, text, actor, clauses)
        self.store.audit(contract_id, actor, role, "add_version",
                         f"v{version_no} {label}，{len(clauses)} 条条款")
        return version_id, version_no, clause_ids

    def add_version(self, contract_id, actor, role, text, label="新版本") -> dict:
        self._require(role, "add_version")
        self._contract_or_404(contract_id)
        if not text.strip():
            raise ValueError("版本文本不能为空")
        self._add_version(contract_id, actor, role, text, label)
        self.run_review(contract_id, actor, role)
        return self.get_detail(contract_id, role)

    def delete_contract(self, contract_id, actor, role):
        self._require(role, "delete")
        contract = self._contract_or_404(contract_id)
        self.store.audit(contract_id, actor, role, "delete_contract", contract["title"])
        self.store.delete_contract(contract_id)

    def list_contracts(self, role="viewer"):
        self._require(role, "read")
        return self.store.list_contracts()

    def get_detail(self, contract_id, role="viewer", version_id=None) -> dict:
        self._require(role, "read")
        contract = self._contract_or_404(contract_id)
        version = (self.store.get_version(version_id) if version_id
                   else self.store.latest_version(contract_id))
        if not version or version["contract_id"] != contract_id:
            raise NotFoundError("版本不存在")
        clauses = self.store.list_clauses(version["id"])
        risks = self.store.list_risks(contract_id, version["id"])
        return {
            "contract": contract,
            "version": {k: v for k, v in version.items() if k != "raw_text"},
            "versions": self.store.list_versions(contract_id),
            "clauses": clauses,
            "risks": risks,
            "annotations": self.store.list_annotations(contract_id),
            "audit": self.store.list_audit(contract_id),
            "entities": extract_entities(version["raw_text"]),
            "summary": rules.summarize(risks),
        }

    # --- 审查：规则引擎 + LLM/mock ---
    def run_review(self, contract_id, actor, role, prefer_llm=True) -> dict:
        self._require(role, "run_review")
        self._contract_or_404(contract_id)
        version = self.store.latest_version(contract_id)
        clause_rows = self.store.list_clauses(version["id"])
        clauses = split_clauses(version["raw_text"])
        clause_ids = {row["idx"]: row["id"] for row in clause_rows}

        findings = [f.to_dict() for f in rules.review_clauses(clauses)]
        reviewer, is_real = llm_module.get_reviewer(prefer_llm)
        llm_error = None
        try:
            findings += reviewer.review(clauses)
        except Exception as exc:  # 真实 LLM 失败时降级 mock，保证可用
            llm_error = str(exc)[:200]
            findings += llm_module.MockLLM().review(clauses)
            is_real = False
        self.store.replace_risks(contract_id, version["id"], findings, clause_ids)
        self.store.audit(contract_id, actor, role, "run_review",
                         f"v{version['version_no']} 共 {len(findings)} 项，"
                         f"LLM={'deepseek' if is_real else 'mock'}"
                         + (f"，降级原因：{llm_error}" if llm_error else ""))
        detail = self.get_detail(contract_id, role)
        detail["llm_mode"] = "deepseek" if is_real else "mock"
        return detail

    def review_risk(self, risk_id, actor, role, action, severity=None) -> dict:
        """action: confirm / dismiss / reopen / set_severity（改级）。"""
        self._require(role, "review_risk")
        risk = self.store.get_risk(risk_id)
        if not risk:
            raise NotFoundError(f"风险项不存在：{risk_id}")
        status_map = {"confirm": "confirmed", "dismiss": "dismissed", "reopen": "open"}
        if action == "set_severity":
            if severity not in rules.SEVERITIES:
                raise ValueError(f"severity 必须是 {rules.SEVERITIES}")
            updated = self.store.update_risk(risk_id, severity=severity, reviewed_by=actor)
        elif action in status_map:
            updated = self.store.update_risk(risk_id, status=status_map[action], reviewed_by=actor)
        else:
            raise ValueError("action 必须是 confirm/dismiss/reopen/set_severity")
        self.store.audit(risk["contract_id"], actor, role, "review_risk",
                         f"risk#{risk_id} {action}" + (f" -> {severity}" if severity else ""))
        return updated

    # --- 批注协作 ---
    def add_annotation(self, contract_id, actor, role, body, clause_idx=None,
                       parent_id=None) -> dict:
        self._require(role, "annotate")
        self._contract_or_404(contract_id)
        if not body.strip():
            raise ValueError("批注内容不能为空")
        clause_id = None
        if clause_idx is not None:
            version = self.store.latest_version(contract_id)
            for row in self.store.list_clauses(version["id"]):
                if row["idx"] == clause_idx:
                    clause_id = row["id"]
            if clause_id is None:
                raise ValueError(f"条款不存在：{clause_idx}")
        if parent_id is not None:
            parent = self.store.get_annotation(parent_id)
            if not parent or parent["contract_id"] != contract_id:
                raise ValueError("父批注不存在或不属于该合同")
            clause_idx = clause_idx if clause_idx is not None else parent["clause_idx"]
            clause_id = clause_id if clause_id is not None else parent["clause_id"]
        mentions = extract_mentions(body)
        annotation_id = self.store.add_annotation(
            contract_id, clause_id, clause_idx, parent_id, actor, role, body.strip(), mentions)
        self.store.audit(contract_id, actor, role, "add_annotation",
                         f"条款{clause_idx} " + (f"@{' @'.join(mentions)}" if mentions else ""))
        return self.store.get_annotation(annotation_id)

    def set_annotation_status(self, annotation_id, actor, role, status) -> dict:
        self._require(role, "annotate")
        if status not in ("open", "resolved"):
            raise ValueError("status 必须是 open/resolved")
        annotation = self.store.get_annotation(annotation_id)
        if not annotation:
            raise NotFoundError(f"批注不存在：{annotation_id}")
        updated = self.store.set_annotation_status(annotation_id, status)
        self.store.audit(annotation["contract_id"], actor, role,
                         "resolve_annotation" if status == "resolved" else "reopen_annotation",
                         f"annotation#{annotation_id}")
        return updated

    # --- diff 与报告 ---
    def diff_versions(self, contract_id, role, from_version_id, to_version_id) -> dict:
        self._require(role, "read")
        self._contract_or_404(contract_id)
        old = self.store.get_version(from_version_id)
        new = self.store.get_version(to_version_id)
        if not old or not new or old["contract_id"] != contract_id or new["contract_id"] != contract_id:
            raise NotFoundError("版本不存在或不属于该合同")
        result = diffing.diff_clauses(self.store.list_clauses(old["id"]),
                                      self.store.list_clauses(new["id"]))
        result["from_version"] = old["version_no"]
        result["to_version"] = new["version_no"]
        return result

    def export_report(self, contract_id, actor, role, fmt="md") -> tuple[str, str]:
        self._require(role, "export")
        detail = self.get_detail(contract_id, role)
        self.store.audit(contract_id, actor, role, "export_report", fmt)
        if fmt == "html":
            return report_module.render_html(detail), "text/html; charset=utf-8"
        if fmt == "md":
            return report_module.render_markdown(detail), "text/markdown; charset=utf-8"
        raise ValueError("format 必须是 md/html")

    # --- 种子数据 ---
    def seed_samples(self, actor="demo-owner"):
        if self.store.list_contracts():
            return 0
        count = 0
        for sample in SAMPLES:
            contract_id = self.store.create_contract(
                sample["title"], sample["contract_type"], sample["party_a"],
                sample["party_b"], actor)
            self.store.audit(contract_id, actor, "owner", "create_contract",
                             sample["title"] + "（虚构示例种子数据）")
            for label, text in sample["versions"]:
                self._add_version(contract_id, actor, "owner", text, label)
                self.run_review(contract_id, actor, "owner", prefer_llm=False)
            # 给第一份示例加一条演示批注
            if count == 0:
                self.add_annotation(contract_id, "demo-reviewer", "reviewer",
                                    "v2 已把预付比例降下来并补了保密/争议解决，请 @demo-owner 复核违约金上限。",
                                    clause_idx=7)  # v2 第六条 违约责任（含标题段的内部序号）
            count += 1
        return count
