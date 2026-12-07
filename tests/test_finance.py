from datetime import date, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.database import init_db
from app.main import app


def client_for(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "luca-test.db"))
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control-test.db"))
    init_db()
    return TestClient(app)


def test_accounts_transactions_installments_transfers_and_summary(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking","initial_balance":"1500.00","is_default":True})
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings","initial_balance":"3000.00"})
        card = client.post("/accounts", json={"name":"Cartão Nubank","account_type":"credit_card","initial_balance":"100.00","credit_limit":"4000.00","closing_day":10,"due_day":17})
        assert bank.status_code == moms.status_code == card.status_code == 201
        bank_id, moms_id, card_id = bank.json()["id"], moms.json()["id"], card.json()["id"]

        expense = client.post("/transactions", json={"account_id":bank_id,"kind":"expense","amount":"45.90","description":"Almoço","category":"Alimentação","payment_method":"debit","occurred_at":"2026-11-03T12:00:00"})
        assert expense.status_code == 201
        assert expense.json()["count"] == 1

        installment = client.post("/transactions", json={"account_id":card_id,"kind":"expense","amount":"600.00","description":"Notebook","category":"Compras","payment_method":"credit","installments_total":6,"installment_amount_mode":"per_installment","occurred_at":"2026-11-03T12:00:00"})
        assert installment.status_code == 201
        assert installment.json()["count"] == 6
        assert [x["amount"] for x in installment.json()["items"]] == ["600.00"] * 6
        assert installment.json()["installment_amount"] == "600.00"
        assert installment.json()["total_amount"] == "3600.00"
        assert installment.json()["items"][0]["occurred_at"].startswith("2026-11")
        assert installment.json()["items"][1]["occurred_at"].startswith("2026-12")

        transfer = client.post("/transfers", json={"from_account_id":bank_id,"to_account_id":moms_id,"amount":"200.00"})
        assert transfer.status_code == 201
        pay_bill = client.post("/transfers", json={"from_account_id":bank_id,"to_account_id":card_id,"amount":"150.00"})
        assert pay_bill.status_code == 201

        summary = client.get("/summary").json()
        by_name = {a["name"]:a["balance"] for a in summary["accounts"]}
        assert by_name["Nubank"] == "1104.10"
        assert by_name["Conta da mãe"] == "3200.00"
        assert by_name["Cartão Nubank"] == "3550.00"
        assert summary["credit_card_debt_total"] == "3550.00"
        assert summary["net_worth"] == "754.10"


def test_credit_rules_and_same_account_transfer(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Banco","account_type":"checking"}).json()["id"]
        card = client.post("/accounts", json={"name":"Card","account_type":"credit_card"}).json()["id"]
        # New model: a credit purchase is associated with the bank/account used to track it;
        # no separate card account is required. Legacy card accounts remain supported.
        credit_purchase = client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"10","description":"Compra no crédito","category":"Outros","payment_method":"credit"})
        assert credit_purchase.status_code == 201
        same = client.post("/transfers", json={"from_account_id":bank,"to_account_id":bank,"amount":"10"})
        assert same.status_code == 422
        good = client.post("/transactions", json={"account_id":card,"kind":"expense","amount":"10","description":"Compra","category":"Outros","payment_method":"credit"})
        assert good.status_code == 201


def test_budgets_goals_and_recurring(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Caixa","account_type":"checking","initial_balance":"1000"}).json()["id"]
        expense = client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"120","description":"Mercado","category":"Mercado","payment_method":"pix","occurred_at":"2026-11-03T10:00:00"})
        assert expense.status_code == 201
        budget = client.post("/budgets", json={"category":"Mercado","year":2026,"month":11,"amount":"300"})
        assert budget.status_code == 201
        budgets = client.get("/budgets?year=2026&month=11").json()
        assert budgets[0]["spent"] == "120.00"
        assert budgets[0]["remaining"] == "180.00"

        goal = client.post("/goals", json={"name":"Viagem","target_amount":"2000","current_amount":"200"})
        goal_id = goal.json()["id"]
        mov = client.post(f"/goals/{goal_id}/movements", json={"kind":"contribution","amount":"100"})
        assert mov.status_code == 200
        assert mov.json()["current_amount"] == "300.00"

        credit_recurrence = client.post("/recurring", json={"account_id":bank,"kind":"expense","amount":"50","description":"Compra recorrente no crédito","category":"Compras","payment_method":"credit","frequency":"monthly","next_due_date":"2026-11-01"})
        assert credit_recurrence.status_code == 201
        recurrence = client.post("/recurring", json={"account_id":bank,"kind":"expense","amount":"50","description":"Internet","category":"Moradia","payment_method":"debit","frequency":"monthly","next_due_date":"2026-11-01"})
        assert recurrence.status_code == 201
        gen = client.post("/recurring/generate?through=2026-11-03")
        assert gen.json()["generated"] == 2
        next_rules = client.get("/recurring").json()
        assert next_rules[0]["next_due_date"] == "2026-12-01"


