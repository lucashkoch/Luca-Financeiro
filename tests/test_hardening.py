"""Regression tests for the 1.7.7 review: security, validation and resilience."""
import sqlite3
from datetime import date

from fastapi.testclient import TestClient

from app import auth, main
from app.database import get_connection, init_db
from app.main import app


def client_for(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "luca-test.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control-test.db"))
    init_db()
    return TestClient(app)


def auth_env(tmp_path, monkeypatch):
    monkeypatch.delenv("LUCA_TESTING", raising=False)
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "legacy.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("LUCA_BACKUP_KEEP", "0")
    auth._login_failures.clear()


ADMIN = {"display_name": "Lucas", "email": "lucas@example.test", "password": "senha-de-teste-123"}


def test_invite_survives_a_failed_registration_attempt(tmp_path, monkeypatch):
    auth_env(tmp_path, monkeypatch)
    with TestClient(app) as admin:
        assert admin.post("/auth/setup", json=ADMIN).status_code == 200
        code = admin.post("/auth/invites").json()["invite_code"]
        with TestClient(app) as friend:
            # E-mail already registered: the single-use invite must not be burned.
            duplicate = friend.post("/auth/register", json={**ADMIN, "invite_code": code})
            assert duplicate.status_code == 409
            ok = friend.post("/auth/register", json={"display_name": "Amiga", "email": "amiga@example.test",
                                                     "password": "outra-senha-forte", "invite_code": code})
            assert ok.status_code == 200
            again = friend.post("/auth/register", json={"display_name": "Outro", "email": "outro@example.test",
                                                        "password": "outra-senha-forte", "invite_code": code})
            assert again.status_code == 422


