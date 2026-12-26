"""Claim and attachment retrieval: configurable folders, and no way out of them."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from starter import sources
from starter.tools import get_claim, read_attachment

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """A temporary inbox and attachments folder beside a stand-in answer key. The real eval/ is never touched."""
    for name in ("inbox", "attachments", "eval"):
        (tmp_path / name).mkdir()
    (tmp_path / "eval" / "gold.json").write_text('{"secret": true}', encoding="utf-8")
    (tmp_path / "inbox" / "CLM-1.json").write_text('{"claim_id": "CLM-1"}', encoding="utf-8")
    monkeypatch.setattr(sources, "INBOX", str(tmp_path / "inbox"))
    monkeypatch.setattr(sources, "ATTACH", str(tmp_path / "attachments"))
    return tmp_path


def escapes(folder: Path, target: str) -> list[str]:
    return [f"../eval/{target}", f"..\\eval\\{target}", str(folder / "eval" / target), f"x/../../eval/{target}"]


def test_get_claim_cannot_leave_the_inbox(folders):
    assert get_claim.invoke({"claim_id": "CLM-1"}) == {"claim_id": "CLM-1"}
    for claim_id in escapes(folders, "gold"):
        assert set(get_claim.invoke({"claim_id": claim_id})) == {"error"}, claim_id


def test_read_attachment_cannot_leave_the_attachments_folder(folders):
    for name in [*escapes(folders, "gold.json"), "..", ".", ""]:
        result = read_attachment.invoke({"file_name": name})
        assert result == {"found": False, "file_name": name}


def test_environment_variables_select_the_folders(folders):
    (folders / "attachments" / "note.txt").write_text("Zoë", encoding="utf-8")
    code = ("import json; from starter.tools import get_claim, read_attachment; "
            "print(json.dumps([get_claim.invoke({'claim_id': 'CLM-1'}), read_attachment.invoke({'file_name': 'note.txt'})]))")
    env = {**os.environ, "DELAYDESK_INBOX": str(folders / "inbox"), "DELAYDESK_ATTACHMENTS": str(folders / "attachments")}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    claim, note = json.loads(out)
    assert claim == {"claim_id": "CLM-1"}
    assert note == {"found": True, "file_name": "note.txt", "text": "Zoë", "receipt": None}


def test_receipt_lines_total_and_currency_are_parsed():
    receipt = read_attachment.invoke({"file_name": "CLM-26-10610_receipt_1_meal.txt"})["receipt"]
    assert receipt == {
        "currency": "EUR", "total": 18.10, "nights": None, "lines_match_total": True,
        "lines": [{"description": "Sandwich", "amount": 8.50}, {"description": "Water", "amount": 3.20},
                  {"description": "Beer 0.5l", "amount": 6.40}],
    }


def test_hotel_receipt_reports_the_nights():
    receipt = read_attachment.invoke({"file_name": "CLM-26-10490_receipt_1_hotel.txt"})["receipt"]
    assert (receipt["total"], receipt["nights"]) == (128.00, 1)


def test_an_unreadable_receipt_line_is_flagged(folders):
    text = "Date: 01.12.2026\n-----\nSoup      8.00\nW#ne      ?.40\n-----\nTOTAL EUR      14.40\n"
    (folders / "attachments" / "r.txt").write_text(text, encoding="utf-8")
    receipt = read_attachment.invoke({"file_name": "r.txt"})["receipt"]
    assert receipt["lines"] == [{"description": "Soup", "amount": 8.00}]
    assert receipt["lines_match_total"] is False


def test_other_attachments_have_text_but_no_receipt():
    result = read_attachment.invoke({"file_name": "CLM-26-10544_power_of_attorney.txt"})
    assert "Paxright Claims GmbH" in result["text"]
    assert result["receipt"] is None
