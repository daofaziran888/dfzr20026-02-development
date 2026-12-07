"""年检记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class AnnualService(BaseModuleService):
    MODULE = "annual"
    ENTITY = "年检记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["电梯编号", "年检日期", "检验机构", "检验结论", "不合格项", "整改期限", "下次年检"]
    REQUIRED_FIELDS = ["电梯编号", "年检日期", "检验机构"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交年检记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is None:
            return None
        # 年检记录是整改材料包的来源检查：在记录详情上给出
        # 「从受理接口查看一次复检所需材料」的直达入口与摘要。
        try:
            from app.services.rectification import rectification_service
            packages = [
                p for p in rectification_service.rows()
                if p.get("kind") == "package" and str(p.get("annual_id")) == str(entry_id)
            ]
            if packages:
                pkg = sorted(packages, key=lambda p: p.get("id", 0))[-1]
                view = rectification_service.build_package_view(pkg)
                entry["rectification_package"] = {
                    "package_id": pkg.get("id"),
                    "package_no": pkg.get("package_no"),
                    "材料包编号": pkg.get("package_no"),
                    "url": f"/api/annual/{entry_id}/rectification-package",
                    "intake_url": f"/api/intake/annual/{entry_id}/reinspection-materials",
                    "defect_count": view["summary"]["defect_count"],
                    "missing_item_count": view["summary"]["missing_item_count"],
                    "summary": view["summary"],
                }
                entry["整改材料包入口"] = entry["rectification_package"]["url"]
        except Exception:
            # 整改包服务不可用时不影响年检记录本身的读取
            pass
        return entry
