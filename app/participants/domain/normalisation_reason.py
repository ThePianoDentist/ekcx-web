"""Why a rider name rule maps raw spelling → canonical spelling."""

from __future__ import annotations

from enum import Enum
from typing import Optional

from scripts.generate_standings_2025 import (
    NAME_VARIATIONS,
    are_names_similar,
    are_same_surname_forenames_similar,
    levenshtein_distance,
    normalize_first_name,
    normalize_name,
)


class NormalisationReason(str, Enum):
    MARITAL = "MARITAL"
    TYPO = "TYPO"
    NICKNAME = "NICKNAME"


NORMALISATION_REASON_LABELS: dict[NormalisationReason, str] = {
    NormalisationReason.TYPO: "Typo",
    NormalisationReason.NICKNAME: "Nickname",
    NormalisationReason.MARITAL: "Marital name change",
}


def normalisation_reason_choices() -> list[tuple[str, str]]:
    """Enum value and admin label for forms."""
    return [(member.value, NORMALISATION_REASON_LABELS[member]) for member in NormalisationReason]


def parse_normalisation_reason(value: str | None) -> Optional[NormalisationReason]:
    if not value or not str(value).strip():
        return None
    try:
        return NormalisationReason(str(value).strip().upper())
    except ValueError:
        return None


def _upper(value: str) -> str:
    return value.upper().strip()


def _identity_rule(raw_last: str, raw_first: str, canon_last: str, canon_first: str) -> bool:
    return _upper(raw_last) == _upper(canon_last) and _upper(raw_first) == _upper(canon_first)


def _forename_in_variations(first_a: str, first_b: str) -> bool:
    a, b = _upper(first_a), _upper(first_b)
    if a in NAME_VARIATIONS and b in NAME_VARIATIONS[a]:
        return True
    if b in NAME_VARIATIONS and a in NAME_VARIATIONS[b]:
        return True
    return False


def _forename_is_nickname(raw_first: str, canon_first: str) -> bool:
    if _forename_in_variations(raw_first, canon_first):
        return True
    if are_same_surname_forenames_similar(raw_first, canon_first):
        if are_names_similar(raw_first, canon_first, allow_typos=False):
            return True
        a, b = _upper(raw_first), _upper(canon_first)
        if a == b:
            return False
        shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
        if longer.startswith(shorter) and len(longer) - len(shorter) >= 2:
            return True
    return False


def _forename_is_typo(raw_first: str, canon_first: str) -> bool:
    if _upper(raw_first) == _upper(canon_first):
        return False
    return are_same_surname_forenames_similar(raw_first, canon_first)


def _surname_is_typo(raw_last: str, canon_last: str) -> bool:
    if _upper(raw_last) == _upper(canon_last):
        return False
    if are_names_similar(raw_last, canon_last, allow_typos=True):
        return True
    a, b = _upper(raw_last), _upper(canon_last)
    if min(len(a), len(b)) >= 4 and levenshtein_distance(a, b) == 1:
        return True
    return False


def _surname_marital_style(raw_last: str, canon_last: str) -> bool:
    a, b = _upper(raw_last), _upper(canon_last)
    if a == b:
        return False
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if longer.startswith(shorter + "-") or longer.startswith(shorter + " "):
        return True
    if not _surname_is_typo(raw_last, canon_last):
        dist = levenshtein_distance(a, b)
        if dist > 1 and len(a) >= 4 and len(b) >= 4:
            return True
    return False


def infer_rider_normalisation_reason(
    raw_last: str,
    raw_first: str,
    canon_last: str,
    canon_first: str,
) -> Optional[NormalisationReason]:
    """Best-effort classification for a rider merge rule (None if spelling-only identity)."""
    raw_last_n = normalize_name(raw_last)
    raw_first_n = normalize_first_name(raw_first)
    canon_last_n = normalize_name(canon_last)
    canon_first_n = normalize_first_name(canon_first)

    if _identity_rule(raw_last_n, raw_first_n, canon_last_n, canon_first_n):
        return None

    last_same = _upper(raw_last_n) == _upper(canon_last_n)
    first_same = _upper(raw_first_n) == _upper(canon_first_n)

    if last_same and not first_same:
        if _forename_is_nickname(raw_first_n, canon_first_n):
            return NormalisationReason.NICKNAME
        if _forename_is_typo(raw_first_n, canon_first_n):
            return NormalisationReason.TYPO
        return NormalisationReason.NICKNAME

    if first_same and not last_same:
        if _surname_is_typo(raw_last_n, canon_last_n):
            return NormalisationReason.TYPO
        if _surname_marital_style(raw_last_n, canon_last_n):
            return NormalisationReason.MARITAL
        return NormalisationReason.MARITAL

    # Both names differ
    if _surname_is_typo(raw_last_n, canon_last_n):
        return NormalisationReason.TYPO
    if _forename_is_nickname(raw_first_n, canon_first_n):
        return NormalisationReason.NICKNAME
    if _forename_is_typo(raw_first_n, canon_first_n):
        return NormalisationReason.TYPO
    return NormalisationReason.MARITAL