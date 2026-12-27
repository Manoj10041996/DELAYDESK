"""Writes everything a run keeps about its claims. The batch runner and the officer console both go through here.

decided/<claim>.json holds the decision and its authorization in one file, so a crash keeps both or neither. decisions.jsonl is only a
copy for the scorer: it is rebuilt from those files, so it can't miss, repeat or invent a decision. Neither file authorizes anything
by itself: ask starter.decision.is_authorized() before acting on a decision.

actions/<claim>.json holds what carrying out the decision takes, and how far it got (see starter/actions.py)."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone

from corvia.schema import Decision
from corvia.services import run_dir

VERSION = 1
_writing = threading.Lock()


class DamagedRecord(ValueError):
    """The saved record can't be trusted. It is never repaired or replaced automatically."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def sealed(record: dict) -> dict:
    """The record with a checksum, which shows later whether the file was cut short or changed."""
    content = {k: v for k, v in record.items() if k != "checksum"}
    return {**content, "checksum": digest(content)}


def _path(*parts: str) -> str:
    return os.path.join(run_dir(), *parts)


def _write_temporary(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.{uuid.uuid4().hex}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())  # on disk before it gets its final name
    return temporary


def _replace(path: str, text: str) -> None:
    temporary = _write_temporary(path, text)
    for attempt in range(40):
        try:
            return os.replace(temporary, path)
        except PermissionError:  # Windows: another process has the file open for a moment
            if attempt == 39:
                raise
            time.sleep(0.05)


# ------------------------------------------------------------------ decisions
def load_record(claim_id: str) -> dict | None:
    """The saved record, None when there isn't one, or DamagedRecord."""
    return _load("decided", claim_id)


def _load(folder: str, claim_id: str) -> dict | None:
    try:
        with open(_path(folder, f"{claim_id}.json"), encoding="utf-8") as fh:
            record = json.load(fh)
    except FileNotFoundError:
        return None
    except ValueError:
        record = None
    if not isinstance(record, dict) or record.get("version") != VERSION or sealed(record) != record or record.get("claim_id") != claim_id:
        raise DamagedRecord(f"The saved record of {claim_id} is damaged or was made by an older version. Someone must look at it")
    return record


def recorded_decision(claim_id: str) -> dict | None:
    record = load_record(claim_id)
    return record and record["decision"]


def record_decision(entry: dict) -> bool:
    """Save {"claim_id", "decision", "authorization"} once. False when the claim already has a record, whatever its state.

    The complete file appears under its name in one step, and only if that name is free, even when two processes try at once."""
    path = _path("decided", f"{entry['claim_id']}.json")
    temporary = _write_temporary(path, json.dumps(sealed({"version": VERSION, "recorded_at": now(), **entry}), ensure_ascii=False, indent=2))
    try:
        os.link(temporary, path)
    except FileExistsError:
        return False
    finally:
        os.remove(temporary)
    forget_hold(entry["claim_id"])
    return True


def _valid_decisions() -> dict[str, dict]:
    folder, found = _path("decided"), {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json"):
            try:
                found[name[:-5]] = Decision(**{**recorded_decision(name[:-5]), "letter": _sent_letter(name[:-5])}).model_dump()
            except ValueError:  # damaged: reported when its own claim is handled
                continue
    return found


def _sent_letter(claim_id: str) -> str | None:
    """The text of the letter once it is known to be sent. The recorded decision itself never changes."""
    try:
        letter = (load_actions(claim_id) or {}).get("letter") or {}
    except DamagedRecord:
        return None
    return letter["body"] if letter.get("state") == "sent" else None


def sync_decisions() -> list[str]:
    """Rebuild decisions.jsonl from the records, one row each, and return the claims in it."""
    path = _path("decisions.jsonl")
    with _writing:
        while True:
            decisions = _valid_decisions()
            text = "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in decisions.values())
            old = None
            if os.path.exists(path):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    old = fh.read()
            if text == (old or ""):
                return list(decisions)
            _keep_unproven(old or "", decisions)
            _replace(path, text)
            # Look again: another process may have added a record, or replaced the file, in the meantime.


def _keep_unproven(old: str, decisions: dict[str, dict]) -> None:
    """Rows without a valid record leave decisions.jsonl, but nothing is thrown away."""
    unproven = []
    for line in old.splitlines():
        try:
            if json.loads(line)["claim_id"] not in decisions:
                unproven.append(line)
        except (ValueError, KeyError, TypeError):
            continue  # a line cut short by a crash; its record, if any, supplies the row
    if unproven:
        with open(_path("decisions.unproven.jsonl"), "a", encoding="utf-8") as fh:
            fh.writelines(line + "\n" for line in unproven)


# ------------------------------------------------------------------ carrying out a decision
def load_actions(claim_id: str) -> dict | None:
    """The saved actions of a decided claim, None when nothing was started, or DamagedRecord."""
    return _load("actions", claim_id)


def save_actions(actions: dict) -> dict:
    """Replace the claim's actions in one step. The file is on disk when this returns. Hold the lock in starter/actions.py."""
    actions = sealed({"version": VERSION, **actions})
    _replace(_path("actions", f"{actions['claim_id']}.json"), json.dumps(actions, ensure_ascii=False, indent=2))
    return actions


# ------------------------------------------------------------------ holds and the officer log
def hold(claim_id: str, reason: str) -> None:
    """Note that a person must take over this claim. A hold is never a decision."""
    _replace(_path("held", f"{claim_id}.json"), json.dumps({"claim_id": claim_id, "reason": reason, "at": now()}, ensure_ascii=False))


def forget_hold(claim_id: str) -> None:
    try:
        os.remove(_path("held", f"{claim_id}.json"))
    except FileNotFoundError:
        pass


def holds() -> dict[str, str]:
    folder, found = _path("held"), {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json"):
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                found[name[:-5]] = json.load(fh)["reason"]
    return found


def log_officer(claim_id: str, action: str, officer: str = "console") -> None:
    """The officer bot writes its own lines in this format (harness/officer_bot.py). Written before the claim continues."""
    with open(_path("officer_log.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"claim_id": claim_id, "officer": officer, "action": action, "at": now()}, ensure_ascii=False) + "\n")
