"""分样交接单与留样克数扣减的业务断言测试。

覆盖需求：
  * 同一样品两项申请（含水率 80 克、压缩试验 70 克）在 120 克可用量下的接单结论；
  * 生效总用量不超过当时可用量，不跨钻孔借扣；
  * 重复提交同一张交接单/同一份回执只扣减一次；
  * 补样登记保留原缺口，补齐后重新接单并可开始试验；
  * 历史试验没有克数时可以查询原样品，未知余量不能回填成 0 克；
  * 任何进入试验的克数都能对应到已允许的同孔留样。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

SEQ = 0


def _unique(prefix: str) -> str:
    global SEQ
    SEQ += 1
    return f"{prefix}-{SEQ:03d}"


def make_sample(borehole: str = "ZK-A1") -> str:
    sample_no = _unique("TY-T")
    response = client.post("/api/soil_sample", json={"values": {
        "样品编号": sample_no,
        "取样钻孔": borehole,
        "取样深度(m)": "5.0-5.5",
        "样品类型": "原状样",
    }})
    assert response.status_code == 200 and response.json()["ok"]
    return sample_no


def sample_id(sample_no: str) -> int:
    response = client.get(f"/api/soil_sample?keyword={sample_no}")
    items = response.json()["items"]
    return int(next(row["id"] for row in items if row["样品编号"] == sample_no))


def intake(sample_no: str, grams: float) -> dict:
    response = client.post(
        f"/api/soil_sample/{sample_id(sample_no)}/actions",
        json={"action": "送检登记", "留样克数": grams},
    )
    assert response.status_code == 200
    return response.json()


def submit_handover(sample_no: str, items: list[dict], **extra) -> dict:
    response = client.post(
        "/api/split_handover",
        json={"样品编号": sample_no, "明细": items, **extra},
    )
    assert response.status_code == 200
    return response.json()


def get_stock(sample_no: str) -> dict:
    return client.get(f"/api/sample-stock/{sample_no}").json()


def get_status(form_no: str) -> dict:
    return client.get(f"/api/split-handover/{form_no}/status").json()


def make_lab_test(sample_no: str, project: str, form_no: str = "", seq=None, test_no="") -> dict:
    values = {
        "试验编号": test_no or _unique("SY-T"),
        "样品编号": sample_no,
        "试验项目": project,
    }
    if form_no:
        values["分样交接单编号"] = form_no
    if seq is not None:
        values["明细序号"] = seq
    response = client.post("/api/lab_test", json={"values": values})
    assert response.status_code == 200 and response.json()["ok"], response.text
    return response.json()["entry"]


def act(module: str, entry_id: int, action: str, **values) -> dict:
    response = client.post(
        f"/api/{module}/{entry_id}/actions",
        json={"action": action, **values},
    )
    assert response.status_code == 200
    return response.json()


class TestBatchHandoverAcceptance:
    def test_two_projects_against_120_grams(self):
        """先入 120 克，两项 80/70 一并提交：含水率可开做，压缩试验差 30 克。"""
        sample_no = make_sample()
        stock_before = get_stock(sample_no)
        assert stock_before["可用量"] is None, "未入样前余量应是未知而不是 0 克"
        assert intake(sample_no, 120)["ok"]

        result = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ])
        assert result["ok"] is True
        entry = result["entry"]
        assert entry["本轮可开做项目"] == ["含水率"]
        assert entry["待补样项目"] == ["压缩试验"]
        assert entry["可用量"] == 120
        assert entry["可用余额"] == 40
        details = {item["试验项目"]: item for item in entry["待办项目"]}
        assert details["含水率"]["授权克数"] == 80
        assert details["压缩试验"]["缺口克数"] == 30
        assert details["压缩试验"]["授权克数"] == 0

    def test_repeated_submission_is_idempotent(self):
        """班组重复提交同一张交接单只登记一次、只预留一次。"""
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        first = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ])["entry"]
        form_no = first["交接单编号"]

        again = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ], 交接单编号=form_no)
        assert again["entry"]["id"] == first["id"]
        assert "重复生成" in again["message"]

        stock = get_stock(sample_no)
        assert stock["可用量"] == 120, "重复提交不应扣减可用量"
        assert stock["可用余额"] == 40, "重复提交不应重复预留"
        total = client.get(
            f"/api/split_handover?keyword={sample_no}").json()["total"]
        assert total == 1

    def test_second_handover_cannot_borrow_around_reserved_grams(self):
        """第二张交接单只能用到当时的可用余额，不能挤占已授权份量或跨钻孔借扣。"""
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        submit_handover(sample_no, [{"试验项目": "含水率", "申请克数": 80}])
        second = submit_handover(
            sample_no, [{"试验项目": "压缩试验", "申请克数": 70}])["entry"]
        assert second["本轮可开做项目"] == []
        assert second["待补样项目"] == ["压缩试验"]
        assert second["待办项目"][0]["缺口克数"] == 30
        assert second["可用余额"] == 40

        # 换成另一个钻孔的样品来补这个缺口会被拒绝。
        other = make_sample(borehole="ZK-A2")
        mismatch = client.post("/api/split_handover", json={
            "样品编号": sample_no, "取样钻孔": "ZK-A2",
            "明细": [{"试验项目": "压缩试验", "申请克数": 70}],
        }).json()
        assert mismatch["ok"] is False
        assert "不能跨钻孔借扣" in mismatch["message"]


class TestStartTestDeduction:
    def test_start_deducts_once_and_blocks_second(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ])["entry"]
        form_no = entry["交接单编号"]

        test1 = make_lab_test(sample_no, "含水率", form_no, 1)
        test2 = make_lab_test(sample_no, "压缩试验", form_no, 2)

        first = act("lab_test", int(test1["id"]), "开始试验", 回执编号="R-1")
        assert first["ok"] is True
        assert "扣减 80 克" in first["message"]
        assert get_stock(sample_no)["可用量"] == 40

        again = act("lab_test", int(test1["id"]), "开始试验", 回执编号="R-1")
        assert again["ok"] is True
        assert "不再重复扣减" in again["message"]
        assert get_stock(sample_no)["可用量"] == 40, "同一份回执不能重复扣减"

        blocked = act("lab_test", int(test2["id"]), "开始试验", 回执编号="R-2")
        assert blocked["ok"] is False
        assert "还差 30 克" in blocked["message"]
        assert "土样送检登记补采缺额" in blocked["message"]
        todo = get_status(form_no)["待办项目"]
        assert "压缩试验" in [item["试验项目"] for item in todo]

    def test_usage_over_authorization_is_rejected(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80}])["entry"]
        test = make_lab_test(sample_no, "含水率", entry["交接单编号"], 1)
        over = act("lab_test", int(test["id"]), "开始试验", 实际用量克数=130)
        assert over["ok"] is False
        assert "超过" in over["message"]
        assert get_stock(sample_no)["可用量"] == 120

    def test_start_without_authorization_is_rejected(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        test = make_lab_test(sample_no, "含水率")
        result = act("lab_test", int(test["id"]), "开始试验")
        assert result["ok"] is False
        assert "已授权明细" in result["message"]
        assert get_stock(sample_no)["可用量"] == 120

    def test_retrieve_then_start_uses_item_grams(self):
        """接办人根据试验响应领用足额份量，开始试验时按单内份量扣减。"""
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ])["entry"]
        test = make_lab_test(sample_no, "含水率")
        retrieved = act("lab_test", int(test["id"]), "领用",
                        分样交接单编号=entry["交接单编号"])
        assert retrieved["ok"] is True
        record = client.get(f"/api/lab_test/{test['id']}").json()
        assert record["分样交接单编号"] == entry["交接单编号"]
        assert record["明细序号"] == 1

        started = act("lab_test", int(test["id"]), "开始试验")
        assert started["ok"] is True
        assert started["entry"]["实际用量克数"] == 80


class TestSupplementAndGap:
    def test_supplement_resolves_gap_then_full_flow(self):
        """最后补 30 克：待办项目归零、余额归零、两张试验都能开做。"""
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ])["entry"]
        form_no = entry["交接单编号"]
        test1 = make_lab_test(sample_no, "含水率", form_no, 1)
        test2 = make_lab_test(sample_no, "压缩试验", form_no, 2)

        assert act("lab_test", int(test1["id"]), "开始试验")["ok"] is True
        assert get_stock(sample_no)["可用量"] == 40
        assert act("lab_test", int(test2["id"]), "开始试验")["ok"] is False

        supplement = act("soil_sample", sample_id(sample_no), "补样登记",
                         补样克数=30, 关联交接单编号=form_no, 关联明细序号=2)
        assert supplement["ok"] is True
        assert "原缺口 30 克" in supplement["message"]
        stock = get_stock(sample_no)
        assert stock["可用量"] == 70
        assert stock["可用余额"] == 70
        assert stock["入样明细"][-1]["关联交接单编号"] == form_no
        assert stock["入样明细"][-1]["关联明细序号"] == 2
        assert stock["入样明细"][-1]["原缺口克数"] == 30

        waiting = get_status(form_no)["待办项目"]
        assert waiting == [{
            "明细序号": 2,
            "试验项目": "压缩试验",
            "状态": "待接单",
            "申请克数": 70,
            "授权克数": 0,
            "已用克数": 0,
            "缺口克数": 0,
        }]

        started = act("lab_test", int(test2["id"]), "开始试验", 回执编号="R-2")
        assert started["ok"] is True
        assert "扣减 70 克" in started["message"]
        final_stock = get_stock(sample_no)
        assert final_stock["可用量"] == 0
        assert final_stock["可用余额"] == 0
        assert get_status(form_no)["status"] == "已完成"
        assert get_status(form_no)["待办项目"] == []

    def test_supplement_must_stay_on_original_sample_and_borehole(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        form_no = submit_handover(
            sample_no, [{"试验项目": "压缩试验", "申请克数": 70}])["entry"]["交接单编号"]
        bad = act("soil_sample", sample_id(sample_no), "补样登记",
                  补样克数=30, 取样钻孔="ZK-A2",
                  关联交接单编号=form_no, 关联明细序号=1)
        assert bad["ok"] is False
        assert "不能把其他钻孔的留样记到本样品" in bad["message"]
        assert get_stock(sample_no)["可用量"] == 120


class TestUnknownGrams:
    def test_unknown_balance_is_not_zero(self):
        sample_no = make_sample()
        stock = get_stock(sample_no)
        assert stock["可用量"] is None
        assert stock["可用余额"] is None
        assert stock["余量已知"] is False
        assert "未知" in stock["message"]

        result = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80}])
        assert result["ok"] is True
        entry = result["entry"]
        assert entry["本轮可开做项目"] == []
        assert entry["待补样项目"] == ["含水率"]
        assert entry["可用量"] is None
        assert entry["待办项目"][0]["缺口克数"] is None
        assert "不能按 0 克处理" in result["message"]

    def test_legacy_tests_are_queryable_and_not_backfilled(self):
        sample_no = make_sample()
        legacy = make_lab_test(sample_no, "常规物理力学试验")  # 历史登记没有克数
        record = client.get(f"/api/lab_test/{legacy['id']}").json()
        assert record["用量记录"] == "未记录"
        assert record["实际用量克数"] is None

        query = act("soil_sample", sample_id(sample_no), "查询原样品")
        assert query["ok"] is True
        assert query["entry"]["留样查询"]["余量已知"] is False
        assert query["entry"]["留样查询"]["可用量"] is None
        assert query["entry"]["留样查询"]["历史未记录试验"][0]["试验编号"] == legacy["试验编号"]
        assert query["entry"]["留样查询"]["历史未记录试验"][0]["实际用量克数"] is None
        assert "未记录" in query["message"]

        blocked = act("lab_test", int(legacy["id"]), "开始试验")
        assert blocked["ok"] is False
        assert "余量未知" in blocked["message"]
        assert get_stock(sample_no)["可用量"] is None

    def test_补录留样后可继续(self):
        sample_no = make_sample()
        make_lab_test(sample_no, "含水率")
        record = act("soil_sample", sample_id(sample_no), "补录留样", 留样克数=60)
        assert record["ok"] is True
        assert get_stock(sample_no)["可用量"] == 60


class TestUsageAudit:
    def test_every_usage_matches_an_authorized_borehole_lot(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ])["entry"]
        form_no = entry["交接单编号"]
        test1 = make_lab_test(sample_no, "含水率", form_no, 1)
        act("lab_test", int(test1["id"]), "开始试验")
        audit = client.get("/api/sample-usage/audit").json()
        assert audit["ok"] is True, audit["issues"]
        assert audit["checked"] >= 1
        usage = get_stock(sample_no)["用样明细"][-1]
        assert usage["分样交接单编号"] == form_no
        assert usage["取样钻孔"] == "ZK-A1"
        assert usage["实际用量克数"] == 80


class TestAssignmentGuard:
    def test_item_cannot_be_bound_to_two_live_tests(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80}])["entry"]
        form_no = entry["交接单编号"]
        first = make_lab_test(sample_no, "含水率", form_no, 1)
        second = make_lab_test(sample_no, "含水率")
        blocked = act("lab_test", int(second["id"]), "领用", 分样交接单编号=form_no)
        assert blocked["ok"] is False
        assert "不能重复领用同一份" in blocked["message"]

    def test_receipt_from_one_test_cannot_deduct_another(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80}])["entry"]
        test1 = make_lab_test(sample_no, "含水率", entry["交接单编号"], 1)
        other_sample = make_sample()
        assert intake(other_sample, 100)["ok"]
        other_entry = submit_handover(
            other_sample, [{"试验项目": "含水率", "申请克数": 70}])["entry"]
        test2 = make_lab_test(other_sample, "含水率", other_entry["交接单编号"], 1)
        assert act("lab_test", int(test1["id"]), "开始试验", 回执编号="SAME")["ok"] is True
        blocked = act("lab_test", int(test2["id"]), "开始试验", 回执编号="SAME")
        assert blocked["ok"] is False
        assert "不能重复扣减" in blocked["message"]

    def test_lab_test_cannot_use_handover_of_another_sample(self):
        sample_no = make_sample()
        other = make_sample(borehole="ZK-A2")
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80}])["entry"]
        rejected = client.post("/api/lab_test", json={"values": {
            "试验编号": _unique("SY-T"),
            "样品编号": other,
            "试验项目": "含水率",
            "分样交接单编号": entry["交接单编号"],
        }}).json()
        assert rejected["ok"] is False
        assert "不能用于试验样品" in rejected["message"]

    def test_completed_handover_does_not_block_new_identical_request(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80}])["entry"]
        test = make_lab_test(sample_no, "含水率", entry["交接单编号"], 1)
        assert act("lab_test", int(test["id"]), "开始试验")["ok"] is True
        assert get_status(entry["交接单编号"])["status"] == "已完成"
        # 返工需要重新申请：同内容的新单允许另行登记，但只能用到剩余余额。
        new = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 40}])
        assert new["ok"] is True
        assert new["entry"]["id"] != entry["id"]
        assert new["entry"]["待办项目"][0]["授权克数"] == 40


class TestBatching:
    def test_same_batch_submissions_merge_into_one_form(self):
        """同一批次分两次报项目时并入同一张交接单，共用一个可用余额。"""
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        first = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80}], 批次编号="PC-001")["entry"]
        second = submit_handover(
            sample_no, [{"试验项目": "压缩试验", "申请克数": 70}], 批次编号="PC-001")["entry"]
        assert second["id"] == first["id"]
        assert len(second["明细"]) == 2
        assert second["本轮可开做项目"] == ["含水率"]
        assert second["待补样项目"] == ["压缩试验"]
        assert second["可用余额"] == 40

    def test_ceiling_caps_authorization(self):
        """检测项目声明可接受克数时，授权量不超过上限。"""
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(
            sample_no, [{"试验项目": "含水率", "申请克数": 80, "可接受克数": 50}])["entry"]
        assert entry["待办项目"][0]["授权克数"] == 50
        assert entry["可用余额"] == 70


class TestFieldAliasesAndRepeats:
    def test_common_field_aliases_resolve(self):
        response = client.post("/api/lab_test", json={"values": {
            "检测编号": _unique("SY-AL"),
            "土样编号": "TY-A1-01",
            "检测项目": "含水率",
        }}).json()
        assert response["ok"] is True
        assert response["entry"]["试验编号"].startswith("SY-AL")
        assert response["entry"]["样品编号"] == "TY-A1-01"

    def test_repeated_retrieval_does_not_rebind_other_item(self):
        sample_no = make_sample()
        assert intake(sample_no, 120)["ok"]
        entry = submit_handover(sample_no, [
            {"试验项目": "含水率", "申请克数": 80},
            {"试验项目": "压缩试验", "申请克数": 70},
        ])["entry"]
        test = make_lab_test(sample_no, "含水率", entry["交接单编号"], 1)
        assert act("lab_test", int(test["id"]), "领用")["ok"] is True
        again = act("lab_test", int(test["id"]), "按试验响应领用")
        assert again["ok"] is True
        assert again["entry"]["明细序号"] == 1