def test_assistant_parser_and_default_account(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        acct = client.post("/accounts", json={"name":"Nubank","account_type":"checking","is_default":True}).json()
        parsed = client.post("/assistant/parse", json={"text":"Gastei R$ 45,90 no almoço no débito pela Nubank"}).json()
        assert parsed["amount"] == "45.90"
        assert parsed["account_id"] == acct["id"]
        assert parsed["payment_method"] == "debit"
        assert parsed["category"] == "Alimentação"
        assert parsed["description"] == "almoço"
        assert parsed["ready"] is True
        thousand = client.post("/assistant/parse", json={"text":"Gastei R$ 1.200 no almoço no débito pela Nubank"}).json()
        assert thousand["amount"] == "1200"
        no_separator = client.post("/assistant/parse", json={"text":"Recebi R$ 4500 de salário na Nubank"}).json()
        assert no_separator["amount"] == "4500"
        assert no_separator["kind"] == "income"
        from datetime import date, timedelta
        two_days_ago = client.post("/assistant/parse", json={"text":"Gastei 12 reais anteontem no almoço no débito pela Nubank"}).json()
        assert two_days_ago["occurred_at"].startswith((date.today()-timedelta(days=2)).isoformat())



def test_assistant_extracts_reason_as_short_description_and_classifies_tattoo_as_personal_care(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        mom = client.post("/accounts", json={"name":"Mãe","account_type":"savings","is_default":True}).json()

        deposit = client.post("/assistant/parse", json={
            "text":"Depositei R$ 2.500,00 na conta da mãe em 26/10 motivo: Cabal"
        }).json()
        assert deposit["kind"] == "income"
        assert deposit["amount"] == "2500.00"
        assert deposit["account_id"] == mom["id"]
        assert deposit["description"] == "Cabal"

        tattoo = client.post("/assistant/parse", json={
            "text":"Gastei R$ 1.000,00 na conta da mãe em motivo: Tatuagem."
        }).json()
        assert tattoo["kind"] == "expense"
        assert tattoo["amount"] == "1000.00"
        assert tattoo["account_id"] == mom["id"]
        assert tattoo["description"] == "Tatuagem"
        assert tattoo["category"] == "Cuidados pessoais"

        tattoo_deposit = client.post("/assistant/parse", json={
            "text":"Gastei R$ 100,00 na conta da mãe em 05/10 motivo: Sinal tatuagem."
        }).json()
        assert tattoo_deposit["description"] == "Sinal tatuagem"
        assert tattoo_deposit["category"] == "Cuidados pessoais"

        direct_tattoo = client.post("/assistant/parse", json={
            "text":"Gastei R$ 250,00 na tatuagem."
        }).json()
        assert direct_tattoo["description"] == "tatuagem"
        assert direct_tattoo["category"] == "Cuidados pessoais"


def test_assistant_distinguishes_tattoo_service_from_tattoo_course(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        client.post("/accounts", json={"name":"Nubank","account_type":"checking","is_default":True})
        tattoo = client.post("/assistant/parse", json={"text":"Paguei R$ 250 pela tatuagem"}).json()
        course = client.post("/assistant/parse", json={"text":"Paguei R$ 300 por um curso de tatuagem"}).json()
        assert tattoo["category"] == "Cuidados pessoais"
        assert course["category"] == "Educação"


def test_ollama_cannot_override_specific_rule_category_or_clean_description(tmp_path, monkeypatch):
    import json

    class FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            content = {
                "description":"Gastei R$ 1.000,00 na conta da mãe em motivo: Tatuagem.",
                "category":"Educação",
            }
            return json.dumps({"message":{"content":json.dumps(content)}}).encode("utf-8")

    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setattr("app.assistant.urllib.request.urlopen", lambda *args, **kwargs: FakeResponse())
    with client_for(tmp_path, monkeypatch) as client:
        client.post("/accounts", json={"name":"Mãe","account_type":"savings","is_default":True})
        parsed = client.post("/assistant/parse", json={
            "text":"Gastei R$ 1.000,00 na conta da mãe em motivo: Tatuagem."
        }).json()
        assert parsed["description"] == "Tatuagem"
        assert parsed["category"] == "Cuidados pessoais"
        assert parsed["source"] == "rules"


def test_assistant_recognizes_deposits_without_payment_method_and_updates_balance(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking"}).json()
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings"}).json()

        parsed = client.post("/assistant/parse", json={"text":"depositei 2400 cabal na conta mãe"}).json()
        assert parsed["kind"] == "income"
        assert parsed["amount"] == "2400"
        assert parsed["account_id"] == moms["id"]
        assert parsed["account_name"] == "Conta da mãe"
        assert parsed["payment_method"] == "other"  # income without an explicit method stays unspecified
        assert parsed["ready"] is True
        assert parsed["description"].casefold() == "cabal"

        saved = client.post("/transactions", json={
            "account_id": parsed["account_id"], "kind": parsed["kind"], "amount": parsed["amount"],
            "description": parsed["description"], "category": parsed["category"],
            "payment_method": parsed["payment_method"], "occurred_at": parsed["occurred_at"],
        })
        assert saved.status_code == 201
        balance = {row["name"]: row["balance"] for row in client.get("/accounts").json()}
        assert balance["Conta da mãe"] == "2400.00"
        assert balance["Nubank"] == "0.00"


def test_assistant_recognizes_expenses_without_forcing_payment_method(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings"}).json()
        parsed = client.post("/assistant/parse", json={"text":"Gastei 85 reais de mercado na conta mãe"}).json()
        assert parsed["kind"] == "expense"
        assert parsed["amount"] == "85"
        assert parsed["account_id"] == moms["id"]
        assert parsed["category"] == "Mercado"
        assert parsed["payment_method"] == "debit"  # the unique profile default is applied
        assert parsed["ready"] is True
        assert parsed["description"] == "mercado"


def test_assistant_parses_account_to_account_transfers(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking","initial_balance":"1000"}).json()
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings"}).json()
        parsed = client.post("/assistant/parse", json={"text":"Transferi R$ 500 da Nubank para a conta da mãe"}).json()
        assert parsed["kind"] == "transfer"
        assert parsed["amount"] == "500"
        assert parsed["from_account_id"] == bank["id"]
        assert parsed["to_account_id"] == moms["id"]
        assert parsed["ready"] is True
        transfer = client.post("/transfers", json={
            "from_account_id": parsed["from_account_id"], "to_account_id": parsed["to_account_id"],
            "amount": parsed["amount"], "description": parsed["description"], "occurred_at": parsed["occurred_at"],
        })
        assert transfer.status_code == 201
        balances = {row["name"]: row["balance"] for row in client.get("/accounts").json()}
        assert balances["Nubank"] == "500.00"
        assert balances["Conta da mãe"] == "500.00"


def test_assistant_parses_bare_dated_income_entry(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings","is_default":True}).json()
        parsed = client.post("/assistant/parse", json={"text":"20/07 Entrada Cabal 2400"}).json()
        assert parsed["kind"] == "income"
        assert parsed["amount"] == "2400"
        assert parsed["description"] == "Cabal"
        assert parsed["account_id"] == moms["id"]
        assert parsed["occurred_at"].startswith(f"{date.today().year}-07-20")
        assert parsed["ready"] is True


def test_assistant_does_not_guess_credit_when_user_only_says_card(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking"}).json()
        parsed = client.post("/assistant/parse", json={"text":"Gastei R$ 180 no cartão pela Nubank"}).json()
        assert parsed["kind"] == "expense"
        assert parsed["account_id"] == bank["id"]
        assert parsed["category"] == "Outros"
        assert any("qual cartão" in field for field in parsed["missing_fields"])
        assert parsed["ready"] is False


def test_assistant_prefers_credit_card_when_bank_and_card_share_brand(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking"}).json()
        card = client.post("/accounts", json={"name":"Cartão Nubank","account_type":"credit_card"}).json()
        parsed = client.post("/assistant/parse", json={"text":"Comprei um monitor de R$ 1.500 no crédito pela Nubank"}).json()
        assert parsed["kind"] == "expense"
        assert parsed["amount"] == "1500"
        assert parsed["account_id"] == card["id"]
        assert parsed["account_id"] != bank["id"]
        assert parsed["payment_method"] == "credit"
        assert parsed["ready"] is True


def test_assistant_does_not_confuse_person_mention_with_account_alias(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking","is_default":True}).json()
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings"}).json()
        parsed = client.post("/assistant/parse", json={"text":"Paguei R$ 500 para minha mãe"}).json()
        assert parsed["kind"] == "expense"
        assert parsed["account_id"] == bank["id"]
        assert parsed["account_id"] != moms["id"]


def test_ollama_cannot_override_financial_intent_or_amount(tmp_path, monkeypatch):
    import json

    class FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            # Even if a model response tries to change financial fields or
            # category, the rules keep those values; Ollama can only fill a
            # generic description.
            content = {"kind":"expense", "amount":"1", "account_name":"Nubank", "description":"Depósito Cabal", "category":"Investimentos"}
            return json.dumps({"message":{"content":json.dumps(content)}}).encode("utf-8")

    monkeypatch.setenv("OLLAMA_ENABLED", "1")
    monkeypatch.setattr("app.assistant.urllib.request.urlopen", lambda *args, **kwargs: FakeResponse())
    with client_for(tmp_path, monkeypatch) as client:
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings"}).json()
        parsed = client.post("/assistant/parse", json={"text":"Depositei R$ 2.400 na conta mãe"}).json()
        assert parsed["kind"] == "income"
        assert parsed["amount"] == "2400"
        assert parsed["account_id"] == moms["id"]
        assert parsed["category"] == "Outros"

def test_edit_delete_and_account_archive(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Banco","account_type":"checking","initial_balance":"30"}).json()["id"]
        tx = client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"20","description":"Café","category":"Alimentação","payment_method":"pix"}).json()["items"][0]
        updated = client.patch(f"/transactions/{tx['id']}",json={"description":"Café e pão","amount":"30"})
        assert updated.status_code == 200
        assert updated.json()["amount"] == "30.00"
        archived = client.delete(f"/accounts/{bank}")
        assert archived.status_code == 200
        assert client.get("/accounts").json() == []
        assert client.get("/transactions").json()[0]["description"] == "Café e pão"
        deleted = client.delete(f"/transactions/{tx['id']}")
        assert deleted.status_code == 200


def test_v01_migration_preserves_old_accounts(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as c:
        c.executescript("""
        CREATE TABLE accounts(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL COLLATE NOCASE UNIQUE,account_type TEXT NOT NULL,initial_balance_cents INTEGER NOT NULL DEFAULT 0,currency TEXT NOT NULL DEFAULT 'BRL',active INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE transactions(id INTEGER PRIMARY KEY AUTOINCREMENT,account_id INTEGER NOT NULL,kind TEXT NOT NULL,amount_cents INTEGER NOT NULL,description TEXT NOT NULL,category TEXT NOT NULL,payment_method TEXT NOT NULL,occurred_at TEXT NOT NULL,notes TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE transfers(id INTEGER PRIMARY KEY AUTOINCREMENT,from_account_id INTEGER NOT NULL,to_account_id INTEGER NOT NULL,amount_cents INTEGER NOT NULL,description TEXT NOT NULL,occurred_at TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO accounts(name,account_type,initial_balance_cents) VALUES('Conta antiga','checking',12345);
        """)
    monkeypatch.setenv("PIERRE_DATABASE_PATH",str(db))
    init_db()
    with sqlite3.connect(db) as c:
        cols={row[1] for row in c.execute('PRAGMA table_info(accounts)')}
        assert {'credit_limit_cents','closing_day','due_day','is_default'}.issubset(cols)
        assert c.execute("SELECT name,initial_balance_cents FROM accounts").fetchone()==('Conta antiga',12345)


def test_card_statement_and_monthly_report(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        card = client.post("/accounts", json={"name":"Cartão","account_type":"credit_card","closing_day":10,"due_day":17}).json()["id"]
        bank = client.post("/accounts", json={"name":"Banco","account_type":"checking"}).json()["id"]
        a = client.post("/transactions", json={"account_id":card,"kind":"expense","amount":"250","description":"Compra no ciclo","category":"Compras","payment_method":"credit","occurred_at":"2026-11-03T12:00:00"})
        b = client.post("/transactions", json={"account_id":card,"kind":"expense","amount":"80","description":"Depois do fechamento","category":"Compras","payment_method":"credit","occurred_at":"2026-11-12T12:00:00"})
        assert a.status_code == b.status_code == 201
        statement = client.get(f"/cards/{card}/statement?year=2026&month=11").json()
        assert statement["period_start"] == "2026-10-10"
        assert statement["period_end"] == "2026-11-09"  # closing day 10 starts the next statement
        assert statement["total"] == "250.00"
        report = client.get("/reports/monthly?year=2026&month=11").json()
        assert report["expense_total"] == "330.00"


def test_csv_export_import_and_consistent_backup(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Conta","account_type":"checking"}).json()["id"]
        client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"19.90","description":"Café","category":"Alimentação","payment_method":"pix","occurred_at":"2026-11-03T12:00:00"})
        exported = client.get("/export/transactions.csv")
        assert exported.status_code == 200
        assert "Café" in exported.content.decode("utf-8-sig")
        backup = client.get("/backup")
        assert backup.status_code == 200
        assert backup.content[:16] == b"SQLite format 3\x00"
        csv_data = "data;tipo;descricao;categoria;valor;forma_pagamento\n2026-11-02;income;Reembolso;Outros;50,00;pix\n".encode("utf-8")
        imported = client.post(f"/import/transactions-csv?account_id={bank}",files={"file":("lancamentos.csv",csv_data,"text/csv")})
        assert imported.status_code == 200
        assert imported.json()["imported"] == 1
        assert len(client.get("/transactions?year=2026&month=11").json()) == 2


def test_archive_requires_zero_balance_and_profiles_are_isolated(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.database import get_connection
    import json

    monkeypatch.delenv("LUCA_TESTING", raising=False)
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(tmp_path / "legacy.db"))
    init_db()
    with get_connection() as conn:
        conn.execute("INSERT INTO accounts(name,account_type,initial_balance_cents,currency,active,credit_limit_cents,is_default) VALUES('Conta antiga','checking',2500,'BRL',1,0,1)")

    with TestClient(app) as admin:
        setup = admin.post("/auth/setup", json={"display_name":"Lucas","email":"lucas@example.test","password":"senha-de-teste-123"})
        assert setup.status_code == 200
        assert setup.json()["legacy_data_imported"] is True
        backups = list(tmp_path.glob("legacy-backup-before-user-migration-*.db"))
        assert len(backups) == 1
        assert [x["name"] for x in admin.get("/accounts").json()] == ["Conta antiga"]
        account_id = admin.get("/accounts").json()[0]["id"]
        appearance = admin.patch("/settings", json={"font_family":"Space Grotesk", "font_scale":"1.1", "density":"compact"})
        assert appearance.status_code == 200
        invite = admin.post("/auth/invites")
        assert invite.status_code == 200
        invite_code = invite.json()["invite_code"]
        # The administrator cannot archive an account with a non-zero balance.
        assert admin.delete(f"/accounts/{account_id}").status_code == 409
        assert admin.post("/accounts", json={"name":"Conta Lucas","account_type":"checking"}).status_code == 201

    with TestClient(app) as friend:
        registration = friend.post("/auth/register", json={"display_name":"Rafael","email":"rafael@example.test","password":"outra-senha-123","invite_code":invite_code})
        assert registration.status_code == 200
        friend_settings = friend.get("/settings").json()
        assert friend_settings["font_family"] == "Inter"  # Preferences are isolated per profile.
        created = friend.post("/accounts", json={"name":"Conta Rafael","account_type":"checking"})
        assert created.status_code == 201
        names = [x["name"] for x in friend.get("/accounts").json()]
        assert names == ["Conta Rafael"]
        # A guessed ID from another tenant is not visible in Rafael's database.
        assert friend.get("/transactions/1").status_code in (404, 405)

    with TestClient(app) as admin_again:
        assert admin_again.post("/auth/login", json={"email":"lucas@example.test","password":"senha-de-teste-123"}).status_code == 200
        names = [x["name"] for x in admin_again.get("/accounts").json()]
        saved_appearance = admin_again.get("/settings").json()
        assert saved_appearance["font_family"] == "Space Grotesk"
        assert saved_appearance["font_scale"] == "1.1"
        assert saved_appearance["density"] == "compact"
        assert set(names) == {"Conta antiga", "Conta Lucas"}
        assert "Conta Rafael" not in names

def test_local_assistant_answers_account_and_category_questions(tmp_path, monkeypatch, freeze_today):
    freeze_today("2026-11-19")   # fixed dates in this test assume this calendar day
    with client_for(tmp_path, monkeypatch) as client:
        moms = client.post("/accounts", json={"name":"Conta da mãe","account_type":"savings","initial_balance":"2500"}).json()["id"]
        client.post("/transactions", json={"account_id":moms,"kind":"expense","amount":"80","description":"Almoço","category":"Alimentação","payment_method":"pix","occurred_at":"2026-11-03T12:00:00"})
        account_answer = client.post("/assistant/chat", json={"message":"Quanto tenho na Conta da mãe?"}).json()["reply"]
        assert "R$ 2.420,00" in account_answer
        category_answer = client.post("/assistant/chat", json={"message":"Quanto gastei com Alimentação este mês?"}).json()["reply"]
        assert "Alimentação" in category_answer and "R$ 80,00" in category_answer



def test_assistant_answers_friends_ledger_balances(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        client.post("/friends/entries", json={
            "person_name":"Rafael", "direction":"receivable", "description":"Hospedagem", "amount":"300.00"
        })
        client.post("/friends/entries", json={
            "person_name":"Rafael", "direction":"payable", "description":"Ingressos", "amount":"80.00"
        })
        client.post("/friends/entries", json={
            "person_name":"Ana", "direction":"receivable", "description":"Jantar", "amount":"50.00"
        })
        client.post("/friends/entries", json={
            "person_name":"João", "direction":"receivable", "description":"Carona", "amount":"20.00"
        })
        # Accented names should still be grouped case-insensitively.
        client.post("/friends/entries", json={
            "person_name":"JOÃO", "direction":"receivable", "description":"Combustível", "amount":"10.00"
        })
        total_receivable = client.post("/assistant/chat", json={"message":"Quanto tenho a receber?"}).json()["reply"]
        assert "R$ 380,00" in total_receivable
        total_payable = client.post("/assistant/chat", json={"message":"Quanto tenho a pagar aos amigos?"}).json()["reply"]
        assert "R$ 80,00" in total_payable
        person = client.post("/assistant/chat", json={"message":"Qual meu saldo com Rafael?"}).json()["reply"]
        assert "R$ 300,00" in person
        assert "R$ 80,00" in person
        assert "R$ 220,00" in person
        joined_name = client.get("/friends/overview").json()["people"]
        joao = next(item for item in joined_name if item["person_name"] == "João")
        assert joao["receivable"] == "30.00"

def test_friend_ledger_partial_payments_totals_and_reminders(tmp_path, monkeypatch):
    from datetime import date, timedelta

    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name":"Conta principal","account_type":"checking","initial_balance":"1000"}).json()
        today = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        receivable = client.post("/friends/entries", json={
            "person_name":"Rafael", "direction":"receivable", "description":"Parte da hospedagem",
            "amount":"300.00", "due_date":tomorrow, "remind_on":today, "reminder_enabled":True,
        })
        payable = client.post("/friends/entries", json={
            "person_name":"Rafael", "direction":"payable", "description":"Ingressos que ele comprou",
            "amount":"80.00", "due_date":tomorrow,
        })
        assert receivable.status_code == 201
        assert payable.status_code == 201
        assert receivable.json()["status"] == "due_soon"

        overview = client.get("/friends/overview").json()
        assert overview["receivable_total"] == "300.00"
        assert overview["payable_total"] == "80.00"
        assert overview["net_total"] == "220.00"
        assert len(overview["people"]) == 1
        assert overview["people"][0]["person_name"] == "Rafael"

        reminders = client.get("/friends/reminders").json()
        assert reminders["count"] == 1
        assert reminders["items"][0]["id"] == receivable.json()["id"]
        ack = client.post(f"/friends/entries/{receivable.json()['id']}/reminder/acknowledge")
        assert ack.status_code == 200
        assert client.get("/friends/reminders").json()["count"] == 0

        part = client.post(f"/friends/entries/{receivable.json()['id']}/settlements", json={"amount":"125.00", "settled_at":today, "description":"Pix parcial"})
        assert part.status_code == 201
        assert part.json()["settled_amount"] == "125.00"
        assert part.json()["remaining_amount"] == "175.00"
        assert part.json()["status"] == "partial"
        assert part.json()["created_transaction"]["kind"] == "income"
        assert part.json()["created_transaction"]["account_name"] == "Conta principal"
        assert client.get("/accounts").json()[0]["balance"] == "1125.00"

        too_much = client.post(f"/friends/entries/{receivable.json()['id']}/settlements", json={"amount":"200.00"})
        assert too_much.status_code == 422
        lower_total = client.patch(f"/friends/entries/{receivable.json()['id']}", json={"amount":"100.00"})
        assert lower_total.status_code == 422

        final = client.post(f"/friends/entries/{receivable.json()['id']}/settlements", json={"amount":"175.00", "settled_at":today})
        assert final.status_code == 201
        assert final.json()["status"] == "settled"
        history = client.get(f"/friends/entries/{receivable.json()['id']}/settlements").json()
        assert len(history) == 2
        updated = client.get("/friends/overview").json()
        assert updated["receivable_total"] == "0.00"
        assert updated["payable_total"] == "80.00"
        assert len(client.get("/transactions").json()) == 2
        assert client.get("/accounts").json()[0]["balance"] == "1300.00"


def test_friend_settlement_creates_linked_bank_transaction_and_protects_it(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        client.post("/accounts", json={"name":"Conta corrente","account_type":"checking","initial_balance":"1000"})
        entry = client.post("/friends/entries", json={
            "person_name":"Ana", "direction":"payable", "description":"Empréstimo", "amount":"200.00"
        }).json()
        assert client.get("/summary").json()["assets_total"] == "1000.00"
        payment = client.post(f"/friends/entries/{entry['id']}/settlements", json={"amount":"50.00"})
        assert payment.status_code == 201
        assert payment.json()["created_transaction"]["kind"] == "expense"
        assert payment.json()["created_transaction"]["amount"] == "50.00"
        assert client.get("/accounts").json()[0]["balance"] == "950.00"
        movements = client.get("/transactions").json()
        assert len(movements) == 1
        linked_id = movements[0]["id"]
        cannot_delete_movement = client.delete(f"/transactions/{linked_id}")
        assert cannot_delete_movement.status_code == 409
        cannot_change_value = client.patch(f"/transactions/{linked_id}", json={"amount":"75.00"})
        assert cannot_change_value.status_code == 409
        history = client.get(f"/friends/entries/{entry['id']}/settlements").json()
        assert history[0]["transaction_id"] == linked_id
        assert history[0]["account_name"] == "Conta corrente"
        cannot_delete = client.delete(f"/friends/entries/{entry['id']}")
        assert cannot_delete.status_code == 409

        undone = client.delete(f"/friends/entries/{entry['id']}/settlements/{history[0]['id']}")
        assert undone.status_code == 200
        assert undone.json()["remaining_amount"] == "200.00"
        assert undone.json()["deleted_transaction"] is True
        assert client.get("/accounts").json()[0]["balance"] == "1000.00"
        assert client.get("/transactions").json() == []
        assert client.get(f"/friends/entries/{entry['id']}/settlements").json() == []



def test_friend_settlement_can_skip_auto_transaction_when_already_recorded_manually(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name":"Conta principal","account_type":"checking","initial_balance":"500"}).json()
        existing = client.post("/transactions", json={
            "account_id":account["id"], "kind":"income", "amount":"45",
            "description":"Recebimento da Letícia lançado manualmente", "category":"Reembolsos", "payment_method":"pix",
        })
        assert existing.status_code == 201
        entry = client.post("/friends/entries", json={
            "person_name":"Letícia", "direction":"receivable", "description":"Parte do jantar", "amount":"45"
        }).json()
        settlement = client.post(f"/friends/entries/{entry['id']}/settlements", json={
            "amount":"45", "create_transaction":False,
        })
        assert settlement.status_code == 201
        assert settlement.json()["transaction_created"] is False
        assert settlement.json()["created_transaction"] is None
        assert client.get("/accounts").json()[0]["balance"] == "545.00"
        assert len(client.get("/transactions").json()) == 1
        history = client.get(f"/friends/entries/{entry['id']}/settlements").json()
        assert history[0]["transaction_id"] is None


def test_friend_ledger_validation_and_delete_without_settlements(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        invalid = client.post("/friends/entries", json={"person_name":"A", "direction":"receivable", "description":"Teste", "amount":"10"})
        assert invalid.status_code == 422
        entry = client.post("/friends/entries", json={"person_name":"Bruno", "direction":"receivable", "description":"Cinema", "amount":"45"}).json()
        assert client.delete(f"/friends/entries/{entry['id']}").status_code == 200
        assert client.get("/friends/overview").json()["entries"] == []


def test_assistant_does_not_register_income_on_credit_card(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        card = client.post("/accounts", json={"name":"Cartão Azul","account_type":"credit_card"}).json()
        parsed = client.post("/assistant/parse", json={"text":"Recebi R$ 300 no Cartão Azul"}).json()
        assert parsed["kind"] == "income"
        assert parsed["account_id"] == card["id"]
        assert parsed["ready"] is False
        assert any("não cartão de crédito" in field for field in parsed["missing_fields"])


def test_dashboard_summary_includes_friend_receivables_and_payables(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        receivable = client.post("/friends/entries", json={
            "person_name": "Rafael", "direction": "receivable", "description": "Jantar", "amount": "120.00"
        })
        payable = client.post("/friends/entries", json={
            "person_name": "Marina", "direction": "payable", "description": "Ingresso", "amount": "75.50"
        })
        assert receivable.status_code == payable.status_code == 201
        summary = client.get("/summary").json()
        assert summary["friend_receivable_total"] == "120.00"
        assert summary["friend_payable_total"] == "75.50"
        assert summary["net_worth"] == "0.00"  # Friend IOUs are intentionally not mixed with bank assets.


def test_investments_overview_uses_existing_savings_and_investment_accounts_without_double_counting(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        checking = client.post("/accounts", json={"name": "Conta corrente", "account_type": "checking", "initial_balance": "1000"}).json()
        savings = client.post("/accounts", json={"name": "Reserva", "account_type": "savings", "initial_balance": "2500"}).json()
        investment = client.post("/accounts", json={"name": "CDB", "account_type": "investment", "initial_balance": "4000"}).json()
        moved = client.post("/transfers", json={"from_account_id": checking["id"], "to_account_id": savings["id"], "amount": "300"})
        assert moved.status_code == 201
        client.post("/goals", json={"name": "Viagem", "target_amount": "5000", "current_amount": "1000"})

        overview = client.get("/investments/overview").json()
        assert overview["savings_total"] == "2800.00"
        assert overview["investment_total"] == "4000.00"
        assert overview["combined_total"] == "6800.00"
        assert overview["savings_accounts"][0]["name"] == "Reserva"
        assert overview["investment_accounts"][0]["name"] == "CDB"
        assert overview["goals"][0]["name"] == "Viagem"


def test_appearance_preferences_are_saved_per_financial_profile(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        defaults = client.get("/settings").json()
        assert defaults["font_family"] == "Inter"
        assert defaults["font_scale"] == "1.0"
        assert defaults["density"] == "comfortable"

        saved = client.patch("/settings", json={
            "font_family": "Space Grotesk", "font_scale": "1.2", "density": "compact"
        })
        assert saved.status_code == 200
        prefs = saved.json()
        assert prefs["font_family"] == "Space Grotesk"
        assert prefs["font_scale"] == "1.2"
        assert prefs["density"] == "compact"

        invalid = client.patch("/settings", json={"font_family": "Comic Sans"})
        assert invalid.status_code == 422
        assert client.get("/settings").json()["font_family"] == "Space Grotesk"


def test_assistant_understands_many_natural_expense_wordings_and_cleans_metadata():
    from app.assistant import heuristic_parse

    nubank = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    variants = [
        "Gastei 120 reais hoje nubank no pix futebol",
        "Hoje no Pix paguei R$ 120,00 de futebol pela Nubank",
        "Paguei cento e vinte reais ontem na quadra pela Nubank via Pix",
        "Saiu R$ 120 do Nubank para pagar a pelada no Pix",
        "Foi 120 reais de futebol hoje pela Nubank no Pix",
        "Hoje no Pix paguei R$ 120,00 de futebol pela Nubank",
    ]
    for phrase in variants:
        parsed = heuristic_parse(phrase, nubank, 1)
        assert parsed["kind"] == "expense", phrase
        assert Decimal(parsed["amount"]) == Decimal("120"), phrase
        assert parsed["account_id"] == 1, phrase
        assert parsed["payment_method"] == "pix", phrase
        assert parsed["category"] == "Esportes", phrase
        expected_description = (
            "quadra" if "quadra" in phrase else
            "pelada" if "pelada" in phrase else
            "futebol"
        )
        assert parsed["description"].casefold() == expected_description, phrase
        assert "hoje" not in parsed["description"].casefold(), phrase
        assert "ontem" not in parsed["description"].casefold(), phrase
        assert parsed["ready"] is True, phrase


def test_assistant_understands_spoken_brl_amounts_with_thousands_and_centavos():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Inter", "account_type": "checking"}]
    cases = [
        ("Gastei cento e vinte reais na internet pela Inter", "120", "internet"),
        ("Paguei duzentos e cinquenta reais e cinquenta centavos ontem no mercado pela Inter", "250.5", "mercado"),
        ("Recebi dois mil e quinhentos reais e cinquenta centavos de freelance na Inter", "2500.5", "freelance"),
        ("Gastei dois mil e quinhentos na internet na Inter", "2500", "internet"),
        ("Paguei 120 conto de internet na Inter", "120", "internet"),
    ]
    for phrase, amount, description in cases:
        parsed = heuristic_parse(phrase, accounts, 1)
        assert parsed["amount"] == amount, phrase
        assert parsed["description"].casefold() == description, phrase
        assert parsed["account_id"] == 1, phrase


def test_assistant_prefers_transaction_total_over_quantity_and_does_not_confuse_99_with_transport():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    parsed = heuristic_parse("Comprei 2 camisetas por 120 na Nubank", accounts, 1)
    assert parsed["amount"] == "120"
    assert parsed["description"] == "2 camisetas"
    assert parsed["category"] == "Compras"

    market = heuristic_parse("Gastei R$ 99 no mercado pela Nubank", accounts, 1)
    assert market["amount"] == "99"
    assert market["category"] == "Mercado"


def test_assistant_distinguishes_sports_from_buying_shoes():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    sports = heuristic_parse("Paguei R$ 80 para jogar tênis na Nubank", accounts, 1)
    shoes = heuristic_parse("Comprei um tênis de R$ 350 na Nubank", accounts, 1)
    assert sports["category"] == "Esportes"
    assert shoes["category"] == "Compras"


def test_assistant_recognizes_weekdays_and_written_dates():
    from app.assistant import _detect_date

    today = date.today()
    assert _detect_date("Gastei ontem").isoformat() == (today - timedelta(days=1)).isoformat()
    assert _detect_date("Gastei na sexta passada").weekday() == 4
    assert _detect_date("Gastei dia 4 de novembro de 2026").isoformat() == "2026-11-04"


def test_assistant_recognizes_installment_variations_in_digits_and_words():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    for phrase in (
        "Comprei um monitor de R$ 1.500 em 5x no crédito pela Nubank",
        "Comprei um monitor de R$ 1.500 em 5 vezes no crédito pela Nubank",
        "Comprei um monitor de R$ 1.500 em cinco parcelas no crédito pela Nubank",
    ):
        parsed = heuristic_parse(phrase, accounts, 1)
        assert parsed["installments_total"] == 5, phrase
        assert parsed["installment_amount_mode"] == "purchase_total", phrase
        assert parsed["description"] == "monitor", phrase
        assert parsed["amount"] == "1500"
    monthly = heuristic_parse("Comprei o Sócio Furacão em 12 parcelas de R$ 124,16 cada no crédito pela Nubank", accounts, 1)
    assert monthly["installments_total"] == 12
    assert monthly["installment_amount_mode"] == "per_installment"


def test_assistant_understands_compact_amounts_and_transfer_synonyms():
    from app.assistant import heuristic_parse

    nubank = {"id": 1, "name": "Nubank", "account_type": "checking"}
    caixa = {"id": 2, "name": "Caixa", "account_type": "checking"}
    income = heuristic_parse("Recebi 2,5k de freelance na Nubank", [nubank], 1)
    assert Decimal(income["amount"]) == Decimal("2500")
    assert income["kind"] == "income"

    transfer = heuristic_parse("Mandei 500 reais da Caixa pra Nubank", [caixa, nubank])
    assert transfer["kind"] == "transfer"
    assert transfer["from_account_id"] == 2
    assert transfer["to_account_id"] == 1
    assert transfer["ready"] is True


def test_audio_transcription_uses_cached_local_model_with_portuguese_financial_context(tmp_path, monkeypatch):
    import app.assistant as assistant

    calls = {}

    class Segment:
        def __init__(self, text):
            self.text = text

    class FakeModel:
        def transcribe(self, audio_path, **kwargs):
            calls["audio_path"] = audio_path
            calls["kwargs"] = kwargs
            return iter([Segment("Gastei cento e vinte reais"), Segment("no futebol pela Nubank no Pix.")]), object()

    from types import SimpleNamespace
    import sys
    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(__version__="18.1.0"))
    audio_file = tmp_path / "voice.ogg"
    audio_file.write_bytes(b"fake audio bytes")
    monkeypatch.setenv("WHISPER_MODEL", "medium")
    monkeypatch.setenv("WHISPER_DEVICE", "cpu")
    monkeypatch.setenv("WHISPER_COMPUTE_TYPE", "int8")
    monkeypatch.setattr(assistant, "_load_whisper_model", lambda model, device, compute: FakeModel())
    monkeypatch.setattr(assistant, "_decode_audio_to_wav", lambda path: path)

    transcript = assistant.transcribe_audio(str(audio_file))
    assert transcript == "Gastei cento e vinte reais no futebol pela Nubank no Pix."
    assert calls["kwargs"]["language"] == "pt"
    assert calls["kwargs"]["beam_size"] == 5
    assert calls["kwargs"]["vad_filter"] is False
    assert "Nubank" in calls["kwargs"]["initial_prompt"]




def test_audio_decoder_normalizes_audio_to_wav_mono_16khz(tmp_path, monkeypatch):
    from pathlib import Path
    import sys
    import types
    import wave
    import app.assistant as assistant

    class PcmArray:
        def tobytes(self):
            return b"\x00\x00" * 8

    class OutputFrame:
        samples = 8
        def to_ndarray(self):
            return PcmArray()

    class Resampler:
        def __init__(self, **kwargs):
            assert kwargs == {"format": "s16", "layout": "mono", "rate": 16000}
        def resample(self, frame):
            return [OutputFrame()] if frame is not None else []

    class AudioStream:
        type = "audio"
        index = 0

    class Container:
        streams = [AudioStream()]
        def decode(self, audio):
            assert audio == 0
            return iter([object()])
        def close(self):
            pass

    fake_av = types.ModuleType("av")
    fake_av.open = lambda path, mode="r": Container()
    fake_av.audio = types.SimpleNamespace(resampler=types.SimpleNamespace(AudioResampler=Resampler))
    monkeypatch.setitem(sys.modules, "av", fake_av)

    source = tmp_path / "voice.oga"
    source.write_bytes(b"OggS" + b"x" * 256)
    normalized = assistant._decode_audio_to_wav(str(source))
    try:
        with wave.open(normalized, "rb") as wav_file:
            assert wav_file.getnchannels() == 1
            assert wav_file.getsampwidth() == 2
            assert wav_file.getframerate() == 16000
            assert wav_file.getnframes() == 8
    finally:
        Path(normalized).unlink(missing_ok=True)


def test_audio_transcription_surfaces_decoder_failure_instead_of_generic_message(tmp_path, monkeypatch):
    import app.assistant as assistant

    class BrokenModel:
        def transcribe(self, audio_path, **kwargs):
            raise RuntimeError("synthetic decoder failure")

    from types import SimpleNamespace
    import sys
    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(__version__="18.1.0"))
    audio_file = tmp_path / "voice.oga"
    audio_file.write_bytes(b"x" * 256)
    monkeypatch.setattr(assistant, "_load_whisper_model", lambda *args: BrokenModel())
    monkeypatch.setattr(assistant, "_decode_audio_to_wav", lambda path: path)

    try:
        assistant.transcribe_audio(str(audio_file))
        assert False, "Expected AudioTranscriptionError"
    except assistant.AudioTranscriptionError as exc:
        assert "RuntimeError" in str(exc)
        assert "synthetic decoder failure" in str(exc)


def test_audio_decoder_reports_missing_pyav_clearly(tmp_path, monkeypatch):
    import builtins
    import app.assistant as assistant

    audio_file = tmp_path / "voice.oga"
    audio_file.write_bytes(b"x" * 256)
    real_import = builtins.__import__

    def missing_av(name, *args, **kwargs):
        if name == "av":
            raise ModuleNotFoundError("No module named 'av'", name="av")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", missing_av)
    try:
        assistant._decode_audio_to_wav(str(audio_file))
        assert False, "Expected AudioTranscriptionError"
    except assistant.AudioTranscriptionError as exc:
        assert "PyAV" in str(exc)
        assert "ModuleNotFoundError" in str(exc)


def test_audio_status_reports_the_python_interpreter_serving_the_api(tmp_path, monkeypatch):
    import sys

    with client_for(tmp_path, monkeypatch) as client:
        status = client.get("/assistant/audio/status")
        assert status.status_code == 200
        payload = status.json()
        assert payload["python_executable"] == sys.executable
        assert "installed" in payload
        assert "import_ready" in payload
        assert "decoder" in payload
        assert "ready" in payload["decoder"]
        assert payload["model"]
        assert payload["automatic_setup"] is True
        assert "model_cached" in payload
        assert payload["model_download_policy"] == "first_audio_use"


def test_assistant_keeps_inter_account_separate_from_internet_description():
    from app.assistant import heuristic_parse

    inter = [{"id": 7, "name": "Inter", "account_type": "checking"}]
    parsed = heuristic_parse("Paguei R$ 120 de internet pela Inter via Pix", inter, 7)
    assert parsed["account_id"] == 7
    assert parsed["account_name"] == "Inter"
    assert parsed["description"] == "internet"
    assert parsed["category"] == "Moradia"


def test_assistant_understands_sale_as_income_not_purchase():
    from app.assistant import heuristic_parse

    nubank = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    parsed = heuristic_parse("Vendi meu celular por 2,5k na Nubank", nubank, 1)
    assert parsed["kind"] == "income"
    assert Decimal(parsed["amount"]) == Decimal("2500")
    assert parsed["description"] == "meu celular"
    assert parsed["category"] == "Vendas"


def test_assistant_removes_transaction_verbs_even_when_they_appear_mid_sentence():
    from app.assistant import heuristic_parse

    nubank = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    paid = heuristic_parse("Hoje no Pix paguei R$ 120,00 de futebol pela Nubank", nubank, 1)
    charged = heuristic_parse("A Nubank cobrou R$ 59,90 de assinatura", nubank, 1)

    assert paid["description"].casefold() == "futebol"
    assert charged["description"].casefold() == "assinatura"
    assert charged["category"] == "Assinaturas"


def test_whisper_import_error_is_reported_as_engine_failure_not_missing_package(monkeypatch):
    import builtins
    import app.assistant as assistant

    assistant.clear_whisper_model_cache()
    real_import = builtins.__import__

    def failing_import(name, *args, **kwargs):
        if name == "faster_whisper":
            raise ImportError("DLL load failed while importing _ext")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", failing_import)
    try:
        try:
            assistant._load_whisper_model("small", "cpu", "int8")
            assert False, "Expected audio engine failure"
        except assistant.AudioTranscriptionError as exc:
            assert "extensão/dependência nativa" in str(exc)
    finally:
        assistant.clear_whisper_model_cache()


def test_assistant_classifies_payroll_and_sale_wording_variants():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    payroll = heuristic_parse("Caiu meu pagamento de 3200 na Nubank", accounts, 1)
    sale = heuristic_parse("Ganhei R$ 300 vendendo um monitor na Nubank", accounts, 1)

    assert payroll["kind"] == "income"
    assert payroll["category"] == "Salário"
    assert sale["kind"] == "income"
    assert sale["category"] == "Vendas"
    assert sale["description"] == "monitor"


def test_categories_can_be_created_archived_and_restored_without_losing_history(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        initial = client.get('/categories').json()
        assert any(item['name'] == 'Cuidados pessoais' for item in initial)

        created = client.post('/categories', json={'name': 'Academia'})
        assert created.status_code == 201
        category_id = created.json()['id']
        assert any(item['name'] == 'Academia' for item in client.get('/categories').json())

        duplicate = client.post('/categories', json={'name': 'academia'})
        assert duplicate.status_code == 409

        archived = client.delete(f'/categories/{category_id}')
        assert archived.status_code == 200
        assert all(item['id'] != category_id for item in client.get('/categories').json())
        inactive = client.get('/categories?include_inactive=true').json()
        assert next(item for item in inactive if item['id'] == category_id)['active'] is False

        restored = client.post(f'/categories/{category_id}/restore')
        assert restored.status_code == 200
        assert any(item['id'] == category_id for item in client.get('/categories').json())


def test_default_payment_method_preference_is_saved_per_profile(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        methods = client.get('/payment-methods').json()
        initial_defaults = [item for item in methods if item['is_default']]
        assert len(initial_defaults) == 1
        assert initial_defaults[0]['code'] == 'debit'
        pix_id = next(item['id'] for item in methods if item['code'] == 'pix')

        saved = client.patch('/settings', json={'default_payment_method_id': pix_id})
        assert saved.status_code == 200
        assert saved.json()['default_payment_method_id'] == pix_id
        assert client.get('/settings').json()['default_payment_method_id'] == pix_id

        cleared = client.patch('/settings', json={'default_payment_method_id': None})
        assert cleared.status_code == 422
        assert client.get('/settings').json()['default_payment_method_id'] == pix_id
        methods_after = client.get('/payment-methods').json()
        assert sum(item['is_default'] for item in methods_after) == 1
        assert next(item for item in methods_after if item['is_default'])['id'] == pix_id


def test_recurring_keeps_selected_payment_method_when_generating_transaction(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank_id = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()['id']
        methods = client.get('/payment-methods').json()
        pix_id = next(item['id'] for item in methods if item['code'] == 'pix')

        due = date.today() - timedelta(days=1)
        created = client.post('/recurring', json={
            'account_id': bank_id,
            'kind': 'expense',
            'amount': '89.90',
            'description': 'Internet',
            'category': 'Moradia',
            'payment_method_id': pix_id,
            'frequency': 'monthly',
            'next_due_date': due.isoformat(),
        })
        assert created.status_code == 201

        rule = client.get('/recurring').json()[0]
        assert rule['payment_method_id'] == pix_id
        assert rule['payment_method'] == 'pix'
        assert rule['payment_method_display'].casefold() == 'pix'

        generated = client.post(f'/recurring/generate?through={date.today().isoformat()}')
        assert generated.status_code == 200
        assert generated.json()['generated'] == 1
        transaction = client.get('/transactions?limit=10').json()[0]
        assert transaction['payment_method'] == 'pix'
        assert transaction['payment_method_id'] == pix_id
        assert transaction['payment_method_display'].casefold() == 'pix'



def test_assistant_uses_profile_default_payment_method_when_message_omits_it(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking', 'is_default': True}).json()
        pix_id = next(item['id'] for item in client.get('/payment-methods').json() if item['code'] == 'pix')
        client.patch('/settings', json={'default_payment_method_id': pix_id})

        parsed = client.post('/assistant/parse', json={'text': 'Gastei R$ 35 no almoço pela Nubank'}).json()
        assert parsed['ready'] is True
        assert parsed['account_id'] == account['id']
        assert parsed['payment_method'] == 'pix'
        assert parsed['payment_method_id'] == pix_id
        assert parsed['payment_method_display'].casefold() == 'pix'



def test_first_account_is_default_and_default_account_is_applied_to_profile_settings(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        first = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()
        second = client.post('/accounts', json={'name': 'Inter', 'account_type': 'checking'}).json()
        assert first['is_default'] is True
        assert second['is_default'] is False
        assert client.get('/settings').json()['default_account_id'] == first['id']

        saved = client.patch('/settings', json={'default_account_id': second['id']})
        assert saved.status_code == 200
        assert saved.json()['default_account_id'] == second['id']
        rows = client.get('/accounts').json()
        assert [row['id'] for row in rows if row['is_default']] == [second['id']]


def test_archived_account_can_be_restored_and_permanently_deleted_only_without_history(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        main = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking', 'initial_balance': '100'}).json()
        unused = client.post('/accounts', json={'name': 'Carteira antiga', 'account_type': 'wallet'}).json()
        client.post('/transactions', json={'account_id': main['id'], 'kind': 'expense', 'amount': '100', 'description': 'Ajuste de saldo', 'category': 'Outros', 'payment_method': 'debit'})
        assert client.delete(f"/accounts/{main['id']}").status_code == 200

        archived = client.get('/accounts?include_inactive=true').json()
        archived_main = next(row for row in archived if row['id'] == main['id'])
        assert archived_main['active'] is False
        assert archived_main['history_count'] == 1
        assert archived_main['can_delete_permanently'] is False
        blocked = client.delete(f"/accounts/{main['id']}/permanent")
        assert blocked.status_code == 409
        assert 'histórico vinculado' in blocked.json()['detail'].casefold()

        restored = client.post(f"/accounts/{main['id']}/restore")
        assert restored.status_code == 200
        assert next(row for row in client.get('/accounts').json() if row['id'] == main['id'])['active'] is True

        assert client.delete(f"/accounts/{unused['id']}").status_code == 200
        archived = client.get('/accounts?include_inactive=true').json()
        unused_archived = next(row for row in archived if row['id'] == unused['id'])
        assert unused_archived['can_delete_permanently'] is True
        deleted = client.delete(f"/accounts/{unused['id']}/permanent")
        assert deleted.status_code == 200
        assert all(row['id'] != unused['id'] for row in client.get('/accounts?include_inactive=true').json())


def test_archiving_default_account_assigns_next_active_account(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        first = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()
        second = client.post('/accounts', json={'name': 'Inter', 'account_type': 'checking'}).json()
        archived = client.delete(f"/accounts/{first['id']}")
        assert archived.status_code == 200
        assert client.get('/settings').json()['default_account_id'] == second['id']


def test_archiving_selected_payment_method_falls_back_to_single_debit_default(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        custom = client.post('/payment-methods', json={'name': 'Vale-refeição'}).json()
        assert client.patch('/settings', json={'default_payment_method_id': custom['id']}).status_code == 200
        assert client.delete(f"/payment-methods/{custom['id']}").status_code == 200
        active_methods = client.get('/payment-methods').json()
        marked = [item for item in active_methods if item['is_default']]
        assert len(marked) == 1
        assert marked[0]['code'] == 'debit'
        assert client.get('/settings').json()['default_payment_method_id'] == marked[0]['id']


def test_assistant_cleans_compact_telegram_messages_without_payment_or_category_leaks():
    from app.assistant import heuristic_parse

    nubank = [{"id": 41, "name": "Nubank", "account_type": "checking"}]
    cases = [
        ("Agua 7 credito alimentacao", "7", "Água", "Alimentação", "credit"),
        ("Lanche 8,00 nubank credito", "8.00", "Lanche", "Alimentação", "credit"),
    ]
    for phrase, amount, description, category, payment in cases:
        parsed = heuristic_parse(phrase, nubank, 41)
        assert parsed["kind"] == "expense", phrase
        assert parsed["amount"] == amount, phrase
        assert parsed["description"] == description, phrase
        assert parsed["category"] == category, phrase
        assert parsed["payment_method"] == payment, phrase
        assert parsed["account_id"] == 41, phrase
        assert parsed["ready"] is True, phrase


def test_financial_language_dictionary_loads_curated_ptbr_taxonomy():
    from app.assistant import LANGUAGE_DICTIONARY, CATEGORY_RULES, CATEGORY_KEYWORDS

    assert LANGUAGE_DICTIONARY["locale"] == "pt-BR"
    assert len(CATEGORY_RULES) >= 25
    assert len(CATEGORY_KEYWORDS) == len(CATEGORY_RULES)
    assert {"debit", "credit", "pix", "cash", "boleto", "transfer"}.issubset(
        LANGUAGE_DICTIONARY["payment_methods"]
    )
    assert len(LANGUAGE_DICTIONARY["references"]) >= 3


def test_expanded_dictionary_covers_brazilian_finance_categories_and_plural_forms():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    cases = [
        ("Paguei R$ 85 de supermercado pela Nubank", "Mercado"),
        ("Paguei R$ 45 de Uber pela Nubank", "Transporte"),
        ("Paguei R$ 180 de gasolina no posto pela Nubank", "Veículo"),
        ("Paguei R$ 99 de mensalidade da academia pela Nubank", "Esportes"),
        ("Paguei R$ 120 de curso de inglês pela Nubank", "Educação"),
        ("Recebi R$ 3.200 do meu salário pela Nubank", "Salário"),
        ("Recebi R$ 150 de dividendos do CDB pela Nubank", "Rendimentos"),
        ("Paguei R$ 210 da conta de luz pela Nubank", "Moradia"),
        ("Comprei um notebook por R$ 3.500 pela Nubank", "Compras"),
        ("Paguei R$ 80 de consulta médica pelo Pix na Nubank", "Saúde"),
        ("Paguei R$ 140 de banho e tosa do cachorro pela Nubank", "Pets"),
        ("Gastei R$ 65 em ingresso de cinema pela Nubank", "Lazer"),
        ("Paguei R$ 45 de assinatura da Netflix pela Nubank", "Assinaturas"),
        ("Comprei 2 camisetas por R$ 120 na Nubank", "Compras"),
        ("Paguei R$ 80 para jogar tênis na Nubank", "Esportes"),
        ("Comprei um tênis de R$ 350 na Nubank", "Compras"),
        ("Paguei uma tarifa bancária de R$ 12 na Nubank", "Tarifas e encargos"),
        ("Paguei parcela do empréstimo de R$ 200 na Nubank", "Dívidas e financiamentos"),
        ("Paguei seguro de vida de R$ 70 na Nubank", "Seguros"),
        ("Recebi reembolso de R$ 30 na Nubank", "Reembolsos"),
        ("Recebi vale-refeição de R$ 500 na Nubank", "Benefícios"),
        ("Comprei uma bolsa de couro por R$ 200 na Nubank", "Compras"),
    ]
    for phrase, expected_category in cases:
        parsed = heuristic_parse(phrase, accounts, 1)
        assert parsed["category"] == expected_category, (phrase, parsed)
        assert parsed["amount"] is not None, (phrase, parsed)


def test_dictionary_payment_synonyms_are_normalized_without_generic_card_guess():
    from app.assistant import _detect_payment

    assert _detect_payment("Paguei no cartão de crédito") == "credit"
    assert _detect_payment("Paguei pela função débito") == "debit"
    assert _detect_payment("Paguei com Pix copia e cola") == "pix"
    assert _detect_payment("Paguei a conta em espécie") == "cash"
    assert _detect_payment("Paguei pelo boleto bancário") == "boleto"
    assert _detect_payment("Paguei no cartão") is None


def test_ambiguous_numeric_and_account_terms_do_not_create_false_categories():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Inter", "account_type": "checking"}]
    ride_number = heuristic_parse("Paguei R$ 99 na internet pela Inter", accounts, 1)
    assert ride_number["category"] == "Moradia"
    assert ride_number["account_name"] == "Inter"
    assert ride_number["description"] == "internet"

    bare_ninety_nine = heuristic_parse("Gastei R$ 99", accounts, 1)
    assert bare_ninety_nine["category"] == "Outros"


def test_voucher_is_benefit_when_received_and_category_expense_when_used():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    received = heuristic_parse("Recebi vale-refeição de R$ 500 na Nubank", accounts, 1)
    used = heuristic_parse("Paguei R$ 35 do almoço usando vale-refeição na Nubank", accounts, 1)
    assert received["kind"] == "income"
    assert received["category"] == "Benefícios"
    assert used["kind"] == "expense"
    assert used["category"] == "Alimentação"


def test_every_dictionary_category_is_seeded_for_existing_profiles():
    from app.assistant import CATEGORY_RULES
    from app.database import DEFAULT_CATEGORIES

    seeded = set(DEFAULT_CATEGORIES)
    assert {rule["name"] for rule in CATEGORY_RULES}.issubset(seeded)


def test_audio_transcription_rejects_pyav_19_with_actionable_message(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    import app.assistant as assistant

    audio_file = tmp_path / "voice.oga"
    audio_file.write_bytes(b"x" * 256)
    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(__version__="19.0.1"))
    monkeypatch.setattr(
        assistant,
        "_decode_audio_to_wav",
        lambda path: (_ for _ in ()).throw(AssertionError("decode should not start with incompatible PyAV")),
    )

    try:
        assistant.transcribe_audio(str(audio_file))
        assert False, "Expected AudioTranscriptionError"
    except assistant.AudioTranscriptionError as exc:
        assert "PyAV 19.0.1" in str(exc)
        assert "metadata_errors" in str(exc)
        assert "instalar_audio.bat" in str(exc)


def test_audio_installer_uses_shared_automatic_audio_setup():
    from pathlib import Path

    project_root = Path(__file__).parents[1]
    installer = (project_root / "instalar_audio.bat").read_text(encoding="utf-8")
    requirements = (project_root / "requirements-audio.txt").read_text(encoding="utf-8")
    assert "-m app.audio_setup --strict" in installer
    assert "av>=11,<19" in requirements


def test_recurring_rule_can_be_edited_without_creating_a_duplicate(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank_id = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()['id']
        methods = client.get('/payment-methods').json()
        pix_id = next(item['id'] for item in methods if item['code'] == 'pix')
        debit_id = next(item['id'] for item in methods if item['code'] == 'debit')

        created = client.post('/recurring', json={
            'account_id': bank_id,
            'kind': 'expense',
            'amount': '39.90',
            'description': 'Internet antiga',
            'category': 'Moradia',
            'payment_method_id': debit_id,
            'frequency': 'monthly',
            'next_due_date': '2026-11-20',
        })
        assert created.status_code == 201
        rule_id = created.json()['id']

        updated = client.patch(f'/recurring/{rule_id}', json={
            'amount': '49.90',
            'description': 'Internet residencial',
            'category': 'Serviços',
            'payment_method_id': pix_id,
            'frequency': 'yearly',
            'next_due_date': '2027-01-05',
        })
        assert updated.status_code == 200
        assert updated.json()['message'] == 'Recorrência atualizada.'

        rows = client.get('/recurring').json()
        assert len(rows) == 1
        rule = rows[0]
        assert rule['id'] == rule_id
        assert rule['amount'] == '49.90'
        assert rule['description'] == 'Internet residencial'
        assert rule['category'] == 'Serviços'
        assert rule['payment_method_id'] == pix_id
        assert rule['payment_method'] == 'pix'
        assert rule['frequency'] == 'yearly'
        assert rule['next_due_date'] == '2027-01-05'

        missing = client.patch('/recurring/99999', json={'description': 'Não existe'})
        assert missing.status_code == 404
        empty = client.patch(f'/recurring/{rule_id}', json={})
        assert empty.status_code == 422


def test_recurring_edit_validates_credit_card_payment_method(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank_id = client.post('/accounts', json={'name': 'Conta', 'account_type': 'checking'}).json()['id']
        card_id = client.post('/accounts', json={'name': 'Cartão', 'account_type': 'credit_card'}).json()['id']
        methods = client.get('/payment-methods').json()
        debit_id = next(item['id'] for item in methods if item['code'] == 'debit')

        created = client.post('/recurring', json={
            'account_id': bank_id,
            'kind': 'expense',
            'amount': '100',
            'description': 'Compra mensal',
            'category': 'Compras',
            'payment_method_id': debit_id,
            'frequency': 'monthly',
            'next_due_date': '2026-12-01',
        })
        assert created.status_code == 201
        invalid = client.patch(f"/recurring/{created.json()['id']}", json={'account_id': card_id})
        assert invalid.status_code == 422
        still_valid = client.get('/recurring').json()[0]
        assert still_valid['account_id'] == bank_id


def test_recurring_edit_rejects_null_for_required_fields(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank_id = client.post('/accounts', json={'name': 'Banco', 'account_type': 'checking'}).json()['id']
        created = client.post('/recurring', json={
            'account_id': bank_id, 'kind': 'expense', 'amount': '25',
            'description': 'Assinatura', 'category': 'Assinaturas',
            'frequency': 'monthly', 'next_due_date': '2026-12-01',
        })
        assert created.status_code == 201
        response = client.patch(f"/recurring/{created.json()['id']}", json={'amount': None})
        assert response.status_code == 422



def test_future_dated_salary_expenses_transfers_and_credit_do_not_change_current_balances(tmp_path, monkeypatch, freeze_today):
    # "today + 4 days" must stay in the same month for the monthly totals below; a
    # mid-month day keeps the test from failing during the last days of each month.
    freeze_today("2026-11-19")
    today = date.today()
    future = today + timedelta(days=4)
    today_iso = today.isoformat()
    future_iso = future.isoformat()
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking","initial_balance":"1000"}).json()["id"]
        savings = client.post("/accounts", json={"name":"Reserva","account_type":"savings"}).json()["id"]

        # Realized activity today.
        assert client.post("/transactions", json={"account_id":bank,"kind":"income","amount":"1000","description":"Salário recebido","category":"Salário","payment_method":"pix","occurred_at":today_iso}).status_code == 201
        assert client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"100","description":"Almoço","category":"Alimentação","payment_method":"pix","occurred_at":today_iso}).status_code == 201
        assert client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"300","description":"Compra crédito já realizada","category":"Compras","payment_method":"credit","occurred_at":today_iso}).status_code == 201

        # A parcelled purchase is a committed credit liability immediately;
        # later due dates are still separated into the future bucket.
        past_group = client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"600","description":"Notebook parcelado","category":"Compras","payment_method":"credit","installments_total":3,"occurred_at":today_iso})
        assert past_group.status_code == 201

        # Future activity must not affect today's cash, credit debt or monthly result.
        assert client.post("/transactions", json={"account_id":bank,"kind":"income","amount":"5000","description":"Salário do dia futuro","category":"Salário","payment_method":"pix","occurred_at":future_iso}).status_code == 201
        assert client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"250","description":"Conta futura","category":"Moradia","payment_method":"pix","occurred_at":future_iso}).status_code == 201
        assert client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"400","description":"Compra futura no crédito","category":"Compras","payment_method":"credit","occurred_at":future_iso}).status_code == 201
        future_group = client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"900","description":"Compra parcelada futura","category":"Compras","payment_method":"credit","installments_total":3,"occurred_at":future_iso})
        assert future_group.status_code == 201
        transfer = client.post("/transfers", json={"from_account_id":bank,"to_account_id":savings,"amount":"50","occurred_at":future_iso})
        assert transfer.status_code == 201
        scheduled_payment = client.post("/credit-payments", json={"credit_account_id":bank,"from_account_id":bank,"amount":"100","occurred_at":future.isoformat()})
        assert scheduled_payment.status_code == 201

        summary = client.get("/summary").json()
        by_name = {account["name"]:account for account in summary["accounts"]}
        assert by_name["Nubank"]["balance"] == "1900.00"  # 1000 + 1000 - 100
        assert by_name["Reserva"]["balance"] == "0.00"  # future transfer is not effective yet
        assert summary["assets_total"] == "1900.00"
        assert summary["credit_card_debt_total"] == "4800.00"  # 300 + (600 x 3) + (900 x 3 future commitment)
        assert summary["net_worth"] == "-2900.00"
        assert summary["month_income"] == "1000.00"
        assert summary["month_expenses"] == "1000.00"  # 100 Pix + 300 credit + first R$ 600 installment
        assert summary["month_result"] == "0.00"

        dashboard_report = client.get(f"/reports/monthly?year={today.year}&month={today.month}&realized_until={today_iso}").json()
        assert dashboard_report["income_total"] == "1000.00"
        assert dashboard_report["expense_total"] == "1000.00"
        assert dashboard_report["monthly_result"] == "0.00"

        # The full month report remains available for planning when no cutoff is supplied.
        full_month = client.get(f"/reports/monthly?year={today.year}&month={today.month}").json()
        assert Decimal(full_month["income_total"]) >= Decimal("6000.00")


def test_future_friend_settlement_does_not_reduce_amount_owed_before_settlement_date(tmp_path, monkeypatch):
    today = date.today()
    future = today + timedelta(days=4)
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name":"Conta futura","account_type":"checking","initial_balance":"500"}).json()
        entry = client.post("/friends/entries", json={
            "person_name":"Rafael", "direction":"receivable", "description":"Acerto futuro", "amount":"200"
        }).json()
        settlement = client.post(f"/friends/entries/{entry['id']}/settlements", json={
            "amount":"75", "settled_at":future.isoformat(), "description":"Pagamento agendado"
        })
        assert settlement.status_code == 201
        assert settlement.json()["settled_amount"] == "0.00"
        assert settlement.json()["remaining_amount"] == "200.00"
        assert settlement.json()["created_transaction"]["settled_at"] == future.isoformat()
        assert client.get("/accounts").json()[0]["balance"] == "500.00"
        assert len(client.get("/transactions").json()) == 1
        overcommit = client.post(f"/friends/entries/{entry['id']}/settlements", json={
            "amount":"150", "settled_at":today.isoformat(), "description":"Tentativa acima do saldo"
        })
        assert overcommit.status_code == 422
        overview = client.get("/friends/overview?include_settled=false").json()
        assert overview["receivable_total"] == "200.00"



def test_future_expenses_are_not_counted_in_category_chat_answers(tmp_path, monkeypatch):
    today = date.today()
    future = today + timedelta(days=4)
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Banco","account_type":"checking"}).json()["id"]
        client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"20","description":"Almoço hoje","category":"Alimentação","payment_method":"pix","occurred_at":today.isoformat()})
        client.post("/transactions", json={"account_id":bank,"kind":"expense","amount":"90","description":"Almoço futuro","category":"Alimentação","payment_method":"pix","occurred_at":future.isoformat()})
        response = client.post("/assistant/chat", json={"message":"Quanto gastei com Alimentação neste mês?"})
        assert response.status_code == 200
        assert "20,00" in response.json()["reply"]


def test_account_with_future_movements_cannot_be_archived(tmp_path, monkeypatch):
    today = date.today()
    future = today + timedelta(days=4)
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name":"Conta futura","account_type":"checking"}).json()["id"]
        client.post("/transactions", json={"account_id":account,"kind":"income","amount":"1000","description":"Salário agendado","category":"Salário","payment_method":"pix","occurred_at":future.isoformat()})
        archived = client.delete(f"/accounts/{account}")
        assert archived.status_code == 409
        assert "movimentações ou recorrências futuras" in archived.json()["detail"]


def test_spoken_amount_with_numeric_centavos_comma_and_conjunction():
    from app.assistant import _extract_amount

    assert _extract_amount("40 reais, 25 centavos, ingresso tecno no PIX") == (
        Decimal("40.25"), "40 reais, 25 centavos"
    )
    assert _extract_amount("40 reais e 25 centavos, ingresso tecno no PIX") == (
        Decimal("40.25"), "40 reais e 25 centavos"
    )


def test_spoken_amount_with_centavos_written_out():
    from app.assistant import _extract_amount

    assert _extract_amount("quarenta reais, vinte e cinco centavos, ingresso") == (
        Decimal("40.25"), "quarenta reais, vinte e cinco centavos"
    )
    assert _extract_amount("quarenta reais e vinte e cinco centavos, ingresso") == (
        Decimal("40.25"), "quarenta reais e vinte e cinco centavos"
    )


def test_spoken_centavos_are_removed_from_transaction_description():
    from app.assistant import heuristic_parse

    accounts = [{"id": 1, "name": "Nubank", "account_type": "checking"}]
    parsed = heuristic_parse(
        "Gastei 40 reais, 25 centavos no ingresso tecno no PIX",
        accounts,
        1,
    )
    assert parsed["amount"] == "40.25"
    assert "25 centavos" not in parsed["description"].lower()


def test_installment_amount_is_monthly_and_future_group_is_visible_in_credit_summary(tmp_path, monkeypatch):
    from app.finance import month_add

    today = date.today()
    # Use a later day in this month where possible, otherwise the first day next month.
    first_due = today.replace(day=28) if today.day < 28 else month_add(today.replace(day=1), 1).replace(day=15)
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking', 'initial_balance': '1000'}).json()['id']
        created = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '124.16',
            'description': 'Sócio Furacão', 'category': 'Lazer',
            'payment_method': 'credit', 'installments_total': 12, 'installment_amount_mode': 'per_installment',
            'occurred_at': first_due.isoformat(),
        })
        assert created.status_code == 201
        payload = created.json()
        assert payload['count'] == 12
        assert payload['installment_amount'] == '124.16'
        assert payload['total_amount'] == '1489.92'
        assert [row['amount'] for row in payload['items']] == ['124.16'] * 12
        assert payload['items'][0]['description'] == 'Sócio Furacão (1/12)'
        assert payload['items'][1]['description'] == 'Sócio Furacão (2/12)'

        summary = client.get('/summary').json()
        if first_due.strftime('%Y-%m') == today.strftime('%Y-%m'):
            assert summary['credit_due_this_month'] == '124.16'
            assert summary['credit_future_installments'] == '1365.76'
            assert summary['credit_future_installments_count'] == 11
        else:
            assert summary['credit_due_this_month'] == '0.00'
            assert summary['credit_future_installments'] == '1489.92'
            assert summary['credit_future_installments_count'] == 12
        assert summary['credit_card_debt_total'] == '1489.92'
        assert summary['accounts'][0]['balance'] == '1000.00'  # scheduled credit does not reduce cash


def test_editing_installment_group_updates_every_monthly_amount_and_date(tmp_path, monkeypatch):
    from app.finance import month_add

    today = date.today()
    first_due = today.replace(day=28) if today.day < 28 else month_add(today.replace(day=1), 1).replace(day=15)
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()['id']
        old = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '10.35',
            'description': 'Sócio Furacão', 'category': 'Assinaturas',
            'payment_method': 'credit', 'installments_total': 12, 'installment_amount_mode': 'per_installment',
            'occurred_at': first_due.isoformat(),
        }).json()
        selected = old['items'][1]
        edited = client.patch(f"/transactions/{selected['id']}", json={
            'apply_to_installment_group': True,
            'amount': '124.16',
            'description': 'Sócio Furacão',
            'category': 'Esportes',
            'installments_total': 12,
            'occurred_at': first_due.isoformat(),
        })
        assert edited.status_code == 200, edited.text
        assert edited.json()['updated_installments'] == 12
        assert edited.json()['installment_amount'] == '124.16'
        rows = client.get('/transactions?limit=1000').json()
        group = [row for row in rows if row['installment_group_id'] == selected['installment_group_id']]
        group.sort(key=lambda row: row['installment_number'])
        assert len(group) == 12
        assert [row['amount'] for row in group] == ['124.16'] * 12
        assert [row['installment_number'] for row in group] == list(range(1, 13))
        assert group[0]['description'] == 'Sócio Furacão (1/12)'
        assert group[-1]['description'] == 'Sócio Furacão (12/12)'
        assert group[1]['occurred_at'].startswith(month_add(first_due, 1).isoformat())
        assert all(row['category'] == 'Esportes' for row in group)
        assert edited.json()['message'].startswith('Compra atualizada: 12x de R$ 124,16')


def test_credit_summary_separates_previous_current_and_future_installments_fifo(tmp_path, monkeypatch):
    today = date.today()
    previous_month = (today.replace(day=1) - timedelta(days=1)).replace(day=5)
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()['id']
        payment_bank = client.post('/accounts', json={'name': 'Caixa', 'account_type': 'checking', 'initial_balance': '1000'}).json()['id']

        assert client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '100',
            'description': 'Compra antiga no crédito', 'category': 'Compras',
            'payment_method': 'credit', 'occurred_at': previous_month.isoformat(),
        }).status_code == 201
        parcelled = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '300',
            'description': 'Compra em três vezes', 'category': 'Compras',
            'payment_method': 'credit', 'installments_total': 3, 'installment_amount_mode': 'per_installment',
            'occurred_at': today.isoformat(),
        })
        assert parcelled.status_code == 201

        summary = client.get('/summary').json()
        assert summary['credit_previous_open'] == '100.00'
        assert summary['credit_due_this_month'] == '300.00'
        assert summary['credit_future_installments'] == '600.00'
        assert summary['credit_future_installments_count'] == 2
        assert summary['credit_current_installments_count'] == 1
        assert summary['credit_card_debt_total'] == '1000.00'

        payment = client.post('/credit-payments', json={
            'credit_account_id': bank, 'from_account_id': payment_bank,
            'amount': '150', 'occurred_at': today.isoformat(),
            'description': 'Pagamento parcial da fatura',
        })
        assert payment.status_code == 201
        summary = client.get('/summary').json()
        # Payments are allocated oldest first: R$ 100 clear the older debt,
        # and the remaining R$ 50 reduce this month's per-installment amount.
        assert summary['credit_previous_open'] == '0.00'
        assert summary['credit_due_this_month'] == '250.00'
        assert summary['credit_future_installments'] == '600.00'
        assert summary['credit_future_installments_count'] == 2
        assert summary['credit_card_debt_total'] == '850.00'
        assert sum(Decimal(summary[key]) for key in (
            'credit_previous_open', 'credit_due_this_month', 'credit_future_installments'
        )) == Decimal(summary['credit_card_debt_total'])


def test_legacy_credit_card_debt_is_included_in_monthly_breakdown(tmp_path, monkeypatch):
    today = date.today()
    previous_month = (today.replace(day=1) - timedelta(days=1)).replace(day=5)
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Banco', 'account_type': 'checking', 'initial_balance': '1000'}).json()['id']
        card = client.post('/accounts', json={
            'name': 'Cartão antigo', 'account_type': 'credit_card',
            'initial_balance': '80', 'credit_limit': '2000',
        }).json()['id']
        assert client.post('/transactions', json={
            'account_id': card, 'kind': 'expense', 'amount': '120',
            'description': 'Compra no cartão', 'category': 'Compras',
            'payment_method': 'credit', 'occurred_at': today.isoformat(),
        }).status_code == 201
        assert client.post('/transactions', json={
            'account_id': card, 'kind': 'expense', 'amount': '300',
            'description': 'Compra parcelada', 'category': 'Compras',
            'payment_method': 'credit', 'installments_total': 3, 'installment_amount_mode': 'per_installment',
            'occurred_at': today.isoformat(),
        }).status_code == 201
        assert client.post('/transfers', json={
            'from_account_id': bank, 'to_account_id': card, 'amount': '150',
            'occurred_at': today.isoformat(),
        }).status_code == 201

        summary = client.get('/summary').json()
        assert summary['credit_previous_open'] == '0.00'
        assert summary['credit_due_this_month'] == '350.00'
        assert summary['credit_future_installments'] == '600.00'
        assert summary['credit_card_debt_total'] == '950.00'
        card_balance = next(a['balance'] for a in summary['accounts'] if a['id'] == card)
        assert card_balance == summary['credit_card_debt_total']


def test_new_installment_schedule_always_creates_complete_sequence_from_one(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()['id']
        obsolete_payload = {
            'account_id': bank, 'kind': 'expense', 'amount': '104.97',
            'description': 'Monitor 300hz', 'category': 'Compras', 'payment_method': 'credit',
            'installments_total': 12, 'installment_amount_mode': 'per_installment',
            'installments_remaining': 8, 'installment_start_number': 5,
            'occurred_at': '2026-12-17T12:00:00',
        }
        rejected = client.post('/transactions', json=obsolete_payload)
        assert rejected.status_code == 422
        assert 'installments_remaining' in rejected.text or 'installment_start_number' in rejected.text
        obsolete_payload.pop('installments_remaining')
        obsolete_payload.pop('installment_start_number')
        created = client.post('/transactions', json=obsolete_payload)
        assert created.status_code == 201, created.text
        payload = created.json()
        assert payload['count'] == 12
        assert payload['total_amount'] == '1259.64'
        assert payload['items'][0]['description'] == 'Monitor 300hz (1/12)'
        assert payload['items'][-1]['description'] == 'Monitor 300hz (12/12)'
        assert [item['installment_number'] for item in payload['items']] == list(range(1, 13))
        assert all(item['installments_total'] == 12 for item in payload['items'])
        assert payload['items'][1]['occurred_at'].startswith('2027-01-17')


def test_simple_installment_purchase_total_is_divided_by_selected_quantity(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()['id']
        created = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '1200.00',
            'description': 'Compra parcelada', 'category': 'Compras', 'payment_method': 'credit',
            'installments_total': 12, 'installment_amount_mode': 'purchase_total',
            'occurred_at': '2026-12-17T12:00:00',
        })
        assert created.status_code == 201, created.text
        payload = created.json()
        assert payload['count'] == 12
        assert payload['installment_amount'] == '100.00'
        assert payload['total_amount'] == '1200.00'
        assert payload['items'][0]['description'] == 'Compra parcelada (1/12)'
        assert payload['items'][-1]['description'] == 'Compra parcelada (12/12)'


def test_existing_legacy_partial_group_keeps_its_original_numbers_when_edited(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        card = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'credit_card'}).json()['id']
        created = client.post('/transactions', json={
            'account_id': card, 'kind': 'expense', 'amount': '90.00',
            'description': 'Compra antiga', 'category': 'Compras', 'payment_method': 'credit',
            'installments_total': 3, 'installment_amount_mode': 'per_installment',
            'occurred_at': '2026-11-03T12:00:00',
        })
        assert created.status_code == 201
        all_items = created.json()['items']
        # Simulate an existing database where the first paid installment was already removed.
        assert client.delete(f"/transactions/{all_items[0]['id']}").status_code == 200
        selected = all_items[1]
        detail = client.get(f"/transactions/{selected['id']}")
        group = client.get(f"/transactions/{selected['id']}/installments")
        assert detail.status_code == 200
        assert detail.json()['installment_number'] == 2
        assert [item['installment_number'] for item in group.json()] == [2, 3]

        edited = client.patch(f"/transactions/{selected['id']}", json={
            'apply_to_installment_group': True,
            'amount': '100.00',
            'description': 'Compra antiga ajustada',
            'category': 'Compras',
            'installments_total': 3,
            'occurred_at': '2026-12-03T12:00:00',
        })
        assert edited.status_code == 200, edited.text
        rows = client.get('/transactions?limit=1000').json()
        group = sorted([row for row in rows if row['installment_group_id'] == selected['installment_group_id']],
                       key=lambda row: row['installment_number'])
        assert [row['installment_number'] for row in group] == [2, 3]
        assert [row['description'] for row in group] == ['Compra antiga ajustada (2/3)', 'Compra antiga ajustada (3/3)']
        assert [row['amount'] for row in group] == ['100.00', '100.00']


def test_opening_credit_bill_is_liability_not_category_expense(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Nubank', 'account_type': 'checking'}).json()['id']
        opening = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '3410.52',
            'description': 'Fatura atual', 'category': 'Dívidas e financiamentos',
            'payment_method': 'credit', 'is_opening_balance': True,
            'occurred_at': '2026-11-04T12:00:00',
        })
        assert opening.status_code == 201, opening.text
        assert opening.json()['items'][0]['is_opening_balance'] is True
        summary = client.get('/summary').json()
        assert summary['credit_card_debt_total'] == '3410.52'
        assert summary['credit_previous_open'] == '3410.52'
        report = client.get('/reports/monthly?year=2026&month=11').json()
        assert report['expense_total'] == '0.00'
        assert report['monthly_result'] == '0.00'


def test_linked_bank_account_can_have_credit_card_cycle_and_statement(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={
            'name': 'Nubank', 'account_type': 'checking', 'closing_day': 17, 'due_day': 24,
        })
        assert bank.status_code == 201, bank.text
        bank_id = bank.json()['id']
        listed = client.get('/cards').json()
        assert len(listed) == 1
        assert listed[0]['closing_day'] == 17
        assert listed[0]['due_day'] == 24
        client.post('/transactions', json={
            'account_id': bank_id, 'kind': 'expense', 'amount': '50', 'description': 'Luz',
            'category': 'Moradia', 'payment_method': 'credit', 'occurred_at': '2026-11-07T12:00:00',
        })
        client.post('/transactions', json={
            'account_id': bank_id, 'kind': 'expense', 'amount': '25', 'description': 'Água Pix',
            'category': 'Moradia', 'payment_method': 'pix', 'occurred_at': '2026-11-07T12:00:00',
        })
        statement = client.get(f'/cards/{bank_id}/statement?year=2026&month=11')
        assert statement.status_code == 200, statement.text
        assert statement.json()['period_start'] == '2026-10-17'
        assert statement.json()['period_end'] == '2026-11-16'  # closing day 17 starts the next statement
        assert statement.json()['due_date'] == '2026-11-24'
        assert statement.json()['total'] == '50.00'
        assert len(statement.json()['items']) == 1


def test_recurring_generation_is_idempotent_when_manual_retry_repeats(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={'name': 'Caixa', 'account_type': 'checking'}).json()['id']
        rule = client.post('/recurring', json={
            'account_id': bank, 'kind': 'expense', 'amount': '89.90',
            'description': 'Internet', 'category': 'Moradia', 'payment_method': 'pix',
            'frequency': 'monthly', 'next_due_date': '2026-11-01',
        })
        assert rule.status_code == 201
        first = client.post('/recurring/generate?through=2026-11-09').json()
        second = client.post('/recurring/generate?through=2026-11-09').json()
        assert first['generated'] == 1
        assert second['generated'] == 0
        rows = client.get('/transactions?limit=1000').json()
        assert len([row for row in rows if row['description'] == 'Internet']) == 1


def test_nubank_csv_reconciliation_preview_is_read_only_and_flags_differences(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Nubank","account_type":"checking","closing_day":17,"due_day":24}).json()
        bank_id = bank["id"]
        matched = client.post("/transactions", json={
            "account_id": bank_id, "kind": "expense", "amount": "10.71", "description": "Asaas Kotas",
            "category": "Outros", "payment_method": "credit", "occurred_at": "2026-11-06T12:00:00",
        })
        only_luca = client.post("/transactions", json={
            "account_id": bank_id, "kind": "expense", "amount": "5.00", "description": "Compra cadastrada só no Luca",
            "category": "Outros", "payment_method": "credit", "occurred_at": "2026-11-08T12:00:00",
        })
        boundary_match = client.post("/transactions", json={
            "account_id": bank_id, "kind": "expense", "amount": "33.00", "description": "Compra no dia do fechamento",
            "category": "Outros", "payment_method": "credit", "occurred_at": "2026-10-17T12:00:00",
        })
        assert matched.status_code == only_luca.status_code == boundary_match.status_code == 201
        csv_data = (
            "date,title,amount\n"
            '2026-11-06,Asaas *Kotas,"10,71"\n'
            '2026-11-07,Estorno de compra,"- 21,99"\n'
            '2026-10-17,Compra no dia do fechamento,"33,00"\n'
            '2026-10-23,Pagamento recebido,"- 4.520,74"\n'
        )
        response = client.post(
            f"/cards/{bank_id}/reconciliation/preview?year=2026&month=11",
            files={"file": ("nubank.csv", csv_data.encode("utf-8"), "text/csv")},
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["period_start"] == "2026-10-17"
        assert result["period_end"] == "2026-11-16"  # closing day 17 starts the next statement
        assert result["read_only"] is True
        assert result["counts"]["matched"] == 2
        assert result["counts"]["only_nubank"] == 1
        assert result["counts"]["only_luca"] == 1
        assert result["counts"]["ignored_rows"] == 1
        # Preview must not create, edit, or delete any financial record.
        transactions = client.get("/transactions?limit=1000").json()
        assert len(transactions) == 3
        assert {item["description"] for item in transactions} == {"Asaas Kotas", "Compra cadastrada só no Luca", "Compra no dia do fechamento"}


def test_monthly_recurrence_keeps_original_day_after_short_months(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name":"Conta","account_type":"checking"}).json()["id"]
        created = client.post("/recurring", json={
            "account_id": bank, "kind": "expense", "amount": "80.00", "description": "Aluguel",
            "category": "Moradia", "payment_method": "pix", "frequency": "monthly", "next_due_date": "2027-01-31",
        })
        assert created.status_code == 201
        generated = client.post("/recurring/generate?through=2027-04-30")
        assert generated.status_code == 200
        assert generated.json()["generated"] == 4
        rows = client.get("/transactions?limit=1000").json()
        dates = sorted(item["occurred_at"][:10] for item in rows)
        assert dates == ["2027-01-31", "2027-02-28", "2027-03-31", "2027-04-30"]
        recurrence = client.get("/recurring").json()[0]
        assert recurrence["next_due_date"] == "2027-05-31"


def test_credit_statement_overview_groups_by_closing_and_due_cycle(tmp_path, monkeypatch, freeze_today):
    freeze_today("2026-11-19")   # fixed dates in this test assume this calendar day
    from app.database import get_connection
    from app.finance import credit_statement_overview

    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={
            'name': 'Nubank', 'account_type': 'checking', 'closing_day': 17, 'due_day': 24,
        }).json()['id']
        opening = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '3410.52',
            'description': 'Saldo inicial da fatura', 'category': 'Dívidas e financiamentos',
            'payment_method': 'credit', 'is_opening_balance': True,
            'occurred_at': '2026-11-04T12:00:00',
        })
        assert opening.status_code == 201, opening.text
        purchase = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '633.14',
            'description': 'Compras consolidadas do período', 'category': 'Compras',
            'payment_method': 'credit', 'occurred_at': '2026-11-08T12:00:00',
        })
        assert purchase.status_code == 201, purchase.text
        future_oneoff = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '32.47',
            'description': 'MercadoLivre', 'category': 'Outros',
            'payment_method': 'credit', 'occurred_at': '2026-11-28T12:00:00',
        })
        assert future_oneoff.status_code == 201, future_oneoff.text
        future_installments = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '104.97',
            'description': 'Monitor', 'category': 'Compras', 'payment_method': 'credit',
            'installments_total': 2, 'occurred_at': '2026-11-25T12:00:00',
        })
        assert future_installments.status_code == 201, future_installments.text

        with get_connection() as conn:
            overview = credit_statement_overview(conn, as_of=date(2026, 11, 9))
        assert overview['current_total'] == '4043.66'
        assert overview['current_closing_date'] == '2026-11-17'
        assert overview['current_due_date'] == '2026-11-24'
        assert overview['future_total'] == '242.41'
        assert overview['total_committed'] == '4286.07'
        assert overview['future_periods'][0]['closing_date'] == '2026-12-17'
        assert overview['future_periods'][0]['due_date'] == '2026-12-24'
        assert overview['future_periods'][0]['total'] == '137.44'
        api_summary = client.get('/summary').json()
        assert api_summary['credit_statement_overview']['current_total'] == '4043.66'
        assert api_summary['credit_statement_overview']['total_committed'] == '4286.07'

        # After the November due date, an unpaid November statement stays in
        # previous_open; opening balances must not silently move to December.
        with get_connection() as conn:
            later = credit_statement_overview(conn, as_of=date(2026, 11, 25))
        assert later['current_closing_date'] == '2026-12-17'
        assert later['current_due_date'] == '2026-12-24'
        assert later['previous_open'] == '4043.66'
        assert later['current_total'] == '137.44'
        assert later['future_total'] == '104.97'
        assert later['total_committed'] == '4286.07'

        cash = client.post('/accounts', json={
            'name': 'Caixa para pagamento', 'account_type': 'checking', 'initial_balance': '5000.00',
        }).json()['id']
        payment = client.post('/credit-payments', json={
            'credit_account_id': bank, 'from_account_id': cash, 'amount': '4043.66',
            'occurred_at': '2026-11-23', 'description': 'Pagamento fatura de novembro',
        })
        assert payment.status_code == 201, payment.text
        with get_connection() as conn:
            paid = credit_statement_overview(conn, as_of=date(2026, 11, 25))
        assert paid['previous_open'] == '0.00'
        assert paid['current_total'] == '137.44'
        assert paid['future_total'] == '104.97'
        assert paid['total_committed'] == '242.41'


