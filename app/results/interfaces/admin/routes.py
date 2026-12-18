from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import joinedload
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from app.db.session import get_session_factory
from app.events.data.models import Event
from app.participants.domain.name_normalisation import (
    build_stored_maps_for_refresh,
    load_rules,
    maps_for_accepted,
    new_suggestions,
    upsert_accepted_suggestions,
    upsert_reversed_stored_rules,
)
from app.participants.domain.rule_scope import sync_ingest_scopes_from_review
from app.results.data import repository
from app.results.data.models import ResultExport
from app.results.data.repository import INGEST_STATUS_INGESTED, active_exports_clause
from app.results.domain.collect_exports import IngestError, collect_results_from_exports
from app.results.domain.exports import (
    ExportError,
    duplicate_race_message,
    list_exports_for_season,
    normalize_export_list_sort,
    next_upload_round,
    store_upload,
    versioned_csv_filename,
)
from app.results.domain.remove_export import remove_export
from app.results.domain.ingest_review import (
    ConfirmValidationError,
    apply_maps_to_csv,
    csv_text_diff,
    rewrite_season_export_csvs,
    validate_confirm,
)
from app.results.domain.review_context import build_export_review
from app.participants.domain.rule_admin import (
    apply_row_edits_to_csv,
    csv_rows_for_edit,
    parse_row_edit_form,
)
from app.results.domain.export_placements import (
    PlacementError,
    csv_placement_rows,
    insert_finisher_at_position,
    remove_finisher_row,
)
from app.results.domain.season_refresh import (
    SeasonRefreshError,
    save_export_csv_and_refresh,
    season_has_ingested_exports,
)
from app.standings.domain.refresh_from_exports import refresh_season_from_exports
from app.web.templates import templates

router = APIRouter(tags=["admin-results"])


def _parse_id_list(values: list[str] | None) -> set[str]:
    if not values:
        return set()
    return {v for v in values if v}


@router.get("/", response_class=HTMLResponse)
async def results_index(
    request: Request,
    year: int = 2026,
    sort: str | None = None,
    direction: str | None = Query(None, alias="dir"),
):
    rows = []
    db_error = None
    list_sort, list_direction = normalize_export_list_sort(sort, direction)
    factory = get_session_factory()
    session = factory()
    try:
        rows = list_exports_for_season(
            session,
            year,
            sort=list_sort,
            direction=list_direction,
        )
    except OperationalError:
        db_error = "Database not available. Run make db-upgrade and db-backfill."
    finally:
        session.close()
    msg = request.query_params.get("msg")
    error = request.query_params.get("error")
    return templates.TemplateResponse(
        request=request,
        name="admin/results_index.html",
        context={
            "year": year,
            "rows": rows,
            "msg": msg,
            "error": error,
            "db_error": db_error,
            "sort": list_sort,
            "direction": list_direction,
        },
    )


@router.post("/exports/{export_id}/remove")
async def export_remove(
    export_id: int,
    year: int = Form(...),
    confirm_remove: str | None = Form(None),
    confirm_overwrite: str | None = Form(None),
):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        session.refresh(export, attribute_names=["event"])
        remove_export(
            session,
            export,
            year,
            confirm_remove=confirm_remove,
            confirm_overwrite=confirm_overwrite,
        )
        session.commit()
    except ExportError as exc:
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/?year={year}&error={quote(exc.message)}",
            status_code=303,
        )
    except (IngestError, OperationalError):
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/?year={year}&error=Could+not+refresh+standings",
            status_code=303,
        )
    finally:
        session.close()
    return RedirectResponse(
        url=f"/admin/results/?year={year}&msg=removed",
        status_code=303,
    )


@router.get("/exports/{export_id}/download")
async def download_export(export_id: int, version: int | None = None):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        if version is None:
            latest = repository.latest_csv_version(session, export.id)
            csv_text = latest.csv_text if latest is not None else export.csv_text
            version_number = latest.version if latest is not None else 1
        else:
            stored = repository.get_csv_version(session, export.id, version)
            if stored is None:
                return Response(status_code=404, content="Not found")
            csv_text = stored.csv_text
            version_number = stored.version
        download_name = versioned_csv_filename(export.filename, version_number)
        headers = {
            "Content-Disposition": f'attachment; filename="{download_name}"',
        }
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers=headers,
        )
    finally:
        session.close()


