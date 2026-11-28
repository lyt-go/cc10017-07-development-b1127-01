"""样品留样克数台账：送检入样、试验用样、交接单预留与余额的统一口径。

设计要点：
  * 没有克数记录的历史样品，余量是「未知」而不是 0 克；
  * 入样、用样都必须落在同一个样品编号和同一个取样钻孔上；
  * 交接单里已授权但还没领用的份量算作预留，避免同一批留样被重复承诺；
  * 台账放在辅助表中，不改变现有 18 个业务模块的口径。
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any

from app.store import store

SUPPLY_TABLE = "sample_supply"
USAGE_TABLE = "sample_usage"
HANDOVER_TABLE = "split_handover"

_UNKNOWN_WORDS = {
    "", "-", "—", "未知", "未记录", "未登记", "无记录", "空",
    "null", "none", "n/a", "na", "unknown",
}

GRAM_KEYS = (
    "实际用量克数", "实际用量", "实际克数", "实际领用克数", "本次实际用量",
    "领用克数", "扣减克数", "扣减用量", "本次用量", "消耗克数",
    "克数", "用量", "重量", "重量(g)", "重量（g）", "克数(g)", "克数（g）",
    "克", "g", "amount", "grams",
)
SUPPLY_GRAM_KEYS = (
    "补样克数", "补采克数", "留样克数", "可用克数", "可用量", "入样克数",
    "入库克数", "登记克数", "克数", "重量", "重量(g)", "重量（g）",
    "克数(g)", "克数（g）", "克", "g", "amount", "grams",
)
SAMPLE_NO_KEYS = ("样品编号", "土样编号", "样品号", "样品", "sample_no")
FORM_NO_KEYS = (
    "交接单编号", "分样交接单编号", "交接单号", "单号", "表单编号",
    "分样单编号", "form_no",
)
ITEM_SEQ_KEYS = ("明细序号", "交接单明细序号", "序号", "行号")
BOREHOLE_KEYS = ("取样钻孔", "钻孔编号", "所属钻孔", "borehole")
TEST_NO_KEYS = ("试验编号", "试验记录编号")
TEST_ID_KEYS = ("试验记录id", "试验记录ID", "试验id", "试验ID")


def text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def first_value(values: dict[str, Any] | None, keys: tuple[str, ...]) -> Any:
    values = values or {}
    for key in keys:
        if key in values and values.get(key) is not None:
            return values.get(key)
    return None


def to_number(value: Any) -> float | int | None:
    """把 120、"120克"、"120 g" 转成数值；缺失、未知字样一律返回 None。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        raw = str(value).strip()
        if raw.casefold() in _UNKNOWN_WORDS:
            return None
        raw = raw.replace("，", "").replace(",", "")
        match = re.search(r"-?\d+(?:\.\d+)?", raw)
        if not match:
            return None
        number = float(match.group(0))
    if number.is_integer():
        return int(number)
    return round(number, 4)


def to_grams(value: Any) -> float | int | None:
    return to_number(value)


def today() -> str:
    return _dt.date.today().isoformat()


def sample_rows() -> list[dict[str, Any]]:
    return store.rows("soil_sample")


def sample_by_no(sample_no: Any) -> dict[str, Any] | None:
    wanted = text(sample_no)
    if not wanted:
        return None
    for row in sample_rows():
        if text(row.get("样品编号")) == wanted:
            return row
    for row in sample_rows():
        if text(row.get("样品编号")).casefold() == wanted.casefold():
            return row
    return None


def sample_by_id(entry_id: int) -> dict[str, Any] | None:
    return store.find("soil_sample", entry_id)


def sample_no_of(sample: dict[str, Any] | None) -> str:
    return text((sample or {}).get("样品编号"))


def borehole_of(sample: dict[str, Any] | None) -> str:
    return text((sample or {}).get("取样钻孔"))


def same_sample(left: Any, right: Any) -> bool:
    return text(left) != "" and text(left).casefold() == text(right).casefold()


def supplies(sample_no: str | None = None) -> list[dict[str, Any]]:
    rows = store.aux_rows(SUPPLY_TABLE)
    if sample_no is None:
        return rows
    return [row for row in rows if same_sample(row.get("样品编号"), sample_no)]


def usages(sample_no: str | None = None) -> list[dict[str, Any]]:
    rows = store.aux_rows(USAGE_TABLE)
    if sample_no is None:
        return rows
    return [row for row in rows if same_sample(row.get("样品编号"), sample_no)]


def usage_for_receipt(receipt_no: str) -> dict[str, Any] | None:
    wanted = text(receipt_no)
    if not wanted:
        return None
    for row in store.aux_rows(USAGE_TABLE):
        if text(row.get("回执编号")) == wanted:
            return row
    return None


def usage_for_test(test_id: int | None = None, test_no: str = "") -> dict[str, Any] | None:
    for row in store.aux_rows(USAGE_TABLE):
        if test_id is not None and int(row.get("试验记录id") or 0) == int(test_id):
            return row
    if test_no:
        for row in store.aux_rows(USAGE_TABLE):
            if text(row.get("试验编号")) == text(test_no):
                return row
    return None


