"""Shared fixture: a made-up claim about a real booking, so the rules run on the real records."""
import json

import pytest

from starter import sources

GOOD_IBAN = "DE89370400440532013000"  # the standard documentation example


@pytest.fixture
def make_claim(tmp_path, monkeypatch):
    inbox, attachments = tmp_path / "inbox", tmp_path / "attachments"
    inbox.mkdir()
    attachments.mkdir()
    monkeypatch.setattr(sources, "INBOX", str(inbox))
    monkeypatch.setattr(sources, "ATTACH", str(attachments))

    def make(pnr="CAMNH3", names=(("Julien", "Laurent"),), files=None, **fields):
        for name, text in (files or {}).items():
            (attachments / name).write_text(text, encoding="utf-8")
        claim = {
            "claim_id": "TEST-1", "received_utc": "2026-12-11T09:00:00Z", "booking_reference": pnr, "flight_number": "CVR 121",
            "flight_date": "2026-11-03", "passengers": [{"first_name": f, "last_name": n} for f, n in names], "issue_type": "delay",
            "expenses": [], "attachments": list(files or {}), "payout": {"method": "SEPA", "account_holder": " ".join(names[0]) if names else "Nobody", "iban": GOOD_IBAN},
            "agency": None, "message": "", "language": "en", **fields}
        (inbox / "TEST-1.json").write_text(json.dumps(claim), encoding="utf-8")
        return "TEST-1"

    return make
