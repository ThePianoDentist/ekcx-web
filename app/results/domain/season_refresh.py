"""Shared admin helpers for season-wide standings refresh."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.results.data import repository
from app.results.data.models import ResultExport
from app.results.data.repository import INGEST_STATUS_INGESTED
from app.standings.domain.refresh_from_exports import (
    clear_computed_league,
    refresh_season_from_exports,
)


class SeasonRefreshError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def season_has_ingested_exports(session: Session, year: int) -> bool:
    for export, _event in repository.list_exports_for_year(session, year):
        if export.ingest_status == INGEST_STATUS_INGESTED:
            return True
    return False


def require_overwrite_confirmed(session: Session, year: int, confirm_overwrite: str | None) -> None:
    if season_has_ingested_exports(session, year) and confirm_overwrite != "yes":
        raise SeasonRefreshError(
            "Check the box to confirm overwriting standings for this season."
        )


def refresh_season_after_admin_change(
    session: Session,
    year: int,
    *,
    confirm_overwrite: str | None,
) -> None:
    require_overwrite_confirmed(session, year, confirm_overwrite)
    if not season_has_ingested_exports(session, year):
        return
    refresh_season_from_exports(session, year)


def save_export_csv_and_refresh(
    session: Session,
    export: ResultExport,
    year: int,
    csv_text: str,
    *,
    confirm_overwrite: str | None,
) -> None:
    require_overwrite_confirmed(session, year, confirm_overwrite)
    repository.record_csv_version(session, export, csv_text)
    if export.ingest_status == INGEST_STATUS_INGESTED:
        refresh_season_from_exports(session, year)


def refresh_season_standings_after_change(session: Session, year: int) -> None:
    """Rebuild standings from active ingested exports, or clear if none remain."""
    if not season_has_ingested_exports(session, year):
        clear_computed_league(session)
        return
    refresh_season_from_exports(session, year)