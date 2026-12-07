"""整改材料包领域的示例数据。

场景与任务叙述一一对应：
- 同一次年检（annual id=2，TJ-20230002 市中心医院）在同一位置
  （门诊楼2层东侧厅门）发现两个相互独立的缺陷 A、B；
- A 缺一份维修证明，原复检受理 FJ20251205001 保存了受理当时的材料快照；
- A 的迟到补交维修证明 BC20251206001 已到达且状态为「待验」（文件可读）；
- 后补照片、完成日期各有独立补交记录；
- 同位置复查又发现新缺陷 C，拥有独立条目与独立来源（本次复检）；
- B 始终为「等待维保」，原缺件材料保持可查。

所有记录都存放在通用 store 的 ``rectification`` 模块中，使用 ``kind``
区分聚合内的实体类型，便于与既有 SQLite/JSON 持久化骨架复用。
"""
from __future__ import annotations

from typing import Any

_REPAIR_CERT_CONTENT = """维修证明

证明编号：WXZM-TD-20251206-03
电梯注册代码：TJ-20230002
使用单位：市中心医院
安装位置：门诊楼2层东侧厅门
缺陷编号：A（2层东侧厅门门锁啮合深度不足）

兹证明上述电梯2层东侧厅门门锁装置已于 2025-12-05 完成检修调整，
门锁啮合深度达到规范要求，检修后开关门运行正常。
本证明由本单位维修班出具，出具人：李明（特种设备作业人员证号 TS-TD-0217）。

维修单位（盖章）：通达电梯维保有限公司
出具日期：2025-12-06
"""

_PHOTO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="640" height="400" viewBox="0 0 640 400">
  <rect width="640" height="400" fill="#eef2f7"/>
  <rect x="40" y="60" width="560" height="280" rx="10" fill="#ffffff" stroke="#94a3b8" stroke-width="3"/>
  <rect x="90" y="110" width="200" height="230" fill="#cbd5e1" stroke="#64748b" stroke-width="2"/>
  <rect x="350" y="110" width="200" height="230" fill="#cbd5e1" stroke="#64748b" stroke-width="2"/>
  <circle cx="320" cy="225" r="10" fill="#ef4444"/>
  <text x="320" y="45" font-family="sans-serif" font-size="26" fill="#0f172a" text-anchor="middle">A 整改后现场照片（2层东侧厅门）</text>
  <text x="320" y="378" font-family="sans-serif" font-size="18" fill="#475569" text-anchor="middle">拍摄时间 2025-12-07 08:30  拍摄人 李明</text>
</svg>
"""

_COMPLETION_CONTENT = """整改完成日期补录单

缺陷编号：A
电梯注册代码：TJ-20230002
位置：门诊楼2层东侧厅门
整改完成日期：2025-12-06
补录人：李明（通达电梯维保有限公司维修班）
补录时间：2025-12-07 09:10
说明：维修证明与现场检修均于 2025-12-06 完成，特此补录完成日期。
"""

_WORK_ORDER_CONTENT = """A 维修工单（受理时提交）

工单编号：WB-A-20251202-07
电梯：TJ-20230002 市中心医院门诊楼
位置：2层东侧厅门
故障/缺陷：门锁啮合深度不足
派工时间：2025-12-02 09:20
维修人员：李明（通达电梯维保有限公司）
维修内容：调整门锁啮合深度、更换磨损门锁触点、紧固门机支架
工单状态：维修完成，待出具维修证明
"""

_PROCESS_CONTENT = """A 维修过程记录（受理时提交）

