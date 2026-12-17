"""Load and apply cross-season rider/club name rules; build ingest suggestions."""

from __future__ import annotations

import copy
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.participants.data.models import ClubNameRule, RiderNameRule
from app.participants.domain.normalisation_reason import infer_rider_normalisation_reason
from scripts.generate_standings_2025 import (
    choose_team_target,
    normalize_first_name,
    normalize_name,
    normalize_rider_and_team_names,
    resolve_canonical_name,
)

RiderKey = Tuple[str, str]
TouchedRule = Tuple[Literal["rider", "club"], int]


def _apply_inferred_reason(
    rule: RiderNameRule,
    raw: RiderKey,
    canon: RiderKey,
) -> None:
    inferred = infer_rider_normalisation_reason(raw[0], raw[1], canon[0], canon[1])
    rule.reason = inferred.value if inferred is not None else None


@dataclass
class LoadedRules:
    rider_rows: List[RiderNameRule] = field(default_factory=list)
    club_rows: List[ClubNameRule] = field(default_factory=list)


@dataclass
class NameSuggestion:
    """A proposed merge not yet stored as a rule."""

    id: str
    kind: Literal["rider", "team"]
    reason: Literal["case", "similarity", "stored"]
    source: str
    target: str
    rounds: List[str]
    clubs: List[str] = field(default_factory=list)


def load_rules(session: Session) -> LoadedRules:
    riders = list(session.scalars(select(RiderNameRule)).all())
    clubs = list(session.scalars(select(ClubNameRule)).all())
    return LoadedRules(rider_rows=riders, club_rows=clubs)


def build_stored_maps(rules: LoadedRules) -> Tuple[Dict[RiderKey, RiderKey], Dict[str, str]]:
    rider: Dict[RiderKey, RiderKey] = {}
    for row in rules.rider_rows:
        if row.is_active is False:
            continue
        raw_key = (normalize_name(row.raw_last_name), normalize_first_name(row.raw_first_name))
        canon = (
            normalize_name(row.canonical_last_name),
            normalize_first_name(row.canonical_first_name),
        )
        if raw_key != canon:
            rider[raw_key] = canon
    club: Dict[str, str] = {
        row.raw_name: row.canonical_name for row in rules.club_rows if row.is_active is not False
    }
    return rider, club


def rule_pair_for_suggestion(
    item: NameSuggestion,
    *,
    reverse: bool = False,
) -> Tuple[RiderKey, RiderKey] | Tuple[str, str] | None:
    """Raw variant → canonical spelling for one suggestion (optionally reversed)."""
    if item.kind == "rider":
        parts_s = [p.strip() for p in item.source.split(",", 1)]
        parts_t = [p.strip() for p in item.target.split(",", 1)]
        if len(parts_s) != 2 or len(parts_t) != 2:
            return None
        raw: RiderKey = (parts_s[0], parts_s[1])
        canon: RiderKey = (parts_t[0], parts_t[1])
        if reverse:
            raw, canon = canon, raw
        return raw, canon
    if reverse:
        return item.target, item.source
    return item.source, item.target


