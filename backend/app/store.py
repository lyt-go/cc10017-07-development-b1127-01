"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

from typing import Any

from app.seed import SEED_ROWS


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        # 分样交接、补样流水等跨模块辅助台账。它们参与业务计算，但不作为
        # 独立业务模块出现在概览/健康检查里，避免改变现有 18 个模块的口径。
        self._aux_tables: dict[str, list[dict[str, Any]]] = {
            "split_handover": [],
            "sample_supply": [],
            "sample_usage": [],
        }

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        # 分样交接单是辅助台账，但对外仍可按模块名读取，方便跨模块核对。
        if module in self._aux_tables:
            return self._aux_tables[module]
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def aux_rows(self, table: str) -> list[dict[str, Any]]:
        """辅助台账：不进入 module_names()，仅供领域服务内部读写。"""
        return self._aux_tables.setdefault(table, [])

    def aux_find(self, table: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.aux_rows(table):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
