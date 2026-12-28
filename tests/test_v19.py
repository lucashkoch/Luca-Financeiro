"""1.9.0: input hardening, card limit, statement settlement, forecast, bulk actions and pt-BR UI."""
import re
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import init_db
from app.main import app

ROOT = Path(__file__).resolve().parents[1]


def client_for(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "luca.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    init_db()
    return TestClient(app, raise_server_exceptions=False)


def test_absurd_numbers_never_cause_internal_errors(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as c:
        a = c.post("/accounts", json={"name": "Caixa"}).json()["id"]
        b = c.post("/accounts", json={"name": "Reserva"}).json()["id"]
        huge = "99999999999999999999999"
        assert c.get(f"/transactions/{huge}").status_code == 404
        assert c.delete(f"/accounts/{huge}").status_code == 404
        for body in ({"from_account_id": a, "to_account_id": b, "amount": "1e309"},
                     {"from_account_id": int(huge), "to_account_id": b, "amount": "10"}):
            r = c.post("/transfers", json=body)
            assert r.status_code == 422, r.text
        r = c.post("/goals", json={"name": "Viagem", "target_amount": "0.001"})
        assert r.status_code == 422 and "R$ 0,01" in r.json()["detail"]


def test_validation_errors_are_one_portuguese_sentence(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as c:
        detail = c.post("/goals", json={"name": "x", "target_amount": "abc"}).json()["detail"]
        assert isinstance(detail, str)
        assert detail == "Nome: precisa ter pelo menos 2 caracteres. Valor da meta: precisa ser um número válido."
        assert c.post("/transactions", content=b"{bad").json()["detail"] == "Os dados enviados estão em um formato inválido."


def test_api_accepts_brazilian_money_text(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as c:
        a = c.post("/accounts", json={"name": "Caixa", "initial_balance": "1.234,56"}).json()
        assert a["initial_balance"] == "1234.56"
        tx = c.post("/transactions", json={"account_id": a["id"], "kind": "expense", "amount": "R$ 12,50",
                                            "description": "Café", "payment_method": "pix"}).json()["items"][0]
        assert tx["amount"] == "12.50"


def test_card_limit_on_a_regular_account(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as c:
        assert c.post("/accounts", json={"name": "Sem ciclo", "credit_limit": "500"}).status_code == 422
        nu = c.post("/accounts", json={"name": "Nubank", "closing_day": 17, "due_day": 24, "credit_limit": "1000"}).json()
        cx = c.post("/accounts", json={"name": "Caixa", "initial_balance": "5000"}).json()["id"]
        c.post("/transactions", json={"account_id": nu["id"], "kind": "expense", "amount": "300", "description": "TV",
                                      "payment_method": "credit", "installments_total": 3, "occurred_at": "2026-11-10T12:00:00"})
        c.post("/credit-payments", json={"credit_account_id": nu["id"], "from_account_id": cx, "amount": "100", "occurred_at": "2026-11-24"})
        card = next(x for x in c.get("/accounts").json() if x["name"] == "Nubank")
        # Future installments already use the limit, as at the bank.
        assert (card["credit_used"], card["available_limit"]) == ("800.00", "200.00")
        alerts = [x["title"] for x in c.get("/insights/overview").json()["alerts"]]
        assert "Limite do cartão Nubank em 80%" in alerts
        assert c.patch(f"/accounts/{nu['id']}", json={"credit_limit": "2.000,00"}).json()["available_limit"] == "1200.00"


def test_statement_settlement_follows_oldest_bill_first(tmp_path, monkeypatch):
    # conftest freezes "today" at 2026-11-19 for most suites; use explicit dates around it.
    with client_for(tmp_path, monkeypatch) as c:
        nu = c.post("/accounts", json={"name": "Nubank", "closing_day": 17, "due_day": 24}).json()["id"]
        cx = c.post("/accounts", json={"name": "Caixa", "initial_balance": "5000"}).json()["id"]
        add = lambda d, v, **k: c.post("/transactions", json={"account_id": nu, "kind": "expense", "amount": v, "description": "Compra",
                                                             "payment_method": "credit", "occurred_at": d + "T12:00:00", **k})
        add("2026-09-20", "100")  # October bill
        add("2026-10-20", "200")  # November bill
        add("2026-10-30", "50", kind="income")  # refund inside the November bill
        c.post("/credit-payments", json={"credit_account_id": nu, "from_account_id": cx, "amount": "120", "occurred_at": "2026-10-24"})
        oct_ = c.get(f"/cards/{nu}/statement?year=2026&month=10").json()
        nov = c.get(f"/cards/{nu}/statement?year=2026&month=11").json()
        assert (oct_["status"], oct_["remaining"]) == ("paid", "0.00")
        assert oct_["payments"][0]["from_account"] == "Caixa"
        # 300 charged - 50 refund - 120 paid = 130 still open, all of it from November.
        assert (nov["total"], nov["settled_total"], nov["remaining"]) == ("150.00", "20.00", "130.00")


def test_forecast_counts_an_overdue_unpaid_bill(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as c:
        nu = c.post("/accounts", json={"name": "Nubank", "closing_day": 17, "due_day": 24, "initial_balance": "1000"}).json()["id"]
        c.post("/transactions", json={"account_id": nu, "kind": "expense", "amount": "200", "description": "Compra",
                                      "payment_method": "credit", "occurred_at": "2026-09-20T12:00:00"})
        data = c.get("/insights/overview").json()
        overdue = [u for u in data["upcoming"] if u["description"] == "Fatura vencida sem pagamento registrado"]
        assert overdue and overdue[0]["amount"] == "200.00"
        assert data["projection"]["expected_out"] == "200.00"


def test_bulk_actions_similar_check_and_filter_totals(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as c:
        a = c.post("/accounts", json={"name": "Caixa"}).json()["id"]
        mk = lambda d, v, kind="expense": c.post("/transactions", json={"account_id": a, "kind": kind, "amount": v, "description": "Item " + v,
                                                                        "payment_method": "pix", "occurred_at": d + "T09:30:00"}).json()["items"][0]["id"]
        ids = [mk("2026-11-01", "10"), mk("2026-11-02", "20"), mk("2026-11-03", "1000", "income")]
        page = c.get("/transactions/page?year=2026&month=11").json()
        assert (page["income_total"], page["expense_total"], page["net_total"]) == ("1000.00", "30.00", "970.00")
        r = c.post("/transactions/bulk", json={"ids": ids[:2], "action": "update", "category": "Lazer", "occurred_on": "2026-11-05"}).json()
        assert r["done"] == 2 and r["message"] == "2 lançamentos atualizados."
        moved = c.get(f"/transactions/{ids[0]}").json()
        assert moved["category"] == "Lazer" and moved["occurred_at"].startswith("2026-11-05")
        similar = c.get("/transactions/similar", params={"account_id": a, "amount": "20,00", "occurred_on": "2026-11-06"}).json()
        assert [s["id"] for s in similar] == [ids[1]]
        assert c.get("/transactions/similar", params={"account_id": a, "amount": "20", "occurred_on": "2026-11-20"}).json() == []
        r = c.post("/transactions/bulk", json={"ids": [ids[0], 999999], "action": "delete"}).json()
        assert r["done"] == 1 and r["failed"][0]["detail"] == "Lançamento não encontrado."
        assert c.post("/transactions/bulk", json={"ids": ids, "action": "update"}).status_code == 422


def test_interface_uses_brazilian_controls_and_plurals():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'type="month"' not in html  # native month inputs show the browser language ("December 2026")
    assert not re.search(r'type="number"[^>]*name="(amount|initial_balance|target_amount|current_amount|credit_limit)"', html)
    assert html.count('class="money-input') >= 10
    assert "function setupMonthPickers" in js and "Escolher arquivo" in js and "Nenhum arquivo escolhido" in js
    user_strings = re.findall(r"`[^`]*`|'[^']*'", js)
    awkward = [s for s in user_strings if re.search(r"[a-zçãé]\((s|m|ões)\)", s)]
    assert awkward == [], awkward[:3]
