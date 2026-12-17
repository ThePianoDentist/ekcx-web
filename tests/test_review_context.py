from __future__ import annotations

from app.participants.domain.name_normalisation import NameSuggestion
from app.results.domain.ingest_review import ExportNameRows
from app.results.domain.review_context import _touches_export


def _rider_suggestion(source: str, target: str) -> NameSuggestion:
    parts = [p.strip() for p in source.split(",", 1)]
    sid = f"new-rider:{parts[0]}:{parts[1]}" if len(parts) == 2 else f"new-rider:{source}"
    return NameSuggestion(
        id=sid,
        kind="rider",
        reason="similarity",
        source=source,
        target=target,
        rounds=["2", "4"],
    )


def test_touches_export_when_only_target_spelling_in_csv():
    suggestion = _rider_suggestion("LAWTON, Elisah", "LAWTON, Elijah")
    export_names = ExportNameRows(riders=[("LAWTON", "Elijah")], teams=[])
    assert _touches_export(suggestion, export_names) is True


def test_touches_export_when_only_source_spelling_in_csv():
    suggestion = _rider_suggestion("FORMBY, Euan", "FORMBY, Evan")
    export_names = ExportNameRows(riders=[("FORMBY", "Euan")], teams=[])
    assert _touches_export(suggestion, export_names) is True


def test_touches_export_false_when_neither_spelling_in_csv():
    suggestion = _rider_suggestion("MASON, Ana", "MASON, Anna")
    export_names = ExportNameRows(riders=[("SMITH", "John")], teams=[])
    assert _touches_export(suggestion, export_names) is False


def test_touches_export_team_either_spelling():
    suggestion = NameSuggestion(
        id="new-team:Foo CC",
        kind="team",
        reason="similarity",
        source="VC Deal CC",
        target="VC Deal",
        rounds=["1"],
    )
    export_names = ExportNameRows(riders=[], teams=["VC Deal"])
    assert _touches_export(suggestion, export_names) is True


def test_touches_export_team_case_insensitive():
    suggestion = NameSuggestion(
        id="new-team:VCL",
        kind="team",
        reason="similarity",
        source="VCL",
        target="VC Londres",
        rounds=["1"],
    )
    export_names = ExportNameRows(riders=[], teams=["vcl"])
    assert _touches_export(suggestion, export_names) is True