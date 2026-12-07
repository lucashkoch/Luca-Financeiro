from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import uuid
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .database import get_control_db_path, get_control_connection, get_db_path, set_database_path

SESSION_COOKIE = "luca_session"
SESSION_DAYS = 30


def _hash_secret(value: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(value.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{salt.hex()}:{digest.hex()}"


def _verify_secret(value: str, encoded: str) -> bool:
    try:
        salt_hex, digest_hex = encoded.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(value.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


_DUMMY_PASSWORD_HASH = _hash_secret("luca-placeholder-password")


def init_auth_db() -> None:
    with get_control_connection() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('admin','user')),
            db_key TEXT NOT NULL UNIQUE,
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS invites (
            token_hash TEXT PRIMARY KEY,
            created_by TEXT NOT NULL REFERENCES users(id),
            role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('admin','user')),
            expires_at TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS telegram_links (
            telegram_user_id INTEGER PRIMARY KEY,
            user_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS telegram_link_codes (
            code_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
        CREATE INDEX IF NOT EXISTS idx_invites_expiry ON invites(expires_at);
        CREATE TABLE IF NOT EXISTS telegram_updates (
            update_id INTEGER PRIMARY KEY,
            processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS telegram_poll_state (
            bot_id INTEGER PRIMARY KEY,
            next_offset INTEGER NOT NULL DEFAULT 0,
            last_success_at TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS telegram_inbox (
            bot_id INTEGER NOT NULL,
            update_id INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            worker_kind TEXT NOT NULL DEFAULT 'general' CHECK(worker_kind IN ('general','audio')),
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK(status IN ('queued','processing','processed','failed','ignored')),
            recovered INTEGER NOT NULL DEFAULT 0 CHECK(recovered IN (0,1)),
            attempts INTEGER NOT NULL DEFAULT 0,
            received_at TEXT NOT NULL,
            next_attempt_at TEXT,
            lease_until TEXT,
            processed_at TEXT,
            last_error TEXT,
            PRIMARY KEY(bot_id, update_id)
        );
        CREATE INDEX IF NOT EXISTS idx_telegram_inbox_work
            ON telegram_inbox(bot_id, status, next_attempt_at, update_id);
        CREATE INDEX IF NOT EXISTS idx_telegram_inbox_received
            ON telegram_inbox(received_at);
        """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(telegram_inbox)").fetchall()}
        if "worker_kind" not in columns:
            conn.execute(
                "ALTER TABLE telegram_inbox ADD COLUMN worker_kind TEXT NOT NULL DEFAULT 'general'"
            )
        # Backfill rows created before workers were separated. Classification is
        # deterministic and never depends on parsing the message's financial text.
        legacy_rows = conn.execute(
            "SELECT bot_id,update_id,payload_json FROM telegram_inbox WHERE worker_kind='general'"
        ).fetchall()
        for row in legacy_rows:
            try:
                update = json.loads(row["payload_json"])
            except (TypeError, ValueError):
                continue
            if telegram_update_worker_kind(update) == "audio":
                conn.execute(
                    "UPDATE telegram_inbox SET worker_kind='audio' WHERE bot_id=? AND update_id=?",
                    (int(row["bot_id"]), int(row["update_id"])),
                )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_telegram_inbox_worker_work "
            "ON telegram_inbox(bot_id,worker_kind,status,next_attempt_at,update_id)"
        )


def telegram_update_worker_kind(update: dict[str, Any]) -> str:
    """Keep audio decoding off the text/command worker so slow media cannot block chat."""
    message = update.get("message") or update.get("edited_message") or {}
    if message.get("voice") or message.get("audio"):
        return "audio"
    document = message.get("document") or {}
    if str(document.get("mime_type") or "").casefold().startswith("audio/"):
        return "audio"
    return "general"


def user_db_path(user: dict[str, Any] | str) -> Path:
    user_id = user if isinstance(user, str) else str(user["id"])
    return (get_control_db_path().parent / "users" / f"{user_id}.db").resolve()


def _clone_legacy_database(target: Path) -> bool:
    """Back up and copy the current single-user database into the first profile.

    The original file is never moved or overwritten. A consistent SQLite backup is
    created beside it before importing into the first user's isolated database.
    """
    source = get_db_path()
    if not source.exists() or source.resolve() == target.resolve():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = source.with_name(f"{source.stem}-backup-before-user-migration-{stamp}{source.suffix or '.db'}")
    counter = 1
    while backup.exists():
        backup = source.with_name(f"{source.stem}-backup-before-user-migration-{stamp}-{counter}{source.suffix or '.db'}")
        counter += 1
    with sqlite3.connect(source) as src:
        with sqlite3.connect(backup) as backup_conn:
            src.backup(backup_conn)
        with sqlite3.connect(target) as dst:
            src.backup(dst)
    return True


def create_user(display_name: str, email: str, password: str, role: str = "user", migrate_legacy: bool = False) -> dict[str, Any]:
    display_name = display_name.strip()
    email = email.strip().casefold()
    if len(display_name) < 2 or len(display_name) > 80:
        raise ValueError("Informe um nome entre 2 e 80 caracteres.")
    if "@" not in email or len(email) > 190:
        raise ValueError("Informe um e-mail válido.")
    if len(password) < 10:
        raise ValueError("A senha precisa ter pelo menos 10 caracteres.")
    user_id = str(uuid.uuid4())
    db_key = user_id
    with get_control_connection() as conn:
        # Serialize first-admin creation so two simultaneous setup requests cannot
        # accidentally create two owners during initial installation.
        if role == "admin" and migrate_legacy:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                raise ValueError("A configuração inicial já foi concluída. Entre com um convite de administrador.")
        conn.execute(
            "INSERT INTO users(id,display_name,email,password_hash,role,db_key) VALUES(?,?,?,?,?,?)",
            (user_id, display_name, email, _hash_secret(password), role, db_key),
        )
    user = {"id": user_id, "display_name": display_name, "email": email, "role": role, "db_key": db_key}
    path = user_db_path(user)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        copied = _clone_legacy_database(path) if migrate_legacy else False
        from .database import database_path_context, init_db
        with database_path_context(path):
            init_db()
    except Exception:
        with get_control_connection() as conn:
            conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    user["legacy_data_imported"] = copied
    return user


def authenticate(email: str, password: str) -> dict[str, Any] | None:
    with get_control_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=? COLLATE NOCASE AND active=1", (email.strip(),)).fetchone()
    if not row:
        # Spend the same hashing time for unknown e-mails, so response time
        # does not reveal which addresses have an account.
        _verify_secret(password, _DUMMY_PASSWORD_HASH)
        return None
    if not _verify_secret(password, row["password_hash"]):
        return None
    return dict(row)


# Login throttling -----------------------------------------------------------
# In-memory and per-process: enough to stop password guessing against a small
# self-hosted installation without adding infrastructure.
LOGIN_MAX_FAILURES = 8
LOGIN_WINDOW_SECONDS = 15 * 60
_login_failures: dict[str, list[float]] = {}
_login_lock = threading.Lock()


def login_retry_after(*keys: str) -> int:
    """Seconds the caller must wait before a new attempt (0 = allowed)."""
    now = time.monotonic()
    wait = 0.0
    with _login_lock:
        for key in keys:
            recent = [stamp for stamp in _login_failures.get(key, []) if now - stamp < LOGIN_WINDOW_SECONDS]
            if recent:
                _login_failures[key] = recent
            else:
                _login_failures.pop(key, None)
            if len(recent) >= LOGIN_MAX_FAILURES:
                wait = max(wait, LOGIN_WINDOW_SECONDS - (now - recent[0]))
    return int(wait) + 1 if wait > 0 else 0


def record_login_failure(*keys: str) -> None:
    now = time.monotonic()
    with _login_lock:
        if len(_login_failures) > 10000:  # bound memory under a distributed attack
            _login_failures.clear()
        for key in keys:
            _login_failures.setdefault(key, []).append(now)


def clear_login_failures(*keys: str) -> None:
    with _login_lock:
        for key in keys:
            _login_failures.pop(key, None)


def change_password(user_id: str, current_password: str, new_password: str, keep_token: str | None = None) -> None:
    """Change a password and sign out every other device of that user."""
    if len(new_password) < 10:
        raise ValueError("A nova senha precisa ter pelo menos 10 caracteres.")
    keep_hash = hashlib.sha256(keep_token.encode()).hexdigest() if keep_token else ""
    with get_control_connection() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
        if not row or not _verify_secret(current_password, row["password_hash"]):
            raise PermissionError("A senha atual não confere.")
        if _verify_secret(new_password, row["password_hash"]):
            raise ValueError("A nova senha precisa ser diferente da atual.")
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (_hash_secret(new_password), user_id))
        conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (user_id, keep_hash))


def set_user_active(user_id: str, active: bool, *, acting_user_id: str) -> dict[str, Any]:
    """Admin action: block or restore a profile without touching its data."""
    with get_control_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT id,display_name,email,role,active FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise LookupError("Usuário não encontrado.")
        if not active:
            if user_id == acting_user_id:
                raise ValueError("Você não pode desativar o seu próprio acesso.")
            if row["role"] == "admin":
                others = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (user_id,)
                ).fetchone()[0]
                if not others:
                    raise ValueError("Mantenha pelo menos um administrador ativo.")
        conn.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, user_id))
        if not active:
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        result = dict(row)
        result["active"] = 1 if active else 0
        return result


def issue_session(user_id: str) -> str:
    token = secrets.token_urlsafe(40)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat()
    with get_control_connection() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at<?", (datetime.now(timezone.utc).isoformat(),))
        conn.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)", (token_hash, user_id, expires))
    return token


def resolve_session(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    with get_control_connection() as conn:
        row = conn.execute(
            "SELECT u.id,u.display_name,u.email,u.role,u.db_key FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
            (token_hash, now),
        ).fetchone()
        return dict(row) if row else None


def revoke_session(token: str | None) -> None:
    if not token:
        return
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with get_control_connection() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))


def user_count() -> int:
    with get_control_connection() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM users WHERE active=1").fetchone()[0])


def create_invite(admin_id: str, role: str = "user", days: int = 7) -> tuple[str, str]:
    token = secrets.token_urlsafe(12)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires = (datetime.now(timezone.utc) + timedelta(days=max(1, min(days, 30)))).isoformat()
    with get_control_connection() as conn:
        conn.execute("INSERT INTO invites(token_hash,created_by,role,expires_at) VALUES(?,?,?,?)", (token_hash, admin_id, role, expires))
    return token, expires


def consume_invite(token: str, display_name: str, email: str, password: str) -> dict[str, Any]:
    token_hash = hashlib.sha256(token.strip().encode()).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    with get_control_connection() as conn:
        # Claim the invite atomically so two simultaneous sign-ups cannot share it.
        conn.execute("BEGIN IMMEDIATE")
        invite = conn.execute("SELECT * FROM invites WHERE token_hash=? AND used_at IS NULL AND expires_at> ?", (token_hash, now)).fetchone()
        if not invite:
            raise ValueError("Convite inválido, expirado ou já utilizado.")
        role = invite["role"]
        conn.execute("UPDATE invites SET used_at=? WHERE token_hash=?", (now, token_hash))
    try:
        return create_user(display_name, email, password, role=role, migrate_legacy=False)
    except Exception:
        # A typo (weak password, e-mail already registered) must not burn the
        # single-use invite: release it so the person can correct and retry.
        with get_control_connection() as conn:
            conn.execute("UPDATE invites SET used_at=NULL WHERE token_hash=? AND used_at=?", (token_hash, now))
        raise


def list_users() -> list[dict[str, Any]]:
    with get_control_connection() as conn:
        rows = conn.execute("SELECT id,display_name,email,role,active,created_at FROM users ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]



def initialize_linked_user_databases() -> dict[str, Any]:
    """Run the current schema migrations for every existing private user DB.

    Older releases initialized a profile database only when its owner was created.
    Therefore app upgrades must explicitly migrate all existing profiles at startup,
    before the Telegram worker can query newer columns such as pending_actions.source_update_id.
    """
    users = list_users()
    from .database import database_path_context, init_db

    initialized = 0
    failures: list[dict[str, str]] = []
    for user in users:
        path = user_db_path(user)
        try:
            if not path.exists():
                raise FileNotFoundError("O arquivo do banco individual não existe; restaure o backup antes de iniciar.")
            with database_path_context(path):
                init_db()
            initialized += 1
        except Exception as exc:  # fail visibly, but do not hide which profile needs attention
            failures.append({"user_id": str(user.get("id", "")), "error": f"{type(exc).__name__}: {str(exc)[:180]}"})
    if failures:
        raise RuntimeError(
            f"Falha ao migrar {len(failures)} banco(s) individual(is): "
            + "; ".join(f"{item['user_id']}: {item['error']}" for item in failures)
        )
    return {"initialized": initialized, "failures": failures}

def create_telegram_link_code(user_id: str) -> tuple[str, str]:
    code = secrets.token_hex(4).upper()
    code_hash = hashlib.sha256(code.encode()).hexdigest()
    expires = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    with get_control_connection() as conn:
        conn.execute("DELETE FROM telegram_link_codes WHERE expires_at<? OR used_at IS NOT NULL", (datetime.now(timezone.utc).isoformat(),))
        conn.execute("INSERT INTO telegram_link_codes(code_hash,user_id,expires_at) VALUES(?,?,?)", (code_hash, user_id, expires))
    return code, expires


def link_telegram_user(telegram_user_id: int, code: str) -> dict[str, Any] | None:
    code_hash = hashlib.sha256(code.strip().upper().encode()).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    with get_control_connection() as conn:
        row = conn.execute("SELECT user_id FROM telegram_link_codes WHERE code_hash=? AND used_at IS NULL AND expires_at>?", (code_hash, now)).fetchone()
        if not row:
            return None
        user_id = row["user_id"]
        # A Telegram account belongs to one app user. A user can link one Telegram identity.
        # Both columns are unique: drop any previous link of this Telegram account
        # *and* of this profile, otherwise re-linking from a new Telegram account
        # would silently keep the old one.
        conn.execute("DELETE FROM telegram_links WHERE telegram_user_id=? OR user_id=?", (telegram_user_id, user_id))
        conn.execute("INSERT INTO telegram_links(telegram_user_id,user_id) VALUES(?,?)", (telegram_user_id, user_id))
        conn.execute("UPDATE telegram_link_codes SET used_at=? WHERE code_hash=?", (now, code_hash))
        user = conn.execute("SELECT id,display_name,email,role,db_key FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
        return dict(user) if user else None


def get_user_by_telegram(telegram_user_id: int) -> dict[str, Any] | None:
    with get_control_connection() as conn:
        row = conn.execute("SELECT u.id,u.display_name,u.email,u.role,u.db_key FROM telegram_links t JOIN users u ON u.id=t.user_id WHERE t.telegram_user_id=? AND u.active=1", (telegram_user_id,)).fetchone()
        return dict(row) if row else None


def unlink_telegram_user(telegram_user_id: int) -> None:
    with get_control_connection() as conn:
        conn.execute("DELETE FROM telegram_links WHERE telegram_user_id=?", (telegram_user_id,))


def activate_user_database(user: dict[str, Any]):
    return set_database_path(user_db_path(user))


def list_telegram_links() -> list[dict[str, Any]]:
    with get_control_connection() as conn:
        rows = conn.execute(
            "SELECT u.id,u.display_name,u.email,u.role,u.db_key,t.telegram_user_id "
            "FROM telegram_links t JOIN users u ON u.id=t.user_id WHERE u.active=1 ORDER BY t.linked_at"
        ).fetchall()
        return [dict(row) for row in rows]


def user_has_telegram_link(user_id: str) -> bool:
    with get_control_connection() as conn:
        return conn.execute("SELECT 1 FROM telegram_links WHERE user_id=?", (user_id,)).fetchone() is not None


def record_telegram_update(update_id: int) -> bool:
    """Persist global Telegram update deduplication outside tenant databases."""
    with get_control_connection() as conn:
        try:
            conn.execute("INSERT INTO telegram_updates(update_id) VALUES(?)", (int(update_id),))
            # Keep the control DB compact without losing recent restart protection.
            conn.execute("DELETE FROM telegram_updates WHERE update_id < (SELECT COALESCE(MAX(update_id),0)-5000 FROM telegram_updates)")
            return True
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                return False
            raise


# Durable Telegram inbox -----------------------------------------------------
# Updates must be committed here before the next getUpdates call advances the
# Telegram offset. The control database is shared by all tenant profiles.
def get_telegram_poll_state(bot_id: int) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with get_control_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO telegram_poll_state(bot_id,next_offset,last_success_at) VALUES(?,0,NULL)",
            (int(bot_id),),
        )
        row = conn.execute(
            "SELECT bot_id,next_offset,last_success_at FROM telegram_poll_state WHERE bot_id=?",
            (int(bot_id),),
        ).fetchone()
        return dict(row) if row else {"bot_id": int(bot_id), "next_offset": 0, "last_success_at": None}


def persist_telegram_updates(
    bot_id: int,
    updates: list[dict[str, Any]],
    *,
    poll_started_at: datetime,
    offline_threshold_seconds: int = 120,
) -> dict[str, int]:
    """Persist a complete getUpdates batch and advance its offset atomically.

    A subsequent getUpdates(offset=next_offset) acknowledges the batch remotely.
    This transaction guarantees that every acknowledged update is already in the
    local inbox. Repeated batches are safe because (bot_id, update_id) is unique.
    """
    bot_id = int(bot_id)
    inserted = 0
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat(timespec="seconds")
    with get_control_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT OR IGNORE INTO telegram_poll_state(bot_id,next_offset,last_success_at) VALUES(?,0,NULL)",
            (bot_id,),
        )
        state = conn.execute(
            "SELECT next_offset,last_success_at FROM telegram_poll_state WHERE bot_id=?",
            (bot_id,),
        ).fetchone()
        previous_success = state["last_success_at"] if state else None
        previous_dt: datetime | None = None
        offline_gap = 0.0
        if previous_success:
            try:
                previous_dt = datetime.fromisoformat(previous_success)
                if previous_dt.tzinfo is None:
                    previous_dt = previous_dt.replace(tzinfo=timezone.utc)
                offline_gap = max(0.0, (poll_started_at - previous_dt).total_seconds())
            except (TypeError, ValueError):
                # A malformed baseline must never crash polling or classify old
                # messages as recovered. The next empty poll repairs the baseline.
                previous_dt = None
                offline_gap = 0.0
        next_offset = int(state["next_offset"] if state else 0)
        max_update_id = next_offset - 1

        for update in updates or []:
            update_id = int(update["update_id"])
            max_update_id = max(max_update_id, update_id)
            # The previous Luca versions stored already-dispatched Telegram
            # update IDs in this legacy table. Do not replay those updates when
            # migrating an installation to the durable inbox.
            if conn.execute(
                "SELECT 1 FROM telegram_updates WHERE update_id=?",
                (update_id,),
            ).fetchone():
                continue
            message = update.get("message") or update.get("edited_message") or {}
            message_date = message.get("date")
            recovered = False
            # Without a prior successful polling timestamp this is the bot's
            # first durable-inbox startup (or an old database). Keep those
            # initial pending updates in confirmation mode; only classify as
            # offline recovery after the installation has a known baseline.
            if message_date is not None and previous_dt is not None:
                try:
                    message_dt = datetime.fromtimestamp(float(message_date), timezone.utc)
                    threshold = max(30, int(offline_threshold_seconds))
                    recovered = (
                        offline_gap >= threshold
                        and message_dt <= poll_started_at
                        and message_dt > previous_dt
                    )
                except (TypeError, ValueError, OSError, OverflowError):
                    recovered = False
            payload_json = json.dumps(update, ensure_ascii=False, separators=(",", ":"))
            worker_kind = telegram_update_worker_kind(update)
            cursor = conn.execute(
                """INSERT OR IGNORE INTO telegram_inbox
                   (bot_id,update_id,payload_json,worker_kind,status,recovered,received_at)
                   VALUES(?,?,?,?,'queued',?,?)""",
                (bot_id, update_id, payload_json, worker_kind, 1 if recovered else 0, now),
            )
            inserted += max(0, cursor.rowcount)

        if max_update_id >= next_offset:
            next_offset = max_update_id + 1
        # Offset and inbox inserts commit together. Telegram only acknowledges
        # these rows on the *next* getUpdates call using this stored offset.
        # Keep last_success_at anchored to the last *empty* poll. Telegram may
        # return a backlog in several batches of up to 100 updates; advancing the
        # successful-poll timestamp for every non-empty batch would make later
        # batches in the same outage look like live messages. record_telegram_poll_success
        # closes the recovery window only after getUpdates returns an empty batch.
        conn.execute(
            "UPDATE telegram_poll_state SET next_offset=?,updated_at=? WHERE bot_id=?",
            (next_offset, now, bot_id),
        )
        # Processed payloads contain message text/file IDs; retain a finite history.
        retention_cutoff = (now_dt - timedelta(days=30)).isoformat(timespec="seconds")
        conn.execute(
            "DELETE FROM telegram_inbox WHERE status IN ('processed','ignored') AND received_at<?",
            (retention_cutoff,),
        )

    return {"inserted": inserted, "next_offset": next_offset, "offline_gap_seconds": int(offline_gap)}


def record_telegram_poll_success(bot_id: int) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with get_control_connection() as conn:
        conn.execute(
            """INSERT INTO telegram_poll_state(bot_id,next_offset,last_success_at,updated_at)
               VALUES(?,0,?,?)
               ON CONFLICT(bot_id) DO UPDATE SET last_success_at=excluded.last_success_at,
               updated_at=excluded.updated_at""",
            (int(bot_id), now, now),
        )


def recover_processing_telegram_updates(bot_id: int) -> int:
    """Return abandoned worker leases to the queue when a new Luca process starts."""
    with get_control_connection() as conn:
        cursor = conn.execute(
            """UPDATE telegram_inbox SET status='queued',lease_until=NULL,
               next_attempt_at=NULL WHERE bot_id=? AND status='processing'""",
            (int(bot_id),),
        )
        return max(0, int(cursor.rowcount))


def claim_telegram_inbox_update(
    bot_id: int,
    lease_seconds: int = 900,
    worker_kind: str = "general",
) -> dict[str, Any] | None:
    """Claim the oldest *ready* update for one worker type.

    A delayed retry is skipped so one temporarily unavailable audio file cannot
    block later text messages or other audios in the durable inbox.
    """
    kind = worker_kind if worker_kind in {"general", "audio"} else "general"
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat(timespec="seconds")
    lease_until = (now_dt + timedelta(seconds=max(60, int(lease_seconds)))).isoformat(timespec="seconds")
    with get_control_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """SELECT * FROM telegram_inbox
               WHERE bot_id=? AND worker_kind=? AND (
                   (status='queued' AND (next_attempt_at IS NULL OR next_attempt_at<=?))
                   OR (status='processing' AND (lease_until IS NULL OR lease_until<=?))
               )
               ORDER BY update_id LIMIT 1""",
            (int(bot_id), kind, now, now),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            """UPDATE telegram_inbox SET status='processing',attempts=attempts+1,
               lease_until=?,last_error=NULL WHERE bot_id=? AND update_id=?""",
            (lease_until, int(bot_id), int(row["update_id"])),
        )
        claimed = dict(row)
        claimed["attempts"] = int(row["attempts"]) + 1
        claimed["status"] = "processing"
        claimed["lease_until"] = lease_until
        return claimed


def telegram_inbox_wait_seconds(
    bot_id: int,
    *,
    worker_kind: str = "general",
    idle_seconds: float = 1.0,
    max_seconds: float = 30.0,
) -> float:
    """Wait until this worker has a ready item or its next retry/lease expires."""
    kind = worker_kind if worker_kind in {"general", "audio"} else "general"
    now = datetime.now(timezone.utc)
    with get_control_connection() as conn:
        rows = conn.execute(
            """SELECT status,next_attempt_at,lease_until FROM telegram_inbox
               WHERE bot_id=? AND worker_kind=? AND status IN ('queued','processing')
               ORDER BY update_id""",
            (int(bot_id), kind),
        ).fetchall()
    if not rows:
        return max(0.1, float(idle_seconds))
    due_times: list[datetime] = []
    for row in rows:
        stamp = row["next_attempt_at"] if row["status"] == "queued" else row["lease_until"]
        if not stamp:
            return max(0.1, float(idle_seconds))
        try:
            due = datetime.fromisoformat(stamp)
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            due_times.append(due)
        except (TypeError, ValueError):
            return max(0.1, float(idle_seconds))
    seconds = (min(due_times) - now).total_seconds() if due_times else float(idle_seconds)
    if seconds <= 0:
        return 0.1
    return max(0.1, min(float(max_seconds), seconds))


def complete_telegram_inbox_update(bot_id: int, update_id: int, *, ignored: bool = False) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with get_control_connection() as conn:
        conn.execute(
            """UPDATE telegram_inbox SET status=?,processed_at=?,lease_until=NULL,
               next_attempt_at=NULL,last_error=NULL WHERE bot_id=? AND update_id=?""",
            ("ignored" if ignored else "processed", now, int(bot_id), int(update_id)),
        )


def fail_telegram_inbox_update(
    bot_id: int,
    update_id: int,
    error: str,
    *,
    attempts: int,
    retryable: bool = True,
    max_attempts: int = 5,
) -> str:
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat(timespec="seconds")
    terminal = (not retryable) or int(attempts) >= max_attempts
    delay = min(300, 5 * (2 ** max(0, int(attempts) - 1)))
    next_attempt = None if terminal else (now_dt + timedelta(seconds=delay)).isoformat(timespec="seconds")
    safe_error = str(error or "Falha não identificada")[:500]
    with get_control_connection() as conn:
        conn.execute(
            """UPDATE telegram_inbox SET status=?,last_error=?,lease_until=NULL,
               next_attempt_at=? WHERE bot_id=? AND update_id=?""",
            ("failed" if terminal else "queued", safe_error, next_attempt, int(bot_id), int(update_id)),
        )
    return "failed" if terminal else "queued"


def telegram_inbox_summary(bot_id: int | None = None) -> dict[str, Any]:
    with get_control_connection() as conn:
        if bot_id is None:
            rows = conn.execute("SELECT status,COUNT(*) AS count FROM telegram_inbox GROUP BY status").fetchall()
        else:
            rows = conn.execute(
                "SELECT status,COUNT(*) AS count FROM telegram_inbox WHERE bot_id=? GROUP BY status",
                (int(bot_id),),
            ).fetchall()
        counts = {str(row["status"]): int(row["count"]) for row in rows}
        if bot_id is None:
            oldest = conn.execute(
                "SELECT MIN(received_at) FROM telegram_inbox WHERE status IN ('queued','processing')"
            ).fetchone()[0]
        else:
            oldest = conn.execute(
                "SELECT MIN(received_at) FROM telegram_inbox WHERE bot_id=? AND status IN ('queued','processing')",
                (int(bot_id),),
            ).fetchone()[0]
        return {
            "queued": counts.get("queued", 0),
            "processing": counts.get("processing", 0),
            "processed": counts.get("processed", 0),
            "failed": counts.get("failed", 0),
            "ignored": counts.get("ignored", 0),
            "oldest_pending_at": oldest,
        }



def telegram_inbox_user_summary(bot_id: int | None, telegram_user_id: int) -> dict[str, int]:
    """Count durable inbox items belonging to one linked Telegram identity."""
    with get_control_connection() as conn:
        if bot_id is None:
            rows = conn.execute("SELECT status,payload_json FROM telegram_inbox").fetchall()
        else:
            rows = conn.execute(
                "SELECT status,payload_json FROM telegram_inbox WHERE bot_id=?",
                (int(bot_id),),
            ).fetchall()
    counts = {"queued": 0, "processing": 0, "processed": 0, "failed": 0, "ignored": 0}
    for row in rows:
        try:
            update = json.loads(row["payload_json"])
        except (TypeError, ValueError):
            continue
        message = update.get("message") or update.get("edited_message") or {}
        callback = update.get("callback_query") or {}
        sender = message.get("from") or callback.get("from") or {}
        if int(sender.get("id") or 0) != int(telegram_user_id):
            continue
        status = str(row["status"])
        if status in counts:
            counts[status] += 1
    return counts


def requeue_failed_telegram_updates(bot_id: int, telegram_user_id: int) -> int:
    """Allow a Telegram user to retry only their own terminally failed updates."""
    with get_control_connection() as conn:
        rows = conn.execute(
            "SELECT update_id,payload_json FROM telegram_inbox WHERE bot_id=? AND status='failed'",
            (int(bot_id),),
        ).fetchall()
        matching: list[int] = []
        for row in rows:
            try:
                update = json.loads(row["payload_json"])
            except (TypeError, ValueError):
                continue
            message = update.get("message") or update.get("edited_message") or {}
            callback = update.get("callback_query") or {}
            sender = message.get("from") or callback.get("from") or {}
            if int(sender.get("id") or 0) == int(telegram_user_id):
                matching.append(int(row["update_id"]))
        for update_id in matching:
            conn.execute(
                """UPDATE telegram_inbox SET status='queued',attempts=0,next_attempt_at=NULL,
                   lease_until=NULL,last_error=NULL WHERE bot_id=? AND update_id=?""",
                (int(bot_id), update_id),
            )
        return len(matching)