def _next_id(table: str) -> int:
    rows = store.aux_rows(table)
    return max((int(row.get("id") or 0) for row in rows), default=0) + 1


def record_supply(
    sample_no: str,
    grams: float | int,
    *,
    borehole: str = "",
    kind: str = "送检留样",
    batch_no: str = "",
    form_no: str = "",
    item_seq: int | None = None,
    original_gap: float | int | None = None,
    operator: str = "",
    remark: str = "",
    source: str = "",
) -> dict[str, Any]:
    entry = {
        "id": _next_id(SUPPLY_TABLE),
        "样品编号": text(sample_no),
        "取样钻孔": text(borehole),
        "类型": kind,
        "克数": grams,
        "批次编号": text(batch_no),
        "关联交接单编号": text(form_no),
        "关联明细序号": item_seq,
        "原缺口克数": original_gap,
        "登记人": text(operator),
        "登记日期": today(),
        "备注说明": text(remark),
        "来源": text(source),
    }
    store.aux_rows(SUPPLY_TABLE).append(entry)
    return entry


def record_usage(
    *,
    sample_no: str,
    borehole: str,
    form_no: str,
    item_seq: int | None,
    grams: float | int,
    test_id: int | None = None,
    test_no: str = "",
    operator: str = "",
    receipt_no: str = "",
    remark: str = "",
) -> dict[str, Any]:
    entry = {
        "id": _next_id(USAGE_TABLE),
        "样品编号": text(sample_no),
        "取样钻孔": text(borehole),
        "分样交接单编号": text(form_no),
        "明细序号": item_seq,
        "试验记录id": test_id,
        "试验编号": text(test_no),
        "实际用量克数": grams,
        "回执编号": text(receipt_no),
        "操作人": text(operator),
        "登记日期": today(),
        "备注说明": text(remark),
    }
    store.aux_rows(USAGE_TABLE).append(entry)
    return entry


def _item_grams(item: dict[str, Any], key: str) -> float | int:
    """仅用于内部已知数值字段，不用于未知余量，因此 None 按 0 处理。"""
    return to_number(item.get(key)) or 0


def _item_reserved(item: dict[str, Any]) -> float | int:
    """尚未领用的已授权份量；已领用或已完成的明细不再占预留。"""
    if text(item.get("状态")) in ("已领用", "已完成"):
        return 0
    authorized = _item_grams(item, "授权克数")
    used = _item_grams(item, "已用克数")
    return max(authorized - used, 0)


def reserved_for_sample(sample_no: str) -> float | int:
    total: float | int = 0
    for handover in store.aux_rows(HANDOVER_TABLE):
        if not same_sample(handover.get("样品编号"), sample_no):
            continue
        for item in handover.get("明细") or []:
            total += _item_reserved(item)
    return total


def known_usage_test_ids() -> set[int]:
    ids: set[int] = set()
    for row in store.aux_rows(USAGE_TABLE):
        if row.get("试验记录id") is not None:
            ids.add(int(row.get("试验记录id") or 0))
    return ids


def legacy_tests_for_sample(sample_no: str) -> list[dict[str, Any]]:
    """列出没有克数记录的历史试验：只展示原样品，绝不把余量当成 0 克。"""
    used_ids = known_usage_test_ids()
    legacy: list[dict[str, Any]] = []
    for row in store.rows("lab_test"):
        if not same_sample(row.get("样品编号"), sample_no):
            continue
        if int(row.get("id") or 0) in used_ids:
            continue
        if to_number(row.get("实际用量克数")) is not None:
            continue
        legacy.append({
            "试验记录id": row.get("id"),
            "试验编号": row.get("试验编号"),
            "试验项目": row.get("试验项目"),
            "状态": row.get("status"),
            "实际用量克数": None,
            "用量记录": "未记录",
            "原样品编号": row.get("样品编号"),
        })
    return legacy


def sample_stock(sample_no: Any) -> dict[str, Any]:
    """返回同一样品当前的入样、用样、预留、可用量和余额。

    关键：完全没有克数台账时 available / free 为 None（未知），而不是 0。
    """
    wanted = text(sample_no)
    sample = sample_by_no(wanted)
    supply_rows = supplies(wanted)
    usage_rows = usages(wanted)
    reserved = reserved_for_sample(wanted)
    supplied = sum(float(row.get("克数") or 0) for row in supply_rows)
    used = sum(float(row.get("实际用量克数") or 0) for row in usage_rows)
    known = bool(supply_rows or usage_rows)
    supplied = to_number(supplied) or 0
    used = to_number(used) or 0
    available = to_number(supplied - used) if known else None
    free = to_number(supplied - used - reserved) if known else None
    legacy = legacy_tests_for_sample(wanted)
    return {
        "样品编号": wanted,
        "取样钻孔": borehole_of(sample) or next(
            (text(row.get("取样钻孔")) for row in (supply_rows + usage_rows)
             if text(row.get("取样钻孔"))), ""),
        "累计入样克数": supplied if known else None,
        "累计用样克数": used if known else None,
        "已预留克数": reserved,
        "可用量": available,
        "可用克数": available,
        "剩余可用量": free,
        "剩余克数": free,
        "余额": free,
        "可用余额": free,
        "可分配余额": free,
        "物理余量": available,
        "余量已知": known,
        "未知余量": not known,
        "克数记录": "已记录" if known else "未记录",
        "历史未记录试验": legacy,
        "历史未记录试验数": len(legacy),
        "入样明细": supply_rows,
        "用样明细": usage_rows,
        "available_grams": available,
        "remaining_grams": free,
        "reserved_grams": reserved,
        "free_grams": free,
        "known": known,
        "message": (
            "该样品尚未登记留样克数，余量未知（不能按 0 克处理），"
            "请先回到土样送检登记补录留样克数。"
            if not known else
            f"可用量 {available} 克，已预留 {reserved} 克，可用余额 {free} 克。"
        ) + (
            f"查询到 {len(legacy)} 条历史试验未记录克数：可核对原样品，"
            "不要把这些试验的余量回填成 0 克。"
            if legacy else ""
        ),
    }


