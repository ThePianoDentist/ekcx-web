"""Admin views and mutations for cross-season name rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from io import StringIO
from typing import List, Literal, Optional

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.participants.data.models import ClubNameRule, RiderNameRule
from app.results.data import repository
from app.results.data.repository import INGEST_STATUS_INGESTED
from app.results.domain.export_link_label import export_link_label
from app.results.domain.ingest_review import names_in_csv
from scripts.generate_standings_2025 import normalize_first_name, normalize_name

ActiveFilter = Literal["all", "active", "inactive"]
RuleKind = Literal["rider", "club"]
RulesListKind = Literal["rider", "club"] | None


@dataclass
class RuleListRow:
    id: int
    kind: RuleKind
    source: str
    target: str
    source_label: str
    reason: str | None
    is_active: bool
    created_at: datetime
    deactivated_at: Optional[datetime]
    touching_exports: List["ExportTouchRow"]


@dataclass
class ExportTouchRow:
    export_id: int
    link_label: str
    filename: str


@dataclass
class CsvEditRow:
    index: int
    position: str
    last_name: str
    first_name: str
    team: str
    name_note: Optional[str]


def _rider_rule_is_identity_noop(rule: RiderNameRule) -> bool:
    """Raw spelling equals canonical; not applied by build_stored_maps."""
    raw_last = normalize_name(rule.raw_last_name)
    raw_first = normalize_first_name(rule.raw_first_name)
    canon_last = normalize_name(rule.canonical_last_name)
    canon_first = normalize_first_name(rule.canonical_first_name)
    return raw_last.upper() == canon_last.upper() and raw_first.upper() == canon_first.upper()


def _rider_rule_appears_in_csv(rule: RiderNameRule, names) -> bool:
    """Raw or canonical rider spelling present in this export's CSV."""
    raw_last = normalize_name(rule.raw_last_name)
    raw_first = normalize_first_name(rule.raw_first_name)
    canon_last = normalize_name(rule.canonical_last_name)
    canon_first = normalize_first_name(rule.canonical_first_name)
    for last, first in names.riders:
        key = (last.upper(), first.upper())
        if key == (raw_last.upper(), raw_first.upper()) or key == (
            canon_last.upper(),
            canon_first.upper(),
        ):
            return True
    return False


def _club_rule_appears_in_csv(rule: ClubNameRule, names) -> bool:
    raw = rule.raw_name.strip()
    canon = rule.canonical_name.strip()
    for team in names.teams:
        if team == raw or team.upper() == raw.upper():
            return True
        if team == canon or team.upper() == canon.upper():
            return True
    return False


def exports_touched_by_rider_rule(
    session: Session,
    year: int,
    rule: RiderNameRule,
) -> List[ExportTouchRow]:
    out: List[ExportTouchRow] = []
    for export, event in repository.list_exports_for_year(session, year):
        if export.ingest_status != INGEST_STATUS_INGESTED:
            continue
        names = names_in_csv(export.csv_text)
        if not _rider_rule_appears_in_csv(rule, names):
            continue
        out.append(
            ExportTouchRow(
                export_id=export.id,
                link_label=export_link_label(event, export.filename),
                filename=export.filename,
            )
        )
    return sorted(out, key=lambda row: row.link_label)


def exports_touched_by_club_rule(
    session: Session,
    year: int,
    rule: ClubNameRule,
) -> List[ExportTouchRow]:
    out: List[ExportTouchRow] = []
    for export, event in repository.list_exports_for_year(session, year):
        if export.ingest_status != INGEST_STATUS_INGESTED:
            continue
        names = names_in_csv(export.csv_text)
        if not _club_rule_appears_in_csv(rule, names):
            continue
        out.append(
            ExportTouchRow(
                export_id=export.id,
                link_label=export_link_label(event, export.filename),
                filename=export.filename,
            )
        )
    return sorted(out, key=lambda row: row.link_label)


def list_rules(
    session: Session,
    year: int,
    *,
    active_filter: ActiveFilter = "all",
    kind: RulesListKind = None,
) -> List[RuleListRow]:
    riders = list(session.scalars(select(RiderNameRule)).all())
    clubs = list(session.scalars(select(ClubNameRule)).all())
    rows: List[RuleListRow] = []

    if kind == "club":
        riders = []
    elif kind == "rider":
        clubs = []

    for rule in riders:
        if _rider_rule_is_identity_noop(rule):
            continue
        if active_filter == "active" and not rule.is_active:
            continue
        if active_filter == "inactive" and rule.is_active:
            continue
        rows.append(
            RuleListRow(
                id=rule.id,
                kind="rider",
                source=f"{rule.raw_last_name}, {rule.raw_first_name}",
                target=f"{rule.canonical_last_name}, {rule.canonical_first_name}",
                source_label=rule.source,
                reason=rule.reason,
                is_active=rule.is_active,
                created_at=rule.created_at,
                deactivated_at=rule.deactivated_at,
                touching_exports=exports_touched_by_rider_rule(session, year, rule),
            )
        )

    for rule in clubs:
        if active_filter == "active" and not rule.is_active:
            continue
        if active_filter == "inactive" and rule.is_active:
            continue
        rows.append(
            RuleListRow(
                id=rule.id,
                kind="club",
                source=rule.raw_name,
                target=rule.canonical_name,
                source_label=rule.source,
                reason=None,
                is_active=rule.is_active,
                created_at=rule.created_at,
                deactivated_at=rule.deactivated_at,
                touching_exports=exports_touched_by_club_rule(session, year, rule),
            )
        )

    rows.sort(key=lambda row: (row.created_at, row.source.lower()))
    return rows


