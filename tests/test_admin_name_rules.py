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
from app.participants.data.models import ClubNameRule, Participant, RiderNameRule
from app.participants.domain.name_normalisation import LoadedRules, build_stored_maps
from app.participants.domain.rule_admin import exports_touched_by_rider_rule, list_rules
from app.participants.domain.rule_apply import (
    create_or_update_rider_rule,
    list_exports_for_rider_rule_apply,
    persist_rule_export_scope_for_year,
    rebuild_selected_exports_from_v1,
)
from app.participants.domain.rule_scope import (
    backfill_rule_export_scopes,
    export_ids_in_scope_for_rider_rule,
)
from app.results.data.models import Result, ResultExport, ResultExportVersion
from app.results.data import repository as results_repository
from app.results.data.repository import INGEST_STATUS_INGESTED, mark_export_ingested
from app.standings.data.models import Standing
from app.standings.domain.refresh_from_exports import refresh_season_from_exports
from app.users.data import repository
from app.users.domain.auth import hash_password, normalize_email

ADMIN_EMAIL = "admin@ekcx.test"
ADMIN_PASSWORD = "test-admin-password"

REASON_TYPO = "TYPO"

ALIASED_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,NICHOLSON,Hannah,VC Deal,Ma40,F\n"
)

CANONICAL_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,MERRINGTON,Hannah,VC Deal,Ma40,F\n"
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


SMITH_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,SMITH,Alex,VC Deal,Ma40,M\n"
)

OTHER_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,OTHER,Rider,Club X,Ma40,M\n"
)


def _ingest_export(factory, csv_text: str, *, event_round: int = 1, filename: str = "senior_open.csv"):
    with factory() as session:
        event = session.scalar(select(Event).where(Event.round_number == event_round))
        if event is None:
            session.add(
                Event(
                    year=2026,
                    round_number=event_round,
                    name=f"Round {event_round}",
                    status="completed",
                )
            )
            session.flush()
            event = session.scalar(select(Event).where(Event.round_number == event_round))
        assert event is not None
        export = ResultExport(
            event_id=event.id,
            filename=filename,
            csv_text=csv_text,
        )
        session.add(export)
        session.commit()
        export_id = export.id

    with factory() as session:
        export = session.get(ResultExport, export_id)
        assert export is not None
        results_repository.record_csv_version(session, export, export.csv_text)
        mark_export_ingested(session, export)
        refresh_season_from_exports(session, 2026)
        session.commit()
    return export_id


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
    assert "Preview races to update" in response.text

    teams = client.get("/admin/name-rules/teams?year=2026&active=active")
    assert teams.status_code == 200
    assert "Limited Edition Cycling" in teams.text
    assert "NICHOLSON" not in teams.text

    inactive = client.get("/admin/name-rules/riders?year=2026&active=inactive")
    assert inactive.status_code == 200
    assert "No rules match" in inactive.text
    assert "rule-reason-select" in response.text


