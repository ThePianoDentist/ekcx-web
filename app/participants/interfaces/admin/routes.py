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
)
from app.participants.domain.rule_apply import (
    ApplyRuleResult,
    apply_rule_change,
    create_or_update_club_rule,
    create_or_update_rider_rule,
    list_exports_for_club_rule,
    list_exports_for_club_rule_apply,
    list_exports_for_rider_rule,
    list_exports_for_rider_rule_apply,
    mark_apply_rows_from_stored_scope,
    persist_rule_export_scope_for_year,
    preview_action_label,
    set_club_rule_active,
    set_rider_rule_active,
    set_rider_rule_reason,
)
from app.participants.data.models import ClubNameRule, RiderNameRule
from app.participants.domain.normalisation_reason import (
    normalisation_reason_choices,
    parse_normalisation_reason,
)
from app.results.domain.season_refresh import SeasonRefreshError
from app.web.templates import templates

router = APIRouter(tags=["admin-name-rules"])

RulesListPage = Literal["riders", "teams"]
ApplyIntent = Literal["create", "toggle"]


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
    dialog_open: bool = False,
    apply_action: str | None = None,
    apply_intent: ApplyIntent | None = None,
    apply_rule_id: int | None = None,
    apply_rows: list | None = None,
    apply_form: dict | None = None,
    require_overwrite: bool = False,
    expand_add_rule: bool = False,
    add_form_draft: dict | None = None,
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
            "dialog_open": dialog_open,
            "apply_action": apply_action,
            "apply_intent": apply_intent,
            "apply_rule_id": apply_rule_id,
            "apply_rows": apply_rows or [],
            "apply_form": apply_form or {},
            "require_overwrite": require_overwrite,
            "expand_add_rule": expand_add_rule,
            "add_form_draft": add_form_draft or {},
            "normalisation_reason_choices": normalisation_reason_choices(),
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


def _msg_from_apply_result(result: ApplyRuleResult, *, created: bool = False) -> str:
    if result.export_ids_requested == 0:
        return "created_no_exports" if created else "saved_no_exports"
    if result.exports_updated == 0:
        return "applied_no_csv_change"
    return f"applied_{result.exports_updated}"


@router.post("/riders/apply-preview", response_class=HTMLResponse)
async def riders_apply_preview(
    request: Request,
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    intent: ApplyIntent = Form(...),
    rule_id: int | None = Form(None),
    intended_active: str | None = Form(None),
    raw_last_name: str | None = Form(None),
    raw_first_name: str | None = Form(None),
    canonical_last_name: str | None = Form(None),
    canonical_first_name: str | None = Form(None),
    reason: str | None = Form(None),
):
    factory = get_session_factory()
    session = factory()
    try:
        if intent == "toggle":
            if rule_id is None:
                return _render_rules_list(
                    request,
                    page="riders",
                    year=year,
                    active=active,
                    msg=None,
                    error="Missing rule for toggle preview.",
                )
            rule = session.get(RiderNameRule, rule_id)
            if rule is None:
                return Response(status_code=404, content="Not found")
            active_flag = intended_active == "true"
            apply_rows = list_exports_for_rider_rule(session, year, rule)
            apply_form = {
                "intended_active": "true" if active_flag else "false",
                "raw_last_name": rule.raw_last_name,
                "raw_first_name": rule.raw_first_name,
                "canonical_last_name": rule.canonical_last_name,
                "canonical_first_name": rule.canonical_first_name,
                "reason": rule.reason or "",
            }
            raw_display = f"{rule.raw_last_name}, {rule.raw_first_name}"
            canon_display = f"{rule.canonical_last_name}, {rule.canonical_first_name}"
            action = preview_action_label(
                kind="rider",
                intent="toggle",
                raw_display=raw_display,
                canonical_display=canon_display,
                intended_active=active_flag,
            )
            apply_rows = mark_apply_rows_from_stored_scope(
                session, kind="rider", rule_id=rule_id, rows=apply_rows
            )
        else:
            if not raw_last_name or not raw_first_name or not canonical_last_name or not canonical_first_name:
                return _render_rules_list(
                    request,
                    page="riders",
                    year=year,
                    active=active,
                    msg=None,
                    error="Raw and canonical rider names are required.",
                    expand_add_rule=True,
                    add_form_draft={
                        "raw_last_name": raw_last_name or "",
                        "raw_first_name": raw_first_name or "",
                        "canonical_last_name": canonical_last_name or "",
                        "canonical_first_name": canonical_first_name or "",
                        "reason": reason or "",
                    },
                )
            parsed_reason = parse_normalisation_reason(reason)
            if parsed_reason is None:
                return _render_rules_list(
                    request,
                    page="riders",
                    year=year,
                    active=active,
                    msg=None,
                    error="Select a reason for this merge (typo, nickname, or marital name change).",
                    expand_add_rule=True,
                    add_form_draft={
                        "raw_last_name": raw_last_name or "",
                        "raw_first_name": raw_first_name or "",
                        "canonical_last_name": canonical_last_name or "",
                        "canonical_first_name": canonical_first_name or "",
                        "reason": reason or "",
                    },
                )
            apply_rows = list_exports_for_rider_rule_apply(
                session,
                year,
                raw_last_name=raw_last_name,
                raw_first_name=raw_first_name,
                canonical_last_name=canonical_last_name,
                canonical_first_name=canonical_first_name,
            )
            apply_form = {
                "raw_last_name": raw_last_name,
                "raw_first_name": raw_first_name,
                "canonical_last_name": canonical_last_name,
                "canonical_first_name": canonical_first_name,
                "reason": parsed_reason.value,
                "intended_active": "true",
            }
            raw_display = f"{raw_last_name}, {raw_first_name}"
            canon_display = f"{canonical_last_name}, {canonical_first_name}"
            action = preview_action_label(
                kind="rider",
                intent="create",
                raw_display=raw_display,
                canonical_display=canon_display,
                intended_active=True,
            )
            apply_rows = mark_apply_rows_from_stored_scope(
                session, kind="rider", rule_id=rule_id, rows=apply_rows
            )
        require_overwrite = len(apply_rows) > 0
        return _render_rules_list(
            request,
            page="riders",
            year=year,
            active=active,
            msg=None,
            error=None,
            dialog_open=True,
            apply_action=action,
            apply_intent=intent,
            apply_rule_id=rule_id,
            apply_rows=apply_rows,
            apply_form=apply_form,
            require_overwrite=require_overwrite,
        )
    except OperationalError:
        return _render_rules_list(
            request,
            page="riders",
            year=year,
            active=active,
            msg=None,
            error="Database not available. Run make db-upgrade and db-backfill.",
        )
    finally:
        session.close()