def build_stored_maps_for_refresh(
    rules: LoadedRules,
    stored_suggestions: List[NameSuggestion],
    accepted_ids: set[str],
    reverse_ids: set[str] | None = None,
) -> Tuple[Dict[RiderKey, RiderKey], Dict[str, str]]:
    """Cross-season rules for rebuild; unchecked stored rows on review are not applied."""
    reverse_ids = reverse_ids or set()
    rider, team = build_stored_maps(rules)
    for item in stored_suggestions:
        if item.reason != "stored":
            continue
        if item.id not in accepted_ids:
            if item.kind == "rider":
                parts = [p.strip() for p in item.source.split(",", 1)]
                if len(parts) != 2:
                    continue
                raw = (normalize_name(parts[0]), normalize_first_name(parts[1]))
                for key in list(rider):
                    if key[0].upper() == raw[0].upper() and key[1].upper() == raw[1].upper():
                        rider.pop(key, None)
            elif item.source in team:
                team.pop(item.source, None)
            continue
        if item.id not in reverse_ids:
            continue
        pair = rule_pair_for_suggestion(item, reverse=True)
        if pair is None:
            continue
        if item.kind == "rider":
            raw_key, canon_key = pair
            forward_parts = [p.strip() for p in item.source.split(",", 1)]
            if len(forward_parts) == 2:
                forward_raw = (
                    normalize_name(forward_parts[0]),
                    normalize_first_name(forward_parts[1]),
                )
                for key in list(rider):
                    if (
                        key[0].upper() == forward_raw[0].upper()
                        and key[1].upper() == forward_raw[1].upper()
                    ):
                        rider.pop(key, None)
            rider[raw_key] = canon_key
        else:
            raw_name, canon_name = pair
            if item.source in team:
                team.pop(item.source, None)
            team[raw_name] = canon_name
    return rider, team


def build_stored_maps_for_export_refresh(
    session: Session,
    export_id: int,
    rules: LoadedRules,
    stored_suggestions: List[NameSuggestion],
    accepted_ids: set[str],
    reverse_ids: set[str] | None = None,
) -> Tuple[Dict[RiderKey, RiderKey], Dict[str, str]]:
    from app.participants.domain.rule_scope import build_stored_maps_for_export

    reverse_ids = reverse_ids or set()
    rider, team = build_stored_maps_for_export(session, export_id)
    for item in stored_suggestions:
        if item.reason != "stored":
            continue
        if item.id not in accepted_ids:
            if item.kind == "rider":
                parts = [p.strip() for p in item.source.split(",", 1)]
                if len(parts) != 2:
                    continue
                raw = (normalize_name(parts[0]), normalize_first_name(parts[1]))
                for key in list(rider):
                    if key[0].upper() == raw[0].upper() and key[1].upper() == raw[1].upper():
                        rider.pop(key, None)
            elif item.source in team:
                team.pop(item.source, None)
            continue
        if item.id not in reverse_ids:
            continue
        pair = rule_pair_for_suggestion(item, reverse=True)
        if pair is None:
            continue
        if item.kind == "rider":
            raw_key, canon_key = pair
            forward_parts = [p.strip() for p in item.source.split(",", 1)]
            if len(forward_parts) == 2:
                forward_raw = (
                    normalize_name(forward_parts[0]),
                    normalize_first_name(forward_parts[1]),
                )
                for key in list(rider):
                    if (
                        key[0].upper() == forward_raw[0].upper()
                        and key[1].upper() == forward_raw[1].upper()
                    ):
                        rider.pop(key, None)
            rider[raw_key] = canon_key
        else:
            raw_name, canon_name = pair
            if item.source in team:
                team.pop(item.source, None)
            team[raw_name] = canon_name
    return rider, team


def _rider_context(
    all_results: Dict[str, Dict[str, List[dict]]],
    rider: RiderKey,
) -> Tuple[List[str], List[str]]:
    rounds: set[str] = set()
    club_rounds: dict[str, set[str]] = defaultdict(set)
    for rounds_map in all_results.values():
        for round_num, rows in rounds_map.items():
            for row in rows:
                key = (row["last_name"], row["first_name"])
                if key == rider or (
                    key[0].upper() == rider[0].upper() and key[1].upper() == rider[1].upper()
                ):
                    rounds.add(round_num)
                    team = row.get("team")
                    if team:
                        club_rounds[team].add(round_num)
    clubs = [
        f"{name} ({', '.join(sorted(rs, key=int))})"
        for name, rs in sorted(club_rounds.items(), key=lambda item: item[0].lower())
    ]
    return sorted(rounds, key=int), clubs


def _team_context(all_results: Dict[str, Dict[str, List[dict]]], team: str) -> List[str]:
    rounds: set[str] = set()
    team_upper = team.upper()
    for rounds_map in all_results.values():
        for round_num, rows in rounds_map.items():
            for row in rows:
                value = row.get("team")
                if value and str(value).upper() == team_upper:
                    rounds.add(round_num)
    return sorted(rounds, key=int)


