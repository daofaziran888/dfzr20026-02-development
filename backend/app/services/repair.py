"""报修登记领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RepairService(BaseModuleService):
    MODULE = "repair"
    ENTITY = "报修记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["电梯编号", "故障现象", "报修人", "报修时间", "紧急程度", "维修人员", "修复时间"]
    REQUIRED_FIELDS = ["电梯编号", "故障现象", "报修人"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交报修记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
