"""Where the facts live: folder paths, read-only databases and safe file lookup."""
from __future__ import annotations

import os
import sqlite3

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data")
INBOX = os.environ.get("DELAYDESK_INBOX", os.path.join(DATA, "claims", "inbox"))
ATTACH = os.environ.get("DELAYDESK_ATTACHMENTS", os.path.join(DATA, "claims", "attachments"))


def open_db(name: str) -> sqlite3.Connection:
    path = {"ops": "ops/corvia_ops.sqlite", "res": "reservations/corvia_reservations.sqlite", "fin": "finance/corvia_finance.sqlite"}[name]
    con = sqlite3.connect(f"file:{os.path.join(DATA, path)}?mode=ro", uri=True)  # read-only: tools look, they do not change records
    con.row_factory = sqlite3.Row
    return con


def file_in(folder: str, name: str) -> str | None:
    """Path of a file directly inside folder, or None. The model chooses the name, so "../eval/x" must not work."""
    path = os.path.realpath(os.path.join(folder, name))
    return path if os.path.dirname(path) == os.path.realpath(folder) and os.path.isfile(path) else None


def flight_number(text: str) -> str:
    """Flight number as the records write it: "cvr131" becomes "CVR 131"."""
    return " ".join(text.upper().replace("CVR", "CVR ").split())
