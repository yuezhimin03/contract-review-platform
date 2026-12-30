"""可选 FastAPI 入口（需 pip install fastapi uvicorn，见 requirements-optional.txt）。

默认零依赖路径是 server.py；本模块复用同一 ContractService，
演示同一业务层可挂载到不同 Web 框架。未安装 fastapi 时导入会给出明确提示。
"""
from __future__ import annotations

try:
    from fastapi import FastAPI, Header, HTTPException
    from pydantic import BaseModel
except ImportError as exc:  # pragma: no cover
    raise ImportError("可选依赖未安装：pip install -r requirements-optional.txt") from exc

from .service import ContractService, NotFoundError
from .store import Store

service = ContractService(Store())
service.seed_samples()
app = FastAPI(title="contract-review-platform（个人项目）")


class ContractIn(BaseModel):
    title: str
    text: str
    contract_type: str = ""


def _wrap(fn):
    try:
        return fn()
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/contracts")
def list_contracts(x_role: str = Header("viewer")):
    return _wrap(lambda: {"contracts": service.list_contracts(x_role)})


@app.post("/api/contracts", status_code=201)
def create_contract(payload: ContractIn, x_user: str = Header("demo-user"),
                    x_role: str = Header("viewer")):
    return _wrap(lambda: service.create_contract(
        x_user, x_role, payload.title, payload.text, payload.contract_type))


@app.get("/api/contracts/{contract_id}")
def get_contract(contract_id: int, x_role: str = Header("viewer")):
    return _wrap(lambda: service.get_detail(contract_id, x_role))
