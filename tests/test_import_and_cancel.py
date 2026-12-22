"""1.8.7: import missing bank lines from the CSV comparison and cancel installments from a date."""
from fastapi.testclient import TestClient

from app.database import init_db
from app.main import app, clean_bank_title


def client_for(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "luca.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    init_db()
    return TestClient(app)


def test_clean_bank_titles():
    assert clean_bank_title("Ifd*45.684.132 Sandra") == "iFood Sandra"
    assert clean_bank_title("Airbnb * Hm9trhtfwc - Parcela 1/6") == "Airbnb Hm9trhtfwc"
    assert clean_bank_title('IOF de "Anthropic* Claude Sub"') == "IOF Anthropic Claude Sub"
    assert clean_bank_title('Estorno de "Shopee *Oticas" (Shopee)') == "Estorno Shopee Oticas"
    assert clean_bank_title("Pg *Evingo Psp Pagarme") == "Evingo Psp Pagarme"
    assert clean_bank_title("Supermercado Michel") == "Supermercado Michel"


def test_import_missing_lines_from_the_csv_comparison(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "closing_day": 17, "due_day": 24}).json()["id"]
        csv_data = ('date,title,amount\n'
                    '2026-12-15,Airbnb * Hm9trhtfwc - Parcela 1/6,"83,35"\n'
                    '2026-12-14,"IOF de ""Anthropic* Claude Sub""","4,00"\n'
                    '2026-12-11,"Estorno de ""Shopee *Oticas"" (Shopee)","- 194,00"\n'
                    '2026-12-03,Ingresse - Parcela 2/2,"266,43"\n'
                    '2026-12-10,Supermercado Michel,"60,12"\n').encode("utf-8")
        compare = lambda: client.post(f"/cards/{bank}/reconciliation/preview?year=2026&month=12",
                                      files={"file": ("n.csv", csv_data, "text/csv")}).json()
        missing = [item for item in compare()["bank_items"] if item["status"] == "only_nubank"]
        assert len(missing) == 5
        lines = [{"date": i["date"], "title": i["title"], "amount": i["amount"], "kind": i["kind"]} for i in missing]
        result = client.post(f"/cards/{bank}/reconciliation/import", json={"lines": lines})
        assert result.status_code == 200, result.text
        assert result.json()["created"] == 5
        # Importing again (double click / same file) does not duplicate.
        assert client.post(f"/cards/{bank}/reconciliation/import", json={"lines": lines}).json()["created"] == 0

        txs = client.get("/transactions?limit=1000").json()
        by_desc = {}
        for t in txs:
            by_desc.setdefault(t["description"].split(" (")[0], []).append(t)
        assert len(by_desc["Airbnb Hm9trhtfwc"]) == 6          # Parcela 1/6 creates the plan
        assert all(t["amount"] == "83.35" for t in by_desc["Airbnb Hm9trhtfwc"])
        assert by_desc["IOF Anthropic Claude Sub"][0]["category"] == "Tarifas e encargos"
        refund = by_desc["Estorno Shopee Oticas"][0]
        assert (refund["kind"], refund["category"], refund["payment_method"]) == ("income", "Reembolsos", "credit")
        assert by_desc["Ingresse"][0]["description"] == "Ingresse (2/2)" and len(by_desc["Ingresse"]) == 1
        assert by_desc["Supermercado Michel"][0]["category"] == "Mercado"
        # After importing, the comparison has nothing left "only in the bank".
        after = compare()
        assert after["counts"]["only_nubank"] == 0 and after["unexplained_difference"] == "0.00"


def test_cancel_installments_from_a_date_keeps_charged_ones(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking"}).json()["id"]
        items = client.post("/transactions", json={"account_id": bank, "kind": "expense", "amount": "83.35", "description": "Airbnb",
                                                   "payment_method": "credit", "installments_total": 6,
                                                   "installment_amount_mode": "per_installment",
                                                   "occurred_at": "2026-12-15T12:00:00"}).json()["items"]
        r = client.post(f"/transactions/{items[2]['id']}/cancel-installments", json={"cancel_from": "2027-01-01"})
        assert r.status_code == 200 and (r.json()["deleted"], r.json()["kept"]) == (5, 1)
        left = [t["description"] for t in client.get("/transactions?limit=100").json()]
        assert left == ["Airbnb (1/6)"]
        assert client.post(f"/transactions/{items[0]['id']}/cancel-installments", json={"cancel_from": "2027-06-01"}).status_code == 422
        single = client.post("/transactions", json={"account_id": bank, "kind": "expense", "amount": "10", "description": "Café",
                                                    "payment_method": "debit"}).json()["items"][0]
        assert client.post(f"/transactions/{single['id']}/cancel-installments", json={"cancel_from": "2026-01-01"}).status_code == 422
