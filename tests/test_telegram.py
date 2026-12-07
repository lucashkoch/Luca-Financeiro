from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from app.database import get_connection, init_db
from app.telegram_bot import TelegramBot


def prepare_database(tmp_path, monkeypatch, telegram_id=123456):
    from app import auth
    from app.database import database_path_context
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    user = auth.create_user("Teste Luca", f"teste-{telegram_id}@example.test", "senha-de-teste-123", migrate_legacy=False)
    with database_path_context(auth.user_db_path(user)):
        init_db()
        with get_connection() as conn:
            cursor = conn.execute(
                """INSERT INTO accounts
                   (name,account_type,initial_balance_cents,currency,active,credit_limit_cents,is_default)
                   VALUES('Conta da mãe','savings',0,'BRL',1,0,1)"""
            )
            account_id = cursor.lastrowid
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(auth.user_db_path(user)))
    monkeypatch.setenv("LUCA_DATABASE_PATH", str(auth.user_db_path(user)))
    code, _ = auth.create_telegram_link_code(user["id"])
    assert auth.link_telegram_user(telegram_id, code)
    return account_id, user


def private_message(update_id: int, user_id: int, text: str) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "from": {"id": user_id, "is_bot": False, "first_name": "Teste"},
            "chat": {"id": user_id, "type": "private"},
            "text": text,
        },
    }


def test_telegram_unlinked_user_is_told_to_link_without_accessing_financial_data(tmp_path, monkeypatch):
    from app import auth
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((chat_id, text))
    bot.handle_update(private_message(1, 987654, "/start"))
    assert len(sent) == 1
    assert "/vincular CÓDIGO" in sent[0][1]
    assert "nenhuma informação financeira" in sent[0][1].casefold()


