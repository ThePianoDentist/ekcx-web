from __future__ import annotations

from app.participants.domain.name_normalisation import (
    LoadedRules,
    NameSuggestion,
    _dedupe_team_suggestions,
    _rider_context,
    apply_stored_rules_to_results,
    build_stored_maps,
    build_stored_maps_for_refresh,
    maps_for_accepted,
    new_suggestions,
    rule_pair_for_suggestion,
)
from app.participants.data.models import RiderNameRule


def test_stored_rider_rule_applies():
    # Setup:
    rules = LoadedRules(
        rider_rows=[],
        club_rows=[],
    )
    from app.participants.data.models import RiderNameRule

    rules.rider_rows.append(
        RiderNameRule(
            raw_last_name="BRADFORD",
            raw_first_name="Ollie",
            canonical_last_name="BRADFORD",
            canonical_first_name="Oliver",
            category="",
            source="predefined",
        )
    )
    all_results = {
        "mens": {
            "1": [
                {
                    "round": "1",
                    "last_name": "BRADFORD",
                    "first_name": "Ollie",
                    "team": "VC Deal",
                    "position": 1,
                    "points": 100,
                    "dnf": False,
                    "category": "Ma40",
                    "gender": "M",
                }
            ]
        }
    }

    # Run:
    apply_stored_rules_to_results(all_results, rules)

    # Check:
    row = all_results["mens"]["1"][0]
    assert row["first_name"] == "Oliver"


def test_maps_for_accepted_reverse_swaps_canonical():
    suggestion = NameSuggestion(
        id="new-rider:SMITH:Mike",
        kind="rider",
        reason="similarity",
        source="SMITH, Mike",
        target="SMITH, Michael",
        rounds=["1", "2"],
    )
    rider_map, _ = maps_for_accepted([suggestion], {suggestion.id}, reverse_ids={suggestion.id})
    assert rider_map[("SMITH", "Michael")] == ("SMITH", "Mike")
    forward, _ = maps_for_accepted([suggestion], {suggestion.id})
    assert forward[("SMITH", "Mike")] == ("SMITH", "Michael")


def test_build_stored_maps_for_refresh_honours_reverse():
    rules = LoadedRules(
        rider_rows=[
            RiderNameRule(
                raw_last_name="HURST",
                raw_first_name="Ann",
                canonical_last_name="HURST",
                canonical_first_name="Anne",
                category="",
                source="predefined",
            )
        ],
        club_rows=[],
    )
    stored = [
        NameSuggestion(
            id="stored-rider:HURST:Ann",
            kind="rider",
            reason="stored",
            source="HURST, Ann",
            target="HURST, Anne",
            rounds=["1"],
        )
    ]
    rider_map, _ = build_stored_maps_for_refresh(
        rules, stored, {stored[0].id}, {stored[0].id}
    )
    assert rider_map[("HURST", "Anne")] == ("HURST", "Ann")


def test_rule_pair_for_suggestion_team_reverse():
    item = NameSuggestion(
        id="new-team:Foo",
        kind="team",
        reason="similarity",
        source="VC Deal CC",
        target="VC Deal Cycling Club",
        rounds=["1"],
    )
    assert rule_pair_for_suggestion(item) == ("VC Deal CC", "VC Deal Cycling Club")
    assert rule_pair_for_suggestion(item, reverse=True) == (
        "VC Deal Cycling Club",
        "VC Deal CC",
    )


def test_maps_for_accepted_skips_unchecked_stored():
    # Setup:
    stored = [
        NameSuggestion(
            id="stored-rider:BRADFORD:Ollie",
            kind="rider",
            reason="stored",
            source="BRADFORD, Ollie",
            target="BRADFORD, Oliver",
            rounds=["1"],
        )
    ]
    # Run:
    rider_map, _ = maps_for_accepted(stored, set())
    accepted_map, _ = maps_for_accepted(stored, {stored[0].id})
    # Check:
    assert rider_map == {}
    assert accepted_map[("BRADFORD", "Ollie")] == ("BRADFORD", "Oliver")


