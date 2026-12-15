from __future__ import annotations

import importlib
from io import StringIO
from pathlib import Path

import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import session as db_session
from app.events.data.models import Event
from app.participants.data.models import Participant, RiderNameRule
from app.participants.domain.name_normalisation import LoadedRules, build_stored_maps
from app.results.data.models import Result, ResultExport, ResultExportVersion
from app.results.data import repository as results_repository
from app.results.data.repository import INGEST_STATUS_INGESTED, mark_export_ingested
from app.standings.data.models import Standing
from app.standings.domain.refresh_from_exports import refresh_season_from_exports
from app.users.data import repository
from app.users.domain.auth import hash_password, normalize_email

ADMIN_EMAIL = "admin@ekcx.test"
ADMIN_PASSWORD = "test-admin-password"

ALIASED_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,NICHOLSON,Hannah,VC Deal,Ma40,F\n"
)


@pytest.fixture
def rules_admin_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "test.sqlite3"
    results_root = tmp_path / "results"
    results_root.mkdir()
    monkeypatch.setenv("EKCX_DB_PATH", str(db_path))
    monkeypatch.setenv("EKCX_RESULTS_ROOT", str(results_root))
    monkeypatch.setenv("EKCX_SESSION_SECRET", "test-session-secret-for-pytest-only")
    db_session._session_factory = None

    root = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(root / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")

    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        session.add(
            Event(
                year=2026,
                round_number=1,
                name="Round 1",
                status="completed",
            )
        )
        repository.create_user(
            session,
            normalize_email(ADMIN_EMAIL),
            hash_password(ADMIN_PASSWORD),
        )
        session.commit()

    import main

    importlib.reload(main)
    client = TestClient(main.app)
    login = client.post(
        "/admin/login",
        data={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "next": "/admin/name-rules/",
        },
        follow_redirects=False,
    )
    assert login.status_code == 303

    yield client, db_path
    db_session._session_factory = None


def test_inactive_rule_excluded_from_build_stored_maps():
    rules = LoadedRules(
        rider_rows=[
            RiderNameRule(
                raw_last_name="NICHOLSON",
                raw_first_name="Hannah",
                canonical_last_name="MERRINGTON",
                canonical_first_name="Hannah",
                category="",
                source="test",
                is_active=False,
            )
        ],
        club_rows=[],
    )
    rider_map, _ = build_stored_maps(rules)
    assert rider_map == {}


def test_name_rules_list_shows_rule_and_filter(rules_admin_env):
    client, _ = rules_admin_env
    response = client.get("/admin/name-rules/riders?year=2026&active=active")
    assert response.status_code == 200
    assert "NICHOLSON" in response.text
    assert "MERRINGTON" in response.text
    assert "Team name rules" not in response.text or "Teams" in response.text

    teams = client.get("/admin/name-rules/teams?year=2026&active=active")
    assert teams.status_code == 200
    assert "Limited Edition Cycling" in teams.text
    assert "NICHOLSON" not in teams.text

    inactive = client.get("/admin/name-rules/riders?year=2026&active=inactive")
    assert inactive.status_code == 200
    assert "No rules match" in inactive.text

    placements = client.get("/admin/results/exports/1/placements?year=2026")
    assert placements.status_code in (200, 404)


def test_deactivate_rule_does_not_refresh_standings(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        event = session.scalar(select(Event))
        assert event is not None
        session.add(
            ResultExport(
                event_id=event.id,
                filename="senior_open.csv",
                csv_text=ALIASED_CSV,
            )
        )
        session.commit()

    with factory() as session:
        export = session.scalar(select(ResultExport))
        assert export is not None
        results_repository.record_csv_version(session, export, export.csv_text)
        mark_export_ingested(session, export)
        refresh_season_from_exports(session, 2026)
        session.commit()

    with factory() as session:
        result = session.scalar(select(Result))
        assert result is not None
        assert result.raw_last_name == "NICHOLSON"
        participant = session.get(Participant, result.participant_id)
        assert participant is not None
        assert participant.last_name == "MERRINGTON"

    with factory() as session:
        rule = session.scalar(
            select(RiderNameRule).where(
                RiderNameRule.raw_last_name == "NICHOLSON",
                RiderNameRule.raw_first_name == "Hannah",
            )
        )
        assert rule is not None
        rule_id = rule.id

    toggle = client.post(
        f"/admin/name-rules/rider/{rule_id}/toggle",
        data={
            "year": "2026",
            "active": "all",
            "list_page": "riders",
        },
        follow_redirects=False,
    )
    assert toggle.status_code == 303

    with factory() as session:
        rule = session.get(RiderNameRule, rule_id)
        assert rule is not None
        assert rule.is_active is False
        result = session.scalar(select(Result))
        assert result is not None
        participant = session.get(Participant, result.participant_id)
        assert participant is not None
        # Standings unchanged until user edits export and refreshes there.
        assert participant.last_name == "MERRINGTON"


def test_export_edit_bumps_csv_version(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        event = session.scalar(select(Event))
        assert event is not None
        session.add(
            ResultExport(
                event_id=event.id,
                filename="senior_open.csv",
                csv_text=ALIASED_CSV,
            )
        )
        session.commit()

    with factory() as session:
        export = session.scalar(select(ResultExport))
        assert export is not None
        results_repository.record_csv_version(session, export, export.csv_text)
        mark_export_ingested(session, export)
        refresh_season_from_exports(session, 2026)
        session.commit()
        export_id = export.id

    edit_page = client.get(f"/admin/results/exports/{export_id}/names?year=2026")
    assert edit_page.status_code == 200
    assert "Rider rule" in edit_page.text

    save = client.post(
        f"/admin/results/exports/{export_id}/names",
        data={
            "year": "2026",
            "confirm_overwrite": "yes",
            "row_0_last": "MERINGTON",
            "row_0_first": "Hannah",
            "row_0_team": "VC Deal",
        },
        follow_redirects=False,
    )
    assert save.status_code == 303

    with factory() as session:
        versions = session.scalars(
            select(ResultExportVersion).where(ResultExportVersion.export_id == export_id)
        ).all()
        assert len(versions) >= 2
        export = session.get(ResultExport, export_id)
        assert export is not None
        df = pd.read_csv(StringIO(export.csv_text))
        assert df.iloc[0]["Last Name"] == "MERINGTON"
        result = session.scalar(select(Result))
        assert result is not None
        assert result.raw_last_name == "MERINGTON"
        standing_count = session.scalar(select(func.count()).select_from(Standing))
        assert standing_count is not None and standing_count >= 1