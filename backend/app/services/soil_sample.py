"""土样采集领域服务：送检登记时登记留样克数，缺额时在原样品上补采。"""
from __future__ import annotations

from typing import Any

from app.services import sample_stock as stock
from app.services import split_handover as handover
from app.services.base import BaseModuleService
from app.store import store

SUPPLY_ACTIONS = (
    "送检登记", "留样登记", "入样登记", "补样登记", "补采登记", "补采缺额",
    "补录留样", "补录克数", "登记留样", "入库登记", "入样", "入库", "补录", "留样",
)
QUERY_ACTIONS = ("查询原样品", "查询余量", "查留样")


def _supply_grams(values: dict[str, Any]) -> float | int | None:
    keys = stock.SUPPLY_GRAM_KEYS + (
        "可用量", "剩余可用量", "剩余克数", "本次补样克数", "补录克数",
    )
    return stock.to_number(stock.first_value(values, keys))


def _given_grams(values: dict[str, Any]) -> bool:
    """请求里是否明确带了克数：即使填的是 0，也视为一次明确的入样登记。"""
    keys = stock.SUPPLY_GRAM_KEYS + ("可用量", "本次补样克数", "补录克数")
    return any(
        stock.text(values.get(key)) != ""
        for key in keys
        if key in values
    )


def _supply_context(values: dict[str, Any]) -> tuple[str, int | None, float | int | None]:
    form_no = stock.text(stock.first_value(
        values, ("关联交接单编号", "分样交接单编号", "交接单编号", "交接单号")))
    seq = stock.to_number(stock.first_value(
        values, ("关联明细序号", "明细序号", "交接单明细序号", "序号")))
    original_gap = stock.to_number(stock.first_value(
        values, ("原缺口克数", "原缺口", "缺口克数", "缺口", "欠样克数")))
    return form_no, (int(seq) if seq is not None else None), original_gap