def test_statement_detail_and_csv_reconciliation_include_opening_balance_as_total_adjustment(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={
            'name': 'Nubank', 'account_type': 'checking', 'closing_day': 17, 'due_day': 24,
        }).json()['id']
        client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '3410.52',
            'description': 'Fatura atual', 'category': 'Dívidas e financiamentos',
            'payment_method': 'credit', 'is_opening_balance': True,
            'occurred_at': '2026-11-04T12:00:00',
        })
        client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '50.00',
            'description': 'Compra teste', 'category': 'Compras',
            'payment_method': 'credit', 'occurred_at': '2026-11-07T12:00:00',
        })
        statement = client.get(f'/cards/{bank}/statement?year=2026&month=11')
        assert statement.status_code == 200, statement.text
        assert statement.json()['total'] == '3460.52'
        assert statement.json()['opening_balance_total'] == '3410.52'
        assert len([item for item in statement.json()['items'] if item['is_opening_balance']]) == 1

        csv_content = ('date,title,amount\n'
                       '2026-11-04,Compras anteriores consolidadas,3410.52\n'
                       '2026-11-07,Compra teste,50.00\n')
        reconciliation = client.post(
            f'/cards/{bank}/reconciliation/preview?year=2026&month=11',
            files={'file': ('nubank.csv', csv_content, 'text/csv')},
        )
        assert reconciliation.status_code == 200, reconciliation.text
        result = reconciliation.json()
        assert result['bank_total'] == '3460.52'
        assert result['luca_total'] == '3460.52'
        assert result['opening_balance_adjustment'] == '3410.52'
        assert result['difference'] == '0.00'


