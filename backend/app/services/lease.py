"""租约管理领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class LeaseService(BaseModuleService):
    MODULE = "lease"
    ENTITY = "租约记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["任务编号", "租约时长", "领取时间", "到期时间", "领取端", "是否续约", "状态"]
    REQUIRED_FIELDS = ["任务编号", "租约时长", "领取时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交租约记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
