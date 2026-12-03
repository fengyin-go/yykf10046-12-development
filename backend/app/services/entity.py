"""实体提取领域服务：原文只经许可读取，列表与详情默认给遮蔽回执。"""
from __future__ import annotations

from typing import Any

from app.services import entity_access
from app.services.base import BaseModuleService


class EntityService(BaseModuleService):
    MODULE = "entity"
    ENTITY = "实体提取"
    OPERATION_TERM = "确认实体"
    ACTION_HOLD = None
    LIST_FIELDS = ["案例编号", "实体名称", "实体类型", "出现位置", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["案例编号", "实体名称", "实体类型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认实体": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 原文及其逐字位置只留在服务端，任何通用列表/详情都不得带出明文。
    INTERNAL_FIELDS = {"原文", "实体偏移", "实体所在正文", "许可实体位置",
                       "许可编号", "许可用途材料", "许可批准人", "许可批准时间",
                       "许可说明"}

    def public_row(self, entry: dict[str, Any]) -> dict[str, Any]:
        row = {key: value for key, value in entry.items()
               if key not in self.INTERNAL_FIELDS}
        receipt = entity_access.visibility_receipt(entry)
        row["原文可见范围"] = "；".join(
            item["位置说明"]
            for item in receipt["位置清单"]
            if item["可见状态"] == entity_access.ORIGINAL
        ) or "无（全部遮蔽）"
        row["可见性回执"] = "实体可见性回执"
        return row

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self.public_row(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        return None if entry is None else self.public_row(entry)

    def masked_receipt(self, entry_id: int, *, reason: str) -> dict[str, Any] | None:
        """无查看权限的入口：返回全遮蔽回执，不含任何明文。"""
        entry = super().get_entry(entry_id)
        if entry is None:
            return None
        return entity_access.masked_material(entry, reason=reason)

    def receipt(self, entry_id: int, *, viewer: str = "经办人",
                purpose: str = "") -> tuple[dict[str, Any] | None, int]:
        entry = super().get_entry(entry_id)
        if entry is None:
            return {"error": f"{self.ENTITY} {entry_id} 不存在或已归档"}, 404
        return entity_access.visibility_receipt(
            entry, viewer=viewer, purpose=purpose), 200