def test_upcoming_credit_recurrences_are_forecast_without_duplicate_transactions(tmp_path, monkeypatch):
    from app.database import get_connection
    from app.finance import credit_statement_overview

    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={
            'name': 'Nubank', 'account_type': 'checking', 'closing_day': 17, 'due_day': 24,
        }).json()['id']
        # A future recurring charge that has not yet been generated is forecast.
        rule = client.post('/recurring', json={
            'account_id': bank, 'kind': 'expense', 'amount': '25.00',
            'description': 'Internet', 'category': 'Assinaturas',
            'payment_method': 'credit', 'frequency': 'monthly',
            'next_due_date': '2026-11-25',
        })
        assert rule.status_code == 201, rule.text
        # If the same occurrence already exists as a transaction, the rule is
        # not forecast a second time.
        duplicate = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '19.90',
            'description': 'iCloud (lançado manualmente)', 'category': 'Assinaturas',
            'payment_method': 'credit', 'occurred_at': '2026-11-19T12:00:00',
        })
        assert duplicate.status_code == 201, duplicate.text
        client.post('/recurring', json={
            'account_id': bank, 'kind': 'expense', 'amount': '19.90',
            'description': 'iCloud', 'category': 'Assinaturas',
            'payment_method': 'credit', 'frequency': 'monthly',
            'next_due_date': '2026-11-19',
        })
        with get_connection() as conn:
            overview = credit_statement_overview(conn, as_of=date(2026, 11, 9))
        assert overview['current_total'] == '0.00'
        # The overview projects each active rule through the next 12 card cycles.
        # The manually entered iCloud occurrence replaces its first forecast.
        assert overview['future_total'] == '538.80'
        assert overview['total_committed'] == '538.80'
        assert overview['recurring_forecasts_count'] == 23
        assert overview['recurring_projection_months'] == 12
        assert overview['future_periods'][0]['closing_date'] == '2026-12-17'
        assert overview['future_periods'][0]['total'] == '44.90'
        assert overview['future_periods'][0]['recurrences_count'] == 1


