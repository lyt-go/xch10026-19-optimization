"""孔段复核与岩样跨页选集接口。

所有业务规则在 ``app.services.section_review`` 中，路由只做参数搬运与
领域异常到 HTTP 响应的翻译。路由必须在通用 ``resource`` 路由之前注册，
以免 ``/api/section-reviews`` 被 ``/api/{module}`` 抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.services.section_review import SectionReviewError, section_review_service

router = APIRouter(prefix="/api", tags=["孔段复核"])


def _service() -> Any:
    return section_review_service


def _error(exc: SectionReviewError) -> Exception:
    from fastapi import HTTPException

    return HTTPException(
        status_code=exc.status_code,
        detail={"ok": False, "error_code": exc.error_code,
                "message": exc.message, "details": exc.details},
    )


# ---- 岩样区间分页检索（稳定分页 + 跨页会话） ----

@router.get("/section-reviews/rock-cores/search")
def search_rock_cores(
    borehole_id: str | None = Query(default=None, description="钻孔编号，如 K42"),
    from_depth: float | None = Query(default=None, alias="from"),
    to_depth: float | None = Query(default=None, alias="to"),
    basis: str = Query(default="current", description="current=已生效口径；legacy=更正前口径"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=5, ge=1, le=100),
    session_id: str | None = Query(default=None),
    include_out_of_scope: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        return _service().search_cores(
            borehole_id=borehole_id, frm=from_depth, to=to_depth, basis=basis,
            page=page, size=size, session_id=session_id,
            include_out_of_scope=include_out_of_scope)
    except SectionReviewError as exc:
        raise _error(exc) from exc


# ---- 选集会话：跨页记住已选样芯 ----

@router.post("/section-reviews/sessions")
async def create_session(request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        return {"ok": True, "message": "选集会话已创建，候选清单已按稳定顺序钉住",
                "session": _service().create_session(payload)}
    except SectionReviewError as exc:
        raise _error(exc) from exc


@router.get("/section-reviews/sessions/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "session": _service().get_session(session_id)}
    except SectionReviewError as exc:
        raise _error(exc) from exc


@router.post("/section-reviews/sessions/{session_id}/selection")
async def update_session_selection(session_id: str, request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        session = _service().update_selection(session_id, payload)
        return {"ok": True, "message": "已选样芯已跨页记忆", "session": session}
    except SectionReviewError as exc:
        raise _error(exc) from exc


# ---- 深度更正 ----

@router.get("/section-reviews/corrections")
def list_corrections(borehole_id: str | None = Query(default=None),
                     core_code: str | None = Query(default=None)) -> dict[str, Any]:
    return {"ok": True, "corrections": _service().list_corrections(borehole_id, core_code)}


@router.post("/section-reviews/corrections")
async def create_correction(request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        return _service().create_correction(payload)
    except SectionReviewError as exc:
        raise _error(exc) from exc


# ---- 复核草稿（可保留更正前口径，也可升级当前口径） ----

@router.get("/section-reviews/drafts")
def list_drafts(borehole_id: str | None = Query(default=None)) -> dict[str, Any]:
    bundle = _service().list_reviews(borehole_id, include_drafts=True)
    return {"ok": True, "drafts": bundle["drafts"]}


@router.post("/section-reviews/drafts")
async def create_draft(request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        draft = _service().create_draft(payload)
        return {"ok": True, "message": f"孔段复核草稿 {draft['review_no']} 已登记", "draft": draft}
    except SectionReviewError as exc:
        raise _error(exc) from exc


@router.get("/section-reviews/drafts/{draft_id}")
def get_draft(draft_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "draft": _service().get_review(draft_id)}
    except SectionReviewError as exc:
        raise _error(exc) from exc


@router.post("/section-reviews/drafts/{draft_id}/update")
async def update_draft(draft_id: int, request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        draft = _service().update_draft(draft_id, payload)
        return {"ok": True, "message": f"草稿 {draft['review_no']} 已更新", "draft": draft}
    except SectionReviewError as exc:
        raise _error(exc) from exc


@router.post("/section-reviews/drafts/{draft_id}/submit")
async def submit_draft(draft_id: int, request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        return _service().submit_draft(draft_id, payload)
    except SectionReviewError as exc:
        raise _error(exc) from exc


# ---- 相邻孔段领用 ----

@router.post("/section-reviews/claim")
async def claim_core(request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        return _service().claim_core(payload)
    except SectionReviewError as exc:
        raise _error(exc) from exc


# ---- 复核记录查询与直接提交 ----

@router.get("/section-reviews")
def list_reviews(borehole_id: str | None = Query(default=None),
                 include_drafts: bool = Query(default=True)) -> dict[str, Any]:
    return _service().list_reviews(borehole_id, include_drafts=include_drafts)


@router.post("/section-reviews")
async def submit_review(request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        return _service().submit_review(payload)
    except SectionReviewError as exc:
        raise _error(exc) from exc


@router.get("/section-reviews/{review_id}")
def get_review(review_id: int) -> dict[str, Any]:
    try:
        return _service().get_review(review_id)
    except SectionReviewError as exc:
        raise _error(exc) from exc


# ---- 钻孔维度的复核详情（与钻孔记录关联） ----

@router.get("/borehole/{borehole_id}/section-reviews")
def borehole_section_reviews(borehole_id: str) -> dict[str, Any]:
    try:
        _service().require_borehole(borehole_id)
    except SectionReviewError as exc:
        raise _error(exc) from exc
    return {"ok": True, "borehole_id": borehole_id, **_service().borehole_bundle(borehole_id)}
