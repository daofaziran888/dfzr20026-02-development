"""维保计划领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class PlanService(BaseModuleService):
    MODULE = "plan"
    ENTITY = "维保计划"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["电梯编号", "维保类型", "计划日期", "维保单位", "维保人员", "预计工时", "状态"]
    REQUIRED_FIELDS = ["电梯编号", "维保类型", "计划日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交维保计划": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