@router.get("/exports/{export_id}/download-suggested")
async def download_suggested_export(export_id: int, year: int = 2026):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        review = build_export_review(session, export, year)
        rules = load_rules(session)
        accepted = {s.id for s in review.stored + review.suggestions}
        rider_map, team_map = maps_for_accepted(
            review.stored + review.suggestions,
            accepted,
            rules,
        )
        suggested = apply_maps_to_csv(export.csv_text, rider_map, team_map)
        stem = Path(export.filename).stem
        download_name = f"suggested_{stem}.csv"
        headers = {
            "Content-Disposition": f'attachment; filename="{download_name}"',
        }
        return Response(
            content=suggested,
            media_type="text/csv; charset=utf-8",
            headers=headers,
        )
    finally:
        session.close()


@router.get("/exports/{export_id}/review", response_class=HTMLResponse)
async def export_review(request: Request, export_id: int, year: int = 2026, error: str | None = None):
    factory = get_session_factory()
    session = factory()
    try:
        export = session.scalar(
            select(ResultExport)
            .where(ResultExport.id == export_id)
            .options(joinedload(ResultExport.event))
        )
        if export is None:
            return Response(status_code=404, content="Not found")
        review = build_export_review(session, export, year)
        csv_diff = None
        if export.previous_csv_text:
            csv_diff = csv_text_diff(export.previous_csv_text, export.csv_text)
        return templates.TemplateResponse(
            request=request,
            name="admin/results_review.html",
            context={
                "year": year,
                "review": review,
                "export_id": export_id,
                "csv_diff": csv_diff,
                "error": error,
            },
        )
    finally:
        session.close()


def _finish_ingest(
    session,
    export: ResultExport,
    year: int,
    *,
    stored_rider_rules=None,
    stored_team_rules=None,
) -> None:
    repository.mark_export_ingested(session, export)
    refresh_season_from_exports(
        session,
        year,
        stored_rider_rules=stored_rider_rules,
        stored_team_rules=stored_team_rules,
    )


@router.post("/exports/{export_id}/confirm")
async def export_confirm(
    export_id: int,
    year: int = Form(...),
    action: str = Form("confirm"),
    accept: list[str] | None = Form(None),
    reverse: list[str] | None = Form(None),
    file: UploadFile | None = File(None),
    confirm_overwrite: str | None = Form(None),
):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        if action == "reupload":
            if not file or not file.filename:
                raise ExportError("Choose a file to re-upload.")
            data = await file.read()
            from app.results.domain.exports import safe_filename
            from app.results.domain.raw_export import file_to_sanitized_csv
            from pathlib import Path
            import tempfile

            tmp = Path(tempfile.mkdtemp()) / safe_filename(file.filename)
            tmp.write_bytes(data)
            csv_text = file_to_sanitized_csv(tmp)
            tmp.unlink(missing_ok=True)
            if not csv_text:
                raise ExportError("File is empty or not a valid CrossMgr export after sanitizing")
            repository.record_csv_version(session, export, csv_text)

        if export.previous_csv_text and confirm_overwrite != "yes":
            return RedirectResponse(
                url=f"/admin/results/exports/{export_id}/review?year={year}&error="
                "Check the box to confirm overwriting standings for this season.",
                status_code=303,
            )

        review = build_export_review(session, export, year)
        rules = load_rules(session)
        accepted_ids = _parse_id_list(accept)
        reverse_ids = _parse_id_list(reverse) & accepted_ids
        new_ids = {s.id for s in review.suggestions}
        ignored_ids = new_ids - accepted_ids
        validate_confirm(
            export.csv_text,
            review.suggestions,
            accepted_ids,
            ignored_ids,
            reverse_ids,
        )

        touched = upsert_accepted_suggestions(
            session,
            review.suggestions,
            accepted_ids,
            source="admin",
            reverse_ids=reverse_ids,
        )
        touched |= upsert_reversed_stored_rules(
            session,
            review.stored,
            accepted_ids,
            reverse_ids,
            source="admin",
        )
        sync_ingest_scopes_from_review(
            session,
            year,
            touched=touched,
            stored_suggestions=review.stored,
            accepted_ids=accepted_ids,
            pending_export_id=export.id,
        )
        rewrite_season_export_csvs(
            session,
            year,
            pending_export_id=export.id,
            stored_suggestions=review.stored,
            accepted_ids=accepted_ids,
            reverse_ids=reverse_ids,
        )
        _finish_ingest(
            session,
            export,
            year,
            stored_rider_rules={},
            stored_team_rules={},
        )
        session.commit()
    except ConfirmValidationError as exc:
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/review?year={year}&error={exc.message}",
            status_code=303,
        )
    except (ExportError, IngestError) as exc:
        session.rollback()
        msg = exc.message if hasattr(exc, "message") else str(exc)
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/review?year={year}&error={msg}",
            status_code=303,
        )
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/review?year={year}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()
    return RedirectResponse(
        url=f"/admin/results/?year={year}&msg=ingested",
        status_code=303,
    )


