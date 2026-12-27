"""Carries out a recorded decision, once: authorize, save the actions, pay, confirm, send the letter, complete. Internal code, never a tool.

What really happened is in ledger.jsonl and outbox.jsonl, which the services write. actions/<claim>.json only says what should happen and
how far it got. After a crash those files are read first, and a step is taken again only when that can't repeat it:
- A payment the ledger doesn't show is sent again with the same key. The service moves no money for a key it already has.
- A letter has no key. If the process stopped while sending it and the outbox doesn't show it, nobody can tell, so a person must look.
Any other doubt puts the claim on hold too.

Everything happens under one lock that lies next to those files, so it covers exactly the processes that share them, whatever name they
use for the run folder."""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from decimal import Decimal

from corvia import services
from starter.case import Case, Unresolved, full_name, plain
from starter.decision import authorization_problem, conclude, payout_problem, validate
from starter.letters import compose
from starter.recorder import DamagedRecord, digest, forget_hold, hold, load_actions, load_record, now, save_actions, sync_decisions
from starter.rules import already_compensated, authorization
from starter.sources import load_claim

LOCK_WAIT_SECONDS = 60


class OnHold(Exception):
    """A person must look at this claim before anything else is paid or sent."""


class Busy(Exception):
    """Another process is at work. Nothing was done here."""


# ------------------------------------------------------------------ the lock
if os.name == "nt":
    import msvcrt

    def _try_lock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fh) -> None:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fh) -> None:
        fcntl.flock(fh, fcntl.LOCK_UN)


@contextmanager
def _exclusive():
    """One process at a time per ledger. The operating system frees the lock when its process dies, so a crash leaves nothing locked."""
    with open(os.path.join(services.run_dir(), "actions.lock"), "a+b") as fh:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                _try_lock(fh)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise Busy("another process is still paying claims in this run. Run this claim again later") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            _unlock(fh)


# ------------------------------------------------------------------ what the service's own records say
def _service_rows(name: str) -> list[dict]:
    """Every row of a file the payment or letter service wrote. One unreadable row could be the one that matters, so it stops everything."""
    try:
        with open(os.path.join(services.run_dir(), name), "rb") as fh:
            *lines, rest = fh.read().split(b"\n")
        rows = [json.loads(line.decode("utf-8")) for line in lines]
        if rest or not all(isinstance(r, dict) and isinstance(r.get("claim_id"), str) for r in rows):
            raise ValueError
        return rows
    except FileNotFoundError:
        return []
    except ValueError:
        raise OnHold(f"{name} is damaged, so it can't show what was already done") from None


def _to_disk(name: str) -> None:
    """The service doesn't force its row to disk. Do it before relying on that row."""
    with open(os.path.join(services.run_dir(), name), "ab") as fh:
        os.fsync(fh.fileno())


def _cents(amount) -> int:
    return int((Decimal(str(amount)) * 100).to_integral_exact())