记录编号：GC-A-20251205-02
作业日期：2025-12-05
作业人员：李明
过程摘要：
1. 测量原门锁啮合深度约 5mm，低于规范要求；
2. 调整门锁锁钩位置并更换磨损触点；
3. 复测啮合深度 9mm，符合要求；
4. 连续开关门 30 次无异常。
备注：正式维修证明于 2025-12-06 补交（见 BC20251206001）。
"""

RECTIFICATION_SEED: list[dict[str, Any]] = [
    # ---------------- 整改材料包 ----------------
    {
        "id": 1, "kind": "package",
        "package_no": "PKG-ANNUAL-2025-002",
        "title": "年检不合格整改材料包 · TJ-20230002 门诊楼2层厅门",
        "annual_id": 2,
        "check_no": "NJ-2025-0320-002",
        "elevator_code": "TJ-20230002",
        "use_unit": "市中心医院",
        "address": "解放路256号门诊楼",
        "location": "门诊楼2层东侧厅门",
        "inspection_date": "2025-03-20",
        "inspection_org": "市特种设备检验院",
        "conclusion": "不合格",
        "rectify_deadline": "2025-04-20",
        "status": "整改中",
        "stage_code": "rectifying",
        "created_at": "2025-12-05 10:00",
        "remark": "同位置 A、B 为相互独立缺陷；复查新发现 C 单独建条。",
    },
    # ---------------- 维保工作来源 ----------------
    {
        "id": 2, "kind": "work",
        "work_no": "WB-A-20251202-07",
        "package_id": 1, "defect_code": "A",
        "work_type": "维修工作",
        "title": "2层东侧厅门门锁装置检修",
        "plan_id": 2, "repair_id": 2,
        "maintenance_unit": "通达电梯维保有限公司",
        "worker": "李明", "worker_cert": "TS-TD-0217",
        "plan_date": "2025-12-02", "finished_at": "2025-12-05",
        "summary": "调整门锁啮合深度、更换磨损触点，出具维修证明。",
        "status": "已完成",
    },
    {
        "id": 3, "kind": "work",
        "work_no": "WB-B-20251203-11",
        "package_id": 1, "defect_code": "B",
        "work_type": "维保工作",
        "title": "2层东侧厅门层门滑块更换",
        "plan_id": 2, "repair_id": None,
        "maintenance_unit": "通达电梯维保有限公司",
        "worker": "李明", "worker_cert": "TS-TD-0217",
        "plan_date": "2025-12-10", "finished_at": "",
        "summary": "同位置独立缺陷 B：层门滑块磨损超限，待维保派工更换。",
        "status": "待实施",
    },
    # ---------------- 缺陷条目 A / B / C ----------------
    {
        "id": 10, "kind": "defect",
        "code": "A", "package_id": 1,
        "title": "2层东侧厅门门锁啮合深度不足",
        "description": "年检发现该厅门门锁啮合深度约5mm，低于规范要求，需检修并提交维修证明。",
        "location": "门诊楼2层东侧厅门",
        "severity": "一般",
        "status": "补证待验", "stage_code": "evidence_pending",
        "source_check": {
            "type": "annual", "annual_id": 2,
            "check_no": "NJ-2025-0320-002",
            "title": "2025年度电梯定期检验",
            "date": "2025-03-20", "org": "市特种设备检验院",
            "inspector": "检验员周敏",
        },
        "source_work": {"work_id": 2, "work_no": "WB-A-20251202-07",
                        "title": "2层东侧厅门门锁装置检修",
                        "maintenance_unit": "通达电梯维保有限公司", "worker": "李明",
                        "date": "2025-12-02"},
        "requirements": [
            {"code": "A-REQ-1", "label": "维修证明", "kind": "维修证明",
             "required": True, "material_id": 101, "state": "待验"},
        ],
        "selected_for_closure": False,
        "created_at": "2025-03-20 16:00",
    },
    {
        "id": 11, "kind": "defect",
        "code": "B", "package_id": 1,
        "title": "2层东侧厅门层门滑块磨损超限",
        "description": "与 A 同位置但相互独立的缺陷：层门滑块磨损、间隙超限，需更换滑块并提交维修资料。",
        "location": "门诊楼2层东侧厅门",
        "severity": "一般",
        "status": "等待维保", "stage_code": "waiting_maintenance",
        "source_check": {
            "type": "annual", "annual_id": 2,
            "check_no": "NJ-2025-0320-002",
            "title": "2025年度电梯定期检验",
            "date": "2025-03-20", "org": "市特种设备检验院",
            "inspector": "检验员周敏",
        },
        "source_work": {"work_id": 3, "work_no": "WB-B-20251203-11",
                        "title": "2层东侧厅门层门滑块更换",
                        "maintenance_unit": "通达电梯维保有限公司", "worker": "李明",
                        "date": "2025-12-10"},
        "requirements": [
            {"code": "B-REQ-1", "label": "维修证明", "kind": "维修证明",
             "required": True, "material_id": None, "state": "缺件"},
            {"code": "B-REQ-2", "label": "整改后照片", "kind": "照片",
             "required": True, "material_id": None, "state": "缺件"},
        ],
        "selected_for_closure": False,
        "created_at": "2025-03-20 16:05",
    },
    {
        "id": 12, "kind": "defect",
        "code": "C", "package_id": 1,
        "title": "2层东侧厅门地坎间隙偏大（复查新发现）",
        "description": "一次复检同位置复查时新发现的缺陷，独立于 A、B，须单独建条并安排维保。",
        "location": "门诊楼2层东侧厅门",
        "severity": "轻微",
        "status": "等待维保", "stage_code": "waiting_maintenance",
        "found_during_recheck": True,
        "source_check": {
            "type": "reinspection", "acceptance_no": "FJ20251205001",
            "check_no": "FJ20251205001",
            "title": "一次复检（同位置复查）",
            "date": "2025-12-06", "org": "市特种设备检验院",
            "inspector": "检验员周敏",
        },
        "source_work": None,
        "requirements": [
            {"code": "C-REQ-1", "label": "地坎调整维修记录", "kind": "维修记录",
             "required": True, "material_id": None, "state": "缺件"},
        ],
        "selected_for_closure": False,
        "created_at": "2025-12-06 15:20",
    },
    # ---------------- 原复检受理（自动受理请求 / 复检凭据） ----------------
    {
        "id": 20, "kind": "acceptance",
        "acceptance_no": "FJ20251205001",
        "reinspection_no": "FJ20251205001",
        "request_key": "REQ-FJ20251205001-ORIG",
        "package_id": 1, "annual_id": 2,
        "elevator_code": "TJ-20230002",
        "location": "门诊楼2层东侧厅门",
        "inspector": "检验员周敏",
        "inspector_org": "市特种设备检验院",
        "submitted_at": "2025-12-05 10:00",
        "accepted_at": "2025-12-05 10:05",
        "status": "已受理", "stage_code": "accepted",
        "stage": "材料核验",
        "defect_codes": ["A", "B", "C"],
        "evidence_material_id": 101,
        "linked_application_id": None,
        "route": None, "route_code": None,
        "assigned_post": None, "assigned_post_code": None,
        "credential_snapshot": [
            {"material_id": 100, "material_no": "MAT-100",
             "name": "A-维修工单-20251205.txt", "kind": "维修工单",
             "source": "通达电梯维保有限公司·维修班（李明）",
             "submitted_at": "2025-12-05 09:50",
             "checksum": "sha256:seed-mat-100"},
            {"material_id": 102, "material_no": "MAT-102",
             "name": "A-维修过程记录.txt", "kind": "维修记录",
             "source": "通达电梯维保有限公司·维修班（李明）",
             "submitted_at": "2025-12-05 09:55",
             "checksum": "sha256:seed-mat-102"},
        ],
        "events": [
            {"at": "2025-12-05 10:00", "type": "accepted_submit",
             "actor_post": "检验人员", "actor": "检验员周敏",
             "detail": "检验人员提交一次复检受理请求，系统生成复检编号 FJ20251205001"},
            {"at": "2025-12-05 10:05", "type": "credential_issued",
             "actor_post": "受理岗", "actor": "系统",
             "detail": "复检凭据已生成，固化受理当时提交的 2 份材料快照"},
            {"at": "2025-12-06 18:20", "type": "supplement_arrived",
             "actor_post": "维修班", "actor": "李明",
             "detail": "A 缺失的维修证明迟到补交到达，状态：待验（BC20251206001）"},
            {"at": "2025-12-06 15:20", "type": "new_defect_found",
             "actor_post": "检验人员", "actor": "检验员周敏",
             "detail": "同位置复查发现新缺陷 C，已单独建条"},
        ],
        "created_at": "2025-12-05 10:00",
    },
    # ---------------- 材料/文件（本身均可读） ----------------
    {
        "id": 100, "kind": "material",
        "material_no": "MAT-100",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "name": "A-维修工单-20251205.txt", "file_name": "A-维修工单-20251205.txt",
        "doc_kind": "维修工单",
        "source": "通达电梯维保有限公司·维修班（李明）",
        "source_post": "维修班", "submitter": "李明",
        "submitted_at": "2025-12-05 09:50",
        "submission_stage": "受理材料", "stage": "受理材料",
        "supplement_no": None,
        "status": "已留存", "verification_status": "已随受理凭据留存",
        "archive_verifiable": False, "needs_site_confirmation": False,
        "content_type": "text/plain; charset=utf-8",
        "content": _WORK_ORDER_CONTENT, "content_encoding": "text",
        "checksum": "sha256:seed-mat-100",
    },
    {
        "id": 102, "kind": "material",
        "material_no": "MAT-102",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "name": "A-维修过程记录.txt", "file_name": "A-维修过程记录.txt",
        "doc_kind": "维修记录",
        "source": "通达电梯维保有限公司·维修班（李明）",
        "source_post": "维修班", "submitter": "李明",
        "submitted_at": "2025-12-05 09:55",
        "submission_stage": "受理材料", "stage": "受理材料",
        "supplement_no": None,
        "status": "已留存", "verification_status": "已随受理凭据留存",
        "archive_verifiable": False, "needs_site_confirmation": False,
        "content_type": "text/plain; charset=utf-8",
        "content": _PROCESS_CONTENT, "content_encoding": "text",
        "checksum": "sha256:seed-mat-102",
    },
    {
        "id": 101, "kind": "material",
        "material_no": "MAT-101",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "name": "A-维修证明（迟到补交）.txt", "file_name": "A-维修证明-WXZM-TD-20251206-03.txt",
        "doc_kind": "维修证明",
        "source": "通达电梯维保有限公司（出具人：李明，证明编号 WXZM-TD-20251206-03）",
        "source_post": "维修班", "submitter": "李明",
        "submitted_at": "2025-12-06 18:20",
        "submission_stage": "补交", "stage": "补交",
        "supplement_no": "BC20251206001",
        "status": "待验", "verification_status": "待验",
        "archive_verifiable": True, "needs_site_confirmation": False,
        "source_doc_no": "WXZM-TD-20251206-03",
        "source_org": "通达电梯维保有限公司",
        "source_registered": True,
        "verification_path": None,
        "linked_application_id": None,
        "content_type": "text/plain; charset=utf-8",
        "content": _REPAIR_CERT_CONTENT, "content_encoding": "text",
        "checksum": "sha256:seed-mat-101",
    },
    {
        "id": 103, "kind": "material",
        "material_no": "MAT-103",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "name": "A-整改后现场照片-20251207.svg", "file_name": "A-整改后现场照片-20251207.svg",
        "doc_kind": "照片",
        "source": "通达电梯维保有限公司·维修班（李明）",
        "source_post": "维修班", "submitter": "李明",
        "submitted_at": "2025-12-07 08:30",
        "submission_stage": "补交", "stage": "补交",
        "supplement_no": "BC20251207002",
        "status": "已提交", "verification_status": "随包备查",
        "archive_verifiable": False, "needs_site_confirmation": True,
        "content_type": "image/svg+xml",
        "content": _PHOTO_SVG, "content_encoding": "text",
        "checksum": "sha256:seed-mat-103",
    },
    {
        "id": 104, "kind": "material",
        "material_no": "MAT-104",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "name": "A-整改完成日期补录单.txt", "file_name": "A-整改完成日期补录单.txt",
        "doc_kind": "完成日期",
        "source": "通达电梯维保有限公司·维修班（李明）",
        "source_post": "维修班", "submitter": "李明",
        "submitted_at": "2025-12-07 09:10",
        "submission_stage": "补交", "stage": "补交",
        "supplement_no": "BC20251207003",
        "status": "已提交", "verification_status": "已记录",
        "archive_verifiable": False, "needs_site_confirmation": True,
        "completion_date": "2025-12-06",
        "content_type": "text/plain; charset=utf-8",
        "content": _COMPLETION_CONTENT, "content_encoding": "text",
        "checksum": "sha256:seed-mat-104",
    },
    # ---------------- 各自独立的补交记录 ----------------
    {
        "id": 201, "kind": "supplement",
        "supplement_no": "BC20251206001",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "material_id": 101,
        "doc_kind": "维修证明", "title": "A 缺失维修证明迟到补交",
        "submitted_at": "2025-12-06 18:20",
        "source": "维修班·李明", "source_post": "维修班",
        "arrival_status": "已到达待验", "status": "待验",
        "note": "原受理缺项 A-REQ-1 的补证文件，随当前复检受理关联。",
    },
    {
        "id": 202, "kind": "supplement",
        "supplement_no": "BC20251207002",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "material_id": 103,
        "doc_kind": "照片", "title": "A 整改后现场照片补交",
        "submitted_at": "2025-12-07 08:30",
        "source": "维修班·李明", "source_post": "维修班",
        "arrival_status": "已到达", "status": "已登记",
        "note": "后补照片，独立补交记录。",
    },
    {
        "id": 203, "kind": "supplement",
        "supplement_no": "BC20251207003",
        "package_id": 1, "defect_code": "A",
        "acceptance_no": "FJ20251205001",
        "material_id": 104,
        "doc_kind": "完成日期", "title": "A 整改完成日期补交",
        "submitted_at": "2025-12-07 09:10",
        "source": "维修班·李明", "source_post": "维修班",
        "arrival_status": "已到达", "status": "已登记",
        "completion_date": "2025-12-06",
        "note": "完成日期后补，独立补交记录。",
    },
    # ---------------- 档案岗可补验的来源登记 ----------------
    {
        "id": 301, "kind": "archive_source",
        "org": "通达电梯维保有限公司",
        "contact": "李明",
        "cert_prefix": "WXZM-TD",
        "registered_certs": ["WXZM-TD-20251206-03"],
        "registered": True,
        "note": "档案岗来源补验时核对的维保单位证明台账。",
    },
    # ---------------- 全局时间线事件 ----------------
    {"id": 400, "kind": "event", "at": "2025-03-20 16:00",
     "package_id": 1, "acceptance_no": None,
     "type": "annual_inspection", "actor_post": "检验机构", "actor": "检验员周敏",
     "detail": "年检 NJ-2025-0320-002 判定不合格，开立缺陷 A、B（同位置独立条目）"},
    {"id": 401, "kind": "event", "at": "2025-12-05 10:05",
     "package_id": 1, "acceptance_no": "FJ20251205001",
     "type": "acceptance_accepted", "actor_post": "受理岗", "actor": "系统",
     "detail": "一次复检受理完成，复检编号 FJ20251205001，凭据固化受理材料快照"},
    {"id": 402, "kind": "event", "at": "2025-12-06 15:20",
     "package_id": 1, "acceptance_no": "FJ20251205001",
     "type": "recheck_new_defect", "actor_post": "检验人员", "actor": "检验员周敏",
     "detail": "同位置复查发现新缺陷 C，拥有独立条目"},
    {"id": 403, "kind": "event", "at": "2025-12-06 18:20",
     "package_id": 1, "acceptance_no": "FJ20251205001",
     "type": "supplement_arrived", "actor_post": "维修班", "actor": "李明",
     "detail": "A 维修证明补交文件到达待验（BC20251206001 / MAT-101）"},
]
