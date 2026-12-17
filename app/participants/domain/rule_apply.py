"""Selective round apply for admin name rules (preview → rebuild from v1 → standings)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from io import StringIO
from typing import List, Literal, Optional, Set

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.participants.data.models import ClubNameRule, RiderNameRule
from app.participants.domain.rule_scope import (
    build_stored_maps_for_export,
    export_ids_in_scope_for_club_rule,
    export_ids_in_scope_for_rider_rule,
    replace_club_rule_export_scope_for_year,
    replace_rider_rule_export_scope_for_year,
)
from app.participants.domain.normalisation_reason import parse_normalisation_reason
from app.results.data import repository
from app.results.data.models import ResultExport
from app.results.data.repository import INGEST_STATUS_INGESTED
from app.results.domain.export_link_label import export_link_label
from app.results.domain.ingest_review import apply_maps_to_csv, names_in_csv
from app.results.domain.season_refresh import SeasonRefreshError, season_has_ingested_exports
from app.standings.domain.refresh_from_exports import refresh_season_from_exports
from scripts.generate_standings_2025 import normalize_first_name, normalize_name

ADMIN_RULE_SOURCE = "admin-name-rules"

ApplyIntent = Literal["create", "toggle"]


@dataclass
class RuleApplyExportRow:
    export_id: int
    link_label: str
    filename: str
    teams: List[str]
    matches_raw: bool
    matches_canon: bool
    in_scope: bool = True

    @property
    def teams_display(self) -> str:
        return ", ".join(self.teams) if self.teams else "—"


@dataclass
class RiderRuleDraft:
    raw_last_name: str
    raw_first_name: str
    canonical_last_name: str
    canonical_first_name: str
    reason: str | None = None


@dataclass
class ClubRuleDraft:
    raw_name: str
    canonical_name: str


@dataclass
class ApplyRuleResult:
    exports_updated: int
    export_ids_requested: int


def _baseline_csv_text(session: Session, export: ResultExport) -> str:
    v1 = repository.get_csv_version(session, export.id, 1)
    if v1 is not None:
        return v1.csv_text
    return export.csv_text


def _rider_keys_match(
    last: str,
    first: str,
    *,
    target_last: str,
    target_first: str,
) -> bool:
    return last.upper() == target_last.upper() and first.upper() == target_first.upper()


def _teams_for_rider_matches(
    csv_text: str,
    *,
    raw_last: str,
    raw_first: str,
    canon_last: str,
    canon_first: str,
) -> tuple[bool, bool, list[str]]:
    df = pd.read_csv(StringIO(csv_text))
    matches_raw = False
    matches_canon = False
    teams: list[str] = []
    if "Last Name" not in df.columns:
        return matches_raw, matches_canon, teams
    for _, row in df.iterrows():
        last = normalize_name(str(row.get("Last Name", "")))
        first = normalize_first_name(str(row.get("First Name", "")))
        if not last and not first:
            continue
        row_matches_raw = _rider_keys_match(
            last, first, target_last=raw_last, target_first=raw_first
        )
        row_matches_canon = _rider_keys_match(
            last, first, target_last=canon_last, target_first=canon_first
        )
        if row_matches_raw:
            matches_raw = True
        if row_matches_canon:
            matches_canon = True
        if row_matches_raw or row_matches_canon:
            if "Team" in df.columns and pd.notna(row.get("Team")):
                team = str(row["Team"]).strip()
                if team and team not in teams:
                    teams.append(team)
    return matches_raw, matches_canon, teams


def _clubs_for_team_matches(
    csv_text: str,
    *,
    raw_name: str,
    canonical_name: str,
) -> tuple[bool, bool, list[str]]:
    names = names_in_csv(csv_text)
    raw_stripped = raw_name.strip()
    canon_stripped = canonical_name.strip()
    matches_raw = any(
        t == raw_stripped or t.upper() == raw_stripped.upper() for t in names.teams
    )
    matches_canon = any(
        t == canon_stripped or t.upper() == canon_stripped.upper() for t in names.teams
    )
    teams: list[str] = []
    for team in names.teams:
        if team == raw_stripped or team.upper() == raw_stripped.upper():
            if team not in teams:
                teams.append(team)
        elif team == canon_stripped or team.upper() == canon_stripped.upper():
            if team not in teams:
                teams.append(team)
    return matches_raw, matches_canon, teams


def list_exports_for_rider_rule_apply(
    session: Session,
    year: int,
    *,
    raw_last_name: str,
    raw_first_name: str,
    canonical_last_name: str,
    canonical_first_name: str,
) -> List[RuleApplyExportRow]:
    raw_last = normalize_name(raw_last_name)
    raw_first = normalize_first_name(raw_first_name)
    canon_last = normalize_name(canonical_last_name)
    canon_first = normalize_first_name(canonical_first_name)
    out: List[RuleApplyExportRow] = []
    for export, event in repository.list_exports_for_year(session, year):
        if export.ingest_status != INGEST_STATUS_INGESTED:
            continue
        csv_text = _baseline_csv_text(session, export)
        matches_raw, matches_canon, teams = _teams_for_rider_matches(
            csv_text,
            raw_last=raw_last,
            raw_first=raw_first,
            canon_last=canon_last,
            canon_first=canon_first,
        )
        if not matches_raw and not matches_canon:
            continue
        out.append(
            RuleApplyExportRow(
                export_id=export.id,
                link_label=export_link_label(event, export.filename),
                filename=export.filename,
                teams=teams,
                matches_raw=matches_raw,
                matches_canon=matches_canon,
            )
        )
    return sorted(out, key=lambda row: row.link_label)


def list_exports_for_club_rule_apply(
    session: Session,
    year: int,
    *,
    raw_name: str,
    canonical_name: str,
) -> List[RuleApplyExportRow]:
    raw = raw_name.strip()
    canon = canonical_name.strip()
    out: List[RuleApplyExportRow] = []
    for export, event in repository.list_exports_for_year(session, year):
        if export.ingest_status != INGEST_STATUS_INGESTED:
            continue
        csv_text = _baseline_csv_text(session, export)
        matches_raw, matches_canon, teams = _clubs_for_team_matches(
            csv_text, raw_name=raw, canonical_name=canon
        )
        if not matches_raw and not matches_canon:
            continue
        out.append(
            RuleApplyExportRow(
                export_id=export.id,
                link_label=export_link_label(event, export.filename),
                filename=export.filename,
                teams=teams,
                matches_raw=matches_raw,
                matches_canon=matches_canon,
            )
        )
    return sorted(out, key=lambda row: row.link_label)


def list_exports_for_rider_rule(
    session: Session,
    year: int,
    rule: RiderNameRule,
) -> List[RuleApplyExportRow]:
    return list_exports_for_rider_rule_apply(
        session,
        year,
        raw_last_name=rule.raw_last_name,
        raw_first_name=rule.raw_first_name,
        canonical_last_name=rule.canonical_last_name,
        canonical_first_name=rule.canonical_first_name,
    )


def list_exports_for_club_rule(
    session: Session,
    year: int,
    rule: ClubNameRule,
) -> List[RuleApplyExportRow]:
    return list_exports_for_club_rule_apply(
        session,
        year,
        raw_name=rule.raw_name,
        canonical_name=rule.canonical_name,
    )


def ingested_export_ids_for_year(session: Session, year: int) -> Set[int]:
    ids: set[int] = set()
    for export, _event in repository.list_exports_for_year(session, year):
        if export.ingest_status == INGEST_STATUS_INGESTED:
            ids.add(export.id)
    return ids


def filter_valid_export_ids(
    session: Session,
    year: int,
    export_ids: list[int] | set[int],
) -> list[int]:
    allowed = ingested_export_ids_for_year(session, year)
    return sorted({int(eid) for eid in export_ids if int(eid) in allowed})


def require_overwrite_for_selected_exports(
    session: Session,
    year: int,
    export_ids: list[int],
    confirm_overwrite: str | None,
) -> None:
    if export_ids and season_has_ingested_exports(session, year) and confirm_overwrite != "yes":
        raise SeasonRefreshError(
            "Check the box to confirm overwriting standings for this season."
        )


def rebuild_selected_exports_from_v1(
    session: Session,
    year: int,
    export_ids: list[int],
) -> int:
    if not export_ids:
        return 0
    allowed = set(filter_valid_export_ids(session, year, export_ids))
    updated = 0
    for export, _event in repository.list_exports_for_year(session, year):
        if export.id not in allowed:
            continue
        baseline = _baseline_csv_text(session, export)
        rider_map, team_map = build_stored_maps_for_export(session, export.id)
        after = apply_maps_to_csv(baseline, rider_map, team_map)
        if after != export.csv_text:
            repository.record_csv_version(session, export, after)
            updated += 1
    return updated


def mark_apply_rows_from_stored_scope(
    session: Session,
    *,
    kind: Literal["rider", "club"],
    rule_id: int | None,
    rows: List[RuleApplyExportRow],
) -> List[RuleApplyExportRow]:
    if rule_id is None:
        return rows
    if kind == "rider":
        scoped = export_ids_in_scope_for_rider_rule(session, rule_id)
    else:
        scoped = export_ids_in_scope_for_club_rule(session, rule_id)
    return [replace(row, in_scope=row.export_id in scoped) for row in rows]


def persist_rule_export_scope_for_year(
    session: Session,
    *,
    kind: Literal["rider", "club"],
    rule_id: int,
    year: int,
    export_ids: list[int],
) -> None:
    if kind == "rider":
        replace_rider_rule_export_scope_for_year(session, rule_id, year, export_ids)
    else:
        replace_club_rule_export_scope_for_year(session, rule_id, year, export_ids)


def apply_rule_change(
    session: Session,
    year: int,
    export_ids: list[int],
    *,
    confirm_overwrite: str | None,
) -> ApplyRuleResult:
    valid_ids = filter_valid_export_ids(session, year, export_ids)
    require_overwrite_for_selected_exports(session, year, valid_ids, confirm_overwrite)
    exports_updated = rebuild_selected_exports_from_v1(session, year, valid_ids)
    if valid_ids:
        refresh_season_from_exports(
            session,
            year,
            stored_rider_rules={},
            stored_team_rules={},
        )
    return ApplyRuleResult(
        exports_updated=exports_updated,
        export_ids_requested=len(valid_ids),
    )


def create_or_update_rider_rule(
    session: Session,
    *,
    raw_last_name: str,
    raw_first_name: str,
    canonical_last_name: str,
    canonical_first_name: str,
    reason: str | None = None,
    is_active: bool = True,
) -> RiderNameRule:
    raw_last = normalize_name(raw_last_name)
    raw_first = normalize_first_name(raw_first_name)
    canon_last = normalize_name(canonical_last_name)
    canon_first = normalize_first_name(canonical_first_name)
    existing = session.scalar(
        select(RiderNameRule).where(
            RiderNameRule.raw_last_name == raw_last,
            RiderNameRule.raw_first_name == raw_first,
            RiderNameRule.category == "",
            RiderNameRule.event_id.is_(None),
        )
    )
    parsed = parse_normalisation_reason(reason)
    reason_clean = parsed.value if parsed else None
    if existing:
        existing.canonical_last_name = canon_last
        existing.canonical_first_name = canon_first
        existing.source = ADMIN_RULE_SOURCE
        existing.reason = reason_clean
        existing.is_active = is_active
        existing.deactivated_at = None if is_active else datetime.utcnow()
        session.flush()
        return existing
    row = RiderNameRule(
        raw_last_name=raw_last,
        raw_first_name=raw_first,
        canonical_last_name=canon_last,
        canonical_first_name=canon_first,
        category="",
        source=ADMIN_RULE_SOURCE,
        reason=reason_clean,
        is_active=is_active,
    )
    session.add(row)
    session.flush()
    return row


def create_or_update_club_rule(
    session: Session,
    *,
    raw_name: str,
    canonical_name: str,
    is_active: bool = True,
) -> ClubNameRule:
    raw = raw_name.strip()
    canon = canonical_name.strip()
    existing = session.scalar(select(ClubNameRule).where(ClubNameRule.raw_name == raw))
    if existing:
        existing.canonical_name = canon
        existing.source = ADMIN_RULE_SOURCE
        existing.is_active = is_active
        existing.deactivated_at = None if is_active else datetime.utcnow()
        session.flush()
        return existing
    row = ClubNameRule(
        raw_name=raw,
        canonical_name=canon,
        source=ADMIN_RULE_SOURCE,
        is_active=is_active,
    )
    session.add(row)
    session.flush()
    return row


def set_rider_rule_active(session: Session, rule_id: int, is_active: bool) -> RiderNameRule | None:
    rule = session.get(RiderNameRule, rule_id)
    if rule is None:
        return None
    rule.is_active = is_active
    rule.deactivated_at = None if is_active else datetime.utcnow()
    session.flush()
    return rule


def set_rider_rule_reason(
    session: Session, rule_id: int, reason: str | None
) -> RiderNameRule | None:
    rule = session.get(RiderNameRule, rule_id)
    if rule is None:
        return None
    parsed = parse_normalisation_reason(reason)
    if parsed is None:
        return None
    rule.reason = parsed.value
    session.flush()
    return rule


def set_club_rule_active(session: Session, rule_id: int, is_active: bool) -> ClubNameRule | None:
    rule = session.get(ClubNameRule, rule_id)
    if rule is None:
        return None
    rule.is_active = is_active
    rule.deactivated_at = None if is_active else datetime.utcnow()
    session.flush()
    return rule


def preview_action_label(
    *,
    kind: Literal["rider", "club"],
    intent: ApplyIntent,
    raw_display: str,
    canonical_display: str,
    intended_active: bool | None,
) -> str:
    if intent == "create":
        return f"Add merge: {raw_display} → {canonical_display}"
    if intended_active:
        return f"Turn rule on: {raw_display} → {canonical_display}"
    return f"Turn rule off: {raw_display} → {canonical_display}"