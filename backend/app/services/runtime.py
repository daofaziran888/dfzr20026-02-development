"""运行监测领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RuntimeService(BaseModuleService):
    MODULE = "runtime"
    ENTITY = "监测记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["电梯编号", "运行次数", "故障次数", "停梯时长", "监测日期", "数据来源", "备注"]
    REQUIRED_FIELDS = ["电梯编号", "运行次数", "故障次数"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交监测记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
