"""年检记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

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
