"""监察任务领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SuperviseService(BaseModuleService):
    MODULE = "supervise"
    ENTITY = "监察单"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["任务编号", "监察对象", "监察内容", "监察人员", "监察日期", "监察结论", "整改要求"]
    REQUIRED_FIELDS = ["任务编号", "监察对象", "监察内容"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交监察单": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
