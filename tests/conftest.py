"""Shared fixture: a made-up claim about a real booking, so the rules run on the real records."""
import json

import pytest

from corvia import services
from starter import sources
from starter.approval import check_edit
from starter.decision import validate
from starter.recorder import now, record_decision
from starter.sources import load_claim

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
        (inbox / f"{claim['claim_id']}.json").write_text(json.dumps(claim), encoding="utf-8")
        return claim["claim_id"]

    return make


@pytest.fixture
def run_folder(tmp_path, monkeypatch):
    """A temporary run folder. Nothing is written until something is recorded, paid or sent."""
    monkeypatch.setattr(services, "ROOT", str(tmp_path))
    monkeypatch.setenv("DELAYDESK_RUN", "test")
    return tmp_path / "runs/test"


@pytest.fixture
def decided(run_folder):
    """Record a claim's decision as submit_decision does, with the officer's approval or edit when it needs one."""
    def record(claim_id, answers=None, **edit):
        inputs = {"alcohol": [], "quotes": [], "conflict": None, "answers": {q: {"answer": str(a), "value": a, "at": now()} for q, a in (answers or {}).items()}}
        validated = validate(claim_id, inputs)
        final, signoff = validated["decision"], None
        if edit or validated["must_sign"]:
            action = "edit" if edit else "approve"
            final, problem = check_edit({**final, **edit}, final, len(load_claim(claim_id)["passengers"]))
            assert problem is None, problem
            signoff = {"revision": validated["revision"], "action": action, "decision": final, "note": None, "at": now()}
            final = {**final, "officer_reviewed": True, "officer_action": action}
        assert record_decision({"claim_id": claim_id, "decision": final, "authorization": {
            "proposal": validated["decision"], "officer": signoff, **{k: validated[k] for k in ("matrix", "inputs", "rejections", "revision")}}})
        return claim_id
    return record
