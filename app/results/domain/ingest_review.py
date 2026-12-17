"""Review-step helpers: CSV edits, diffs, confirmation validation."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from io import StringIO
from typing import Dict, List, Tuple

import pandas as pd

from app.participants.domain.name_normalisation import (
    LoadedRules,
    NameSuggestion,
    build_stored_maps_for_export_refresh,
    load_rules,
)
from app.participants.domain.rule_scope import build_stored_maps_for_export
from app.results.data import repository
from app.results.data.repository import INGEST_STATUS_INGESTED
from scripts.generate_standings_2025 import (
    normalize_first_name,
    normalize_name,
    resolve_canonical_name,
)

RiderKey = Tuple[str, str]


class ConfirmValidationError(Exception):
    def __init__(self, message: str, unacknowledged: List[NameSuggestion] | None = None) -> None:
        self.message = message
        self.unacknowledged = unacknowledged or []
        super().__init__(message)


def csv_text_diff(old: str, new: str) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile="previous",
            tofile="uploaded",
        )
    )


def apply_maps_to_csv(
    csv_text: str,
    rider_map: Dict[RiderKey, RiderKey],
    team_map: Dict[str, str],
) -> str:
    df = pd.read_csv(StringIO(csv_text))
    if "Last Name" not in df.columns:
        return csv_text
    changed = False
    for idx, row in df.iterrows():
        last = normalize_name(str(row.get("Last Name", "")))
        first = normalize_first_name(str(row.get("First Name", "")))
        if not last and not first:
            continue
        rider_key = (last, first)
        norm_key = (rider_key[0].upper(), rider_key[1].upper())
        if norm_key in {(k[0].upper(), k[1].upper()) for k in rider_map}:
            for raw, canon in rider_map.items():
                if raw[0].upper() == last.upper() and raw[1].upper() == first.upper():
                    rider_key = raw
                    break
        if rider_key in rider_map:
            canon = resolve_canonical_name(rider_key, rider_map)
            if df.at[idx, "Last Name"] != canon[0] or df.at[idx, "First Name"] != canon[1]:
                df.at[idx, "Last Name"] = canon[0]
                df.at[idx, "First Name"] = canon[1]
                changed = True
        if "Team" in df.columns and pd.notna(row.get("Team")):
            team = str(row["Team"]).strip()
            if team:
                map_key = team
                if team not in team_map:
                    for raw, _canon in team_map.items():
                        if raw.upper() == team.upper():
                            map_key = raw
                            break
                new_team = resolve_canonical_name(map_key, team_map)
                if new_team != team:
                    df.at[idx, "Team"] = new_team
                    changed = True
    if not changed:
        return csv_text
    buf = StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()


@dataclass
class ExportNameRows:
    """Parsed names from one export for validation."""

    riders: List[RiderKey]
    teams: List[str]


def names_in_csv(csv_text: str) -> ExportNameRows:
    df = pd.read_csv(StringIO(csv_text))
    riders: List[RiderKey] = []
    teams: List[str] = []
    for _, row in df.iterrows():
        last = normalize_name(str(row.get("Last Name", "")))
        first = normalize_first_name(str(row.get("First Name", "")))
        if last or first:
            riders.append((last, first))
        if "Team" in df.columns and pd.notna(row.get("Team")):
            team = str(row["Team"]).strip()
            if team:
                teams.append(team)
    return ExportNameRows(riders=riders, teams=teams)


def _csv_reflects_suggestion(
    csv_text: str,
    suggestion: NameSuggestion,
    *,
    reverse: bool = False,
) -> bool:
    from app.participants.domain.name_normalisation import rule_pair_for_suggestion

    names = names_in_csv(csv_text)
    pair = rule_pair_for_suggestion(suggestion, reverse=reverse)
    if pair is None:
        return False
    if suggestion.kind == "rider":
        raw_key, canon_key = pair
        has_canon = canon_key in names.riders or any(
            r[0].upper() == canon_key[0].upper() and r[1].upper() == canon_key[1].upper()
            for r in names.riders
        )
        still_raw = raw_key in names.riders or any(
            r[0].upper() == raw_key[0].upper() and r[1].upper() == raw_key[1].upper()
            for r in names.riders
        )
        return has_canon and not still_raw
    raw_name, canon_name = pair
    teams_upper = {t.upper() for t in names.teams}
    has_canon = any(t.upper() == canon_name.upper() for t in names.teams)
    still_raw = raw_name.upper() in teams_upper
    return has_canon and not still_raw


def rewrite_season_export_csvs(
    session,
    year: int,
    *,
    pending_export_id: int | None = None,
    stored_suggestions: List[NameSuggestion] | None = None,
    accepted_ids: set[str] | None = None,
    reverse_ids: set[str] | None = None,
) -> int:
    """Apply per-export scoped name maps to ingested exports (+ pending confirm file)."""
    rules: LoadedRules | None = None
    if stored_suggestions is not None:
        rules = load_rules(session)
        accepted_ids = accepted_ids or set()
        reverse_ids = reverse_ids or set()
    updated_count = 0
    for export, _event in repository.list_exports_for_year(session, year):
        include = export.ingest_status == INGEST_STATUS_INGESTED
        if not include and pending_export_id is not None and export.id == pending_export_id:
            include = True
        if not include:
            continue
        if rules is not None:
            rider_map, team_map = build_stored_maps_for_export_refresh(
                session,
                export.id,
                rules,
                stored_suggestions,
                accepted_ids,
                reverse_ids,
            )
        else:
            rider_map, team_map = build_stored_maps_for_export(session, export.id)
        before = export.csv_text
        after = apply_maps_to_csv(before, rider_map, team_map)
        repository.record_csv_version(session, export, after)
        if after != before:
            updated_count += 1
    return updated_count


def validate_confirm(
    csv_text: str,
    new_suggestions: List[NameSuggestion],
    accepted_ids: set[str],
    ignored_ids: set[str],
    reverse_ids: set[str] | None = None,
) -> None:
    """Reject when pending suggestions are neither applied in CSV nor explicitly ignored."""
    reverse_ids = reverse_ids or set()
    pending = [s for s in new_suggestions if s.reason != "stored"]
    unacked: List[NameSuggestion] = []
    for suggestion in pending:
        if suggestion.id in ignored_ids:
            continue
        if suggestion.id in accepted_ids:
            continue
        reverse = suggestion.id in reverse_ids
        if _csv_reflects_suggestion(csv_text, suggestion, reverse=reverse):
            continue
        unacked.append(suggestion)
    if unacked:
        raise ConfirmValidationError(
            "Some suggested name changes were not applied or marked as intentionally ignored.",
            unacked,
        )