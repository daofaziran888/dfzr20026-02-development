"""维保合同领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ContractService(BaseModuleService):
    MODULE = "contract"
    ENTITY = "合同"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["合同编号", "使用单位", "维保单位", "服务范围", "合同金额", "签订日期", "到期日期"]
    REQUIRED_FIELDS = ["合同编号", "使用单位", "维保单位"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交合同": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
