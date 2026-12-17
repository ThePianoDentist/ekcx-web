"""Build review page context for a single result export."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from sqlalchemy.orm import Session

from app.events.data.models import Event
from app.participants.domain.name_normalisation import (
    LoadedRules,
    NameSuggestion,
    load_rules,
    new_suggestions,
    stored_applications,
)
from app.results.data.models import ResultExport
from app.results.domain.collect_exports import collect_results_from_exports
from app.results.domain.ingest_review import ExportNameRows, names_in_csv


@dataclass
class ExportReviewContext:
    export: ResultExport
    event: Event
    stored: List[NameSuggestion]
    suggestions: List[NameSuggestion]


def _rider_spelling_in_export(last: str, first: str, export_names: ExportNameRows) -> bool:
    want_last = last.upper()
    want_first = first.upper()
    for row_last, row_first in export_names.riders:
        if row_last.upper() == want_last and row_first.upper() == want_first:
            return True
    return False


def _touches_export(suggestion: NameSuggestion, export_names: ExportNameRows) -> bool:
    """Include a suggestion when this export contains either spelling in the pair."""
    if suggestion.kind == "rider":
        for label in (suggestion.source, suggestion.target):
            parts = [p.strip() for p in label.split(",", 1)]
            if len(parts) == 2 and _rider_spelling_in_export(parts[0], parts[1], export_names):
                return True
        return False
    teams_upper = {t.upper() for t in export_names.teams}
    return (
        suggestion.source.upper() in teams_upper or suggestion.target.upper() in teams_upper
    )


def build_export_review(session: Session, export: ResultExport, year: int) -> ExportReviewContext:
    event = export.event
    if event is None:
        event = session.get(Event, export.event_id)
    all_results = collect_results_from_exports(
        session,
        year,
        extra_export_ids={export.id},
    )
    rules: LoadedRules = load_rules(session)
    stored_all = stored_applications(all_results, rules)
    new_all = new_suggestions(all_results, rules)
    export_names = names_in_csv(export.csv_text)
    stored = [s for s in stored_all if _touches_export(s, export_names)]
    suggestions = [s for s in new_all if _touches_export(s, export_names)]
    return ExportReviewContext(
        export=export,
        event=event,
        stored=stored,
        suggestions=suggestions,
    )