def _linked_item(form_no: str, seq: int | None, sample_no: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    form = handover.find_by_form_no(form_no)
    if form is None:
        return None, None, f"关联的分样交接单 {form_no} 不存在"
    if not stock.same_sample(form.get("样品编号"), sample_no):
        return None, None, (
            f"分样交接单 {form_no} 属于样品 {form.get('样品编号')}，"
            f"不能在样品 {sample_no} 上补样"
        )
    targets = handover._items(form)
    if seq is not None:
        targets = [item for item in targets if stock.to_number(item.get("明细序号")) == seq]
        if not targets:
            return form, None, f"分样交接单 {form_no} 没有明细序号 {seq}"
    waiting = [item for item in targets if stock.text(item.get("状态")) == "待补样"]
    if waiting:
        return form, waiting[0], ""
    return form, (targets[0] if targets else None), ""


def _sample_grams_history(sample_no: str) -> dict[str, Any]:
    entry = stock.sample_by_no(sample_no)
    result = stock.sample_stock(sample_no)
    # 只回显样品的识别字段，避免把整个台账对象塞回去造成循环引用。
    result["样品"] = {
        "id": entry.get("id"),
        "样品编号": entry.get("样品编号"),
        "取样钻孔": entry.get("取样钻孔"),
        "取样深度(m)": entry.get("取样深度(m)"),
        "样品类型": entry.get("样品类型"),
        "status": entry.get("status"),
    } if entry else None
    return result


class SoilSampleService(BaseModuleService):
    MODULE = "soil_sample"
    ENTITY = "土样档案"
    LIST_FIELDS = [
        "样品编号", "取样钻孔", "取样深度(m)", "样品类型", "取样方法",
        "留样克数", "取样人", "取样日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["样品编号", "取样钻孔", "取样深度(m)"]
    STATUS_ORDER = ["待取样", "已取样", "已送检", "检测完成"]
    ACTION_RULES = {
        "登记样品": "已取样",
        "送检登记": "已送检",
        "留样登记": "已送检",
        "入样登记": "已送检",
        "补录留样": "已送检",
        "补样登记": "已送检",
        "补采登记": "已送检",
        "确认结果": "检测完成",
    }
    NEGATIVE_ACTIONS: list[str] = []
    FIELD_ALIASES = {
        "样品编号": ("土样编号", "样品号", "样品"),
        "取样钻孔": ("钻孔编号", "所属钻孔"),
        "取样深度(m)": ("取样深度", "深度"),
        "样品类型": ("土样类型",),
    }

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        values = self._with_aliases(values)
        grams = _supply_grams(values)
        if grams is not None and float(grams) < 0:
            return None, ["留样克数不能为负"]
        entry, missing = super().create_entry(values)
        if entry is None:
            return None, missing
        entry["留样克数"] = grams
        entry["余量记录"] = "已记录" if grams is not None else "未记录"
        if grams is not None:
            stock.record_supply(
                sample_no=str(entry.get("样品编号") or ""),
                grams=grams,
                borehole=str(entry.get("取样钻孔") or ""),
                kind="送检留样",
                operator=str(entry.get("取样人") or values.get("取样人") or ""),
                remark="登记样品时同步入样",
            )
        return entry, []

    def _attach_stock(self, entry: dict[str, Any]) -> dict[str, Any]:
        """把留样台账的当前读数挂到土样记录上，未知余量保持 None，不回填 0。"""
        sample_no = str(entry.get("样品编号") or "")
        snapshot = stock.sample_stock(sample_no)
        entry["可用量"] = snapshot["可用量"]
        entry["可用余额"] = snapshot["可用余额"]
        entry["余量已知"] = snapshot["余量已知"]
        entry["累计入样克数"] = snapshot["累计入样克数"]
        entry["累计用样克数"] = snapshot["累计用样克数"]
        entry["已预留克数"] = snapshot["已预留克数"]
        entry["历史未记录试验数"] = snapshot["历史未记录试验数"]
        entry["留样查询"] = {
            "可用量": snapshot["可用量"],
            "可用余额": snapshot["可用余额"],
            "余量已知": snapshot["余量已知"],
            "message": snapshot["message"],
            "历史未记录试验": snapshot["历史未记录试验"],
        }
        if snapshot["余量已知"]:
            entry["留样克数"] = snapshot["累计入样克数"]
            entry["余量记录"] = "已记录"
        return entry

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self._attach_stock(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        return self._attach_stock(entry) if entry is not None else None

    def stock_snapshot(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        return _sample_grams_history(str(entry.get("样品编号") or ""))

    def supplement(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """送检/补样登记：只登记在同一个样品、同一钻孔上，并保留原缺口线索。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        sample_no = stock.text(entry.get("样品编号"))
        sample_borehole = stock.text(entry.get("取样钻孔"))
        given_borehole = stock.text(stock.first_value(
            values, ("取样钻孔", "钻孔编号", "所属钻孔", "borehole")))
        if given_borehole and sample_borehole and \
                given_borehole.casefold() != sample_borehole.casefold():
            return None, (
                f"入样钻孔 {given_borehole} 与样品 {sample_no} 的取样钻孔 "
                f"{sample_borehole} 不一致，不能把其他钻孔的留样记到本样品"
            )

        grams = _supply_grams(values)
        action = stock.text(values.get("_action")) or "送检登记"
        form_no, seq, declared_gap = _supply_context(values)

        if grams is None:
            # 未提供克数：允许登记/送检，但余量保持「未记录」，绝不回填 0。
            current = stock.sample_stock(sample_no)
            entry["status"] = self.ACTION_RULES.get(action, "已送检")
            entry["pending"] = True
            if current["余量已知"]:
                entry["留样克数"] = current["累计入样克数"]
                entry["余量记录"] = "已记录"
                return entry, (
                    f"样品 {sample_no} 已{action}，本次未新增克数；"
                    f"累计入样 {current['累计入样克数']} 克，可用量 {current['可用量']} 克。"
                )
            entry["留样克数"] = None
            entry["余量记录"] = "未记录"
            entry["留样查询"] = {
                "可用量": current["可用量"],
                "可用余额": current["可用余额"],
                "余量已知": False,
                "message": current["message"],
                "历史未记录试验": current["历史未记录试验"],
            }
            return entry, (
                f"样品 {sample_no} 已{action}，但未登记克数，剩余留样仍为未知（不是 0 克）；"
                "可用「查询原样品」核对历史试验，并补录留样克数。"
            )

        if float(grams) <= 0:
            return None, "留样/补样克数必须大于 0"

        linked_form = None
        linked_item = None
        original_gap = declared_gap
        if form_no:
            linked_form, linked_item, reason = _linked_item(form_no, seq, sample_no)
            if linked_form is None:
                return None, reason
            if linked_item is not None:
                linked_item["归属交接单编号"] = linked_form.get("交接单编号")
                if original_gap is None:
                    original_gap = stock.to_number(linked_item.get("缺口克数"))
                if linked_form.get("取样钻孔") and sample_borehole and \
                        stock.text(linked_form.get("取样钻孔")).casefold() != sample_borehole.casefold():
                    return None, "分样交接单取样钻孔与样品取样钻孔不一致，不能补样"

        supply = stock.record_supply(
            sample_no=sample_no,
            grams=grams,
            borehole=sample_borehole,
            kind="补样" if (form_no or original_gap is not None or "补" in action) else "送检留样",
            batch_no=stock.text(values.get("批次编号")),
            form_no=form_no,
            item_seq=seq,
            original_gap=original_gap,
            operator=stock.text(stock.first_value(
                values, ("登记人", "取样人", "接办人", "operator"))) or stock.text(entry.get("取样人")),
            remark=stock.text(values.get("备注说明")),
            source=action,
        )

        if linked_form is not None:
            linked_form.setdefault("补样记录", []).append({
                "补样流水": supply["id"],
                "克数": grams,
                "原缺口克数": original_gap,
                "关联明细序号": seq,
                "登记日期": supply["登记日期"],
                "登记人": supply["登记人"],
            })
            if linked_item is not None:
                gap_before = stock.to_number(linked_item.get("缺口克数")) or 0
                linked_item["原缺口克数"] = (
                    original_gap if original_gap is not None else gap_before)
                linked_item["已补克数"] = (
                    stock.to_number(linked_item.get("已补克数")) or 0) + float(grams)
                linked_item["最近补样日期"] = supply["登记日期"]
                remaining_gap = max(float(gap_before) - float(grams), 0)
                linked_item["缺口克数"] = stock.to_number(remaining_gap) or 0
                if remaining_gap > 0:
                    linked_item["状态"] = "待补样"
                    linked_item["原因"] = f"仍差 {linked_item['缺口克数']} 克"
                else:
                    # 缺口已补齐，转为待重新接单；正式授权仍由接单动作按当时余额决定。
                    linked_item["状态"] = "待接单"
                    linked_item.pop("原因", None)
                handover._refresh_item(linked_item)
            linked_form.setdefault("接单回执记录", [])
            handover._decorate(linked_form)

        current = stock.sample_stock(sample_no)
        entry["留样克数"] = current["累计入样克数"]
        entry["可用量"] = current["可用量"]
        entry["可用余额"] = current["可用余额"]
        entry["余量已知"] = True
        entry["余量记录"] = "已记录"
        entry["status"] = self.ACTION_RULES.get(action, "已送检")
        entry["pending"] = True
        entry["conclusion"] = (
            f"已登记 {grams} 克，累计入样 {current['累计入样克数']} 克，"
            f"可用量 {current['可用量']} 克，可用余额 {current['可用余额']} 克。"
        )
        if original_gap is not None:
            entry["conclusion"] += (
                f"本次对应原缺口 {original_gap} 克"
                + (f"（交接单 {form_no} 第 {seq} 项）" if form_no and seq else "")
                + "。"
            )
        return entry, f"{self.ENTITY}{sample_no}已{action}：" + entry["conclusion"]

    def _supplement_stock(self, entry: dict[str, Any]) -> dict[str, Any]:
        snapshot = stock.sample_stock(entry.get("样品编号"))
        entry["可用量"] = snapshot["可用量"]
        entry["可用余额"] = snapshot["可用余额"]
        entry["余量已知"] = snapshot["余量已知"]
        return entry

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = dict(values or {})
        has_grams = _given_grams(values)
        if has_grams and action not in QUERY_ACTIONS:
            # 「登记样品/送检登记」等动作只要带了克数，就走入样/补样台账。
            values["_action"] = action if action in self.ACTION_RULES else "送检登记"
            entry, message = self.supplement(entry_id, values)
            if entry is not None:
                self._supplement_stock(entry)
            return entry, message
        if action in QUERY_ACTIONS:
            snapshot = self.stock_snapshot(entry_id)
            if snapshot is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            entry = store.find(self.MODULE, entry_id)
            entry["留样查询"] = snapshot
            entry["历史未记录试验"] = snapshot.get("历史未记录试验", [])
            entry["可用量"] = snapshot.get("可用量")
            entry["可用余额"] = snapshot.get("可用余额")
            entry["余量已知"] = snapshot.get("余量已知")
            return entry, str(snapshot.get("message") or "")
        if action in SUPPLY_ACTIONS or "补样" in action or "补采" in action:
            values["_action"] = action
            entry, message = self.supplement(entry_id, values)
            if entry is not None:
                self._supplement_stock(entry)
            return entry, message
        if action in ("分样交接", "批量领用", "提交分样交接单", "提交交接单", "分样登记"):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            values = {
                **values,
                "样品编号": entry.get("样品编号"),
                "取样钻孔": entry.get("取样钻孔"),
            }
            handover_entry, message = handover.create_handover(values)
            if handover_entry is None:
                return None, message
            # 送检台账上挂一份当前交接单视图，便于从土样直接查看本轮可开做/待补样。
            entry.setdefault("分样交接", [])
            known = {h.get("交接单编号") for h in entry["分样交接"]}
            if handover_entry.get("交接单编号") not in known:
                entry["分样交接"].append({
                    "交接单编号": handover_entry.get("交接单编号"),
                    "批次编号": handover_entry.get("批次编号"),
                    "本轮可开做项目": handover_entry.get("本轮可开做项目"),
                    "待补样项目": handover_entry.get("待补样项目"),
                    "待办项目": handover_entry.get("待办项目"),
                    "结论": message,
                    "登记日期": stock.today(),
                })
            return entry, message
        return super().run_action(entry_id, action, values)
