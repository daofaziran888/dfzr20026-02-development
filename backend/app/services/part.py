"""配件登记领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class PartService(BaseModuleService):
    MODULE = "part"
    ENTITY = "配件记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["配件名称", "规格型号", "适用机型", "现有数量", "最小备件量", "供应商", "备注"]
    REQUIRED_FIELDS = ["配件名称", "规格型号", "适用机型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交配件记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