@router.post("/riders/{rule_id}/reason")
async def update_rider_rule_reason(
    rule_id: int,
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    reason: str = Form(...),
):
    factory = get_session_factory()
    session = factory()
    base = _rules_list_url("riders", year, active)
    try:
        parsed = parse_normalisation_reason(reason)
        if parsed is None:
            return RedirectResponse(
                url=f"{base}&error=Select+a+valid+reason+for+this+merge",
                status_code=303,
            )
        updated = set_rider_rule_reason(session, rule_id, parsed.value)
        if updated is None:
            return Response(status_code=404, content="Not found")
        session.commit()
        return RedirectResponse(url=f"{base}&msg=reason_updated", status_code=303)
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"{base}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()


@router.post("/riders/apply")
async def riders_apply(
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    intent: ApplyIntent = Form(...),
    rule_id: int | None = Form(None),
    intended_active: str = Form("true"),
    raw_last_name: str = Form(...),
    raw_first_name: str = Form(...),
    canonical_last_name: str = Form(...),
    canonical_first_name: str = Form(...),
    reason: str | None = Form(None),
    export_ids: list[int] = Form(default=[]),
    confirm_overwrite: str | None = Form(None),
):
    factory = get_session_factory()
    session = factory()
    base = _rules_list_url("riders", year, active)
    try:
        active_flag = intended_active == "true"
        rider_rule: RiderNameRule | None = None
        if intent == "toggle":
            if rule_id is None:
                return RedirectResponse(url=f"{base}&error=Missing+rule", status_code=303)
            rider_rule = set_rider_rule_active(session, rule_id, active_flag)
            if rider_rule is None:
                return Response(status_code=404, content="Not found")
        else:
            parsed_reason = parse_normalisation_reason(reason)
            if parsed_reason is None:
                return RedirectResponse(
                    url=f"{base}&error=Select+a+reason+for+this+merge",
                    status_code=303,
                )
            rider_rule = create_or_update_rider_rule(
                session,
                raw_last_name=raw_last_name,
                raw_first_name=raw_first_name,
                canonical_last_name=canonical_last_name,
                canonical_first_name=canonical_first_name,
                reason=parsed_reason.value,
                is_active=True,
            )
        if rider_rule is not None:
            persist_rule_export_scope_for_year(
                session,
                kind="rider",
                rule_id=rider_rule.id,
                year=year,
                export_ids=export_ids,
            )
        result = apply_rule_change(
            session,
            year,
            export_ids,
            confirm_overwrite=confirm_overwrite,
        )
        session.commit()
        msg = _msg_from_apply_result(result, created=(intent == "create"))
        return RedirectResponse(url=f"{base}&msg={msg}", status_code=303)
    except SeasonRefreshError as exc:
        session.rollback()
        return RedirectResponse(
            url=f"{base}&error={exc.message.replace(' ', '+')}",
            status_code=303,
        )
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"{base}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()