def test_statement_detail_includes_credit_recurrence_forecasts_and_avoids_duplicates(tmp_path, monkeypatch, freeze_today):
    freeze_today("2026-11-19")   # the fixed dates below are upcoming as of this day
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={
            'name': 'Nubank', 'account_type': 'checking', 'closing_day': 17, 'due_day': 24,
        }).json()['id']
        actual_items = [
            ('Monitor 300hz (4/12)', '104.97', '2026-11-25'),
            ('MercadoLivre (4/4)', '32.47', '2026-11-28'),
            ('Amazon (5/6)', '17.36', '2026-12-01'),
            ('Airbnb Chile (5/6)', '225.00', '2026-12-06'),
        ]
        for description, amount, occurred_at in actual_items:
            response = client.post('/transactions', json={
                'account_id': bank, 'kind': 'expense', 'amount': amount,
                'description': description, 'category': 'Outros',
                'payment_method': 'credit', 'occurred_at': occurred_at + 'T12:00:00',
            })
            assert response.status_code == 201, response.text

        recurring = [
            ('Sócio Furacão', '124.16', 'credit', '2026-11-23'),
            ('Seguro Celular / Pier', '46.44', 'credit', '2026-11-22'),
            ('Academia / Nexfit', '119.60', 'credit', '2026-12-06'),
            # Not charged to the card in this example, so they must not appear in this bill.
            ('iCloud', '19.90', 'pix', '2026-11-19'),
            ('Spotify', '10.71', 'pix', '2026-12-05'),
            ('Internet', '25.00', 'pix', '2026-11-25'),
        ]
        for description, amount, method, due_date in recurring:
            response = client.post('/recurring', json={
                'account_id': bank, 'kind': 'expense', 'amount': amount,
                'description': description, 'category': 'Assinaturas',
                'payment_method': method, 'frequency': 'monthly',
                'next_due_date': due_date,
            })
            assert response.status_code == 201, response.text

        statement = client.get(f'/cards/{bank}/statement?year=2026&month=12')
        assert statement.status_code == 200, statement.text
        result = statement.json()
        assert result['total'] == '670.00'
        assert result['forecast_count'] == 3
        assert len(result['items']) == 7
        forecast_descriptions = {item['description'] for item in result['items'] if item['is_forecast']}
        assert forecast_descriptions == {'Sócio Furacão', 'Seguro Celular / Pier', 'Academia / Nexfit'}

        # When an expected occurrence is materialized as a real transaction,
        # its forecast disappears while the bill total remains unchanged.
        generated = client.post('/transactions', json={
            'account_id': bank, 'kind': 'expense', 'amount': '119.60',
            'description': 'Academia / Nexfit', 'category': 'Saúde',
            'payment_method': 'credit', 'occurred_at': '2026-12-06T12:00:00',
        })
        assert generated.status_code == 201, generated.text
        statement_after = client.get(f'/cards/{bank}/statement?year=2026&month=12').json()
        assert statement_after['total'] == '670.00'
        assert statement_after['forecast_count'] == 2
        assert len(statement_after['items']) == 7