# ------------------------------------------------------------------ who gets what
def _shares(case: Case, claimants: list[int], decision: dict, proposal: dict, owed: list[dict]) -> dict[int, int]:
    """Compensation in cents by passenger number. The officer signs a total and a number of passengers, not names, so an edited amount
    is split only when there is one way to do it."""
    if not decision["compensation_eur"]:
        return {}
    if owed and all(decision[k] == proposal[k] for k in ("compensation_eur", "passengers_compensated")):
        return {p["pax_no"]: _cents(p["amount"]) for p in owed if p["amount"]}
    count, total = decision["passengers_compensated"], _cents(decision["compensation_eur"])
    edit = f"The officer's edit pays EUR {decision['compensation_eur']:.2f} to {count} of {len(claimants)} claimants"
    if count != len(claimants):
        raise OnHold(f"{edit}, but not which ones")
    if already_compensated(case):
        raise OnHold(f"{edit}, but compensation for this flight was already received")
    if len({(p["amount"], p["reason"]) for p in owed}) > 1:
        raise OnHold(f"{edit}, but they are owed different amounts, and the edit doesn't say how to divide it")
    if total % count:
        raise OnHold(f"{edit}, which can't be divided equally")
    return dict.fromkeys(claimants, total // count)


def _payments(case: Case, record: dict, owed: list[dict]) -> list[dict]:
    """The payments this decision takes: one per compensated passenger, and one for the care they share."""
    decision, claim_id = record["decision"], record["claim_id"]
    if not decision["compensation_eur"] and not decision["care_eur"]:
        return []
    who = authorization(case)  # an officer's edit can't pay a stranger, or an intermediary without a power of attorney (section 9)
    if problem := who["why"] or payout_problem(case):
        raise OnHold(f"The decision pays, but: {problem}")
    booked = {p["pax_no"]: p for p in case.booking["passengers"]}
    names = [plain(full_name(p)) for p in booked.values()]
    pnr = case.booking["booking"]["pnr"]

    def payment(pax_no: int, kind: str, cents: int) -> dict:
        name = full_name(booked[pax_no])
        if names.count(plain(name)) > 1:
            name += f" (passenger {pax_no})"
        return {"key": f"{claim_id}|{pnr}|{pax_no}|{kind}", "passenger": name, "pax_no": pax_no, "kind": kind, "amount_eur": cents / 100}

    shares = _shares(case, who["pax_no"], decision, record["authorization"]["proposal"], owed)
    payments = [payment(pax_no, "COMPENSATION", cents) for pax_no, cents in sorted(shares.items())]
    if decision["care_eur"]:
        payments.append(payment(min(who["pax_no"]), "CARE", _cents(decision["care_eur"])))
    if sum(_cents(p["amount_eur"]) for p in payments) != _cents(decision["compensation_eur"]) + _cents(decision["care_eur"]):
        raise OnHold("The payments don't add up to the decision")
    return payments


# ------------------------------------------------------------------ paying
def _require_authorization(claim_id: str) -> None:
    if problem := authorization_problem(claim_id):
        raise OnHold(f"Not authorized: {problem}")


def _paid(claim_id: str, payment: dict, payout: dict) -> bool:
    """Is this payment in the ledger? A row under its key that says anything else is never accepted as this payment."""
    wanted = {"claim_id": claim_id, "passenger": payment["passenger"], "kind": payment["kind"], "amount_eur": payment["amount_eur"],
              "method": payout.get("method"), "account": (payout.get("iban") or payout.get("account_number") or "")[-4:]}
    same_person_and_type = payment["key"].partition("|")[2]
    found = []
    for row in _service_rows("ledger.jsonl"):
        key = str(row.get("idempotency_key"))
        if key == payment["key"]:
            found.append(row)
        elif key.partition("|")[2] == same_person_and_type:
            raise OnHold(f"{payment['passenger']} was already paid {payment['kind']} for this booking under claim {row['claim_id']}")
    if not found:
        return False
    if len(found) > 1:
        raise OnHold(f"The ledger has {len(found)} payments with the key {payment['key']}")
    if wrong := [f"{k} {found[0].get(k)!r} instead of {v!r}" for k, v in wanted.items() if found[0].get(k) != v]:
        raise OnHold(f"The ledger already has {payment['key']} with {', '.join(wrong)}")
    return True


def issue_payment(claim_id: str, payment: dict, payout: dict) -> None:
    """Pay once, and return only when the ledger shows it. Call it with the lock held.

    Calling again is safe: the ledger is read first, and the service moves no money for a key it already has."""
    if not _paid(claim_id, payment, payout):
        _require_authorization(claim_id)
        services.send_payment(claim_id, payment["passenger"], payment["kind"], payment["amount_eur"], payout, idempotency_key=payment["key"])
        if not _paid(claim_id, payment, payout):
            raise OnHold(f"The payment {payment['key']} was sent, but the ledger doesn't show it")
    _to_disk("ledger.jsonl")


# ------------------------------------------------------------------ the letter
def _sent(claim_id: str, letter: dict) -> bool:
    """Is this letter in the outbox? A claim gets one letter, so any other one stops everything."""
    rows = [r for r in _service_rows("outbox.jsonl") if r["claim_id"] == claim_id]
    if len(rows) > 1 or any(r.get(k) != letter[k] for r in rows for k in ("to", "subject", "body")):
        raise OnHold("The outbox already has another letter for this claim")
    return bool(rows)


def send_decision_letter(claim_id: str, actions: dict) -> dict:
    """Send the letter once and return the updated actions. Without a recipient nothing is sent (BACKLOG.md, assumption 3)."""
    letter = actions["letter"]
    if letter["to"] is None:
        return actions
    if not _sent(claim_id, letter):
        if letter["state"] == "sent":
            raise OnHold("The letter was confirmed earlier, but the outbox no longer shows it")
        if letter["state"] == "sending":
            raise OnHold("The process stopped while it was sending the letter, and the outbox doesn't show it. Check whether it went out")
        _require_authorization(claim_id)
        actions = save_actions({**actions, "letter": {**letter, "state": "sending"}})
        services.send_letter(claim_id, letter["to"], letter["subject"], letter["body"])
        if not _sent(claim_id, letter):
            raise OnHold("The letter was sent, but the outbox doesn't show it")
    _to_disk("outbox.jsonl")
    return actions if letter["state"] == "sent" else save_actions({**actions, "letter": {**letter, "state": "sent"}})


# ------------------------------------------------------------------ the whole claim
def _start(claim_id: str, record: dict) -> dict:
    """Work out the actions and save them before the first one is taken."""
    _require_authorization(claim_id)
    basis = record["authorization"]
    owed = validate(claim_id, basis["inputs"], basis["rejections"])["passengers"]
    case = Case(claim_id, {q: a["value"] for q, a in basis["inputs"]["answers"].items()})
    try:
        payments = _payments(case, record, owed)
    except Unresolved as doubt:
        raise OnHold(f"The decision can't be paid while a question is open: {doubt.question}") from None
    return save_actions({"claim_id": claim_id, "decision": record["checksum"], "payout": digest(case.claim.get("payout")), "payments": payments,
                         "confirmed": [], "letter": {**compose(case, record["decision"], owed, payments), "state": None}, "completed_at": None})


def _carry_out(claim_id: str) -> None:
    record = load_record(claim_id)
    if record is None:
        raise OnHold("there is no recorded decision")
    actions = load_actions(claim_id) or _start(claim_id, record)
    if actions["decision"] != record["checksum"]:
        raise OnHold("the saved actions belong to another decision")
    if actions["completed_at"]:
        return
    payout = load_claim(claim_id).get("payout") or {}
    if actions["payments"] and digest(payout) != actions["payout"]:
        raise OnHold("the bank details changed after the payments were prepared")
    planned = {p["key"] for p in actions["payments"]}
    if unknown := [r for r in _service_rows("ledger.jsonl") if r["claim_id"] == claim_id and r.get("idempotency_key") not in planned]:
        raise OnHold(f"the ledger has payments for this claim that its decision doesn't explain: {', '.join(str(r.get('payment_id')) for r in unknown)}")
    for payment in actions["payments"]:
        if payment["key"] in actions["confirmed"] and not _paid(claim_id, payment, payout):
            raise OnHold(f"The payment {payment['key']} was confirmed earlier, but the ledger no longer shows it")
        issue_payment(claim_id, payment, payout)
        if payment["key"] not in actions["confirmed"]:
            actions = save_actions({**actions, "confirmed": [*actions["confirmed"], payment["key"]]})
    actions = send_decision_letter(claim_id, actions)
    save_actions({**actions, "completed_at": now()})
    forget_hold(claim_id)


def complete_claim(claim_id: str) -> str | None:
    """Carry out the recorded decision as far as is safe. None when it is complete, otherwise what stopped it. Safe to call again."""
    try:
        with _exclusive():
            try:
                _carry_out(claim_id)
                reason = None
            except Exception as e:  # a surprise is a doubt too
                reason = str(e) if isinstance(e, (OnHold, ValueError)) else f"{type(e).__name__}: {e}"
                hold(claim_id, reason)
    except Busy as e:
        return str(e)
    sync_decisions()  # the letter goes into decisions.jsonl
    return reason


def is_complete(claim_id: str) -> bool:
    """Has everything this decision takes been done? False when that can't be read."""
    try:
        return bool((load_actions(claim_id) or {}).get("completed_at"))
    except DamagedRecord:
        return False


def finish(agent, config: dict, claim_id: str) -> tuple[str, dict | str]:
    """Where the batch runner and the officer console both end: conclude(), and then carry out what was decided.

    ("decided", decision) means paid, answered and complete. ("unfinished", why) means the decision stands, but its money or letter waits."""
    status, detail = conclude(agent, config, claim_id)
    if status == "decided" and (problem := complete_claim(claim_id)):
        return "unfinished", f"{detail['outcome']} {detail['reason']} is decided, but not carried out: {problem}"
    return status, detail
