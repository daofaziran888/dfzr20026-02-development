"""满意度评价领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SatisfyService(BaseModuleService):
    MODULE = "satisfy"
    ENTITY = "评价记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["任务编号", "评价人", "评分", "评价内容", "评价时间", "回复内容", "回复时间"]
    REQUIRED_FIELDS = ["任务编号", "评价人", "评分"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交评价记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
