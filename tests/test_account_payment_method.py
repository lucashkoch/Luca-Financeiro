"""1.8.6: each account can have its own default payment method."""
from fastapi.testclient import TestClient

from app.database import init_db
from app.main import app


def client_for(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "luca.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    init_db()
    return TestClient(app)


def method_id(client, code):
    return next(m["id"] for m in client.get("/payment-methods").json() if m["code"] == code)


def test_account_default_payment_method_is_used_and_can_be_cleared(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        pix, credit, debit = method_id(client, "pix"), method_id(client, "credit"), method_id(client, "debit")
        nubank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "is_default": True,
                                                "default_payment_method_id": credit}).json()
        caixa = client.post("/accounts", json={"name": "Caixa", "account_type": "checking"}).json()
        assert nubank["default_payment_method_id"] == credit and caixa["default_payment_method_id"] is None

        # Chat/Telegram: an expense without a method uses the account's method, else the profile default (Débito).
        parsed = client.post("/assistant/parse", json={"text": "gastei 30 no mercado pela nubank"}).json()
        assert parsed["payment_method"] == "credit" and parsed["payment_method_id"] == credit
        parsed = client.post("/assistant/parse", json={"text": "gastei 30 no mercado pela caixa"}).json()
        assert parsed["payment_method_id"] == debit
        # An explicit method in the message always wins.
        assert client.post("/assistant/parse", json={"text": "gastei 30 no mercado no pix pela nubank"}).json()["payment_method"] == "pix"

        # Recurrences created without a method follow the account.
        rule = client.post("/recurring", json={"account_id": caixa["id"], "kind": "expense", "amount": "50.00", "description": "Internet",
                                               "frequency": "monthly", "next_due_date": "2027-01-10"})
        assert rule.status_code == 201
        assert client.patch(f"/accounts/{caixa['id']}", json={"default_payment_method_id": pix}).json()["default_payment_method_id"] == pix
        rule2 = client.post("/recurring", json={"account_id": caixa["id"], "kind": "expense", "amount": "20.00", "description": "Streaming",
                                                "frequency": "monthly", "next_due_date": "2027-01-10"}).json()["id"]
        methods = {r["id"]: r["payment_method"] for r in client.get("/recurring").json()}
        assert methods[rule.json()["id"]] == "debit" and methods[rule2] == "pix"

        # null goes back to the profile default; archived methods fall back too.
        assert client.patch(f"/accounts/{caixa['id']}", json={"default_payment_method_id": None}).json()["default_payment_method_id"] is None
        vale = client.post("/payment-methods", json={"name": "Vale"}).json()["id"]
        client.patch(f"/accounts/{caixa['id']}", json={"default_payment_method_id": vale})
        client.delete(f"/payment-methods/{vale}")
        assert client.post("/assistant/parse", json={"text": "gastei 30 no mercado pela caixa"}).json()["payment_method_id"] == debit


def test_account_default_payment_method_is_validated(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        pix = method_id(client, "pix")
        assert client.post("/accounts", json={"name": "X", "account_type": "checking", "default_payment_method_id": 999}).status_code == 422
        card = client.post("/accounts", json={"name": "Cartão", "account_type": "credit_card"}).json()
        assert client.patch(f"/accounts/{card['id']}", json={"default_payment_method_id": pix}).status_code == 422
