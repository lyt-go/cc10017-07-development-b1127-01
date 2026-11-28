"""岩土工程勘察数据管理系统 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health
"""
from __future__ import annotations

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.cross_module import cross_module_chain, cross_module_summary
from app.services import sample_stock, split_handover
from app.routers import ROUTERS
from app.store import store

app = FastAPI(title="岩土工程勘察数据管理系统", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


@app.get("/api/cross-module/chain")
def get_cross_module_chain(
    project_id: str = Query(default="", description="按项目编号过滤，为空则返回全部项目"),
) -> dict[str, object]:
    """跨模块数据流：按项目聚合完整勘察业务流程。"""
    return cross_module_chain(project_id)


@app.get("/api/cross-module/summary")
def get_cross_module_summary() -> dict[str, object]:
    """跨模块摘要：展示全部18个模块的数据完整性统计。"""
    return cross_module_summary()


@app.get("/api/sample-stock/{sample_no}")
def get_sample_stock(sample_no: str) -> dict[str, object]:
    """按样品编号查询留样克数台账：可核对历史未记录试验，余量未知时不回填 0 克。"""
    return sample_stock.sample_stock(sample_no)


@app.get("/api/sample-usage/audit")
def audit_sample_usage() -> dict[str, object]:
    """用样台账审计：每笔进入试验的克数都能对应到已允许的同孔留样。"""
    return sample_stock.audit_usages()


@app.get("/api/split-handover/{form_no}/status")
def get_handover_status(form_no: str) -> dict[str, object]:
    """按交接单编号查询接单结果：本轮可开做项目与待补样项目。"""
    entry = split_handover.find_by_form_no(form_no)
    if entry is None:
        return {"ok": False, "message": f"分样交接单 {form_no} 不存在"}
    decorated = split_handover._decorate(entry)
    return {"ok": True, "entry": decorated, **decorated}


# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
for module in ROUTERS:
    app.include_router(module.router)