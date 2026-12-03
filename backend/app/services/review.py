"""人工复核领域服务：复核确认后最终类别回写关联预测，纠错触发标注更新。

实体相关复核以「实体可见性回执」登记：凭遮蔽材料也能得出结论，但回执里必须
写清原文核验是否完成，避免把未核验的结论当成已核验。
"""
from __future__ import annotations

from typing import Any

from app.services import entity_access
from app.services.base import BaseModuleService
from app.store import store


class ReviewService(BaseModuleService):
    MODULE = "review"
    ENTITY = "人工复核"
    OPERATION_TERM = "确认复核"
    LIST_FIELDS = ["预测编号", "复核人员", "复核意见", "最终类别", "原文核验",
                   "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["预测编号", "复核人员", "复核意见"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认复核": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 回执是复核登记的输入材料，不进入通用列表；登记结果字段才对外展示。
    RECEIPT_FIELDS = {"可见性回执"}

    def public_row(self, entry: dict[str, Any]) -> dict[str, Any]:
        row = {key: value for key, value in entry.items()
               if key not in self.RECEIPT_FIELDS}
        row.setdefault("原文核验", "未登记回执")
        return row

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self.public_row(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        return None if entry is None else self.public_row(entry)

    def create_from_receipt(
        self,
        receipt: dict[str, Any],
        *,
        pred_id: str,
        operator: str,
        conclusion: str,
    ) -> tuple[dict[str, Any] | None, str]:
        """为一次实体复核新建复核记录，直接凭可见性回执登记检查结果。"""
        if not pred_id or not str(pred_id).strip():
            return None, "登记复核结论需要预测编号"
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            entry = {
                "id": new_id,
                "status": "待确认",
                "pending": True,
                "abnormal": False,
                "预测编号": str(pred_id).strip(),
                "复核人员": operator,
                "复核意见": "",
                "最终类别": conclusion,
                "原文核验": "未完成原文核验",
                "登记编号": f"REVI-{new_id:04d}",
                "负责人": operator,
                "附注": "",
            }
            try:
                self._apply_receipt(
                    entry, receipt or {}, operator=operator, conclusion=conclusion,
                )
            except ValueError as error:
                return None, str(error)
            rows.append(entry)
            return self.public_row(entry), (
                "复核结论已登记（原文核验："
                f"{entry['原文核验']}）"
            )

    def register_receipt(
        self,
        entry_id: int,
        receipt: dict[str, Any],
        *,
        operator: str = "复核人员",
        conclusion: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """凭实体可见性回执登记检查结果；结论里保留原文核验状态。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            try:
                entry = self._apply_receipt(
                    entry, receipt or {}, operator=operator,
                    conclusion=conclusion or "通过",
                )
            except ValueError as error:
                return None, str(error)
            entry["status"] = "待确认"
            entry["pending"] = True
            return self.public_row(entry), (
                "检查结果已凭实体可见性回执登记"
                f"（原文核验：{entry['原文核验']}）"
            )

    def find_prediction(self, pred_id: str) -> dict[str, Any] | None:
        """按案例编号查找关联预测记录。"""
        for row in store.rows("prediction"):
            if str(row.get("案例编号", "")) == pred_id:
                return row
        return None

    def find_entity(self, record_id: int) -> dict[str, Any] | None:
        return store.find("entity", record_id)

    def _apply_receipt(
        self,
        entry: dict[str, Any],
        receipt: dict[str, Any],
        *,
        operator: str,
        conclusion: str,
    ) -> dict[str, Any]:
        """把实体可见性回执登记到复核意见，并明确标出原文核验状态。"""
        record_id = int(receipt.get("实体记录") or entry.get("实体记录") or 0)
        entity = self.find_entity(record_id) if record_id else None
        if entity is None:
            raise ValueError(f"回执对应的实体记录 {record_id} 不存在或已归档")
        if receipt.get("回执类型") != "实体可见性回执":
            raise ValueError("复核登记需要实体可见性回执，不能用其他回执代替")
        if str(receipt.get("案例编号")) != str(entity.get("案例编号")):
            raise ValueError("回执案例编号与本实体不一致，不能登记检查结果")
        # 以服务端当前许可状态为准，不信任回执里抄下来的可见位置。
        fresh = entity_access.visibility_receipt(
            entity, viewer=str(receipt.get("经办人") or operator),
            purpose=str(receipt.get("办理用途") or "人工复核"),
        )
        visible = [item for item in fresh["位置清单"]
                   if item["可见状态"] == entity_access.ORIGINAL]
        masked = [item for item in fresh["位置清单"]
                  if item["可见状态"] == entity_access.MASKED]
        verification = "已核验原文" if visible and not masked else "未完成原文核验"
        detail = (
            f"实体可见性回执 {fresh['生成时间']}："
            f"可见位置 {len(visible)} 处"
            + (f"（{'、'.join(item['位置说明'] for item in visible)}）" if visible else "")
            + f"，遮蔽位置 {len(masked)} 处"
            + (f"（{'、'.join(item['位置说明'] for item in masked)}）" if masked else "")
        )
        entry["实体记录"] = record_id
        entry["实体位置"] = [item["实体位置"] for item in visible]
        entry["原文核验"] = verification
        entry["复核结论"] = conclusion
        entry["复核意见"] = (
            f"{conclusion}（原文核验：{verification}）。{detail}。"
            f"办理方式：{'凭遮蔽回执结论' if not visible else '核对获准原文位置'}"
        )
        entry["附注"] = (
            "结论凭遮蔽材料完成，原文核验未完成，后续如取得许可需补核"
            if not visible else entry.get("附注", "")
        )
        entry["登记回执"] = {
            "回执类型": "实体复核登记回执",
            "回执来源": fresh["回执类型"],
            "实体记录": record_id,
            "原文核验": verification,
            "可继续使用的遮蔽材料": fresh["可继续使用的遮蔽材料"],
            "登记时间": fresh["生成时间"],
            "操作人": operator,
        }
        return entry

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if target == "已确认":
            receipt = entry.get("可见性回执")
            if receipt is not None:
                if not receipt.get("可继续使用的遮蔽材料"):
                    return None, "回执未保留可继续使用的遮蔽材料，不能登记复核结论"
                try:
                    entry = self._apply_receipt(
                        entry, receipt,
                        operator=str(entry.get("复核人员") or "复核人员"),
                        conclusion=str(entry.get("复核结论") or entry.get("最终类别")
                                        or "通过"),
                    )
                except ValueError as error:
                    return None, str(error)
            pred = self.find_prediction(str(entry.get("预测编号", "")))
            if pred is None:
                return None, f"未找到预测编号 {entry.get('预测编号')} 的关联预测"
            pred["status"] = "已确认"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        if target == "已确认" and entry.get("原文核验") == "未完成原文核验":
            return entry, f"{self.ENTITY}已{action}（原文核验未完成，凭遮蔽回执结论）"
        return entry, f"{self.ENTITY}已{action}"