def _team_counts(all_results: Dict[str, Dict[str, List[dict]]]) -> Dict[str, int]:
    counts: Dict[str, int] = defaultdict(int)
    for rounds_map in all_results.values():
        for rows in rounds_map.values():
            for row in rows:
                team = row.get("team")
                if team:
                    counts[str(team)] += 1
    return counts


def _dedupe_team_suggestions(
    items: List[NameSuggestion],
    *,
    team_counts: Dict[str, int] | None = None,
) -> List[NameSuggestion]:
    """One review row per case-insensitive team merge (variant → canonical)."""
    team_counts = team_counts or {}
    riders_and_other = [i for i in items if i.kind != "team"]
    by_key: Dict[Tuple[str, str], NameSuggestion] = {}
    for item in items:
        if item.kind != "team":
            continue
        key = (item.source.upper(), item.target.upper())
        if key not in by_key:
            by_key[key] = item
            continue
        existing = by_key[key]
        source = choose_team_target(item.source, existing.source, team_counts)
        merged_rounds = sorted(set(existing.rounds) | set(item.rounds), key=int)
        by_key[key] = NameSuggestion(
            id=f"new-team:{source}" if item.reason != "stored" else existing.id,
            kind="team",
            reason=existing.reason,
            source=source,
            target=existing.target,
            rounds=merged_rounds,
            clubs=existing.clubs,
        )
    return riders_and_other + list(by_key.values())


def compute_normalisation_maps(
    all_results: Dict[str, Dict[str, List[dict]]],
    *,
    merge_similar: bool,
    stored_rider: Dict[RiderKey, RiderKey],
    stored_team: Dict[str, str],
) -> Tuple[Dict[RiderKey, RiderKey], Dict[str, str]]:
    working = copy.deepcopy(all_results)
    return normalize_rider_and_team_names(
        working,
        merge_similar=merge_similar,
        apply_to_results=False,
        stored_rider_rules=stored_rider,
        stored_team_rules=stored_team,
        use_script_predefined=False,
        log=False,
    )


def stored_applications(
    all_results: Dict[str, Dict[str, List[dict]]],
    rules: LoadedRules,
) -> List[NameSuggestion]:
    stored_rider, stored_team = build_stored_maps(rules)
    maps = compute_normalisation_maps(
        all_results,
        merge_similar=False,
        stored_rider=stored_rider,
        stored_team=stored_team,
    )
    out: List[NameSuggestion] = []
    for rider, target in maps[0].items():
        if rider == target:
            continue
        rounds, clubs = _rider_context(all_results, rider)
        out.append(
            NameSuggestion(
                id=f"stored-rider:{rider[0]}:{rider[1]}",
                kind="rider",
                reason="stored",
                source=f"{rider[0]}, {rider[1]}",
                target=f"{target[0]}, {target[1]}",
                rounds=rounds,
                clubs=clubs,
            )
        )
    for team, target in maps[1].items():
        if team == target:
            continue
        out.append(
            NameSuggestion(
                id=f"stored-team:{team}",
                kind="team",
                reason="stored",
                source=team,
                target=target,
                rounds=_team_context(all_results, team),
            )
        )
    return _dedupe_team_suggestions(out, team_counts=_team_counts(all_results))