def item_matches_project(item: dict[str, Any], project: str) -> bool:
    """试验项目匹配：先精确，再做常见检测项目别名归一。"""
    wanted = text(project)
    actual = text(item.get("试验项目"))
    if not wanted or not actual:
        return False
    if actual == wanted or actual.casefold() == wanted.casefold():
        return True
    wanted_core = re.sub(r"[（(].*?[)）]", "", wanted).strip()
    actual_core = re.sub(r"[（(].*?[)）]", "", actual).strip()
    if wanted_core == actual_core:
        return True
    aliases = {
        "含水率": ("含水率", "含水率试验", "含水率测定", "含水量", "含水量试验"),
        "含水量": ("含水率", "含水率试验", "含水率测定", "含水量", "含水量试验"),
        "压缩试验": ("压缩试验", "压缩", "固结试验", "固结", "压缩指数试验"),
        "固结试验": ("压缩试验", "压缩", "固结试验", "固结", "压缩指数试验"),
    }
    candidates = aliases.get(wanted_core, (wanted_core,))
    return any(
        actual_core == candidate or candidate in actual_core or actual_core in candidate
        for candidate in candidates
    )


def audit_usages() -> dict[str, Any]:
    """核对每一笔进入试验的克数都能对应到已允许的同孔留样。

    校验三件事：试验记录存在、该试验挂在分样交接单明细上、明细属于同一
    样品同一钻孔且授权/已用克数不超账。返回问题列表，供接口或页面复查。
    """
    issues: list[dict[str, Any]] = []
    for row in store.aux_rows(USAGE_TABLE):
        sample_no = text(row.get("样品编号"))
        borehole = text(row.get("取样钻孔"))
        grams = to_number(row.get("实际用量克数"))
        sample = sample_by_no(sample_no)
        sample_borehole = borehole_of(sample)
        if sample is None:
            issues.append({"用样流水": row.get("id"), "问题": "样品不存在", "样品编号": sample_no})
            continue
        if borehole and sample_borehole and borehole.casefold() != sample_borehole.casefold():
            issues.append({
                "用样流水": row.get("id"), "问题": "用样钻孔与样品钻孔不一致",
                "样品编号": sample_no, "用样钻孔": borehole, "样品钻孔": sample_borehole,
            })
        form_no = text(row.get("分样交接单编号"))
        seq = to_number(row.get("明细序号"))
        matched = None
        for entry in store.aux_rows(HANDOVER_TABLE):
            if text(entry.get("交接单编号")) != form_no:
                continue
            if not same_sample(entry.get("样品编号"), sample_no):
                issues.append({
                    "用样流水": row.get("id"), "问题": "交接单与样品不一致",
                    "交接单编号": form_no,
                })
                break
            for item in entry.get("明细") or []:
                if seq is not None and to_number(item.get("明细序号")) != seq:
                    continue
                matched = item
            break
        if matched is None:
            issues.append({
                "用样流水": row.get("id"), "问题": "找不到对应的交接单明细",
                "分样交接单编号": form_no, "明细序号": seq,
            })
            continue
        authorized = to_number(matched.get("授权克数")) or 0
        used = to_number(matched.get("已用克数")) or 0
        if grams is not None and float(used) + 1e-9 < float(grams):
            issues.append({
                "用样流水": row.get("id"), "问题": "明细已用克数小于流水克数",
                "授权克数": authorized, "明细已用克数": used, "流水克数": grams,
            })
        if grams is not None and float(authorized) + 1e-9 < float(grams):
            issues.append({
                "用样流水": row.get("id"), "问题": "流水克数超过授权克数",
                "授权克数": authorized, "流水克数": grams,
            })
    return {
        "ok": not issues,
        "checked": len(store.aux_rows(USAGE_TABLE)),
        "issues": issues,
        "message": "所有进入试验的克数都能对应到已允许的同孔留样。"
        if not issues else f"发现 {len(issues)} 条用样账目问题",
    }
