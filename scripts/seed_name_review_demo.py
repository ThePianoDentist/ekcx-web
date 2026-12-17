#!/usr/bin/env python3
"""Seed a throwaway DB + admin user for the name-review UI demo.

Usage (from ekcx-web/):

  export EKCX_DB_PATH=local/name_review_demo.sqlite3
  export EKCX_RESULTS_ROOT=local/demo_results
  export EKCX_SESSION_SECRET=dev-only-change-me
  make db-upgrade
  uv run python scripts/seed_name_review_demo.py
  uv run uvicorn main:app --host 127.0.0.1 --port 8765

Then log in at /admin/login as demo@local.test / demo-review-pass and open the printed review URL.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.env import load_local_env

load_local_env()

from sqlalchemy import delete, select

from app.events.data import models as events_models  # noqa: F401
from app.participants.data import models as participants_models  # noqa: F401
from app.results.data import models as results_models  # noqa: F401
from app.standings.data import models as standings_models  # noqa: F401
from app.users.data import models as users_models  # noqa: F401

import os

from app.db import DEFAULT_DB_PATH
from app.db.session import create_session_factory
from app.events.data.models import Event
from app.participants.data.models import RiderNameRule
from app.results.data.models import ResultExport
from app.results.data.repository import INGEST_STATUS_INGESTED, INGEST_STATUS_PENDING_REVIEW
from app.users.data import repository as users_repo
from app.users.domain.auth import hash_password, normalize_email

DEMO_EMAIL = "demo@local.test"
DEMO_PASSWORD = "demo-review-pass"

R1_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,SMITH,Michael,VC Deal,Ma40,M\n"
    "2,HURST,Ann,VC Deal,Ma40,F\n"
)
R2_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,SMITH,Mike,VC Deal CC,Ma40,M\n"
    "2,HURST,Ann,VC Deal,Ma40,F\n"
)
WOMENS_R1_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,MASON,Ana,4T+ Cyclopark,Junior,W\n"
)
WOMENS_R4_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,MASON,Anna,4T,Junior,W\n"
)
YOUTH_R2_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,LAWTON,Elisah,Southborough & District Whls,Youth U14,M\n"
)
YOUTH_R4_CSV = (
    "Pos,Last Name,First Name,Team,Category,Gender\n"
    "1,LAWTON,Elijah,Southborough & District Whls,Youth U16,M\n"
)


def main() -> int:
    db_path = Path(os.environ.get("EKCX_DB_PATH", DEFAULT_DB_PATH))
    factory = create_session_factory(db_path)

    with factory() as session:
        session.execute(delete(ResultExport))
        session.execute(delete(RiderNameRule))
        session.execute(delete(Event))
        session.flush()

        for rnd in (1, 2, 4):
            session.add(
                Event(
                    year=2026,
                    round_number=rnd,
                    name=f"Demo round {rnd}",
                    status="completed",
                )
            )
        session.flush()

        e1 = session.scalar(select(Event).where(Event.round_number == 1))
        e2 = session.scalar(select(Event).where(Event.round_number == 2))
        e4 = session.scalar(select(Event).where(Event.round_number == 4))
        assert e1 is not None and e2 is not None and e4 is not None

        session.add(
            ResultExport(
                event_id=e1.id,
                filename="EKCX 2026 Demo R1 Elite Open-r5-.csv",
                csv_text=R1_CSV,
                ingest_status=INGEST_STATUS_INGESTED,
            )
        )
        session.add(
            ResultExport(
                event_id=e1.id,
                filename="EKCX 2026 Demo R1 Elite Women-r5-.csv",
                csv_text=WOMENS_R1_CSV,
                ingest_status=INGEST_STATUS_INGESTED,
            )
        )
        session.add(
            ResultExport(
                event_id=e2.id,
                filename="EKCX 2026 Demo R2 Youth-r3-.csv",
                csv_text=YOUTH_R2_CSV,
                ingest_status=INGEST_STATUS_INGESTED,
            )
        )
        pending = ResultExport(
            event_id=e2.id,
            filename="EKCX 2026 Demo R2 Elite Open-r5-.csv",
            csv_text=R2_CSV,
            ingest_status=INGEST_STATUS_PENDING_REVIEW,
        )
        session.add(pending)
        pending_womens = ResultExport(
            event_id=e4.id,
            filename="EKCX 2026 Lydden R4 Elite Women-r5-.csv",
            csv_text=WOMENS_R4_CSV,
            ingest_status=INGEST_STATUS_PENDING_REVIEW,
        )
        session.add(pending_womens)
        pending_youth = ResultExport(
            event_id=e4.id,
            filename="EKCX 2026 Lydden R4 Youth-r3-.csv",
            csv_text=YOUTH_R4_CSV,
            ingest_status=INGEST_STATUS_PENDING_REVIEW,
        )
        session.add(pending_youth)
        session.add(
            RiderNameRule(
                raw_last_name="HURST",
                raw_first_name="Ann",
                canonical_last_name="HURST",
                canonical_first_name="Anne",
                category="",
                source="demo",
            )
        )

        if users_repo.find_by_email(session, normalize_email(DEMO_EMAIL)) is None:
            users_repo.create_user(
                session,
                normalize_email(DEMO_EMAIL),
                hash_password(DEMO_PASSWORD),
            )

        session.commit()
        export_id = pending.id
        womens_export_id = pending_womens.id
        youth_export_id = pending_youth.id

    print(f"Seeded {db_path}")
    print(f"Admin: {DEMO_EMAIL} / {DEMO_PASSWORD}")
    print(f"Review (mens R2): http://127.0.0.1:8765/admin/results/exports/{export_id}/review?year=2026")
    print(
        f"Review (womens R4 Anna/Ana): "
        f"http://127.0.0.1:8765/admin/results/exports/{womens_export_id}/review?year=2026"
    )
    print(
        f"Review (youth R4 Elijah only): "
        f"http://127.0.0.1:8765/admin/results/exports/{youth_export_id}/review?year=2026"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())