"""Soft-remove a result export and refresh standings when needed."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.results.data import repository
from app.results.data.models import ResultExport
from app.results.data.paths import get_results_root
from app.results.data.repository import INGEST_STATUS_INGESTED
from app.results.domain.exports import ExportError
from app.results.domain.season_refresh import refresh_season_standings_after_change


def archive_export_on_disk(
    export: ResultExport,
    year: int,
    round_number: int,
    *,
    results_root: Optional[Path] = None,
) -> Optional[Path]:
    root = results_root or get_results_root()
    src = root / str(year) / str(round_number) / export.filename
    if not src.is_file():
        return None
    dest_dir = root / str(year) / str(round_number) / ".removed"
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    dest = dest_dir / f"{export.id}_{stamp}_{export.filename}"
    src.rename(dest)
    return dest


def remove_export(
    session: Session,
    export: ResultExport,
    year: int,
    *,
    confirm_remove: str | None,
    confirm_overwrite: str | None,
    results_root: Optional[Path] = None,
) -> bool:
    """
    Soft-remove export. Returns True if season standings were refreshed/cleared.

    Raises ExportError when confirmation is missing or year does not match export.
    """
    event = export.event
    if event is None or event.year != year:
        raise ExportError("Export does not belong to this season year.")

    was_ingested = export.ingest_status == INGEST_STATUS_INGESTED
    if was_ingested:
        if confirm_overwrite != "yes":
            raise ExportError(
                "Check the box to confirm removing this race from season standings."
            )
    elif confirm_remove != "yes":
        raise ExportError("Check the box to confirm removing this export.")

    archive_export_on_disk(
        export,
        year,
        event.round_number,
        results_root=results_root,
    )
    repository.soft_remove_export(session, export)
    # Name-rule export scope join rows are intentionally left unchanged.

    if not was_ingested:
        return False
    refresh_season_standings_after_change(session, year)
    return True