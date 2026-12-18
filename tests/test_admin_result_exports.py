from __future__ import annotations

import importlib
from io import StringIO
from pathlib import Path
from time import sleep

import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import session as db_session
from app.events.data.models import Event
from app.results.data.models import ResultExport, ResultExportVersion
from app.results.data.repository import INGEST_STATUS_INGESTED, mark_export_ingested
from app.standings.data.models import Standing
from app.standings.domain.refresh_from_exports import refresh_season_from_exports
from app.users.data import repository
from app.users.domain.auth import hash_password, normalize_email

ADMIN_PASSWORD = "test-admin-password"
ADMIN_EMAIL = "admin@ekcx.test"


@pytest.fixture
def admin_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Setup:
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
                name="Round 1: Test",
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
    yield results_root, db_path
    db_session._session_factory = None


@pytest.fixture
def client(admin_env):
  # Setup:
    _results_root, _db_path = admin_env
    import main

    test_client = TestClient(main.app)
    login = test_client.post(
        "/admin/login",
        data={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "next": "/admin/results/",
        },
        follow_redirects=False,
    )
    assert login.status_code == 303
    return test_client


def test_upload_stores_disk_and_db(client: TestClient, admin_env):
    # Setup:
    results_root, _ = admin_env
    csv_body = (
        "Pos,License,Last Name,First Name,Team,Category,Gender\n"
        "1,123456,HURST,Ann,VC Deal,Ma40,F\n"
    )
    # Run:
    response = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("senior_open.csv", csv_body.encode(), "text/csv")},
        follow_redirects=False,
    )
    # Check:
    assert response.status_code == 303
    assert (results_root / "2026" / "1" / "senior_open.csv").is_file()
    factory = db_session.create_session_factory()
    with factory() as session:
        export = session.scalar(
            select(ResultExport).where(ResultExport.filename == "senior_open.csv")
        )
        assert export is not None
        assert export.uploaded_at is not None
        df = pd.read_csv(StringIO(export.csv_text))
        assert "License" not in df.columns
    list_resp = client.get("/admin/results/?year=2026")
    assert list_resp.status_code == 200
    assert "senior_open.csv" in list_resp.text
    assert 'href="/standings/2026/mens"' in list_resp.text
    assert "On disk" not in list_resp.text
    assert "In DB" not in list_resp.text
    assert 'href="/"' in list_resp.text
    assert list_resp.text.count("download?version=1") == 2
    original = client.get(f"/admin/results/exports/{export.id}/download?version=1")
    assert original.status_code == 200
    assert 'filename="senior_open.v1.csv"' in original.headers["content-disposition"]
    assert "HURST" in original.text


def test_upload_without_event_returns_error(client: TestClient, admin_env):
    # Setup:
    csv_body = "Pos,Last Name,First Name,Team,Category,Gender\n1,HURST,Ann,VC Deal,Ma40,F\n"
    # Run:
    response = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "9"},
        files={"file": ("orphan.csv", csv_body.encode(), "text/csv")},
    )
    # Check:
    assert response.status_code == 400
    assert "No event" in response.text


def test_replace_upload_updates_csv_and_timestamp(client: TestClient, admin_env):
    # Setup:
    csv_v1 = "Pos,Last Name,First Name,Team,Category,Gender\n1,ONE,Al,RC,Ma40,M\n"
    csv_v2 = "Pos,Last Name,First Name,Team,Category,Gender\n1,TWO,Bo,RC,Ma40,M\n"
    client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("senior_open.csv", csv_v1.encode(), "text/csv")},
    )
    factory = db_session.create_session_factory()
    with factory() as session:
        first = session.scalar(select(ResultExport).where(ResultExport.filename == "senior_open.csv"))
        assert first is not None
        first_time = first.uploaded_at
    sleep(0.02)
    # Run:
    client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("senior_open.csv", csv_v2.encode(), "text/csv")},
    )
    # Check:
    with factory() as session:
        second = session.scalar(select(ResultExport).where(ResultExport.filename == "senior_open.csv"))
        assert second is not None
        assert "TWO" in second.csv_text
        assert second.uploaded_at is not None
        assert second.uploaded_at >= first_time
        n = session.scalar(
            select(func.count())
            .select_from(ResultExport)
            .where(ResultExport.filename == "senior_open.csv")
        )
        assert n == 1
        versions = session.scalars(
            select(ResultExportVersion)
            .where(ResultExportVersion.export_id == second.id)
            .order_by(ResultExportVersion.version)
        ).all()
        assert [row.version for row in versions] == [1, 2]
        assert "ONE" in versions[0].csv_text
        assert "TWO" in versions[1].csv_text
        export_id = second.id
    list_resp = client.get("/admin/results/?year=2026")
    assert "download?version=1" in list_resp.text
    assert "download?version=2" in list_resp.text
    original = client.get(f"/admin/results/exports/{export_id}/download?version=1")
    latest = client.get(f"/admin/results/exports/{export_id}/download?version=2")
    assert "ONE" in original.text
    assert "TWO" in latest.text
    assert 'filename="senior_open.v1.csv"' in original.headers["content-disposition"]
    assert 'filename="senior_open.v2.csv"' in latest.headers["content-disposition"]


_CSV = "Pos,Last Name,First Name,Team,Category,Gender\n1,HURST,Ann,VC Deal,Ma40,F\n"


