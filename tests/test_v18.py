"""1.8.0: insights (agenda, projection, alerts), budget alerts and editing archived references."""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.main import app


def client_for(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "luca-test.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control-test.db"))
    init_db()
    return TestClient(app)


def iso(day: date) -> str:
    return day.isoformat() + "T12:00:00"


def test_transaction_with_archived_account_category_and_method_can_still_be_edited(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        old = client.post("/accounts", json={"name": "Antiga", "account_type": "checking"}).json()["id"]
        client.post("/accounts", json={"name": "Atual", "account_type": "checking"})
        category = client.post("/categories", json={"name": "Hobby"}).json()["id"]
        method = client.post("/payment-methods", json={"name": "Vale"}).json()["id"]
        tx = client.post("/transactions", json={"account_id": old, "kind": "income", "amount": "10.00", "description": "Venda",
                                                "category": "Hobby", "payment_method_id": method}).json()["items"][0]
        client.post("/transactions", json={"account_id": old, "kind": "expense", "amount": "10.00", "description": "Zera",
                                           "payment_method": "debit"})
        assert client.delete(f"/accounts/{old}").status_code == 200
        client.delete(f"/categories/{category}")
        client.delete(f"/payment-methods/{method}")
        # The edit form sends every field back; an empty payment method select arrives as 0.
        edited = client.patch(f"/transactions/{tx['id']}", json={
            "description": "Venda de livro", "category": "Hobby", "account_id": old, "kind": "income",
            "amount": "10.00", "payment_method_id": 0, "occurred_at": tx["occurred_at"]})
        assert edited.status_code == 200, edited.text
        assert (edited.json()["description"], edited.json()["payment_method_id"]) == ("Venda de livro", method)
        # Moving it to another *archived* account is still refused.
        other = client.post("/accounts", json={"name": "Outra", "account_type": "checking"}).json()["id"]
        client.delete(f"/accounts/{other}")
        assert client.patch(f"/transactions/{tx['id']}", json={"account_id": other}).status_code == 404


def test_budget_alert_is_returned_when_an_expense_crosses_80_percent(tmp_path, monkeypatch):
    today = date.today()
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Banco", "account_type": "checking", "initial_balance": "1000"}).json()["id"]
        client.post("/budgets", json={"category": "Lazer", "year": today.year, "month": today.month, "amount": "100.00"})
        base = {"account_id": bank, "kind": "expense", "category": "Lazer", "payment_method": "debit", "occurred_at": iso(today)}
        first = client.post("/transactions", json={**base, "amount": "50.00", "description": "Cinema"}).json()
        assert first["budget_alert"] is None
        second = client.post("/transactions", json={**base, "amount": "35.00", "description": "Show"}).json()
        assert "85%" in second["budget_alert"] and "Lazer" in second["budget_alert"]
        third = client.post("/transactions", json={**base, "amount": "30.00", "description": "Bar"}).json()
        assert "ultrapassado" in third["budget_alert"]
        other = client.post("/transactions", json={**base, "amount": "30.00", "description": "Remédio", "category": "Saúde"}).json()
        assert other["budget_alert"] is None


def test_insights_agenda_projection_and_alerts(tmp_path, monkeypatch):
    today = date.today()
    in_two_days, in_ten_days = today + timedelta(days=2), today + timedelta(days=10)
    month_end = date(today.year + (today.month == 12), today.month % 12 + 1, 1) - timedelta(days=1)
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Banco", "account_type": "checking", "initial_balance": "1000"}).json()["id"]
        caixa = client.post("/accounts", json={"name": "Caixa", "account_type": "checking"}).json()["id"]
        client.post("/transfers", json={"from_account_id": caixa, "to_account_id": bank, "amount": "50.00"})   # Caixa negative
        client.post("/transactions", json={"account_id": bank, "kind": "expense", "amount": "200.00", "description": "Aluguel adiantado",
                                           "payment_method": "pix", "occurred_at": iso(in_two_days)})
        client.post("/recurring", json={"account_id": bank, "kind": "income", "amount": "3000.00", "description": "Salário",
                                        "frequency": "monthly", "next_due_date": in_ten_days.isoformat(), "payment_method": "pix"})
        client.post("/friends/entries", json={"person_name": "Rafa", "direction": "receivable", "description": "Jantar",
                                              "amount": "80.00", "due_date": (today - timedelta(days=3)).isoformat()})
        client.post("/budgets", json={"category": "Mercado", "year": today.year, "month": today.month, "amount": "100.00"})
        client.post("/transactions", json={"account_id": bank, "kind": "expense", "amount": "90.00", "description": "Feira",
                                           "category": "Mercado", "payment_method": "debit", "occurred_at": iso(today)})

        data = client.get("/insights/overview").json()
        agenda = {(item["type"], item["description"]): item for item in data["upcoming"]}
        assert agenda[("scheduled", "Aluguel adiantado")]["direction"] == "out"
        assert agenda[("recurring", "Salário")]["amount"] == "3000.00"
        assert [item["date"] for item in data["upcoming"]] == sorted(item["date"] for item in data["upcoming"])

        projection = data["projection"]
        # Today: Banco 1000 + 50 - 90 = 960, Caixa -50 -> 910.
        assert projection["current_balance"] == "910.00"
        expected_in = 3000 if in_ten_days <= month_end else 0
        expected_out = 200 if in_two_days <= month_end else 0
        assert projection["expected_in"] == f"{expected_in}.00" and projection["expected_out"] == f"{expected_out}.00"
        assert projection["projected_balance"] == f"{910 + expected_in - expected_out}.00"

        titles = [alert["title"] for alert in data["alerts"]]
        assert "Caixa está negativa" in titles
        assert "Acerto atrasado: Rafa" in titles
        assert "Limite de Mercado em 90%" in titles
        assert data["alerts"][0]["level"] == "danger"   # most severe first


def test_insights_flag_recurrence_stuck_on_archived_account_and_overdue_card_bill(tmp_path, monkeypatch):
    today = date.today()
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "initial_balance": "500",
                                              "closing_day": 5, "due_day": 12}).json()["id"]
        old = client.post("/accounts", json={"name": "Velha", "account_type": "checking"}).json()["id"]
        client.post("/recurring", json={"account_id": old, "kind": "expense", "amount": "30.00", "description": "Academia",
                                        "frequency": "monthly", "next_due_date": (today + timedelta(days=5)).isoformat(), "payment_method": "pix"})
        with get_connection() as conn:   # archived outside the usual guard (legacy data)
            conn.execute("UPDATE accounts SET active=0 WHERE id=?", (old,))
        # A credit purchase three months ago, never paid.
        client.post("/transactions", json={"account_id": bank, "kind": "expense", "amount": "120.00", "description": "Tênis",
                                           "payment_method": "credit", "occurred_at": iso(today - timedelta(days=95))})
        data = client.get("/insights/overview").json()
        titles = [alert["title"] for alert in data["alerts"]]
        assert "Recorrência parada: Academia" in titles
        assert "Fatura anterior em aberto" in titles
        assert all(item["description"] != "Academia" for item in data["upcoming"])


def test_dashboard_and_telegram_expose_the_new_features():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    html = (root / "app/static/index.html").read_text(encoding="utf-8")
    js = (root / "app/static/app.js").read_text(encoding="utf-8")
    bot = (root / "app/telegram_bot.py").read_text(encoding="utf-8")
    assert 'id="dashboard-alerts"' in html and 'id="agenda-list"' in html and 'id="projection-row"' in html
    assert "/insights/overview" in js and "budget_alert" in js
    assert 'rel="manifest"' in html
    assert '"/agenda"' in bot