@router.get("/upload", response_class=HTMLResponse)
async def upload_form(
    request: Request,
    year: int = 2026,
    round_number: int | None = None,
    error: str | None = None,
    warn_overwrite: int | None = None,
):
    overwrite_export = None
    factory = get_session_factory()
    session = factory()
    try:
        if round_number is None:
            try:
                round_number = next_upload_round(session, year)
            except OperationalError:
                round_number = 1
        if warn_overwrite is not None:
            overwrite_export = repository.get_export(session, warn_overwrite)
    finally:
        session.close()
    return templates.TemplateResponse(
        request=request,
        name="admin/results_upload.html",
        context={
            "year": year,
            "round_number": round_number,
            "error": error,
            "overwrite_export": overwrite_export,
        },
    )


@router.post("/upload")
async def upload_submit(
    request: Request,
    year: int = Form(...),
    round_number: int = Form(...),
    file: UploadFile = File(...),
    confirm_overwrite: str | None = Form(None),
):
    if not file.filename:
        return templates.TemplateResponse(
            request=request,
            name="admin/results_upload.html",
            context={
                "year": year,
                "round_number": round_number,
                "error": "No file selected",
            },
            status_code=400,
        )
    data = await file.read()
    factory = get_session_factory()
    session = factory()
    try:
        from app.results.domain.exports import safe_filename

        event = repository.find_event(session, year, round_number)
        if event is None:
            raise ExportError(
                f"No event for {year} round {round_number}. Run db-backfill or add the event first."
            )
        name = safe_filename(file.filename)
        existing = session.scalar(
            select(ResultExport).where(
                ResultExport.event_id == event.id,
                ResultExport.filename == name,
                active_exports_clause(),
            )
        )
        if (
            existing is not None
            and existing.ingest_status == INGEST_STATUS_INGESTED
            and confirm_overwrite != "yes"
        ):
            return templates.TemplateResponse(
                request=request,
                name="admin/results_upload.html",
                context={
                    "year": year,
                    "round_number": round_number,
                    "error": (
                        "This file was already ingested. "
                        "Replace it only if you intend to regenerate standings for the whole season."
                    ),
                    "overwrite_export": existing,
                    "pending_filename": name,
                    "show_overwrite_confirm": True,
                },
                status_code=400,
            )

        clash = duplicate_race_message(session, event.id, name, round_number)
        if clash:
            raise ExportError(clash)

        export = store_upload(session, year, round_number, file.filename, data)
        repository.mark_export_pending_review(session, export)
        session.commit()
        export_id = export.id
    except ExportError as exc:
        session.rollback()
        return templates.TemplateResponse(
            request=request,
            name="admin/results_upload.html",
            context={
                "year": year,
                "round_number": round_number,
                "error": exc.message,
            },
            status_code=400,
        )
    except OperationalError:
        session.rollback()
        return templates.TemplateResponse(
            request=request,
            name="admin/results_upload.html",
            context={
                "year": year,
                "round_number": round_number,
                "error": "Database not available.",
            },
            status_code=503,
        )
    finally:
        session.close()
    return RedirectResponse(
        url=f"/admin/results/exports/{export_id}/review?year={year}",
        status_code=303,
    )


def _export_event_context(session, export: ResultExport):
    event = export.event
    if event is None:
        event = session.get(Event, export.event_id)
    return event


@router.get("/exports/{export_id}/edit")
async def export_edit_redirect(export_id: int, year: int = 2026):
    return RedirectResponse(
        url=f"/admin/results/exports/{export_id}/names?year={year}",
        status_code=301,
    )