def test_recurring_credit_is_projected_into_later_card_statements_for_twelve_cycles(tmp_path, monkeypatch, freeze_today):
    freeze_today("2026-11-19")   # fixed dates in this test assume this calendar day
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={
            'name': 'Nubank', 'account_type': 'checking', 'closing_day': 17, 'due_day': 24,
        }).json()['id']
        purchases = [
            ('Monitor 300hz (4/12)', '104.97', '2026-12-25'),
            ('Amazon (6/6)', '17.36', '2027-01-01'),
            ('Airbnb Chile (6/6)', '225.00', '2027-01-06'),
        ]
        for description, amount, occurred_at in purchases:
            response = client.post('/transactions', json={
                'account_id': bank, 'kind': 'expense', 'amount': amount,
                'description': description, 'category': 'Outros',
                'payment_method': 'credit', 'occurred_at': occurred_at + 'T12:00:00',
            })
            assert response.status_code == 201, response.text

        recurrences = [
            ('iCloud', '19.90', '2026-11-19'),
            ('Seguro Celular', '46.44', '2026-11-22'),
            ('Sócio Furacão', '124.16', '2026-11-23'),
            ('Spotify', '10.71', '2026-12-05'),
            ('Academia', '119.60', '2026-12-06'),
            ('Clube Cheers', '9.90', '2026-12-10'),
            ('Internet', '25.00', '2026-11-25'),
        ]
        for description, amount, due_date in recurrences:
            response = client.post('/recurring', json={
                'account_id': bank, 'kind': 'expense', 'amount': amount,
                'description': description, 'category': 'Assinaturas',
                'payment_method': 'credit' if description != 'Internet' else 'pix',
                'frequency': 'monthly', 'next_due_date': due_date,
            })
            assert response.status_code == 201, response.text

        january = client.get(f'/cards/{bank}/statement?year=2027&month=1')
        assert january.status_code == 200, january.text
        result = january.json()
        assert result['period_start'] == '2026-12-17'
        assert result['period_end'] == '2027-01-16'  # closing day 17 starts the next statement
        assert result['actual_total'] == '347.33'
        assert result['recurring_forecast_total'] == '330.71'
        assert result['total'] == '678.04'
        assert result['forecast_count'] == 6
        assert len(result['items']) == 9

        # The next annual outlook includes recurring commitments in future
        # billing cycles, but does not write transactions or advance rules.
        before = client.get('/recurring').json()
        overview = client.get('/summary').json()['credit_statement_overview']
        after = client.get('/recurring').json()
        assert before == after
        assert overview['recurring_projection_months'] == 12
        assert any(
            period['closing_date'] == '2027-01-17' and period['total'] == '678.04'
            and period['recurrences_count'] == 6
            for period in overview['future_periods']
        )


