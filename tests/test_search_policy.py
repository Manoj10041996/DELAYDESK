"""MK-8: search Handbook v5 and the regulation texts, and nothing else."""
import json

import pytest

from starter import policy
from starter.policy import search_policy


def search(query):
    return search_policy.invoke({"query": query})


def titles(query, kind="handbook"):
    return [r["section"] for r in search(query)[kind]]


@pytest.mark.parametrize("query, section", [
    ("how is arrival delay measured, touchdown or door open", "4.1 Delay"),
    ("missed connection on one booking", "4.2 Connections"),
    ("how much notice before a cancellation", "4.3 Cancellation"),
    ("passenger refused at the gate without a visa", "4.4 Denied boarding"),
    ("compensation amounts by distance", "5. Compensation amounts"),
    ("late inbound aircraft extraordinary circumstances", "6. Extraordinary circumstances"),
    ("meal and hotel caps", "7. Care (meals, hotel, transport)"),
    ("when must an officer sign off", "8. Approval matrix (officer sign-off)"),
    ("IBAN checksum fails", "9. Payout details"),
    ("codeshare operated by Tejaswi", "3.2 Codeshare flights operated by Tejaswi Airlines"),
])
def test_a_question_finds_its_handbook_section(query, section):
    assert section in titles(query)[:2]


def test_numbered_references_come_first():
    assert titles("section 4.3")[0] == "4.3 Cancellation"
    assert titles("§7")[0].startswith("7. Care")
    assert titles("section 4") == ["4.1 Delay", "4.2 Connections", "4.3 Cancellation", "4.4 Denied boarding"]
    assert titles("Article 7(2) reduction", "regulation")[0] == "Article 7: Right to compensation"
    assert "C-452/13" in titles("C-452/13", "regulation")[0]


def test_a_reason_code_is_found():
    assert "10. Outcomes and reason codes" in titles("CANCELLATION_NOTICE_14D") + titles("SEPARATE_BOOKINGS")
    assert "MISSING_POA" in json.dumps(search("MISSING_POA")["handbook"])


def test_the_whole_section_is_returned():
    text = search("section 7")["handbook"][0]["text"]
    assert "EUR 160 per room per night" in text and "Alcohol is never reimbursed" in text and "month of the flight" in text


def test_the_superseded_handbook_is_never_used():
    assert not any("SUPERSEDED" in path or "v4" in path for path in policy.DOCUMENTS)
    for query in ("officer sign-off threshold", "on-block time arrival delay", "hotel cap per night", "SUPERSEDED version 4.2"):
        result = search(query)
        assert {r["document"] for r in result["handbook"] + result["regulation"]} <= {d[1] for d in policy.DOCUMENTS.values()}
        assert "EUR 140 per room" not in json.dumps(result)


def test_only_the_approved_documents_are_read(monkeypatch):
    opened = []
    real = policy.read_document
    monkeypatch.setattr(policy, "read_document", lambda path: opened.append(path) or real(path))
    policy.sections.cache_clear()
    search("delay")
    policy.sections.cache_clear()
    assert opened == list(policy.DOCUMENTS)
    assert all(path.startswith(("company/claims_handbook_v5", "regulation/")) for path in opened)


@pytest.mark.parametrize("query", ["", "   ", "the of and", "zebra xylophone", "section 99"])
def test_nothing_found_is_said_plainly(query):
    result = search(query)
    assert result["found"] is False and result["handbook"] == [] and result["regulation"] == []


def test_results_stay_small():
    result = search("compensation for a delay or cancellation")
    assert len(result["handbook"]) <= 3 and len(result["regulation"]) <= 2
