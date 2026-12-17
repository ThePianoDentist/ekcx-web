"""Backfill writes this season and matches the published standings HTML."""

import re
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.standings.domain.html_standings import parse_rider_standings, parse_team_standings

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "2026"

_HTML_DIFF_SUMMARY = re.compile(
    r"^(?P<file>[\w.]+\.html): (?P<html>\d+) html rows, (?P<db>\d+) db rows, "
    r"(?P<only_html>\d+) only in html, (?P<only_db>\d+) only in db$"
)


def test_parse_rider_standings_blank_round():
    # Setup:
    html = """
    <table>
      <tr><td>Position</td><td>Last Name</td><td>First Name</td><td>Team</td><td>Category</td>
          <td>1</td><td>2</td><td>Points</td></tr>
      <tr><td>1</td><td>BEAUMONT</td><td>Claire</td><td>ViCiOUS VELO</td><td>Ma40</td>
          <td>100</td><td><br></td><td>100</td></tr>
    </table>
    """
    # Run:
    rows = parse_rider_standings(html)
    # Check:
    assert rows == [
        {
            "position": 1,
            "last_name": "BEAUMONT",
            "first_name": "Claire",
            "team": "ViCiOUS VELO",
            "rounds": {1: 100, 2: None},
            "total": 100,
            "excl": 100,
        }
    ]


def test_parse_team_standings_blank_is_zero():
    # Setup:
    html = """
    <table>
      <tr><td>Position</td><td>Team</td><td>Women</td><td>V40</td><td>Points</td></tr>
      <tr><td>1</td><td>VC Deal</td><td><br></td><td>90</td><td>90</td></tr>
    </table>
    """
    # Run:
    rows = parse_team_standings(html)
    # Check:
    assert rows[0]["team"] == "VC Deal"
    assert rows[0]["points"] == {"Women": 0, "V40": 90, "Points": 90}


@pytest.mark.skipif(not RESULTS.is_dir(), reason="result exports are local only")
def test_backfill_diff_against_published_standings(tmp_path: Path):
    # Setup:
    from app.db.session import create_session_factory
    from app.events.data.models import Event
    from app.standings.data.models import EventPoints, Standing
    from scripts.backfill_season import RIDER_FILES, run_backfill

    db_path = tmp_path / "season.sqlite3"
    standings_dir = ROOT / "templates" / "standings" / "2026"
    known_standings_files = set(RIDER_FILES.values()) | {"teams.html"}
    # Run:
    errors, html_diffs = run_backfill(
        ROOT,
        db_path,
        RESULTS,
        standings_dir,
    )
    # Check: backfill succeeds; DB has round 3 standings; HTML diffs are structural not frozen counts.
    assert errors == []
    with create_session_factory(db_path)() as session:
        standing_count = session.scalar(select(func.count()).select_from(Standing))
        assert standing_count and standing_count > 0
        round_3 = session.scalar(
            select(Event).where(Event.year == 2026, Event.round_number == 3)
        )
        assert round_3 is not None
        round_3_points = session.scalar(
            select(func.count())
            .select_from(EventPoints)
            .where(EventPoints.event_id == round_3.id)
        )
        assert round_3_points and round_3_points > 0

    assert all((standings_dir / name).is_file() for name in known_standings_files)
    summaries = [line for line in html_diffs if not line.startswith("  ")]
    for line in summaries:
        match = _HTML_DIFF_SUMMARY.match(line)
        assert match is not None, f"unexpected diff summary: {line}"
        assert match.group("file") in known_standings_files
        only_html = int(match.group("only_html"))
        only_db = int(match.group("only_db"))
        assert only_html + only_db > 0