def new_suggestions(
    all_results: Dict[str, Dict[str, List[dict]]],
    rules: LoadedRules,
) -> List[NameSuggestion]:
    stored_rider, stored_team = build_stored_maps(rules)
    without = compute_normalisation_maps(
        all_results,
        merge_similar=False,
        stored_rider=stored_rider,
        stored_team=stored_team,
    )
    with_similar = compute_normalisation_maps(
        all_results,
        merge_similar=True,
        stored_rider=stored_rider,
        stored_team=stored_team,
    )
    out: List[NameSuggestion] = []
    counts = _team_counts(all_results)

    for rider, target in with_similar[0].items():
        if rider in without[0] and without[0][rider] == target:
            continue
        if rider == target:
            continue
        rounds, clubs = _rider_context(all_results, rider)
        reason: Literal["case", "similarity"] = (
            "case" if rider[0].upper() == target[0].upper() and rider[1].upper() == target[1].upper() else "similarity"
        )
        out.append(
            NameSuggestion(
                id=f"new-rider:{rider[0]}:{rider[1]}",
                kind="rider",
                reason=reason,
                source=f"{rider[0]}, {rider[1]}",
                target=f"{target[0]}, {target[1]}",
                rounds=rounds,
                clubs=clubs,
            )
        )

    for team, target in with_similar[1].items():
        if team in without[1] and without[1][team] == target:
            continue
        if team == target:
            continue
        team_reason: Literal["case", "similarity"] = (
            "case" if team.upper() == target.upper() else "similarity"
        )
        out.append(
            NameSuggestion(
                id=f"new-team:{team}",
                kind="team",
                reason=team_reason,
                source=team,
                target=target,
                rounds=_team_context(all_results, team),
            )
        )
    return _dedupe_team_suggestions(out, team_counts=counts)


def apply_stored_rules_to_results(
    all_results: Dict[str, Dict[str, List[dict]]],
    rules: LoadedRules,
) -> None:
    stored_rider, stored_team = build_stored_maps(rules)
    normalize_rider_and_team_names(
        all_results,
        merge_similar=False,
        apply_to_results=True,
        stored_rider_rules=stored_rider,
        stored_team_rules=stored_team,
        use_script_predefined=False,
        log=False,
    )


def maps_for_accepted(
    suggestions: List[NameSuggestion],
    accepted_ids: set[str],
    rules: LoadedRules | None = None,
    reverse_ids: set[str] | None = None,
) -> Tuple[Dict[RiderKey, RiderKey], Dict[str, str]]:
    _ = rules
    reverse_ids = reverse_ids or set()
    rider: Dict[RiderKey, RiderKey] = {}
    team: Dict[str, str] = {}
    for item in suggestions:
        if item.id not in accepted_ids:
            continue
        reverse = item.id in reverse_ids
        pair = rule_pair_for_suggestion(item, reverse=reverse)
        if pair is None:
            continue
        if item.kind == "rider":
            raw_key, canon_key = pair
            rider[raw_key] = canon_key
        else:
            raw_name, canon_name = pair
            team[raw_name] = canon_name
    return rider, team


def upsert_accepted_suggestions(
    session: Session,
    suggestions: List[NameSuggestion],
    accepted_ids: set[str],
    source: str,
    reverse_ids: set[str] | None = None,
) -> Set[TouchedRule]:
    reverse_ids = reverse_ids or set()
    touched: set[TouchedRule] = set()
    for item in suggestions:
        if item.id not in accepted_ids or item.reason == "stored":
            continue
        reverse = item.id in reverse_ids
        pair = rule_pair_for_suggestion(item, reverse=reverse)
        if pair is None:
            continue
        if item.kind == "rider":
            raw, canon = pair
            existing = session.scalar(
                select(RiderNameRule).where(
                    RiderNameRule.raw_last_name == raw[0],
                    RiderNameRule.raw_first_name == raw[1],
                    RiderNameRule.category == "",
                    RiderNameRule.event_id.is_(None),
                )
            )
            if existing:
                existing.canonical_last_name = canon[0]
                existing.canonical_first_name = canon[1]
                existing.source = source
                _apply_inferred_reason(existing, raw, canon)
                session.flush()
                touched.add(("rider", existing.id))
            else:
                row = RiderNameRule(
                    raw_last_name=raw[0],
                    raw_first_name=raw[1],
                    canonical_last_name=canon[0],
                    canonical_first_name=canon[1],
                    category="",
                    source=source,
                )
                _apply_inferred_reason(row, raw, canon)
                session.add(row)
                session.flush()
                touched.add(("rider", row.id))
        else:
            raw_name, canon_name = pair
            existing = session.scalar(
                select(ClubNameRule).where(ClubNameRule.raw_name == raw_name)
            )
            if existing:
                existing.canonical_name = canon_name
                existing.source = source
                session.flush()
                touched.add(("club", existing.id))
            else:
                row = ClubNameRule(
                    raw_name=raw_name,
                    canonical_name=canon_name,
                    source=source,
                )
                session.add(row)
                session.flush()
                touched.add(("club", row.id))
    return touched


