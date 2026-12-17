from __future__ import annotations

import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.db import session as db_session
from app.users.domain.auth import authenticate, normalize_email
from app.users.interfaces.scripts import create_admin

PASSWORD_LINE_RE = re.compile(r"Password \(send securely; shown once\): (.+)")
ADMIN_EMAIL = "admin-replace@ekcx.test"


@pytest.fixture
def admin_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "test.sqlite3"
    monkeypatch.setenv("EKCX_DB_PATH", str(db_path))
    db_session._session_factory = None

    root = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(root / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")

    db_session._session_factory = db_session.create_session_factory(db_path)
    yield db_path
    db_session._session_factory = None


def _password_from_stdout(capsys: pytest.CaptureFixture[str]) -> str:
    match = PASSWORD_LINE_RE.search(capsys.readouterr().out)
    assert match is not None
    return match.group(1)


def test_create_admin_replaces_existing_password(admin_db: Path, capsys: pytest.CaptureFixture[str]):
    assert create_admin.main([ADMIN_EMAIL]) == 0
    first_password = _password_from_stdout(capsys)

    assert create_admin.main([ADMIN_EMAIL]) == 0
    captured = capsys.readouterr()
    second_password = PASSWORD_LINE_RE.search(captured.out)
    assert second_password is not None
    assert "Replaced admin password:" in captured.out
    assert second_password.group(1) != first_password

    factory = db_session.get_session_factory()
    with factory() as session:
        email = normalize_email(ADMIN_EMAIL)
        assert authenticate(session, email, first_password) is None
        assert authenticate(session, email, second_password.group(1)) is not None