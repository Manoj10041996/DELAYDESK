"""Arithmetic and checks with no file or database access, so every rule can be tested on its own."""
from __future__ import annotations

import re

_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")
_BIC = re.compile(r"[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?")


def _compact(value: str | None) -> str:
    return "".join((value or "").split()).upper()


def iban_is_valid(iban: str | None) -> bool:
    """ISO 13616 mod-97: move the first four characters to the end, turn letters into 10 to 35, and expect remainder 1."""
    code = _compact(iban)
    return bool(_IBAN.fullmatch(code)) and int("".join(str(int(c, 36)) for c in code[4:] + code[:4])) % 97 == 1


def check_payout(payout: dict | None) -> dict:
    """Check payout details against Handbook v5 section 9. problem says what is wrong, or is None."""
    payout = payout or {}
    method, problem = payout.get("method"), None
    if method == "SEPA":
        if not iban_is_valid(payout.get("iban")):
            problem = "IBAN is missing or fails its checksum"
    elif method == "SWIFT":
        if not _BIC.fullmatch(_compact(payout.get("swift_bic"))):
            problem = "BIC is missing or malformed"
        elif not _compact(payout.get("account_number")):
            problem = "Account number is missing"
    else:
        problem = "No SEPA or SWIFT payout details"
    return {"valid": problem is None, "method": method, "problem": problem}
