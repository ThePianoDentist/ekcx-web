from __future__ import annotations

import re

from app.users.domain.generate_password import generate_admin_password, _wordlist

PASSWORD_RE = re.compile(r"^[a-z]+-[a-z]+-[a-z]+-\d{2}$")


def test_generate_admin_password_format():
    password = generate_admin_password()
    assert PASSWORD_RE.match(password)
    parts = password.split("-")
    assert len(parts) == 4
    assert parts[0] in _wordlist()
    assert parts[1] in _wordlist()
    assert parts[2] in _wordlist()
    assert 0 <= int(parts[3]) <= 99