def upsert_reversed_stored_rules(
    session: Session,
    stored_suggestions: List[NameSuggestion],
    accepted_ids: set[str],
    reverse_ids: set[str],
    source: str,
) -> Set[TouchedRule]:
    """Swap raw/canonical on stored rules when admin picks the other spelling on review."""
    touched: set[TouchedRule] = set()
    for item in stored_suggestions:
        if (
            item.reason != "stored"
            or item.id not in accepted_ids
            or item.id not in reverse_ids
        ):
            continue
        pair = rule_pair_for_suggestion(item, reverse=True)
        if pair is None:
            continue
        if item.kind == "rider":
            raw, canon = pair
            forward_parts_s = [p.strip() for p in item.source.split(",", 1)]
            if len(forward_parts_s) != 2:
                continue
            existing = session.scalar(
                select(RiderNameRule).where(
                    RiderNameRule.raw_last_name == forward_parts_s[0],
                    RiderNameRule.raw_first_name == forward_parts_s[1],
                    RiderNameRule.category == "",
                    RiderNameRule.event_id.is_(None),
                )
            )
            if existing:
                existing.raw_last_name = raw[0]
                existing.raw_first_name = raw[1]
                existing.canonical_last_name = canon[0]
                existing.canonical_first_name = canon[1]
                existing.source = source
                _apply_inferred_reason(existing, raw, canon)
                session.flush()
                touched.add(("rider", existing.id))
        else:
            raw_name, canon_name = pair
            existing = session.scalar(
                select(ClubNameRule).where(ClubNameRule.raw_name == item.source)
            )
            if existing:
                existing.raw_name = raw_name
                existing.canonical_name = canon_name
                existing.source = source
                session.flush()
                touched.add(("club", existing.id))
    return touched


def upsert_rules_from_maps(
    session: Session,
    rider_map: Dict[RiderKey, RiderKey],
    team_map: Dict[str, str],
    source: str,
) -> None:
    for raw, canon in rider_map.items():
        existing = session.scalar(
            select(RiderNameRule).where(
                RiderNameRule.raw_last_name == raw[0],
                RiderNameRule.raw_first_name == raw[1],
                RiderNameRule.category == "",
                RiderNameRule.event_id.is_(None),
            )
        )
        if existing:
            existing.canonical_last_name = canon[0]
            existing.canonical_first_name = canon[1]
            existing.source = source
            _apply_inferred_reason(existing, raw, canon)
        else:
            row = RiderNameRule(
                raw_last_name=raw[0],
                raw_first_name=raw[1],
                canonical_last_name=canon[0],
                canonical_first_name=canon[1],
                category="",
                source=source,
            )
            _apply_inferred_reason(row, raw, canon)
            session.add(row)

    for raw_name, canonical_name in team_map.items():
        existing = session.scalar(
            select(ClubNameRule).where(ClubNameRule.raw_name == raw_name)
        )
        if existing:
            existing.canonical_name = canonical_name
            existing.source = source
        else:
            session.add(
                ClubNameRule(
                    raw_name=raw_name,
                    canonical_name=canonical_name,
                    source=source,
                )
            )


def suggestion_id_for_pair(kind: str, source: str, target: str) -> str:
    if kind == "rider":
        parts = [p.strip() for p in source.split(",", 1)]
        return f"new-rider:{parts[0]}:{parts[1]}" if len(parts) == 2 else f"new-rider:{source}"
    return f"new-team:{source}"