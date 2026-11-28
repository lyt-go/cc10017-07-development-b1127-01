"""分样交接单领域服务。

业务约定：
  * 一张分样交接单按检测项目批量领用同一样品的留样，明细逐项记录申请克数；
  * 接单只判断「本轮能否开做、哪项要等补样」，不改动可用量；
  * 室内试验真正开始时才按本次实际用量扣减，且只允许从交接单明细里已授权的份量扣；
  * 同一张交接单 / 同一份回执重复提交只生效一次；
  * 补样登记保留原缺口线索，不允许把账面缺口转嫁给其他钻孔的样品；
  * 历史样品没有记录克数时，可用量保持「未知」，不能按 0 克处理。

交接单与补样/用量流水放在 Store 的辅助台账里。它们参与业务计算，
但不作为独立业务模块进入 /api/overview 与 /api/health 的 18 模块口径。
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from typing import Any

from app.services import sample_stock as stock
from app.services.base import BaseModuleService
from app.store import store

HANDOVER_TABLE = stock.HANDOVER_TABLE

HANDOVER_LIST_FIELDS = [
    "交接单编号", "样品编号", "取样钻孔", "批次编号",
    "申请总克数", "明细摘要", "接办人", "申请日期", "备注说明",
]
STATUS_ORDER = ["待接单", "已接单", "部分可办", "待补样", "已完成"]

ITEM_PROJECT_KEYS = (
    "试验项目", "检测项目", "项目名称", "试验名称", "项目", "检测名称",
    "试验类型", "检测类型",
)
ITEM_GRAM_KEYS = (
    "申请克数", "申请用量", "申请用量克数", "计划克数", "计划用量克数",
    "领用克数", "领样克数", "计划用量", "申请量", "领用数量", "申请重量",
    "本次申请克数", "检测用量", "使用克数", "需用克数", "需要克数",
    "需求克数", "试验用量", "试验克数", "取样克数",
    "克数", "用量", "重量", "重量(g)", "重量（g）", "克数(g)", "克数（g）",
    "克", "g", "grams", "amount",
)
ITEM_TEST_KEYS = (
    "试验记录id", "试验记录ID", "试验编号", "检测编号", "试验单号",
    "关联试验编号", "test_id",
)
ITEM_SEQ_KEYS = ("明细序号", "交接单明细序号", "序号", "行号", "seq", "line")
ITEM_CEILING_KEYS = (
    "可接受克数", "最多可用克数", "上限克数", "允许克数", "最大克数",
    "可接受用量", "limit", "max_grams",
)
FORM_NO_INPUT_KEYS = stock.FORM_NO_KEYS + ("台账编号",)
BOREHOLE_INPUT_KEYS = ("取样钻孔", "钻孔编号", "所属钻孔", "borehole")
SAMPLE_INPUT_KEYS = stock.SAMPLE_NO_KEYS
RECEIPT_KEYS = ("回执编号", "接单回执编号", "接收回执编号", "签收编号", "receipt_no", "receipt")
OPERATOR_KEYS = ("接办人", "经办人", "operator")

def _text(value: Any) -> str:
    return stock.text(value)


def _today() -> str:
    return _dt.date.today().isoformat()


def _project_of(item: dict[str, Any]) -> str:
    return _text(stock.first_value(item, ITEM_PROJECT_KEYS))


def _grams_of(item: dict[str, Any]) -> float | int:
    return stock.to_number(stock.first_value(item, ITEM_GRAM_KEYS)) or 0


def _is_used(item: dict[str, Any]) -> bool:
    return _text(item.get("状态")) in ("已领用", "已完成")


def _is_authorized(item: dict[str, Any]) -> bool:
    return (
        stock.to_number(item.get("授权克数")) or 0
    ) > 0 and _text(item.get("状态")) in ("可开做", "已授权", "部分领用")


def _refresh_item(item: dict[str, Any]) -> None:
    authorized = stock.to_number(item.get("授权克数")) or 0
    used = stock.to_number(item.get("已用克数")) or 0
    requested = stock.to_number(item.get("申请克数")) or 0
    if _is_used(item):
        item["状态"] = "已领用"
        item["可开做"] = False
        item["待补样"] = False
        item["缺口克数"] = 0
        item["缺口"] = 0
        item["可领用克数"] = max(authorized - used, 0)
        item["可领克数"] = item["可领用克数"]
        item["可用克数"] = authorized
    elif authorized > 0:
        item["状态"] = "可开做"
        item["可开做"] = True
        item["待补样"] = False
        item["缺口克数"] = 0
        item["缺口"] = 0
        item["可领用克数"] = max(authorized - used, 0)
        item["可领克数"] = item["可领用克数"]
        item["可用克数"] = authorized
    elif _text(item.get("状态")) == "待补样":
        item["状态"] = "待补样"
        item["可开做"] = False
        item["待补样"] = True
        item["可领用克数"] = 0
        item["可领克数"] = 0
        item["缺口"] = item.get("缺口克数")
    else:
        item["状态"] = "待接单"
        item["可开做"] = False
        item["待补样"] = False
        item["可领用克数"] = 0
        item["可领克数"] = 0


def find_by_form_no(form_no: Any) -> dict[str, Any] | None:
    wanted = _text(form_no)
    if not wanted:
        return None
    for entry in store.aux_rows(HANDOVER_TABLE):
        if _text(entry.get("交接单编号")) == wanted:
            return entry
    for entry in store.aux_rows(HANDOVER_TABLE):
        if _text(entry.get("交接单编号")).casefold() == wanted.casefold():
            return entry
    return None


def find_by_id(entry_id: int) -> dict[str, Any] | None:
    entry = store.aux_find(HANDOVER_TABLE, entry_id)
    if entry is not None:
        return entry
    wanted = _text(entry_id)
    if wanted:
        return find_by_form_no(wanted)
    return None


def _items(entry: dict[str, Any]) -> list[dict[str, Any]]:
    return entry.setdefault("明细", [])


def authorize_resolved_item(
    sample_no: Any,
    project: Any,
    seq: Any = None,
    form_no: Any = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    """补样补齐缺口后，按当时可用余额重新授权一条明细（等接单状态）。"""
    current = stock.sample_stock(sample_no)
    free = current["可分配余额"]
    if free is None:
        return None, None, f"样品 {sample_no} 余量未知，不能授权"
    candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for handover in store.aux_rows(HANDOVER_TABLE):
        if form_no and _text(handover.get("交接单编号")) != _text(form_no):
            continue
        if not stock.same_sample(handover.get("样品编号"), sample_no):
            continue
        for item in _items(handover):
            if _text(item.get("状态")) not in ("待接单", "待补样"):
                continue
            if _text(item.get("状态")) == "待补样" and (
                    stock.to_number(item.get("缺口克数")) or 0) > 0:
                continue
            if project and not stock.item_matches_project(item, project):
                continue
            if seq not in (None, "") and stock.to_number(item.get("明细序号")) != stock.to_number(seq):
                continue
            candidates.append((handover, item))
    for handover, item in candidates:
        requested = _authorized_amount(item, free)
        if requested is None:
            continue
        item["授权克数"] = stock.to_number(requested)
        item["已用克数"] = stock.to_number(item.get("已用克数")) or 0
        item["缺口克数"] = 0
        item["状态"] = "可开做"
        item.pop("原因", None)
        _refresh_item(item)
        _decorate(handover)
        return handover, item, ""
    return None, None, ""


def authorized_item(
    sample_no: Any,
    project: Any,
    seq: Any = None,
    form_no: Any = None,
    test_id: Any = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """查找可用于某个检测项目的已授权明细。

    优先使用交接单里已指派的试验记录id，其次按单号 + 明细序号，最后按样品 + 项目。
    返回 (交接单, 明细, 失败说明)；失败说明是给调用方直接展示的措辞。
    """
    if form_no:
        handovers = [find_by_form_no(form_no)]
        handovers = [item for item in handovers if item is not None]
    else:
        handovers = [
            entry for entry in store.aux_rows(HANDOVER_TABLE)
            if stock.same_sample(entry.get("样品编号"), sample_no)
            and _text(entry.get("status")) != "已完成"
        ]
    seq_no = stock.to_number(seq) if seq not in (None, "") else None
    wanted_test = stock.to_number(test_id)
    if wanted_test is not None:
        for handover in handovers:
            for item in _items(handover):
                if stock.to_number(item.get("试验记录id")) != wanted_test:
                    continue
                if _is_used(item) or not _is_authorized(item):
                    continue
                return handover, item, None
    for handover in handovers:
        for item in _items(handover):
            if seq_no is not None and stock.to_number(item.get("明细序号")) != seq_no:
                continue
            if project and not stock.item_matches_project(item, project):
                continue
            if _is_used(item) or not _is_authorized(item):
                continue
            return handover, item, None
    if form_no and not handovers:
        return None, None, f"分样交接单 {form_no} 不存在"
    if seq_no is not None:
        return None, None, f"分样交接单中没有可领用的明细序号 {seq_no}"
    return None, None, (
        f"样品 {sample_no} 没有可用于「{project}」的已授权明细，"
        "请先提交分样交接单并接单"
    )


def item_for_test(test_id: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """按试验记录 id 反查它挂在哪张交接单的哪条明细上。"""
    wanted = stock.to_number(test_id)
    if wanted is None:
        return None, None
    for entry in store.aux_rows(HANDOVER_TABLE):
        for item in _items(entry):
            if stock.to_number(item.get("试验记录id")) == wanted:
                return entry, item
    return None, None


def _status_of(entry: dict[str, Any]) -> str:
    items = _items(entry)
    if items and all(_is_used(item) for item in items):
        return "已完成"
    if items and all(_is_authorized(item) or _is_used(item) for item in items):
        return "已接单"
    if any(_is_authorized(item) or _is_used(item) for item in items):
        return "部分可办"
    return "待补样" if any(_text(item.get("状态")) == "待补样" for item in items) else "待接单"


def _decorate(entry: dict[str, Any]) -> dict[str, Any]:
    """补充当前用量/待办视图，并推进明细与试验记录的双向状态。"""
    sample_no = entry.get("样品编号")
    current = stock.sample_stock(sample_no)
    items = _items(entry)
    for item in items:
        _refresh_item(item)
    pending_items = [item for item in items if not _is_used(item)]
    runnable = [item for item in pending_items if _is_authorized(item)]
    waiting = [item for item in pending_items if _text(item.get("状态")) == "待补样"]
    entry["申请总克数"] = sum(_grams_of(item) for item in items)
    entry["授权总克数"] = sum(stock.to_number(item.get("授权克数")) or 0 for item in items)
    entry["已用总克数"] = sum(stock.to_number(item.get("已用克数")) or 0 for item in items)
    gap_known = all(stock.to_number(item.get("缺口克数")) is not None for item in waiting)
    entry["缺口合计"] = (
        sum(stock.to_number(item.get("缺口克数")) or 0 for item in waiting)
        if gap_known else None
    )
    entry["明细摘要"] = "；".join(
        f"{_project_of(item)} {_grams_of(item)} 克（{_text(item.get('状态'))}）"
        for item in items
    )
    entry["可用量"] = current["可用量"]
    entry["可用余额"] = current["可用余额"]
    entry["余额"] = current["可用余额"]
    entry["剩余可用量"] = current["可用余额"]
    entry["已预留克数"] = current["已预留克数"]
    entry["累计入样克数"] = current["累计入样克数"]
    entry["累计用样克数"] = current["累计用样克数"]
    entry["余量已知"] = current["余量已知"]
    entry["本轮可开做项目"] = [_project_of(item) for item in runnable]
    entry["可开做项目"] = entry["本轮可开做项目"]
    entry["本轮能否开做"] = bool(runnable)
    entry["能否开做"] = bool(runnable)
    entry["待补样项目"] = [_project_of(item) for item in waiting]
    entry["剩下来等补样的项目"] = entry["待补样项目"]
    entry["等待补样项目"] = entry["待补样项目"]
    entry["待办项目"] = [
        {
            "明细序号": item.get("明细序号"),
            "试验项目": _project_of(item),
            "状态": _text(item.get("状态")),
            "申请克数": item.get("申请克数"),
            "授权克数": item.get("授权克数"),
            "已用克数": item.get("已用克数"),
            "缺口克数": item.get("缺口克数"),
        }
        for item in pending_items
    ]
    entry["待办项目数"] = len(pending_items)
    entry["本轮可开做"] = bool(runnable)
    entry["待补样数"] = len(waiting)
    entry["待补样明细"] = [
        {
            "明细序号": item.get("明细序号"),
            "试验项目": _project_of(item),
            "申请克数": item.get("申请克数"),
            "缺口克数": item.get("缺口克数"),
            "原因": item.get("原因", ""),
        }
        for item in waiting
    ]
    entry["可用明细"] = [
        {
            "明细序号": item.get("明细序号"),
            "试验项目": _project_of(item),
            "授权克数": item.get("授权克数"),
            "可领用克数": item.get("可领用克数"),
        }
        for item in runnable
    ]
    for item in items:
        test_id = stock.to_number(item.get("试验记录id"))
        if test_id is None:
            continue
        test = store.find("lab_test", int(test_id))
        if test is None:
            continue
        if stock.to_number(test.get("实际用量克数")) is None:
            item["试验状态"] = test.get("status")
            item["试验编号"] = test.get("试验编号")
        if test.get("status") == "需重做" and _is_used(item):
            # 返工不自动增加授权，回执仍从原单缺口处理；只标记提示。
            item["返工提示"] = f"试验 {test.get('试验编号')} 需重做，请按新单重新领用"
    entry["status"] = _status_of(entry)
    entry["pending"] = entry["status"] != "已完成"
    entry["abnormal"] = (
        not current["余量已知"] and bool(pending_items)
    ) or (entry["缺口合计"] or 0) > 0
    return entry


def accept_handover(
    entry: dict[str, Any],
    *,
    receipt_no: str = "",
    operator: str = "",
) -> tuple[dict[str, Any], str]:
    """接单：按检测项目逐项判断本轮能否开做，授权量不超过样品当时可用余额。"""
    if operator:
        entry["接办人"] = operator
    entry.setdefault("接单回执记录", [])
    receipt_no = _text(receipt_no)

    if receipt_no:
        for past in entry["接单回执记录"]:
            if _text(past.get("回执编号")) == receipt_no:
                return _decorate(entry), (
                    f"回执 {receipt_no} 已处理过，本次不重复接单/预留："
                    f"{past.get('结论', '')}"
                )

    current = stock.sample_stock(entry.get("样品编号"))
    free = current["可分配余额"]
    entry["接单可用量"] = current["可用量"]
    entry["接单可用余额"] = free
    entry["最近接单日期"] = _today()

    if free is None:
        # 未知余量绝不能当成 0 克：所有未领用明细保持等补样，并明确提示查询原样品。
        for item in _items(entry):
            if _is_used(item):
                continue
            item["授权克数"] = 0
            item["已用克数"] = stock.to_number(item.get("已用克数")) or 0
            item["缺口克数"] = None
            item["状态"] = "待补样"
            item["原因"] = "样品留样克数未记录，余量未知"
            _refresh_item(item)
            item["缺口克数"] = None
            item["原因"] = "样品留样克数未记录，余量未知"
        entry["status"] = "待补样"
        entry["pending"] = True
        entry["abnormal"] = True
        message = (
            f"样品 {entry.get('样品编号')} 没有克数记录，余量未知（不能按 0 克处理），"
            "本轮不能开做；请查询原样品并回到土样送检登记补录留样。"
        )
        result = {
            "回执编号": receipt_no,
            "本轮可开做": [],
            "待补样": [_project_of(item) for item in _items(entry)],
            "缺口合计": None,
            "结论": message,
        }
        entry["接单回执记录"].append({**result, "日期": _today(), "结论": message})
        entry["最近接单结果"] = result
        return _decorate(entry), message

    balance = float(free)
    for item in _items(entry):
        if _is_used(item):
            _refresh_item(item)
            continue
        requested = float(_grams_of(item))
        authorized = stock.to_number(item.get("授权克数")) or 0
        used = stock.to_number(item.get("已用克数")) or 0
        if authorized > 0:
            # 已授权份量已经在可用余额里作为预留扣过，重接单不重复占用。
            _refresh_item(item)
            continue
        if requested <= 0:
            item["状态"] = "待补样"
            item["缺口克数"] = 0
            item["原因"] = "申请克数必须大于 0"
            _refresh_item(item)
            item["缺口克数"] = 0
            continue
        granted = _authorized_amount(item, balance)
        if granted is not None:
            item["授权克数"] = stock.to_number(granted)
            item["已用克数"] = used
            item["缺口克数"] = 0
            item.pop("原因", None)
            _refresh_item(item)
            balance -= float(granted)
        else:
            gap = requested - max(balance, 0.0)
            item["授权克数"] = 0
            item["已用克数"] = used
            item["状态"] = "待补样"
            item["缺口克数"] = stock.to_number(gap) or 0
            item["原因"] = "同一样品可用余额不足，等补样"
            _refresh_item(item)
            item["缺口克数"] = stock.to_number(gap) or 0
            item["原因"] = "同一样品可用余额不足，等补样"

    _decorate(entry)
    runnable = [item for item in _items(entry) if _is_authorized(item) and not _is_used(item)]
    waiting = [item for item in _items(entry) if _text(item.get("状态")) == "待补样"]
    gap_total = sum(stock.to_number(item.get("缺口克数")) or 0 for item in waiting)
    parts: list[str] = []
    if runnable:
        parts.append(
            "本轮可开做 " + str(len(runnable)) + " 项："
            + "、".join(
                f"{_project_of(item)}（{item.get('授权克数')} 克）" for item in runnable
            )
        )
    else:
        parts.append("本轮没有可开做的项目")
    if waiting:
        parts.append(
            "待补样 " + str(len(waiting)) + " 项："
            + "、".join(
                f"{_project_of(item)}（缺口 {item.get('缺口克数')} 克）"
                for item in waiting
            )
        )
    else:
        parts.append("没有待补样项目")
    parts.append(
        f"样品 {entry.get('样品编号')} 可用量 {current['可用量']} 克，"
        f"接单后可用余额 {stock.sample_stock(entry.get('样品编号'))['可用余额']} 克"
    )
    message = "；".join(parts) + "。"
    result = {
        "回执编号": receipt_no,
        "本轮可开做": [
            {
                "明细序号": item.get("明细序号"),
                "试验项目": _project_of(item),
                "授权克数": item.get("授权克数"),
            }
            for item in runnable
        ],
        "待补样": [
            {
                "明细序号": item.get("明细序号"),
                "试验项目": _project_of(item),
                "申请克数": item.get("申请克数"),
                "缺口克数": item.get("缺口克数"),
            }
            for item in waiting
        ],
        "待补样项目": [_project_of(item) for item in waiting],
        "缺口合计": gap_total,
        "本轮能否开做": bool(runnable),
        "结论": message,
    }
    entry["接单回执记录"].append({**result, "日期": _today(), "回执编号": receipt_no})
    entry["最近接单结果"] = result
    return _decorate(entry), message


def supplement(
    entry: dict[str, Any],
    values: dict[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    """在交接单上直接补样：仍按同一批次的缺口登记，补足后等重新接单。"""
    grams = stock.to_number(stock.first_value(
        values, stock.SUPPLY_GRAM_KEYS + ("补样克数", "补采克数", "补录克数")))
    if grams is None:
        return None, "补样登记缺少补样克数"
    if float(grams) <= 0:
        return None, "补样克数必须大于 0"
    sample_no = _text(entry.get("样品编号"))
    borehole = _text(entry.get("取样钻孔"))
    given_borehole = _text(stock.first_value(values, BOREHOLE_INPUT_KEYS))
    if given_borehole and borehole and given_borehole.casefold() != borehole.casefold():
        return None, (
            f"补样钻孔 {given_borehole} 与交接单样品 {sample_no} 的取样钻孔 "
            f"{borehole} 不一致，不能跨钻孔补样"
        )
    seq = stock.to_number(stock.first_value(values, ITEM_SEQ_KEYS))
    targets = _items(entry)
    if seq is not None:
        targets = [item for item in targets if stock.to_number(item.get("明细序号")) == seq]
    waiting = [item for item in targets if _text(item.get("状态")) == "待补样"]
    if not waiting:
        return None, f"分样交接单 {entry.get('交接单编号')} 当前没有待补样明细"
    target = waiting[0]
    gap_before = stock.to_number(target.get("缺口克数"))
    original_gap = stock.to_number(stock.first_value(
        values, ("原缺口克数", "原缺口", "缺口克数", "缺口")))
    if original_gap is None:
        original_gap = gap_before
    supply = stock.record_supply(
        sample_no=sample_no,
        grams=grams,
        borehole=borehole,
        kind="补样",
        batch_no=_text(entry.get("批次编号")),
        form_no=_text(entry.get("交接单编号")),
        item_seq=target.get("明细序号"),
        original_gap=original_gap,
        operator=_text(stock.first_value(values, ("登记人", "接办人", "operator"))),
        remark=_text(values.get("备注说明")),
        source="交接单补样",
    )
    entry.setdefault("补样记录", []).append({
        "补样流水": supply["id"],
        "克数": grams,
        "原缺口克数": original_gap,
        "关联明细序号": target.get("明细序号"),
        "登记日期": supply["登记日期"],
        "登记人": supply["登记人"],
    })
    target["原缺口克数"] = original_gap
    target["已补克数"] = (stock.to_number(target.get("已补克数")) or 0) + float(grams)
    target["最近补样日期"] = supply["登记日期"]
    remaining = max(float(gap_before or 0) - float(grams), 0)
    target["缺口克数"] = stock.to_number(remaining) or 0
    if remaining > 0:
        target["状态"] = "待补样"
        target["原因"] = f"仍差 {target['缺口克数']} 克"
    else:
        target["状态"] = "待接单"
        target.pop("原因", None)
    _refresh_item(target)
    _decorate(entry)
    current = stock.sample_stock(sample_no)
    return entry, (
        f"分样交接单 {entry.get('交接单编号')} 第 {target.get('明细序号')} 项"
        f"（{_project_of(target)}）已补样 {grams} 克，原缺口 {original_gap} 克；"
        f"样品 {sample_no} 可用量 {current['可用量']} 克，"
        f"可用余额 {current['可用余额']} 克。"
        + ("缺口已补齐，请重新接单后再开始试验。" if remaining <= 0
           else f"仍差 {target['缺口克数']} 克待补。")
    )


def _parse_item_text(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if not text:
        return None
    # 含水率:80 / 含水率 80克 / 含水率(80g) / 含水率*80
    match = re.match(
        r"^(?P<project>[^:：,，;；*]*?)\s*[：:,，;；*]?\s*(?P<grams>-?\d+(?:\.\d+)?)\s*(?:克|g|G|kg)?$",
        text,
    )
    if not match:
        return None
    return {
        "试验项目": match.group("project").strip(),
        "申请克数": stock.to_number(match.group("grams")),
    }


def _normalize_items(values: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    raw = None
    for key in ("明细", "检测项目明细", "项目明细", "领用明细", "items", "details"):
        if values.get(key) not in (None, "", []):
            raw = values.get(key)
            break
    items: list[dict[str, Any]] = []

    if raw is None:
        project = stock.first_value(values, ITEM_PROJECT_KEYS)
        grams = stock.first_value(values, ITEM_GRAM_KEYS)
        if project not in (None, "") and grams not in (None, ""):
            projects = [_text(project)]
            gram_values = [grams]
            if isinstance(project, str) and re.search(r"[,，;；、]", project):
                projects = [
                    part.strip() for part in re.split(r"[,，;；、]", project) if part.strip()
                ]
                gram_values = [
                    part.strip()
                    for part in re.split(r"[,，;；、]", str(grams))
                    if part.strip()
                ]
            for index, name in enumerate(projects):
                item_grams = gram_values[index] if index < len(gram_values) else (grams if len(projects) == 1 else None)
                items.append({"试验项目": name, "申请克数": item_grams})
        else:
            raw = values.get("检测项目") if values.get("检测项目") not in (None, "", []) else None

    if raw is not None:
        payload = raw
        if isinstance(payload, str):
            stripped = payload.strip()
            if stripped.startswith("[") or stripped.startswith("{"):
                try:
                    payload = json.loads(stripped)
                except json.JSONDecodeError:
                    payload = None
            if payload is None or isinstance(payload, str):
                pieces = [piece for piece in re.split(r"[;；\n]+", stripped) if piece.strip()]
                payload = pieces if len(pieces) > 1 else [
                    piece for piece in re.split(r"[,，、]", stripped) if piece.strip()
                ]
        if isinstance(payload, dict):
            payload = [payload]
        if isinstance(payload, list):
            for entry in payload:
                if isinstance(entry, str):
                    parsed = _parse_item_text(entry)
                    if parsed:
                        items.append(parsed)
                elif isinstance(entry, dict):
                    items.append(dict(entry))

    normalized: list[dict[str, Any]] = []
    for item in items:
        project = _project_of(item)
        if not project:
            return [], "明细缺少试验项目"
        grams = stock.to_number(stock.first_value(item, ITEM_GRAM_KEYS))
        if grams is None:
            return [], f"明细「{project}」缺少可识别的申请克数"
        if float(grams) <= 0:
            return [], f"明细「{project}」申请克数必须大于 0"
        ceiling = stock.to_number(stock.first_value(item, ITEM_CEILING_KEYS))
        if ceiling is not None and float(ceiling) <= 0:
            return [], f"明细「{project}」可接受克数必须大于 0"
        normalized.append({
            "试验项目": project,
            "检测项目": project,
            "申请克数": grams,
            "申请用量": grams,
            "可接受克数": ceiling,
            "上限克数": ceiling,
            "授权克数": 0,
            "已用克数": 0,
            "缺口克数": 0,
            "状态": "待接单",
            "可开做": False,
            "待补样": False,
            "试验记录id": stock.first_value(item, ITEM_TEST_KEYS),
            "回执编号": "",
            "备注说明": _text(item.get("备注说明")),
        })
    if not normalized:
        return [], "分样交接单至少需要一条检测项目明细"
    return normalized, None


def _authorized_amount(item: dict[str, Any], balance: Any) -> float | None:
    """一条明细最终能授权多少克：申请克数、可用余额、可接受上限取最小。"""
    if balance is None:
        return None
    requested = float(_grams_of(item))
    ceiling = stock.to_number(item.get("可接受克数"))
    if ceiling is not None and 0 < float(ceiling) < requested:
        requested = float(ceiling)
    if requested <= 0 or float(balance) + 1e-9 < requested:
        return None
    return requested


def _find_identical(sample_no: str, items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """没有携带单号时的兜底去重：同一样品、同一天、同一组项目与克数视为同一次提交。"""
    today = _today()
    signature = sorted(
        (_project_of(item), float(stock.to_number(item.get("申请克数")) or 0))
        for item in items
    )
    for entry in store.aux_rows(HANDOVER_TABLE):
        if not stock.same_sample(entry.get("样品编号"), sample_no):
            continue
        if _text(entry.get("申请日期")) != today:
            continue
        # 已完成的单不再拦截同内容的再次申请（后续补做/返工是新的一次领用）。
        if _status_of(entry) == "已完成":
            continue
        other = sorted(
            (_project_of(item), float(stock.to_number(item.get("申请克数")) or 0))
            for item in _items(entry)
        )
        if other == signature:
            return entry
    return None


def _next_form_no() -> str:
    today = _dt.date.today().strftime("%Y%m%d")
    serial = len(store.aux_rows(HANDOVER_TABLE)) + 1
    while True:
        candidate = f"FY-{today}-{serial:03d}"
        if find_by_form_no(candidate) is None:
            return candidate
        serial += 1


def create_handover(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    sample_no = _text(stock.first_value(values, SAMPLE_INPUT_KEYS))
    if not sample_no:
        return None, "缺少必填字段：样品编号"
    sample = stock.sample_by_no(sample_no)
    if sample is None:
        return None, f"样品 {sample_no} 未在土样采集登记，不能生成分样交接单"

    items, error = _normalize_items(values)
    if error:
        return None, error

    # 先核对钻孔：任何跨钻孔的借扣尝试都在去重之前拒绝。
    sample_borehole = stock.borehole_of(sample)
    given_borehole = _text(stock.first_value(values, BOREHOLE_INPUT_KEYS))
    if given_borehole and sample_borehole and given_borehole.casefold() != sample_borehole.casefold():
        return None, (
            f"交接单取样钻孔 {given_borehole} 与样品 {sample_no} 的取样钻孔 "
            f"{sample_borehole} 不一致，不能跨钻孔借扣"
        )
    supplied = stock.supplies(sample_no)
    supplied_borehole = next(
        (_text(row.get("取样钻孔")) for row in supplied
         if _text(row.get("取样钻孔"))),
        "",
    )
    if supplied_borehole and given_borehole and \
            supplied_borehole.casefold() != given_borehole.casefold():
        return None, (
            f"样品 {sample_no} 的留样登记在钻孔 {supplied_borehole}，"
            f"不能按钻孔 {given_borehole} 借扣差额"
        )

    explicit_form = _text(stock.first_value(values, FORM_NO_INPUT_KEYS))
    form_no = explicit_form or _next_form_no()
    existing = find_by_form_no(form_no)
    if existing is None and not explicit_form:
        existing = _find_identical(sample_no, items)
        if existing is not None:
            form_no = _text(existing.get("交接单编号"))

    if existing is None and not explicit_form:
        # 同一批次可以分几次把不同检测项目报上来：并到同一张交接单，而不是各开一张。
        batch_no = _text(values.get("批次编号"))
        if batch_no:
            for candidate in store.aux_rows(HANDOVER_TABLE):
                if not stock.same_sample(candidate.get("样品编号"), sample_no):
                    continue
                if _text(candidate.get("批次编号")) != batch_no:
                    continue
                if _status_of(candidate) == "已完成":
                    continue
                existing = candidate
                form_no = _text(candidate.get("交接单编号"))
                break

    if existing is not None:
        merged = False
        known = [
            (_project_of(item), float(stock.to_number(item.get("申请克数")) or 0))
            for item in _items(existing)
        ]
        for item in items:
            signature = (_project_of(item), float(stock.to_number(item.get("申请克数")) or 0))
            if signature in known:
                continue
            item["明细序号"] = len(_items(existing)) + 1
            item["归属交接单编号"] = form_no
            _items(existing).append(item)
            known.append(signature)
            merged = True
        if merged:
            _, message = accept_handover(
                existing,
                receipt_no=_text(stock.first_value(values, RECEIPT_KEYS)),
                operator=_text(stock.first_value(values, OPERATOR_KEYS)),
            )
            return existing, (
                f"分样交接单 {form_no} 已并入同批次新项目并重新接单：{message}"
            )
        _decorate(existing)
        return existing, (
            f"分样交接单 {form_no} 已登记，同一张单重复提交不再重复生成/扣减；"
            "如需继续请直接接单或补样后重新接单"
        )

    entry: dict[str, Any] = {
        "id": stock._next_id(HANDOVER_TABLE),
        "交接单编号": form_no,
        "样品编号": sample_no,
        "取样钻孔": sample_borehole or given_borehole,
        "批次编号": _text(values.get("批次编号"))
        or f"PC-{_dt.date.today().strftime('%Y%m%d')}-{stock._next_id(HANDOVER_TABLE):03d}",
        "明细": items,
        "接办人": _text(stock.first_value(values, OPERATOR_KEYS)),
        "申请日期": _text(values.get("申请日期")) or _today(),
        "接单日期": "",
        "接单回执记录": [],
        "最近接单结果": None,
        "备注说明": _text(values.get("备注说明")),
        "status": "待接单",
        "pending": True,
        "abnormal": False,
    }
    for item in entry["明细"]:
        item["明细序号"] = entry["明细"].index(item) + 1
        item["归属交接单编号"] = form_no
    store.aux_rows(HANDOVER_TABLE).append(entry)

    # 提交即接单：一次性判断整批明细本轮能否开做、哪项等补样。
    # 授权只算预留，真正的克数扣减发生在室内试验「开始试验」时。
    preview = stock.sample_stock(sample_no)
    entry["创建时可用量"] = preview["可用量"]
    entry["创建时可用余额"] = preview["可用余额"]
    entry["最近提交结果"] = _decorate(entry).get("最近接单结果")
    _, accept_message = accept_handover(
        entry,
        receipt_no=_text(stock.first_value(values, RECEIPT_KEYS)),
        operator=entry.get("接办人") or "",
    )
    return entry, f"分样交接单 {form_no} 已登记并接单：{accept_message}"


class SplitHandoverService(BaseModuleService):
    MODULE = "split_handover"
    ENTITY = "分样交接单"
    LIST_FIELDS = HANDOVER_LIST_FIELDS
    REQUIRED_FIELDS = ["样品编号"]
    STATUS_ORDER = STATUS_ORDER
    ACTION_RULES = {
        "接单": "已接单",
        "确认接单": "已接单",
        "复核接单": "已接单",
        "重新接单": "已接单",
        "补样后重新接单": "已接单",
    }
    NEGATIVE_ACTIONS: list[str] = []

    def rows(self) -> list[dict[str, Any]]:
        return store.aux_rows(HANDOVER_TABLE)

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(self.rows())
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in _text(row.get(field)).casefold()
                ]
        if keyword:
            rows = [
                row for row in rows
                if keyword.casefold() in _text(row.get(self.LIST_FIELDS[0])).casefold()
                or keyword.casefold() in _text(row.get("样品编号")).casefold()
            ]
        if status:
            rows = [row for row in rows if _decorate(row).get("status") == status]
        for row in rows:
            _decorate(row)
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = find_by_id(entry_id)
        return _decorate(entry) if entry is not None else None

    def submit(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """登记并上报一张分样交接单，返回既定返回值得给路由层用。"""
        return create_handover(values)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, message = create_handover(values)
        if entry is None:
            return None, [message]
        entry["_create_message"] = message
        return entry, []

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = find_by_id(entry_id)
        if entry is None:
            return None, f"分样交接单 {entry_id} 不存在"
        values = values or {}
        if action in self.ACTION_RULES or action in (
            "接单", "发送回执", "提交回执", "确认领用", "接收", "签收", "接单回执",
            "响应", "接办", "接收回执", "处理回执",
        ):
            receipt_no = _text(stock.first_value(values, RECEIPT_KEYS))
            operator = _text(stock.first_value(values, OPERATOR_KEYS))
            entry, message = accept_handover(
                entry, receipt_no=receipt_no, operator=operator)
            return entry, message
        if action in (
            "补样", "补样登记", "补采", "补采缺额", "补样后重新接单",
            "登记补样", "补采登记", "补足缺口",
        ):
            if action == "补样后重新接单":
                entry, message = supplement(entry, values)
                if entry is None:
                    return None, message
                return accept_handover(entry, receipt_no=_text(stock.first_value(values, RECEIPT_KEYS)))
            return supplement(entry, values)
        if action in ("完成交接", "关闭交接单"):
            entry["status"] = "已完成"
            entry["pending"] = False
            return _decorate(entry), f"分样交接单 {entry.get('交接单编号')} 已完成"
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