@router.get("/exports/{export_id}/names", response_class=HTMLResponse)
async def export_names_form(
    request: Request,
    export_id: int,
    year: int = 2026,
    error: str | None = None,
    msg: str | None = None,
):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        rows = csv_rows_for_edit(session, export.csv_text)
        needs_confirm = (
            export.ingest_status == INGEST_STATUS_INGESTED
            or season_has_ingested_exports(session, year)
        )
        event = _export_event_context(session, export)
        return templates.TemplateResponse(
            request=request,
            name="admin/results_export_names.html",
            context={
                "year": year,
                "export_id": export_id,
                "filename": export.filename,
                "round_number": event.round_number if event else None,
                "rows": rows,
                "error": error,
                "msg": msg,
                "needs_confirm": needs_confirm,
                "ingest_status": export.ingest_status,
            },
        )
    finally:
        session.close()


@router.post("/exports/{export_id}/names")
async def export_names_submit(export_id: int, request: Request, year: int = Form(...)):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        form = await request.form()
        confirm_overwrite = form.get("confirm_overwrite")
        edits = parse_row_edit_form(list(form.multi_items()))
        new_csv = apply_row_edits_to_csv(export.csv_text, edits)
        save_export_csv_and_refresh(
            session,
            export,
            year,
            new_csv,
            confirm_overwrite=str(confirm_overwrite) if confirm_overwrite else None,
        )
        session.commit()
    except SeasonRefreshError as exc:
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/names?year={year}&error={quote(exc.message)}",
            status_code=303,
        )
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/names?year={year}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()
    return RedirectResponse(
        url=f"/admin/results/exports/{export_id}/names?year={year}&msg=saved",
        status_code=303,
    )


@router.get("/exports/{export_id}/placements", response_class=HTMLResponse)
async def export_placements_form(
    request: Request,
    export_id: int,
    year: int = 2026,
    error: str | None = None,
    msg: str | None = None,
):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        rows = csv_placement_rows(export.csv_text)
        needs_confirm = (
            export.ingest_status == INGEST_STATUS_INGESTED
            or season_has_ingested_exports(session, year)
        )
        event = _export_event_context(session, export)
        return templates.TemplateResponse(
            request=request,
            name="admin/results_export_placements.html",
            context={
                "year": year,
                "export_id": export_id,
                "filename": export.filename,
                "round_number": event.round_number if event else None,
                "rows": rows,
                "ingest_status": export.ingest_status,
                "needs_confirm": needs_confirm,
                "error": error,
                "msg": msg,
            },
        )
    finally:
        session.close()


@router.post("/exports/{export_id}/placements")
async def export_placements_submit(export_id: int, request: Request, year: int = Form(...)):
    factory = get_session_factory()
    session = factory()
    try:
        export = repository.get_export(session, export_id)
        if export is None:
            return Response(status_code=404, content="Not found")
        form = await request.form()
        action = str(form.get("action") or "")
        confirm_overwrite = form.get("confirm_overwrite")
        if action == "remove":
            row_index = int(form.get("row_index"))
            new_csv = remove_finisher_row(export.csv_text, row_index)
        elif action == "insert":
            position = int(form.get("position"))
            new_csv = insert_finisher_at_position(
                export.csv_text,
                position,
                last_name=str(form.get("last_name") or ""),
                first_name=str(form.get("first_name") or ""),
                team=str(form.get("team") or ""),
            )
        else:
            raise PlacementError("Unknown action.")
        save_export_csv_and_refresh(
            session,
            export,
            year,
            new_csv,
            confirm_overwrite=str(confirm_overwrite) if confirm_overwrite else None,
        )
        session.commit()
    except (PlacementError, ValueError) as exc:
        session.rollback()
        message = exc.message if isinstance(exc, PlacementError) else str(exc)
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/placements?year={year}&error={quote(message)}",
            status_code=303,
        )
    except SeasonRefreshError as exc:
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/placements?year={year}&error={quote(exc.message)}",
            status_code=303,
        )
    except OperationalError:
        session.rollback()
        return RedirectResponse(
            url=f"/admin/results/exports/{export_id}/placements?year={year}&error=Database+not+available",
            status_code=303,
        )
    finally:
        session.close()
    return RedirectResponse(
        url=f"/admin/results/exports/{export_id}/placements?year={year}&msg=saved",
        status_code=303,
    )