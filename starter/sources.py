"""Where the data lives and how to read it. Shared by every tool module; nothing here is a tool."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data")
INBOX = os.environ.get("DELAYDESK_INBOX", os.path.join(DATA, "claims", "inbox"))
ATTACH = os.environ.get("DELAYDESK_ATTACHMENTS", os.path.join(DATA, "claims", "attachments"))


def open_db(name: str) -> sqlite3.Connection:
    path = {"ops": "ops/corvia_ops.sqlite", "res": "reservations/corvia_reservations.sqlite", "fin": "finance/corvia_finance.sqlite"}[name]
    con = sqlite3.connect(f"file:{os.path.join(DATA, path)}?mode=ro", uri=True)  # read-only: tools look, they do not change records
    con.row_factory = sqlite3.Row
    return con


def read_file_in(folder: str, name: str) -> bytes | None:
    """The contents of a file directly inside folder, or None if there isn't one.

    The model supplies the name, so it is only compared with the folder's own listing, never used as a path until it
    matches. A listed name has no slashes, so "../" and full paths can't reach another folder such as eval/. A symbolic link is
    only followed when the real file is in the folder too."""
    if name not in os.listdir(folder):
        return None
    folder = os.path.realpath(folder)
    path = os.path.realpath(os.path.join(folder, name))
    if os.path.dirname(path) != folder or not os.path.isfile(path):
        return None
    with open(path, "rb") as fh:
        return fh.read()


def load_claim(claim_id: str) -> dict:
    """The claim form, or {"error": ...}."""
    claim_id = claim_id.strip()
    raw = read_file_in(INBOX, f"{claim_id}.json")
    if raw is None:
        return {"error": f"No claim {claim_id} in the inbox"}
    try:
        claim = json.loads(raw.decode("utf-8"))
    except ValueError:  # bad JSON or bad UTF-8
        claim = None
    if not isinstance(claim, dict) or claim.get("claim_id") != claim_id:
        return {"error": f"The file for {claim_id} is not a valid claim"}
    return claim


def load_attachment(file_name: str) -> dict:
    """The text of an attachment. A missing file and an unreadable one give different results."""
    file_name = file_name.strip()
    raw = read_file_in(ATTACH, file_name)
    if raw is None:
        return {"found": False, "file_name": file_name, "error": "No attachment with this name"}
    extension = os.path.splitext(file_name)[1].lower()
    text, error = None, None
    if extension != ".txt":
        error = f"Unsupported format ({extension or 'no extension'}): only .txt can be read"
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            error = "The file is not UTF-8 text"
        else:
            if not text.strip():
                error = "The file is empty"
    if error:
        return {"found": True, "readable": False, "file_name": file_name, "error": error}
    return {"found": True, "readable": True, "file_name": file_name, "text": text}


def flight_number(text: str) -> str | None:
    """The flight number as the databases write it: "cvr-0121" and "121" become "CVR 121". None if it isn't a Corvia number."""
    match = re.fullmatch(r"(?:CVR)?[\s-]*0*([1-9][0-9]*)", text.strip().upper())
    return f"CVR {match[1]}" if match else None


def is_date(text: str) -> bool:
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def find_flight(flight_no: str, dep_date_local: str) -> dict:
    """One row of the flights table with "found": true, or {"found": false}, with an "error" when the question itself is invalid."""
    number = flight_number(flight_no)
    if number is None:
        return {"found": False, "error": f"{flight_no!r} is not a Corvia flight number such as CVR 131"}
    dep_date_local = dep_date_local.strip()
    if not is_date(dep_date_local):
        return {"found": False, "error": f"{dep_date_local!r} is not a date written as YYYY-MM-DD"}
    with closing(open_db("ops")) as con:
        row = con.execute("select * from flights where flight_no = ? and dep_date_local = ?", (number, dep_date_local)).fetchone()
    if row is None:
        return {"found": False, "flight_no": number, "dep_date_local": dep_date_local}
    return {"found": True, **dict(row)}


def parse_utc(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def format_utc(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def minutes_between(start: str | None, end: str | None) -> int | None:
    """Whole minutes from one UTC timestamp to another (None if either is missing)."""
    if not start or not end:
        return None
    return round((parse_utc(end) - parse_utc(start)).total_seconds() / 60)
