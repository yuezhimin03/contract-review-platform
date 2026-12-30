"""LLM 审查接口：DeepSeek（OpenAI 兼容）可选接入，无 Key 时离线 mock。

只从环境变量读取 DEEPSEEK_API_KEY / DEEPSEEK_MODEL，绝不硬编码密钥。
mock 是确定性启发式，给出与真实 LLM 相同结构的 JSON 结果，
保证无 Key 时全流程可运行、可测试。
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

DEFAULT_MODEL = "deepseek-flash"
BASE_URL = "https://api.deepseek.com"

_SYSTEM = (
    "你是合同审查助手。只输出 JSON 数组，每项含 category, severity(low/medium/high/critical), "
    "title, evidence, basis, suggestion, clause_idx。不要输出 JSON 之外的内容。"
    "这是辅助审查，不构成法律意见。"
)


def parse_llm_json(raw: str) -> list[dict]:
    """容错解析 LLM 输出：剥代码围栏、截取首个 JSON 数组。"""
    text = re.sub(r"```(?:json)?", "", raw or "").strip()
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        sev = item.get("severity", "medium")
        out.append({
            "category": str(item.get("category", "llm_finding")),
            "severity": sev if sev in ("low", "medium", "high", "critical") else "medium",
            "title": str(item["title"])[:120],
            "evidence": str(item.get("evidence", ""))[:300],
            "basis": str(item.get("basis", "LLM 语义审查"))[:300],
            "suggestion": str(item.get("suggestion", ""))[:300],
            "clause_idx": item.get("clause_idx") if isinstance(item.get("clause_idx"), int) else None,
            "source": "llm",
        })
    return out


class MockLLM:
    """离线 mock：从语义角度补充规则引擎不覆盖的检查，结构与真实 LLM 一致。"""
    name = "mock"

    _CHECKS = [
        (("赔偿", "损失"), "compensation_scope", "medium",
         "赔偿范围需复核", "条款提及赔偿/损失，建议确认是否限定直接损失与可预见范围。"),
        (("解除", "终止"), "termination_balance", "low",
         "解除条件对等性需复核", "建议确认双方解除条件与通知期是否对等。"),
        (("验收", "合格"), "acceptance_criteria", "low",
         "验收标准可操作性需复核", "建议确认验收标准、期限与视为验收的情形是否明确。"),
        (("保密", "秘密"), "confidentiality_scope", "low",
         "保密范围与期限需复核", "建议确认保密信息定义、例外情形与保密期限。"),
    ]

    def review(self, clauses) -> list[dict]:
        findings, seen_categories = [], set()
        for clause in clauses:
            for keywords, category, severity, title, suggestion in self._CHECKS:
                if category in seen_categories:
                    continue
                if any(k in clause.text for k in keywords):
                    seen_categories.add(category)
                    findings.append({
                        "category": category, "severity": severity, "title": title,
                        "evidence": clause.text.replace("\n", " ")[:120],
                        "basis": "离线 mock 语义复核（无 API Key 时的确定性启发式，非真实模型输出）",
                        "suggestion": suggestion, "clause_idx": clause.idx, "source": "mock_llm",
                    })
        return findings


class DeepSeekClient:
    """DeepSeek OpenAI 兼容 /chat/completions 客户端（标准库 urllib）。"""
    name = "deepseek"

    def __init__(self, api_key: str | None = None, model: str | None = None, timeout: int = 30):
        self.api_key = api_key if api_key is not None else os.environ.get("DEEPSEEK_API_KEY", "")
        self.model = model or os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL)
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def review(self, clauses) -> list[dict]:
        if not self.configured:
            raise RuntimeError("未配置 DEEPSEEK_API_KEY")
        body_text = "\n\n".join(f"[条款{c.idx}] {c.heading}\n{c.text}" for c in clauses)[:12000]
        payload = json.dumps({
            "model": self.model,
            "messages": [{"role": "system", "content": _SYSTEM},
                         {"role": "user", "content": f"审查以下合同条款，输出风险 JSON 数组：\n{body_text}"}],
            "temperature": 0.1,
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{BASE_URL}/chat/completions", data=payload, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(request, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        return parse_llm_json(content)


def get_reviewer(prefer_llm: bool = True):
    """有 Key 且 prefer_llm 时用 DeepSeek，否则 mock。返回 (reviewer, 是否真实模型)。"""
    client = DeepSeekClient()
    if prefer_llm and client.configured:
        return client, True
    return MockLLM(), False