def test_dedupe_team_suggestions_merges_case_variants():
    merged = _dedupe_team_suggestions(
        [
            NameSuggestion(
                id="new-team:VCL",
                kind="team",
                reason="similarity",
                source="VCL",
                target="VC Londres",
                rounds=["1"],
            ),
            NameSuggestion(
                id="new-team:vcl",
                kind="team",
                reason="similarity",
                source="vcl",
                target="VC Londres",
                rounds=["2", "3"],
            ),
        ],
        team_counts={"VCL": 2, "vcl": 1},
    )
    teams = [s for s in merged if s.kind == "team"]
    assert len(teams) == 1
    assert teams[0].source == "VCL"
    assert set(teams[0].rounds) == {"1", "2", "3"}


def test_similarity_suggestions_do_not_auto_apply():
    # Setup:
    rules = LoadedRules(rider_rows=[], club_rows=[])
    all_results = {
        "mens": {
            "1": [
                {
                    "round": "1",
                    "last_name": "SMITH",
                    "first_name": "Mike",
                    "team": "A",
                    "position": 1,
                    "points": 100,
                    "dnf": False,
                    "category": "",
                    "gender": "M",
                }
            ],
            "2": [
                {
                    "round": "2",
                    "last_name": "SMITH",
                    "first_name": "Michael",
                    "team": "A",
                    "position": 2,
                    "points": 94,
                    "dnf": False,
                    "category": "",
                    "gender": "M",
                }
            ],
        }
    }

    # Run:
    suggestions = new_suggestions(all_results, rules)

    # Check:
    assert all_results["mens"]["1"][0]["first_name"] == "Mike"
    assert any(s.kind == "rider" for s in suggestions)


def test_unchecked_stored_rule_dropped_for_refresh():
    # Setup:
    rules = LoadedRules(
        rider_rows=[
            RiderNameRule(
                raw_last_name="MALPASS",
                raw_first_name="JO",
                canonical_last_name="MALPASS",
                canonical_first_name="Joanne",
                category="",
                source="predefined",
            )
        ],
        club_rows=[],
    )
    stored = [
        NameSuggestion(
            id="stored-rider:MALPASS:Jo",
            kind="rider",
            reason="stored",
            source="MALPASS, Jo",
            target="MALPASS, Joanne",
            rounds=["2"],
        )
    ]

    # Run:
    accepted, _ = build_stored_maps_for_refresh(rules, stored, stored[0].id)
    ignored, _ = build_stored_maps_for_refresh(rules, stored, set())

    # Check:
    assert ("MALPASS", "Jo") in accepted
    assert ("MALPASS", "Jo") not in ignored


def test_inactive_stored_rule_skipped_in_maps():
    rules = LoadedRules(
        rider_rows=[
            RiderNameRule(
                raw_last_name="NICHOLSON",
                raw_first_name="Hannah",
                canonical_last_name="MERRINGTON",
                canonical_first_name="Hannah",
                category="",
                source="predefined",
                is_active=False,
            )
        ],
        club_rows=[],
    )
    rider_map, _ = build_stored_maps(rules)
    assert rider_map == {}


def test_rider_context_clubs_include_rounds_per_club():
    # Setup:
    all_results = {
        "womens": {
            "1": [
                {
                    "round": "1",
                    "last_name": "MALPASS",
                    "first_name": "Joanne",
                    "team": "VC Deal",
                    "position": 1,
                    "points": 100,
                    "dnf": False,
                    "category": "",
                    "gender": "W",
                }
            ],
            "2": [
                {
                    "round": "2",
                    "last_name": "MALPASS",
                    "first_name": "Jo",
                    "team": "VC Deal",
                    "position": 3,
                    "points": 90,
                    "dnf": False,
                    "category": "",
                    "gender": "W",
                },
                {
                    "round": "2",
                    "last_name": "JO",
                    "first_name": "Jo",
                    "team": "Other CC",
                    "position": 4,
                    "points": 86,
                    "dnf": False,
                    "category": "",
                    "gender": "W",
                },
            ],
        }
    }

    # Run:
    _rounds, clubs = _rider_context(all_results, ("MALPASS", "Jo"))

    # Check:
    assert clubs == ["VC Deal (2)"]
    _rounds2, clubs2 = _rider_context(all_results, ("MALPASS", "Joanne"))
    assert clubs2 == ["VC Deal (1)"]