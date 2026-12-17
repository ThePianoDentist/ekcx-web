from __future__ import annotations

import secrets
from functools import lru_cache
from importlib.resources import files


@lru_cache(maxsize=1)
def _wordlist() -> tuple[str, ...]:
    path = files(__package__).joinpath("eff_large_wordlist.txt")
    text = path.read_text(encoding="utf-8")
    words = [line.split("\t", 1)[1].strip() for line in text.splitlines() if line.strip()]
    if len(words) < 1000:
        raise RuntimeError("EFF wordlist is missing or truncated")
    return tuple(words)


def generate_admin_password() -> str:
    """Return three random EFF words plus two random digits (e.g. acrobat-uncle-uncut-07)."""
    words = _wordlist()
    picks = (secrets.choice(words) for _ in range(3))
    digits = f"{secrets.randbelow(100):02d}"
    return f"{'-'.join(picks)}-{digits}"