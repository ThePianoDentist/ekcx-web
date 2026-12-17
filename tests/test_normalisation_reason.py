from __future__ import annotations

from app.participants.data.seed_rules import PREDEFINED_RIDER_RULES
from app.participants.domain.normalisation_reason import (
    NormalisationReason,
    infer_rider_normalisation_reason,
)


def test_hannah_nicholson_is_marital_not_typo():
    reason = infer_rider_normalisation_reason(
        "NICHOLSON",
        "Hannah",
        "MERRINGTON",
        "Hannah",
    )
    assert reason == NormalisationReason.MARITAL


def test_predefined_rider_rules_are_merges_with_reason():
    for raw, canon, _category in PREDEFINED_RIDER_RULES:
        assert raw[0].upper() != canon[0].upper() or raw[1].upper() != canon[1].upper()
        reason = infer_rider_normalisation_reason(raw[0], raw[1], canon[0], canon[1])
        assert reason in NormalisationReason


def test_nickname_and_typo_examples():
    assert (
        infer_rider_normalisation_reason("BRADFORD", "OLLIE", "BRADFORD", "Oliver")
        == NormalisationReason.NICKNAME
    )
    assert (
        infer_rider_normalisation_reason("BURT", "RANDOLPOH", "BURT", "Randolph")
        == NormalisationReason.TYPO
    )
    assert (
        infer_rider_normalisation_reason("MERINGTON", "Hannah", "MERRINGTON", "Hannah")
        == NormalisationReason.TYPO
    )