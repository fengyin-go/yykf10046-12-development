"""实体原文访问与人工复核登记路由。

这些路径比通用资源路由多一段，必须在通用路由之后注册，避免动态段抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services import entity_access
from app.services.entity import EntityService
from app.services.review import ReviewService

router = APIRouter(prefix="/api", tags=["实体访问"])

ENTITY_SERVICE = EntityService()
REVIEW_SERVICE = ReviewService()


def _entity(entry_id: int) -> dict[str, Any]:
    entry = ENTITY_SERVICE.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"实体提取 {entry_id} 不存在或已归档")
    return entry


class PermissionPayload(BaseModel):
    span: list[int] = Field(..., min_length=2, max_length=2)
    case_no: str = ""
    materials: str = ""
    approver: str = "主管"
    note: str = ""
    operator: str = "主管"


class RevokePayload(BaseModel):
    permission_id: str = ""
    operator: str = "主管"
    reason: str = "复核结束，收回原文查看权限"


class ReviewReceiptPayload(BaseModel):
    receipt: dict[str, Any] = Field(default_factory=dict)
    operator: str = "复核人员"
    conclusion: str = ""


class ReviewFromReceiptPayload(BaseModel):
    receipt: dict[str, Any] = Field(default_factory=dict)
    pred_id: str = ""
    operator: str = "复核人员"
    conclusion: str = ""


class LateReadCheckPayload(BaseModel):
    span: list[int] = Field(..., min_length=2, max_length=2)
    permission_id: str = ""
    operator: str = "专员"


@router.get("/entity/{entry_id}/receipt", response_model=dict)
def entity_receipt(entry_id: int, viewer: str = Query(default="经办人"),
                   purpose: str = Query(default="")) -> dict[str, Any]:
    """实体可见性回执：逐处说明为何可见或遮蔽，不含任何原文。"""
    receipt, status = ENTITY_SERVICE.receipt(entry_id, viewer=viewer, purpose=purpose)
    if status != 200:
        raise HTTPException(status_code=status, detail=(receipt or {}).get("error"))
    return receipt


@router.get("/entity/{entry_id}/original", response_model=dict)
async def entity_original(
    entry_id: int,
    response: Response,
    start: int = Query(..., ge=0),
    end: int = Query(..., ge=0),
    viewer: str = Query(default="专员"),
    delay_ms: int = Query(default=0, ge=0, le=10_000),
) -> dict[str, Any]:
    """读取一处获准原文；没有有效许可或返回前许可已撤销时返回 403 + 遮蔽内容。"""
    _entity(entry_id)
    payload, status = await entity_access.read_original(
        entry_id, span=[start, end], viewer=viewer, delay_ms=delay_ms,
    )
    if status >= 400 and payload and payload.get("error"):
        raise HTTPException(status_code=status, detail=payload["error"])
    response.status_code = status
    return payload or {}


@router.post("/entity/{entry_id}/permissions", response_model=ActionResult)
def grant(entry_id: int, payload: PermissionPayload) -> ActionResult:
    _entity(entry_id)
    permission, message = entity_access.issue_permission(
        entry_id, span=payload.span, case_no=payload.case_no,
        materials=payload.materials, approver=payload.approver,
        note=payload.note, operator=payload.operator,
    )
    return ActionResult(ok=permission is not None, message=message, entry=permission)


@router.post("/entity/{entry_id}/permissions/{permission_id}/revoke", response_model=ActionResult)
def revoke(entry_id: int, permission_id: str, payload: RevokePayload) -> ActionResult:
    _entity(entry_id)
    permission, message = entity_access.revoke_permission(
        entry_id, permission_id=permission_id or payload.permission_id,
        operator=payload.operator, reason=payload.reason,
    )
    return ActionResult(ok=permission is not None, message=message, entry=permission)


@router.post("/entity/{entry_id}/late-read-check", response_model=dict)
async def late_read_check(
    entry_id: int,
    payload: LateReadCheckPayload,
    delay_ms: int = Query(default=800, ge=100, le=10_000),
) -> dict[str, Any]:
    """打开详情后延迟第二笔读取并在期间撤销许可，核查迟到返回不含明文。"""
    _entity(entry_id)
    permission_id = payload.permission_id or entity_access.permission_id_for(
        entry_id, list(payload.span))
    if not permission_id:
        return {
            "ok": False,
            "error": "该实体位置没有可撤销的许可，迟到读取无从检验",
        }
    result, _status = await entity_access.late_read_check(
        entry_id, span=list(payload.span), permission_id=permission_id,
        delay_ms=delay_ms, viewer=payload.operator,
    )
    return result or {}


@router.post("/review/from-receipt", response_model=ActionResult)
def review_from_receipt(payload: ReviewFromReceiptPayload) -> ActionResult:
    """新建人工复核并凭实体可见性回执登记，结果里标明原文核验状态。"""
    entry, message = REVIEW_SERVICE.create_from_receipt(
        payload.receipt, pred_id=payload.pred_id,
        operator=payload.operator, conclusion=payload.conclusion,
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/review/{entry_id}/receipt", response_model=ActionResult)
def review_receipt(entry_id: int, payload: ReviewReceiptPayload) -> ActionResult:
    """人工复核凭实体可见性回执登记检查结果，保留原文核验状态。"""
    entry, message = REVIEW_SERVICE.register_receipt(
        entry_id, payload.receipt, operator=payload.operator,
        conclusion=payload.conclusion,
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)
