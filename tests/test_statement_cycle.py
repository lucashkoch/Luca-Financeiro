"""1.8.2: a closed statement that was already paid must give way to the open one.

Reported scenario: card closes on the 16th and is due on the 24th. On the due date the
bill was already paid, yet "Fatura atual" kept showing it with R$ 0,00 until the next day.
"""
from datetime import date

from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.finance import credit_statement_overview
from app.main import app

TODAY = date(2026, 11, 24)   # due date of the statement that closed on 16/11


def client_for(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "luca-test.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control-test.db"))
    init_db()
    return TestClient(app)


def setup_card(client):
    bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "initial_balance": "5000",
                                          "closing_day": 16, "due_day": 24}).json()["id"]
    def buy(day, amount, description):
        assert client.post("/transactions", json={"account_id": bank, "kind": "expense", "amount": amount, "description": description,
                                                  "payment_method": "credit", "occurred_at": f"{day}T12:00:00"}).status_code == 201
    buy("2026-11-02", "300.00", "Mercado")       # closed statement (17/10 – 16/11)
    buy("2026-11-20", "120.00", "Farmácia")      # open statement (17/11 – 16/12)
    return bank


def pay(client, bank, amount, day="2026-11-22"):
    response = client.post("/credit-payments", json={"credit_account_id": bank, "from_account_id": bank, "amount": amount, "occurred_at": day})
    assert response.status_code == 201, response.text


def overview(as_of=TODAY):
    with get_connection() as conn:
        return credit_statement_overview(conn, as_of=as_of)


def test_unpaid_closed_statement_is_the_current_one_until_due(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        setup_card(client)
        data = overview()
        assert data["current_status"] == "closed"
        assert (data["current_total"], data["current_closing_date"], data["current_due_date"]) == ("300.00", "2026-11-16", "2026-11-24")
        assert data["future_total"] == "120.00"


def test_paid_closed_statement_gives_way_to_the_open_one(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = setup_card(client)
        pay(client, bank, "300.00")
        data = overview()
        assert data["current_status"] == "open"
        assert (data["current_total"], data["current_closing_date"], data["current_due_date"]) == ("120.00", "2026-12-16", "2026-12-24")
        assert data["previous_open"] == "0.00" and data["future_total"] == "0.00"
        assert data["current_items_count"] == 1
        # The dashboard agenda no longer lists a paid bill as due today.
        insights = client.get("/insights/overview").json()   # uses the real date, so only check consistency
        assert all(item["amount"] != "0.00" for item in insights["upcoming"] if item["type"] == "card_bill")


def test_partially_paid_closed_statement_stays_current_with_the_remainder(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = setup_card(client)
        pay(client, bank, "100.00")
        data = overview()
        assert data["current_status"] == "closed"
        assert (data["current_total"], data["current_due_date"]) == ("200.00", "2026-11-24")


def test_before_closing_the_open_statement_is_current(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        setup_card(client)
        data = overview(as_of=date(2026, 11, 10))   # cycle 17/10 – 16/11 still open
        assert data["current_status"] == "open"
        assert (data["current_total"], data["current_closing_date"]) == ("300.00", "2026-11-16")


def test_after_due_date_unpaid_bill_becomes_previous_open(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        setup_card(client)
        data = overview(as_of=date(2026, 11, 25))
        assert data["current_status"] == "open"
        assert data["previous_open"] == "300.00" and data["current_total"] == "120.00"