def toggle_rider_rule(session: Session, rule_id: int) -> RiderNameRule | None:
    rule = session.get(RiderNameRule, rule_id)
    if rule is None:
        return None
    rule.is_active = not rule.is_active
    rule.deactivated_at = None if rule.is_active else datetime.utcnow()
    session.flush()
    return rule


def toggle_club_rule(session: Session, rule_id: int) -> ClubNameRule | None:
    rule = session.get(ClubNameRule, rule_id)
    if rule is None:
        return None
    rule.is_active = not rule.is_active
    rule.deactivated_at = None if rule.is_active else datetime.utcnow()
    session.flush()
    return rule


def apply_row_edits_to_csv(csv_text: str, edits: dict[int, tuple[str, str, str]]) -> str:
    """Apply Last Name, First Name, Team edits keyed by dataframe row index."""
    if not edits:
        return csv_text
    df = pd.read_csv(StringIO(csv_text))
    changed = False
    for idx, (last, first, team) in edits.items():
        if idx not in df.index:
            continue
        if "Last Name" in df.columns and str(df.at[idx, "Last Name"]) != last:
            df.at[idx, "Last Name"] = last
            changed = True
        if "First Name" in df.columns and str(df.at[idx, "First Name"]) != first:
            df.at[idx, "First Name"] = first
            changed = True
        if "Team" in df.columns and team is not None and str(df.at[idx, "Team"]) != team:
            df.at[idx, "Team"] = team
            changed = True
    if not changed:
        return csv_text
    buf = StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()


def _row_name_note(
    rules: tuple[list[RiderNameRule], list[ClubNameRule]],
    last: str,
    first: str,
    team: str,
) -> Optional[str]:
    rider_rows, club_rows = rules
    norm_last = normalize_name(last)
    norm_first = normalize_first_name(first)
    for row in rider_rows:
        if row.is_active is False:
            continue
        raw = (normalize_name(row.raw_last_name), normalize_first_name(row.raw_first_name))
        canon = (
            normalize_name(row.canonical_last_name),
            normalize_first_name(row.canonical_first_name),
        )
        key = (norm_last, norm_first)
        if key == raw or key == canon:
            return f"Rider rule: {row.raw_last_name}, {row.raw_first_name} → {row.canonical_last_name}, {row.canonical_first_name}"
    if team:
        for row in club_rows:
            if row.is_active is False:
                continue
            if team == row.raw_name or team == row.canonical_name:
                return f"Club rule: {row.raw_name} → {row.canonical_name}"
    return None


def csv_rows_for_edit(
    session: Session,
    csv_text: str,
) -> List[CsvEditRow]:
    df = pd.read_csv(StringIO(csv_text))
    riders = list(session.scalars(select(RiderNameRule)).all())
    clubs = list(session.scalars(select(ClubNameRule)).all())
    rows: List[CsvEditRow] = []
    for idx, row in df.iterrows():
        last = str(row.get("Last Name", "")) if pd.notna(row.get("Last Name")) else ""
        first = str(row.get("First Name", "")) if pd.notna(row.get("First Name")) else ""
        team = str(row.get("Team", "")).strip() if "Team" in df.columns and pd.notna(row.get("Team")) else ""
        pos = row.get("Pos", "")
        position = "" if pd.isna(pos) else str(pos)
        note = _row_name_note((riders, clubs), last, first, team)
        rows.append(
            CsvEditRow(
                index=int(idx),
                position=position,
                last_name=last,
                first_name=first,
                team=team,
                name_note=note,
            )
        )
    return rows


def parse_row_edit_form(form_items: list[tuple[str, str]]) -> dict[int, tuple[str, str, str]]:
    """Parse row_{index}_last / _first / _team fields from a form post."""
    by_index: dict[int, dict[str, str]] = {}
    for key, value in form_items:
        if not key.startswith("row_"):
            continue
        parts = key.split("_", 2)
        if len(parts) != 3:
            continue
        try:
            index = int(parts[1])
        except ValueError:
            continue
        field = parts[2]
        if field not in ("last", "first", "team"):
            continue
        by_index.setdefault(index, {})[field] = value
    edits: dict[int, tuple[str, str, str]] = {}
    for index, fields in by_index.items():
        edits[index] = (
            fields.get("last", ""),
            fields.get("first", ""),
            fields.get("team", ""),
        )
    return edits