def test_telegram_ignores_group_messages_even_if_user_is_authorized(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    update = private_message(3, 123456, "/start")
    update["message"]["chat"] = {"id": -100123, "type": "supergroup"}
    bot.handle_update(update)
    assert sent == []


def test_telegram_financial_entry_requires_inline_confirmation_and_saves(tmp_path, monkeypatch):
    account_id, user = account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))

    bot.handle_update(private_message(10, 123456, "Depositei R$ 2.400 na conta mãe"))
    assert "Receita / entrada" in sent[-1][0]
    assert "R$ 2.400,00" in sent[-1][0]
    assert "Forma de pagamento" not in sent[-1][0]
    assert sent[-1][1]["inline_keyboard"][0][0]["text"] == "✅ Confirmar"

    with get_connection() as conn:
        pending = conn.execute("SELECT * FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        payload = json.loads(pending["payload_json"])
        assert payload["kind"] == "income"
        assert payload["account_id"] == account_id
        pending_id = pending["id"]

    bot.api_call = lambda method, params=None, timeout=20: True
    callback = {
        "update_id": 11,
        "callback_query": {
            "id": "callback-1",
            "from": {"id": 123456},
            "message": {"chat": {"id": 123456, "type": "private"}},
            "data": f"confirm:{pending_id}",
        },
    }
    bot.handle_update(callback)

    with get_connection() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM transactions").fetchone()["n"]
        remaining = conn.execute("SELECT COUNT(*) AS n FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()["n"]
    assert count == 1
    assert remaining == 0
    assert "Receita registrada" in sent[-1][0]


def test_telegram_transfer_confirmation_does_not_create_income_or_expense(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    with get_connection() as conn:
        conn.execute("INSERT INTO accounts(name,account_type,initial_balance_cents,currency,active,credit_limit_cents,is_default) VALUES('Nubank','checking',100000,'BRL',1,0,0)")
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))

    bot.handle_update(private_message(20, 123456, "Transferi R$ 500 da Nubank para a conta da mãe"))
    assert "Transferência entre contas" in sent[-1][0]
    assert "não será contabilizada" in sent[-1][0]
    pending_id = None
    with get_connection() as conn:
        pending = conn.execute("SELECT id,payload_json FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        assert json.loads(pending["payload_json"])["kind"] == "transfer"
        pending_id = pending["id"]

    bot.confirm_pending(123456, 123456, pending_id)
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0
    assert "Transferência registrada" in sent[-1][0]


def test_telegram_expired_confirmation_cannot_save(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO pending_actions(channel_user_id,payload_json,expires_at) VALUES(?,?,?)",
            ("telegram:123456", "{}", "2000-01-01T00:00:00"),
        )
    bot.confirm_pending(123456, 123456)
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0
    assert "expirou" in sent[-1]


def test_telegram_voice_download_enforces_limit(monkeypatch):
    bot = TelegramBot(token="test-token", allowed_user_id=123456, max_audio_mb=1)
    bot.api_call = lambda method, params=None, timeout=20: {"file_path": "voice/file.oga", "file_size": 2 * 1024 * 1024}
    try:
        bot._get_file_path("file-id")
    except Exception as exc:
        assert "ultrapassa o limite" in str(exc)
    else:
        raise AssertionError("O áudio acima do limite deveria ser recusado.")


def test_telegram_preview_failure_removes_confirmation_action(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")

    def fail_send(chat_id, text, reply_markup=None):
        raise RuntimeError("simulated send failure")

    bot.send_text = fail_send
    try:
        bot._process_financial_text(123456, 123456, "Depositei R$ 100 na conta mãe")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Falha de envio deveria propagar ao chamador")
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pending_actions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


def test_telegram_reminders_are_acknowledged_only_after_successful_send(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app import main

    reminders = {
        "today": "2026-11-04",
        "count": 1,
        "items": [{
            "id": 42, "person_name": "Rafael", "direction": "receivable",
            "description": "Parte do jantar", "remaining_amount": "80.00", "remind_on": "2026-11-04",
        }],
    }
    acknowledged = []
    monkeypatch.setattr(main, "friend_reminders", lambda: reminders)
    monkeypatch.setattr(main, "acknowledge_friend_reminder", lambda entry_id: acknowledged.append(entry_id))
    bot = TelegramBot(token="test-token")
    from app.database import database_path_context
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((chat_id, text))

    with database_path_context(__import__("app.auth", fromlist=["user_db_path"]).user_db_path(user)):
        bot._send_due_reminders(force=True, chat_id=123456, user_id=123456)
    assert sent and sent[0][0] == 123456
    assert "Rafael" in sent[0][1] and "80,00" in sent[0][1]
    assert acknowledged == [42]

    acknowledged.clear()
    bot.send_text = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline"))
    bot._send_due_reminders()
    assert acknowledged == []


def test_telegram_status_endpoint_is_safe_when_not_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("LUCA_TESTING", "1")
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_ALLOWED_USER_ID", raising=False)
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        response = client.get("/telegram/status")
    assert response.status_code == 200
    status = response.json()
    assert status["enabled"] is False
    assert status["running"] is False
    assert status["user_linked"] is False
    assert "token" not in status


def test_telegram_configuration_bounds_invalid_numeric_environment(monkeypatch):
    from app.telegram_bot import telegram_settings

    monkeypatch.setenv("TELEGRAM_POLL_TIMEOUT", "bad")
    monkeypatch.setenv("TELEGRAM_REMINDER_CHECK_SECONDS", "1")
    monkeypatch.setenv("TELEGRAM_MAX_AUDIO_MB", "999")
    config = telegram_settings()
    assert config["poll_timeout"] == 25
    assert config["reminder_check_seconds"] == 30
    assert config["max_audio_mb"] == 20


def test_telegram_duplicate_updates_are_not_processed_twice(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    update = private_message(90, 123456, "Depositei R$ 75 na conta mãe")
    bot.handle_update(update)
    bot.handle_update(update)
    assert len(sent) == 1
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


def test_telegram_brl_formatting_uses_decimal_precision():
    from app.telegram_bot import _brl

    assert _brl("1234567.89") == "1.234.567,89"
    assert _brl("0.10") == "0,10"


def test_telegram_can_create_accounts_methods_limits_goals_recurring_and_friend_entries(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.database import database_path_context
    from app.auth import user_db_path
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))

    def create_and_confirm(message):
        bot._process_financial_text(123456, 123456, message)
        assert sent[-1][1] and "Confirme para salvar" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute("SELECT id FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
            assert pending
            pending_id = int(pending["id"])
        bot.confirm_pending(123456, 123456, pending_id)
        assert "✅" in sent[-1][0]

    with database_path_context(user_db_path(user)):
        create_and_confirm("Cadastrar conta Nubank corrente com saldo inicial de R$ 500")
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM accounts WHERE name='Nubank'").fetchone()[0] == 1

        create_and_confirm("Cadastrar forma de pagamento Vale-refeição")
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM payment_methods WHERE name='Vale-refeição' AND active=1").fetchone()[0] == 1

        create_and_confirm("Criar limite mensal de R$ 600 para Alimentação")
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM budgets WHERE category='Alimentação' AND amount_cents=60000").fetchone()[0] == 1

        create_and_confirm("Criar meta de R$ 5.000 para viagem")
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM goals WHERE name='viagem'").fetchone()[0] == 1

        create_and_confirm("Rafael me deve R$ 80 do jantar")
        with get_connection() as conn:
            entry = conn.execute("SELECT friend_entries.id,description,direction FROM friend_entries JOIN friends ON friends.id=friend_entries.friend_id WHERE friends.name='Rafael'").fetchone()
            assert entry and entry["direction"] == "receivable" and entry["description"] == "jantar"
            entry_id = int(entry["id"])

        create_and_confirm("Rafael me pagou R$ 30")
        with get_connection() as conn:
            paid = conn.execute("SELECT SUM(amount_cents) FROM friend_settlements WHERE entry_id=?", (entry_id,)).fetchone()[0]
            assert paid == 3000
            movement = conn.execute(
                "SELECT t.kind,t.amount_cents,a.name FROM friend_settlements s "
                "JOIN transactions t ON t.id=s.transaction_id JOIN accounts a ON a.id=t.account_id "
                "WHERE s.entry_id=?", (entry_id,)
            ).fetchone()
            assert tuple(movement) == ("income", 3000, "Conta da mãe")

        create_and_confirm("Criar despesa recorrente de R$ 120 de internet na conta da mãe todo mês via Pix")
        with get_connection() as conn:
            recurring = conn.execute("SELECT description,amount_cents,frequency FROM recurring_rules WHERE active=1").fetchall()
            assert any(row["description"] == "internet" and row["amount_cents"] == 12000 and row["frequency"] == "monthly" for row in recurring)


def test_telegram_goal_contribution_and_withdrawal_require_confirmation(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.database import database_path_context
    from app.auth import user_db_path
    from app import main
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    with database_path_context(user_db_path(user)):
        goal = main.create_goal(main.GoalCreate(name="viagem", target_amount=Decimal("1000")))
        for message, expected_kind in (("Guardei R$ 150 na meta viagem", "contribution"), ("Retirei R$ 50 da meta viagem", "withdrawal")):
            bot._process_financial_text(123456, 123456, message)
            assert sent[-1][1] and "Contribuição" in sent[-1][0] or sent[-1][1] and "Retirada" in sent[-1][0]
            with get_connection() as conn:
                pending = conn.execute("SELECT id,payload_json FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
                payload = json.loads(pending["payload_json"])
                assert payload["action_type"] == "goal_movement"
                assert payload["data"]["kind"] == expected_kind
                pending_id = int(pending["id"])
            bot.confirm_pending(123456, 123456, pending_id)
            assert "✅" in sent[-1][0]
        with get_connection() as conn:
            current = conn.execute("SELECT current_cents FROM goals WHERE id=?", (goal["id"],)).fetchone()[0]
            assert current == 10000


def test_telegram_can_settle_payable_friend_entry_and_schedule_reminder(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.database import database_path_context
    from app.auth import user_db_path
    from app import main
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    with database_path_context(user_db_path(user)):
        entry = main.create_friend_entry(main.FriendEntryCreate(
            person_name="Rafael", direction="payable", description="jantar", amount=Decimal("80")
        ))
        bot._process_financial_text(123456, 123456, "Paguei R$ 30 para Rafael")
        assert "Registrar pagamento a Rafael" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute("SELECT id FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        bot.confirm_pending(123456, 123456, int(pending["id"]))
        assert "✅" in sent[-1][0]
        with get_connection() as conn:
            paid = conn.execute("SELECT SUM(amount_cents) FROM friend_settlements WHERE entry_id=?", (entry["id"],)).fetchone()[0]
            assert paid == 3000
            movement = conn.execute(
                "SELECT t.kind,t.amount_cents,a.name FROM friend_settlements s "
                "JOIN transactions t ON t.id=s.transaction_id JOIN accounts a ON a.id=t.account_id "
                "WHERE s.entry_id=?", (entry["id"],)
            ).fetchone()
            assert tuple(movement) == ("expense", 3000, "Conta da mãe")

        bot._process_financial_text(123456, 123456,
            "Rafael me deve R$ 80 do jantar vence em 10/11/2026 me lembre em 08/11/2026")
        assert sent[-1][1] and "Vencimento: 10/11/2026" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute("SELECT id FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        bot.confirm_pending(123456, 123456, int(pending["id"]))
        with get_connection() as conn:
            reminder = conn.execute("SELECT due_date,remind_on,reminder_enabled FROM friend_entries WHERE description='jantar' ORDER BY id DESC LIMIT 1").fetchone()
            assert reminder["due_date"] == "2026-11-10"
            assert reminder["remind_on"] == "2026-11-08"
            assert reminder["reminder_enabled"] == 1


def test_telegram_can_update_delete_transactions_and_deactivate_custom_payment_method(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.database import database_path_context
    from app.auth import user_db_path
    from app import main
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    with database_path_context(user_db_path(user)):
        created = main.create_transaction(main.TransactionCreate(
            account_id=account_id, kind="expense", amount=Decimal("20"), description="Lanche", category="Alimentação", payment_method="debit"
        ))
        transaction_id = int(created["items"][0]["id"])
        bot._process_financial_text(123456, 123456, f"Corrigir lançamento {transaction_id} descrição para Jantar")
        assert sent[-1][1] and "Jantar" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute("SELECT id FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        bot.confirm_pending(123456, 123456, int(pending["id"]))
        with get_connection() as conn:
            assert conn.execute("SELECT description FROM transactions WHERE id=?", (transaction_id,)).fetchone()[0] == "Jantar"

        method = main.create_payment_method(main.PaymentMethodCreate(name="Vale-refeição"))
        bot._process_financial_text(123456, 123456, "Desativar forma de pagamento Vale-refeição")
        assert sent[-1][1] and "Vale-refeição" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute("SELECT id FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        bot.confirm_pending(123456, 123456, int(pending["id"]))
        with get_connection() as conn:
            active = conn.execute("SELECT active FROM payment_methods WHERE id=?", (method["id"],)).fetchone()[0]
            assert active == 0

        bot._process_financial_text(123456, 123456, f"Excluir lançamento ID {transaction_id}")
        assert sent[-1][1] and "Excluir lançamento" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute("SELECT id FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        bot.confirm_pending(123456, 123456, int(pending["id"]))
        with get_connection() as conn:
            assert conn.execute("SELECT 1 FROM transactions WHERE id=?", (transaction_id,)).fetchone() is None


def test_telegram_help_lists_management_and_recent_transaction_commands():
    help_text = TelegramBot.help_text()
    assert "/lancamentos" in help_text
    assert "Guardei R$ 150 na meta viagem" in help_text
    assert "Desativar recorrência internet" in help_text
    assert "Corrigir lançamento 123 descrição para Almoço" in help_text


def test_telegram_can_register_credit_bill_payment_without_duplicate_expense(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app import main
    from app.auth import user_db_path
    from app.database import database_path_context

    with database_path_context(user_db_path(user)):
        bank_id = main.create_account(main.AccountCreate(name="Nubank", account_type="checking", initial_balance=Decimal("0")))['id']
        cash_id = main.create_account(main.AccountCreate(name="Caixa", account_type="checking", initial_balance=Decimal("1000")))['id']
        main.create_transaction(main.TransactionCreate(
            account_id=bank_id, kind="expense", amount=Decimal("500"), description="Compras no crédito",
            category="Compras", payment_method="credit"
        ))

        bot = TelegramBot(token="test-token")
        sent = []
        bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
        bot._process_financial_text(123456, 123456, "Paguei R$ 350 da fatura do crédito da Nubank pela Caixa")
        assert "Pagamento de compras no crédito" in sent[-1][0]
        assert "Nubank" in sent[-1][0] and "Caixa" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute("SELECT id,payload_json FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
            assert pending
            data = json.loads(pending["payload_json"])
            assert data["action_type"] == "credit_payment"
            assert data["data"]["credit_account_id"] == bank_id
            assert data["data"]["from_account_id"] == cash_id
            pending_id = pending["id"]

        bot.confirm_pending(123456, 123456, int(pending_id))
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 1
            assert conn.execute("SELECT SUM(amount_cents) FROM credit_payments").fetchone()[0] == 35000
        assert "não foi duplicada" in sent[-1][0].casefold()


def test_telegram_credit_summary_reports_outstanding_balance(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app import main
    from app.auth import user_db_path
    from app.database import database_path_context

    with database_path_context(user_db_path(user)):
        bank_id = main.create_account(main.AccountCreate(name="Nubank", account_type="checking", initial_balance=Decimal("0")))['id']
        main.create_transaction(main.TransactionCreate(
            account_id=bank_id, kind="expense", amount=Decimal("250"), description="Compra crédito",
            category="Compras", payment_method="credit"
        ))
        bot = TelegramBot(token="test-token")
        sent = []
        bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
        bot._send_credit_summary(123456)
        assert "Nubank" in sent[-1]
        assert "250,00" in sent[-1]



def test_telegram_voice_download_preserves_oga_extension(tmp_path, monkeypatch):
    from pathlib import Path
    import httpx
    from app.telegram_bot import TelegramBot

    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"OggS" + (b"x" * 256), headers={"Content-Length": "260"})
    ))
    bot = TelegramBot(token="test-token")
    monkeypatch.setattr(bot, "_get_audio_http_client", lambda: client)
    path = bot._download_file("voice/file_123.oga", 260)
    try:
        assert path.endswith(".oga")
        assert Path(path).read_bytes().startswith(b"OggS")
    finally:
        Path(path).unlink(missing_ok=True)
        client.close()


def test_voice_transcription_runtime_failure_is_not_misreported_as_missing_package(tmp_path, monkeypatch):
    from app.assistant import AudioTranscriptionError
    from app.telegram_bot import TelegramBot

    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    audio_path = tmp_path / "voice.ogg"
    audio_path.write_bytes(b"not-real-audio")
    bot._get_file_path = lambda file_id: ("voice.ogg", audio_path.stat().st_size)
    bot._download_file = lambda file_path, expected_size=None: str(audio_path)
    monkeypatch.setattr("app.assistant.transcribe_audio", lambda path: (_ for _ in ()).throw(AudioTranscriptionError("Falha ao carregar o modelo.")))

    bot._process_voice(123456, 123456, {"file_id": "voice-file"})
    assert sent
    assert "falhou na etapa de decodificação/transcrição" in sent[0].casefold()
    assert "ainda não está instalada" not in sent[0].casefold()


def test_telegram_compact_transaction_phrases_keep_description_clean(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app import main
    from app.auth import user_db_path
    from app.database import database_path_context

    nubank = main.create_account(main.AccountCreate(name="Nubank", account_type="checking", is_default=True))
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))

    with database_path_context(user_db_path(user)):
        bot._process_financial_text(123456, 123456, "Agua 7 credito alimentacao")
        assert sent[-1][1] is not None
        assert "Descrição: Água" in sent[-1][0]
        assert "Categoria: Alimentação" in sent[-1][0]
        assert "Conta: Nubank" in sent[-1][0]
        assert "Pagamento: Crédito" in sent[-1][0]

        with get_connection() as conn:
            pending = conn.execute(
                "SELECT id,payload_json FROM pending_actions WHERE channel_user_id='telegram:123456'"
            ).fetchone()
            first_payload = json.loads(pending["payload_json"])
            assert first_payload["description"] == "Água"
            assert first_payload["account_id"] == nubank["id"]

        bot._process_financial_text(123456, 123456, "Lanche 8,00 nubank credito")
        assert sent[-1][1] is not None
        assert "Descrição: Lanche" in sent[-1][0]
        assert "Pagamento: Crédito" in sent[-1][0]
        with get_connection() as conn:
            pending = conn.execute(
                "SELECT payload_json FROM pending_actions WHERE channel_user_id='telegram:123456' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            second_payload = json.loads(pending["payload_json"])
            assert second_payload["description"] == "Lanche"
            assert second_payload["account_id"] == nubank["id"]
            assert conn.execute(
                "SELECT COUNT(*) FROM pending_actions WHERE channel_user_id='telegram:123456'"
            ).fetchone()[0] == 2


def test_telegram_get_file_retries_transient_failures_with_stage_specific_metrics(monkeypatch):
    import httpx
    from app.telegram_bot import TelegramBot

    calls = []

    def handler(request):
        calls.append(request.url.path)
        if len(calls) == 1:
            raise httpx.ReadTimeout("temporary response timeout")
        if len(calls) == 2:
            return httpx.Response(503, json={"ok": False, "description": "temporary Telegram outage"})
        return httpx.Response(200, json={"ok": True, "result": {"file_path": "voice/test.oga", "file_size": 256}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    bot = TelegramBot(token="test-token")
    monkeypatch.setattr(bot, "_get_audio_http_client", lambda: client)
    monkeypatch.setattr("app.telegram_bot.time.sleep", lambda *_: None)
    file_path, size = bot._get_file_path("voice-id")
    assert file_path == "voice/test.oga"
    assert size == 256
    assert len(calls) == 3
    assert bot.status()["last_api_success"]["method"] == "getFile"
    assert bot.status()["last_api_success"]["attempts"] == 3
    client.close()


def test_telegram_audio_download_retries_transient_timeout(monkeypatch):
    from pathlib import Path
    import httpx

    bot = TelegramBot(token="test-token")
    attempts = []

    def handler(request):
        attempts.append(request.method)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("simulated network timeout")
        return httpx.Response(200, content=b"OggS" + b"x" * 256, headers={"Content-Length": "260"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(bot, "_get_audio_http_client", lambda: client)
    monkeypatch.setattr("app.telegram_bot.time.sleep", lambda *_: None)
    path = bot._download_file("voice/retry.oga", expected_size=260)
    try:
        assert attempts == ["GET", "GET"]
        assert Path(path).read_bytes().startswith(b"OggS")
    finally:
        Path(path).unlink(missing_ok=True)
        client.close()


def test_telegram_voice_timeout_reports_the_stage_and_never_creates_pending_action(tmp_path, monkeypatch):
    from app.auth import user_db_path
    from app.database import database_path_context
    from app.telegram_bot import TelegramAPIError

    _, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    bot._get_file_path = lambda file_id: (_ for _ in ()).throw(
        TelegramAPIError("Tempo esgotado ao solicitar o arquivo")
    )

    with database_path_context(user_db_path(user)):
        bot._process_voice(123456, 123456, {"file_id": "voice-id"})
        assert "solicitar os dados do áudio ao Telegram" in sent[-1]
        assert "Nenhum lançamento foi criado" in sent[-1]
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM pending_actions").fetchone()[0] == 0


def test_telegram_api_timeout_names_the_api_method(monkeypatch):
    import httpx
    from app.telegram_bot import TelegramAPIError

    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: (_ for _ in ()).throw(httpx.ConnectTimeout("late"))
    ))
    bot = TelegramBot(token="test-token")
    monkeypatch.setattr(bot, "_get_http_client", lambda: client)
    try:
        bot.api_call("sendMessage", {"chat_id": 1, "text": "test"}, timeout=33)
    except TelegramAPIError as exc:
        assert "sendMessage" in str(exc)
        assert "33s" in str(exc)
        assert "ConnectTimeout" in str(exc)
        assert "1 tentativa" in str(exc)
    else:
        raise AssertionError("A chamada deveria retornar um erro de tempo com o nome do método.")
    finally:
        client.close()


def test_telegram_voice_download_timeout_message_identifies_download_stage(tmp_path, monkeypatch):
    from app.auth import user_db_path
    from app.database import database_path_context
    from app.telegram_bot import TelegramBot

    _, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    bot._get_file_path = lambda file_id: ("voice/test.oga", 300)
    bot._download_file = lambda file_path, expected_size=None: (_ for _ in ()).throw(TimeoutError("network stalled"))
    with database_path_context(user_db_path(user)):
        bot._process_voice(123456, 123456, {"file_id": "voice-id"})
        assert "baixar o áudio do Telegram" in sent[-1]
        assert "TimeoutError" in sent[-1]
        assert "Nenhum lançamento foi criado" in sent[-1]
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM pending_actions").fetchone()[0] == 0


def test_telegram_voice_transcript_flows_into_clean_financial_preview(tmp_path, monkeypatch):
    from app import main
    from app.auth import user_db_path
    from app.database import database_path_context

    _, user = prepare_database(tmp_path, monkeypatch)
    nubank = main.create_account(main.AccountCreate(name="Nubank", account_type="checking", is_default=True))
    audio_file = tmp_path / "voice.oga"
    audio_file.write_bytes(b"mock voice payload")
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    bot._get_file_path = lambda file_id: ("voice/test.oga", audio_file.stat().st_size)
    bot._download_file = lambda file_path, expected_size=None: str(audio_file)
    monkeypatch.setattr("app.assistant.transcribe_audio", lambda path: "Lanche 8,00 nubank credito")

    with database_path_context(user_db_path(user)):
        bot._process_voice(123456, 123456, {"file_id": "voice-id"})
        assert len(sent) == 2
        assert "Entendi o áudio como" in sent[0][0]
        assert "Descrição: Lanche" in sent[1][0]
        assert "Pagamento: Crédito" in sent[1][0]
        assert sent[1][1] is not None
        with get_connection() as conn:
            pending = conn.execute(
                "SELECT payload_json FROM pending_actions WHERE channel_user_id='telegram:123456'"
            ).fetchone()
            payload = json.loads(pending["payload_json"])
            assert payload["description"] == "Lanche"
            assert payload["account_id"] == nubank["id"]


def test_telegram_download_discards_partial_file_and_retries(monkeypatch):
    from pathlib import Path
    import httpx
    from app.telegram_bot import TelegramBot

    responses = []

    def handler(request):
        responses.append(request)
        if len(responses) == 1:
            return httpx.Response(200, content=b"OggS" + b"x" * 96, headers={"Content-Length": "100"})
        return httpx.Response(200, content=b"OggS" + b"x" * 256, headers={"Content-Length": "260"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    bot = TelegramBot(token="test-token")
    monkeypatch.setattr(bot, "_get_audio_http_client", lambda: client)
    monkeypatch.setattr("app.telegram_bot.time.sleep", lambda *_: None)
    path = bot._download_file("voice/truncated.oga", expected_size=260)
    try:
        assert len(responses) == 2
        assert Path(path).stat().st_size == 260
    finally:
        Path(path).unlink(missing_ok=True)
        client.close()


def test_telegram_status_exposes_transport_diagnostics_without_token(monkeypatch):
    import httpx
    from app.telegram_bot import TelegramBot

    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"ok": True, "result": {"id": 1, "is_bot": True, "username": "test_luca"}})
    ))
    bot = TelegramBot(token="secret-token-for-test")
    monkeypatch.setattr(bot, "_get_http_client", lambda: client)
    bot.api_call("getMe", timeout=5)
    status = bot.status()
    assert "pools separados" in status["transport"]
    assert status["last_api_success"]["method"] == "getMe"
    assert "secret-token-for-test" not in json.dumps(status)
    client.close()


def test_telegram_durable_inbox_persists_batch_and_offset_atomically(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    started = datetime.now(timezone.utc)
    update = private_message(501, 123456, "Gastei R$ 20 no almoço")
    previous_success = started - timedelta(minutes=10)
    update["message"]["date"] = int((started - timedelta(minutes=5)).timestamp())
    with auth.get_control_connection() as conn:
        conn.execute(
            "INSERT INTO telegram_poll_state(bot_id,next_offset,last_success_at) VALUES(9001,0,?)",
            (previous_success.isoformat(timespec="seconds"),),
        )

    result = auth.persist_telegram_updates(
        9001, [update], poll_started_at=started, offline_threshold_seconds=120
    )
    assert result["inserted"] == 1
    assert result["next_offset"] == 502
    state = auth.get_telegram_poll_state(9001)
    assert state["next_offset"] == 502

    claimed = auth.claim_telegram_inbox_update(9001)
    assert claimed is not None
    assert claimed["update_id"] == 501
    assert claimed["recovered"] == 1
    assert claimed["attempts"] == 1

    auth.complete_telegram_inbox_update(9001, 501)
    duplicate = auth.persist_telegram_updates(
        9001, [update], poll_started_at=started, offline_threshold_seconds=120
    )
    assert duplicate["inserted"] == 0
    assert auth.telegram_inbox_summary(9001)["processed"] == 1


def test_telegram_durable_inbox_skips_updates_processed_by_previous_versions(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    assert auth.record_telegram_update(700)
    update = private_message(700, 123456, "Gastei R$ 20 no almoço")
    update["message"]["date"] = int(datetime.now(timezone.utc).timestamp())

    result = auth.persist_telegram_updates(
        9002, [update], poll_started_at=datetime.now(timezone.utc)
    )
    assert result["inserted"] == 0
    assert result["next_offset"] == 701
    assert auth.telegram_inbox_summary(9002)["queued"] == 0


def test_first_start_pending_updates_are_not_auto_classified_as_offline_recovery(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    started = datetime.now(timezone.utc)
    update = private_message(701, 123456, "Gastei R$ 20 no almoço")
    update["message"]["date"] = int((started - timedelta(hours=1)).timestamp())

    auth.persist_telegram_updates(9004, [update], poll_started_at=started)
    row = auth.claim_telegram_inbox_update(9004)
    assert row is not None
    assert row["recovered"] == 0


def test_telegram_processing_lease_is_recovered_after_restart(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    update = private_message(801, 123456, "Gastei R$ 20 no almoço")
    update["message"]["date"] = int(datetime.now(timezone.utc).timestamp())
    auth.persist_telegram_updates(9003, [update], poll_started_at=datetime.now(timezone.utc))

    first_claim = auth.claim_telegram_inbox_update(9003)
    assert first_claim and first_claim["status"] == "processing"
    assert auth.recover_processing_telegram_updates(9003) == 1
    second_claim = auth.claim_telegram_inbox_update(9003)
    assert second_claim and second_claim["update_id"] == 801
    assert second_claim["attempts"] == 2


def test_telegram_retryable_inbox_error_classification():
    from app.telegram_bot import TelegramAPIError, RetryableInboxError

    assert TelegramBot._is_retryable_inbox_error(RetryableInboxError("getFile timeout"))
    assert TelegramBot._is_retryable_inbox_error(TelegramAPIError("getFile failed", retryable=True))
    assert not TelegramBot._is_retryable_inbox_error(TelegramAPIError("file too large"))


def test_recovered_clear_text_is_registered_exactly_once(tmp_path, monkeypatch):
    from app import auth
    from app.database import database_path_context
    from app.auth import user_db_path

    account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token", recovered_text_mode="mixed")
    bot._bot_id = 9900
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)

    phrase = "Gastei R$ 38,90 no mercado no débito pela Conta da mãe"
    with database_path_context(user_db_path(user)):
        bot._process_financial_text(
            123456, 123456, phrase, source_update_id=10001, recovered=True
        )
        with get_connection() as conn:
            count_after_first = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
            marker_count = conn.execute(
                "SELECT COUNT(*) FROM telegram_applied_updates WHERE bot_id=9900 AND update_id=10001"
            ).fetchone()[0]
        bot._process_financial_text(
            123456, 123456, phrase, source_update_id=10001, recovered=True
        )
        with get_connection() as conn:
            count_after_second = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    assert count_after_first == 1
    assert count_after_second == 1
    assert marker_count == 1
    assert any("registrada" in message for message in sent)


def test_recovered_ambiguous_text_requires_confirmation_and_longer_expiry(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    from app.database import database_path_context
    from app.auth import user_db_path

    prepare_database(tmp_path, monkeypatch)
    user = __import__("app.auth", fromlist=["user_db_path"]).get_user_by_telegram(123456)
    bot = TelegramBot(token="test-token", recovered_text_mode="mixed")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))

    with database_path_context(user_db_path(user)):
        bot._process_financial_text(
            123456, 123456,
            "Gastei R$ 38,90 na coisa pela Conta da mãe no débito",
            source_update_id=10002,
            recovered=True,
        )
        with get_connection() as conn:
            pending = conn.execute(
                "SELECT * FROM pending_actions WHERE channel_user_id='telegram:123456'"
            ).fetchone()
            transaction_count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    assert pending is not None
    assert transaction_count == 0
    expires = datetime.fromisoformat(pending["expires_at"])
    assert expires > datetime.now() + timedelta(days=6)
    assert sent[-1][1] is not None
    assert "7 dias" in sent[-1][0]


def test_recovered_voice_always_asks_confirmation(tmp_path, monkeypatch):
    import tempfile
    from app import auth, assistant
    from app.database import database_path_context
    from app.auth import user_db_path

    prepare_database(tmp_path, monkeypatch)
    user = auth.get_user_by_telegram(123456)
    bot = TelegramBot(token="test-token", recovered_text_mode="mixed")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    monkeypatch.setattr(assistant, "transcribe_audio", lambda path: "Gastei R$ 38,90 no mercado no débito pela Conta da mãe")
    fd, path = tempfile.mkstemp(suffix=".oga")
    import os
    os.close(fd)
    monkeypatch.setattr(bot, "_get_file_path", lambda file_id: ("voice/test.oga", 10))
    monkeypatch.setattr(bot, "_download_file", lambda file_path, size: path)

    with database_path_context(user_db_path(user)):
        result = bot._process_voice(
            123456, 123456, {"file_id": "voice-id"},
            source_update_id=10003, recovered=True,
        )
        with get_connection() as conn:
            pending = conn.execute(
                "SELECT * FROM pending_actions WHERE channel_user_id='telegram:123456'"
            ).fetchone()
            transaction_count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    assert result is True
    assert pending is not None
    assert transaction_count == 0
    assert any(markup for _, markup in sent)


def test_telegram_backlog_larger_than_one_poll_batch_stays_marked_as_recovered(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    started = datetime.now(timezone.utc)
    previous_success = started - timedelta(hours=1)
    with auth.get_control_connection() as conn:
        conn.execute(
            "INSERT INTO telegram_poll_state(bot_id,next_offset,last_success_at) VALUES(9005,0,?)",
            (previous_success.isoformat(timespec="seconds"),),
        )

    first_batch = []
    second_batch = []
    for update_id in range(1000, 1150):
        update = private_message(update_id, 123456, f"Gastei R$ {update_id % 50 + 1} no mercado")
        update["message"]["date"] = int((started - timedelta(minutes=30)).timestamp())
        (first_batch if update_id < 1100 else second_batch).append(update)

    first_result = auth.persist_telegram_updates(
        9005, first_batch, poll_started_at=started, offline_threshold_seconds=120
    )
    second_result = auth.persist_telegram_updates(
        9005, second_batch, poll_started_at=started + timedelta(seconds=2), offline_threshold_seconds=120
    )
    assert first_result["inserted"] == 100
    assert second_result["inserted"] == 50
    assert auth.telegram_inbox_summary(9005)["queued"] == 150

    recovered_count = 0
    for _ in range(150):
        row = auth.claim_telegram_inbox_update(9005)
        assert row is not None
        recovered_count += int(row["recovered"])
        auth.complete_telegram_inbox_update(9005, row["update_id"])
    assert recovered_count == 150

    # The empty response marks the point at which the offline period is closed.
    auth.record_telegram_poll_success(9005)
    state = auth.get_telegram_poll_state(9005)
    assert state["last_success_at"] is not None


def test_telegram_inbox_claim_is_atomic_between_workers(tmp_path, monkeypatch):
    import threading
    from datetime import datetime, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    update = private_message(1201, 123456, "Gastei R$ 20 no almoço")
    update["message"]["date"] = int(datetime.now(timezone.utc).timestamp())
    auth.persist_telegram_updates(9006, [update], poll_started_at=datetime.now(timezone.utc))

    barrier = threading.Barrier(3)
    results = []
    lock = threading.Lock()

    def claim():
        barrier.wait()
        result = auth.claim_telegram_inbox_update(9006)
        with lock:
            results.append(result)

    workers = [threading.Thread(target=claim) for _ in range(2)]
    for worker in workers:
        worker.start()
    barrier.wait()
    for worker in workers:
        worker.join(timeout=10)

    assert sum(result is not None for result in results) == 1
    assert sum(result is None for result in results) == 1


def test_set_my_commands_failure_does_not_block_inbox_polling(tmp_path, monkeypatch):
    from app import auth
    from app.telegram_bot import TelegramAPIError

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    bot = TelegramBot(token="test-token")
    calls = []

    def fake_api_call(method, params=None, timeout=20):
        calls.append(method)
        if method == "getMe":
            return {"id": 99001, "username": "luca_test_bot"}
        if method == "setMyCommands":
            raise TelegramAPIError("menu unavailable")
        if method == "getUpdates":
            bot._stop_event.set()
            return []
        return True

    bot.api_call = fake_api_call
    bot._send_due_reminders = lambda: None
    bot._poll_loop()

    assert calls[:3] == ["getMe", "setMyCommands", "getUpdates"]


def test_telegram_inbox_wait_seconds_is_bounded_and_avoids_busy_loop(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()

    # Empty queue: use the short idle poll, not a tight zero-delay loop.
    idle = auth.telegram_inbox_wait_seconds(9910, idle_seconds=0.8)
    assert idle == 0.8

    future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(timespec="seconds")
    with auth.get_control_connection() as conn:
        conn.execute(
            "INSERT INTO telegram_inbox(bot_id,update_id,payload_json,status,recovered,received_at,next_attempt_at) "
            "VALUES(9910,1,'{}','queued',0,?,?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), future),
        )
    wait = auth.telegram_inbox_wait_seconds(9910, max_seconds=12)
    assert 0.1 <= wait <= 12


def test_malformed_poll_baseline_does_not_crash_or_mark_recovered(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    started = datetime.now(timezone.utc)
    with auth.get_control_connection() as conn:
        conn.execute(
            "INSERT INTO telegram_poll_state(bot_id,next_offset,last_success_at) VALUES(9911,0,'invalid-date')"
        )
    update = private_message(9912, 123456, "Gastei R$ 20 no mercado")
    update["message"]["date"] = int((started - timedelta(minutes=5)).timestamp())

    result = auth.persist_telegram_updates(9911, [update], poll_started_at=started)
    row = auth.claim_telegram_inbox_update(9911)
    assert result["inserted"] == 1
    assert row is not None
    assert row["recovered"] == 0


def test_financial_confirmation_preview_includes_edit_button(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((chat_id, text, reply_markup))

    bot._process_financial_text(123456, 123456, "Gastei R$ 50 no lanche pela conta da mãe no crédito")

    keyboard = sent[-1][2]["inline_keyboard"]
    assert keyboard[0][0]["callback_data"].startswith("confirm:")
    assert keyboard[0][1]["callback_data"].startswith("cancel:")
    assert keyboard[1][0]["text"] == "✏️ Editar"
    assert keyboard[1][0]["callback_data"].startswith("edit:")


def test_telegram_user_can_edit_amount_description_and_category_before_confirming(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.auth import user_db_path
    from app.database import database_path_context
    bot = TelegramBot(token="test-token")
    sent = []
    api_calls = []
    next_message_id = [100]

    def fake_send_text(chat_id, text, reply_markup=None):
        next_message_id[0] += 1
        sent.append((chat_id, text, reply_markup, next_message_id[0]))
        return {"message_id": next_message_id[0]}

    bot.send_text = fake_send_text
    bot.api_call = lambda method, params=None, timeout=20: api_calls.append((method, params, timeout))

    with database_path_context(user_db_path(user)):
        bot._process_financial_text(123456, 123456, "Gastei R$ 50 no lanche pela conta da mãe no crédito")
        with get_connection() as conn:
            pending = conn.execute(
                "SELECT id,payload_json FROM pending_actions WHERE channel_user_id=? ORDER BY id DESC LIMIT 1",
                ("telegram:123456",),
            ).fetchone()
            pending_id = int(pending["id"])

        bot._start_pending_edit(123456, 123456, pending_id, "amount")
        assert bot._consume_pending_edit_input(123456, 123456, "65,90") is True
        bot._start_pending_edit(123456, 123456, pending_id, "description")
        assert bot._consume_pending_edit_input(123456, 123456, "Almoço com colegas") is True

        with get_connection() as conn:
            category = conn.execute("SELECT id FROM categories WHERE name='Lazer'").fetchone()
            assert category
        bot._apply_pending_choice(123456, 123456, pending_id, "category", int(category["id"]))

        with get_connection() as conn:
            updated = conn.execute("SELECT * FROM pending_actions WHERE id=?", (pending_id,)).fetchone()
            payload = json.loads(updated["payload_json"])
            assert payload["amount"] == "65.90"
            assert payload["description"] == "Almoço com colegas"
            assert payload["category"] == "Lazer"
            assert updated["preview_message_id"] == sent[-1][3]

        # The newest message is a complete, updated preview with fresh buttons.
        latest_chat, latest_text, latest_keyboard, latest_message_id = sent[-1]
        assert latest_chat == 123456
        assert latest_message_id == updated["preview_message_id"]
        assert latest_text.startswith("✅ Dados atualizados. Confira antes de confirmar:")
        assert "Valor: R$ 65,90" in latest_text
        assert "Descrição: Almoço com colegas" in latest_text
        assert "Categoria: Lazer" in latest_text
        assert latest_keyboard["inline_keyboard"][0][0]["callback_data"] == f"confirm:{pending_id}"
        assert latest_keyboard["inline_keyboard"][0][1]["callback_data"] == f"cancel:{pending_id}"
        assert latest_keyboard["inline_keyboard"][1][0]["callback_data"] == f"edit:{pending_id}"
        # Previous preview keyboards are removed so an old card cannot be used.
        assert any(call[0] == "editMessageReplyMarkup" for call in api_calls)

        bot.confirm_pending(123456, 123456, pending_id)
        with get_connection() as conn:
            transaction = conn.execute("SELECT * FROM transactions").fetchone()
            assert transaction["amount_cents"] == 6590
            assert transaction["description"] == "Almoço com colegas"
            assert transaction["category"] == "Lazer"
            assert conn.execute("SELECT COUNT(*) FROM pending_actions WHERE id=?", (pending_id,)).fetchone()[0] == 0


def test_telegram_edit_account_and_payment_choices_update_payload(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.auth import user_db_path
    from app.database import database_path_context
    from app import main
    bot = TelegramBot(token="test-token")
    bot.send_text = lambda *args, **kwargs: None

    with database_path_context(user_db_path(user)):
        other_account = main.create_account(main.AccountCreate(name="Nubank", account_type="checking"))
        method = main.create_payment_method(main.PaymentMethodCreate(name="Vale-refeição", code="other"))
        bot._process_financial_text(123456, 123456, "Gastei R$ 30 no almoço pela conta da mãe no débito")
        with get_connection() as conn:
            pending = conn.execute(
                "SELECT id FROM pending_actions WHERE channel_user_id=? ORDER BY id DESC LIMIT 1",
                ("telegram:123456",),
            ).fetchone()
            pending_id = int(pending["id"])

        bot._apply_pending_choice(123456, 123456, pending_id, "account", int(other_account["id"]))
        bot._apply_pending_choice(123456, 123456, pending_id, "payment", int(method["id"]))
        with get_connection() as conn:
            payload = json.loads(conn.execute("SELECT payload_json FROM pending_actions WHERE id=?", (pending_id,)).fetchone()[0])
        assert payload["account_id"] == other_account["id"]
        assert payload["account_name"] == "Nubank"
        assert payload["payment_method"] == "other"
        assert payload["payment_method_id"] == method["id"]


def test_cancel_edit_keeps_financial_action_pending_without_saving(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.auth import user_db_path
    from app.database import database_path_context
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)

    with database_path_context(user_db_path(user)):
        bot._process_financial_text(123456, 123456, "Gastei R$ 45 no lanche pela conta da mãe")
        with get_connection() as conn:
            pending_id = int(conn.execute("SELECT id FROM pending_actions ORDER BY id DESC LIMIT 1").fetchone()[0])
        bot._start_pending_edit(123456, 123456, pending_id, "description")
        assert bot._consume_pending_edit_input(123456, 123456, "/cancelar_edicao") is True
        with get_connection() as conn:
            row = conn.execute("SELECT editing_field,payload_json FROM pending_actions WHERE id=?", (pending_id,)).fetchone()
            assert row["editing_field"] is None
            assert json.loads(row["payload_json"])["description"] != ""
            assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM pending_actions WHERE id=?", (pending_id,)).fetchone()[0] == 1


def test_startup_migrates_legacy_existing_user_database_pending_action_columns(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app import auth
    from app.auth import user_db_path
    from app.database import database_path_context

    with database_path_context(user_db_path(user)):
        with get_connection() as conn:
            conn.execute("DROP INDEX IF EXISTS idx_pending_actions_source_update")
            conn.execute("DROP TABLE pending_actions")
            conn.execute("""CREATE TABLE pending_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_user_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")

    result = auth.initialize_linked_user_databases()
    assert result["initialized"] == 1
    with database_path_context(user_db_path(user)):
        with get_connection() as conn:
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(pending_actions)")}
            assert {"source_update_id", "editing_field", "preview_chat_id", "preview_message_id"}.issubset(columns)
            indexes = {row["name"] for row in conn.execute("PRAGMA index_list(pending_actions)")}
            assert "idx_pending_actions_source_update" in indexes


def test_telegram_edit_callback_opens_field_menu_for_authorized_profile(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.auth import user_db_path
    from app.database import database_path_context
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((chat_id, text, reply_markup))
    bot.api_call = lambda method, params=None, timeout=20: {"ok": True}

    with database_path_context(user_db_path(user)):
        bot._process_financial_text(123456, 123456, "Gastei R$ 20 no café pela conta da mãe")
        with get_connection() as conn:
            pending_id = int(conn.execute("SELECT id FROM pending_actions ORDER BY id DESC LIMIT 1").fetchone()[0])

    callback = {
        "id": "callback-edit-1",
        "from": {"id": 123456},
        "message": {"message_id": 555, "chat": {"id": 123456, "type": "private"}},
        "data": f"edit:{pending_id}",
    }
    bot._handle_callback(callback)
    assert sent[-1][1].startswith("✏️ Editar lançamento")
    callbacks = [button["callback_data"] for row in sent[-1][2]["inline_keyboard"] for button in row]
    assert f"editfield:{pending_id}:amount" in callbacks
    assert f"editfield:{pending_id}:category" in callbacks
    assert f"editfield:{pending_id}:payment" in callbacks


def test_edit_installments_rejects_non_credit_or_income_actions(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.auth import user_db_path
    from app.database import database_path_context
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)

    with database_path_context(user_db_path(user)):
        bot._process_financial_text(123456, 123456, "Depositei R$ 100 na conta mãe")
        with get_connection() as conn:
            pending_id = int(conn.execute("SELECT id FROM pending_actions ORDER BY id DESC LIMIT 1").fetchone()[0])
        bot._start_pending_edit(123456, 123456, pending_id, "installments")
        bot._consume_pending_edit_input(123456, 123456, "3")
        with get_connection() as conn:
            payload = json.loads(conn.execute("SELECT payload_json FROM pending_actions WHERE id=?", (pending_id,)).fetchone()[0])
        assert payload.get("installments_total", 1) == 1
        assert any("parcelamento" in item.casefold() for item in sent)


def test_inbox_uses_separate_audio_and_text_workers_and_text_does_not_wait_for_audio(tmp_path, monkeypatch):
    from datetime import datetime, timezone, timedelta
    from app import auth

    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(tmp_path / "control.db"))
    auth.init_auth_db()
    audio = private_message(3001, 123456, "")
    audio["message"].pop("text", None)
    audio["message"]["voice"] = {"file_id": "voice-1", "file_unique_id": "unique-1"}
    text = private_message(3002, 123456, "cachorro quente 50 reais")
    auth.persist_telegram_updates(
        99001, [audio, text], poll_started_at=datetime.now(timezone.utc)
    )

    with auth.get_control_connection() as conn:
        kinds = {
            int(row["update_id"]): row["worker_kind"]
            for row in conn.execute(
                "SELECT update_id,worker_kind FROM telegram_inbox WHERE bot_id=99001"
            )
        }
        assert kinds == {3001: "audio", 3002: "general"}
        future = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(timespec="seconds")
        conn.execute(
            "UPDATE telegram_inbox SET next_attempt_at=? WHERE bot_id=99001 AND update_id=3001",
            (future,),
        )

    # The delayed audio retry is skipped; a later text update is still processed.
    text_row = auth.claim_telegram_inbox_update(99001, worker_kind="general")
    assert text_row and text_row["update_id"] == 3002
    assert auth.claim_telegram_inbox_update(99001, worker_kind="audio") is None


def test_inbox_schema_backfills_legacy_audio_rows_when_worker_kind_is_added(tmp_path, monkeypatch):
    import json
    import sqlite3
    from datetime import datetime, timezone
    from app import auth

    control = tmp_path / "legacy-control.db"
    monkeypatch.setenv("LUCA_CONTROL_DATABASE_PATH", str(control))
    with sqlite3.connect(control) as conn:
        conn.execute("""CREATE TABLE telegram_inbox (
            bot_id INTEGER NOT NULL, update_id INTEGER NOT NULL, payload_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', recovered INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0, received_at TEXT NOT NULL,
            next_attempt_at TEXT, lease_until TEXT, processed_at TEXT, last_error TEXT,
            PRIMARY KEY(bot_id,update_id)
        )""")
        update = private_message(5001, 123456, "")
        update["message"].pop("text", None)
        update["message"]["voice"] = {"file_id": "voice-legacy"}
        conn.execute(
            "INSERT INTO telegram_inbox(bot_id,update_id,payload_json,received_at) VALUES(?,?,?,?)",
            (99002, 5001, json.dumps(update), datetime.now(timezone.utc).isoformat()),
        )
    auth.init_auth_db()
    with auth.get_control_connection() as conn:
        row = conn.execute(
            "SELECT worker_kind FROM telegram_inbox WHERE bot_id=99002 AND update_id=5001"
        ).fetchone()
    assert row["worker_kind"] == "audio"


def test_telegram_message_self_heals_legacy_pending_actions_schema(tmp_path, monkeypatch):
    from app import auth
    from app.auth import user_db_path
    from app.database import database_path_context

    _, user = prepare_database(tmp_path, monkeypatch)
    with database_path_context(user_db_path(user)):
        with get_connection() as conn:
            conn.execute("DROP INDEX IF EXISTS idx_pending_actions_source_update")
            conn.execute("DROP TABLE pending_actions")
            conn.execute("""CREATE TABLE pending_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_user_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")

    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup)) or {"message_id": 10}
    update = private_message(6001, 123456, "Gastei R$ 50 no almoço pela Conta da mãe")
    assert bot.handle_update(update, from_inbox=True) is True
    assert sent and sent[-1][1] is not None
    with database_path_context(user_db_path(user)):
        with get_connection() as conn:
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(pending_actions)")}
            assert "source_update_id" in columns
            pending = conn.execute("SELECT source_update_id FROM pending_actions").fetchone()
            assert pending["source_update_id"] == 6001


def test_getfile_uses_legacy_30_second_timeout_and_is_retried_by_durable_inbox(monkeypatch):
    import httpx
    from app.telegram_bot import TelegramAPIError

    seen_timeouts = []
    def handler(request):
        seen_timeouts.append(request.extensions.get("timeout", {}))
        raise httpx.ReadTimeout("simulated timeout")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    bot = TelegramBot(token="test-token")
    monkeypatch.setattr(bot, "_get_audio_http_client", lambda: client)
    try:
        try:
            bot._get_file_path("voice-id")
        except TelegramAPIError as exc:
            assert exc.retryable is True
        else:
            raise AssertionError("getFile timeout should be retryable by the durable inbox")
        assert len(seen_timeouts) == 3
        assert all(item["read"] == 30 for item in seen_timeouts)
    finally:
        client.close()


def test_getfile_uses_dedicated_audio_pool_not_long_polling_pool(monkeypatch):
    import httpx
    from app.telegram_bot import TelegramBot

    api_calls = []
    audio_calls = []
    api_client = httpx.Client(transport=httpx.MockTransport(
        lambda request: api_calls.append(request.url.path) or httpx.Response(200, json={"ok": True, "result": {"ignored": True}})
    ))
    audio_client = httpx.Client(transport=httpx.MockTransport(
        lambda request: audio_calls.append(request.url.path) or httpx.Response(
            200, json={"ok": True, "result": {"file_path": "voice/test.oga", "file_size": 128}}
        )
    ))
    bot = TelegramBot(token="test-token")
    monkeypatch.setattr(bot, "_get_http_client", lambda: api_client)
    monkeypatch.setattr(bot, "_get_audio_http_client", lambda: audio_client)
    try:
        path, size = bot._get_file_path("voice-id")
        assert path == "voice/test.oga"
        assert size == 128
        assert audio_calls == ["/bottest-token/getFile"]
        assert api_calls == []
    finally:
        api_client.close()
        audio_client.close()


def test_telegram_edit_amount_via_real_update_sends_visible_ack_and_does_not_save(tmp_path, monkeypatch):
    """A text reply after selecting Edit > Amount updates the pending payload and is acknowledged."""
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.auth import user_db_path
    from app.database import database_path_context

    bot = TelegramBot(token="test-token")
    sent = []
    api_calls = []
    message_ids = [9000]

    def fake_send_text(chat_id, text, reply_markup=None):
        message_ids[0] += 1
        sent.append((text, reply_markup, message_ids[0]))
        return {"message_id": message_ids[0]}

    bot.send_text = fake_send_text
    bot.api_call = lambda method, params=None, timeout=20: api_calls.append((method, params)) or {"ok": True}

    with database_path_context(user_db_path(user)):
        bot.handle_update(private_message(7100, 123456, "Gastei R$ 50 no cachorro quente no crédito"))
        with get_connection() as conn:
            pending_id = int(conn.execute(
                "SELECT id FROM pending_actions WHERE channel_user_id=? ORDER BY id DESC LIMIT 1",
                ("telegram:123456",),
            ).fetchone()[0])

        callback = {
            "update_id": 7101,
            "callback_query": {
                "id": "edit-amount-7101",
                "from": {"id": 123456},
                "message": {"message_id": 9001, "chat": {"id": 123456, "type": "private"}},
                "data": f"editfield:{pending_id}:amount",
            },
        }
        bot.handle_update(callback)
        with get_connection() as conn:
            editing = conn.execute("SELECT editing_field FROM pending_actions WHERE id=?", (pending_id,)).fetchone()
            assert editing["editing_field"] == "amount"

        bot.handle_update(private_message(7102, 123456, "500"))
        with get_connection() as conn:
            row = conn.execute(
                "SELECT payload_json,editing_field FROM pending_actions WHERE id=?", (pending_id,)
            ).fetchone()
            payload = json.loads(row["payload_json"])
            assert payload["amount"] == "500.00"
            assert row["editing_field"] is None
            assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0

    # A fresh full card is sent after the edit prompt; it is the newest message.
    assert sent[-1][0].startswith("✅ Dados atualizados. Confira antes de confirmar:")
    assert "Valor: R$ 500,00" in sent[-1][0]
    assert "Confirme para salvar" in sent[-1][0]
    assert sent[-1][1]["inline_keyboard"][0][0]["callback_data"] == f"confirm:{pending_id}"
    assert any(method == "editMessageReplyMarkup" for method, _ in api_calls)



def test_editing_amount_sends_a_new_full_preview_below_the_prompt(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    from app.auth import user_db_path
    from app.database import database_path_context

    bot = TelegramBot(token="test-token")
    sent = []
    api_calls = []
    counter = [500]

    def fake_send_text(chat_id, text, reply_markup=None):
        counter[0] += 1
        result = {"message_id": counter[0]}
        sent.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup, **result})
        return result

    bot.send_text = fake_send_text
    bot.api_call = lambda method, params=None, timeout=20: api_calls.append((method, params, timeout))

    with database_path_context(user_db_path(user)):
        bot._process_financial_text(123456, 123456, "Gastei R$ 50 no lanche pela conta da mãe no crédito")
        with get_connection() as conn:
            pending_id = int(conn.execute("SELECT id FROM pending_actions ORDER BY id DESC LIMIT 1").fetchone()[0])

        original_preview_id = sent[-1]["message_id"]
        bot._start_pending_edit(123456, 123456, pending_id, "amount")
        assert sent[-1]["text"].startswith("Envie o novo valor")
        edit_prompt_id = sent[-1]["message_id"]

        assert bot._consume_pending_edit_input(123456, 123456, "500") is True

        with get_connection() as conn:
            pending = conn.execute("SELECT * FROM pending_actions WHERE id=?", (pending_id,)).fetchone()
            payload = json.loads(pending["payload_json"])

        latest = sent[-1]
        assert latest["message_id"] != original_preview_id
        assert latest["message_id"] != edit_prompt_id
        assert latest["text"].startswith("✅ Dados atualizados. Confira antes de confirmar:")
        assert "Valor: R$ 500,00" in latest["text"]
        assert latest["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"confirm:{pending_id}"
        assert pending["preview_message_id"] == latest["message_id"]
        assert payload["amount"] == "500.00"
        assert any(
            method == "editMessageReplyMarkup" and params["message_id"] == original_preview_id
            for method, params, _ in api_calls
        )
        with get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


def test_telegram_profile_photo_uploads_once_and_skips_when_unchanged(tmp_path, monkeypatch):
    from types import SimpleNamespace

    avatar = tmp_path / "luca-avatar.jpg"
    avatar.write_bytes(b"fake-jpeg-bytes")
    marker = tmp_path / "telegram-profile-photo.sha256"
    bot = TelegramBot(
        token="test-token",
        profile_photo_enabled=True,
        profile_photo_path=avatar,
    )
    bot._bot_id = 9001
    bot._me = {"username": "luca_test_bot"}
    monkeypatch.setattr(bot, "_profile_photo_marker_path", lambda: marker)

    class FakeClient:
        def __init__(self):
            self.calls = []

        def post(self, url, *, data, files, timeout):
            self.calls.append((url, data, files, timeout))
            return SimpleNamespace(
                status_code=200,
                is_error=False,
                json=lambda: {"ok": True, "result": True},
            )

    client = FakeClient()
    monkeypatch.setattr(bot, "_get_http_client", lambda: client)

    assert bot._sync_bot_profile_photo() is True
    assert len(client.calls) == 1
    url, data, files, timeout = client.calls[0]
    assert url.endswith("/setMyProfilePhoto")
    profile_photo = json.loads(data["photo"])
    assert profile_photo == {"type": "static", "photo": "attach://luca_profile_photo"}
    assert files["luca_profile_photo"][1] == b"fake-jpeg-bytes"
    assert "9001:" in marker.read_text(encoding="utf-8")

    assert bot._sync_bot_profile_photo() is False
    assert len(client.calls) == 1


def test_telegram_profile_photo_upload_repeats_when_asset_changes(tmp_path, monkeypatch):
    from types import SimpleNamespace

    avatar = tmp_path / "luca-avatar.jpg"
    avatar.write_bytes(b"first-image")
    marker = tmp_path / "telegram-profile-photo.sha256"
    bot = TelegramBot(token="test-token", profile_photo_path=avatar)
    bot._bot_id = 9002
    monkeypatch.setattr(bot, "_profile_photo_marker_path", lambda: marker)

    class FakeClient:
        calls = 0

        def post(self, *args, **kwargs):
            self.calls += 1
            return SimpleNamespace(status_code=200, is_error=False, json=lambda: {"ok": True, "result": True})

    client = FakeClient()
    monkeypatch.setattr(bot, "_get_http_client", lambda: client)
    assert bot._sync_bot_profile_photo() is True
    avatar.write_bytes(b"second-image")
    assert bot._sync_bot_profile_photo() is True
    assert client.calls == 2


def test_telegram_profile_photo_failure_does_not_write_marker(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import pytest
    from app.telegram_bot import TelegramAPIError

    avatar = tmp_path / "luca-avatar.jpg"
    avatar.write_bytes(b"fake-jpeg-bytes")
    marker = tmp_path / "telegram-profile-photo.sha256"
    bot = TelegramBot(token="test-token", profile_photo_path=avatar)
    bot._bot_id = 9003
    monkeypatch.setattr(bot, "_profile_photo_marker_path", lambda: marker)
    monkeypatch.setattr(
        bot,
        "_get_http_client",
        lambda: SimpleNamespace(post=lambda *args, **kwargs: SimpleNamespace(
            status_code=400, is_error=True, json=lambda: {"ok": False, "description": "Bad Request: unsupported photo"}
        )),
    )

    with pytest.raises(TelegramAPIError, match="setMyProfilePhoto"):
        bot._sync_bot_profile_photo()
    assert not marker.exists()


def test_telegram_profile_photo_can_be_disabled(tmp_path, monkeypatch):
    bot = TelegramBot(
        token="test-token",
        profile_photo_enabled=False,
        profile_photo_path=tmp_path / "does-not-matter.jpg",
    )
    bot._bot_id = 9004
    assert bot._sync_bot_profile_photo() is False


def test_telegram_profile_photo_settings_default_enabled_and_can_be_disabled(monkeypatch):
    from app.telegram_bot import telegram_settings

    monkeypatch.delenv("TELEGRAM_PROFILE_PHOTO_ENABLED", raising=False)
    monkeypatch.delenv("TELEGRAM_PROFILE_PHOTO_PATH", raising=False)
    cfg = telegram_settings()
    assert cfg["profile_photo_enabled"] is True
    assert cfg["profile_photo_path"] == "branding/luca-telegram-avatar.jpg"

    monkeypatch.setenv("TELEGRAM_PROFILE_PHOTO_ENABLED", "0")
    assert telegram_settings()["profile_photo_enabled"] is False


def test_telegram_preview_uses_personal_merchant_category_history(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    with get_connection() as conn:
        conn.execute("INSERT INTO categories(name) VALUES('Delivery')")
        conn.execute(
            """INSERT INTO transactions(account_id,kind,amount_cents,description,category,payment_method,occurred_at)
               VALUES(?,?,?,?,?,?,?)""",
            (account_id, "expense", 1890, "iFood", "Delivery", "credit", "2026-10-20T12:00:00"),
        )
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))

    bot._process_financial_text(123456, 123456, "Gastei R$ 8,89 no iFood delivery no crédito")

    assert sent
    assert "Categoria: Delivery" in sent[-1][0]
    assert "Sugestão baseada em 1 lançamento semelhante" in sent[-1][0]
    assert sent[-1][1]["inline_keyboard"][0][0]["text"] == "✅ Confirmar"


def test_telegram_manual_category_correction_is_remembered_for_future_messages(tmp_path, monkeypatch):
    account_id, user = prepare_database(tmp_path, monkeypatch)
    with get_connection() as conn:
        cursor = conn.execute("INSERT INTO categories(name) VALUES('Delivery')")
        delivery_id = int(cursor.lastrowid)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    bot._process_financial_text(123456, 123456, "Gastei R$ 8,89 no iFood delivery na conta da mãe no crédito")
    with get_connection() as conn:
        pending = conn.execute(
            "SELECT id FROM pending_actions WHERE channel_user_id='telegram:123456' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert pending
    pending_id = int(pending["id"])

    bot._apply_pending_choice(123456, 123456, pending_id, "category", delivery_id)
    bot.confirm_pending(123456, 123456, pending_id)

    with get_connection() as conn:
        preference = conn.execute(
            "SELECT category FROM merchant_category_preferences WHERE merchant_key='ifood'"
        ).fetchone()
    assert preference and preference["category"] == "Delivery"

    bot._process_financial_text(123456, 123456, "Gastei R$ 12,50 no iFood no crédito")
    assert "Categoria: Delivery" in sent[-1][0]
    assert "Categoria aprendida de uma correção sua anterior" in sent[-1][0]


def test_telegram_friend_entry_wizard_creates_receivable_with_confirmation(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    bot.api_call = lambda method, params=None, timeout=20: True

    bot.handle_update(private_message(700, 123456, "/novoacerto"))
    assert "Qual situação" in sent[-1][0]
    assert sent[-1][1]["inline_keyboard"][0][0]["callback_data"] == "friendwizard:receivable"
    assert sent[-1][1]["inline_keyboard"][0][1]["callback_data"] == "friendwizard:payable"

    callback = {
        "update_id": 701,
        "callback_query": {
            "id": "friend-direction-1",
            "from": {"id": 123456},
            "message": {"chat": {"id": 123456, "type": "private"}},
            "data": "friendwizard:receivable",
        },
    }
    bot.handle_update(callback)
    assert "Qual é o nome da pessoa?" in sent[-1][0]

    bot.handle_update(private_message(702, 123456, "Rafael Lima"))
    assert "Qual é o valor e o motivo" in sent[-1][0]

    bot.handle_update(private_message(703, 123456, "R$ 85,50 do jantar vence em 20/11/2026 me lembre em 19/11/2026"))
    assert "Novo compromisso · A receber" in sent[-1][0]
    assert "Pessoa: Rafael Lima" in sent[-1][0]
    assert "Valor: R$ 85,50" in sent[-1][0]
    assert sent[-1][1]["inline_keyboard"][0][0]["callback_data"].startswith("confirm:")

    with get_connection() as conn:
        pending = conn.execute("SELECT id,payload_json FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        payload = json.loads(pending["payload_json"])
        assert payload["action_type"] == "friend_entry_create"
        assert payload["data"]["direction"] == "receivable"
        assert payload["data"]["person_name"] == "Rafael Lima"
        assert payload["data"]["description"] == "jantar"
        assert payload["data"]["amount"] == "85.50"
        assert payload["data"]["due_date"] == "2026-11-20"
        assert payload["data"]["remind_on"] == "2026-11-19"
        assert conn.execute("SELECT COUNT(*) FROM telegram_wizard_states").fetchone()[0] == 0

    bot.confirm_pending(123456, 123456, int(pending["id"]))
    with get_connection() as conn:
        row = conn.execute("SELECT f.name,e.direction,e.description,e.amount_cents FROM friend_entries e JOIN friends f ON f.id=e.friend_id").fetchone()
        assert tuple(row) == ("Rafael Lima", "receivable", "jantar", 8550)
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0
    assert "Compromisso cadastrado" in sent[-1][0]


def test_telegram_friend_entry_wizard_creates_payable_and_can_cancel(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    bot.api_call = lambda method, params=None, timeout=20: True

    bot.handle_update(private_message(710, 123456, "/novoacerto pagar"))
    assert "Novo acerto a pagar" in sent[-1][0]
    bot.handle_update(private_message(711, 123456, "Minha mãe"))
    bot.handle_update(private_message(712, 123456, "R$ 120,00 da conta de internet"))
    assert "Novo compromisso · A pagar" in sent[-1][0]

    with get_connection() as conn:
        pending = conn.execute("SELECT id,payload_json FROM pending_actions WHERE channel_user_id='telegram:123456'").fetchone()
        payload = json.loads(pending["payload_json"])
        assert payload["data"]["direction"] == "payable"
        assert payload["data"]["person_name"] == "Minha mãe"
        assert payload["data"]["description"] == "conta de internet"
    bot.confirm_pending(123456, 123456, int(pending["id"]))
    with get_connection() as conn:
        row = conn.execute("SELECT direction,amount_cents FROM friend_entries").fetchone()
        assert tuple(row) == ("payable", 12000)

    bot.handle_update(private_message(713, 123456, "/novoacerto"))
    bot.handle_update(private_message(714, 123456, "/cancelar"))
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM telegram_wizard_states").fetchone()[0] == 0
    assert "cancelado" in sent[-1][0].casefold()


def test_telegram_friends_command_offers_creation_buttons(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    bot.handle_update(private_message(720, 123456, "/devendo"))
    assert sent[-1][1]["inline_keyboard"][0][0]["callback_data"] == "friendwizard:receivable"
    assert sent[-1][1]["inline_keyboard"][0][1]["callback_data"] == "friendwizard:payable"


def test_telegram_friend_wizard_expiry_does_not_turn_followup_into_expense(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    from app.database import get_connection
    prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO telegram_wizard_states(channel_user_id,wizard_type,step,payload_json,expires_at) VALUES(?,?,?,?,?)",
            ("telegram:123456", "friend_entry", "details", json.dumps({"direction": "receivable", "person_name": "Rafael"}),
             (datetime.now() - timedelta(minutes=1)).isoformat()),
        )
    bot.handle_update(private_message(730, 123456, "R$ 80,00 do jantar"))
    assert "expirou" in sent[-1].casefold()
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM friend_entries").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM telegram_wizard_states").fetchone()[0] == 0


def test_telegram_friend_wizard_rejects_invalid_due_date_without_creating_pending_action(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append(text)
    bot.handle_update(private_message(740, 123456, "/novoacerto receber"))
    bot.handle_update(private_message(741, 123456, "Rafael"))
    bot.handle_update(private_message(742, 123456, "R$ 80 do jantar vence em 31/02/2026"))
    assert "data parece inválida" in sent[-1].casefold()
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pending_actions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM friend_entries").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM telegram_wizard_states").fetchone()[0] == 1


def test_telegram_devendo_lists_open_friend_commitments(tmp_path, monkeypatch):
    from decimal import Decimal
    from app import main
    prepare_database(tmp_path, monkeypatch)
    main.create_friend_entry(main.FriendEntryCreate(
        person_name="Marina", direction="receivable", description="ingresso", amount=Decimal("125.50"), due_date="2026-11-20"
    ))
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))
    bot.handle_update(private_message(750, 123456, "/devendo"))
    assert "A receber de Marina — ingresso: R$ 125,50" in sent[-1][0]
    assert "vence 20/11/2026" in sent[-1][0]
    assert sent[-1][1]["inline_keyboard"][0][0]["callback_data"] == "friendwizard:receivable"


def test_telegram_supports_short_friend_debt_phrases_with_value_before_or_after_person(tmp_path, monkeypatch):
    """Natural short forms should create the same confirmed friend-entry action."""
    from app.auth import user_db_path
    from app.database import database_path_context

    account_id, user = prepare_database(tmp_path, monkeypatch)
    bot = TelegramBot(token="test-token")
    sent = []
    bot.send_text = lambda chat_id, text, reply_markup=None: sent.append((text, reply_markup))

    cases = [
        ("Cobrar R$ 80 do João pelo jantar", "receivable", "João", "jantar", "80"),
        ("João me devendo R$ 80 do jantar", "receivable", "João", "jantar", "80"),
        ("João me devendo R$ 80", "receivable", "João", "Acerto entre amigos", "80"),
        ("Cobrar R$ 80 João", "receivable", "João", "Acerto entre amigos", "80"),
        ("Pagar R$ 50 para João pela pizza", "payable", "João", "pizza", "50"),
        ("Pagar R$ 50 para João", "payable", "João", "Acerto entre amigos", "50"),
        ("Cobrar 80 João", "receivable", "João", "Acerto entre amigos", "80"),
    ]

    with database_path_context(user_db_path(user)):
        for index, (message, direction, person, description, amount) in enumerate(cases, start=1):
            bot._process_financial_text(123456, 123456, message)
            assert sent[-1][1] and "Confirme para salvar" in sent[-1][0], message
            with get_connection() as conn:
                pending = conn.execute(
                    "SELECT id,payload_json FROM pending_actions WHERE channel_user_id='telegram:123456' ORDER BY id DESC LIMIT 1"
                ).fetchone()
                assert pending, message
                payload = json.loads(pending["payload_json"])
                assert payload["action_type"] == "friend_entry_create", message
                data = payload["data"]
                assert data["direction"] == direction, message
                assert data["person_name"] == person, message
                assert data["description"] == description, message
                assert data["amount"] == amount, message
                conn.execute("DELETE FROM pending_actions WHERE id=?", (pending["id"],))


def test_telegram_help_shows_short_friend_debt_examples():
    help_text = TelegramBot.help_text()
    assert "Cobrar R$ 80 João" in help_text
    assert "João me devendo R$ 80" in help_text
    assert "Pagar R$ 50 para João" in help_text
