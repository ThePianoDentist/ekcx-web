from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.results.domain.exports import ExportListingRow, sort_export_listing_rows


def _row(
    *,
    round_number: int,
    filename: str,
    uploaded_at: datetime | None = None,
    ingest_status: str | None = None,
) -> ExportListingRow:
    return ExportListingRow(
        round_number=round_number,
        filename=filename,
        on_disk=True,
        in_db=True,
        export_id=1,
        uploaded_at=uploaded_at,
        ingest_status=ingest_status,
        event_name=None,
        standings_category=None,
    )


def test_default_sort_uploaded_desc():
    base = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
    rows = [
        _row(round_number=1, filename="a.csv", uploaded_at=base),
        _row(round_number=2, filename="b.csv", uploaded_at=base + timedelta(hours=1)),
        _row(round_number=3, filename="c.csv", uploaded_at=None),
    ]
    ordered = sort_export_listing_rows(rows)
    assert [r.filename for r in ordered] == ["b.csv", "a.csv", "c.csv"]


def test_sort_round_asc_matches_legacy_order():
    rows = [
        _row(round_number=2, filename="z.csv"),
        _row(round_number=1, filename="b.csv"),
        _row(round_number=1, filename="a.csv"),
    ]
    ordered = sort_export_listing_rows(rows, sort="round", direction="asc")
    assert [r.filename for r in ordered] == ["a.csv", "b.csv", "z.csv"]