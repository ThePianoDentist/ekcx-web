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
from app.participants.data.models import RiderNameRule
from app.results.data.models import Result, ResultExport, ResultExportVersion
from app.results.data.repository import (
    INGEST_STATUS_INGESTED,
    INGEST_STATUS_PENDING_REVIEW,
    mark_export_ingested,
)
from app.results.domain.race_dataframe import prepare_race_dataframe
from app.standings.data.models import Standing
from app.standings.domain.refresh_from_exports import refresh_season_from_exports
from app.users.data import repository
from app.users.domain.auth import hash_password, normalize_email

ADMIN_EMAIL = "admin@ekcx.test"
ADMIN_PASSWORD = "test-admin-password"

VALID_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,HURST,Ann,VC Deal,Ma40,F\n"
    "2,SMITH,Bob,Deal RC,Ma40,M\n"
)


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture
def ingest_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Setup:
    db_path = tmp_path / "test.sqlite3"
    results_root = tmp_path / "results"
    results_root.mkdir()
    monkeypatch.setenv("EKCX_DB_PATH", str(db_path))
    monkeypatch.setenv("EKCX_RESULTS_ROOT", str(results_root))
    monkeypatch.setenv("EKCX_SESSION_SECRET", "test-session-secret-for-pytest-only")
    db_session._session_factory = None

    root = _project_root()
    alembic_cfg = Config(str(root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(root / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")

    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        for rnd in (1, 2):
            session.add(
                Event(
                    year=2026,
                    round_number=rnd,
                    name=f"Round {rnd}",
                    status="completed",
                )
            )
        repository.create_user(
            session,
            normalize_email(ADMIN_EMAIL),
            hash_password(ADMIN_PASSWORD),
        )
        session.commit()

    yield db_path, results_root
    db_session._session_factory = None


def test_prepare_race_dataframe_drops_dns_and_blank_chip():
    # Setup:
    csv = (
        "Pos,Last Name,First Name,Team,Category,Gender\n"
        "DNS,No,Show,Team X,Ma40,M\n"
        "1,,,Ghost Chip,Ma40,M\n"
        "2,JONES,Sam,RC One,Ma40,M\n"
    )
    # Run:
    df = prepare_race_dataframe(pd.read_csv(StringIO(csv)))
    # Check:
    assert len(df) == 1
    assert df.iloc[0]["Last Name"] == "JONES"


def test_refresh_from_exports_builds_standings(ingest_env):
    # Setup:
    db_path, _ = ingest_env
    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        event1 = session.scalar(select(Event).where(Event.round_number == 1))
        session.add(
            ResultExport(
                event_id=event1.id,
                filename="senior_open_r1.csv",
                csv_text=VALID_CSV,
            )
        )
        session.commit()

    # Run:
    with factory() as session:
        export = session.scalar(select(ResultExport))
        assert export is not None
        mark_export_ingested(session, export)
        riders, standings_rows = refresh_season_from_exports(session, 2026)
        session.commit()

    # Check:
    assert riders == 2
    assert standings_rows >= 1
    with factory() as session:
        export = session.scalar(select(ResultExport))
        assert export is not None
        assert export.ingest_status == INGEST_STATUS_INGESTED
        n_results = session.scalar(select(func.count()).select_from(Result))
        n_standings = session.scalar(
            select(func.count()).select_from(Standing).where(Standing.year == 2026)
        )
        assert n_results == 2
        assert n_standings >= 1


def test_upload_goes_to_review_before_standings(ingest_env):
    # Setup:
    _db_path, _results_root = ingest_env
    import main

    importlib.reload(main)
    client = TestClient(main.app)
    login = client.post(
        "/admin/login",
        data={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "next": "/admin/results/",
        },
        follow_redirects=False,
    )
    assert login.status_code == 303

    # Run:
    response = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("senior_open.csv", VALID_CSV.encode(), "text/csv")},
        follow_redirects=False,
    )

    # Check:
    assert response.status_code == 303
    assert "/review" in response.headers["location"]
    factory = db_session.create_session_factory()
    with factory() as session:
        export = session.scalar(select(ResultExport))
        assert export is not None
        assert export.ingest_status == INGEST_STATUS_PENDING_REVIEW
        standing = session.scalar(
            select(Standing).where(Standing.year == 2026, Standing.category == "mens")
        )
        assert standing is None


def test_confirm_ingest_builds_standings(ingest_env):
    # Setup:
    _db_path, _results_root = ingest_env
    import main

    importlib.reload(main)
    client = TestClient(main.app)
    login = client.post(
        "/admin/login",
        data={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "next": "/admin/results/",
        },
        follow_redirects=False,
    )
    assert login.status_code == 303
    upload = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("senior_open.csv", VALID_CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    assert upload.status_code == 303
    location = upload.headers["location"]
    export_id = location.split("/exports/")[1].split("/")[0]

    # Run:
    confirm = client.post(
        f"/admin/results/exports/{export_id}/confirm",
        data={"year": "2026"},
        follow_redirects=False,
    )

    # Check:
    assert confirm.status_code == 303
    factory = db_session.create_session_factory()
    with factory() as session:
        export = session.get(ResultExport, int(export_id))
        assert export is not None
        assert export.ingest_status == INGEST_STATUS_INGESTED
        standing = session.scalar(
            select(Standing).where(Standing.year == 2026, Standing.category == "mens")
        )
        assert standing is not None
        assert standing.total_points > 0
        versions = session.scalars(
            select(ResultExportVersion).where(ResultExportVersion.export_id == int(export_id))
        ).all()
        assert [row.version for row in versions] == [1]


def test_confirm_normalisation_saves_latest_csv_version(ingest_env):
    # Setup:
    _db_path, _results_root = ingest_env
    import main

    importlib.reload(main)
    client = TestClient(main.app)
    login = client.post(
        "/admin/login",
        data={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "next": "/admin/results/",
        },
        follow_redirects=False,
    )
    assert login.status_code == 303
    upload = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("senior_open.csv", VALID_CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    assert upload.status_code == 303
    location = upload.headers["location"]
    export_id = int(location.split("/exports/")[1].split("/")[0])
    factory = db_session.create_session_factory()
    with factory() as session:
        session.add(
            RiderNameRule(
                raw_last_name="HURST",
                raw_first_name="Ann",
                canonical_last_name="HURST",
                canonical_first_name="Anne",
                category="",
                source="test",
            )
        )
        session.commit()

    # Run:
    confirm = client.post(
        f"/admin/results/exports/{export_id}/confirm",
        data={"year": "2026", "accept": "stored-rider:HURST:Ann"},
        follow_redirects=False,
    )

    # Check:
    assert confirm.status_code == 303
    assert "error=" not in confirm.headers["location"]
    with factory() as session:
        versions = session.scalars(
            select(ResultExportVersion)
            .where(ResultExportVersion.export_id == export_id)
            .order_by(ResultExportVersion.version)
        ).all()
        assert [row.version for row in versions] == [1, 2]
        assert ",Ann," in versions[0].csv_text
        assert ",Anne," in versions[1].csv_text
        export = session.get(ResultExport, export_id)
        assert export is not None
        assert ",Anne," in export.csv_text
    original = client.get(f"/admin/results/exports/{export_id}/download?version=1")
    latest = client.get(f"/admin/results/exports/{export_id}/download?version=2")
    assert ",Ann," in original.text
    assert ",Anne," not in original.text
    assert ",Anne," in latest.text
    listing = client.get("/admin/results/?year=2026")
    assert f"/exports/{export_id}/download?version=1" in listing.text
    assert f"/exports/{export_id}/download?version=2" in listing.text


def test_confirm_reverse_rewrites_ingested_exports_for_season(ingest_env):
    # Setup: round 1 CSV already has canonical Anne; round 2 still has Ann on review.
    _db_path, _results_root = ingest_env
    import main

    importlib.reload(main)
    client = TestClient(main.app)
    client.post(
        "/admin/login",
        data={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "next": "/admin/results/",
        },
        follow_redirects=False,
    )
    round1_csv = (
        "Pos,Last Name,First Name,Team,Category,Gender\n"
        "1,HURST,Anne,VC Deal,Ma40,F\n"
        "2,SMITH,Bob,Deal RC,Ma40,M\n"
    )
    factory = db_session.create_session_factory()
    with factory() as session:
        event1 = session.scalar(select(Event).where(Event.round_number == 1))
        event2 = session.scalar(select(Event).where(Event.round_number == 2))
        session.add(
            RiderNameRule(
                raw_last_name="HURST",
                raw_first_name="Ann",
                canonical_last_name="HURST",
                canonical_first_name="Anne",
                category="",
                source="test",
            )
        )
        export_r1 = ResultExport(
            event_id=event1.id,
            filename="senior_open_r1.csv",
            csv_text=round1_csv,
            ingest_status=INGEST_STATUS_INGESTED,
        )
        export_r2 = ResultExport(
            event_id=event2.id,
            filename="senior_open_r2.csv",
            csv_text=VALID_CSV,
            ingest_status=INGEST_STATUS_PENDING_REVIEW,
        )
        session.add(export_r1)
        session.add(export_r2)
        session.commit()
        export_r1_id = export_r1.id
        export_r2_id = export_r2.id

    # Run: keep Ann as canonical (reverse the stored Anne rule) on round 2 confirm.
    confirm = client.post(
        f"/admin/results/exports/{export_r2_id}/confirm",
        data={
            "year": "2026",
            "accept": "stored-rider:HURST:Ann",
            "reverse": "stored-rider:HURST:Ann",
        },
        follow_redirects=False,
    )

    # Check: prior ingested round 1 CSV is rewritten to match; rule row is swapped.
    assert confirm.status_code == 303
    assert "error=" not in confirm.headers["location"]
    with factory() as session:
        r1 = session.get(ResultExport, export_r1_id)
        assert r1 is not None
        assert ",Anne," not in r1.csv_text
        assert ",Ann," in r1.csv_text
        rule = session.scalar(
            select(RiderNameRule).where(
                RiderNameRule.raw_last_name == "HURST",
                RiderNameRule.raw_first_name == "Anne",
            )
        )
        assert rule is not None
        assert rule.canonical_first_name == "Ann"