"""电梯档案领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ElevatorService(BaseModuleService):
    MODULE = "elevator"
    ENTITY = "电梯"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["注册代码", "使用单位", "安装地址", "制造单位", "额定载重", "层站数", "年检日期"]
    REQUIRED_FIELDS = ["注册代码", "使用单位", "安装地址"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交电梯": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
