from app.events.data.models import Event
from app.participants.data.models import RiderNameRule
from app.participants.domain.rule_admin import _rider_rule_matches_csv
from app.results.domain.export_link_label import export_link_label
from app.results.domain.ingest_review import names_in_csv


def test_export_link_label_format():
    event = Event(
        year=2026,
        round_number=2,
        name="Round 2: Duke of York",
        location="Duke of York",
    )
    label = export_link_label(event, "2026-10-18-EKCX 2026 Duke of York R2 Womens-r5-.xlsx")
    assert label == "2026_2_duke_of_york_womens"


def test_rider_touch_only_when_raw_name_in_csv():
    rule = RiderNameRule(
        raw_last_name="NICHOLSON",
        raw_first_name="Hannah",
        canonical_last_name="MERRINGTON",
        canonical_first_name="Hannah",
        category="",
        source="test",
    )
    canonical_csv = (
        "Pos,Last Name,First Name,Team\n1,MERRINGTON,Hannah,VC\n"
    )
    raw_csv = "Pos,Last Name,First Name,Team\n1,NICHOLSON,Hannah,VC\n"
    assert not _rider_rule_matches_csv(rule, names_in_csv(canonical_csv))
    assert _rider_rule_matches_csv(rule, names_in_csv(raw_csv))