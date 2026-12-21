from __future__ import annotations

import os
import sqlite3
from contextvars import ContextVar, Token
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "luca.db"
LEGACY_DB_PATH = PROJECT_ROOT / "data" / "pierre.db"
CONTROL_DB_PATH = PROJECT_ROOT / "data" / "luca-users.db"

DEFAULT_CATEGORIES = (
    "Alimentação", "Mercado", "Transporte", "Moradia", "Saúde",
    "Cuidados pessoais", "Lazer", "Esportes", "Assinaturas", "Educação",
    "Compras", "Pets", "Viagem", "Veículo", "Serviços", "Impostos e taxas",
    "Tarifas e encargos", "Dívidas e financiamentos", "Seguros", "Salário",
    "Freelance", "Vendas", "Reembolsos", "Benefícios", "Rendimentos",
    "Presentes e doações", "Investimentos", "Outros",
)

def ensure_categories_table(conn: sqlite3.Connection) -> None:
    """Create/migrate the personal category catalog and seed legacy defaults."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    for name in DEFAULT_CATEGORIES:
        conn.execute("INSERT OR IGNORE INTO categories(name) VALUES(?)", (name,))

def get_control_db_path() -> Path:
    return Path(os.getenv("LUCA_CONTROL_DATABASE_PATH", str(CONTROL_DB_PATH))).expanduser().resolve()

_ACTIVE_DATABASE: ContextVar[Path | None] = ContextVar("luca_active_database", default=None)


def set_database_path(path: Path):
    return _ACTIVE_DATABASE.set(Path(path).expanduser().resolve())


def reset_database_path(token: Token):
    _ACTIVE_DATABASE.reset(token)


@contextmanager
def database_path_context(path: Path):
    token = set_database_path(path)
    try:
        yield
    finally:
        reset_database_path(token)


@contextmanager
def get_control_connection() -> Iterator[sqlite3.Connection]:
    control_path = get_control_db_path()
    control_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(control_path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 20000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_db_path() -> Path:
    active = _ACTIVE_DATABASE.get()
    if active is not None:
        return active
    configured = os.getenv("LUCA_DATABASE_PATH") or os.getenv("PIERRE_DATABASE_PATH")
    if configured:
        return Path(configured).expanduser().resolve()
    # Keep using an existing Pierre database when upgrading an earlier local copy.
    if not DEFAULT_DB_PATH.exists() and LEGACY_DB_PATH.exists():
        return LEGACY_DB_PATH
    return DEFAULT_DB_PATH


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 20000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, definition in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")



def ensure_pending_actions_schema(conn: sqlite3.Connection) -> None:
    """Ensure the Telegram confirmation table has every column used by current code.

    This is deliberately safe to run repeatedly. It protects long-lived profiles
    that may have missed an earlier startup migration or were restored from backup.
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS pending_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_user_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    _ensure_columns(conn, "pending_actions", {
        "source_update_id": "INTEGER",
        "editing_field": "TEXT",
        "preview_chat_id": "INTEGER",
        "preview_message_id": "INTEGER",
    })
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_pending_actions_source_update "
        "ON pending_actions(channel_user_id, source_update_id) "
        "WHERE source_update_id IS NOT NULL"
    )

