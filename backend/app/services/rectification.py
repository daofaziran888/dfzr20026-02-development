"""整改材料包领域服务。

围绕「年检 → 缺陷条目 → 复检受理凭据 → 材料/补交记录 → A 销项申请 →
系统自动分派（档案补验 / 补检核对）→ 档案核实或真实补检回单 → 维保确认销项」
这条链路实现，所有状态持久化在通用 store 的 ``rectification`` 模块中。

设计要点（对应任务叙述中的不变量）：
- 材料文件始终可读，核验状态不影响文件内容读取；
- 复检受理按请求键幂等，重复提交只产生一个复检编号；
- 受理凭据冻结受理当时的材料快照，后补照片/完成日期另有补交记录；
- 经办人提交 A 销项申请时只表达复用补证与授权交补检岗，不选择办理去向；
- 档案岗把材料交回同一个自动受理请求后，由系统按材料来源特征决定
  「立即档案补验」或「送补检岗核对」，两个岗位都能办理；
- 档案核实通过即可确认 A 销项；转补检后必须收到真实补检回单才能继续；
- B（以及复查新发现的 C）不受 A 路径影响，B 始终等待维保、缺件可查。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from app.store import store

MODULE = "rectification"

# 缺陷/申请/任务/回单/销项的中文状态与阶段码
DEFECT_STAGES = {
    "evidence_pending": "补证待验",
    "waiting_maintenance": "等待维保",
    "application_submitted": "销项办理中",
    "archive_verified": "档案补验通过",
    "recheck_pending": "待补检回单",
    "closure_available": "可销项",
    "closed": "已销项",
}

ARCHIVE_VERIFIED_STATES = {"档案已核实", "档案岗补验来源通过", "已核实"}
RECHECK_CONFIRMED_STATES = {"补检已确认", "补检岗与现场确认通过"}


def pick(data: dict[str, Any] | None, *keys: str, default: Any = None) -> Any:
    """按候选键名（中英文别名）取第一个非空值。"""
    if not data:
        return default
    for key in keys:
        if key in data:
            value = data[key]
            if value is not None and value != "":
                return value
    return default


def as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y", "是", "同意", "已同意", "授权",
                "已授权", "确认", "已确认", "合格", "通过", "ok", "pass"}:
        return True
    if text in {"false", "0", "no", "n", "否", "不同意", "未授权", "拒绝"}:
        return False
    return default


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def today_compact() -> str:
    return datetime.now().strftime("%Y%m%d")


def checksum_of(content: Any) -> str:
    if isinstance(content, str):
        raw = content.encode("utf-8")
    elif content is None:
        raw = b""
    else:
        raw = str(content).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()[:16]


class RectificationService:
    """整改材料包聚合服务：查询视图与全部办理动作。"""

    MODULE = MODULE

    # ------------------------------------------------------------------
    # 基础仓储
    # ------------------------------------------------------------------
    def rows(self) -> list[dict[str, Any]]:
        return store.rows(MODULE)

    def _all(self, kind: str) -> list[dict[str, Any]]:
        return [row for row in self.rows() if row.get("kind") == kind]

    def _get_id(self, record_id: Any) -> dict[str, Any] | None:
        try:
            rid = int(record_id)
        except (TypeError, ValueError):
            return None
        return next((row for row in self.rows() if row.get("id") == rid), None)

    def find(self, kind: str, ref: Any, code_fields: tuple[str, ...]) -> dict[str, Any] | None:
        """按整数 id 或任一业务编号字段查找某类记录。"""
        if ref is None:
            return None
        direct = self._get_id(ref)
        if direct is not None and direct.get("kind") == kind:
            return direct
        text = str(ref).strip()
        for row in self._all(kind):
            for field in code_fields:
                if str(row.get(field) or "") == text:
                    return row
        # 容错：包含匹配（如传入完整 URL 尾部）
        for row in self._all(kind):
            for field in code_fields:
                value = str(row.get(field) or "")
                if value and text in value:
                    return row
        return None

    def _next_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def _seq_code(self, rows: list[dict[str, Any]], kind: str, field: str,
                  prefix: str, width: int = 3) -> str:
        """生成带日期与当日序号的业务编号，如 FJ20261207001 / BC20261207001。"""
        day = today_compact()
        head = f"{prefix}{day}"
        used = 0
        for row in rows:
            if row.get("kind") != kind:
                continue
            code = str(row.get(field) or "")
            if code.startswith(head):
                tail = code[len(head):]
                digits = "".join(ch for ch in tail if ch.isdigit())
                if digits:
                    used = max(used, int(digits))
        return f"{head}{used + 1:0{width}d}"

    def _event(self, rows: list[dict[str, Any]], *, at: str, etype: str,
               actor_post: str = "", actor: str = "", detail: str = "",
               package_id: int | None = None, acceptance_no: str | None = None) -> dict[str, Any]:
        event = {
            "id": self._next_id(rows), "kind": "event", "at": at, "type": etype,
            "package_id": package_id, "acceptance_no": acceptance_no,
            "actor_post": actor_post, "actor": actor, "detail": detail,
        }
        rows.append(event)
        return event

    def _append_record_event(self, record: dict[str, Any], event: dict[str, Any]) -> None:
        record.setdefault("events", []).append(event)

    # ------------------------------------------------------------------
    # 视图装配
    # ------------------------------------------------------------------
    def material_view(self, mat: dict[str, Any]) -> dict[str, Any]:
        view = dict(mat)
        doc_kind = mat.get("doc_kind") or mat.get("kind")
        view["material_id"] = mat.get("id")
        view["文件编号"] = mat.get("material_no") or mat.get("id")
        view["材料名称"] = mat.get("name") or mat.get("file_name")
        # 对外表示材料类型（维修证明/照片/完成日期…）；存储层 kind 是实体判别符
        view["doc_kind"] = mat.get("doc_kind")
        view["kind"] = doc_kind
        view["材料类型"] = doc_kind
        view["提交来源"] = mat.get("source") or mat.get("source_post")
        view["提交时间"] = mat.get("submitted_at")
        view["核验状态"] = mat.get("verification_status") or mat.get("status")
        view["readable"] = True
        view["文件可读"] = True
        view["file_url"] = f"/api/rectification/materials/{mat.get('id')}/file"
        view["download_url"] = f"/api/rectification/materials/{mat.get('id')}/file?download=1"
        view["content_url"] = view["file_url"]
        return view

    def supplement_view(self, sup: dict[str, Any]) -> dict[str, Any]:
        view = dict(sup)
        view["supplement_id"] = sup.get("id")
        view["补交编号"] = sup.get("supplement_no")
        view["补交类型"] = sup.get("doc_kind")
        view["补交时间"] = sup.get("submitted_at")
        view["补交来源"] = sup.get("source")
        if sup.get("material_id"):
            mat = self._get_id(sup["material_id"])
            if mat:
                view["material"] = self.material_view(mat)
                view["file_url"] = f"/api/rectification/materials/{mat['id']}/file"
        return view

    def application_view(self, app: dict[str, Any]) -> dict[str, Any]:
        view = dict(app)
        view["application_id"] = app.get("id")
        view["销项申请编号"] = app.get("application_no")
        view["复检编号"] = app.get("acceptance_no")
        view["缺陷编号"] = app.get("defect_code")
        view["经办人"] = app.get("applicant")
        view["同意当场复用补证"] = as_bool(app.get("consent_reuse"))
        view["授权新材料交补检岗"] = as_bool(app.get("consent_handover"))
        archive_ok = as_bool(app.get("archive_verified"))
        receipt_ok = as_bool(app.get("recheck_received"))
        path = app.get("path")
        confirmable = archive_ok or receipt_ok
        if not confirmable:
            if path == "补检":
                blocked = "已转补检核对，尚未收到真实补检回单，原销项确认不能继续"
            elif app.get("status") == "已销项":
                blocked = ""
            else:
                blocked = "补证尚待核验（档案补验来源或补检岗现场确认均未完成）"
        else:
            blocked = ""
        view["gate"] = {
            "archive_verified": archive_ok,
            "recheck_received": receipt_ok,
            "path": path,
            "confirmable": confirmable,
            "blocked_reason": blocked,
        }
        view["可销项"] = confirmable
        return view

    def acceptance_view(self, acc: dict[str, Any]) -> dict[str, Any]:
        view = dict(acc)
        view["acceptance_id"] = acc.get("id")
        view["复检编号"] = acc.get("acceptance_no")
        view["reinspection_no"] = acc.get("acceptance_no")
        view["受理请求键"] = acc.get("request_key")
        snapshot = acc.get("credential_snapshot") or []
        view["credential"] = {
            "credential_no": acc.get("acceptance_no"),
            "复检编号": acc.get("acceptance_no"),
            "issued_at": acc.get("accepted_at") or acc.get("submitted_at"),
            "snapshot": snapshot,
            "snapshot_count": len(snapshot),
            "note": "复检凭据保留受理当时提交的材料快照；后补照片、完成日期等以独立补交记录留存，不覆盖本快照。",
        }
        apps = [a for a in self._all("application")
                if a.get("acceptance_no") == acc.get("acceptance_no")]
        view["applications"] = [self.application_view(a) for a in apps]
        ev_id = acc.get("evidence_material_id")
        if ev_id:
            mat = self._get_id(ev_id)
            if mat:
                view["evidence_material"] = self.material_view(mat)
        tasks = [t for t in self._all("recheck_task")
                 if t.get("acceptance_no") == acc.get("acceptance_no")]
        view["recheck_tasks"] = [dict(t) for t in tasks]
        view["route_label"] = acc.get("route") or "尚未分派（待档案岗交回自动受理请求）"
        view["assigned_post_label"] = acc.get("assigned_post") or "待定"
        return view

    def defect_view(self, defect: dict[str, Any]) -> dict[str, Any]:
        code = defect.get("code")
        pkg_id = defect.get("package_id")
        mats = [m for m in self._all("material")
                if m.get("defect_code") == code and m.get("package_id") == pkg_id]
        sups = [s for s in self._all("supplement")
                if s.get("defect_code") == code and s.get("package_id") == pkg_id]
        apps = [a for a in self._all("application")
                if a.get("defect_code") == code and a.get("package_id") == pkg_id]
        closures = [c for c in self._all("closure")
                    if c.get("defect_code") == code and c.get("package_id") == pkg_id]

        required: list[dict[str, Any]] = []
        missing: list[dict[str, Any]] = []
        for req in defect.get("requirements") or []:
            item = dict(req)
            mat = self._get_id(req.get("material_id")) if req.get("material_id") else None
            if mat is None and req.get("kind"):
                # 按类型兜底匹配该缺陷下最新材料
                candidates = [m for m in mats if m.get("doc_kind") == req.get("kind")]
                mat = candidates[-1] if candidates else None
                if mat:
                    item["material_id"] = mat.get("id")
            if mat:
                item["material"] = self.material_view(mat)
                vs = str(mat.get("verification_status") or mat.get("status") or "")
                if mat.get("status") in ARCHIVE_VERIFIED_STATES or vs in ARCHIVE_VERIFIED_STATES \
                        or mat.get("status") in RECHECK_CONFIRMED_STATES or vs in RECHECK_CONFIRMED_STATES:
                    state = "已核验"
                elif mat.get("status") == "待验" or vs == "待验":
                    state = "待验"
                else:
                    state = str(req.get("state") or "已提交")
                item["state"] = state
                item["提交来源"] = mat.get("source")
                item["补交编号"] = mat.get("supplement_no")
            else:
                state = "缺件"
                item["state"] = state
            required.append(item)
            if state in ("缺件", "待验"):
                missing.append({
                    "code": req.get("code"), "label": req.get("label"),
                    "kind": req.get("kind"), "state": state,
                    "material_id": item.get("material_id"),
                    "supplement_no": item.get("补交编号"),
                    "source": item.get("提交来源"),
                    "message": ("文件已到达，待岗位核验" if state == "待验"
                                else f"缺少{req.get('label')}，原缺件材料仍可在本包查询"),
                })

        view = dict(defect)
        view["defect_id"] = defect.get("id")
        view["缺陷编号"] = code
        view["缺陷名称"] = defect.get("title")
        view["位置"] = defect.get("location")
        view["状态"] = defect.get("status")
        view["状态码"] = defect.get("stage_code")
        view["来源检查"] = defect.get("source_check")
        view["检查来源"] = defect.get("source_check")
        view["来源维保工作"] = defect.get("source_work")
        view["维保工作来源"] = defect.get("source_work")
        view["required_materials"] = required
        view["requirements"] = required
        view["materials"] = [self.material_view(m) for m in sorted(mats, key=lambda m: m.get("id", 0))]
        view["资料"] = view["materials"]
        view["supplement_records"] = [self.supplement_view(s) for s in sorted(sups, key=lambda s: s.get("id", 0))]
        view["补交记录"] = view["supplement_records"]
        view["missing_items"] = missing
        view["缺项"] = missing
        if apps:
            latest_app = self.application_view(sorted(apps, key=lambda a: a.get("id", 0))[-1])
            view["closure_application"] = latest_app
            view["销项申请"] = latest_app
        if closures:
            view["closure"] = dict(sorted(closures, key=lambda c: c.get("id", 0))[-1])
            view["销项记录"] = view["closure"]
        # 下一步提示
        if defect.get("stage_code") == "closed":
            nxt = "该缺陷已完成维保销项"
        elif defect.get("stage_code") == "waiting_maintenance":
            nxt = "仍为等待维保，待维保班派工并补齐材料；原缺件可查"
        elif defect.get("stage_code") in ("evidence_pending",):
            nxt = "待经办人提交销项申请并授权复用补证；补证到达后由岗位核验"
        elif defect.get("stage_code") == "application_submitted":
            nxt = "销项申请已提交，待档案岗/补检岗核验新材料"
        elif defect.get("stage_code") == "recheck_pending":
            nxt = "已送补检岗核对，收到真实补检回单后可继续销项确认"
        elif defect.get("stage_code") == "archive_verified" or defect.get("stage_code") == "closure_available":
            nxt = "证据已核验，维修班可用复检凭据立即完成 A 销项确认"
        else:
            nxt = ""
        view["next_action"] = nxt
        view["下一步"] = nxt
        return view

    def build_package_view(self, pkg: dict[str, Any]) -> dict[str, Any]:
        pkg_id = pkg["id"]
        defects = [d for d in self._all("defect") if d.get("package_id") == pkg_id]
        defects.sort(key=lambda d: d.get("id", 0))
        materials = [m for m in self._all("material") if m.get("package_id") == pkg_id]
        supplements = [s for s in self._all("supplement") if s.get("package_id") == pkg_id]
        acceptances = [a for a in self._all("acceptance") if a.get("package_id") == pkg_id]
        applications = [a for a in self._all("application") if a.get("package_id") == pkg_id]
        tasks = [t for t in self._all("recheck_task") if t.get("package_id") == pkg_id]
        receipts = [r for r in self._all("recheck_receipt") if r.get("package_id") == pkg_id]
        closures = [c for c in self._all("closure") if c.get("package_id") == pkg_id]
        timeline = [e for e in self._all("event") if e.get("package_id") == pkg_id]
        timeline.sort(key=lambda e: (str(e.get("at") or ""), e.get("id", 0)))

        defect_views = [self.defect_view(d) for d in defects]
        total_missing = sum(len(dv["missing_items"]) for dv in defect_views)
        closed = sum(1 for d in defects if d.get("stage_code") == "closed")
        waiting = sum(1 for d in defects if d.get("stage_code") == "waiting_maintenance")
        pending_verify = sum(
            1 for dv in defect_views
            if any(m["state"] == "待验" for m in dv["missing_items"]))

        source_check = {
            "annual_id": pkg.get("annual_id"),
            "check_no": pkg.get("check_no"),
            "检查编号": pkg.get("check_no"),
            "inspection_date": pkg.get("inspection_date"),
            "年检日期": pkg.get("inspection_date"),
            "inspection_org": pkg.get("inspection_org"),
            "检验机构": pkg.get("inspection_org"),
            "conclusion": pkg.get("conclusion"),
            "检验结论": pkg.get("conclusion"),
            "rectify_deadline": pkg.get("rectify_deadline"),
            "整改期限": pkg.get("rectify_deadline"),
        }
        view: dict[str, Any] = {
            "ok": True,
            "message": "整改材料包视图：按缺陷排列检查与维修资料、提交来源和缺项",
            "view": "rectification_material_package",
            "view_type": "rectification_material_package",
            "package_id": pkg.get("id"),
            "package_no": pkg.get("package_no"),
            "材料包编号": pkg.get("package_no"),
            "title": pkg.get("title"),
            "材料包名称": pkg.get("title"),
            "annual_id": pkg.get("annual_id"),
            "elevator_code": pkg.get("elevator_code"),
            "电梯编号": pkg.get("elevator_code"),
            "use_unit": pkg.get("use_unit"),
            "使用单位": pkg.get("use_unit"),
            "address": pkg.get("address"),
            "安装地址": pkg.get("address"),
            "location": pkg.get("location"),
            "位置": pkg.get("location"),
            "status": pkg.get("status"),
            "状态": pkg.get("status"),
            "source_check": source_check,
            "来源检查": source_check,
            "annual": source_check,
            "package": dict(pkg),
            "defects": defect_views,
            "缺陷条目": defect_views,
            "materials": [self.material_view(m) for m in sorted(materials, key=lambda m: m.get("id", 0))],
            "materials_by_defect": {
                dv["code"]: dv["materials"] for dv in defect_views
            },
            "supplements": [self.supplement_view(s) for s in sorted(supplements, key=lambda s: s.get("id", 0))],
            "supplement_records": [self.supplement_view(s) for s in sorted(supplements, key=lambda s: s.get("id", 0))],
            "补交记录": [self.supplement_view(s) for s in sorted(supplements, key=lambda s: s.get("id", 0))],
            "acceptances": [self.acceptance_view(a) for a in sorted(acceptances, key=lambda a: a.get("id", 0))],
            "复检受理": [self.acceptance_view(a) for a in sorted(acceptances, key=lambda a: a.get("id", 0))],
            "closure_applications": [self.application_view(a) for a in sorted(applications, key=lambda a: a.get("id", 0))],
            "销项申请": [self.application_view(a) for a in sorted(applications, key=lambda a: a.get("id", 0))],
            "recheck_tasks": [dict(t) for t in sorted(tasks, key=lambda t: t.get("id", 0))],
            "recheck_receipts": [dict(r) for r in sorted(receipts, key=lambda r: r.get("id", 0))],
            "closures": [dict(c) for c in sorted(closures, key=lambda c: c.get("id", 0))],
            "销项记录": [dict(c) for c in sorted(closures, key=lambda c: c.get("id", 0))],
            "timeline": timeline,
            "时间线": timeline,
            "summary": {
                "defect_count": len(defects),
                "缺陷数": len(defects),
                "missing_item_count": total_missing,
                "缺项数": total_missing,
                "pending_verification_count": pending_verify,
                "待验数": pending_verify,
                "waiting_maintenance_count": waiting,
                "等待维保数": waiting,
                "closed_count": closed,
                "已销项数": closed,
                "acceptance_count": len(acceptances),
                "supplement_count": len(supplements),
            },
        }
        return view

    def list_packages(self, *, annual_id: Any = None, elevator: str | None = None,
                      status: str | None = None, keyword: str | None = None) -> dict[str, Any]:
        pkgs = self._all("package")
        if annual_id not in (None, ""):
            ref = str(annual_id)
            pkgs = [p for p in pkgs
                    if str(p.get("annual_id")) == ref or str(p.get("check_no") or "") == ref
                    or str(p.get("id")) == ref or str(p.get("package_no") or "") == ref]
        if elevator:
            needle = elevator.strip().casefold()
            pkgs = [p for p in pkgs if needle in str(p.get("elevator_code", "")).casefold()]
        if status:
            pkgs = [p for p in pkgs if p.get("status") == status or p.get("stage_code") == status]
        if keyword:
            kw = keyword.strip().casefold()
            pkgs = [p for p in pkgs if kw in " ".join(str(p.get(k, "")) for k in
                    ("package_no", "title", "elevator_code", "use_unit", "location")).casefold()]
        items = []
        for p in sorted(pkgs, key=lambda p: p.get("id", 0)):
            view = self.build_package_view(p)
            items.append({
                "package_id": p["id"], "package_no": p.get("package_no"),
                "title": p.get("title"), "elevator_code": p.get("elevator_code"),
                "location": p.get("location"), "status": p.get("status"),
                "summary": view["summary"],
            })
        return {"ok": True, "total": len(items), "items": items, "packages": items}

    def get_package(self, ref: Any) -> dict[str, Any]:
        pkg = self.find("package", ref, ("package_no", "title"))
        if pkg is None:
            # 允许用年检记录 id / 检查编号定位
            for p in self._all("package"):
                if str(p.get("annual_id")) == str(ref) or str(p.get("check_no") or "") == str(ref):
                    pkg = p
                    break
        if pkg is None:
            raise HTTPException(404, detail=f"整改材料包不存在：{ref}")
        return self.build_package_view(pkg)

    def create_package(self, data: dict[str, Any]) -> dict[str, Any]:
        """登记一个整改材料包（通常由年检不合格记录触发）。"""
        with store.edit(MODULE):
            rows = self.rows()
            now = now_text()
            pid = self._next_id(rows)
            package_no = pick(data, "package_no", "材料包编号", default=None) or \
                f"PKG-{datetime.now().year}-{pid:03d}"
            annual_ref = pick(data, "annual_id", "annualId", "年检记录id", "年检记录")
            pkg = {
                "id": pid, "kind": "package",
                "package_no": package_no,
                "title": pick(data, "title", "name", "材料包名称",
                              default=f"整改材料包 {package_no}"),
                "annual_id": annual_ref,
                "check_no": pick(data, "check_no", "检查编号", "检验编号", default=None),
                "elevator_code": pick(data, "elevator_code", "elevatorId", "电梯编号", default=None),
                "use_unit": pick(data, "use_unit", "使用单位", default=None),
                "address": pick(data, "address", "安装地址", default=None),
                "location": pick(data, "location", "位置", default=None),
                "inspection_date": pick(data, "inspection_date", "年检日期", default=None),
                "inspection_org": pick(data, "inspection_org", "检验机构", default=None),
                "conclusion": pick(data, "conclusion", "检验结论", default="不合格"),
                "rectify_deadline": pick(data, "rectify_deadline", "整改期限", default=None),
                "status": pick(data, "status", default="整改中"),
                "stage_code": "rectifying",
                "created_at": now,
                "remark": pick(data, "remark", "备注", default=None),
            }
            rows.append(pkg)
            self._event(rows, at=now, etype="package_created", actor_post="受理岗",
                        actor=pick(data, "operator", "操作人", default="系统"),
                        detail=f"新建整改材料包 {package_no}", package_id=pid)
            view = self.build_package_view(pkg)
            return {"ok": True, "message": f"整改材料包已创建：{package_no}",
                    "package": view, "entry": view, "data": view,
                    "package_id": pid, "package_no": package_no}

    # ------------------------------------------------------------------
    # 复检受理（幂等）
    # ------------------------------------------------------------------
    def create_acceptance(self, data: dict[str, Any]) -> dict[str, Any]:
        request_key = pick(data, "request_key", "request_id", "idempotency_key",
                           "idempotencyKey", "idempotency", "biz_key", "business_key",
                           "acceptance_request_key", "acceptance_request_id",
                           "request_no", "req_no", "req_id", "serial_no",
                           "请求编号", "受理请求号", "受理请求编号", "幂等键", "requestNo")
        package_ref = pick(data, "package_id", "package_no", "材料包编号")
        annual_ref = pick(data, "annual_id", "annualId", "annual_record_id", "年检记录id", "年检记录")
        elevator = pick(data, "elevator_code", "elevatorId", "电梯编号")
        inspector = pick(data, "inspector", "inspector_name", "检验人员", "检验员")
        materials_in = pick(data, "materials", "material_list", "files", "材料", "提交材料", default=[])
        if isinstance(materials_in, dict):
            materials_in = [materials_in]
        new_defects = pick(data, "new_defects", "defects_found", "复查新缺陷", default=[])
        if isinstance(new_defects, dict):
            new_defects = [new_defects]

        # 幂等键缺省时按请求内容派生，保证重复提交同一请求得到同一编号
        if not request_key:
            canonical = {
                "annual": str(annual_ref or ""), "elevator": str(elevator or ""),
                "inspector": str(inspector or ""),
                "materials": sorted(
                    [str(m.get("name") or m.get("file_name") or "") + "|" +
                     str(m.get("kind") or m.get("材料类型") or "") for m in materials_in
                    if isinstance(m, dict)]),
            }
            request_key = "AUTO-" + hashlib.sha1(
                str(canonical).encode("utf-8")).hexdigest()[:16]

        with store.edit(MODULE):
            rows = self.rows()
            now = now_text()
            existing = next((a for a in self._all("acceptance")
                             if a.get("request_key") == request_key), None)
            if existing is not None:
                view = self.acceptance_view(existing)
                return {"ok": True, "replayed": True, "duplicate": True,
                        "message": f"同一受理请求重复提交，沿用复检编号 {existing['acceptance_no']}",
                        "acceptance": view, "entry": view, "data": view,
                        "acceptance_no": existing["acceptance_no"],
                        "reinspection_no": existing["acceptance_no"],
                        "复检编号": existing["acceptance_no"]}

            pkg = self._resolve_package_locked(rows, package_ref, annual_ref, elevator,
                                                fallback_first=False)
            if pkg is None:
                # 全新场景：随受理请求自动开立整改材料包，保证链路可独立跑通
                pkg_pid = self._next_id(rows)
                pkg = {
                    "id": pkg_pid, "kind": "package",
                    "package_no": f"PKG-{datetime.now().year}-{pkg_pid:03d}",
                    "title": pick(data, "title", "材料包名称",
                                  default=f"年检整改材料包 {elevator or annual_ref or ''}"),
                    "annual_id": annual_ref,
                    "check_no": pick(data, "check_no", "检查编号", default=None),
                    "elevator_code": elevator,
                    "use_unit": pick(data, "use_unit", "使用单位", default=None),
                    "address": pick(data, "address", "安装地址", default=None),
                    "location": pick(data, "location", "位置", default=None),
                    "inspection_date": pick(data, "inspection_date", "年检日期", default=None),
                    "inspection_org": pick(data, "inspector_org", "检验机构", default=None),
                    "conclusion": "不合格", "rectify_deadline": None,
                    "status": "整改中", "stage_code": "rectifying",
                    "created_at": now, "remark": "随复检受理自动开立",
                }
                rows.append(pkg)
                self._event(rows, at=now, etype="package_created", actor_post="受理岗",
                            actor=inspector or "系统", detail="随复检受理自动开立整改材料包",
                            package_id=pkg["id"])

            acc_no = pick(data, "acceptance_no", "reinspection_no", "复检编号", default=None) \
                or self._seq_code(rows, "acceptance", "acceptance_no", "FJ", 3)
            if any(a.get("acceptance_no") == acc_no for a in self._all("acceptance")):
                acc_no = self._seq_code(rows, "acceptance", "acceptance_no", "FJ", 3)

            acc_id = self._next_id(rows)
            acc = {
                "id": acc_id, "kind": "acceptance",
                "acceptance_no": acc_no, "reinspection_no": acc_no,
                "request_key": request_key,
                "package_id": pkg["id"],
                "annual_id": pick(data, "annual_id", default=pkg.get("annual_id")),
                "elevator_code": elevator or pkg.get("elevator_code"),
                "location": pick(data, "location", "位置", default=pkg.get("location")),
                "inspector": inspector or "检验人员",
                "inspector_org": pick(data, "inspector_org", "检验机构", default=pkg.get("inspection_org")),
                "submitted_at": pick(data, "submitted_at", "提交时间", default=now),
                "accepted_at": now,
                "status": "已受理", "stage_code": "accepted", "stage": "材料核验",
                "defect_codes": list(pick(data, "defect_codes", "缺陷编号", default=[]) or []),
                "evidence_material_id": None,
                "linked_application_id": None,
                "route": None, "route_code": None,
                "assigned_post": None, "assigned_post_code": None,
                "credential_snapshot": [],
                "events": [],
                "created_at": now,
            }
            # 先入列以占用 id 序列，避免后续材料/缺陷分配到与受理单相同的 id
            rows.append(acc)
            # 保存受理当时材料并冻结快照
            snapshot: list[dict[str, Any]] = []
            for item in materials_in:
                if not isinstance(item, dict):
                    continue
                mat = self._build_material(rows, item, pkg=pkg, acc=acc,
                                           stage="受理材料", now=now)
                rows.append(mat)
                snapshot.append({
                    "material_id": mat["id"], "material_no": mat.get("material_no"),
                    "name": mat.get("name"), "kind": mat.get("doc_kind"),
                    "source": mat.get("source"), "submitted_at": mat.get("submitted_at"),
                    "checksum": mat.get("checksum"),
                })
            acc["credential_snapshot"] = snapshot
            # 复查新发现缺陷：各自独立条目，来源指向本次复检
            for item in new_defects:
                defect = self._build_defect(
                    rows, item, pkg=pkg,
                    source_check={
                        "type": "reinspection", "acceptance_no": acc_no,
                        "check_no": acc_no, "title": "一次复检（同位置复查）",
                        "date": now[:10], "org": acc["inspector_org"],
                        "inspector": acc["inspector"],
                    }, now=now)
                rows.append(defect)
                if defect.get("code") not in acc["defect_codes"]:
                    acc["defect_codes"].append(defect["code"])
            self._event(rows, at=now, etype="acceptance_accepted", actor_post="受理岗",
                        actor=acc["inspector"],
                        detail=f"检验人员提交同一受理请求，系统生成唯一复检编号 {acc_no}",
                        package_id=pkg["id"], acceptance_no=acc_no)
            view = self.acceptance_view(acc)
            return {"ok": True, "replayed": False, "duplicate": False,
                    "message": f"复检受理已保存，复检编号 {acc_no}（受理材料已固化为凭据快照）",
                    "acceptance": view, "entry": view, "data": view,
                    "复检编号": acc_no}

    def _resolve_package_locked(self, rows: list[dict[str, Any]], package_ref: Any,
                                 annual_ref: Any, elevator: Any,
                                 fallback_first: bool = True) -> dict[str, Any] | None:
        pkgs = [r for r in rows if r.get("kind") == "package"]
        if package_ref not in (None, ""):
            found = next((p for p in pkgs if str(p.get("id")) == str(package_ref)
                          or p.get("package_no") == package_ref), None)
            if found:
                return found
        if annual_ref not in (None, ""):
            found = next((p for p in pkgs if str(p.get("annual_id")) == str(annual_ref)
                          or str(p.get("check_no") or "") == str(annual_ref)), None)
            if found:
                return found
        if elevator:
            found = next((p for p in pkgs if p.get("elevator_code") == elevator), None)
            if found:
                return found
        return pkgs[0] if fallback_first and pkgs else None

    # ------------------------------------------------------------------
    # 材料 / 补交记录 / 缺陷登记
    # ------------------------------------------------------------------
    def _build_material(self, rows: list[dict[str, Any]], item: dict[str, Any], *,
                        pkg: dict[str, Any], acc: dict[str, Any] | None,
                        stage: str, now: str) -> dict[str, Any]:
        mid = self._next_id(rows)
        doc_kind = pick(item, "doc_kind", "kind", "material_type", "type", "材料类型", "资料类型",
                        default="资料")
        name = pick(item, "name", "file_name", "filename", "title", "材料名称", "文件名",
                    default=f"{doc_kind}-{mid}")
        content = pick(item, "content", "file_content", "text", "内容", default=None)
        content_type = pick(item, "content_type", "media_type", "文件类型",
                            default="text/plain; charset=utf-8")
        source = pick(item, "source", "submit_source", "提交来源", "来源", "issuer",
                      default="维修班")
        submitted_at = pick(item, "submitted_at", "submit_time", "提交时间", "到达时间", default=now)
        supplement_no = pick(item, "supplement_no", "补交编号", "supplementNo")
        is_supplement = stage == "补交" or as_bool(pick(item, "is_supplement", "as_supplement",
                                                         "is_late", "是否补交")) or bool(supplement_no)
        if is_supplement and not supplement_no:
            supplement_no = self._seq_code(rows, "supplement", "supplement_no", "BC", 3)
        status = pick(item, "status", default=("待验" if is_supplement and
                                                as_bool(pick(item, "pending_verification", default=True))
                                                else "已留存"))
        verification_status = pick(item, "verification_status", "核验状态",
                                   default=("待验" if status == "待验" else status))
        mat = {
            "id": mid, "kind": "material",
            "material_no": pick(item, "material_no", "material_id_code", "文件编号",
                                 default=f"MAT-{mid}"),
            "package_id": pkg.get("id"),
            "defect_code": pick(item, "defect_code", "code", "缺陷编号", "defect", default=None),
            "acceptance_no": pick(item, "acceptance_no", "reinspection_no", "复检编号",
                                  default=(acc or {}).get("acceptance_no")),
            "name": name, "file_name": pick(item, "file_name", default=name),
            "doc_kind": doc_kind,
            "source": source,
            "source_post": pick(item, "source_post", "提交岗位", "来源岗位",
                                default=("维修班" if "维修" in str(source) else "")),
            "submitter": pick(item, "submitter", "operator", "提交人", default=None),
            "submitted_at": submitted_at,
            "submission_stage": "补交" if is_supplement else "受理材料",
            "stage": "补交" if is_supplement else "受理材料",
            "supplement_no": supplement_no,
            "status": status, "verification_status": verification_status,
            "archive_verifiable": as_bool(pick(item, "archive_verifiable", "可档案补验",
                                               default=False)),
            "needs_site_confirmation": as_bool(pick(item, "needs_site_confirmation",
                                                    "需现场确认", default=False)),
            "route_hint": pick(item, "route_hint", "verification_route", "route_policy",
                               "核验方式", default=None),
            "source_doc_no": pick(item, "source_doc_no", "doc_no", "证明编号", "文件编号来源",
                                  default=None),
            "source_org": pick(item, "source_org", "出具单位", default=None),
            "source_registered": as_bool(pick(item, "source_registered", "来源已登记",
                                               default=False)),
            "verification_path": None,
            "linked_application_id": None,
            "completion_date": pick(item, "completion_date", "完成日期", default=None),
            "content_type": content_type,
            "content": content if content is not None else
                       f"【{doc_kind}】{name}\n提交来源：{source}\n提交时间：{submitted_at}\n（系统留存的可读材料文本）\n",
            "content_encoding": pick(item, "content_encoding", default="text"),
            "checksum": checksum_of(content if content is not None else name),
            "note": pick(item, "note", "remark", "备注", default=None),
        }
        return mat

    def add_material(self, data: dict[str, Any]) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = self.rows()
            pkg = self._resolve_package_locked(
                rows, pick(data, "package_id", "package_no", "材料包编号"),
                pick(data, "annual_id", "年检记录"), pick(data, "elevator_code", "电梯编号"))
            if pkg is None:
                raise HTTPException(404, "找不到整改材料包")
            acc = None
            acc_ref = pick(data, "acceptance_no", "reinspection_no", "复检编号")
            if acc_ref:
                acc = self.find("acceptance", acc_ref, ("acceptance_no", "request_key"))
            stage = pick(data, "submission_stage", "stage", "材料阶段",
                         default=("补交" if as_bool(pick(data, "is_supplement", "是否补交"))
                                  else "受理材料"))
            mat = self._build_material(rows, data, pkg=pkg, acc=acc, stage=stage,
                                        now=now_text())
            rows.append(mat)
            if mat.get("defect_code"):
                defect = next((d for d in self._all("defect")
                               if d.get("package_id") == pkg["id"] and d.get("code") == mat["defect_code"]), None)
                if defect is not None:
                    for req in defect.get("requirements") or []:
                        if req.get("kind") == mat.get("doc_kind") and not req.get("material_id"):
                            req["material_id"] = mat["id"]
                            req["state"] = mat.get("status")
            if mat.get("submission_stage") == "补交" and as_bool(pick(data, "create_supplement",
                                                                       "登记补交记录", default=True)):
                sup = self._build_supplement(rows, mat, now_text())
                rows.append(sup)
                self._event(rows, at=mat["submitted_at"] or now_text(),
                            etype="supplement_arrived", actor_post=mat.get("source_post") or "维修班",
                            actor=mat.get("submitter") or "",
                            detail=f"{mat['defect_code']} 补交{mat.get('doc_kind')}到达：{mat['name']}（{sup['supplement_no']}，{mat['status']}）",
                            package_id=pkg["id"], acceptance_no=mat.get("acceptance_no"))
            return {"ok": True, "message": f"材料已保存且文件可读：{mat['name']}",
                    "material": self.material_view(mat), "entry": self.material_view(mat),
                    "data": self.material_view(mat)}

    def _build_supplement(self, rows: list[dict[str, Any]], mat: dict[str, Any], now: str) -> dict[str, Any]:
        return {
            "id": self._next_id(rows), "kind": "supplement",
            "supplement_no": mat.get("supplement_no") or self._seq_code(rows, "supplement",
                                                                        "supplement_no", "BC", 3),
            "package_id": mat.get("package_id"),
            "defect_code": mat.get("defect_code"),
            "acceptance_no": mat.get("acceptance_no"),
            "material_id": mat["id"],
            "doc_kind": mat.get("doc_kind"),
            "title": f"{mat.get('defect_code') or ''} {mat.get('doc_kind')}补交：{mat.get('name')}",
            "submitted_at": mat.get("submitted_at") or now,
            "source": mat.get("source"), "source_post": mat.get("source_post"),
            "arrival_status": "已到达" + ("待验" if mat.get("status") == "待验" else ""),
            "status": mat.get("status"),
            "completion_date": mat.get("completion_date"),
            "note": mat.get("note"),
        }

    def create_supplement(self, data: dict[str, Any]) -> dict[str, Any]:
        # 补交登记本质是「材料文件 + 独立补交记录」一起落账
        data = dict(data)
        data.setdefault("is_supplement", True)
        data.setdefault("create_supplement", True)
        return self.add_material(data)

    def _build_defect(self, rows: list[dict[str, Any]], item: dict[str, Any], *,
                      pkg: dict[str, Any], source_check: dict[str, Any] | None,
                      now: str) -> dict[str, Any]:
        code = pick(item, "code", "defect_code", "缺陷编号", "defect", default=None)
        existing_codes = {d.get("code") for d in self._all("defect")
                          if d.get("package_id") == pkg["id"]}
        if not code or code in existing_codes:
            code = f"NEW-{self._next_id(rows)}"
        requirements = []
        for req in pick(item, "requirements", "required_materials", "缺件材料", default=[]) or []:
            if isinstance(req, dict):
                requirements.append({
                    "code": req.get("code") or f"{code}-REQ-{len(requirements)+1}",
                    "label": pick(req, "label", "name", "材料名称", default=req.get("kind", "材料")),
                    "kind": pick(req, "kind", "type", "材料类型", default=req.get("label", "资料")),
                    "required": as_bool(req.get("required", True), default=True),
                    "material_id": req.get("material_id"),
                    "state": req.get("state", "缺件"),
                })
            else:
                requirements.append({"code": f"{code}-REQ-{len(requirements)+1}",
                                     "label": str(req), "kind": str(req), "required": True,
                                     "material_id": None, "state": "缺件"})
        return {
            "id": self._next_id(rows), "kind": "defect",
            "code": code, "package_id": pkg["id"],
            "title": pick(item, "title", "name", "缺陷名称", "描述", default=f"缺陷 {code}"),
            "description": pick(item, "description", "detail", "说明", default=""),
            "location": pick(item, "location", "位置", default=pkg.get("location")),
            "severity": pick(item, "severity", "严重程度", default="一般"),
            "status": pick(item, "status", default="等待维保"),
            "stage_code": pick(item, "stage_code", default="waiting_maintenance"),
            "found_during_recheck": as_bool(pick(item, "found_during_recheck", "复查发现",
                                                 default=source_check and source_check.get("type") == "reinspection")),
            "source_check": pick(item, "source_check", "来源检查", "检查来源", default=source_check),
            "source_work": pick(item, "source_work", "来源维保工作", "维保工作来源", default=None),
            "requirements": requirements,
            "selected_for_closure": False,
            "created_at": now,
        }

    def add_defect(self, data: dict[str, Any]) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = self.rows()
            pkg = self._resolve_package_locked(
                rows, pick(data, "package_id", "package_no", "材料包编号"),
                pick(data, "annual_id", "年检记录"), pick(data, "elevator_code", "电梯编号"))
            if pkg is None:
                raise HTTPException(404, "找不到整改材料包")
            source_check = None
            acc_ref = pick(data, "acceptance_no", "reinspection_no", "复检编号")
            if acc_ref:
                acc = self.find("acceptance", acc_ref, ("acceptance_no",))
                if acc:
                    source_check = {
                        "type": "reinspection", "acceptance_no": acc["acceptance_no"],
                        "check_no": acc["acceptance_no"], "title": "一次复检（同位置复查）",
                        "date": (acc.get("submitted_at") or "")[:10],
                        "org": acc.get("inspector_org"), "inspector": acc.get("inspector"),
                    }
            defect = self._build_defect(rows, data, pkg=pkg, source_check=source_check,
                                        now=now_text())
            rows.append(defect)
            self._event(rows, at=now_text(), etype="new_defect_added",
                        actor_post=pick(data, "actor_post", "岗位", default="检验人员"),
                        actor=pick(data, "actor", "操作人", default=""),
                        detail=f"同位置新增缺陷条目 {defect['code']}：{defect['title']}（独立条目）",
                        package_id=pkg["id"],
                        acceptance_no=source_check and source_check.get("acceptance_no"))
            return {"ok": True, "message": f"缺陷 {defect['code']} 已作为独立条目登记",
                    "defect": self.defect_view(defect), "entry": self.defect_view(defect),
                    "data": self.defect_view(defect)}

    # ------------------------------------------------------------------
    # A 销项申请（经办人明确同意，不选办理类型）
    # ------------------------------------------------------------------
    def create_closure_application(self, data: dict[str, Any]) -> dict[str, Any]:
        acc_ref = pick(data, "acceptance_no", "reinspection_no", "credential_no",
                       "复检编号", "复检凭据号", "credential")
        defect_code = str(pick(data, "defect_code", "code", "缺陷编号", "defect", default="A"))
        with store.edit(MODULE):
            rows = self.rows()
            acc = self.find("acceptance", acc_ref, ("acceptance_no", "request_key")) if acc_ref else None
            if acc is None:
                raise HTTPException(404, f"找不到复检凭据/受理请求：{acc_ref}（请用复检编号）")
            pkg = next((p for p in self._all("package") if p["id"] == acc.get("package_id")), None)
            if pkg is None:
                raise HTTPException(404, "复检受理关联的材料包不存在")
            defect = next((d for d in self._all("defect")
                           if d.get("package_id") == pkg["id"] and str(d.get("code")) == defect_code), None)
            if defect is None:
                raise HTTPException(404, f"材料包中不存在缺陷条目 {defect_code}")
            if defect.get("stage_code") == "closed":
                raise HTTPException(409, f"缺陷 {defect_code} 已销项，无需重复提交申请")

            # 同一受理 + 同一缺陷的在办申请幂等返回（同一张 A 销项申请）
            existing = next((a for a in self._all("application")
                             if a.get("acceptance_no") == acc["acceptance_no"]
                             and a.get("defect_code") == defect_code
                             and a.get("status") not in ("已销项", "已撤回")), None)
            if existing is not None:
                view = self.application_view(existing)
                return {"ok": True, "replayed": True, "duplicate": True,
                        "message": f"同一张 {defect_code} 销项申请已提交：{existing['application_no']}",
                        "application": view, "entry": view, "data": view}

            consent_reuse = as_bool(pick(data, "consent_reuse", "reuse_supplement",
                                         "reuse_on_spot", "同意当场复用补证", "当场复用补证",
                                         "同意复用补证"), default=True)
            consent_handover = as_bool(pick(data, "consent_handover", "authorize_recheck",
                                            "authorize_handover", "authorize_new_material_to_recheck",
                                            "授权将正在核验的新材料交给补检岗",
                                            "授权交补检岗", "授权补检岗"), default=True)
            # 注意：经办人的任何「办理类型/去向」选择都不参与系统分派
            app_id = self._next_id(rows)
            app_no = self._seq_code(rows, "application", "application_no", "XA", 3)
            now = now_text()
            evidence_id = pick(data, "material_id", "materialId", "evidence_material_id",
                               "evidenceMaterialId", "file_id", "文件id", "补证材料id")
            evidence = self._get_id(evidence_id) if evidence_id else None
            if evidence is None:
                # 关联同一笔待验补证：优先受理上登记的证据材料，其次该缺陷最新待验材料
                evidence = self._get_id(acc.get("evidence_material_id")) if acc.get("evidence_material_id") else None
                if evidence is None:
                    pendings = [m for m in self._all("material")
                                if m.get("defect_code") == defect_code
                                and m.get("status") == "待验"]
                    evidence = sorted(pendings, key=lambda m: m.get("id", 0))[-1] if pendings else None
            if evidence is not None:
                evidence["linked_application_id"] = app_id
                if not evidence.get("acceptance_no"):
                    evidence["acceptance_no"] = acc["acceptance_no"]
                acc["evidence_material_id"] = evidence["id"]

            application = {
                "id": app_id, "kind": "application",
                "application_no": app_no,
                "package_id": pkg["id"],
                "acceptance_id": acc["id"], "acceptance_no": acc["acceptance_no"],
                "request_key": acc.get("request_key"),
                "defect_code": defect_code,
                "applicant": pick(data, "applicant", "handler", "operator", "经办人",
                                  default="经办人"),
                "applicant_post": pick(data, "applicant_post", "经办岗位", default="使用单位经办人"),
                "submitted_at": now,
                "status": "已提交", "stage_code": "submitted",
                "consent_reuse": consent_reuse,
                "consent_handover": consent_handover,
                "consent_summary": "经办人明确同意当场复用同一笔待验补证，并授权将正在核验的新材料交补检岗；未选择办理类型，去向由系统确定。",
                "handling_type_chosen_by_applicant": None,
                "evidence_material_id": evidence and evidence["id"],
                "path": None,
                "archive_verified": False,
                "recheck_received": False,
                "archive_verification_id": None,
                "recheck_task_id": None,
                "receipt_id": None,
                "closure_id": None,
                "note": pick(data, "note", "remark", "备注", default=None),
                "events": [{
                    "at": now, "type": "application_submitted",
                    "actor_post": "经办人", "actor": pick(data, "applicant", "经办人", default="经办人"),
                    "detail": f"提交缺陷 {defect_code} 销项申请 {app_no}；同意当场复用补证="
                              f"{consent_reuse}，授权交补检岗={consent_handover}；不指定办理去向",
                }],
            }
            rows.append(application)
            acc["linked_application_id"] = app_id
            acc.setdefault("events", []).append(application["events"][0])
            defect["selected_for_closure"] = True
            defect["status"] = DEFECT_STAGES["application_submitted"]
            defect["stage_code"] = "application_submitted"
            self._event(rows, at=now, etype="closure_application_submitted",
                        actor_post="经办人", actor=application["applicant"],
                        detail=f"同一张 {defect_code} 销项申请 {app_no} 已提交，关联复检凭据 {acc['acceptance_no']} 与同一笔待验补证",
                        package_id=pkg["id"], acceptance_no=acc["acceptance_no"])
            view = self.application_view(application)
            return {"ok": True, "replayed": False,
                    "message": f"{defect_code} 销项申请 {app_no} 已提交：补证将随复检受理 {acc['acceptance_no']} 关联给实际负责岗位，办理去向由系统确定",
                    "application": view, "entry": view, "data": view,
                    "application_no": app_no, "defect_code": defect_code}

    def get_application(self, ref: Any) -> dict[str, Any]:
        app = self.find("application", ref, ("application_no",))
        if app is None:
            raise HTTPException(404, f"销项申请不存在：{ref}")
        return self.application_view(app)

    def list_applications(self, acceptance_no: str | None = None,
                          defect_code: str | None = None) -> list[dict[str, Any]]:
        apps = self._all("application")
        if acceptance_no:
            apps = [a for a in apps if a.get("acceptance_no") == acceptance_no]
        if defect_code:
            apps = [a for a in apps if a.get("defect_code") == defect_code]
        return [self.application_view(a) for a in sorted(apps, key=lambda a: a.get("id", 0))]

    def _find_active_application(self, acceptance_no: str | None, *,
                                 defect_code: Any = None,
                                 material_id: Any = None) -> dict[str, Any] | None:
        """按 证据材料 → 受理+缺陷 → 受理下最新在办申请 的顺序定位销项申请。"""
        active = [a for a in self._all("application")
                  if a.get("status") not in ("已销项", "已撤回")]
        if material_id is not None:
            hit = next((a for a in active if a.get("evidence_material_id") == material_id), None)
            if hit:
                return hit
        if acceptance_no:
            same_acc = [a for a in active if a.get("acceptance_no") == acceptance_no]
            if defect_code:
                hit = next((a for a in same_acc if str(a.get("defect_code")) == str(defect_code)), None)
                if hit:
                    return hit
            if same_acc:
                return sorted(same_acc, key=lambda a: a.get("id", 0))[-1]
        return None

    # ------------------------------------------------------------------
    # 档案岗交回自动受理请求 → 系统自动分派
    # ------------------------------------------------------------------
    def _decide_route(self, mat: dict[str, Any], data: dict[str, Any]) -> str:
        """系统路由规则：材料来源可由档案台账补验 → 档案补验；否则送补检岗现场核对。

        路由只取决于材料自身的核验特征/档案来源登记，不读取经办人在销项申请中
        选择的办理类型。调用方（档案岗办理动作）可通过 route_hint 表达材料的
        核验要求，属于材料属性而非经办人指定去向。
        """
        hint = str(pick(data, "route_hint", "route", "channel", "destination",
                        default=mat.get("route_hint")) or "").strip().lower()
        if hint in {"档案补验", "archive", "archive_verify", "档案岗", "1"}:
            return "archive"
        if hint in {"补检核对", "补检", "recheck", "reinspection", "site", "补检岗", "2"}:
            return "recheck"
        if as_bool(mat.get("archive_verifiable")):
            return "archive"
        kind = str(mat.get("doc_kind") or "")
        doc_no = mat.get("source_doc_no")
        if kind in {"维修证明", "维修凭证", "证明", "证明文件"} and doc_no:
            for src in self._all("archive_source"):
                certs = src.get("registered_certs") or []
                if doc_no in certs or (src.get("cert_prefix") and str(doc_no).startswith(str(src["cert_prefix"]))):
                    if src.get("registered", True):
                        return "archive"
            if as_bool(mat.get("source_registered")):
                return "archive"
        if as_bool(mat.get("needs_site_confirmation")):
            return "recheck"
        # 维修证明类材料默认先走档案来源补验；其余材料默认补检现场核对
        return "archive" if kind in {"维修证明", "维修凭证", "证明"} else "recheck"

    def submit_evidence(self, acceptance_ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = self.rows()
            acc = self.find("acceptance", acceptance_ref, ("acceptance_no", "request_key"))
            if acc is None:
                raise HTTPException(404, f"自动受理请求/复检编号不存在：{acceptance_ref}")
            mat = None
            mat_ref = pick(data, "material_id", "materialId", "文件id", "材料id")
            if mat_ref:
                mat = self._get_id(mat_ref)
                if mat is None:
                    raise HTTPException(404, f"材料不存在：{mat_ref}")
            if mat is None and acc.get("evidence_material_id"):
                mat = self._get_id(acc["evidence_material_id"])
            if mat is None:
                app = next((a for a in self._all("application")
                            if a.get("acceptance_no") == acc["acceptance_no"]), None)
                if app and app.get("evidence_material_id"):
                    mat = self._get_id(app["evidence_material_id"])
            if mat is None:
                raise HTTPException(409, "该受理请求下没有可交验的新材料")
            # 必须是同一个自动受理请求关联的材料
            if mat.get("acceptance_no") and mat["acceptance_no"] != acc["acceptance_no"]:
                raise HTTPException(409,
                                    f"材料 {mat.get('material_no')} 属于受理 {mat['acceptance_no']}，"
                                    f"不能交到当前受理 {acc['acceptance_no']}")
            mat["acceptance_no"] = acc["acceptance_no"]
            acc["evidence_material_id"] = mat["id"]

            app = self._find_active_application(acc["acceptance_no"],
                                               defect_code=mat.get("defect_code"),
                                               material_id=mat["id"])
            # 材料可能在缺陷条目建立前保存：用申请上的缺陷编号回填，保证链路归位
            if app is not None and not mat.get("defect_code"):
                mat["defect_code"] = app.get("defect_code")
            route_code = self._decide_route(mat, data)
            actor_post = pick(data, "actor_post", "post", "岗位", "办理岗位", default="档案岗")
            actor = pick(data, "actor", "operator", "handler", "办理人", default="档案岗经办人")
            now = now_text()
            pkg_id = acc.get("package_id")

            if route_code == "archive":
                result = self._complete_archive_verification(
                    rows, mat=mat, acc=acc, app=app, actor=actor, actor_post=actor_post,
                    now=now, data=data)
                route = "档案补验"
                message = "系统判定该复检编号立即完成档案补验：来源核对通过，A 销项确认马上可办"
                return {"ok": True, "route": route, "route_code": route_code,
                        "message": message,
                        "acceptance": self.acceptance_view(acc),
                        "material": self.material_view(mat),
                        "archive_verification": result,
                        "application": app and self.application_view(app),
                        "closure_confirmable": True,
                        "entry": self.acceptance_view(acc), "data": {
                            "route": route, "archive_verification": result}}

            # 转补检：经办人授权是前置条件
            if app is not None and not as_bool(app.get("consent_handover"), default=True):
                raise HTTPException(409, "经办人未授权将正在核验的新材料交给补检岗，不能转补检核对")
            task_no = self._seq_code(rows, "recheck_task", "task_no", "BJRW", 3)
            task = {
                "id": self._next_id(rows), "kind": "recheck_task",
                "task_no": task_no,
                "package_id": pkg_id, "acceptance_id": acc["id"],
                "acceptance_no": acc["acceptance_no"],
                "defect_code": mat.get("defect_code"),
                "material_id": mat["id"],
                "title": f"补检岗现场核对：{mat.get('name')}",
                "status": "待核对", "stage_code": "pending_recheck",
                "assigned_post": "补检岗", "assigned_post_code": "recheck_post",
                "assignee": pick(data, "assignee", "补检人", default="补检岗值班员"),
                "created_at": now,
                "events": [{"at": now, "type": "routed_to_recheck",
                            "actor_post": "系统", "actor": "系统",
                            "detail": f"系统自动分派：受理 {acc['acceptance_no']} 的材料 {mat.get('material_no')} 送补检岗与现场核对"}],
            }
            rows.append(task)
            mat["status"] = "补检核对中"
            mat["verification_status"] = "送补检岗核对"
            mat["verification_path"] = "补检"
            acc["route"] = "补检核对"
            acc["route_code"] = "recheck"
            acc["assigned_post"] = "补检岗"
            acc["assigned_post_code"] = "recheck_post"
            acc["stage"] = "送补检岗核对"
            if app is not None:
                app["path"] = "补检"
                app["recheck_task_id"] = task["id"]
                app["status"] = "待补检回单"
                app["stage_code"] = "awaiting_receipt"
            defect = self._defect_for(rows, pkg_id, mat.get("defect_code"))
            if defect is not None:
                defect["status"] = DEFECT_STAGES["recheck_pending"]
                defect["stage_code"] = "recheck_pending"
            self._event(rows, at=now, etype="routed_to_recheck", actor_post="系统", actor="系统",
                        detail=f"系统确定 {acc['acceptance_no']} 转补检岗核对（任务 {task_no}），经办人不指定去向",
                        package_id=pkg_id, acceptance_no=acc["acceptance_no"])
            self._append_record_event(acc, task["events"][0])
            return {"ok": True, "route": "补检核对", "route_code": "recheck",
                    "message": f"系统判定送补检岗核对：已生成补检任务 {task_no}；收到真实补检回单前，A 原销项确认不能继续",
                    "acceptance": self.acceptance_view(acc),
                    "material": self.material_view(mat),
                    "recheck_task": dict(task),
                    "application": app and self.application_view(app),
                    "closure_confirmable": False,
                    "entry": dict(task), "data": {"route": "补检核对", "recheck_task": dict(task)}}

    def _defect_for(self, rows: list[dict[str, Any]], package_id: Any, code: Any) -> dict[str, Any] | None:
        return next((d for d in rows if d.get("kind") == "defect"
                      and d.get("package_id") == package_id and d.get("code") == code), None)

    def _complete_archive_verification(self, rows: list[dict[str, Any]], *, mat: dict[str, Any],
                                      acc: dict[str, Any], app: dict[str, Any] | None,
                                      actor: str, actor_post: str, now: str,
                                      data: dict[str, Any]) -> dict[str, Any]:
        """档案岗补验来源并立即完成档案补验（系统在同一次自动受理请求内办结）。"""
        source_checks = []
        registered = False
        doc_no = mat.get("source_doc_no")
        for src in [r for r in rows if r.get("kind") == "archive_source"]:
            certs = src.get("registered_certs") or []
            matched = bool(doc_no and (doc_no in certs or
                                       (src.get("cert_prefix") and str(doc_no).startswith(str(src["cert_prefix"])))))
            if matched or as_bool(mat.get("source_registered")):
                registered = True
                source_checks.append({"archive_source_id": src.get("id"), "org": src.get("org"),
                                      "matched_doc_no": doc_no, "result": "来源台账一致"})
        forced_value = pick(data, "source_verified", "verified", "核验通过")
        forced_ok = as_bool(forced_value, default=False) if forced_value is not None else False
        passed = registered or as_bool(mat.get("archive_verifiable")) or forced_ok or \
            as_bool(pick(data, "result_pass", default=False))
        if not passed:
            # 档案无法补验来源 → 转为补检核对（复用统一分派逻辑的落点）
            task_no = self._seq_code(rows, "recheck_task", "task_no", "BJRW", 3)
            task = {"id": self._next_id(rows), "kind": "recheck_task", "task_no": task_no,
                    "package_id": acc.get("package_id"), "acceptance_id": acc["id"],
                    "acceptance_no": acc["acceptance_no"], "defect_code": mat.get("defect_code"),
                    "material_id": mat["id"], "title": f"档案补验未过，转补检现场核对：{mat.get('name')}",
                    "status": "待核对", "stage_code": "pending_recheck",
                    "assigned_post": "补检岗", "assigned_post_code": "recheck_post",
                    "assignee": "补检岗值班员", "created_at": now, "events": []}
            rows.append(task)
            mat["status"] = "补检核对中"
            mat["verification_status"] = "档案来源无法补验，转补检岗核对"
            mat["verification_path"] = "补检"
            acc["route"] = "补检核对"
            acc["route_code"] = "recheck"
            acc["assigned_post"] = "补检岗"
            acc["assigned_post_code"] = "recheck_post"
            acc["stage"] = "送补检岗核对"
            if app is not None:
                app["path"] = "补检"
                app["recheck_task_id"] = task["id"]
                app["status"] = "待补检回单"
            defect = self._defect_for(rows, acc.get("package_id"), mat.get("defect_code"))
            if defect is not None:
                defect["status"] = DEFECT_STAGES["recheck_pending"]
                defect["stage_code"] = "recheck_pending"
            return {"routed": "recheck", "task": task}

        verification = {
            "id": self._next_id(rows), "kind": "verification",
            "verification_no": self._seq_code(rows, "verification", "verification_no", "DA", 3),
            "type": "archive_source_check", "post": "档案岗",
            "package_id": acc.get("package_id"),
            "acceptance_no": acc["acceptance_no"],
            "material_id": mat["id"], "defect_code": mat.get("defect_code"),
            "source_doc_no": doc_no, "source_checks": source_checks,
            "result": "通过", "passed": True,
            "actor_post": actor_post or "档案岗", "actor": actor,
            "at": now, "note": pick(data, "note", "备注", default="档案岗补验材料提交来源，台账一致。"),
        }
        rows.append(verification)
        mat["status"] = "档案已核实"
        mat["verification_status"] = "档案岗补验来源通过"
        mat["verification_path"] = "档案补验"
        mat["verified_at"] = now
        mat["verification_id"] = verification["id"]
        acc["route"] = "档案补验"
        acc["route_code"] = "archive"
        acc["assigned_post"] = "档案岗"
        acc["assigned_post_code"] = "archive_post"
        acc["stage"] = "档案补验完成"
        if app is not None:
            app["path"] = "档案补验"
            app["archive_verified"] = True
            app["archive_verification_id"] = verification["id"]
            app["status"] = "证据已核验-可销项"
            app["stage_code"] = "closure_available"
        defect = self._defect_for(rows, acc.get("package_id"), mat.get("defect_code"))
        if defect is not None:
            defect["status"] = DEFECT_STAGES["archive_verified"]
            defect["stage_code"] = "closure_available"
        self._event(rows, at=now, etype="archive_verified", actor_post="档案岗", actor=actor,
                    detail=f"档案岗对 {mat.get('material_no')} 补验来源通过（{verification['verification_no']}），"
                           f"复检 {acc['acceptance_no']} 立即完成档案补验，{mat.get('defect_code')} 可销项",
                    package_id=acc.get("package_id"), acceptance_no=acc["acceptance_no"])
        self._append_record_event(acc, {"at": now, "type": "archive_verified",
                                         "actor_post": "档案岗", "actor": actor,
                                         "detail": verification["note"]})
        if app is not None:
            self._append_record_event(app, {"at": now, "type": "archive_verified",
                                            "actor_post": "档案岗", "actor": actor,
                                            "detail": "复用补证经档案岗来源补验通过，销项确认可立即办理"})
        return dict(verification)

    def archive_verify_material(self, material_ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        """档案岗直接对某份材料补验来源（等价于交回自动受理请求后的档案分支办结）。"""
        with store.edit(MODULE):
            rows = self.rows()
            mat = self._get_id(material_ref) or self.find("material", material_ref, ("material_no",))
            if mat is None or mat.get("kind") != "material":
                raise HTTPException(404, f"材料不存在：{material_ref}")
            acc = self.find("acceptance", mat.get("acceptance_no"), ("acceptance_no",)) \
                if mat.get("acceptance_no") else None
            app = next((a for a in self._all("application")
                        if a.get("evidence_material_id") == mat["id"]
                        or (acc and a.get("acceptance_no") == acc["acceptance_no"]
                            and a.get("defect_code") == mat.get("defect_code"))), None)
            now = now_text()
            result = self._complete_archive_verification(
                rows, mat=mat, acc=acc or {"id": None, "acceptance_no": mat.get("acceptance_no"),
                                           "package_id": mat.get("package_id"), "events": []},
                app=app, actor=pick(data, "actor", "operator", "办理人", default="档案岗经办人"),
                actor_post="档案岗", now=now, data=data)
            if result.get("routed") == "recheck":
                return {"ok": True, "route": "补检核对", "message": "档案来源补验未通过，已转补检岗核对",
                        "material": self.material_view(mat), "recheck_task": result["task"],
                        "closure_confirmable": False}
            return {"ok": True, "route": "档案补验",
                    "message": "档案岗补验来源通过，A 的销项确认马上可办",
                    "material": self.material_view(mat), "archive_verification": result,
                    "application": app and self.application_view(app),
                    "closure_confirmable": True}

    # ------------------------------------------------------------------
    # 补检岗真实补检回单
    # ------------------------------------------------------------------
    def create_recheck_receipt(self, data: dict[str, Any]) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = self.rows()
            task = None
            task_ref = pick(data, "task_id", "recheck_task_id", "task_no", "补检任务号")
            if task_ref:
                task = self.find("recheck_task", task_ref, ("task_no",))
            if task is None:
                acc_ref = pick(data, "acceptance_no", "reinspection_no", "复检编号")
                if acc_ref:
                    acc = self.find("acceptance", acc_ref, ("acceptance_no",))
                    if acc:
                        candidates = [t for t in self._all("recheck_task")
                                       if t.get("acceptance_no") == acc["acceptance_no"]
                                       and t.get("status") != "已回单"]
                        task = sorted(candidates, key=lambda t: t.get("id", 0))[-1] if candidates else None
            if task is None:
                mat_ref = pick(data, "material_id", "材料id")
                if mat_ref:
                    mat = self._get_id(mat_ref)
                    if mat:
                        task = next((t for t in self._all("recheck_task")
                                     if t.get("material_id") == mat["id"]), None)
            if task is None:
                raise HTTPException(404, "找不到对应的补检任务（需先由系统分派补检核对）")
            if task.get("status") == "已回单" and task.get("receipt_id"):
                receipt = self._get_id(task["receipt_id"])
                return {"ok": True, "replayed": True,
                        "message": f"补检回单已登记：{receipt.get('receipt_no') if receipt else ''}",
                        "receipt": dict(receipt) if receipt else None,
                        "recheck_task": dict(task), "closure_confirmable": True}

            now = now_text()
            receipt_no = pick(data, "receipt_no", "real_receipt_no", "回单编号", "回单号",
                              "补检回单号") or self._seq_code(rows, "recheck_receipt",
                                                              "receipt_no", "BJH", 3)
            site_confirmed = as_bool(pick(data, "site_confirmed", "confirmed_with_site",
                                          "现场确认", "已与现场确认", "site_confirmation",
                                          "现场核对合格"), default=True)
            receipt = {
                "id": self._next_id(rows), "kind": "recheck_receipt",
                "receipt_no": receipt_no,
                "task_id": task["id"], "task_no": task.get("task_no"),
                "package_id": task.get("package_id"),
                "acceptance_no": task.get("acceptance_no"),
                "defect_code": task.get("defect_code"),
                "material_id": task.get("material_id"),
                "receiver_post": "补检岗",
                "receiver": pick(data, "receiver", "actor", "operator", "补检人", default="补检岗"),
                "site_confirmer": pick(data, "site_confirmer", "现场确认人", default="现场负责人"),
                "site_confirmed": site_confirmed,
                "received_at": pick(data, "received_at", "receipt_time", "回单时间", default=now),
                "result": pick(data, "result", "conclusion", "核对结果", default="现场核对合格"),
                "summary": pick(data, "summary", "detail", "备注", default="补检岗与现场确认一致，材料真实有效。"),
                "real": as_bool(pick(data, "real", "is_real", "真实回单"), default=True),
                "created_at": now,
            }
            rows.append(receipt)
            task["status"] = "已回单"
            task["stage_code"] = "receipt_received"
            task["receipt_id"] = receipt["id"]
            task["receipt_no"] = receipt_no
            task["received_at"] = receipt["received_at"]
            task["events"].append({"at": now, "type": "receipt_received",
                                   "actor_post": "补检岗", "actor": receipt["receiver"],
                                   "detail": f"收到真实补检回单 {receipt_no}（现场确认={site_confirmed}）"})
            mat = self._get_id(task["material_id"]) if task.get("material_id") else None
            if mat:
                mat["status"] = "补检已确认"
                mat["verification_status"] = "补检岗与现场确认通过"
                mat["verification_path"] = "补检"
                mat["verified_at"] = now
            acc = self.find("acceptance", task.get("acceptance_no"), ("acceptance_no",))
            if acc:
                acc["stage"] = "补检回单已收"
                acc.setdefault("events", []).append(task["events"][-1])
            app = self._find_active_application(
                task.get("acceptance_no"), defect_code=task.get("defect_code"),
                material_id=task.get("material_id"))
            if app is not None:
                app["path"] = "补检"
                app["recheck_received"] = True
                app["receipt_id"] = receipt["id"]
                app["receipt_no"] = receipt_no
                app["status"] = "证据已核验-可销项"
                app["stage_code"] = "closure_available"
                app.setdefault("events", []).append(task["events"][-1])
            defect = self._defect_for(rows, task.get("package_id"), task.get("defect_code"))
            if defect is not None:
                defect["status"] = DEFECT_STAGES["closure_available"]
                defect["stage_code"] = "closure_available"
            self._event(rows, at=now, etype="recheck_receipt", actor_post="补检岗",
                        actor=receipt["receiver"],
                        detail=f"补检回单 {receipt_no} 已入卷：{task.get('defect_code')} 证据经补检岗与现场确认，原销项确认可继续",
                        package_id=task.get("package_id"), acceptance_no=task.get("acceptance_no"))
            return {"ok": True, "replayed": False, "route": "补检",
                    "message": f"已收到真实补检回单 {receipt_no}，A 的原销项确认现在可以继续",
                    "receipt": dict(receipt), "entry": dict(receipt), "data": dict(receipt),
                    "recheck_task": dict(task),
                    "application": app and self.application_view(app),
                    "closure_confirmable": True}

    def list_recheck_tasks(self) -> list[dict[str, Any]]:
        return [dict(t) for t in sorted(self._all("recheck_task"), key=lambda t: t.get("id", 0))]

    def list_recheck_receipts(self) -> list[dict[str, Any]]:
        return [dict(r) for r in sorted(self._all("recheck_receipt"), key=lambda r: r.get("id", 0))]

    # ------------------------------------------------------------------
    # 维保确认销项（使用复检凭据继续办理已选定的 A）
    # ------------------------------------------------------------------
    def confirm_closure(self, data: dict[str, Any]) -> dict[str, Any]:
        acc_ref = pick(data, "acceptance_no", "reinspection_no", "credential_no",
                       "复检编号", "复检凭据号", "credential")
        defect_code = str(pick(data, "defect_code", "code", "缺陷编号", "defect", default="A"))
        app_ref = pick(data, "application_id", "application_no", "销项申请编号")
        with store.edit(MODULE):
            rows = self.rows()
            acc = self.find("acceptance", acc_ref, ("acceptance_no", "request_key")) if acc_ref else None
            if acc is None:
                raise HTTPException(404, f"复检凭据不存在：{acc_ref}（维保确认需使用复检编号）")
            app = None
            if app_ref:
                app = self.find("application", app_ref, ("application_no",))
            if app is None:
                app = next((a for a in self._all("application")
                            if a.get("acceptance_no") == acc["acceptance_no"]
                            and a.get("defect_code") == defect_code
                            and a.get("status") not in ("已撤回",)), None)
            if app is None:
                raise HTTPException(404,
                                    f"未找到缺陷 {defect_code} 的销项申请；请先凭复检凭据提交同一张 A 销项申请")
            pkg_id = app.get("package_id") or acc.get("package_id")
            defect = self._defect_for(rows, pkg_id, defect_code)

            # 幂等：已销项则回返原销项记录
            if app.get("status") == "已销项" and app.get("closure_id"):
                closure = self._get_id(app["closure_id"])
                return {"ok": True, "replayed": True,
                        "message": f"缺陷 {defect_code} 已完成销项（{closure.get('closure_no') if closure else ''}）",
                        "closure": dict(closure) if closure else None,
                        "application": self.application_view(app),
                        "defect": defect and self.defect_view(defect),
                        "closure_confirmed": True}

            archive_ok = as_bool(app.get("archive_verified"))
            receipt_ok = as_bool(app.get("recheck_received"))
            if not (archive_ok or receipt_ok):
                if app.get("path") == "补检":
                    raise HTTPException(409, "尚未收到真实补检回单，原 A 销项确认不能继续")
                raise HTTPException(409, "A 的补证尚未完成核验（档案岗补验来源或补检岗现场确认均未完成），不能销项")

            now = now_text()
            closure_no = self._seq_code(rows, "closure", "closure_no", "XX", 3)
            path = "档案补验" if archive_ok else "补检核对"
            ref_no = None
            if archive_ok and app.get("archive_verification_id"):
                ver = self._get_id(app["archive_verification_id"])
                ref_no = ver and ver.get("verification_no")
            if receipt_ok and app.get("receipt_id"):
                receipt = self._get_id(app["receipt_id"])
                ref_no = receipt and receipt.get("receipt_no")
            closure = {
                "id": self._next_id(rows), "kind": "closure",
                "closure_no": closure_no,
                "application_id": app["id"], "application_no": app.get("application_no"),
                "acceptance_id": acc["id"], "acceptance_no": acc["acceptance_no"],
                "package_id": pkg_id, "defect_code": defect_code,
                "evidence_material_id": app.get("evidence_material_id"),
                "path": path, "verification_ref": ref_no,
                "confirmer_post": "维修班",
                "confirmer": pick(data, "confirmer", "confirmed_by", "worker", "operator",
                                  "维保确认人", "维修班", default="维修班"),
                "confirmed_at": now,
                "note": pick(data, "note", "remark", "备注",
                             default="维修班凭复检凭据继续办理已选定的 A，证据核验通过后确认销项。"),
                "status": "已确认销项",
            }
            rows.append(closure)
            app["status"] = "已销项"
            app["stage_code"] = "closed"
            app["closure_id"] = closure["id"]
            app["closed_at"] = now
            app.setdefault("events", []).append({"at": now, "type": "closure_confirmed",
                                                 "actor_post": "维修班", "actor": closure["confirmer"],
                                                 "detail": f"维保凭复检凭据 {acc['acceptance_no']} 确认 {defect_code} 销项（{closure_no}，路径：{path}）"})
            if defect is not None:
                defect["status"] = DEFECT_STAGES["closed"]
                defect["stage_code"] = "closed"
                defect["closed_at"] = now
            acc["stage"] = f"{defect_code} 已销项"
            acc.setdefault("events", []).append(app["events"][-1])
            self._event(rows, at=now, etype="closure_confirmed", actor_post="维修班",
                        actor=closure["confirmer"],
                        detail=f"维保确认销项 {closure_no}：{defect_code} 经{path}路径办结；同包 B 仍等待维保",
                        package_id=pkg_id, acceptance_no=acc["acceptance_no"])

            pkg = next((p for p in self._all("package") if p["id"] == pkg_id), None)
            other = []
            if pkg is not None:
                for d in self._all("defect"):
                    if d.get("package_id") == pkg_id and d.get("code") != defect_code:
                        dv = self.defect_view(d)
                        other.append({"code": d.get("code"), "status": d.get("status"),
                                      "stage_code": d.get("stage_code"),
                                      "missing_items": dv["missing_items"]})
            return {"ok": True, "replayed": False, "closure_confirmed": True,
                    "message": f"A 销项确认已完成（{closure_no}，办理路径：{path}）；B 仍为等待维保，原缺件材料可查",
                    "closure": dict(closure), "entry": dict(closure), "data": dict(closure),
                    "application": self.application_view(app),
                    "defect": defect and self.defect_view(defect),
                    "other_defects": other}

    def list_closures(self) -> list[dict[str, Any]]:
        return [dict(c) for c in sorted(self._all("closure"), key=lambda c: c.get("id", 0))]

    def get_material_file(self, material_ref: Any) -> tuple[str | bytes, str, str]:
        mat = self._get_id(material_ref) or self.find("material", material_ref, ("material_no", "file_name", "name"))
        if mat is None or mat.get("kind") != "material":
            raise HTTPException(404, f"材料文件不存在：{material_ref}")
        content = mat.get("content") if mat.get("content") is not None else ""
        if mat.get("content_encoding") == "base64":
            import base64
            try:
                return base64.b64decode(content), mat.get("content_type", "application/octet-stream"), \
                    mat.get("file_name") or mat.get("name")
            except Exception:
                return str(content).encode("utf-8"), "text/plain; charset=utf-8", mat.get("file_name") or mat.get("name")
        return str(content), mat.get("content_type") or "text/plain; charset=utf-8", \
            mat.get("file_name") or mat.get("name") or f"material-{mat['id']}"


rectification_service = RectificationService()