@router.post("/teams/apply-preview", response_class=HTMLResponse)
async def teams_apply_preview(
    request: Request,
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    intent: ApplyIntent = Form(...),
    rule_id: int | None = Form(None),
    intended_active: str | None = Form(None),
    raw_name: str | None = Form(None),
    canonical_name: str | None = Form(None),
):
    factory = get_session_factory()
    session = factory()
    try:
        if intent == "toggle":
            if rule_id is None:
                return _render_rules_list(
                    request,
                    page="teams",
                    year=year,
                    active=active,
                    msg=None,
                    error="Missing rule for toggle preview.",
                )
            rule = session.get(ClubNameRule, rule_id)
            if rule is None:
                return Response(status_code=404, content="Not found")
            active_flag = intended_active == "true"
            apply_rows = list_exports_for_club_rule(session, year, rule)
            apply_form = {
                "intended_active": "true" if active_flag else "false",
                "raw_name": rule.raw_name,
                "canonical_name": rule.canonical_name,
            }
            action = preview_action_label(
                kind="club",
                intent="toggle",
                raw_display=rule.raw_name,
                canonical_display=rule.canonical_name,
                intended_active=active_flag,
            )
            apply_rows = mark_apply_rows_from_stored_scope(
                session, kind="club", rule_id=rule_id, rows=apply_rows
            )
        else:
            if not raw_name or not canonical_name:
                return _render_rules_list(
                    request,
                    page="teams",
                    year=year,
                    active=active,
                    msg=None,
                    error="Raw and canonical team names are required.",
                    expand_add_rule=True,
                    add_form_draft={
                        "raw_name": raw_name or "",
                        "canonical_name": canonical_name or "",
                    },
                )
            apply_rows = list_exports_for_club_rule_apply(
                session,
                year,
                raw_name=raw_name,
                canonical_name=canonical_name,
            )
            apply_form = {
                "raw_name": raw_name,
                "canonical_name": canonical_name,
                "intended_active": "true",
            }
            action = preview_action_label(
                kind="club",
                intent="create",
                raw_display=raw_name,
                canonical_display=canonical_name,
                intended_active=True,
            )
            apply_rows = mark_apply_rows_from_stored_scope(
                session, kind="club", rule_id=rule_id, rows=apply_rows
            )
        require_overwrite = len(apply_rows) > 0
        return _render_rules_list(
            request,
            page="teams",
            year=year,
            active=active,
            msg=None,
            error=None,
            dialog_open=True,
            apply_action=action,
            apply_intent=intent,
            apply_rule_id=rule_id,
            apply_rows=apply_rows,
            apply_form=apply_form,
            require_overwrite=require_overwrite,
        )
    except OperationalError:
        return _render_rules_list(
            request,
            page="teams",
            year=year,
            active=active,
            msg=None,
            error="Database not available. Run make db-upgrade and db-backfill.",
        )
    finally:
        session.close()


@router.post("/teams/apply")
async def teams_apply(
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    intent: ApplyIntent = Form(...),
    rule_id: int | None = Form(None),
    intended_active: str = Form("true"),
    raw_name: str = Form(...),
    canonical_name: str = Form(...),
    export_ids: list[int] = Form(default=[]),
    confirm_overwrite: str | None = Form(None),
):
    factory = get_session_factory()
    session = factory()
    base = _rules_list_url("teams", year, active)
    try:
        active_flag = intended_active == "true"
        club_rule: ClubNameRule | None = None
        if intent == "toggle":
            if rule_id is None:
                return RedirectResponse(url=f"{base}&error=Missing+rule", status_code=303)
            club_rule = set_club_rule_active(session, rule_id, active_flag)
            if club_rule is None:
                return Response(status_code=404, content="Not found")
        else:
            club_rule = create_or_update_club_rule(
                session,
                raw_name=raw_name,
                canonical_name=canonical_name,
                is_active=True,
            )
        if club_rule is not None:
            persist_rule_export_scope_for_year(
                session,
                kind="club",
                rule_id=club_rule.id,
                year=year,
                export_ids=export_ids,
            )
        result = apply_rule_change(
            session,
            year,
            export_ids,
            confirm_overwrite=confirm_overwrite,
        )
        session.commit()
        msg = _msg_from_apply_result(result, created=(intent == "create"))
        return RedirectResponse(url=f"{base}&msg={msg}", status_code=303)
    except SeasonRefreshError as exc:
        session.rollback()
        return RedirectResponse(
            url=f"{base}&error={exc.message.replace(' ', '+')}",
            status_code=303,
        )
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"{base}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()


@router.post("/rider/{rule_id}/toggle")
async def toggle_rider(
    rule_id: int,
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    list_page: RulesListPage = Form("riders"),
):
    """Deprecated: toggles no longer apply immediately; redirect to list."""
    base = _rules_list_url(list_page, year, active)
    return RedirectResponse(
        url=f"{base}&error=Use+the+toggle+switch+to+preview+and+apply+changes",
        status_code=303,
    )


@router.post("/club/{rule_id}/toggle")
async def toggle_club(
    rule_id: int,
    year: int = Form(...),
    active: ActiveFilter = Form("all"),
    list_page: RulesListPage = Form("teams"),
):
    base = _rules_list_url(list_page, year, active)
    return RedirectResponse(
        url=f"{base}&error=Use+the+toggle+switch+to+preview+and+apply+changes",
        status_code=303,
    )