"""实体原文的查看许可、遮蔽回执与迟到读取复核。

设计约束：
- 许可只对「一个案例 + 一处实体位置 + 明确的归因材料」签发，位置必须是原文中
  真实存在的一处偏移，不能按实体名称笼统放行。
- 每次读取原文都在返回前重新核对一遍许可；许可被撤销后，即使请求已经发出、
  只是返回得慢，也只会拿到遮蔽内容。
- 遮蔽回执本身是一份可继续办理材料：人工复核可以凭它登记结论，但结果里会注明
  原文核验未完成。
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from app.store import store

MASK = "█"
ORIGINAL = "原文"
MASKED = "遮蔽"

# 同一记录的许可变更串行处理；读取本身不占锁，只在「开始取数」和「返回前」两处
# 核对许可，因此撤销可以发生在两笔读取之间，也可以落在迟到读取的等待窗口里。
_LOCKS: dict[int, asyncio.Lock] = {}


def _lock(record_id: int) -> asyncio.Lock:
    lock = _LOCKS.get(record_id)
    if lock is None:
        lock = asyncio.Lock()
        _LOCKS[record_id] = lock
    return lock


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _entry(record_id: int) -> dict[str, Any] | None:
    return store.find("entity", record_id)


def _initial_payload(entry: dict[str, Any]) -> dict[str, Any]:
    """从种子里的许可字段重建台账，保证演示记录第一次访问就有可撤销的许可。"""
    payload: dict[str, Any] = {"许可": {}, "读取回执": [], "操作记录": []}
    span = list(entry.get("许可实体位置") or [])
    if not span:
        return payload
    payload["许可"][f"{span[0]}-{span[1]}"] = {
        "许可编号": entry.get("许可编号", ""),
        "案例编号": entry.get("案例编号", ""),
        "实体位置": span,
        "用途材料": entry.get("许可用途材料", ""),
        "批准人": entry.get("许可批准人", ""),
        "批准时间": entry.get("许可批准时间", ""),
        "说明": entry.get("许可说明", ""),
        "状态": "有效",
        "撤销": None,
    }
    return payload


def _payload(entry: dict[str, Any]) -> dict[str, Any]:
    stored = store.access(entry["id"])
    if stored:
        return stored
    payload = _initial_payload(entry)
    # 别的模块正在写事务时只在本进程内构造台账，避免抢同一个库的写锁；
    # 台账完全由记录字段推导，下次独立访问会原样重建。
    if store.active.get() is None:
        store.save_access(entry["id"], payload)
    return payload


def _span_key(span: list[int] | tuple[int, int]) -> str:
    return f"{int(span[0])}-{int(span[1])}"


def _occurrences(entry: dict[str, Any]) -> list[list[int]]:
    """找出正文里同一实体的全部出现位置，每处单独判断是否放行。"""
    body = entry.get("原文") or ""
    name = str(entry.get("实体名称") or "")
    if not name:
        return []
    return [
        [index, index + len(name)]
        for index in range(len(body))
        if body.startswith(name, index)
    ]


def reveal_body(entry: dict[str, Any], span: list[int]) -> str:
    """只放行指定的一处，其他同名位置保持遮蔽，避免整段正文顺带带出。"""
    return masked_body(entry, [span])


def masked_body(entry: dict[str, Any], visible: list[list[int]]) -> str:
    body = entry.get("原文") or ""
    chars = list(body)
    keep = set()
    for span in visible:
        keep.update(range(int(span[0]), min(int(span[1]), len(chars))))
    return "".join(char if index in keep else MASK for index, char in enumerate(chars))


def list_permissions(entry: dict[str, Any]) -> list[dict[str, Any]]:
    return [_public_permission(item) for item in _payload(entry)["许可"].values()]


def _public_permission(permission: dict[str, Any]) -> dict[str, Any]:
    return {
        "许可编号": permission["许可编号"],
        "实体位置": permission["实体位置"],
        "状态": permission["状态"],
        "批准人": permission["批准人"],
        "批准时间": permission["批准时间"],
        "用途材料": permission["用途材料"],
        "撤销": permission["撤销"],
    }


def _find_permission(payload: dict[str, Any], span: list[int]) -> dict[str, Any] | None:
    return payload["许可"].get(_span_key(span))


def permission_id_for(record_id: int, span: list[int]) -> str:
    """查当前（含已撤销）许可的编号，供撤销与迟到读取复核使用。"""
    entry = _entry(record_id)
    if entry is None:
        return ""
    permission = _find_permission(_payload(entry), list(span))
    return permission["许可编号"] if permission else ""


def _valid_at(permission: dict[str, Any] | None) -> bool:
    return bool(permission) and permission.get("状态") == "有效"


def _grant_reason(entry: dict[str, Any], permission: dict[str, Any] | None) -> str:
    if not entry.get("原文"):
        return "该记录没有可用于核验的原文位置，不能签发许可"
    if not permission:
        return "许可只覆盖曾经明确批准过的那一处实体位置，其他同名实体继续遮蔽"
    if permission.get("状态") == "已撤销":
        return (
            f"许可 {permission['许可编号']} 已被"
            f"{permission['撤销'].get('撤销人', '主管')}撤销，原文不再放行"
        )
    return "许可状态不是有效"


def visibility_receipt(
    entry: dict[str, Any],
    *,
    viewer: str = "经办人",
    purpose: str = "",
    newcomer: bool = False,
) -> dict[str, Any]:
    """面向经办人的实体可见性回执：不返回原文，只说明每一处为什么可见或遮蔽。"""
    payload = _payload(entry)
    occurrences = _occurrences(entry)
    positions = []
    visible: list[list[int]] = []
    for ordinal, span in enumerate(occurrences, start=1):
        permission = _find_permission(payload, span)
        if _valid_at(permission):
            visible.append(span)
            reason = (
                f"该处持有有效许可 {permission['许可编号']}，仅限"
                f"「{permission['案例编号']}」的实体位置与归因材料"
            )
            state = ORIGINAL
        else:
            reason = _grant_reason(entry, permission)
            state = MASKED
        positions.append({
            "序号": ordinal,
            "实体位置": span,
            "位置说明": f"第{ordinal}处 · 字符 {span[0]}-{span[1]}",
            "可见状态": state,
            "归因解释": reason,
        })
    body = entry.get("原文") or ""
    return {
        "回执类型": "实体可见性回执",
        "实体记录": entry["id"],
        "案例编号": entry.get("案例编号", ""),
        "实体名称": entry.get("实体名称", ""),
        "实体类型": entry.get("实体类型", ""),
        "原文来源": entry.get("原文来源", ""),
        "正文长度": len(body),
        # 回执只给遮蔽正文：获准位置也要按位置单独读取，回执本身不带任何明文。
        "正文（遮蔽）": masked_body(entry, []),
        "正文说明": "回执只显示遮蔽正文；获准位置需按位置另行读取，且只放行该处",
        "位置清单": positions,
        "可见位置数": len(visible),
        "遮蔽位置数": len(positions) - len(visible),
        "许可": list_permissions(entry),
        "经办人": viewer,
        "办理用途": purpose or entry.get("许可用途编号", ""),
        "可继续使用的遮蔽材料": [
            "实体名称、实体类型与出现位置",
            "案例编号与原文来源",
            "遮蔽正文与逐处归因解释",
        ],
        "可办理但需注明的结论": "不需要原文即可完成的归类结论，登记时注明原文核验未完成",
        "生成时间": _now(),
    }


def masked_material(entry: dict[str, Any], *, reason: str) -> dict[str, Any]:
    """越权或撤销后的统一返回：全遮蔽正文 + 可继续办理的说明，不携带任何明文。"""
    receipt = visibility_receipt(entry, purpose="遮蔽内容告知")
    for item in receipt["位置清单"]:
        if item["可见状态"] == ORIGINAL:
            item["可见状态"] = MASKED
            item["归因解释"] = reason
    receipt["正文（遮蔽）"] = masked_body(entry, [])
    receipt["可见位置数"] = 0
    receipt["遮蔽位置数"] = len(receipt["位置清单"])
    receipt["遮蔽原因"] = reason
    return receipt


def issue_permission(
    record_id: int,
    *,
    span: list[int],
    case_no: str,
    materials: str,
    approver: str,
    note: str = "",
    operator: str = "主管",
) -> tuple[dict[str, Any] | None, str]:
    """签发许可：案例、位置、归因材料三者缺一不可，位置必须是真实出现的一处。"""
    entry = _entry(record_id)
    if entry is None:
        return None, f"实体提取 {record_id} 不存在或已归档"
    body = entry.get("原文") or ""
    if not body:
        return None, "该记录没有可核验的原文，不能签发许可"
    if not case_no or case_no != entry.get("案例编号"):
        return None, (
            f"许可只用于本记录明确案例：{entry.get('案例编号')}，"
            "不能跨案例或按名称笼统授权"
        )
    if not materials or not str(materials).strip():
        return None, "许可必须写明归因材料，不能只写实体名称"
    try:
        begin, end = int(span[0]), int(span[1])
    except (TypeError, ValueError, IndexError):
        return None, "许可必须给出明确的实体位置（起止字符）"
    name = str(entry.get("实体名称") or "")
    if begin < 0 or end > len(body) or begin >= end or body[begin:end] != name:
        return None, "许可位置与原文中的实体出现位置不一致，不能签发"
    payload = _payload(entry)
    existing = payload["许可"].get(_span_key([begin, end]))
    if existing and existing.get("状态") == "有效":
        return existing, "该实体位置已有有效许可"
    permission = {
        "许可编号": f"P-{entry.get('案例编号', '')}-{begin}",
        "案例编号": case_no,
        "实体位置": [begin, end],
        "用途材料": str(materials).strip(),
        "批准人": approver or operator,
        "批准时间": _now(),
        "说明": note,
        "状态": "有效",
        "撤销": None,
    }
    payload["许可"][_span_key([begin, end])] = permission
    payload["操作记录"].append({
        "时间": _now(),
        "操作": "签发许可",
        "人员": approver or operator,
        "许可编号": permission["许可编号"],
        "实体位置": [begin, end],
    })
    store.save_access(record_id, payload)
    return permission, "许可已签发，仅对该实体位置有效"


def revoke_permission(
    record_id: int,
    *,
    permission_id: str,
    operator: str = "主管",
    reason: str = "复核结束，收回原文查看权限",
) -> tuple[dict[str, Any] | None, str]:
    entry = _entry(record_id)
    if entry is None:
        return None, f"实体提取 {record_id} 不存在或已归档"
    payload = _payload(entry)
    permission = next(
        (item for item in payload["许可"].values() if item["许可编号"] == permission_id),
        None,
    )
    if permission is None:
        return None, f"未找到许可 {permission_id}"
    if permission["状态"] == "已撤销":
        return _public_permission(permission), "该许可已经是撤销状态"
    permission["状态"] = "已撤销"
    permission["撤销"] = {
        "撤销人": operator,
        "撤销时间": _now(),
        "原因": reason,
    }
    payload["操作记录"].append({
        "时间": _now(),
        "操作": "撤销许可",
        "人员": operator,
        "许可编号": permission_id,
        "原因": reason,
    })
    store.save_access(record_id, payload)
    return _public_permission(permission), f"许可 {permission_id} 已撤销，原文不再放行"


def _record_read(
    record_id: int,
    entry: dict[str, Any],
    *,
    span: list[int],
    allowed: bool,
    receipt_kind: str,
    viewer: str,
) -> dict[str, Any]:
    payload = _payload(entry)
    receipt = {
        "读取回执": f"R-{entry.get('案例编号', '')}-{len(payload['读取回执']) + 1}",
        "读取时间": _now(),
        "读取人": viewer,
        "实体位置": span,
        "结果": receipt_kind,
        "返回原文": allowed,
    }
    payload["读取回执"].append(receipt)
    store.save_access(record_id, payload)
    return receipt


async def read_original(
    record_id: int,
    *,
    span: list[int],
    viewer: str = "专员",
    delay_ms: int = 0,
) -> tuple[dict[str, Any] | None, int]:
    """读取获准位置原文。

    返回前会再核对一次许可：等待窗口内被撤销的许可不会让这批数据继续带出明文。
    """
    entry = _entry(record_id)
    if entry is None:
        return {"error": f"实体提取 {record_id} 不存在或已归档"}, 404
    body = entry.get("原文") or ""
    name = str(entry.get("实体名称") or "")
    try:
        begin, end = int(span[0]), int(span[1])
    except (TypeError, ValueError, IndexError):
        return {"error": "查看原文需要明确的实体位置"}, 400
    if begin < 0 or end > len(body) or begin >= end or body[begin:end] != name:
        return {"error": "请求的实体位置不在原文中，不能查看"}, 400
    # 第一笔读取：取数前核对许可。
    async with _lock(record_id):
        permission = _find_permission(_payload(entry), [begin, end])
        if not _valid_at(permission):
            receipt = _record_read(
                record_id, entry, span=[begin, end], allowed=False,
                receipt_kind=MASKED, viewer=viewer,
            )
            return {
                "状态": MASKED,
                "实体位置": [begin, end],
                "内容": masked_body(entry, []),
                "归因解释": _grant_reason(entry, permission),
                "读取回执": receipt,
                "可继续使用的遮蔽材料": masked_material(
                    entry, reason=_grant_reason(entry, permission)),
            }, 403
        snapshot = {
            "许可编号": permission["许可编号"],
            "案例编号": permission["案例编号"],
            "用途材料": permission["用途材料"],
            "批准人": permission["批准人"],
            "位置": list(permission["实体位置"]),
        }
    if delay_ms > 0:
        await asyncio.sleep(delay_ms / 1000)
    # 迟到读取：返回前重新核对许可，撤销后只能拿到遮蔽内容。
    async with _lock(record_id):
        permission = _find_permission(_payload(entry), [begin, end])
        if not _valid_at(permission):
            reason = _grant_reason(entry, permission)
            receipt = _record_read(
                record_id, entry, span=[begin, end], allowed=False,
                receipt_kind="遮蔽（迟到读取被拦截）", viewer=viewer,
            )
            return {
                "状态": MASKED,
                "实体位置": [begin, end],
                "内容": masked_body(entry, []),
                "归因解释": reason,
                "读取回执": receipt,
                "可继续使用的遮蔽材料": masked_material(entry, reason=reason),
                "迟到读取": True,
            }, 403
        receipt = _record_read(
            record_id, entry, span=[begin, end], allowed=True,
            receipt_kind=ORIGINAL, viewer=viewer,
        )
    return {
        "状态": ORIGINAL,
        "实体位置": [begin, end],
        "该处原文": body[begin:end],
        "内容": reveal_body(entry, [begin, end]),
        "许可": snapshot,
        "读取回执": receipt,
        "遮蔽位置仍然只给遮蔽内容": True,
    }, 200


async def late_read_check(
    record_id: int,
    *,
    span: list[int],
    permission_id: str,
    delay_ms: int = 800,
    viewer: str = "专员",
) -> tuple[dict[str, Any] | None, int]:
    """回放「第二笔读取迟到 + 期间撤许可」：确认迟到返回没有带出新原文。"""
    elapsed = max(delay_ms, 200)
    reader = asyncio.create_task(read_original(
        record_id, span=span, viewer=viewer, delay_ms=elapsed,
    ))
    await asyncio.sleep(0.05)
    revoke_permission(
        record_id, permission_id=permission_id,
        operator="主管", reason="详情打开期间复核结束，收回许可",
    )
    try:
        response, status = await asyncio.wait_for(reader, timeout=max(elapsed / 1000 + 2, 3))
    except asyncio.TimeoutError:
        return {"ok": False, "error": "迟到读取没有在预期时间内返回"}, 504
    payload = response or {}
    text = str(payload.get("内容") or "")
    entry = _entry(record_id)
    expected = masked_body(entry, []) if entry else ""
    # 撤销之后应当只剩全遮蔽正文；只要返回里多出任何明文就算检出新的原文。
    leaked = text != expected
    return {
        "ok": status == 403 and not leaked,
        "检验": "迟到读取不得检出新的原文",
        "读取状态": payload.get("状态"),
        "返回原文": bool(payload.get("返回原文")),
        "迟到读取": bool(payload.get("迟到读取")),
        "检出原文": leaked,
        "返回内容": text,
        "遮蔽说明仍可用": bool(payload.get("可继续使用的遮蔽材料")),
        "读取回执": payload.get("读取回执"),
        "说明": "许可在等待窗口内被撤销，迟到返回只保留遮蔽内容",
    }, 200
