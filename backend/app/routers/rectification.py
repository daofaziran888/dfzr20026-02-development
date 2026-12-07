"""整改材料包视图与复检/销项工作流 HTTP 路由。

规范路径集中在 ``/api/rectification``；同时在年检资源与资料受理命名空间下
挂载同义入口，保证「从受理接口查看一次复检所需材料」有直达入口。

请求体同时接受中英文键名（领域服务内部做别名归一），查询参数与 JSON 体
均可传参，便于不同客户端/测试契约调用。
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response

from app.services.rectification import rectification_service as svc

router = APIRouter(tags=["整改材料包 / 复检销项"])


async def payload_of(request: Request) -> dict[str, Any]:
    """合并查询参数与 JSON/表单请求体（请求体优先）。

    兼容通用资源接口的信封写法 ``{"values": {...}}`` / ``{"payload": {...}}``，
    以及直接平铺的领域字段。
    """
    merged: dict[str, Any] = {}
    for key, value in request.query_params.multi_items():
        merged.setdefault(key, value)
    body: dict[str, Any] = {}
    if request.method in {"POST", "PUT", "PATCH"}:
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            try:
                parsed = await request.json()
            except Exception:
                parsed = None
            if isinstance(parsed, dict):
                body = parsed
        elif "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
            try:
                form = await request.form()
                body = {k: v for k, v in form.items() if isinstance(v, str)}
            except Exception:
                body = {}
    # 信封内层先铺底，外层平铺字段覆盖之
    for envelope in ("values", "payload", "data", "fields"):
        inner = body.get(envelope)
        if isinstance(inner, dict):
            for key, value in inner.items():
                merged.setdefault(key, value)
    for key, value in body.items():
        if key in ("values", "payload", "data", "fields") and isinstance(value, dict):
            continue
        merged[key] = value
    return merged


# ----------------------------------------------------------------------
# 整改材料包视图
# ----------------------------------------------------------------------
@router.get("/api/rectification", summary="整改材料包列表")
@router.get("/api/rectification/packages", summary="整改材料包列表")
@router.get("/api/rectification/material-package", summary="整改材料包列表（别名）")
async def list_packages(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    return svc.list_packages(
        annual_id=data.get("annual_id") or data.get("annualId") or data.get("年检记录"),
        elevator=data.get("elevator_code") or data.get("elevator") or data.get("电梯编号"),
        status=data.get("status") or data.get("状态"),
        keyword=data.get("keyword") or data.get("q"),
    )


@router.post("/api/rectification/packages", summary="新建整改材料包")
@router.post("/api/rectification/material-package", summary="新建整改材料包（别名）")
async def create_package(request: Request) -> dict[str, Any]:
    return svc.create_package(await payload_of(request))


@router.get("/api/rectification/packages/{package_ref}", summary="整改材料包视图（按缺陷排列资料/来源/缺项）")
@router.get("/api/rectification/package/{package_ref}", summary="整改材料包视图（别名）")
@router.get("/api/rectification/material-package/{package_ref}", summary="整改材料包视图（别名2）")
@router.get("/api/rectification/rectification-packages/{package_ref}", summary="整改材料包视图（别名3）")
async def package_view(package_ref: str) -> dict[str, Any]:
    return svc.get_package(package_ref)


@router.get("/api/rectification/annual/{annual_ref}", summary="按年检记录查看整改材料包")
@router.get("/api/rectification/annual/{annual_ref}/package", summary="按年检记录查看整改材料包")
@router.get("/api/rectification/annual/{annual_ref}/material-package", summary="按年检记录查看整改材料包（别名）")
@router.get("/api/rectification/annual/{annual_ref}/reinspection-materials",
            summary="一次复检所需材料清单（受理入口）")
async def package_by_annual(annual_ref: str) -> dict[str, Any]:
    return svc.get_package(annual_ref)


@router.get("/api/annual/{annual_ref}/rectification-package",
            summary="年检记录-整改材料包入口")
@router.get("/api/annual/{annual_ref}/material-package",
            summary="年检记录-整改材料包入口（别名）")
@router.get("/api/annual/{annual_ref}/rectification-materials",
            summary="年检记录-一次复检所需材料入口")
async def annual_rectification_package(annual_ref: str) -> dict[str, Any]:
    return svc.get_package(annual_ref)


@router.get("/api/intake/annual/{annual_ref}/rectification-package",
            summary="受理接口-查看年检整改材料包")
@router.get("/api/intake/annual/{annual_ref}/material-package",
            summary="受理接口-查看年检整改材料包（别名）")
@router.get("/api/intake/annual/{annual_ref}/reinspection-materials",
            summary="受理接口-查看一次复检所需材料")
async def intake_annual_materials(annual_ref: str) -> dict[str, Any]:
    return svc.get_package(annual_ref)


@router.get("/api/intake/reinspection-materials", summary="受理接口-一次复检所需材料（按 annual_id）")
async def intake_reinspection_materials(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    ref = data.get("annual_id") or data.get("annualId") or data.get("package_id") or data.get("电梯编号")
    if not ref:
        return svc.list_packages()
    return svc.get_package(ref)


# ----------------------------------------------------------------------
# 复检受理（幂等编号 + 凭据快照）
# ----------------------------------------------------------------------
@router.post("/api/rectification/acceptances", summary="提交一次复检受理请求（重复提交只产生一个复检编号）")
@router.post("/api/rectification/reinspections", summary="提交复检受理（别名）")
@router.post("/api/rectification/reinspection-acceptances", summary="提交复检受理（别名2）")
@router.post("/api/intake/reinspections", summary="资料受理-提交复检请求")
async def create_acceptance(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    return svc.create_acceptance(data)


@router.post("/api/annual/{annual_ref}/reinspections",
             summary="年检记录-提交一次复检受理（受理入口别名）")
@router.post("/api/intake/annual/{annual_ref}/reinspections",
             summary="受理接口-提交一次复检请求（别名）")
async def create_acceptance_for_annual(annual_ref: str, request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    data.setdefault("annual_id", annual_ref)
    return svc.create_acceptance(data)


@router.get("/api/rectification/acceptances", summary="复检受理列表")
@router.get("/api/rectification/reinspections", summary="复检受理列表（别名）")
async def list_acceptances(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    rows = svc._all("acceptance")  # noqa: SLF001 - 路由层只读装配
    if data.get("package_id"):
        rows = [a for a in rows if str(a.get("package_id")) == str(data["package_id"])]
    if data.get("elevator_code") or data.get("电梯编号"):
        code = data.get("elevator_code") or data.get("电梯编号")
        rows = [a for a in rows if a.get("elevator_code") == code]
    return {"ok": True, "total": len(rows),
            "items": [svc.acceptance_view(a) for a in sorted(rows, key=lambda a: a.get("id", 0))]}


@router.get("/api/rectification/acceptances/{acceptance_ref}", summary="复检凭据详情（含受理材料快照）")
@router.get("/api/rectification/reinspections/{acceptance_ref}", summary="复检凭据详情（别名）")
async def acceptance_detail(acceptance_ref: str) -> dict[str, Any]:
    acc = svc.find("acceptance", acceptance_ref, ("acceptance_no", "request_key"))
    if acc is None:
        from fastapi import HTTPException
        raise HTTPException(404, detail=f"复检受理不存在：{acceptance_ref}")
    return {"ok": True, "acceptance": svc.acceptance_view(acc), "entry": svc.acceptance_view(acc)}


@router.post("/api/rectification/acceptances/{acceptance_ref}/materials",
             summary="从原复检受理保存材料")
async def save_acceptance_material(acceptance_ref: str, request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    data["acceptance_no"] = acceptance_ref
    data.setdefault("submission_stage", "受理材料")
    return svc.add_material(data)


@router.post("/api/rectification/acceptances/{acceptance_ref}/submit-evidence",
             summary="档案岗把材料交给同一个自动受理请求，系统自动决定档案补验或送补检岗")
@router.post("/api/rectification/acceptances/{acceptance_ref}/route",
             summary="自动受理请求-系统分派（别名）")
@router.post("/api/rectification/acceptances/{acceptance_ref}/handover",
             summary="材料交回自动受理请求（别名）")
async def submit_evidence(acceptance_ref: str, request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    return svc.submit_evidence(acceptance_ref, data)


# ----------------------------------------------------------------------
# 材料文件（可读）与补交记录
# ----------------------------------------------------------------------
@router.post("/api/rectification/materials", summary="登记整改材料文件（可含补交）")
async def create_material(request: Request) -> dict[str, Any]:
    return svc.add_material(await payload_of(request))


@router.get("/api/rectification/materials", summary="材料清单")
async def list_materials(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    rows = svc._all("material")  # noqa: SLF001
    if data.get("defect_code") or data.get("缺陷编号"):
        code = data.get("defect_code") or data.get("缺陷编号")
        rows = [m for m in rows if m.get("defect_code") == code]
    if data.get("acceptance_no") or data.get("复检编号"):
        no = data.get("acceptance_no") or data.get("复检编号")
        rows = [m for m in rows if m.get("acceptance_no") == no]
    return {"ok": True, "total": len(rows),
            "items": [svc.material_view(m) for m in sorted(rows, key=lambda m: m.get("id", 0))]}


@router.get("/api/rectification/materials/{material_ref}", summary="材料元数据")
async def material_detail(material_ref: str) -> dict[str, Any]:
    mat = svc._get_id(material_ref) or svc.find("material", material_ref, ("material_no", "file_name", "name"))  # noqa: SLF001
    if mat is None or mat.get("kind") != "material":
        from fastapi import HTTPException
        raise HTTPException(404, detail=f"材料不存在：{material_ref}")
    view = svc.material_view(mat)
    return {"ok": True, "material": view, "entry": view}


@router.get("/api/rectification/materials/{material_ref}/file", summary="读取材料文件正文（始终可读）")
@router.get("/api/rectification/materials/{material_ref}/content", summary="读取材料文件正文（别名）")
async def material_file(material_ref: str, request: Request) -> Response:
    content, content_type, filename = svc.get_material_file(material_ref)
    data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    headers: dict[str, str] = {}
    if request.query_params.get("download") or request.query_params.get("attachment"):
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(filename)}"
    media_type = content_type.split(";")[0].strip() or "text/plain"
    return Response(content=data, media_type=media_type, headers=headers)


@router.post("/api/rectification/materials/{material_ref}/archive-verify",
             summary="档案岗补验材料来源（档案路径办结）")
@router.post("/api/rectification/materials/{material_ref}/archive-verification",
             summary="档案岗补验来源（别名）")
async def archive_verify(material_ref: str, request: Request) -> dict[str, Any]:
    return svc.archive_verify_material(material_ref, await payload_of(request))


@router.post("/api/rectification/supplements", summary="登记补交记录（照片/完成日期/补证各有独立记录）")
async def create_supplement(request: Request) -> dict[str, Any]:
    return svc.create_supplement(await payload_of(request))


@router.get("/api/rectification/supplements", summary="补交记录列表")
async def list_supplements(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    rows = svc._all("supplement")  # noqa: SLF001
    if data.get("defect_code") or data.get("缺陷编号"):
        code = data.get("defect_code") or data.get("缺陷编号")
        rows = [s for s in rows if s.get("defect_code") == code]
    return {"ok": True, "total": len(rows),
            "items": [svc.supplement_view(s) for s in sorted(rows, key=lambda s: s.get("id", 0))]}


# ----------------------------------------------------------------------
# 缺陷条目（同位置新缺陷独立建条）
# ----------------------------------------------------------------------
@router.post("/api/rectification/defects", summary="登记缺陷条目（复查新缺陷须有自己的条目）")
async def create_defect(request: Request) -> dict[str, Any]:
    return svc.add_defect(await payload_of(request))


@router.get("/api/rectification/defects", summary="缺陷条目列表")
async def list_defects(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    rows = svc._all("defect")  # noqa: SLF001
    if data.get("package_id"):
        rows = [d for d in rows if str(d.get("package_id")) == str(data["package_id"])]
    return {"ok": True, "total": len(rows),
            "items": [svc.defect_view(d) for d in sorted(rows, key=lambda d: d.get("id", 0))]}


@router.get("/api/rectification/defects/{defect_ref}", summary="缺陷条目详情（含来源检查与维保工作）")
async def defect_detail(defect_ref: str) -> dict[str, Any]:
    defect = svc.find("defect", defect_ref, ("code",))
    if defect is None:
        from fastapi import HTTPException
        raise HTTPException(404, detail=f"缺陷不存在：{defect_ref}")
    view = svc.defect_view(defect)
    return {"ok": True, "defect": view, "entry": view}


# ----------------------------------------------------------------------
# A 销项申请（经办人同意复用/授权，不选办理类型）
# ----------------------------------------------------------------------
@router.post("/api/rectification/closure-applications",
             summary="提交 A 销项申请（含当场复用补证与交补检岗授权）")
@router.post("/api/rectification/closure-application", summary="提交销项申请（别名）")
@router.post("/api/rectification/closings/applications", summary="提交销项申请（别名2）")
async def create_closure_application(request: Request) -> dict[str, Any]:
    return svc.create_closure_application(await payload_of(request))


@router.get("/api/rectification/closure-applications", summary="销项申请列表")
async def list_closure_applications(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    return {"ok": True,
            "items": svc.list_applications(
                acceptance_no=data.get("acceptance_no") or data.get("复检编号"),
                defect_code=data.get("defect_code") or data.get("缺陷编号"))}


@router.get("/api/rectification/closure-applications/{application_ref}", summary="销项申请详情与核验闸门")
async def closure_application_detail(application_ref: str) -> dict[str, Any]:
    view = svc.get_application(application_ref)
    return {"ok": True, "application": view, "entry": view}


@router.post("/api/rectification/closure-applications/{application_ref}/submit",
             summary="提交/确认销项申请（幂等）")
async def submit_closure_application(application_ref: str) -> dict[str, Any]:
    return {"ok": True, "application": svc.get_application(application_ref)}


# ----------------------------------------------------------------------
# 补检任务与真实补检回单
# ----------------------------------------------------------------------
@router.get("/api/rectification/recheck-tasks", summary="补检核对任务列表")
async def list_recheck_tasks() -> dict[str, Any]:
    return {"ok": True, "items": svc.list_recheck_tasks()}


@router.post("/api/rectification/recheck-tasks/{task_ref}/receipts",
             summary="补检岗提交真实补检回单")
@router.post("/api/rectification/recheck-tasks/{task_ref}/receipt",
             summary="补检岗提交回单（别名）")
async def create_task_receipt(task_ref: str, request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    data["task_id"] = task_ref
    return svc.create_recheck_receipt(data)


@router.post("/api/rectification/recheck-receipts", summary="补检岗提交真实补检回单（按受理/任务定位）")
@router.post("/api/rectification/recheck-receipt", summary="补检回单（别名）")
async def create_recheck_receipt(request: Request) -> dict[str, Any]:
    return svc.create_recheck_receipt(await payload_of(request))


@router.get("/api/rectification/recheck-receipts", summary="补检回单列表")
async def list_recheck_receipts() -> dict[str, Any]:
    return {"ok": True, "items": svc.list_recheck_receipts()}


# ----------------------------------------------------------------------
# 维保确认销项（凭复检凭据继续已选定的 A）
# ----------------------------------------------------------------------
@router.post("/api/rectification/closure-confirm",
             summary="维修班凭复检凭据确认 A 销项（档案核实可立即办；补检路径需真实回单）")
@router.post("/api/rectification/closures/confirm",
             summary="维保销项确认（别名）", operation_id="confirm_closure_closures_confirm")
@router.post("/api/rectification/closure/confirm",
             summary="维保销项确认（别名2）", operation_id="confirm_closure_slash_confirm")
@router.post("/api/rectification/confirm-closure",
             summary="维保销项确认（别名3）", operation_id="confirm_closure_hyphen")
async def confirm_closure(request: Request) -> dict[str, Any]:
    return svc.confirm_closure(await payload_of(request))


@router.get("/api/rectification/closures", summary="销项记录列表")
async def list_closures() -> dict[str, Any]:
    return {"ok": True, "items": svc.list_closures()}


# ----------------------------------------------------------------------
# 顶层动作别名（受理编号/材料 id 放在请求体中，兼容不同调用契约）
# ----------------------------------------------------------------------
@router.post("/api/rectification/evidence-handover",
             summary="档案岗交材料给自动受理请求（受理编号在 body）")
@router.post("/api/rectification/auto-route", summary="系统自动分派（别名）")
async def evidence_handover(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    ref = data.get("acceptance_no") or data.get("reinspection_no") or data.get("复检编号") \
        or data.get("acceptance_id") or data.get("acceptance_ref")
    if not ref:
        from fastapi import HTTPException
        raise HTTPException(422, detail="缺少 acceptance_no / 复检编号")
    return svc.submit_evidence(str(ref), data)


@router.post("/api/rectification/archive-verifications",
             summary="档案岗补验来源（材料 id 在 body）")
@router.post("/api/rectification/archive-verify", summary="档案岗补验来源（顶层别名）")
async def archive_verify_top(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    ref = data.get("material_id") or data.get("material_ref") or data.get("材料id")
    if not ref:
        from fastapi import HTTPException
        raise HTTPException(422, detail="缺少 material_id")
    return svc.archive_verify_material(str(ref), data)


@router.post("/api/rectification/closure-applications/{application_ref}/confirm",
             summary="确认销项申请（等价于维保确认）")
async def confirm_application(application_ref: str, request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    data.setdefault("application_id", application_ref)
    app = svc.get_application(application_ref)
    data.setdefault("acceptance_no", app.get("acceptance_no"))
    data.setdefault("defect_code", app.get("defect_code"))
    return svc.confirm_closure(data)


@router.get("/api/rectification/{package_ref}", summary="整改材料包详情（单段编号别名）")
async def package_by_ref(package_ref: str) -> dict[str, Any]:
    # 已注册的字面量集合优先匹配；这里仅兜底 /api/rectification/1 或包编号
    return svc.get_package(package_ref)


# ----------------------------------------------------------------------
# 通用动作分派：兼容平台 /api/{module}/{id}/actions + 中文 action 契约
# ----------------------------------------------------------------------
SUPPORTED_ACTIONS = [
    "提交复检受理", "重复受理幂等", "保存材料", "补交材料", "登记补交记录",
    "提交销项申请", "档案补验来源", "档案核验", "材料交回自动受理",
    "系统自动分派", "转补检核对", "提交补检回单", "维保确认销项", "确认销项",
]


def _bind_entry_ref(entry_ref: str | None, data: dict[str, Any]) -> None:
    """把动作路径上的记录 id/编号绑定到请求体的上下文中。"""
    if not entry_ref:
        return
    acc = svc.find("acceptance", entry_ref, ("acceptance_no", "request_key"))
    if acc is not None:
        data.setdefault("acceptance_no", acc.get("acceptance_no"))
        data.setdefault("package_id", acc.get("package_id"))
        return
    app = svc.find("application", entry_ref, ("application_no",))
    if app is not None:
        data.setdefault("application_id", app.get("id"))
        data.setdefault("application_no", app.get("application_no"))
        data.setdefault("acceptance_no", app.get("acceptance_no"))
        data.setdefault("defect_code", app.get("defect_code"))
        return
    mat = svc._get_id(entry_ref)  # noqa: SLF001
    if mat is not None and mat.get("kind") == "material":
        data.setdefault("material_id", mat.get("id"))
        data.setdefault("acceptance_no", mat.get("acceptance_no"))
        data.setdefault("defect_code", mat.get("defect_code"))
        return
    defect = svc.find("defect", entry_ref, ("code",))
    if defect is not None:
        data.setdefault("defect_code", defect.get("code"))
        data.setdefault("package_id", defect.get("package_id"))
        return
    pkg = svc.find("package", entry_ref, ("package_no",))
    if pkg is not None:
        data.setdefault("package_id", pkg.get("id"))


def _dispatch_action(action: str, data: dict[str, Any]) -> dict[str, Any]:
    text = str(action or "").strip()
    compact = text.replace(" ", "")
    # 复检受理
    if "复检受理" in compact or compact in {"提交受理", "受理复检", "创建复检", "复检申请"}:
        return svc.create_acceptance(data)
    # 材料 / 补交
    if "补交" in compact or "补充材料" in compact:
        return svc.create_supplement(data)
    if "保存材料" in compact or "提交材料" in compact or "登记材料" in compact:
        return svc.add_material(data)
    # 销项申请
    if "销项申请" in compact or compact in {"申请销项", "提交销项"}:
        return svc.create_closure_application(data)
    # 档案补验
    if "档案" in compact and ("补验" in compact or "核验" in compact or "核实" in compact or "验证" in compact):
        ref = data.get("material_id") or data.get("material_ref")
        if ref:
            return svc.archive_verify_material(str(ref), data)
        acc_no = data.get("acceptance_no") or data.get("复检编号")
        if acc_no:
            data.setdefault("route_hint", "档案补验")
            return svc.submit_evidence(str(acc_no), data)
    # 交回自动受理 / 系统分派 / 转补检
    if any(k in compact for k in ("交回", "自动受理", "自动分派", "系统分派", "转补检", "送补检", "分派")):
        acc_no = data.get("acceptance_no") or data.get("reinspection_no") or data.get("复检编号")
        if not acc_no:
            raise HTTPException(422, detail="动作需要 acceptance_no / 复检编号")
        if "补检" in compact:
            data.setdefault("route_hint", "补检核对")
        return svc.submit_evidence(str(acc_no), data)
    # 补检回单
    if "回单" in compact or "回执" in compact or "补检确认" in compact:
        return svc.create_recheck_receipt(data)
    # 维保确认销项
    if "确认销项" in compact or "销项确认" in compact or compact == "确认" or (
            "销项" in compact and "确认" in compact) or "维保确认" in compact:
        return svc.confirm_closure(data)
    raise HTTPException(400, detail=f"动作「{text}」不属于整改材料包可执行范围；支持：{'、'.join(SUPPORTED_ACTIONS)}")


@router.post("/api/rectification/{entry_id}/actions", summary="整改材料包通用动作分派")
async def rectification_action(entry_id: str, request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    action = data.get("action") or data.get("操作类型") or data.get("动作")
    _bind_entry_ref(entry_id, data)
    if not action:
        raise HTTPException(422, detail="缺少 action")
    result = _dispatch_action(str(action), data)
    if isinstance(result, dict):
        result.setdefault("ok", True)
        result["action"] = action
    return result


@router.post("/api/rectification/actions", summary="整改材料包通用动作分派（集合级）")
async def rectification_collection_action(request: Request) -> dict[str, Any]:
    data = await payload_of(request)
    action = data.get("action") or data.get("操作类型") or data.get("动作")
    if not action:
        raise HTTPException(422, detail="缺少 action")
    result = _dispatch_action(str(action), data)
    if isinstance(result, dict):
        result.setdefault("ok", True)
        result["action"] = action
    return result