def test_login_is_throttled_after_repeated_failures(tmp_path, monkeypatch):
    auth_env(tmp_path, monkeypatch)
    with TestClient(app) as client:
        assert client.post("/auth/setup", json=ADMIN).status_code == 200
        client.post("/auth/logout")
        wrong = {"email": ADMIN["email"], "password": "senha-errada-000"}
        for _ in range(auth.LOGIN_MAX_FAILURES):
            assert client.post("/auth/login", json=wrong).status_code == 401
        blocked = client.post("/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) > 0
        # Another account from the same origin is not locked out.
        assert client.post("/auth/login", json={"email": "x@example.test", "password": "qualquer"}).status_code == 401
        auth._login_failures.clear()
        assert client.post("/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}).status_code == 200


def test_password_change_revokes_other_sessions(tmp_path, monkeypatch):
    auth_env(tmp_path, monkeypatch)
    with TestClient(app) as here, TestClient(app) as other:
        assert here.post("/auth/setup", json=ADMIN).status_code == 200
        assert other.post("/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}).status_code == 200
        assert other.get("/auth/me").status_code == 200

        assert here.post("/auth/password", json={"current_password": "errada-errada", "new_password": "nova-senha-forte-1"}).status_code == 403
        assert here.post("/auth/password", json={"current_password": ADMIN["password"], "new_password": "curta"}).status_code == 422
        changed = here.post("/auth/password", json={"current_password": ADMIN["password"], "new_password": "nova-senha-forte-1"})
        assert changed.status_code == 200
        assert here.get("/auth/me").status_code == 200      # current device stays signed in
        assert other.get("/auth/me").status_code == 401     # every other device is signed out
        assert other.post("/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}).status_code == 401
        assert other.post("/auth/login", json={"email": ADMIN["email"], "password": "nova-senha-forte-1"}).status_code == 200


def test_admin_can_deactivate_and_reactivate_a_user(tmp_path, monkeypatch):
    auth_env(tmp_path, monkeypatch)
    with TestClient(app) as admin, TestClient(app) as friend:
        assert admin.post("/auth/setup", json=ADMIN).status_code == 200
        code = admin.post("/auth/invites").json()["invite_code"]
        friend_data = {"display_name": "Amiga", "email": "amiga@example.test", "password": "outra-senha-forte"}
        assert friend.post("/auth/register", json={**friend_data, "invite_code": code}).status_code == 200
        users = {u["email"]: u for u in admin.get("/auth/users").json()}
        admin_id, friend_id = users[ADMIN["email"]]["id"], users[friend_data["email"]]["id"]

        assert friend.patch(f"/auth/users/{admin_id}", json={"active": False}).status_code == 403
        assert admin.patch(f"/auth/users/{admin_id}", json={"active": False}).status_code == 409
        assert admin.patch("/auth/users/nao-existe", json={"active": False}).status_code == 404

        assert admin.patch(f"/auth/users/{friend_id}", json={"active": False}).status_code == 200
        assert friend.get("/auth/me").status_code == 401
        login = {"email": friend_data["email"], "password": friend_data["password"]}
        assert friend.post("/auth/login", json=login).status_code == 401
        assert auth.user_db_path(friend_id).exists()  # data is preserved

        assert admin.patch(f"/auth/users/{friend_id}", json={"active": True}).status_code == 200
        assert friend.post("/auth/login", json=login).status_code == 200


def test_security_headers_are_present_even_on_rejected_requests(tmp_path, monkeypatch):
    auth_env(tmp_path, monkeypatch)
    with TestClient(app) as client:
        response = client.get("/accounts")
        assert response.status_code == 401
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"


def test_profile_can_move_its_telegram_link_to_another_telegram_account(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    user = auth.create_user("Teste", "teste@example.test", "senha-de-teste-123")
    code, _ = auth.create_telegram_link_code(user["id"])
    assert auth.link_telegram_user(111, code)
    code, _ = auth.create_telegram_link_code(user["id"])
    assert auth.link_telegram_user(222, code)
    assert auth.get_user_by_telegram(222)["id"] == user["id"]
    assert auth.get_user_by_telegram(111) is None


def test_transaction_patch_rejects_invalid_values_without_corrupting_the_row(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account_id = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        tx = client.post("/transactions", json={"account_id": account_id, "kind": "expense", "amount": "50.00",
                                                "description": "Mercado", "category": "Mercado", "payment_method": "debit",
                                                "occurred_at": "2026-11-03T12:00:00"}).json()["items"][0]
        url = f"/transactions/{tx['id']}"
        for bad in ({"amount": "abc"}, {"amount": "NaN"}, {"amount": "-3"}, {"amount": None},
                    {"occurred_at": "amanhã"}, {"occurred_at": ""}, {"occurred_at": 20261103},
                    {"description": " "}, {"category": ""}, {"kind": "gift"}, {"account_id": "x"}):
            assert client.patch(url, json=bad).status_code == 422, bad
        unchanged = client.get(url).json()
        assert (unchanged["amount"], unchanged["description"], unchanged["occurred_at"]) == ("50.00", "Mercado", tx["occurred_at"])
        assert client.get("/summary").status_code == 200

        ok = client.patch(url, json={"amount": "75,50", "description": "  Mercado do mês ", "payment_method": "pix"})
        assert ok.status_code == 200
        body = ok.json()
        assert (body["amount"], body["description"], body["payment_method"]) == ("75.50", "Mercado do mês", "pix")
        pix_id = next(m["id"] for m in client.get("/payment-methods").json() if m["code"] == "pix")
        assert body["payment_method_id"] == pix_id


def test_transaction_with_archived_payment_method_remains_editable(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account_id = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        method_id = client.post("/payment-methods", json={"name": "Vale-refeição"}).json()["id"]
        tx = client.post("/transactions", json={"account_id": account_id, "kind": "expense", "amount": "30.00",
                                                "description": "Almoço", "payment_method_id": method_id}).json()["items"][0]
        assert client.delete(f"/payment-methods/{method_id}").status_code == 200
        edited = client.patch(f"/transactions/{tx['id']}", json={"description": "Almoço de sexta", "payment_method_id": method_id})
        assert edited.status_code == 200
        assert edited.json()["description"] == "Almoço de sexta"
        # ...but an archived method cannot be newly assigned to another transaction.
        other = client.post("/transactions", json={"account_id": account_id, "kind": "expense", "amount": "10.00",
                                                   "description": "Café", "payment_method": "debit"}).json()["items"][0]
        assert client.patch(f"/transactions/{other['id']}", json={"payment_method_id": method_id}).status_code == 422


def test_single_installment_cannot_leave_the_credit_model(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account_id = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        items = client.post("/transactions", json={"account_id": account_id, "kind": "expense", "amount": "100.00",
                                                   "description": "Tênis", "payment_method": "credit",
                                                   "installments_total": 3}).json()["items"]
        url = f"/transactions/{items[1]['id']}"
        assert client.patch(url, json={"payment_method": "debit"}).status_code == 422
        assert client.patch(url, json={"kind": "income"}).status_code == 422
        assert client.patch(url, json={"amount": "90.00"}).status_code == 200


def test_recurring_generation_survives_archived_payment_method_and_broken_rule(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account_id = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        other_id = client.post("/accounts", json={"name": "Antiga", "account_type": "checking"}).json()["id"]
        method_id = client.post("/payment-methods", json={"name": "Vale-transporte"}).json()["id"]
        base = {"kind": "expense", "frequency": "monthly", "next_due_date": "2026-01-10", "category": "Assinaturas"}
        assert client.post("/recurring", json={**base, "account_id": account_id, "amount": "20.00", "description": "Ônibus", "payment_method_id": method_id}).status_code == 201
        assert client.post("/recurring", json={**base, "account_id": other_id, "amount": "15.00", "description": "Conta antiga", "payment_method": "debit"}).status_code == 201
        assert client.post("/recurring", json={**base, "account_id": account_id, "amount": "40.00", "description": "Streaming", "payment_method": "pix"}).status_code == 201

        assert client.delete(f"/payment-methods/{method_id}").status_code == 200
        with get_connection() as conn:  # an account archived outside the normal guard
            conn.execute("UPDATE accounts SET active=0 WHERE id=?", (other_id,))

        result = client.post("/recurring/generate?through=2026-01-31")
        assert result.status_code == 200
        assert result.json()["generated"] == 2
        descriptions = sorted(t["description"] for t in client.get("/transactions").json())
        assert descriptions == ["Streaming", "Ônibus"]
        # Idempotent, and the skipped rule keeps its date to catch up once restored.
        assert client.post("/recurring/generate?through=2026-01-31").json()["generated"] == 0
        assert client.post(f"/accounts/{other_id}/restore").status_code == 200
        assert client.post("/recurring/generate?through=2026-01-31").json()["generated"] == 1


def _import(client, account_id, content: str):
    return client.post(f"/import/transactions-csv?account_id={account_id}",
                       files={"file": ("dados.csv", content.encode("utf-8"), "text/csv")})


def test_csv_import_reports_bad_lines_and_imports_nothing(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account_id = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        header = "data;tipo;descricao;categoria;valor;forma_pagamento\n"
        bad = _import(client, account_id, header
                      + "2026-11-01;expense;Padaria;Alimentação;12,50;debit\n"
                      + "31/02/2026;expense;Data errada;Outros;10,00;debit\n"
                      + "2026-11-02;expense;Valor errado;Outros;dez;debit\n")
        assert bad.status_code == 422
        assert "linha 3" in bad.json()["detail"] and "linha 4" in bad.json()["detail"]
        assert client.get("/transactions").json() == []

        good = _import(client, account_id, header
                       + "05/11/2026;Despesa;Padaria;Alimentação;1.234,56;Débito\n"
                       + "2026-11-06T09:30:00;receita;Freela;Freelance;300.00;forma desconhecida\n"
                       + ";;;;;\n"
                       + "2026-11-07;transferencia;Ignorada;Outros;5,00;pix\n")
        assert good.status_code == 200, good.text
        assert (good.json()["imported"], good.json()["skipped"]) == (2, 1)
        rows = {t["description"]: t for t in client.get("/transactions").json()}
        assert rows["Padaria"]["amount"] == "1234.56" and rows["Padaria"]["occurred_at"].startswith("2026-11-05")
        assert rows["Padaria"]["payment_method"] == "debit" and rows["Padaria"]["kind"] == "expense"
        assert rows["Freela"]["kind"] == "income" and rows["Freela"]["payment_method"] == "other"

        # The exported file can be imported back into another account unchanged.
        exported = client.get("/export/transactions.csv").text.lstrip("﻿")
        assert ";1234.56;" in exported
        second_id = client.post("/accounts", json={"name": "Cópia", "account_type": "checking"}).json()["id"]
        assert _import(client, second_id, exported).json()["imported"] == 2


def test_budgets_can_be_copied_from_the_previous_month(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        for category, amount in (("Mercado", "800.00"), ("Lazer", "300.00")):
            assert client.post("/budgets", json={"category": category, "year": 2026, "month": 12, "amount": amount}).status_code == 201
        assert client.post("/budgets", json={"category": "Lazer", "year": 2027, "month": 1, "amount": "150.00"}).status_code == 201

        copied = client.post("/budgets/copy", json={"year": 2027, "month": 1})
        assert copied.status_code == 200
        assert (copied.json()["copied"], copied.json()["source_period"]) == (1, "2026-12")
        january = {b["category"]: b["amount"] for b in client.get("/budgets?year=2027&month=1").json()}
        assert january == {"Mercado": "800.00", "Lazer": "150.00"}  # existing limit untouched

        assert client.post("/budgets/copy", json={"year": 2027, "month": 1}).json()["copied"] == 0
        assert client.post("/budgets/copy", json={"year": 2026, "month": 6}).json()["available"] == 0
        assert client.post("/budgets/copy", json={"year": 2026, "month": 12, "source_year": 2026, "source_month": 12}).status_code == 422


def test_automatic_backup_creates_daily_snapshots_and_rotates(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    monkeypatch.setenv("LUCA_BACKUP_KEEP", "2")
    auth.init_auth_db()
    user = auth.create_user("Teste", "teste@example.test", "senha-de-teste-123")
    backups = tmp_path / "backups"

    assert main._run_automatic_backups(date(2026, 11, 1)) == 2      # control DB + one profile
    assert main._run_automatic_backups(date(2026, 11, 1)) == 0      # once per day
    main._run_automatic_backups(date(2026, 11, 2))
    main._run_automatic_backups(date(2026, 11, 3))
    names = sorted(p.name for p in backups.glob(f"{user['id']}-*.db"))
    assert names == [f"{user['id']}-2026-11-02.db", f"{user['id']}-2026-11-03.db"]
    assert not list(backups.glob("*.partial"))
    with sqlite3.connect(backups / names[-1]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] > 0

    monkeypatch.setenv("LUCA_BACKUP_KEEP", "0")
    assert main._run_automatic_backups(date(2026, 11, 4)) == 0


def test_account_initial_balance_can_be_edited_and_unknown_fields_are_rejected(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name": "Caixa", "account_type": "wallet", "initial_balance": "0"}).json()
        url = f"/accounts/{account['id']}"
        updated = client.patch(url, json={"initial_balance": "350.50", "name": "Caixa da loja"})
        assert updated.status_code == 200
        assert (updated.json()["initial_balance"], updated.json()["balance"], updated.json()["name"]) == ("350.50", "350.50", "Caixa da loja")
        client.post("/transactions", json={"account_id": account["id"], "kind": "expense", "amount": "50.00",
                                           "description": "Compra", "payment_method": "cash"})
        assert client.patch(url, json={"initial_balance": "400"}).json()["balance"] == "350.00"
        # A field the API does not know must fail loudly instead of "saving" nothing.
        assert client.patch(url, json={"saldo": "10"}).status_code == 422
        assert client.patch(url, json={"initial_balance": None}).status_code == 422
        card = client.post("/accounts", json={"name": "Cartão", "account_type": "credit_card"}).json()
        assert client.patch(f"/accounts/{card['id']}", json={"initial_balance": "-5"}).status_code == 422


def test_transfer_that_overdraws_the_origin_account_warns_but_is_saved(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        caixa = client.post("/accounts", json={"name": "Caixa", "account_type": "checking", "initial_balance": "0"}).json()
        revolut = client.post("/accounts", json={"name": "Revolut", "account_type": "checking", "initial_balance": "428.89"}).json()
        result = client.post("/transfers", json={"from_account_id": caixa["id"], "to_account_id": revolut["id"], "amount": "100.00"})
        assert result.status_code == 201
        assert "saldo negativo" in result.json()["warning"] and "-100,00" in result.json()["warning"]
        balances = {a["name"]: a["balance"] for a in client.get("/accounts").json()}
        assert balances == {"Caixa": "-100.00", "Revolut": "528.89"}
        # Fixing the initial balance resolves it, exactly as the warning suggests.
        assert client.patch(f"/accounts/{caixa['id']}", json={"initial_balance": "500"}).json()["balance"] == "400.00"
        ok = client.post("/transfers", json={"from_account_id": caixa["id"], "to_account_id": revolut["id"], "amount": "50.00"})
        assert ok.json()["warning"] is None


def test_fatura_payment_can_be_deleted_and_restores_debt_and_balance(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "initial_balance": "1000"}).json()["id"]
        client.post("/transactions", json={"account_id": bank, "kind": "expense", "amount": "300.00", "description": "TV",
                                           "payment_method": "credit", "occurred_at": "2026-11-01T12:00:00"})
        paid = client.post("/credit-payments", json={"credit_account_id": bank, "from_account_id": bank, "amount": "300.00", "occurred_at": "2026-11-10"})
        assert paid.status_code == 201
        assert client.get("/summary").json()["credit_card_debt_total"] == "0.00"
        assert client.get("/accounts").json()[0]["balance"] == "700.00"

        deleted = client.delete(f"/credit-payments/{paid.json()['id']}")
        assert deleted.status_code == 200
        assert client.get("/credit-payments").json() == []
        assert client.get("/summary").json()["credit_card_debt_total"] == "300.00"
        assert client.get("/accounts").json()[0]["balance"] == "1000.00"
        assert client.delete(f"/credit-payments/{paid.json()['id']}").status_code == 404


def test_transfers_are_listed_and_can_be_deleted_to_restore_balances(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        a = client.post("/accounts", json={"name": "Caixa", "account_type": "checking", "initial_balance": "200"}).json()["id"]
        b = client.post("/accounts", json={"name": "Revolut", "account_type": "checking", "initial_balance": "0"}).json()["id"]
        transfer = client.post("/transfers", json={"from_account_id": a, "to_account_id": b, "amount": "100.00"}).json()
        listed = client.get("/transfers").json()
        assert [(t["from_account"], t["to_account"], t["amount"]) for t in listed] == [("Caixa", "Revolut", "100.00")]
        assert client.delete(f"/transfers/{transfer['id']}").status_code == 200
        assert {x["name"]: x["balance"] for x in client.get("/accounts").json()} == {"Caixa": "200.00", "Revolut": "0.00"}


def test_interface_exposes_movements_panel_goal_archive_and_clear_labels():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    html = (root / "app/static/index.html").read_text(encoding="utf-8")
    js = (root / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="movements-panel"' in html and "renderMovements" in js and "data-delete-movement" in js
    assert "data-archive-goal" in js
    assert "Pagar fatura do cartão" in html and "Quitar compras" not in html
    assert "Exportar mês (CSV)" in html and "Exportar lista (CSV)" in html
    assert "orçamento" not in js.lower()


def test_account_type_can_be_changed_between_plain_types_but_not_for_cards(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name": "Reserva", "account_type": "checking", "initial_balance": "100"}).json()
        changed = client.patch(f"/accounts/{account['id']}", json={"account_type": "savings"})
        assert changed.status_code == 200 and changed.json()["account_type"] == "savings" and changed.json()["balance"] == "100.00"
        assert [a["name"] for a in client.get("/investments/overview").json()["savings_accounts"]] == ["Reserva"]
        assert client.patch(f"/accounts/{account['id']}", json={"account_type": "credit_card"}).status_code == 422
        assert client.patch(f"/accounts/{account['id']}", json={"account_type": None}).status_code == 422
        card = client.post("/accounts", json={"name": "Cartão", "account_type": "credit_card"}).json()
        assert client.patch(f"/accounts/{card['id']}", json={"account_type": "checking"}).status_code == 422