def test_upload_form_defaults_to_the_round_after_the_latest(client: TestClient):
    # Setup:
    factory = db_session.create_session_factory()
    with factory() as session:
        session.add(Event(year=2026, round_number=2, name="Round 2", status="completed"))
        session.add(Event(year=2026, round_number=3, name="Round 3", status="completed"))
        session.commit()
    # Run:
    empty = client.get("/admin/results/upload?year=2026")
    client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "2"},
        files={"file": ("round2_womens.csv", _CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    after_one_category = client.get("/admin/results/upload?year=2026")
    explicit = client.get("/admin/results/upload?year=2026&round_number=1")
    # Check:
    assert 'name="round_number" value="1"' in empty.text
    assert 'name="round_number" value="2"' in after_one_category.text
    assert "btn-upload" in after_one_category.text
    assert 'name="round_number" value="1"' in explicit.text


def test_upload_form_stays_on_partial_round(client: TestClient):
    factory = db_session.create_session_factory()
    round3_files = (
        "round3_women.csv",
        "round3_u12.csv",
        "round3_youth.csv",
        "round3_v50.csv",
        "round3_v40.csv",
        "round3_men.csv",
    )
    with factory() as session:
        event3 = Event(year=2026, round_number=3, name="Round 3", status="completed")
        event4 = Event(year=2026, round_number=4, name="Round 4", status="completed")
        session.add(event3)
        session.add(event4)
        session.flush()
        for name in round3_files:
            session.add(
                ResultExport(
                    event_id=event3.id,
                    filename=name,
                    csv_text=_CSV,
                    ingest_status="ingested",
                )
            )
        session.commit()

    for filename in ("round4_u12.csv", "round4_v50.csv"):
        response = client.post(
            "/admin/results/upload",
            data={"year": "2026", "round_number": "4"},
            files={"file": (filename, _CSV.encode(), "text/csv")},
            follow_redirects=False,
        )
        assert response.status_code == 303

    page = client.get("/admin/results/upload?year=2026")
    assert 'name="round_number" value="4"' in page.text


def test_upload_rejects_second_file_for_the_same_race(client: TestClient):
    # Setup:
    first = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("sandwich_women.csv", _CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    assert first.status_code == 303
    # Run:
    duplicate = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("sandwich_elite_women.csv", _CSV.encode(), "text/csv")},
    )
    other_race = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("sandwich_v40.csv", _CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    # Check:
    assert duplicate.status_code == 400
    assert "already has a Women file (sandwich_women.csv)" in duplicate.text
    assert other_race.status_code == 303
    factory = db_session.create_session_factory()
    with factory() as session:
        names = set(session.scalars(select(ResultExport.filename)).all())
    assert names == {"sandwich_women.csv", "sandwich_v40.csv"}


def test_remove_pending_export_frees_race_category(client: TestClient, admin_env):
    client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("sandwich_women.csv", _CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    blocked = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("sandwich_elite_women.csv", _CSV.encode(), "text/csv")},
    )
    assert blocked.status_code == 400

    factory = db_session.create_session_factory()
    with factory() as session:
        export = session.scalar(
            select(ResultExport).where(ResultExport.filename == "sandwich_women.csv")
        )
        assert export is not None
        export_id = export.id

    removed = client.post(
        f"/admin/results/exports/{export_id}/remove",
        data={"year": "2026", "confirm_remove": "yes"},
        follow_redirects=False,
    )
    assert removed.status_code == 303

    retry = client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("sandwich_elite_women.csv", _CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    assert retry.status_code == 303

    with factory() as session:
        active = {
            row.filename
            for row in session.scalars(
                select(ResultExport).where(ResultExport.removed_at.is_(None))
            )
        }
        assert active == {"sandwich_elite_women.csv"}


def test_remove_archives_on_disk_file(client: TestClient, admin_env):
    results_root, _ = admin_env
    client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("archive_me.csv", _CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    assert (results_root / "2026" / "1" / "archive_me.csv").is_file()

    factory = db_session.create_session_factory()
    with factory() as session:
        export = session.scalar(select(ResultExport).where(ResultExport.filename == "archive_me.csv"))
        assert export is not None
        export_id = export.id

    client.post(
        f"/admin/results/exports/{export_id}/remove",
        data={"year": "2026", "confirm_remove": "yes"},
        follow_redirects=False,
    )

    assert not (results_root / "2026" / "1" / "archive_me.csv").is_file()
    removed_dir = results_root / "2026" / "1" / ".removed"
    assert removed_dir.is_dir()
    archived = list(removed_dir.glob(f"{export_id}_*_archive_me.csv"))
    assert len(archived) == 1


def test_remove_ingested_export_refreshes_standings(client: TestClient, admin_env):
    client.post(
        "/admin/results/upload",
        data={"year": "2026", "round_number": "1"},
        files={"file": ("senior_open.csv", _CSV.encode(), "text/csv")},
        follow_redirects=False,
    )
    factory = db_session.create_session_factory()
    with factory() as session:
        export = session.scalar(select(ResultExport).where(ResultExport.filename == "senior_open.csv"))
        assert export is not None
        mark_export_ingested(session, export)
        refresh_season_from_exports(session, 2026)
        session.commit()
        export_id = export.id
        standing_count = session.scalar(select(func.count()).select_from(Standing))

    assert standing_count and standing_count > 0

    client.post(
        f"/admin/results/exports/{export_id}/remove",
        data={"year": "2026", "confirm_overwrite": "yes"},
        follow_redirects=False,
    )

    with factory() as session:
        remaining = session.scalar(
            select(ResultExport).where(
                ResultExport.removed_at.is_(None),
                ResultExport.ingest_status == INGEST_STATUS_INGESTED,
            )
        )
        assert remaining is None
        assert session.scalar(select(func.count()).select_from(Standing)) == 0