"""Per-export scope for cross-season name rules."""

from __future__ import annotations

from typing import Literal, Set, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.participants.data.models import (
    ClubNameRule,
    ClubNameRuleExport,
    RiderNameRule,
    RiderNameRuleExport,
)
from app.participants.domain.name_normalisation import LoadedRules, NameSuggestion, build_stored_maps, load_rules
from app.results.data import repository
from app.results.data.repository import INGEST_STATUS_INGESTED
from scripts.generate_standings_2025 import normalize_first_name, normalize_name

RuleKind = Literal["rider", "club"]
TouchedRule = Tuple[RuleKind, int]


def ingested_export_ids_for_year(session: Session, year: int) -> Set[int]:
    ids: set[int] = set()
    for export, _event in repository.list_exports_for_year(session, year):
        if export.ingest_status == INGEST_STATUS_INGESTED:
            ids.add(export.id)
    return ids


def export_ids_in_scope_for_rider_rule(session: Session, rule_id: int) -> Set[int]:
    rows = session.scalars(
        select(RiderNameRuleExport.export_id).where(RiderNameRuleExport.rule_id == rule_id)
    )
    return set(rows)


def export_ids_in_scope_for_club_rule(session: Session, rule_id: int) -> Set[int]:
    rows = session.scalars(
        select(ClubNameRuleExport.export_id).where(ClubNameRuleExport.rule_id == rule_id)
    )
    return set(rows)


def _year_export_ids(session: Session, year: int) -> Set[int]:
    return {
        export.id
        for export, _event in repository.list_exports_for_year(session, year)
    }


def replace_rider_rule_export_scope_for_year(
    session: Session,
    rule_id: int,
    year: int,
    export_ids: set[int] | list[int],
) -> None:
    year_exports = _year_export_ids(session, year)
    chosen = {int(eid) for eid in export_ids if int(eid) in year_exports}
    if year_exports:
        session.execute(
            delete(RiderNameRuleExport).where(
                RiderNameRuleExport.rule_id == rule_id,
                RiderNameRuleExport.export_id.in_(year_exports),
            )
        )
    for export_id in sorted(chosen):
        session.add(RiderNameRuleExport(rule_id=rule_id, export_id=export_id))
    session.flush()


def replace_club_rule_export_scope_for_year(
    session: Session,
    rule_id: int,
    year: int,
    export_ids: set[int] | list[int],
) -> None:
    year_exports = _year_export_ids(session, year)
    chosen = {int(eid) for eid in export_ids if int(eid) in year_exports}
    if year_exports:
        session.execute(
            delete(ClubNameRuleExport).where(
                ClubNameRuleExport.rule_id == rule_id,
                ClubNameRuleExport.export_id.in_(year_exports),
            )
        )
    for export_id in sorted(chosen):
        session.add(ClubNameRuleExport(rule_id=rule_id, export_id=export_id))
    session.flush()


def season_scope_export_ids(
    session: Session,
    year: int,
    *,
    pending_export_id: int | None = None,
) -> Set[int]:
    ids = ingested_export_ids_for_year(session, year)
    if pending_export_id is not None:
        ids.add(pending_export_id)
    return ids


def set_ingest_default_scope_for_rule(
    session: Session,
    *,
    kind: RuleKind,
    rule_id: int,
    year: int,
    pending_export_id: int | None = None,
) -> None:
    scope_ids = season_scope_export_ids(session, year, pending_export_id=pending_export_id)
    if kind == "rider":
        replace_rider_rule_export_scope_for_year(session, rule_id, year, scope_ids)
    else:
        replace_club_rule_export_scope_for_year(session, rule_id, year, scope_ids)


def build_stored_maps_for_export(session: Session, export_id: int):
    rules = load_rules(session)
    rider_scope = set(
        session.scalars(
            select(RiderNameRuleExport.rule_id).where(
                RiderNameRuleExport.export_id == export_id
            )
        )
    )
    club_scope = set(
        session.scalars(
            select(ClubNameRuleExport.rule_id).where(
                ClubNameRuleExport.export_id == export_id
            )
        )
    )
    filtered = LoadedRules(
        rider_rows=[row for row in rules.rider_rows if row.id in rider_scope],
        club_rows=[row for row in rules.club_rows if row.id in club_scope],
    )
    return build_stored_maps(filtered)


def backfill_rule_export_scopes(session: Session) -> tuple[int, int]:
    """Scope every existing rule to all ingested exports (every round)."""
    from app.events.data.models import Event

    years = list(session.scalars(select(Event.year).distinct().order_by(Event.year)))
    all_exports: set[int] = set()
    for year in years:
        all_exports |= ingested_export_ids_for_year(session, year)

    rider_links = 0
    club_links = 0

    for rule in session.scalars(select(RiderNameRule)).all():
        session.execute(delete(RiderNameRuleExport).where(RiderNameRuleExport.rule_id == rule.id))
        for export_id in sorted(all_exports):
            session.add(RiderNameRuleExport(rule_id=rule.id, export_id=export_id))
            rider_links += 1

    for rule in session.scalars(select(ClubNameRule)).all():
        session.execute(delete(ClubNameRuleExport).where(ClubNameRuleExport.rule_id == rule.id))
        for export_id in sorted(all_exports):
            session.add(ClubNameRuleExport(rule_id=rule.id, export_id=export_id))
            club_links += 1

    session.flush()
    return rider_links, club_links


def apply_ingest_scopes_for_touched_rules(
    session: Session,
    year: int,
    touched: Set[TouchedRule],
    *,
    pending_export_id: int | None = None,
) -> None:
    for kind, rule_id in touched:
        set_ingest_default_scope_for_rule(
            session,
            kind=kind,
            rule_id=rule_id,
            year=year,
            pending_export_id=pending_export_id,
        )


def sync_ingest_scopes_from_review(
    session: Session,
    year: int,
    *,
    touched: Set[TouchedRule],
    stored_suggestions: list[NameSuggestion],
    accepted_ids: set[str],
    pending_export_id: int | None = None,
) -> None:
    apply_ingest_scopes_for_touched_rules(
        session, year, touched, pending_export_id=pending_export_id
    )
    for item in stored_suggestions:
        if item.reason != "stored" or item.id not in accepted_ids:
            continue
        if item.kind == "rider":
            parts = [p.strip() for p in item.source.split(",", 1)]
            if len(parts) != 2:
                continue
            rule = session.scalar(
                select(RiderNameRule).where(
                    RiderNameRule.raw_last_name == normalize_name(parts[0]),
                    RiderNameRule.raw_first_name == normalize_first_name(parts[1]),
                    RiderNameRule.category == "",
                    RiderNameRule.event_id.is_(None),
                )
            )
            if rule is not None:
                set_ingest_default_scope_for_rule(
                    session,
                    kind="rider",
                    rule_id=rule.id,
                    year=year,
                    pending_export_id=pending_export_id,
                )
        else:
            rule = session.scalar(
                select(ClubNameRule).where(ClubNameRule.raw_name == item.source.strip())
            )
            if rule is not None:
                set_ingest_default_scope_for_rule(
                    session,
                    kind="club",
                    rule_id=rule.id,
                    year=year,
                    pending_export_id=pending_export_id,
                )