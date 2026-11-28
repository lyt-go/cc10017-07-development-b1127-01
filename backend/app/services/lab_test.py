"""室内试验领域服务：开始试验时按分样交接单的实际份量扣减样品留样。"""
from __future__ import annotations

from typing import Any

from app.services import sample_stock as stock
from app.services import split_handover as handover
from app.services.base import BaseModuleService
from app.store import store

_text = stock.text


def row_has_bound(entry: dict[str, Any]) -> bool:
    return _text(entry.get("分样交接单编号")) != "" and entry.get("明细序号") not in (None, "")


def _usage_message(
    entry: dict[str, Any],
    item: dict[str, Any],
    grams: float | int,
    *,
    repeated: bool = False,
) -> str:
    if repeated:
        return (
            f"{entry.get('试验编号')} 已从分样交接单 "
            f"{item.get('归属交接单编号') or item.get('分样交接单编号')} "
            f"领用 {grams} 克并完成扣减，本次重复回执不再重复扣减。"
        )
    return (
        f"{entry.get('试验编号')} 开始试验，已按分样交接单 "
        f"{item.get('归属交接单编号')} 第 {item.get('明细序号')} 项扣减 "
        f"{grams} 克；样品 {entry.get('样品编号')} 余量已更新。"
    )


class LabTestService(BaseModuleService):
    MODULE = "lab_test"
    ENTITY = "试验记录"
    LIST_FIELDS = [
        "试验编号", "样品编号", "试验项目", "试验方法", "试验结果",
        "实际用量克数", "分样交接单编号", "试验人", "试验日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["试验编号", "样品编号", "试验项目"]
    STATUS_ORDER = ["待试验", "试验中", "已报告", "需重做"]
    ACTION_RULES = {"开始试验": "试验中", "提交报告": "已报告", "申请重做": "需重做"}
    NEGATIVE_ACTIONS: list[str] = []
    FIELD_ALIASES = {
        "试验编号": ("检测编号", "试验单号", "试验记录编号"),
        "样品编号": ("土样编号", "样品号", "样品"),
        "试验项目": ("检测项目", "项目名称", "试验名称"),
        "试验方法": ("检测方法",),
    }

    # 试验记录上额外保存的用样字段（不在通用列表列里，但会随记录返回/导出）。
    EXTRA_FIELDS = (
        "申请克数", "实际用量克数", "分样交接单编号", "明细序号", "用量记录",
    )

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is None:
            return None, missing
        values = self._with_aliases(values)

        test_no = str(entry.get("试验编号") or "")
        sample_no = str(entry.get("样品编号") or "")
        project = str(entry.get("试验项目") or "")
        form_no = str(
            stock.first_value(values, ("分样交接单编号", "交接单编号", "交接单号")) or "")
        seq = stock.to_number(stock.first_value(
            values, ("明细序号", "交接单明细序号", "序号")))

        handover_entry = None
        item = None
        # 建试验时先校验样品/克数合法性，避免不合规记录落库后才报错。
        grams_requested = stock.to_number(stock.first_value(values, stock.GRAM_KEYS))
        if grams_requested is not None and float(grams_requested) <= 0:
            return None, ["申请/实际用量克数必须大于 0"]
        if form_no:
            found = handover.find_by_form_no(form_no)
            if found is None:
                return None, [f"分样交接单 {form_no} 不存在"]
            if not stock.same_sample(found.get("样品编号"), sample_no):
                return None, [
                    f"分样交接单 {form_no} 属于样品 {found.get('样品编号')}，"
                    f"不能用于试验样品 {sample_no}"
                ]
            # 建试验可以在「待补样/待接单」阶段先占位，真正开做时再校验授权份量。
            for candidate in handover._items(found):
                if seq not in (None, "") and stock.to_number(candidate.get("明细序号")) != stock.to_number(seq):
                    continue
                if project and not stock.item_matches_project(candidate, project):
                    continue
                item = candidate
                handover_entry = found
                break
            if handover_entry is None:
                return None, [
                    f"分样交接单 {form_no} 中没有可用于「{project}」的明细"
                ]

        grams = grams_requested
        if grams is None and item is not None:
            grams = stock.to_number(item.get("申请克数"))
        if grams is not None:
            entry["申请克数"] = grams
            entry["用量记录"] = "待领用"
        else:
            entry["申请克数"] = values.get("申请克数") or None
            entry["用量记录"] = "未记录"

        entry["实际用量克数"] = None
        if item is not None and handover_entry is not None:
            entry["分样交接单编号"] = handover_entry.get("交接单编号")
            entry["明细序号"] = item.get("明细序号")
            item["试验记录id"] = entry.get("id")
            item["试验编号"] = test_no
            item["归属交接单编号"] = handover_entry.get("交接单编号")
            handover._decorate(handover_entry)
        else:
            entry["分样交接单编号"] = form_no or ""
            entry["明细序号"] = seq
        return entry, []

    def _start(self, entry: dict[str, Any], values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        test_id = int(entry.get("id") or 0)
        receipt_no = str(stock.first_value(
            values, ("回执编号", "回执单号", "回执", "receipt_no", "receipt")) or "")
        existing = stock.usage_for_test(test_id, str(entry.get("试验编号") or ""))
        if existing is None and receipt_no:
            receipt_usage = stock.usage_for_receipt(receipt_no)
            if receipt_usage is not None and \
                    int(receipt_usage.get("试验记录id") or 0) != test_id:
                return None, (
                    f"回执 {receipt_no} 已用于试验 "
                    f"{receipt_usage.get('试验编号')}，不能重复扣减另一条试验"
                )
            existing = receipt_usage
        if existing is not None:
            grams = existing.get("实际用量克数")
            entry["实际用量克数"] = grams
            entry["用量记录"] = f"已扣减（分样交接单 {existing.get('分样交接单编号')}）"
            return entry, _usage_message(
                entry,
                {
                    "归属交接单编号": existing.get("分样交接单编号"),
                    "明细序号": existing.get("明细序号"),
                },
                grams,
                repeated=True,
            )

        sample_no = entry.get("样品编号")
        project = entry.get("试验项目")
        form_no = stock.text(stock.first_value(values, stock.FORM_NO_KEYS)) or \
            str(entry.get("分样交接单编号") or "")
        seq = stock.first_value(values, handover.ITEM_SEQ_KEYS) or entry.get("明细序号") or None
        form_ref = handover.find_by_form_no(form_no) if form_no else None
        if form_no and form_ref is None:
            return None, f"分样交接单 {form_no} 不存在，不能开始试验"
        handover_entry, item, reason = handover.authorized_item(
            sample_no, project, seq, form_no or None, test_id=test_id)
        if handover_entry is None or item is None:
            # 补样已补齐缺口但目前仍是「待接单」的明细，按当时可用余额自动授权一次。
            retry_handover, retry_item, _ = handover.authorize_resolved_item(
                sample_no, project, seq, form_no or None)
            if retry_handover is not None and retry_item is not None:
                handover_entry, item = retry_handover, retry_item
        if item is not None:
            bound = stock.to_number(item.get("试验记录id"))
            if bound not in (None, 0) and bound != test_id:
                other = store.find("lab_test", int(bound))
                return None, (
                    f"分样交接单 {handover_entry.get('交接单编号')} 第 "
                    f"{item.get('明细序号')} 项已指派给试验 "
                    f"{other.get('试验编号') if other else bound}，不能重复领用同一份"
                )
        if handover_entry is not None and not stock.same_sample(
                handover_entry.get("样品编号"), sample_no):
            return None, (
                f"分样交接单 {handover_entry.get('交接单编号')} 属于样品 "
                f"{handover_entry.get('样品编号')}，不能用于试验样品 {sample_no}"
            )
        if handover_entry is None or item is None:
            current = stock.sample_stock(sample_no)
            # 说明为什么不能开做：未知余量、缺口待补、或根本没有授权。
            pending_item = None
            for candidate in store.aux_rows(handover.HANDOVER_TABLE):
                if not stock.same_sample(candidate.get("样品编号"), sample_no):
                    continue
                for detail in candidate.get("明细") or []:
                    if stock.item_matches_project(detail, project):
                        if detail.get("状态") == "待补样":
                            pending_item = detail
            if pending_item is not None:
                gap = pending_item.get("缺口克数")
                form = pending_item.get("归属交接单编号", "")
                if stock.to_number(gap) is None:
                    return None, (
                        f"「{project}」本轮不能开做：分样交接单 {form} 的留样余量未知，"
                        "请查询原样品并回到土样送检登记补录克数。"
                    )
                return None, (
                    f"「{project}」本轮不能开做：分样交接单 {form} 还差 "
                    f"{gap} 克。请由接办人回到土样送检登记补采缺额后再开始试验。"
                )
            if not current.get("余量已知"):
                return None, (
                    f"样品 {sample_no} 的留样克数未记录，余量未知（不能按 0 克处理）。"
                    "请查询原样品，回到土样送检登记补录留样克数后再开始试验。"
                )
            return None, reason or f"样品 {sample_no} 没有可用于「{project}」的分样交接单授权"

        authorized = stock.to_number(item.get("授权克数")) or 0
        used = stock.to_number(item.get("已用克数")) or 0
        remaining = stock.to_number(float(authorized) - float(used)) or 0

        actual = stock.to_number(stock.first_value(values, stock.GRAM_KEYS))
        if actual is None:
            actual = remaining
        if float(actual) <= 0:
            return None, "实际用量克数必须大于 0"
        if float(actual) > float(remaining) + 1e-9:
            return None, (
                f"本次实际用量 {actual} 克超过分样交接单授权余量 {remaining} 克，"
                "不能多扣；请先在交接单内补足授权份额"
            )
        current = stock.sample_stock(sample_no)
        available = current.get("可用量")
        if available is None:
            return None, (
                f"样品 {sample_no} 的留样余量未知，不能开始试验；"
                "请查询原样品并补录留样克数"
            )
        if float(actual) > float(available) + 1e-9:
            return None, (
                f"本次实际用量 {actual} 克超过样品 {sample_no} 当前可用量 {available} 克"
            )

        handover_borehole = str(handover_entry.get("取样钻孔") or "")
        sample_borehole = str(stock.borehole_of(stock.sample_by_no(sample_no)) or "")
        if handover_borehole and sample_borehole and \
                handover_borehole.casefold() != sample_borehole.casefold():
            return None, (
                f"分样交接单取样钻孔 {handover_borehole} 与样品 {sample_no} 的钻孔 "
                f"{sample_borehole} 不一致，不能跨钻孔借扣"
            )

        item["已用克数"] = stock.to_number(float(used) + float(actual)) or 0
        item["归属交接单编号"] = handover_entry.get("交接单编号")
        item["最近试验编号"] = entry.get("试验编号")
        item["最近领用日期"] = stock.today()
        if float(item["已用克数"]) >= float(authorized) - 1e-9:
            item["已用克数"] = authorized
            item["状态"] = "已领用"
        else:
            item["状态"] = "部分领用"
        handover._refresh_item(item)

        stock.record_usage(
            sample_no=str(sample_no),
            borehole=sample_borehole or handover_borehole,
            form_no=str(handover_entry.get("交接单编号") or ""),
            item_seq=item.get("明细序号"),
            grams=actual,
            test_id=test_id,
            test_no=str(entry.get("试验编号") or ""),
            operator=str(values.get("操作人") or values.get("试验人") or entry.get("试验人") or ""),
            receipt_no=receipt_no,
            remark=str(values.get("备注说明") or ""),
        )
        handover._decorate(handover_entry)

        entry["实际用量克数"] = actual
        entry["申请克数"] = entry.get("申请克数") or item.get("申请克数")
        entry["分样交接单编号"] = handover_entry.get("交接单编号")
        entry["明细序号"] = item.get("明细序号")
        entry["用量记录"] = f"已扣减（分样交接单 {entry['分样交接单编号']}）"
        entry["试验人"] = entry.get("试验人") or values.get("试验人") or values.get("操作人") or ""
        entry["试验日期"] = entry.get("试验日期") or stock.today()
        entry["status"] = "试验中"
        entry["pending"] = True
        entry["abnormal"] = False
        after = stock.sample_stock(sample_no)
        entry["用样结果"] = {
            "试验编号": entry.get("试验编号"),
            "试验项目": project,
            "样品编号": sample_no,
            "分样交接单编号": entry["分样交接单编号"],
            "明细序号": entry["明细序号"],
            "实际用量克数": actual,
            "剩余授权克数": item.get("可领用克数"),
            "样品可用量": after.get("可用量"),
            "样品可用余额": after.get("可用余额"),
        }
        entry["最近扣减结果"] = {
            "样品编号": sample_no,
            "试验项目": project,
            "分样交接单编号": entry["分样交接单编号"],
            "明细序号": entry["明细序号"],
            "实际用量克数": actual,
            "剩余授权克数": item.get("可领用克数"),
            "样品可用量": stock.sample_stock(sample_no).get("可用量"),
            "样品可用余额": stock.sample_stock(sample_no).get("可用余额"),
        }
        return entry, _usage_message(
            entry,
            {"归属交接单编号": entry["分样交接单编号"], "明细序号": entry["明细序号"]},
            actual,
        )

    def retrieve_handover(
        self,
        entry_id: int,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """接办人按试验响应领用：把试验记录绑定到交接单明细并领用足额份量。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        # 单位里常用的叫法都到此收口，语义完全一致。
        if row_has_bound(entry) and not stock.first_value(
                values or {}, stock.FORM_NO_KEYS):
            return entry, (
                f"{entry.get('试验编号')} 已领用分样交接单 "
                f"{entry.get('分样交接单编号')} 第 {entry.get('明细序号')} 项，"
                "开始试验时按实际用量扣减"
            )
        test_id = int(entry.get("id") or 0)
        existing = stock.usage_for_test(test_id, str(entry.get("试验编号") or ""))
        if existing is not None:
            return entry, _usage_message(
                entry,
                {
                    "归属交接单编号": existing.get("分样交接单编号"),
                    "明细序号": existing.get("明细序号"),
                },
                existing.get("实际用量克数"),
                repeated=True,
            )
        values = dict(values or {})
        sample_no = entry.get("样品编号")
        project = entry.get("试验项目")
        form_no = _text(stock.first_value(values, stock.FORM_NO_KEYS))
        seq = stock.to_number(stock.first_value(values, handover.ITEM_SEQ_KEYS))
        if not form_no:
            found_handover, found_item, _ = handover.authorized_item(
                sample_no, project, seq, None, test_id=test_id)
            if found_handover is None or found_item is None:
                current = stock.sample_stock(sample_no)
                if not current.get("余量已知"):
                    return None, (
                        f"样品 {sample_no} 的留样克数未记录，余量未知；"
                        "请查询原样品并补录留样克数"
                    )
                return None, f"样品 {sample_no} 没有可用于「{project}」的分样交接单授权"
            form_no = _text(found_handover.get("交接单编号"))
        if form_no:
            found = handover.find_by_form_no(form_no)
            if found is None:
                return None, f"分样交接单 {form_no} 不存在"
            if not stock.same_sample(found.get("样品编号"), sample_no):
                return None, (
                    f"分样交接单 {form_no} 属于样品 {found.get('样品编号')}，"
                    f"不能用于试验样品 {sample_no}"
                )
            target = None
            for candidate in handover._items(found):
                if seq is not None and stock.to_number(candidate.get("明细序号")) != seq:
                    continue
                if project and not stock.item_matches_project(candidate, project):
                    continue
                target = candidate
                break
            if target is None:
                return None, f"分样交接单 {form_no} 中没有可用于「{project}」的明细"
            if target.get("状态") == "待补样":
                gap = target.get("缺口克数")
                return None, (
                    f"「{project}」待补样，缺口 {gap} 克；"
                    "请先补样或回到土样送检登记补采缺额"
                )
            if target.get("试验记录id") not in (None, "") and \
                    stock.to_number(target.get("试验记录id")) != test_id:
                other = store.find("lab_test", int(stock.to_number(target.get("试验记录id")) or 0))
                return None, (
                    f"分样交接单 {form_no} 明细已指派给试验 "
                    f"{other.get('试验编号') if other else target.get('试验编号')}，"
                    "不能重复领用同一份"
                )
            target["试验记录id"] = test_id
            target["试验编号"] = entry.get("试验编号")
            entry["分样交接单编号"] = form_no
            entry["明细序号"] = target.get("明细序号")
            handover._decorate(found)
        entry["用量记录"] = "已领用（待开始试验扣减）"
        entry["领用状态"] = "已领用"
        entry.setdefault("领用记录", []).append({
            "分样交接单编号": entry.get("分样交接单编号"),
            "明细序号": entry.get("明细序号"),
            "试验项目": project,
            "日期": stock.today(),
        })
        return entry, (
            f"{entry.get('试验编号')} 已按分样交接单 {entry.get('分样交接单编号')} "
            f"第 {entry.get('明细序号')} 项领用「{project}」份量；"
            "开始试验时按实际用量扣减。"
        )

    def _with_usage(self, entry: dict[str, Any]) -> dict[str, Any]:
        """列表/详情上补出用样状态：已扣减、待领用或历史未记录。"""
        record = stock.usage_for_test(
            int(entry.get("id") or 0), str(entry.get("试验编号") or ""))
        if record is not None:
            entry["实际用量克数"] = record.get("实际用量克数")
            entry["分样交接单编号"] = record.get("分样交接单编号")
            entry["明细序号"] = record.get("明细序号")
            entry["用量记录"] = f"已扣减（分样交接单 {record.get('分样交接单编号')}）"
            entry["用样状态"] = "已扣减"
        elif stock.to_number(entry.get("实际用量克数")) is not None:
            entry["用样状态"] = "已扣减"
        elif entry.get("分样交接单编号"):
            entry["用样状态"] = entry.get("用量记录") or "待领用"
        else:
            entry["实际用量克数"] = None
            entry["用量记录"] = "未记录"
            entry["用样状态"] = "未记录"
        return entry

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self._with_usage(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        return self._with_usage(entry) if entry is not None else None

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action in (
            "领用", "按试验响应领用", "领用份量", "确认领用", "接收试验", "接单领用",
            "按试验响应领料", "领用试验份量", "领取份量",
        ):
            return self.retrieve_handover(entry_id, values)
        if action in (
            "开始试验", "开始检测", "开始测试", "开始", "领用并开始试验",
            "发送回执", "发送试验回执", "扣减用量", "按实际用量扣减",
            "开始室内试验", "开做",
        ):
            return self._start(entry, values or {})
        if action in ("查询原样品", "查询样品", "查询留样", "查留样"):
            snapshot = stock.sample_stock(entry.get("样品编号"))
            entry["留样查询"] = {
                "样品编号": snapshot["样品编号"],
                "可用量": snapshot["可用量"],
                "可用余额": snapshot["可用余额"],
                "余量已知": snapshot["余量已知"],
                "历史未记录试验": snapshot["历史未记录试验"],
            }
            return entry, str(snapshot.get("message") or "")
        if action in ("提交报告", "申请重做"):
            if action == "提交报告" and stock.to_number(entry.get("实际用量克数")) is None:
                # 历史试验允许出报告，但用样状态明确记为「未记录」。
                entry["用量记录"] = "未记录"
            return super().run_action(entry_id, action, values)
        return super().run_action(entry_id, action, values)