def test_pausing_credit_recurrence_removes_all_future_statement_forecasts(tmp_path, monkeypatch, freeze_today):
    freeze_today("2026-11-19")   # fixed dates in this test assume this calendar day
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post('/accounts', json={
            'name': 'Nubank', 'account_type': 'checking', 'closing_day': 17, 'due_day': 24,
        }).json()['id']
        created = client.post('/recurring', json={
            'account_id': bank, 'kind': 'expense', 'amount': '46.44',
            'description': 'Seguro Celular', 'category': 'Assinaturas',
            'payment_method': 'credit', 'frequency': 'monthly',
            'next_due_date': '2026-11-22',
        })
        assert created.status_code == 201, created.text
        rule_id = created.json()['id']

        before = client.get(f'/cards/{bank}/statement?year=2027&month=1').json()
        assert before['total'] == '46.44'
        assert before['forecast_count'] == 1

        paused = client.patch(f'/recurring/{rule_id}', json={'active': False})
        assert paused.status_code == 200, paused.text
        after = client.get(f'/cards/{bank}/statement?year=2027&month=1').json()
        assert after['total'] == '0.00'
        assert after['forecast_count'] == 0
        assert after['items'] == []


def test_transaction_pagination_and_category_filter(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        for index in range(23):
            response = client.post("/transactions", json={
                "account_id": account, "kind": "expense", "amount": "5.00",
                "description": f"Compra {index:02d}",
                "category": "Mercado" if index % 2 == 0 else "Lazer",
                "payment_method": "pix", "occurred_at": f"2026-11-{(index % 9) + 1:02d}T12:00:00",
            })
            assert response.status_code == 201

        first = client.get("/transactions/page?page=1&page_size=10").json()
        second = client.get("/transactions/page?page=2&page_size=10").json()
        last = client.get("/transactions/page?page=99&page_size=10").json()
        filtered = client.get("/transactions/page?page=1&page_size=50&category=Mercado").json()

        assert first["total"] == 23 and first["total_pages"] == 3
        assert len(first["items"]) == len(second["items"]) == 10
        assert len(last["items"]) == 3 and last["page"] == 3
        assert filtered["total"] == 12
        assert all(row["category"] == "Mercado" for row in filtered["items"])


def test_transaction_splits_reallocate_reports_without_changing_account_balance(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name": "Banco", "account_type": "checking", "initial_balance": "1000"}).json()["id"]
        created = client.post("/transactions", json={
            "account_id": account, "kind": "expense", "amount": "172.90",
            "description": "Date", "category": "Lazer", "payment_method": "debit",
            "occurred_at": "2026-11-05T12:00:00",
        }).json()
        tx_id = created["items"][0]["id"]
        balance_before = client.get("/accounts").json()[0]["balance"]

        invalid = client.put(f"/transactions/{tx_id}/splits", json={"items": [
            {"description": "Bebidas", "category": "Lazer", "amount": "100"},
            {"description": "Comida", "category": "Alimentação", "amount": "70"},
        ]})
        assert invalid.status_code == 422

        saved = client.put(f"/transactions/{tx_id}/splits", json={"items": [
            {"description": "Bebidas", "category": "Lazer", "amount": "112.90"},
            {"description": "Petiscos", "category": "Alimentação", "amount": "60.00"},
        ]})
        assert saved.status_code == 200
        assert saved.json()["total"] == "172.90"
        balance_after = client.get("/accounts").json()[0]["balance"]
        assert balance_after == balance_before

        rows = client.get("/transactions?limit=10").json()
        row = next(item for item in rows if item["id"] == tx_id)
        assert row["split_count"] == 2
        report = client.get("/reports/monthly?year=2026&month=11&realized_until=2026-11-10").json()
        amounts = {item["category"]: item["amount"] for item in report["expenses_by_category"]}
        assert amounts["Lazer"] == "112.90"
        assert amounts["Alimentação"] == "60.00"
        assert report["expense_total"] == "172.90"
        category_match = client.get("/transactions/page?page=1&page_size=25&category=Alimentação").json()
        assert category_match["total"] == 1
        search_match = client.get("/transactions/page?page=1&page_size=25&search=Petiscos").json()
        assert search_match["total"] == 1

        deleted = client.delete(f"/transactions/{tx_id}/splits")
        assert deleted.status_code == 200
        report = client.get("/reports/monthly?year=2026&month=11&realized_until=2026-11-10").json()
        assert report["expenses_by_category"][0]["amount"] == "172.90"


def test_monthly_review_saves_checklist_and_notes_by_period(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        initial = client.get("/monthly-review?period=2026-11").json()
        assert initial["completed"] == 0
        assert initial["total"] == 5
        saved = client.patch("/monthly-review", json={
            "period": "2026-11",
            "checks": {"transactions": True, "statements": True, "transfers": True},
            "notes": "Fatura Nubank conciliada.",
        })
        assert saved.status_code == 200
        assert saved.json()["completed"] == 3
        fetched = client.get("/monthly-review?period=2026-11").json()
        assert fetched["checks"]["transactions"] is True
        assert fetched["checks"]["budgets"] is False
        assert fetched["notes"] == "Fatura Nubank conciliada."
        invalid = client.patch("/monthly-review", json={
            "period": "2026-11", "checks": {"unknown": True},
        })
        assert invalid.status_code == 422


def test_recurring_rules_can_be_paused_and_reactivated_without_generation(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        recurring = client.post("/recurring", json={
            "account_id": account, "kind": "expense", "amount": "119.60",
            "description": "Academia", "category": "Saúde", "payment_method": "credit",
            "frequency": "monthly", "next_due_date": "2026-11-01",
        }).json()
        rule_id = recurring["id"]
        paused = client.patch(f"/recurring/{rule_id}", json={"active": False})
        assert paused.status_code == 200 and paused.json()["active"] is False
        assert client.get("/recurring").json() == []
        all_rules = client.get("/recurring?include_inactive=true").json()
        assert len(all_rules) == 1 and all_rules[0]["active"] is False
        generated_paused = client.post("/recurring/generate?through=2026-11-10").json()
        assert generated_paused["generated"] == 0

        resumed = client.patch(f"/recurring/{rule_id}", json={"active": True})
        assert resumed.status_code == 200 and resumed.json()["active"] is True
        generated_resumed = client.post("/recurring/generate?through=2026-11-10").json()
        assert generated_resumed["generated"] == 1
        assert client.get("/transactions?limit=10").json()[0]["description"] == "Academia"


def test_same_csv_file_cannot_be_imported_twice_into_same_account(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        account = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        csv_content = "data;tipo;descricao;categoria;valor;forma_pagamento\n2026-11-03;expense;Café;Alimentação;12,50;pix\n"
        first = client.post("/import/transactions-csv?account_id=" + str(account), files={
            "file": ("novembro.csv", csv_content.encode("utf-8"), "text/csv")
        })
        second = client.post("/import/transactions-csv?account_id=" + str(account), files={
            "file": ("novembro.csv", csv_content.encode("utf-8"), "text/csv")
        })
        assert first.status_code == second.status_code == 200
        assert first.json()["imported"] == 1
        assert second.json()["imported"] == 0 and second.json()["already_imported"] is True
        assert len(client.get("/transactions?limit=10").json()) == 1


def test_transaction_detail_and_installment_group_endpoints_support_old_history(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        card = client.post("/accounts", json={"name": "Nubank", "account_type": "credit_card"}).json()["id"]
        created = client.post("/transactions", json={
            "account_id": card, "kind": "expense", "amount": "90.00",
            "description": "Compra parcelada", "category": "Compras", "payment_method": "credit",
            "installments_total": 3, "installment_amount_mode": "per_installment",
            "occurred_at": "2026-11-03T12:00:00",
        })
        assert created.status_code == 201
        first_id = created.json()["items"][1]["id"]
        assert client.delete(f"/transactions/{created.json()['items'][0]['id']}").status_code == 200
        detail = client.get(f"/transactions/{first_id}")
        group = client.get(f"/transactions/{first_id}/installments")
        assert detail.status_code == 200
        assert detail.json()["installment_number"] == 2
        assert len(group.json()) == 2
        assert [item["installment_number"] for item in group.json()] == [2, 3]
        assert client.get("/transactions/999999").status_code == 404


def test_transaction_history_filter_by_payment_method_including_custom_methods(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking"}).json()["id"]
        methods = {item["code"]: item["id"] for item in client.get("/payment-methods").json() if item["is_system"]}
        custom = client.post("/payment-methods", json={"name": "Vale-refeição"})
        assert custom.status_code == 201
        custom_id = custom.json()["id"]

        for label, method_id in (("Débito", methods["debit"]), ("Crédito", methods["credit"]), ("Pix", methods["pix"]), ("VR", custom_id)):
            response = client.post("/transactions", json={
                "account_id": bank, "kind": "expense", "amount": "10.00",
                "description": f"Compra {label}", "category": "Outros",
                "payment_method_id": method_id, "occurred_at": "2026-11-11T12:00:00",
            })
            assert response.status_code == 201

        paged = client.get(f"/transactions/page?page=1&page_size=25&payment_method_id={methods['credit']}").json()
        assert paged["total"] == 1
        assert paged["items"][0]["payment_method_display"] == "Crédito"
        direct = client.get(f"/transactions?payment_method_id={custom_id}").json()
        assert len(direct) == 1
        assert direct[0]["payment_method_display"] == "Vale-refeição"


def test_assistant_uses_personal_transaction_history_for_merchant_category(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "is_default": True}).json()["id"]
        category = client.post("/categories", json={"name": "Delivery"})
        assert category.status_code == 201
        historical = client.post("/transactions", json={
            "account_id": bank, "kind": "expense", "amount": "18.90",
            "description": "iFood", "category": "Delivery", "payment_method": "credit",
            "occurred_at": "2026-10-20T12:00:00",
        })
        assert historical.status_code == 201

        parsed = client.post("/assistant/parse", json={"text": "Gastei R$ 8,89 no iFood delivery no crédito"}).json()
        assert parsed["description"].casefold() in {"ifood delivery", "ifood"}
        assert parsed["category"] == "Delivery"
        assert parsed["category_learning"]["source"] == "history"


def test_manual_category_correction_becomes_personal_merchant_preference(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "is_default": True}).json()["id"]
        assert client.post("/categories", json={"name": "Delivery"}).status_code == 201
        created = client.post("/transactions", json={
            "account_id": bank, "kind": "expense", "amount": "18.90",
            "description": "iFood delivery", "category": "Alimentação", "payment_method": "credit",
            "occurred_at": "2026-10-20T12:00:00",
        }).json()
        updated = client.patch(f"/transactions/{created['items'][0]['id']}", json={"category": "Delivery"})
        assert updated.status_code == 200

        parsed = client.post("/assistant/parse", json={"text": "Gastei R$ 8,89 no iFood"}).json()
        assert parsed["category"] == "Delivery"
        assert parsed["category_learning"]["source"] == "preference"


def test_explicit_category_in_message_overrides_learned_merchant_preference(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "is_default": True}).json()["id"]
        client.post("/categories", json={"name": "Delivery"})
        created = client.post("/transactions", json={
            "account_id": bank, "kind": "expense", "amount": "18.90",
            "description": "iFood", "category": "Delivery", "payment_method": "credit",
        }).json()
        client.patch(f"/transactions/{created['items'][0]['id']}", json={"category": "Delivery"})

        parsed = client.post("/assistant/parse", json={
            "text": "Gastei R$ 8,89 no iFood, categoria Alimentação"
        }).json()
        assert parsed["category"] == "Alimentação"
        assert "category_learning" not in parsed


def test_assistant_does_not_guess_when_merchant_history_has_conflicting_categories(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Nubank", "account_type": "checking", "is_default": True}).json()["id"]
        client.post("/categories", json={"name": "Delivery"})
        for description, category in (("iFood", "Delivery"), ("iFood delivery", "Alimentação")):
            created = client.post("/transactions", json={
                "account_id": bank, "kind": "expense", "amount": "10.00",
                "description": description, "category": category, "payment_method": "credit",
            })
            assert created.status_code == 201
        parsed = client.post("/assistant/parse", json={"text": "Gastei R$ 8,89 no iFood delivery"}).json()
        assert "category_learning" not in parsed
        assert parsed["category"] == "Alimentação"


def test_legacy_transaction_without_payment_method_id_is_included_in_system_method_filter(tmp_path, monkeypatch):
    with client_for(tmp_path, monkeypatch) as client:
        bank = client.post("/accounts", json={"name": "Banco", "account_type": "checking"}).json()["id"]
        method = next(item for item in client.get("/payment-methods").json() if item["code"] == "pix")
        created = client.post("/transactions", json={
            "account_id": bank, "kind": "expense", "amount": "25.00", "description": "Pix antigo",
            "category": "Outros", "payment_method": "pix",
        }).json()
        transaction_id = created["items"][0]["id"]
        from app.database import get_connection
        with get_connection() as conn:
            conn.execute("UPDATE transactions SET payment_method_id=NULL WHERE id=?", (transaction_id,))
        result = client.get(f"/transactions/page?page=1&page_size=25&payment_method_id={method['id']}").json()
        assert result["total"] == 1
        assert result["items"][0]["description"] == "Pix antigo"
