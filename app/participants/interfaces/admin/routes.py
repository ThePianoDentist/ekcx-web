from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Form
from sqlalchemy.exc import OperationalError
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from app.db.session import get_session_factory
from app.participants.domain.rule_admin import (
    ActiveFilter,
    list_rules,
    toggle_club_rule,
    toggle_rider_rule,
)
from app.web.templates import templates

router = APIRouter(tags=["admin-name-rules"])

RulesListPage = Literal["riders", "teams"]


def _rules_list_url(page: RulesListPage, year: int, active: ActiveFilter) -> str:
    return f"/admin/name-rules/{page}?year={year}&active={active}"


def _render_rules_list(
    request: Request,
    *,
    page: RulesListPage,
    year: int,
    active: ActiveFilter,
    msg: str | None,
    error: str | None,
):
    kind = "rider" if page == "riders" else "club"
    title = "Rider name rules" if page == "riders" else "Team name rules"
    rows = []
    db_error = None
    factory = get_session_factory()
    session = factory()
    try:
        rows = list_rules(session, year, active_filter=active, kind=kind)
    except OperationalError:
        db_error = "Database not available. Run make db-upgrade and db-backfill."
    finally:
        session.close()
    return templates.TemplateResponse(
        request=request,
        name="admin/name_rules_list.html",
        context={
            "year": year,
            "active": active,
            "page": page,
            "page_title": title,
            "rows": rows,
            "msg": msg,
            "error": error,
            "db_error": db_error,
        },
    )


@router.get("/", response_class=HTMLResponse)
async def name_rules_hub(request: Request, year: int = 2026):
    return templates.TemplateResponse(
        request=request,
        name="admin/name_rules_hub.html",
        context={"year": year},
    )


@router.get("/riders", response_class=HTMLResponse)
async def name_rules_riders(
    request: Request,
    year: int = 2026,
    active: ActiveFilter = "all",
    msg: str | None = None,
    error: str | None = None,
):
    return _render_rules_list(
        request,
        page="riders",
        year=year,
        active=active,
        msg=msg,
        error=error,
    )


@router.get("/teams", response_class=HTMLResponse)
async def name_rules_teams(
    request: Request,
    year: int = 2026,
    active: ActiveFilter = "all",
    msg: str | None = None,
    error: str | None = None,
):
    return _render_rules_list(
        request,
        page="teams",
        year=year,
        active=active,
        msg=msg,
        error=error,
    )


@router.post("/rider/{rule_id}/toggle")
async def toggle_rider(
    rule_id: int,
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    list_page: RulesListPage = Form("riders"),
):
    factory = get_session_factory()
    session = factory()
    base = _rules_list_url(list_page, year, active)
    try:
        rule = toggle_rider_rule(session, rule_id)
        if rule is None:
            return Response(status_code=404, content="Not found")
        session.commit()
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"{base}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()
    return RedirectResponse(url=f"{base}&msg=toggled", status_code=303)


@router.post("/club/{rule_id}/toggle")
async def toggle_club(
    rule_id: int,
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    list_page: RulesListPage = Form("teams"),
):
    factory = get_session_factory()
    session = factory()
    base = _rules_list_url(list_page, year, active)
    try:
        rule = toggle_club_rule(session, rule_id)
        if rule is None:
            return Response(status_code=404, content="Not found")
        session.commit()
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"{base}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()
    return RedirectResponse(url=f"{base}&msg=toggled", status_code=303)