def test_update_rider_rule_reason_from_list(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        rule = session.scalar(
            select(RiderNameRule).where(RiderNameRule.raw_last_name == "NICHOLSON")
        )
        assert rule is not None
        rule_id = rule.id

    response = client.post(
        f"/admin/name-rules/riders/{rule_id}/reason",
        data={"year": "2026", "active": "active", "reason": "MARITAL"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "msg=reason_updated" in response.headers["location"]

    with factory() as session:
        updated = session.get(RiderNameRule, rule_id)
        assert updated is not None
        assert updated.reason == "MARITAL"


def test_preview_lists_relevant_export_with_team(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    _ingest_export(factory, ALIASED_CSV)

    preview = client.post(
        "/admin/name-rules/riders/apply-preview",
        data={
            "year": "2026",
            "active": "all",
            "intent": "create",
            "raw_last_name": "NICHOLSON",
            "raw_first_name": "Hannah",
            "canonical_last_name": "MERRINGTON",
            "canonical_first_name": "Hannah",
            "reason": REASON_TYPO,
        },
    )
    assert preview.status_code == 200
    assert "VC Deal" in preview.text
    assert "name-rules-apply-dialog" in preview.text


def test_preview_only_lists_export_where_rider_appears(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    _ingest_export(factory, ALIASED_CSV, event_round=1)
    _ingest_export(factory, OTHER_CSV, event_round=2, filename="senior_open_r2.csv")

    with factory() as session:
        rows = list_exports_for_rider_rule_apply(
            session,
            2026,
            raw_last_name="NICHOLSON",
            raw_first_name="Hannah",
            canonical_last_name="MERRINGTON",
            canonical_first_name="Hannah",
        )
        assert len(rows) == 1
        assert "VC Deal" in rows[0].teams_display


def test_apply_subset_updates_one_export_and_refreshes_standings(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    export_a = _ingest_export(factory, SMITH_CSV, event_round=1, filename="senior_open.csv")
    export_b = _ingest_export(factory, SMITH_CSV, event_round=2, filename="senior_open_r2.csv")

    with factory() as session:
        standing_before = session.scalar(select(func.count()).select_from(Standing))

    apply = client.post(
        "/admin/name-rules/riders/apply",
        data={
            "year": "2026",
            "active": "all",
            "intent": "create",
            "raw_last_name": "SMITH",
            "raw_first_name": "Alex",
            "canonical_last_name": "SMITH",
            "canonical_first_name": "Alexander",
            "reason": "NICKNAME",
            "export_ids": [str(export_a)],
            "confirm_overwrite": "yes",
        },
        follow_redirects=False,
    )
    assert apply.status_code == 303

    with factory() as session:
        export_a_row = session.get(ResultExport, export_a)
        export_b_row = session.get(ResultExport, export_b)
        assert export_a_row is not None and export_b_row is not None
        df_a = pd.read_csv(StringIO(export_a_row.csv_text))
        df_b = pd.read_csv(StringIO(export_b_row.csv_text))
        assert df_a.iloc[0]["First Name"] == "Alexander"
        assert df_b.iloc[0]["First Name"] == "Alex"
        rule = session.scalar(select(RiderNameRule).where(RiderNameRule.raw_last_name == "SMITH"))
        assert rule is not None
        standing_after = session.scalar(select(func.count()).select_from(Standing))
        assert standing_after is not None and standing_after >= standing_before


def test_toggle_off_subset_reverts_selected_export_from_v1(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    export_a = _ingest_export(factory, ALIASED_CSV, event_round=1, filename="senior_open.csv")
    export_b = _ingest_export(factory, ALIASED_CSV, event_round=2, filename="senior_open_r2.csv")

    with factory() as session:
        for export_id in (export_a, export_b):
            export = session.get(ResultExport, export_id)
            assert export is not None
            results_repository.record_csv_version(session, export, CANONICAL_CSV)
            export.csv_text = CANONICAL_CSV
        refresh_season_from_exports(session, 2026)
        session.commit()
        rule = session.scalar(
            select(RiderNameRule).where(
                RiderNameRule.raw_last_name == "NICHOLSON",
                RiderNameRule.raw_first_name == "Hannah",
            )
        )
        assert rule is not None
        rule_id = rule.id

    apply = client.post(
        "/admin/name-rules/riders/apply",
        data={
            "year": "2026",
            "active": "all",
            "intent": "toggle",
            "rule_id": str(rule_id),
            "intended_active": "false",
            "raw_last_name": "NICHOLSON",
            "raw_first_name": "Hannah",
            "canonical_last_name": "MERRINGTON",
            "canonical_first_name": "Hannah",
            "export_ids": [str(export_a)],
            "confirm_overwrite": "yes",
        },
        follow_redirects=False,
    )
    assert apply.status_code == 303

    with factory() as session:
        rule = session.get(RiderNameRule, rule_id)
        assert rule is not None
        assert rule.is_active is False
        a = session.get(ResultExport, export_a)
        b = session.get(ResultExport, export_b)
        assert a is not None and b is not None
        df_a = pd.read_csv(StringIO(a.csv_text))
        df_b = pd.read_csv(StringIO(b.csv_text))
        assert df_a.iloc[0]["Last Name"] == "NICHOLSON"
        assert df_b.iloc[0]["Last Name"] == "MERRINGTON"


def test_apply_without_exports_saves_rule_no_version_bump(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    export_id = _ingest_export(factory, OTHER_CSV)

    apply = client.post(
        "/admin/name-rules/riders/apply",
        data={
            "year": "2026",
            "active": "all",
            "intent": "create",
            "raw_last_name": "NEW",
            "raw_first_name": "Person",
            "canonical_last_name": "NEWER",
            "canonical_first_name": "Person",
            "reason": REASON_TYPO,
            "export_ids": [],
        },
        follow_redirects=False,
    )
    assert apply.status_code == 303
    assert "created_no_exports" in apply.headers["location"]

    with factory() as session:
        rule = session.scalar(select(RiderNameRule).where(RiderNameRule.raw_last_name == "NEW"))
        assert rule is not None
        versions = session.scalars(
            select(ResultExportVersion).where(ResultExportVersion.export_id == export_id)
        ).all()
        assert len(versions) == 1


def test_apply_requires_confirm_overwrite_when_exports_selected(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    _ingest_export(factory, ALIASED_CSV)

    apply = client.post(
        "/admin/name-rules/riders/apply",
        data={
            "year": "2026",
            "active": "all",
            "intent": "create",
            "raw_last_name": "NICHOLSON",
            "raw_first_name": "Hannah",
            "canonical_last_name": "MERRINGTON",
            "canonical_first_name": "Hannah",
            "reason": REASON_TYPO,
            "export_ids": ["1"],
        },
        follow_redirects=False,
    )
    assert apply.status_code == 303
    assert "error=" in apply.headers["location"]


def test_create_preview_requires_reason(rules_admin_env):
    client, _ = rules_admin_env
    preview = client.post(
        "/admin/name-rules/riders/apply-preview",
        data={
            "year": "2026",
            "active": "all",
            "intent": "create",
            "raw_last_name": "A",
            "raw_first_name": "B",
            "canonical_last_name": "C",
            "canonical_first_name": "D",
        },
    )
    assert preview.status_code == 200
    assert "Select a reason" in preview.text
    assert "reason-enum-cb" in preview.text


def test_club_rule_apply_preview_and_apply(rules_admin_env):
    client, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    csv_with_lec = (
        "Pos,Last Name,First Name,Team,Category,Gender\n"
        "1,Rider,One,LEC,Ma40,M\n"
    )
    _ingest_export(factory, csv_with_lec)

    preview = client.post(
        "/admin/name-rules/teams/apply-preview",
        data={
            "year": "2026",
            "active": "all",
            "intent": "create",
            "raw_name": "LEC",
            "canonical_name": "Limited Edition Cycling",
        },
    )
    assert preview.status_code == 200
    assert "Limited Edition Cycling" in preview.text or "LEC" in preview.text

    with factory() as session:
        export = session.scalar(select(ResultExport))
        assert export is not None
        export_id = export.id

    apply = client.post(
        "/admin/name-rules/teams/apply",
        data={
            "year": "2026",
            "active": "all",
            "intent": "create",
            "raw_name": "NEWCLUB",
            "canonical_name": "New Club Canonical",
            "export_ids": [str(export_id)],
            "confirm_overwrite": "yes",
        },
        follow_redirects=False,
    )
    assert apply.status_code == 303

    with factory() as session:
        rule = session.scalar(select(ClubNameRule).where(ClubNameRule.raw_name == "NEWCLUB"))
        assert rule is not None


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


def test_no_identity_rider_rules_after_migrate(rules_admin_env):
    # Setup — fresh DB after alembic head (includes drop-identity migration).
    _, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        for rule in session.scalars(select(RiderNameRule)).all():
            assert (
                rule.raw_last_name.upper() != rule.canonical_last_name.upper()
                or rule.raw_first_name.upper() != rule.canonical_first_name.upper()
            )


def test_list_rules_hides_identity_rider_rule(rules_admin_env):
    # Setup
    _, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    with factory() as session:
        session.add(
            RiderNameRule(
                raw_last_name="MERRINGTON",
                raw_first_name="Hannah",
                canonical_last_name="MERRINGTON",
                canonical_first_name="Hannah",
                category="",
                source="manual",
            )
        )
        session.commit()
        # Run
        rows = list_rules(session, 2026, kind="rider")
        # Check
        assert not any(
            row.source == "MERRINGTON, Hannah" and row.target == "MERRINGTON, Hannah"
            for row in rows
        )


DAVID_R1_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,WILLIAMS,David,VC Deal,Ma40,M\n"
    "2,JONES,Billy,VC Deal,Ma40,M\n"
)
DAVID_R2_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,WILLIAMS,David,VC Deal,Ma40,M\n"
)


def test_scoped_rebuild_david_and_billy_do_not_cross_rounds(rules_admin_env):
    # Setup:
    _, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    export_r1 = _ingest_export(
        factory, DAVID_R1_CSV, event_round=1, filename="senior_open.csv"
    )
    export_r2 = _ingest_export(
        factory, DAVID_R2_CSV, event_round=2, filename="senior_open_r2.csv"
    )
    with factory() as session:
        david = create_or_update_rider_rule(
            session,
            raw_last_name="WILLIAMS",
            raw_first_name="David",
            canonical_last_name="WILLIAMS",
            canonical_first_name="Dave",
            reason="NICKNAME",
        )
        billy = create_or_update_rider_rule(
            session,
            raw_last_name="JONES",
            raw_first_name="Billy",
            canonical_last_name="JONES",
            canonical_first_name="Bill",
            reason="NICKNAME",
        )
        persist_rule_export_scope_for_year(
            session, kind="rider", rule_id=david.id, year=2026, export_ids=[export_r2]
        )
        persist_rule_export_scope_for_year(
            session, kind="rider", rule_id=billy.id, year=2026, export_ids=[export_r1]
        )
        rebuild_selected_exports_from_v1(session, 2026, [export_r1])
        session.commit()

    # Run:
    with factory() as session:
        r1 = session.get(ResultExport, export_r1)
        r2 = session.get(ResultExport, export_r2)
        assert r1 is not None and r2 is not None
        df1 = pd.read_csv(StringIO(r1.csv_text))
        df2 = pd.read_csv(StringIO(r2.csv_text))

    # Check:
    david_r1 = df1[df1["Last Name"] == "WILLIAMS"]
    billy_r1 = df1[df1["Last Name"] == "JONES"]
    assert david_r1.iloc[0]["First Name"] == "David"
    assert billy_r1.iloc[0]["First Name"] == "Bill"
    assert df2.iloc[0]["First Name"] == "David"


def test_backfill_scopes_rules_to_all_ingested_exports(rules_admin_env):
    # Setup:
    _, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    export_a = _ingest_export(factory, SMITH_CSV, event_round=1)
    export_b = _ingest_export(factory, SMITH_CSV, event_round=2, filename="senior_open_r2.csv")
    with factory() as session:
        rule = RiderNameRule(
            raw_last_name="SMITH",
            raw_first_name="Alex",
            canonical_last_name="SMITH",
            canonical_first_name="Alexander",
            category="",
            source="test",
        )
        session.add(rule)
        session.commit()
        rule_id = rule.id

    # Run:
    with factory() as session:
        backfill_rule_export_scopes(session)
        session.commit()
        scoped = export_ids_in_scope_for_rider_rule(session, rule_id)

    # Check:
    assert scoped == {export_a, export_b}


def test_list_races_shows_exports_with_name_not_full_scope(rules_admin_env):
    # Setup:
    _, db_path = rules_admin_env
    factory = db_session.create_session_factory(db_path)
    export_with = _ingest_export(factory, SMITH_CSV, event_round=1)
    export_without = _ingest_export(
        factory, OTHER_CSV, event_round=2, filename="senior_open_r2.csv"
    )
    with factory() as session:
        rule = create_or_update_rider_rule(
            session,
            raw_last_name="SMITH",
            raw_first_name="Alex",
            canonical_last_name="SMITH",
            canonical_first_name="Alexander",
            reason="NICKNAME",
        )
        persist_rule_export_scope_for_year(
            session,
            kind="rider",
            rule_id=rule.id,
            year=2026,
            export_ids=[export_with, export_without],
        )
        session.commit()

    # Run:
    with factory() as session:
        rule = session.scalar(select(RiderNameRule).where(RiderNameRule.raw_last_name == "SMITH"))
        assert rule is not None
        races = exports_touched_by_rider_rule(session, 2026, rule)
        rows = list_rules(session, 2026, kind="rider")
        row = next(r for r in rows if r.id == rule.id)

    # Check:
    assert [r.export_id for r in races] == [export_with]
    assert [t.export_id for t in row.touching_exports] == [export_with]