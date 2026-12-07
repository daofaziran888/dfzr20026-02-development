"""整改材料包功能的便捷导入入口。

领域实现位于 ``app.services.rectification``，HTTP 路由位于
``app.routers.rectification``；本模块再导出常用对象，便于测试或脚本直接引用。
"""
from __future__ import annotations

from app.routers.rectification import router
from app.services.rectification import (
    MODULE,
    RectificationService,
    pick,
    rectification_service,
)

__all__ = ["router", "RectificationService", "rectification_service", "pick", "MODULE"]
