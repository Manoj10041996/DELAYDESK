"""check_payment_history: what was already paid, and whether we can be sure."""
import sqlite3

import pytest

from starter import finance
from starter.finance import check_payment_history


def history(pnr):
    return check_payment_history.invoke({"pnr": pnr})


@pytest.fixture
def ledger(monkeypatch):
    """A made-up payment table: real data only holds SETTLED and RETURNED."""
    def make(*rows):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        columns = "payment_id, claim_ref, pnr, pax_last_name, pax_first_name, flight_no, flight_date, amount_eur, type, paid_utc, method, status"
        con.execute(f"create table compensation_payments ({columns})")
        for n, (kind, status) in enumerate(rows):
            con.execute(
                "insert into compensation_payments values (?, 'C', 'AAAAAA', 'Doe', 'Jo', 'CVR 121', '2026-11-03', 250, ?, '2026-11-20T08:00:00Z', 'SEPA', ?)",
                (f"P{n}", kind, status),
            )
        monkeypatch.setattr(finance, "open_db", lambda name: con)
    return make


def test_a_settled_compensation_names_who_flew_what():
    result = history(" saquaa ")
    [paid] = result["settled"]
    assert (paid["type"], paid["amount_eur"], paid["pax_last_name"], paid["flight_no"], paid["flight_date"]) == (
        "EU261_COMP", 250.0, "Kaya", "CVR 351", "2026-10-26")
    assert result["compensation_settled"] is True and result["needs_officer"] is False


def test_no_payments_is_explicit():
    result = history("CAMNH3")
    assert result["found"] is False
    assert result["settled"] == result["returned"] == result["uncertain"] == []
    assert result["compensation_settled"] is False


def test_returned_money_was_not_received(ledger):
    ledger(("EU261_COMP", "RETURNED"))
    result = history("AAAAAA")
    assert len(result["returned"]) == 1
    assert result["compensation_settled"] is False and result["needs_officer"] is False


@pytest.mark.parametrize("kind", ["CARE", "GOODWILL"])
def test_care_and_goodwill_are_not_compensation(ledger, kind):
    ledger((kind, "SETTLED"))
    assert history("AAAAAA")["compensation_settled"] is False


@pytest.mark.parametrize("status", ["PENDING", "", None])
def test_an_unclear_status_goes_to_an_officer_not_to_unpaid(ledger, status):
    ledger(("EU261_COMP", status))
    result = history("AAAAAA")
    assert len(result["uncertain"]) == 1
    assert result["compensation_settled"] is None and result["needs_officer"] is True