def ensure_telegram_wizard_schema(conn: sqlite3.Connection) -> None:
    """Create the isolated Telegram wizard state table for restored legacy profiles."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS telegram_wizard_states (
            channel_user_id TEXT PRIMARY KEY,
            wizard_type TEXT NOT NULL,
            step TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            expires_at TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                account_type TEXT NOT NULL CHECK (account_type IN ('checking','savings','wallet','investment','credit_card','other')),
                initial_balance_cents INTEGER NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'BRL',
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL REFERENCES accounts(id),
                kind TEXT NOT NULL CHECK (kind IN ('income','expense')),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                description TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Outros',
                payment_method TEXT NOT NULL CHECK (payment_method IN ('debit','credit','pix','cash','boleto','transfer','other')),
                occurred_at TEXT NOT NULL,
                notes TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS transfers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_account_id INTEGER NOT NULL REFERENCES accounts(id),
                to_account_id INTEGER NOT NULL REFERENCES accounts(id),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                description TEXT NOT NULL DEFAULT 'Transferência entre contas',
                occurred_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (from_account_id <> to_account_id)
            );

            CREATE TABLE IF NOT EXISTS budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL COLLATE NOCASE,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(category, year, month)
            );

            CREATE TABLE IF NOT EXISTS goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                target_cents INTEGER NOT NULL CHECK (target_cents > 0),
                current_cents INTEGER NOT NULL DEFAULT 0 CHECK (current_cents >= 0),
                target_date TEXT,
                notes TEXT,
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS goal_movements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK (kind IN ('contribution','withdrawal')),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                description TEXT,
                occurred_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS recurring_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL REFERENCES accounts(id),
                kind TEXT NOT NULL CHECK (kind IN ('income','expense')),
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                description TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Outros',
                payment_method TEXT NOT NULL,
                frequency TEXT NOT NULL CHECK (frequency IN ('weekly','monthly','yearly')),
                next_due_date TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            -- Unique occurrence ledger: background generation and manual retry
            -- can never create the same due occurrence twice.
            CREATE TABLE IF NOT EXISTS recurring_occurrences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id INTEGER NOT NULL REFERENCES recurring_rules(id) ON DELETE CASCADE,
                due_date TEXT NOT NULL,
                transaction_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(rule_id, due_date)
            );

            CREATE TABLE IF NOT EXISTS transaction_splits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transaction_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
                description TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Outros',
                amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS monthly_reviews (
                period TEXT PRIMARY KEY,
                checks_json TEXT NOT NULL DEFAULT '{}',
                notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS csv_import_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                source_hash TEXT NOT NULL,
                file_name TEXT,
                imported_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(account_id, source_hash)
            );

            -- Bank statement lines the user grouped with a Luca entry in the CSV comparison.
            CREATE TABLE IF NOT EXISTS reconciliation_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                transaction_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
                bank_key TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(account_id, bank_key)
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS payment_methods (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                code TEXT NOT NULL DEFAULT 'other',
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
                is_system INTEGER NOT NULL DEFAULT 0 CHECK(is_system IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS merchant_category_preferences (
                merchant_key TEXT PRIMARY KEY,
                example_description TEXT NOT NULL,
                category TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS credit_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                credit_account_id INTEGER NOT NULL REFERENCES accounts(id),
                from_account_id INTEGER NOT NULL REFERENCES accounts(id),
                amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
                occurred_at TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT 'Pagamento de crédito',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            -- Private ledger for money owed between the user and other people.
            -- Kept separate from account transactions to avoid double-counting cash flow.
            CREATE TABLE IF NOT EXISTS friends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                notes TEXT,
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS friend_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                friend_id INTEGER NOT NULL REFERENCES friends(id),
                direction TEXT NOT NULL CHECK (direction IN ('receivable','payable')),
                description TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                due_date TEXT,
                remind_on TEXT,
                reminder_enabled INTEGER NOT NULL DEFAULT 1 CHECK (reminder_enabled IN (0,1)),
                last_reminded_on TEXT,
                notes TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS friend_settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_id INTEGER NOT NULL REFERENCES friend_entries(id) ON DELETE CASCADE,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                settled_at TEXT NOT NULL,
                description TEXT,
                transaction_id INTEGER REFERENCES transactions(id) ON DELETE RESTRICT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS pending_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_user_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS processed_webhook_messages (
                message_id TEXT PRIMARY KEY,
                processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            -- Idempotency ledger for automatic recovery of clear offline Telegram text entries.
            CREATE TABLE IF NOT EXISTS telegram_applied_updates (
                bot_id INTEGER NOT NULL,
                update_id INTEGER NOT NULL,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(bot_id, update_id)
            );

            -- Short-lived, per-profile conversation state for Telegram guided flows.
            CREATE TABLE IF NOT EXISTS telegram_wizard_states (
                channel_user_id TEXT PRIMARY KEY,
                wizard_type TEXT NOT NULL,
                step TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                expires_at TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_transactions_occurred_at ON transactions(occurred_at);
            CREATE INDEX IF NOT EXISTS idx_transactions_account_id ON transactions(account_id);
            CREATE INDEX IF NOT EXISTS idx_transactions_category ON transactions(category);
            CREATE INDEX IF NOT EXISTS idx_transfers_from_account ON transfers(from_account_id);
            CREATE INDEX IF NOT EXISTS idx_transfers_to_account ON transfers(to_account_id);
            CREATE INDEX IF NOT EXISTS idx_goal_movements_goal ON goal_movements(goal_id);
            CREATE INDEX IF NOT EXISTS idx_friend_entries_friend ON friend_entries(friend_id);
            CREATE INDEX IF NOT EXISTS idx_friend_entries_reminder ON friend_entries(reminder_enabled,remind_on,last_reminded_on);
            CREATE INDEX IF NOT EXISTS idx_friend_settlements_entry ON friend_settlements(entry_id);
            """
        )
        # Migrations from Pierre v0.1, retaining its existing data.
        _ensure_columns(conn, "accounts", {
            "credit_limit_cents": "INTEGER NOT NULL DEFAULT 0",
            "closing_day": "INTEGER",
            "due_day": "INTEGER",
            "is_default": "INTEGER NOT NULL DEFAULT 0",
            # Payment method suggested when this account is chosen (NULL = profile default).
            "default_payment_method_id": "INTEGER REFERENCES payment_methods(id)",
        })
        _ensure_columns(conn, "transactions", {
            "installment_group_id": "TEXT",
            "installment_number": "INTEGER NOT NULL DEFAULT 1",
            "installments_total": "INTEGER NOT NULL DEFAULT 1",
            "is_opening_balance": "INTEGER NOT NULL DEFAULT 0",
        })
        # Link each new friend settlement to exactly one account transaction.
        # Existing settlements stay unlinked: their historical account is unknown.
        _ensure_columns(conn, "friend_settlements", {
            "transaction_id": "INTEGER REFERENCES transactions(id) ON DELETE RESTRICT",
        })
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_friend_settlements_transaction "
            "ON friend_settlements(transaction_id) WHERE transaction_id IS NOT NULL"
        )
        # The former manually-entered "Fatura atual" is an opening liability,
        # not a new consumption expense. Classify this exact legacy pattern once.
        conn.execute(
            """UPDATE transactions SET is_opening_balance=1
               WHERE is_opening_balance=0 AND lower(trim(description)) IN ('fatura atual','saldo inicial de fatura')
                 AND kind='expense' AND payment_method='credit'
                 AND lower(trim(category))='dívidas e financiamentos'"""
        )
        _ensure_columns(conn, "transactions", {
            "payment_method_id": "INTEGER REFERENCES payment_methods(id)",
        })
        _ensure_columns(conn, "recurring_rules", {
            "payment_method_id": "INTEGER REFERENCES payment_methods(id)",
            "anchor_day": "INTEGER",
            "anchor_month": "INTEGER",
        })
        # Preserve the intended calendar day for new monthly/yearly schedules.
        # Existing rules take their current next due date as the safest baseline.
        conn.execute("UPDATE recurring_rules SET anchor_day=CAST(substr(next_due_date,9,2) AS INTEGER) WHERE anchor_day IS NULL")
        conn.execute("UPDATE recurring_rules SET anchor_month=CAST(substr(next_due_date,6,2) AS INTEGER) WHERE anchor_month IS NULL")
        ensure_pending_actions_schema(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_transactions_installment_group ON transactions(installment_group_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_transactions_payment_method_id ON transactions(payment_method_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_transactions_category_history ON transactions(kind,is_opening_balance,occurred_at DESC,id DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_transaction_splits_transaction ON transaction_splits(transaction_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_csv_import_batches_account ON csv_import_batches(account_id, created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_credit_payments_credit_account ON credit_payments(credit_account_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_credit_payments_from_account ON credit_payments(from_account_id)")
        for name, code in (("Débito", "debit"), ("Crédito", "credit"), ("Pix", "pix")):
            conn.execute("INSERT OR IGNORE INTO payment_methods(name,code,is_system) VALUES(?,?,1)", (name, code))
        ensure_categories_table(conn)
        conn.execute(
            """UPDATE transactions SET payment_method_id=(
                   SELECT id FROM payment_methods pm
                   WHERE pm.code=transactions.payment_method AND pm.is_system=1
                   ORDER BY pm.id LIMIT 1
               ) WHERE payment_method_id IS NULL
                 AND payment_method IN ('debit','credit','pix')"""
        )

        # Establish one unambiguous default payment method for every profile.
        # Debit is the safe initial choice; users can change it in Settings.
        default_method = conn.execute(
            "SELECT value FROM settings WHERE key='default_payment_method_id'"
        ).fetchone()
        valid_default = None
        if default_method and str(default_method["value"]).isdigit():
            valid_default = conn.execute(
                "SELECT id FROM payment_methods WHERE id=? AND active=1",
                (int(default_method["value"]),),
            ).fetchone()
        if not valid_default:
            debit = conn.execute(
                "SELECT id FROM payment_methods WHERE code='debit' AND active=1 ORDER BY is_system DESC,id LIMIT 1"
            ).fetchone()
            if debit:
                conn.execute(
                    "INSERT INTO settings(key,value) VALUES('default_payment_method_id',?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(debit["id"]),),
                )

        # Enforce a single usable default account in old and new profile databases.
        selected_account = conn.execute(
            "SELECT id FROM accounts WHERE active=1 AND is_default=1 AND account_type<>'credit_card' ORDER BY id LIMIT 1"
        ).fetchone()
        if selected_account:
            conn.execute("UPDATE accounts SET is_default=CASE WHEN id=? THEN 1 ELSE 0 END", (selected_account["id"],))
        else:
            conn.execute("UPDATE accounts SET is_default=0")
            first_account = conn.execute(
                "SELECT id FROM accounts WHERE active=1 AND account_type<>'credit_card' ORDER BY id LIMIT 1"
            ).fetchone()
            if first_account:
                conn.execute("UPDATE accounts SET is_default=1 WHERE id=?", (first_account["id"],))
