"""Claim and attachment retrieval. Unsafe-path tests use temporary folders only."""
import json
import os
import subprocess
import sys

import pytest

from starter import sources, tools
from starter.tools import TOOLS, get_claim, read_attachment


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """An inbox and an attachments folder, with a file next to them that must stay unreachable."""
    for name, setting in (("inbox", "INBOX"), ("attachments", "ATTACH")):
        (tmp_path / name).mkdir()
        monkeypatch.setattr(sources, setting, str(tmp_path / name))
    (tmp_path / "outside.json").write_text('{"claim_id": "outside"}', encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    return tmp_path


def claim(claim_id):
    return get_claim.invoke({"claim_id": claim_id})


def attachment(file_name):
    return read_attachment.invoke({"file_name": file_name})


@pytest.mark.parametrize("prefix", ["../", "..\\", "../inbox/../", "{root}/"])
def test_files_outside_the_folders_are_unreachable(folders, prefix):
    prefix = prefix.replace("{root}", str(folders))
    assert "error" in claim(f"{prefix}outside")
    assert attachment(f"{prefix}outside.txt")["found"] is False


def link(path, target):
    """Windows needs a special privilege to create links, so these tests skip there. On Linux (CI) they must run."""
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        if os.name != "nt":
            raise
        pytest.skip("this Windows account can't create symbolic links")


def test_a_symbolic_link_cannot_lead_outside_the_folders(folders):
    link(folders / "inbox" / "outside.json", folders / "outside.json")
    link(folders / "attachments" / "innocent.txt", folders / "outside.txt")
    assert "No claim" in claim("outside")["error"]
    result = attachment("innocent.txt")
    assert result["found"] is False and "text" not in result


def test_a_linked_folder_cannot_lead_outside_either(folders):
    link(folders / "attachments" / "folder", folders)
    assert attachment("folder/outside.txt")["found"] is False
    assert attachment("folder")["found"] is False


def test_the_configured_folder_may_itself_be_a_link(folders, monkeypatch):
    """A mentor can point DELAYDESK_ATTACHMENTS at a link: that is a setting, not something the model chose."""
    (folders / "attachments" / "x.txt").write_text("hello", encoding="utf-8")
    link(folders / "shortcut", folders / "attachments")
    monkeypatch.setattr(sources, "ATTACH", str(folders / "shortcut"))
    assert attachment("x.txt")["text"] == "hello"


@pytest.mark.parametrize("content", ["{oops", "[1]", "", '{"claim_id": "CLM-OTHER"}'])
def test_a_damaged_claim_is_an_error_not_a_crash(folders, content):
    (folders / "inbox" / "CLM-1.json").write_text(content, encoding="utf-8")
    assert "not a valid claim" in claim("CLM-1")["error"]


def test_claim_id_spaces_are_ignored_and_case_is_exact():
    assert claim(" CLM-26-10484 ")["claim_id"] == "CLM-26-10484"
    assert "error" in claim("clm-26-10484")  # the same on Windows and Linux


def test_receipt_and_power_of_attorney_return_their_text():
    receipt = attachment("CLM-26-10490_receipt_1_hotel.txt")
    assert receipt["found"] is True and receipt["readable"] is True
    assert "TOTAL EUR                  128.00" in receipt["text"]
    assert "authorise Paxright Claims GmbH" in attachment("CLM-26-10544_power_of_attorney.txt")["text"]


def test_a_missing_attachment_is_not_found():
    result = attachment("CLM-26-10490_receipt_9.txt")
    assert result["found"] is False and "error" in result


@pytest.mark.parametrize(
    "name, content, reason",
    [("scan.pdf", b"%PDF-1.7", ".pdf"), ("scan", b"text", "no extension"), ("latin.txt", b"caf\xe9", "UTF-8"), ("blank.txt", b" \n", "empty")],
)
def test_an_unreadable_attachment_is_found_but_not_readable(folders, name, content, reason):
    (folders / "attachments" / name).write_bytes(content)
    result = attachment(name)
    assert result["found"] is True and result["readable"] is False
    assert reason in result["error"] and "text" not in result


def test_every_attachment_listed_on_a_public_claim_is_readable():
    names = [n for f in os.listdir(tools.INBOX) for n in claim(f.removesuffix(".json"))["attachments"]]
    assert names and all(attachment(n)["readable"] for n in names)


def test_environment_variables_choose_the_folders(folders):
    """Mentors point the agent at a hidden inbox this way."""
    (folders / "inbox" / "CLM-X.json").write_text(json.dumps({"claim_id": "CLM-X"}), encoding="utf-8")
    (folders / "attachments" / "x.txt").write_text("hello", encoding="utf-8")
    env = {**os.environ, "DELAYDESK_INBOX": str(folders / "inbox"), "DELAYDESK_ATTACHMENTS": str(folders / "attachments")}
    code = (
        "from starter.tools import get_claim, read_attachment as r;"
        "print(get_claim.invoke({'claim_id': 'CLM-X'})['claim_id'], r.invoke({'file_name': 'x.txt'})['text'])"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=tools.ROOT, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["CLM-X", "hello"]


def test_both_tools_are_registered():
    assert {"get_claim", "read_attachment"} <= {t.name for t in TOOLS}
