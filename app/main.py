from __future__ import annotations

import asyncio
import csv
import calendar
import unicodedata
from difflib import SequenceMatcher
import base64
import hmac
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import tempfile
import time
import urllib.request
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

from .assistant import (
    AudioTranscriptionError,
    AudioTranscriptionUnavailable,
    heuristic_parse,
    smart_parse,
    ollama_chat,
    transcribe_audio,
)
from .database import DEFAULT_DB_PATH, get_connection, get_db_path, init_db, database_path_context, reset_database_path, set_database_path, ensure_categories_table
from . import auth
from .category_learning import explicit_category_requested, save_category_preference, suggest_category_from_history
from .finance import account_to_dict, calculate_account_balance, as_iso, credit_debt_breakdown, credit_statement_overview, format_brl, money, month_add, next_recurring_date, recurring_occurrences_between, _has_matching_recurring_transaction, to_cents, transaction_to_dict
from .telegram_bot import TelegramBot

APP_VERSION = "1.9.0"
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
# On a Linux server the system clock is usually UTC. Setting TZ in .env (for
# example TZ=America/Sao_Paulo) keeps "today", due dates and recurrences aligned
# with the user's calendar. Windows already uses the local time zone.
if os.getenv("TZ") and hasattr(time, "tzset"):
    time.tzset()
STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    auth.init_auth_db()
    # Migrate all existing tenant databases before web requests or Telegram updates
    # can access the current schema. New users are migrated in create_user().
    migration = auth.initialize_linked_user_databases()
    import logging
    logging.getLogger("luca").info(
        "Migrações dos perfis concluídas: %s banco(s) individual(is).",
        migration.get("initialized", 0),
    )
    telegram_bot = TelegramBot.from_environment()
    app.state.telegram_bot = telegram_bot
    telegram_bot.start()
    recurring_task = None
    if os.getenv("LUCA_TESTING") != "1":
        # Catch up overdue occurrences at startup, then check once per minute.
        recurring_task = asyncio.create_task(_automatic_recurring_loop())
    try:
        yield
    finally:
        if recurring_task:
            recurring_task.cancel()
            try:
                await recurring_task
            except asyncio.CancelledError:
                pass
        telegram_bot.stop()


_next_recurring_date = next_recurring_date  # single implementation lives in finance.py


def _generate_recurring_rule(conn: sqlite3.Connection, rule: sqlite3.Row, through: date) -> int:
    generated = 0
    due = date.fromisoformat(str(rule["next_due_date"])[:10])
    # An archived payment method must not stop a bill from being generated:
    # fall back to the stored method code, which create_transaction_rows resolves.
    method_id = rule["payment_method_id"]
    if method_id and not conn.execute(
        "SELECT 1 FROM payment_methods WHERE id=? AND active=1", (method_id,)
    ).fetchone():
        method_id = None
    while due <= through:
        occurrence = conn.execute(
            "INSERT OR IGNORE INTO recurring_occurrences(rule_id,due_date) VALUES(?,?)",
            (rule["id"], due.isoformat()),
        )
        if occurrence.rowcount:
            created = create_transaction_rows(conn, {
                "account_id": rule["account_id"], "kind": rule["kind"],
                "amount": Decimal(rule["amount_cents"]) / 100,
                "description": rule["description"], "category": rule["category"],
                "payment_method": rule["payment_method"],
                "payment_method_id": method_id,
                "occurred_at": due.isoformat() + "T12:00:00",
                "installments_total": 1,
            })
            if created:
                conn.execute(
                    "UPDATE recurring_occurrences SET transaction_id=? WHERE id=?",
                    (created[0]["id"], occurrence.lastrowid),
                )
            generated += len(created)
        next_due = _next_recurring_date(
            due, rule["frequency"], rule["anchor_day"], rule["anchor_month"]
        )
        if next_due <= due:  # malformed legacy rule: never loop forever
            break
        due = next_due
    if due.isoformat() != rule["next_due_date"]:
        conn.execute("UPDATE recurring_rules SET next_due_date=? WHERE id=?", (due.isoformat(), rule["id"]))
    return generated


def _generate_recurring_for_connection(conn: sqlite3.Connection, through: date) -> int:
    """Create all overdue recurring transactions, once per rule/date.

    Each rule runs in its own savepoint: one broken rule (for example, tied to
    an archived account) is skipped and logged instead of silently blocking
    every other recurrence of the profile.
    """
    generated = 0
    rules = conn.execute(
        """SELECT r.* FROM recurring_rules r JOIN accounts a ON a.id=r.account_id
           WHERE r.active=1 AND a.active=1 ORDER BY r.id"""
    ).fetchall()
    for rule in rules:
        conn.execute("SAVEPOINT recurring_rule")
        try:
            generated += _generate_recurring_rule(conn, rule, through)
            conn.execute("RELEASE SAVEPOINT recurring_rule")
        except Exception as exc:
            conn.execute("ROLLBACK TO SAVEPOINT recurring_rule")
            conn.execute("RELEASE SAVEPOINT recurring_rule")
            logging.getLogger("luca.recurring").warning(
                "Recorrência %s ignorada nesta rodada: %s", rule["id"],
                getattr(exc, "detail", None) or f"{type(exc).__name__}: {exc}",
            )
    return generated


def _generate_recurring_for_all_users(through: date | None = None) -> int:
    """Run the recurring catch-up for each active user's isolated database."""
    through = through or date.today()
    total = 0
    try:
        users = auth.list_users()
    except Exception:
        logging.getLogger("luca.recurring").exception("Não foi possível listar perfis para recorrências automáticas.")
        return 0
    for user in users:
        if not user.get("active", 1):
            continue
        path = auth.user_db_path(user)
        if not path.exists():
            continue
        try:
            with database_path_context(path):
                with get_connection() as conn:
                    total += _generate_recurring_for_connection(conn, through)
        except Exception:
            logging.getLogger("luca.recurring").exception(
                "Falha ao gerar recorrências do perfil %s.", user.get("id", "desconhecido")
            )
    return total


def _backup_keep_count() -> int:
    try:
        return max(0, min(int(os.getenv("LUCA_BACKUP_KEEP", "7")), 365))
    except ValueError:
        return 7


def _backup_database_file(source: Path, target_dir: Path, today: date, keep: int) -> bool:
    """Write one consistent daily snapshot of a SQLite file and rotate old ones."""
    target = target_dir / f"{source.stem}-{today.isoformat()}.db"
    if target.exists():
        return False
    target_dir.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    try:
        src = sqlite3.connect(source, timeout=20)
        try:
            dst = sqlite3.connect(partial)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        os.replace(partial, target)
    finally:
        if partial.exists():
            partial.unlink()
    snapshots = sorted(target_dir.glob(f"{source.stem}-????-??-??.db"))
    for old in snapshots[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass
    return True


def _run_automatic_backups(today: date | None = None) -> int:
    """Keep the last N daily copies of every profile in data/backups (0 disables)."""
    keep = _backup_keep_count()
    if keep == 0:
        return 0
    today = today or date.today()
    logger = logging.getLogger("luca.backup")
    control_path = auth.get_control_db_path()
    backup_root = control_path.parent / "backups"
    sources = [control_path]
    try:
        sources.extend(auth.user_db_path(user) for user in auth.list_users())
    except Exception:
        logger.exception("Não foi possível listar perfis para o backup automático.")
    created = 0
    for source in sources:
        if not source.exists():
            continue
        try:
            created += int(_backup_database_file(source, backup_root, today, keep))
        except Exception:
            logger.exception("Falha no backup automático de %s.", source.name)
    return created


async def _automatic_recurring_loop() -> None:
    logger = logging.getLogger("luca.recurring")
    backup_day: date | None = None
    while True:
        try:
            created = await asyncio.to_thread(_generate_recurring_for_all_users, date.today())
            if created:
                logger.info("Recorrências automáticas geradas: %s lançamento(s).", created)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Erro na geração automática de recorrências.")
        if backup_day != date.today():
            try:
                copies = await asyncio.to_thread(_run_automatic_backups)
                backup_day = date.today()
                if copies:
                    logging.getLogger("luca.backup").info("Backup automático diário: %s arquivo(s).", copies)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger("luca.backup").exception("Erro no backup automático.")
        await asyncio.sleep(60)


app = FastAPI(
    title="Luca — Assistente Financeiro",
    description="Assistente financeiro com perfis isolados, contas, lançamentos, limites mensais e controle de valores a pagar e receber.",
    version=APP_VERSION,
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


_FIELD_LABELS = {
    "name": "Nome", "display_name": "Nome", "email": "E-mail", "password": "Senha", "new_password": "Nova senha",
    "current_password": "Senha atual", "amount": "Valor", "target_amount": "Valor da meta", "current_amount": "Valor atual",
    "description": "Descrição", "category": "Categoria", "account_id": "Conta", "from_account_id": "Conta de origem",
    "to_account_id": "Conta de destino", "credit_account_id": "Cartão", "occurred_at": "Data", "due_date": "Vencimento",
    "next_due_date": "Próximo vencimento", "initial_balance": "Saldo inicial", "credit_limit": "Limite",
    "closing_day": "Dia de fechamento", "due_day": "Dia de vencimento", "person_name": "Pessoa", "notes": "Observações",
    "installments_total": "Parcelas", "year": "Ano", "month": "Mês", "settled_at": "Data do acerto",
    "target_date": "Data da meta", "remind_on": "Lembrar em", "frequency": "Frequência", "kind": "Tipo",
    "payment_method": "Forma de pagamento", "payment_method_id": "Forma de pagamento", "cancel_from": "Data",
    "file": "Arquivo", "lines": "Linhas", "items": "Itens", "period": "Período", "direction": "Tipo",
    "date": "Data", "title": "Descrição", "limit": "Limite de itens", "offset": "Início", "q": "Busca",
}


def _validation_message(error: dict) -> str:
    """Turn one pydantic error into a short Portuguese sentence."""
    kind, ctx = error.get("type", ""), error.get("ctx") or {}
    loc = [str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path")]
    field = next((p for p in reversed(loc) if not p.isdigit()), "")
    label = _FIELD_LABELS.get(field, field.replace("_", " ").capitalize() if field else "Dados enviados")
    if kind == "missing":
        text = "é obrigatório"
    elif kind == "string_too_short":
        text = f"precisa ter pelo menos {ctx.get('min_length')} caractere" + ("s" if ctx.get("min_length") != 1 else "")
    elif kind == "string_too_long":
        text = f"pode ter no máximo {ctx.get('max_length')} caracteres"
    elif kind in ("too_short", "too_long"):
        text = "tem uma quantidade de itens fora do permitido"
    elif kind.startswith(("decimal", "float")):
        text = "precisa ser um número válido"
    elif kind.startswith("int"):
        text = "precisa ser um número inteiro"
    elif kind in ("greater_than", "greater_than_equal", "less_than", "less_than_equal"):
        limits = {"greater_than": ("maior que", "gt"), "greater_than_equal": ("no mínimo", "ge"),
                  "less_than": ("menor que", "lt"), "less_than_equal": ("no máximo", "le")}[kind]
        text = f"precisa ser {limits[0]} {ctx.get(limits[1])}"
    elif kind.startswith(("date", "datetime", "time")):
        text = "precisa ser uma data válida"
    elif kind in ("literal_error", "enum"):
        text = "tem uma opção inválida"
    elif kind == "value_error":
        text = str(error.get("msg", "")).removeprefix("Value error, ")
    elif kind == "extra_forbidden":
        text = "não é um campo reconhecido"
    elif kind in ("json_invalid", "model_attributes_type", "dict_type", "model_type", "list_type"):
        return "Os dados enviados estão em um formato inválido."
    elif kind == "string_pattern_mismatch":
        text = "está em um formato inválido"
    else:
        text = str(error.get("msg", "é inválido"))
    return f"{label}: {text}."


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """Validation errors used to reach the panel as an English list ("[object Object]")."""
    messages: list[str] = []
    for error in exc.errors():
        message = _validation_message(error)
        if message not in messages:
            messages.append(message)
    return JSONResponse({"detail": " ".join(messages[:4]) or "Dados inválidos.", "errors": jsonable_errors(exc)}, status_code=422)


def jsonable_errors(exc: RequestValidationError) -> list[dict]:
    return [{"loc": list(e.get("loc", ())), "type": e.get("type"), "msg": str(e.get("msg"))} for e in exc.errors()]


@app.exception_handler(OverflowError)
async def overflow_error_handler(request: Request, exc: OverflowError):
    """A number beyond SQLite's 64-bit range can never match a record."""
    too_big = any(str(v).lstrip("-").isdigit() and abs(int(v)) > 2**63 - 1 for v in request.path_params.values())
    if too_big:
        return JSONResponse({"detail": "Registro não encontrado."}, status_code=404)
    return JSONResponse({"detail": "Um dos números enviados está fora do intervalo permitido."}, status_code=422)


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    """Log unexpected failures with context and answer with a message the panel can show."""
    logging.getLogger("luca").exception("Erro inesperado em %s %s", request.method, request.url.path)
    return JSONResponse(
        {"detail": "Ocorreu um erro inesperado e nada foi alterado. Tente novamente; se persistir, "
                   "consulte o arquivo logs/luca-service.log."},
        status_code=500,
    )


@app.middleware("http")
async def user_session_and_database_scope(request: Request, call_next):
    """Authenticate web requests and route each request to its private SQLite file."""
    if os.getenv("LUCA_TESTING") == "1":
        return await call_next(request)
    path = request.url.path
    public_paths = {"/health", "/auth/status", "/auth/setup", "/auth/login", "/auth/register", "/auth/logout"}
    if path in public_paths or path.startswith("/static/") or path.startswith("/docs") or path.startswith("/openapi.json"):
        return await call_next(request)
    user = auth.resolve_session(request.cookies.get(auth.SESSION_COOKIE))
    if path == "/":
        request.state.current_user = user
        if user:
            token = auth.activate_user_database(user)
            try:
                return await call_next(request)
            finally:
                reset_database_path(token)
        return await call_next(request)
    if not user:
        return JSONResponse({"detail": "Sua sessão expirou. Entre novamente para acessar seus dados."}, status_code=401,
                            headers={"Cache-Control": "no-store"})
    request.state.current_user = user
    token = auth.activate_user_database(user)
    try:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response
    finally:
        reset_database_path(token)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


MAX_MONEY = Decimal("999999999.99")


def plural(count: int, one: str, many: str) -> str:
    """'1 parcela' / '3 parcelas' (user-facing text used to say 'parcela(s)')."""
    return f"{count} {one if count == 1 else many}"


def _money(value: Decimal) -> Decimal:
    """Reject values SQLite cannot store as cents and round to centavos."""
    if not value.is_finite() or abs(value) > MAX_MONEY:
        raise ValueError("está fora do limite: use até R$ 999.999.999,99")
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _positive_money(value: Decimal) -> Decimal:
    value = _money(value)
    if value <= 0:
        raise ValueError("precisa ser de pelo menos R$ 0,01")
    return value


def _non_negative_money(value: Decimal) -> Decimal:
    value = _money(value)
    if value < 0:
        raise ValueError("não pode ser negativo")
    return value


def _money_text(value: Any) -> Any:
    """Accept Brazilian text such as "1.234,56" or "R$ 12,50" from API clients."""
    if isinstance(value, str):
        text = value.replace("R$", "").replace("\xa0", "").replace(" ", "").strip()
        if "," in text:
            text = text.replace(".", "").replace(",", ".")
        return text
    return value


Money = Annotated[Decimal, BeforeValidator(_money_text), AfterValidator(_money)]
PositiveMoney = Annotated[Decimal, BeforeValidator(_money_text), AfterValidator(_positive_money)]
NonNegativeMoney = Annotated[Decimal, BeforeValidator(_money_text), AfterValidator(_non_negative_money)]


class AccountCreate(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    account_type: Literal["checking", "savings", "wallet", "investment", "credit_card", "other"] = "checking"
    initial_balance: Money = Decimal("0.00")
    credit_limit: NonNegativeMoney = Decimal("0.00")
    closing_day: int | None = Field(default=None, ge=1, le=31)
    due_day: int | None = Field(default=None, ge=1, le=31)
    is_default: bool = False
    default_payment_method_id: int | None = Field(default=None, gt=0)


class AccountUpdate(BaseModel):
    # Unknown fields are rejected: before 1.8.7 a field such as initial_balance
    # was silently ignored while the API answered "updated".
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=60)
    initial_balance: Money | None = None
    # Cards keep their own balance rules, so only the plain account types are interchangeable.
    account_type: Literal["checking", "savings", "wallet", "investment", "other"] | None = None
    credit_limit: NonNegativeMoney | None = None
    closing_day: int | None = Field(default=None, ge=1, le=31)
    due_day: int | None = Field(default=None, ge=1, le=31)
    is_default: bool | None = None
    active: bool | None = None
    # Send null to go back to the profile default.
    default_payment_method_id: int | None = Field(default=None, gt=0)


def _validate_account_payment_method(conn: sqlite3.Connection, method_id: int | None, account_type: str) -> int | None:
    if method_id is None:
        return None
    method = conn.execute("SELECT id,code FROM payment_methods WHERE id=? AND active=1", (method_id,)).fetchone()
    if not method:
        raise HTTPException(status_code=422, detail="Forma de pagamento padrão da conta não encontrada ou inativa.")
    if account_type == "credit_card" and method["code"] != "credit":
        raise HTTPException(status_code=422, detail="Um cartão antigo só aceita a forma Crédito.")
    return int(method["id"])


def default_payment_method_for(conn: sqlite3.Connection, account_id: int | None):
    """Account default first, then the profile default (both only when active)."""
    if account_id:
        row = conn.execute(
            """SELECT pm.id,pm.name,pm.code FROM accounts a JOIN payment_methods pm ON pm.id=a.default_payment_method_id
               WHERE a.id=? AND pm.active=1""", (int(account_id),)).fetchone()
        if row:
            return row
    setting = conn.execute("SELECT value FROM settings WHERE key='default_payment_method_id'").fetchone()
    if setting and str(setting["value"]).isdigit():
        return conn.execute("SELECT id,name,code FROM payment_methods WHERE id=? AND active=1", (int(setting["value"]),)).fetchone()
    return None


class TransactionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int = Field(gt=0)
    kind: Literal["income", "expense"]
    amount: PositiveMoney = Field(description="Valor total da compra ou valor de cada parcela, conforme installment_amount_mode.")
    description: str = Field(min_length=2, max_length=160)
    category: str = Field(default="Outros", min_length=2, max_length=60)
    payment_method: Literal["debit", "credit", "pix", "cash", "boleto", "transfer", "other"] = "other"
    payment_method_id: int | None = Field(default=None, gt=0)
    occurred_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=500)
    # New purchases always create a complete sequence from 1/N to N/N.
    # Existing legacy groups keep their stored installment numbering.
    installments_total: int = Field(default=1, ge=1, le=120)
    installment_amount_mode: Literal["per_installment", "purchase_total"] = "per_installment"
    is_opening_balance: bool = False


class TransactionSplitItem(BaseModel):
    description: str = Field(min_length=2, max_length=160)
    category: str = Field(min_length=2, max_length=60)
    amount: PositiveMoney


class TransactionSplitsUpdate(BaseModel):
    items: list[TransactionSplitItem] = Field(min_length=2, max_length=20)


class MonthlyReviewUpdate(BaseModel):
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    checks: dict[str, bool] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class TransferCreate(BaseModel):
    from_account_id: int = Field(gt=0)
    to_account_id: int = Field(gt=0)
    amount: PositiveMoney
    description: str = Field(default="Transferência entre contas", min_length=2, max_length=160)
    occurred_at: datetime | None = None


class BudgetCreate(BaseModel):
    category: str = Field(min_length=2, max_length=60)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    amount: PositiveMoney


class GoalCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    target_amount: PositiveMoney
    current_amount: NonNegativeMoney = Decimal("0.00")
    target_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class RecurringCreate(BaseModel):
    account_id: int = Field(gt=0)
    kind: Literal["income", "expense"]
    amount: PositiveMoney
    description: str = Field(min_length=2, max_length=160)
    category: str = Field(default="Outros", min_length=2, max_length=60)
    payment_method: Literal["debit", "credit", "pix", "cash", "boleto", "transfer", "other"] | None = None
    payment_method_id: int | None = Field(default=None, gt=0)
    frequency: Literal["weekly", "monthly", "yearly"]
    next_due_date: date


class RecurringUpdate(BaseModel):
    account_id: int | None = Field(default=None, gt=0)
    kind: Literal["income", "expense"] | None = None
    amount: PositiveMoney | None = None
    description: str | None = Field(default=None, min_length=2, max_length=160)
    category: str | None = Field(default=None, min_length=2, max_length=60)
    payment_method: Literal["debit", "credit", "pix", "cash", "boleto", "transfer", "other"] | None = None
    payment_method_id: int | None = Field(default=None, gt=0)
    frequency: Literal["weekly", "monthly", "yearly"] | None = None
    next_due_date: date | None = None
    active: bool | None = None


class PaymentMethodCreate(BaseModel):
    name: str = Field(min_length=2, max_length=40)


class CategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=60)


class PaymentMethodUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=40)
    active: bool | None = None


class CreditPaymentCreate(BaseModel):
    credit_account_id: int = Field(gt=0, description="Conta/banco associado à compra no crédito")
    from_account_id: int = Field(gt=0, description="Conta da qual saiu o dinheiro para pagar a fatura")
    amount: PositiveMoney
    occurred_at: date | None = None
    description: str = Field(default="Pagamento de compras no crédito", min_length=2, max_length=160)


class FriendEntryCreate(BaseModel):
    person_name: str = Field(min_length=2, max_length=80)
    direction: Literal["receivable", "payable"]
    description: str = Field(min_length=2, max_length=160)
    amount: PositiveMoney
    due_date: date | None = None
    remind_on: date | None = None
    reminder_enabled: bool = True
    notes: str | None = Field(default=None, max_length=500)


class FriendSettlementCreate(BaseModel):
    amount: PositiveMoney
    settled_at: date = Field(default_factory=date.today)
    description: str | None = Field(default=None, max_length=160)
    # Optional for Telegram/API clients: when omitted, the profile default account
    # and a non-credit default payment method are selected automatically.
    account_id: int | None = Field(default=None, gt=0)
    payment_method_id: int | None = Field(default=None, gt=0)
    create_transaction: bool = True


class FriendEntryUpdate(BaseModel):
    description: str | None = Field(default=None, min_length=2, max_length=160)
    amount: PositiveMoney | None = None
    due_date: date | None = None
    remind_on: date | None = None
    reminder_enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=500)


def get_account_or_404(conn: sqlite3.Connection, account_id: int):
    account = conn.execute("SELECT * FROM accounts WHERE id=? AND active=1", (account_id,)).fetchone()
    if account is None:
        raise HTTPException(status_code=404, detail="Conta não encontrada ou inativa.")
    return account


def get_default_account_id(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT id FROM accounts WHERE is_default=1 AND active=1 AND account_type<>'credit_card' LIMIT 1").fetchone()
    if row:
        conn.execute("UPDATE accounts SET is_default=0 WHERE is_default=1 AND id<>?", (row["id"],))
        return row["id"]
    # Recover gracefully if an older database or manual edit left no default.
    fallback = conn.execute(
        "SELECT id FROM accounts WHERE active=1 AND account_type<>'credit_card' ORDER BY id LIMIT 1"
    ).fetchone()
    if fallback:
        set_default_account(conn, int(fallback["id"]))
        return int(fallback["id"])
    return None


def account_reference_counts(conn: sqlite3.Connection, account_id: int) -> dict[str, int]:
    """Count rows that depend on an account, so permanent deletion never erases history."""
    counts = {
        "transactions": int(conn.execute("SELECT COUNT(*) FROM transactions WHERE account_id=?", (account_id,)).fetchone()[0]),
        "transfers": int(conn.execute(
            "SELECT COUNT(*) FROM transfers WHERE from_account_id=? OR to_account_id=?", (account_id, account_id)
        ).fetchone()[0]),
        "recurrences": int(conn.execute("SELECT COUNT(*) FROM recurring_rules WHERE account_id=?", (account_id,)).fetchone()[0]),
        "credit_payments": int(conn.execute(
            "SELECT COUNT(*) FROM credit_payments WHERE credit_account_id=? OR from_account_id=?", (account_id, account_id)
        ).fetchone()[0]),
    }
    counts["total"] = sum(counts.values())
    return counts


def friend_entry_dict(conn: sqlite3.Connection, entry_id: int) -> dict[str, Any]:
    row = conn.execute(
        """SELECT e.*, f.name AS person_name,
                  COALESCE(SUM(s.amount_cents),0) AS settled_cents
           FROM friend_entries e JOIN friends f ON f.id=e.friend_id
           LEFT JOIN friend_settlements s ON s.entry_id=e.id AND s.settled_at<=date('now','localtime')
           WHERE e.id=? GROUP BY e.id""", (entry_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Registro entre amigos não encontrado.")
    settled = int(row["settled_cents"] or 0)
    remaining = max(0, int(row["amount_cents"]) - settled)
    today = date.today()
    due = date.fromisoformat(row["due_date"]) if row["due_date"] else None
    if remaining == 0:
        status = "settled"
    elif due and due < today:
        status = "overdue"
    elif settled > 0:
        status = "partial"
    elif due == today:
        status = "due_today"
    elif due and (due - today).days <= 7:
        status = "due_soon"
    else:
        status = "open"
    return {
        "id": row["id"], "friend_id": row["friend_id"], "person_name": row["person_name"],
        "direction": row["direction"], "description": row["description"],
        "amount": money(row["amount_cents"]), "amount_cents": row["amount_cents"],
        "settled_amount": money(settled), "settled_cents": settled,
        "remaining_amount": money(remaining), "remaining_cents": remaining,
        "due_date": row["due_date"], "remind_on": row["remind_on"],
        "reminder_enabled": bool(row["reminder_enabled"]), "last_reminded_on": row["last_reminded_on"],
        "notes": row["notes"], "created_at": row["created_at"], "status": status,
    }


def list_friend_entries(conn: sqlite3.Connection, include_settled: bool = True) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT id FROM friend_entries ORDER BY COALESCE(due_date,'9999-12-31'), id DESC").fetchall()
    items = [friend_entry_dict(conn, row["id"]) for row in rows]
    return items if include_settled else [item for item in items if item["remaining_cents"] > 0]


def set_default_account(conn: sqlite3.Connection, account_id: int | None) -> None:
    conn.execute("UPDATE accounts SET is_default=0")
    if account_id is not None:
        conn.execute(
            "UPDATE accounts SET is_default=1 WHERE id=? AND active=1 AND account_type<>'credit_card'",
            (account_id,),
        )


def apply_default_payment_method(conn: sqlite3.Connection, parsed: dict[str, Any]) -> dict[str, Any]:
    """Apply the profile default to expenses only when no payment method was recognized."""
    # A payment method is not meaningful for a deposit/income unless the user
    # explicitly says how it arrived (for example, "recebi por Pix").
    if parsed.get("kind") != "expense" or parsed.get("payment_method") not in (None, "other"):
        return parsed
    method = default_payment_method_for(conn, parsed.get("account_id"))
    if method:
        parsed["payment_method"] = method["code"]
        parsed["payment_method_id"] = method["id"]
        parsed["payment_method_display"] = method["name"]
    return parsed


def create_transaction_rows(conn: sqlite3.Connection, payload: dict[str, Any]) -> list[dict[str, Any]]:
    account = get_account_or_404(conn, int(payload["account_id"]))
    entered_amount_cents = to_cents(Decimal(str(payload["amount"])))
    if entered_amount_cents <= 0:
        raise HTTPException(status_code=422, detail="O valor precisa ser maior que zero.")
    method = payload.get("payment_method", "other")
    payment_method_id = payload.get("payment_method_id")
    if payment_method_id:
        pm = conn.execute("SELECT * FROM payment_methods WHERE id=? AND active=1", (int(payment_method_id),)).fetchone()
        if not pm:
            raise HTTPException(status_code=422, detail="Forma de pagamento não encontrada ou inativa.")
        method = pm["code"]
    else:
        pm = conn.execute("SELECT * FROM payment_methods WHERE code=? AND active=1 ORDER BY is_system DESC,id LIMIT 1", (method,)).fetchone()
        payment_method_id = pm["id"] if pm else None
    is_card = account["account_type"] == "credit_card"
    if is_card and method != "credit":
        raise HTTPException(status_code=422, detail="Para uma conta de cartão antiga, use a forma Crédito.")

    contract_total = int(payload.get("installments_total", 1) or 1)
    # Simple model: a new purchase always creates every installment, starting at 1/N.
    # Older groups already stored with a later installment number are left untouched.
    installment_count = contract_total
    if not 1 <= contract_total <= 120:
        raise HTTPException(status_code=422, detail="A compra pode ter de 1 a 120 parcelas.")
    if contract_total > 1 and (method != "credit" or payload["kind"] != "expense"):
        raise HTTPException(status_code=422, detail="Parcelamento está disponível para despesas no crédito.")

    is_opening_balance = bool(payload.get("is_opening_balance", False))
    if is_opening_balance and (payload["kind"] != "expense" or method != "credit" or contract_total > 1):
        raise HTTPException(status_code=422, detail="Saldo inicial de fatura deve ser uma despesa única no crédito.")

    amount_mode = payload.get("installment_amount_mode", "per_installment")
    if contract_total > 1 and amount_mode == "purchase_total":
        base, remainder = divmod(entered_amount_cents, contract_total)
        installment_values = [base + (1 if actual_number <= remainder else 0)
                              for actual_number in range(1, installment_count + 1)]
        if any(value <= 0 for value in installment_values):
            raise HTTPException(status_code=422, detail="O valor total é muito baixo para a quantidade de parcelas informada.")
    else:
        installment_values = [entered_amount_cents] * installment_count

    start_date = datetime.fromisoformat(as_iso(payload.get("occurred_at"))).date()
    has_installments = contract_total > 1
    group_id = str(uuid.uuid4()) if has_installments else None
    created = []
    for index, installment_cents in enumerate(installment_values):
        item_date = month_add(start_date, index)
        actual_number = index + 1
        description = str(payload["description"]).strip()
        if has_installments:
            description = f"{description} ({actual_number}/{contract_total})"
        cursor = conn.execute(
            """INSERT INTO transactions
               (account_id,kind,amount_cents,description,category,payment_method,payment_method_id,occurred_at,notes,
                installment_group_id,installment_number,installments_total,is_opening_balance)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (account["id"], payload["kind"], installment_cents, description[:160],
             str(payload.get("category") or "Outros").strip(), method, payment_method_id,
             item_date.isoformat() + "T12:00:00", payload.get("notes"), group_id,
             actual_number if has_installments else 1, contract_total if has_installments else 1,
             1 if is_opening_balance else 0),
        )
        row = conn.execute(
            "SELECT t.*,a.name AS account_name,a.account_type FROM transactions t JOIN accounts a ON a.id=t.account_id WHERE t.id=?",
            (cursor.lastrowid,),
        ).fetchone()
        created.append(transaction_to_dict(row))
    return created


def report_data(conn: sqlite3.Connection, year: int, month: int, account_id: int | None = None,
                realized_until: date | None = None) -> dict[str, Any]:
    conditions = ["substr(t.occurred_at,1,4)=?", "substr(t.occurred_at,6,2)=?", "COALESCE(t.is_opening_balance,0)=0"]
    params: list[Any] = [f"{year:04d}", f"{month:02d}"]
    if realized_until is not None:
        conditions.append("substr(t.occurred_at,1,10)<=?")
        params.append(realized_until.isoformat())
    if account_id:
        conditions.append("t.account_id=?")
        params.append(account_id)
    where = " AND ".join(conditions)
    # Split transactions preserve one bank movement while distributing its value
    # across the categories chosen by the user. Parent totals stay unchanged.
    rows = conn.execute(
        f"""SELECT kind,category,payment_method,SUM(amount_cents) total_cents,SUM(quantity) quantity
            FROM (
                SELECT t.kind,t.category,t.payment_method,t.amount_cents,1 quantity
                FROM transactions t
                WHERE {where}
                  AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id)
                UNION ALL
                SELECT t.kind,s.category,t.payment_method,s.amount_cents,0 quantity
                FROM transactions t JOIN transaction_splits s ON s.transaction_id=t.id
                WHERE {where}
            ) movements
            GROUP BY kind,category,payment_method""", [*params, *params]
    ).fetchall()
    incomes = sum(r["total_cents"] for r in rows if r["kind"] == "income")
    expenses = sum(r["total_cents"] for r in rows if r["kind"] == "expense")
    category: dict[str, int] = {}
    methods: dict[str, int] = {}
    for row in rows:
        if row["kind"] == "expense":
            category[row["category"]] = category.get(row["category"], 0) + row["total_cents"]
            methods[row["payment_method"]] = methods.get(row["payment_method"], 0) + row["total_cents"]
    daily = conn.execute(
        f"""SELECT substr(t.occurred_at,9,2) day,
          SUM(CASE WHEN t.kind='income' THEN t.amount_cents ELSE 0 END) incomes,
          SUM(CASE WHEN t.kind='expense' THEN t.amount_cents ELSE 0 END) expenses
          FROM transactions t WHERE {where} GROUP BY substr(t.occurred_at,9,2) ORDER BY day""", params
    ).fetchall()
    return {
        "period": f"{year:04d}-{month:02d}",
        "income_total": money(incomes), "expense_total": money(expenses), "monthly_result": money(incomes-expenses),
        "transaction_count": sum(r["quantity"] for r in rows),
        "expenses_by_category": [{"category": k, "amount": money(v)} for k,v in sorted(category.items(), key=lambda x:x[1], reverse=True)],
        "expenses_by_payment_method": [{"payment_method": k, "amount": money(v)} for k,v in sorted(methods.items(), key=lambda x:x[1], reverse=True)],
        "daily": [{"day": r["day"], "income": money(r["incomes"] or 0), "expense": money(r["expenses"] or 0)} for r in daily],
    }


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index(request: Request):
    user = auth.resolve_session(request.cookies.get(auth.SESSION_COOKIE))
    page = "index.html" if user else "auth.html"
    return (STATIC_DIR / page).read_text(encoding="utf-8")


class AuthSetup(BaseModel):
    display_name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=5, max_length=190)
    password: str = Field(min_length=10, max_length=128)


class AuthLogin(BaseModel):
    email: str = Field(min_length=5, max_length=190)
    password: str = Field(min_length=1, max_length=128)


class AuthRegister(AuthSetup):
    invite_code: str = Field(min_length=8, max_length=100)


def _set_login_cookie(response: Response, token: str) -> None:
    response.set_cookie(auth.SESSION_COOKIE, token, max_age=auth.SESSION_DAYS * 86400,
                        httponly=True, secure=os.getenv("LUCA_COOKIE_SECURE", "0") == "1",
                        samesite="strict", path="/")


@app.get("/auth/status", tags=["Autenticação"])
def auth_status(request: Request):
    user = auth.resolve_session(request.cookies.get(auth.SESSION_COOKIE))
    return {"setup_required": auth.user_count() == 0, "authenticated": bool(user),
            "user": ({"display_name": user["display_name"], "email": user["email"], "role": user["role"]} if user else None)}


@app.post("/auth/setup", tags=["Autenticação"])
def auth_setup(payload: AuthSetup):
    if auth.user_count() != 0:
        raise HTTPException(status_code=409, detail="A configuração inicial já foi concluída. Peça um convite a um administrador.")
    try:
        user = auth.create_user(payload.display_name, payload.email, payload.password, role="admin", migrate_legacy=True)
        token = auth.issue_session(user["id"])
        response = JSONResponse({"message": "Administrador criado.", "legacy_data_imported": user.get("legacy_data_imported", False)})
        _set_login_cookie(response, token)
        return response
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/auth/login", tags=["Autenticação"])
def auth_login(payload: AuthLogin, request: Request):
    client_ip = request.client.host if request.client else "desconhecido"
    # Throttle per e-mail+origin, so an attacker cannot lock the real owner out
    # from another address, and per origin with a higher ceiling.
    keys = (f"login:{payload.email.strip().casefold()}|{client_ip}",)
    wait = auth.login_retry_after(*keys)
    if wait:
        minutes = max(1, round(wait / 60))
        raise HTTPException(status_code=429, headers={"Retry-After": str(wait)},
                            detail=f"Muitas tentativas de login. Aguarde cerca de {plural(minutes, 'minuto', 'minutos')} e tente novamente.")
    user = auth.authenticate(payload.email, payload.password)
    if not user:
        auth.record_login_failure(*keys)
        raise HTTPException(status_code=401, detail="E-mail ou senha incorretos.")
    auth.clear_login_failures(*keys)
    token = auth.issue_session(user["id"])
    response = JSONResponse({"message": "Login realizado.", "user": {"display_name": user["display_name"], "email": user["email"], "role": user["role"]}})
    _set_login_cookie(response, token)
    return response


@app.post("/auth/register", tags=["Autenticação"])
def auth_register(payload: AuthRegister):
    try:
        user = auth.consume_invite(payload.invite_code, payload.display_name, payload.email, payload.password)
        token = auth.issue_session(user["id"])
        response = JSONResponse({"message": "Conta criada com sucesso."})
        _set_login_cookie(response, token)
        return response
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/auth/logout", tags=["Autenticação"])
def auth_logout(request: Request):
    auth.revoke_session(request.cookies.get(auth.SESSION_COOKIE))
    response = JSONResponse({"message": "Sessão encerrada."})
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return response


@app.get("/auth/me", tags=["Autenticação"])
def auth_me(request: Request):
    user = getattr(request.state, "current_user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Entre novamente.")
    return {"id": user["id"], "display_name": user["display_name"], "email": user["email"], "role": user["role"]}


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class UserActiveUpdate(BaseModel):
    active: bool


@app.post("/auth/password", tags=["Autenticação"])
def auth_change_password(payload: PasswordChange, request: Request):
    user = getattr(request.state, "current_user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Entre novamente.")
    try:
        auth.change_password(user["id"], payload.current_password, payload.new_password,
                             keep_token=request.cookies.get(auth.SESSION_COOKIE))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"message": "Senha alterada. Os outros dispositivos conectados foram desconectados."}


@app.patch("/auth/users/{user_id}", tags=["Usuários"])
def auth_update_user(user_id: str, payload: UserActiveUpdate, request: Request):
    user = getattr(request.state, "current_user", None)
    if not user or user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Somente administradores podem gerenciar usuários.")
    try:
        updated = auth.set_user_active(user_id, payload.active, acting_user_id=user["id"])
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    state = "reativado" if payload.active else "desativado. Os dados foram preservados"
    return {**updated, "active": bool(updated["active"]), "message": f"Acesso de {updated['display_name']} {state}."}


@app.post("/auth/invites", tags=["Usuários"])
def auth_create_invite(request: Request):
    user = getattr(request.state, "current_user", None)
    if not user or user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Somente administradores podem convidar usuários.")
    token, expires = auth.create_invite(user["id"])
    return {"invite_code": token, "expires_at": expires, "message": "Envie este código ao amigo. Ele só pode ser usado uma vez."}


@app.get("/auth/users", tags=["Usuários"])
def auth_list_users(request: Request):
    user = getattr(request.state, "current_user", None)
    if not user or user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Somente administradores podem consultar usuários.")
    return auth.list_users()


@app.post("/telegram/link-code", tags=["Telegram"])
def telegram_link_code(request: Request):
    user = getattr(request.state, "current_user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Entre novamente.")
    code, expires = auth.create_telegram_link_code(user["id"])
    return {"code": code, "expires_at": expires, "command": f"/vincular {code}"}


@app.get("/health", tags=["Sistema"])
def health():
    return {"status": "ok", "app": "Luca Assistente Financeiro", "version": APP_VERSION, "storage": "local SQLite"}


@app.get("/telegram/status", tags=["Telegram"])
def telegram_status(request: Request):
    bot = getattr(request.app.state, "telegram_bot", None)
    user = getattr(request.state, "current_user", None)
    linked = bool(user and auth.user_has_telegram_link(user["id"]))
    if bot is None:
        return {"enabled": bool(os.getenv("TELEGRAM_BOT_TOKEN")), "running": False, "user_linked": linked, "last_error": "O aplicativo ainda não iniciou o serviço Telegram."}
    return {**bot.status(), "user_linked": linked}


@app.get("/accounts", tags=["Contas"])
def list_accounts(include_inactive: bool = False):
    with get_connection() as conn:
        get_default_account_id(conn)
        where = "" if include_inactive else "WHERE active=1"
        rows = conn.execute(f"SELECT * FROM accounts {where} ORDER BY active DESC,is_default DESC,name COLLATE NOCASE").fetchall()
        result = []
        for row in rows:
            item = account_to_dict(conn, row)
            usage = account_reference_counts(conn, int(row["id"]))
            item["history_count"] = usage["total"]
            item["can_delete_permanently"] = not bool(row["active"]) and usage["total"] == 0
            item["history_references"] = usage
            result.append(item)
        return result


@app.get("/categories", tags=["Categorias"])
def list_categories(include_inactive: bool = False):
    with get_connection() as conn:
        ensure_categories_table(conn)
        where = "" if include_inactive else "WHERE c.active=1"
        rows = conn.execute(
            f"""SELECT c.*,
                (SELECT COUNT(*) FROM transactions t WHERE t.category=c.name COLLATE NOCASE) +
                (SELECT COUNT(*) FROM budgets b WHERE b.category=c.name COLLATE NOCASE) +
                (SELECT COUNT(*) FROM recurring_rules r WHERE r.category=c.name COLLATE NOCASE) AS usage_count
                FROM categories c {where} ORDER BY c.active DESC,c.name COLLATE NOCASE"""
        ).fetchall()
        return [{"id": r["id"], "name": r["name"], "active": bool(r["active"]), "usage_count": r["usage_count"]} for r in rows]


@app.post("/categories", tags=["Categorias"], status_code=201)
def create_category(payload: CategoryCreate):
    name = payload.name.strip()
    if len(name) < 2:
        raise HTTPException(status_code=422, detail="O nome da categoria precisa ter pelo menos 2 caracteres.")
    with get_connection() as conn:
        ensure_categories_table(conn)
        existing = conn.execute("SELECT * FROM categories WHERE name=? COLLATE NOCASE", (name,)).fetchone()
        if existing:
            if not existing["active"]:
                conn.execute("UPDATE categories SET active=1 WHERE id=?", (existing["id"],))
                return {"id": existing["id"], "name": existing["name"], "active": True, "message": "Categoria reativada."}
            raise HTTPException(status_code=409, detail="Já existe uma categoria com esse nome.")
        cur = conn.execute("INSERT INTO categories(name) VALUES(?)", (name,))
        return {"id": cur.lastrowid, "name": name, "active": True, "message": "Categoria cadastrada."}


@app.delete("/categories/{category_id}", tags=["Categorias"])
def archive_category(category_id: int):
    with get_connection() as conn:
        ensure_categories_table(conn)
        row = conn.execute("SELECT * FROM categories WHERE id=?", (category_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Categoria não encontrada.")
        conn.execute("UPDATE categories SET active=0 WHERE id=?", (category_id,))
        return {"message": "Categoria arquivada. Os lançamentos e relatórios anteriores foram preservados."}


@app.post("/categories/{category_id}/restore", tags=["Categorias"])
def restore_category(category_id: int):
    with get_connection() as conn:
        ensure_categories_table(conn)
        row = conn.execute("SELECT * FROM categories WHERE id=?", (category_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Categoria não encontrada.")
        conn.execute("UPDATE categories SET active=1 WHERE id=?", (category_id,))
        return {"id": row["id"], "name": row["name"], "active": True, "message": "Categoria reativada."}


@app.get("/payment-methods", tags=["Formas de pagamento"])
def list_payment_methods(include_inactive: bool = False):
    with get_connection() as conn:
        setting = conn.execute("SELECT value FROM settings WHERE key='default_payment_method_id'").fetchone()
        try:
            default_id = int(setting["value"]) if setting and str(setting["value"]).isdigit() else None
        except (TypeError, ValueError):
            default_id = None
        if not default_id or not conn.execute("SELECT 1 FROM payment_methods WHERE id=? AND active=1", (default_id,)).fetchone():
            debit = conn.execute("SELECT id FROM payment_methods WHERE code='debit' AND active=1 ORDER BY is_system DESC,id LIMIT 1").fetchone()
            default_id = int(debit["id"]) if debit else None
            if default_id is not None:
                conn.execute("INSERT INTO settings(key,value) VALUES('default_payment_method_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(default_id),))
        where = "" if include_inactive else "WHERE active=1"
        rows = conn.execute(f"SELECT * FROM payment_methods {where} ORDER BY active DESC,is_system DESC,name COLLATE NOCASE").fetchall()
        return [{"id": row["id"], "name": row["name"], "code": row["code"], "active": bool(row["active"]),
                 "is_system": bool(row["is_system"]), "is_default": bool(row["id"] == default_id)} for row in rows]


@app.post("/payment-methods", tags=["Formas de pagamento"], status_code=201)
def create_payment_method(payload: PaymentMethodCreate):
    with get_connection() as conn:
        try:
            cur = conn.execute("INSERT INTO payment_methods(name,code,is_system) VALUES(?, 'other', 0)", (payload.name.strip(),))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Já existe uma forma de pagamento com esse nome.") from exc
        row = conn.execute("SELECT * FROM payment_methods WHERE id=?", (cur.lastrowid,)).fetchone()
        return {"id": row["id"], "name": row["name"], "code": row["code"], "active": bool(row["active"]), "is_system": bool(row["is_system"])}


@app.patch("/payment-methods/{method_id}", tags=["Formas de pagamento"])
def update_payment_method(method_id: int, payload: PaymentMethodUpdate):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM payment_methods WHERE id=?", (method_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Forma de pagamento não encontrada.")
        data = payload.model_dump(exclude_unset=True)
        if row["is_system"] and "active" in data and not data["active"]:
            raise HTTPException(status_code=409, detail="As formas padrão não podem ser desativadas.")
        if not data:
            return {"id": row["id"], "name": row["name"], "code": row["code"], "active": bool(row["active"]), "is_system": bool(row["is_system"])}
        if "name" in data:
            data["name"] = data["name"].strip()
        cols = ",".join(f"{key}=?" for key in data)
        try:
            conn.execute(f"UPDATE payment_methods SET {cols} WHERE id=?", (*data.values(), method_id))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Já existe uma forma de pagamento com esse nome.") from exc
        updated = conn.execute("SELECT * FROM payment_methods WHERE id=?", (method_id,)).fetchone()
        return {"id": updated["id"], "name": updated["name"], "code": updated["code"], "active": bool(updated["active"]), "is_system": bool(updated["is_system"])}


@app.delete("/payment-methods/{method_id}", tags=["Formas de pagamento"])
def archive_payment_method(method_id: int):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM payment_methods WHERE id=?", (method_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Forma de pagamento não encontrada.")
        if row["is_system"]:
            raise HTTPException(status_code=409, detail="Débito, Crédito e Pix são formas padrão e não podem ser removidas.")
        conn.execute("UPDATE payment_methods SET active=0 WHERE id=?", (method_id,))
        return {"message": "Forma de pagamento arquivada. O histórico foi preservado."}


@app.get("/credit-payments", tags=["Crédito"])
def list_credit_payments():
    with get_connection() as conn:
        rows = conn.execute("""SELECT p.*,c.name credit_account_name,a.name from_account_name
            FROM credit_payments p JOIN accounts c ON c.id=p.credit_account_id JOIN accounts a ON a.id=p.from_account_id
            ORDER BY p.occurred_at DESC,p.id DESC LIMIT 200""").fetchall()
        return [{"id":r["id"],"credit_account_id":r["credit_account_id"],"credit_account":r["credit_account_name"],
                 "from_account_id":r["from_account_id"],"from_account":r["from_account_name"],"amount":money(r["amount_cents"]),
                 "occurred_at":r["occurred_at"],"description":r["description"]} for r in rows]


@app.delete("/credit-payments/{payment_id}", tags=["Crédito"])
def delete_credit_payment(payment_id: int):
    """Undo a fatura payment registered by mistake: the debt and the account balance return as before."""
    with get_connection() as conn:
        row = conn.execute("SELECT id FROM credit_payments WHERE id=?", (payment_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pagamento de fatura não encontrado.")
        conn.execute("DELETE FROM credit_payments WHERE id=?", (payment_id,))
        return {"message": "Pagamento de fatura excluído. A dívida do crédito e o saldo da conta foram recalculados."}


@app.post("/credit-payments", tags=["Crédito"], status_code=201)
def create_credit_payment(payload: CreditPaymentCreate):
    cents = to_cents(payload.amount)
    if cents <= 0:
        raise HTTPException(status_code=422, detail="O valor precisa ser maior que zero.")
    with get_connection() as conn:
        credit_account = get_account_or_404(conn, payload.credit_account_id)
        payment_account = get_account_or_404(conn, payload.from_account_id)
        if credit_account["account_type"] == "credit_card":
            # Older card accounts are already represented by their own balance and can be settled via transfer.
            raise HTTPException(status_code=422, detail="Contas de cartão antigas devem ser liquidadas por transferência entre contas.")
        if payment_account["account_type"] == "credit_card":
            raise HTTPException(status_code=422, detail="Escolha uma conta bancária como origem do pagamento.")
        payment_date = payload.occurred_at or date.today()
        payment_cutoff = payment_date.isoformat()
        outstanding = conn.execute("""SELECT COALESCE(SUM(CASE WHEN t.kind='expense' THEN t.amount_cents ELSE -t.amount_cents END),0) total
            FROM transactions t WHERE t.account_id=? AND t.payment_method='credit'
              AND (substr(t.occurred_at,1,10)<=? OR t.installment_group_id IS NOT NULL)""",
            (payload.credit_account_id, payment_cutoff)).fetchone()["total"]
        already_paid = conn.execute("SELECT COALESCE(SUM(amount_cents),0) total FROM credit_payments WHERE credit_account_id=? AND substr(occurred_at,1,10)<=?", (payload.credit_account_id, payment_cutoff)).fetchone()["total"]
        remaining = max(0, int(outstanding or 0) - int(already_paid or 0))
        if cents > remaining:
            raise HTTPException(status_code=422, detail=f"O pagamento não pode ultrapassar a dívida registrada até {payment_cutoff}: R$ {format_brl(Decimal(remaining)/100)}.")
        cur = conn.execute("INSERT INTO credit_payments(credit_account_id,from_account_id,amount_cents,occurred_at,description) VALUES(?,?,?,?,?)",
                           (payload.credit_account_id,payload.from_account_id,cents,payment_cutoff+"T12:00:00",payload.description.strip()))
        return {"id":cur.lastrowid,"message":"Pagamento de fatura registrado sem duplicar a despesa original.","amount":money(cents),
                "credit_account":credit_account["name"],"from_account":payment_account["name"]}


@app.post("/accounts", tags=["Contas"], status_code=201)
def create_account(payload: AccountCreate):
    if not payload.initial_balance.is_finite() or not payload.credit_limit.is_finite():
        raise HTTPException(status_code=422, detail="Informe valores monetários válidos.")
    if payload.account_type != "credit_card" and payload.credit_limit != 0 and not payload.closing_day:
        raise HTTPException(status_code=422, detail="Para informar o limite do cartão, preencha também o dia de fechamento da fatura.")
    initial = to_cents(payload.initial_balance)
    limit = to_cents(payload.credit_limit)
    if payload.account_type == "credit_card" and (initial < 0 or limit < 0):
        raise HTTPException(status_code=422, detail="Dívida e limite inicial não podem ser negativos.")
    with get_connection() as conn:
        had_default_account = get_default_account_id(conn) is not None
        if payload.is_default and payload.account_type == "credit_card":
            raise HTTPException(status_code=422, detail="Cartões de crédito não podem ser a conta padrão de novos lançamentos.")
        try:
            cursor = conn.execute(
                """INSERT INTO accounts(name,account_type,initial_balance_cents,credit_limit_cents,closing_day,due_day,default_payment_method_id)
                   VALUES(?,?,?,?,?,?,?)""",
                (payload.name.strip(), payload.account_type, initial, limit, payload.closing_day, payload.due_day,
                 _validate_account_payment_method(conn, payload.default_payment_method_id, payload.account_type)),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Já existe uma conta com esse nome.") from exc
        if payload.is_default or (not had_default_account and payload.account_type != "credit_card"):
            set_default_account(conn, cursor.lastrowid)
        row = conn.execute("SELECT * FROM accounts WHERE id=?", (cursor.lastrowid,)).fetchone()
        return account_to_dict(conn, row)


@app.patch("/accounts/{account_id}", tags=["Contas"])
def update_account(account_id: int, payload: AccountUpdate):
    with get_connection() as conn:
        account = get_account_or_404(conn, account_id)
        data = payload.model_dump(exclude_unset=True)
        if "name" in data:
            data["name"] = data["name"].strip()
        if "credit_limit" in data:
            limit_cents = to_cents(Decimal(str(data.pop("credit_limit") or 0)))
            closing = data["closing_day"] if "closing_day" in data else account["closing_day"]
            if limit_cents and account["account_type"] != "credit_card" and not closing:
                raise HTTPException(status_code=422, detail="Para informar o limite do cartão, preencha também o dia de fechamento da fatura.")
            data["credit_limit_cents"] = limit_cents
        if "account_type" in data:
            if data["account_type"] is None:
                raise HTTPException(status_code=422, detail="Escolha o tipo da conta.")
            if account["account_type"] == "credit_card":
                raise HTTPException(status_code=422, detail="O tipo de um cartão antigo não pode ser alterado.")
        if "initial_balance" in data:
            raw_initial = data.pop("initial_balance")
            if raw_initial is None or not raw_initial.is_finite() or abs(raw_initial) > Decimal("999999999.99"):
                raise HTTPException(status_code=422, detail="Informe um saldo inicial válido.")
            initial_cents = to_cents(raw_initial)
            if account["account_type"] == "credit_card" and initial_cents < 0:
                raise HTTPException(status_code=422, detail="A dívida inicial de um cartão não pode ser negativa.")
            data["initial_balance_cents"] = initial_cents
        if "active" in data and not data["active"] and account["is_default"]:
            set_default_account(conn, None)
        is_default = data.pop("is_default", None)
        if "default_payment_method_id" in data:
            data["default_payment_method_id"] = _validate_account_payment_method(
                conn, data["default_payment_method_id"], data.get("account_type") or account["account_type"])
        if data:
            columns = ",".join(f"{key}=?" for key in data)
            try:
                conn.execute(f"UPDATE accounts SET {columns} WHERE id=?", (*data.values(), account_id))
            except sqlite3.IntegrityError as exc:
                raise HTTPException(status_code=409, detail="Já existe uma conta com esse nome.") from exc
        if is_default is True:
            if account["account_type"] == "credit_card":
                raise HTTPException(status_code=422, detail="Cartões de crédito não podem ser a conta padrão de novos lançamentos.")
            set_default_account(conn, account_id)
        elif is_default is False and account["is_default"]:
            set_default_account(conn, None)
        row = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        return account_to_dict(conn, row)


@app.delete("/accounts/{account_id}", tags=["Contas"])
def archive_account(account_id: int):
    with get_connection() as conn:
        account = get_account_or_404(conn, account_id)
        current = account_to_dict(conn, account)
        if current["balance_cents"] != 0:
            raise HTTPException(
                status_code=409,
                detail="Esta conta ainda tem saldo ou dívida. Zere o saldo antes de arquivar para não ocultar valores do patrimônio consolidado.",
            )
        today = date.today().isoformat()
        future_activity = (
            conn.execute("SELECT COUNT(*) FROM transactions WHERE account_id=? AND substr(occurred_at,1,10)>?", (account_id, today)).fetchone()[0]
            + conn.execute("SELECT COUNT(*) FROM transfers WHERE (from_account_id=? OR to_account_id=?) AND substr(occurred_at,1,10)>?", (account_id, account_id, today)).fetchone()[0]
            + conn.execute("SELECT COUNT(*) FROM credit_payments WHERE (credit_account_id=? OR from_account_id=?) AND substr(occurred_at,1,10)>?", (account_id, account_id, today)).fetchone()[0]
            + conn.execute("SELECT COUNT(*) FROM recurring_rules WHERE account_id=? AND active=1 AND next_due_date>?", (account_id, today)).fetchone()[0]
        )
        if future_activity:
            raise HTTPException(
                status_code=409,
                detail="Esta conta possui movimentações ou recorrências futuras. Cancele ou transfira esses registros antes de arquivar a conta.",
            )
        was_default = bool(account["is_default"])
        conn.execute("UPDATE accounts SET active=0,is_default=0 WHERE id=?", (account_id,))
        if was_default:
            replacement = conn.execute(
                "SELECT id FROM accounts WHERE active=1 AND account_type<>'credit_card' ORDER BY id LIMIT 1"
            ).fetchone()
            if replacement:
                set_default_account(conn, int(replacement["id"]))
        return {"message": f"Conta {account['name']} arquivada. O histórico foi preservado."}


@app.post("/accounts/{account_id}/restore", tags=["Contas"])
def restore_account(account_id: int):
    with get_connection() as conn:
        account = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if not account:
            raise HTTPException(status_code=404, detail="Conta não encontrada.")
        if account["active"]:
            return {"id": account_id, "message": "A conta já está ativa."}
        conn.execute("UPDATE accounts SET active=1 WHERE id=?", (account_id,))
        if account["account_type"] != "credit_card" and get_default_account_id(conn) is None:
            set_default_account(conn, account_id)
        return {"id": account_id, "message": f"Conta {account['name']} restaurada."}


@app.delete("/accounts/{account_id}/permanent", tags=["Contas"])
def permanently_delete_account(account_id: int):
    with get_connection() as conn:
        account = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if not account:
            raise HTTPException(status_code=404, detail="Conta não encontrada.")
        if account["active"]:
            raise HTTPException(status_code=409, detail="Arquive a conta antes de excluí-la permanentemente.")
        usage = account_reference_counts(conn, account_id)
        if usage["total"]:
            details = []
            for key, one, many in (("transactions", "lançamento", "lançamentos"), ("transfers", "transferência", "transferências"),
                                   ("recurrences", "recorrência", "recorrências"), ("credit_payments", "pagamento de fatura", "pagamentos de fatura")):
                if usage[key]:
                    details.append(plural(usage[key], one, many))
            raise HTTPException(
                status_code=409,
                detail="Esta conta possui histórico vinculado (" + ", ".join(details) + "). Para preservar seu histórico financeiro, ela não pode ser excluída permanentemente.",
            )
        conn.execute("DELETE FROM accounts WHERE id=? AND active=0", (account_id,))
        return {"id": account_id, "message": f"Conta {account['name']} excluída permanentemente."}


@app.post("/transactions", tags=["Lançamentos"], status_code=201)
def create_transaction(payload: TransactionCreate):
    with get_connection() as conn:
        items = create_transaction_rows(conn, payload.model_dump())
        installment_amount_cents = int(items[0]["amount_cents"]) if items else 0
        total_amount_cents = sum(int(item["amount_cents"]) for item in items)
        total_contract = int(payload.installments_total)
        message = (
            "Lançamento registrado." if total_contract == 1 else
            f"Compra parcelada registrada: {total_contract}x de R$ "
            f"{format_brl(Decimal(installment_amount_cents) / 100)}."
        )
        return {"count": len(items), "items": items, "installment_amount": money(installment_amount_cents),
                "total_amount": money(total_amount_cents), "remaining_amount": money(total_amount_cents), "message": message,
                "budget_alert": budget_alert_for(conn, items)}


@app.get("/transactions", tags=["Lançamentos"])
def list_transactions(
    account_id: int | None = None,
    kind: Literal["income", "expense"] | None = None,
    category: str | None = None,
    payment_method_id: int | None = Query(default=None, ge=1),
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    start_date: date | None = None,
    end_date: date | None = None,
    search: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
):
    conditions: list[str] = []
    params: list[Any] = []
    if account_id:
        conditions.append("t.account_id=?"); params.append(account_id)
    if kind:
        conditions.append("t.kind=?"); params.append(kind)
    if category:
        conditions.append("(t.category=? COLLATE NOCASE OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND s.category=? COLLATE NOCASE))")
        params.extend([category, category])
    if year:
        conditions.append("substr(t.occurred_at,1,4)=?"); params.append(f"{year:04d}")
    if month:
        conditions.append("substr(t.occurred_at,6,2)=?"); params.append(f"{month:02d}")
    if start_date:
        conditions.append("date(t.occurred_at)>=?"); params.append(start_date.isoformat())
    if end_date:
        conditions.append("date(t.occurred_at)<=?"); params.append(end_date.isoformat())
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="A data inicial precisa ser anterior à data final.")
    if search:
        conditions.append("(t.description LIKE ? OR t.category LIKE ? OR a.name LIKE ? OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND (s.description LIKE ? OR s.category LIKE ?)))")
        term = f"%{search}%"; params.extend([term, term, term, term, term])
    with get_connection() as conn:
        if payment_method_id:
            selected_method = conn.execute("SELECT id,code FROM payment_methods WHERE id=?", (payment_method_id,)).fetchone()
            if not selected_method:
                raise HTTPException(status_code=422, detail="Forma de pagamento não encontrada.")
            if selected_method["code"] in {"debit", "credit", "pix"}:
                conditions.append("(t.payment_method_id=? OR (t.payment_method_id IS NULL AND t.payment_method=?))")
                params.extend([payment_method_id, selected_method["code"]])
            else:
                conditions.append("t.payment_method_id=?")
                params.append(payment_method_id)
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        rows = conn.execute(
            f"""SELECT t.*,a.name account_name,a.account_type,COALESCE(pm.name,CASE t.payment_method WHEN 'debit' THEN 'Débito' WHEN 'credit' THEN 'Crédito' WHEN 'pix' THEN 'Pix' WHEN 'cash' THEN 'Dinheiro' WHEN 'boleto' THEN 'Boleto' WHEN 'transfer' THEN 'Transferência' ELSE 'Não informado' END) payment_method_display,
                (SELECT COUNT(*) FROM transaction_splits s WHERE s.transaction_id=t.id) split_count
                FROM transactions t JOIN accounts a ON a.id=t.account_id LEFT JOIN payment_methods pm ON pm.id=t.payment_method_id
                {where} ORDER BY t.occurred_at DESC,t.id DESC LIMIT ?""", (*params, limit)
        ).fetchall()
        return [transaction_to_dict(row) for row in rows]


@app.get("/transactions/page", tags=["Lançamentos"])
def page_transactions(
    account_id: int | None = None,
    kind: Literal["income", "expense"] | None = None,
    category: str | None = None,
    payment_method_id: int | None = Query(default=None, ge=1),
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    start_date: date | None = None,
    end_date: date | None = None,
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=10, le=100),
):
    conditions: list[str] = []
    params: list[Any] = []
    if account_id:
        conditions.append("t.account_id=?"); params.append(account_id)
    if kind:
        conditions.append("t.kind=?"); params.append(kind)
    if category:
        conditions.append("(t.category=? COLLATE NOCASE OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND s.category=? COLLATE NOCASE))")
        params.extend([category, category])
    if year:
        conditions.append("substr(t.occurred_at,1,4)=?"); params.append(f"{year:04d}")
    if month:
        conditions.append("substr(t.occurred_at,6,2)=?"); params.append(f"{month:02d}")
    if start_date:
        conditions.append("date(t.occurred_at)>=?"); params.append(start_date.isoformat())
    if end_date:
        conditions.append("date(t.occurred_at)<=?"); params.append(end_date.isoformat())
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="A data inicial precisa ser anterior à data final.")
    if search:
        conditions.append("(t.description LIKE ? OR t.category LIKE ? OR a.name LIKE ? OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND (s.description LIKE ? OR s.category LIKE ?)))")
        term = f"%{search}%"; params.extend([term, term, term, term, term])
    with get_connection() as conn:
        if payment_method_id:
            selected_method = conn.execute("SELECT id,code FROM payment_methods WHERE id=?", (payment_method_id,)).fetchone()
            if not selected_method:
                raise HTTPException(status_code=422, detail="Forma de pagamento não encontrada.")
            if selected_method["code"] in {"debit", "credit", "pix"}:
                conditions.append("(t.payment_method_id=? OR (t.payment_method_id IS NULL AND t.payment_method=?))")
                params.extend([payment_method_id, selected_method["code"]])
            else:
                conditions.append("t.payment_method_id=?")
                params.append(payment_method_id)
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        summary = conn.execute(
            f"""SELECT COUNT(*) n,
                COALESCE(SUM(CASE WHEN t.kind='income' THEN t.amount_cents END),0) income,
                COALESCE(SUM(CASE WHEN t.kind='expense' THEN t.amount_cents END),0) expense
                FROM transactions t JOIN accounts a ON a.id=t.account_id {where}""", params
        ).fetchone()
        total = int(summary["n"])
        total_pages = max(1, (total + page_size - 1) // page_size)
        page = min(page, total_pages)
        offset = (page - 1) * page_size
        rows = conn.execute(
            f"""SELECT t.*,a.name account_name,a.account_type,
                COALESCE(pm.name,CASE t.payment_method WHEN 'debit' THEN 'Débito' WHEN 'credit' THEN 'Crédito' WHEN 'pix' THEN 'Pix' WHEN 'cash' THEN 'Dinheiro' WHEN 'boleto' THEN 'Boleto' WHEN 'transfer' THEN 'Transferência' ELSE 'Não informado' END) payment_method_display,
                (SELECT COUNT(*) FROM transaction_splits s WHERE s.transaction_id=t.id) split_count
                FROM transactions t JOIN accounts a ON a.id=t.account_id LEFT JOIN payment_methods pm ON pm.id=t.payment_method_id
                {where} ORDER BY t.occurred_at DESC,t.id DESC LIMIT ? OFFSET ?""", (*params, page_size, offset)
        ).fetchall()
        return {"items": [transaction_to_dict(row) for row in rows], "total": total,
                "page": page, "page_size": page_size, "total_pages": total_pages,
                # Totals of the whole filter (every page), for the summary above the list.
                "income_total": money(summary["income"]), "expense_total": money(summary["expense"]),
                "net_total": money(summary["income"] - summary["expense"])}


class TransactionBulk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(min_length=1, max_length=500)
    action: Literal["delete", "update"]
    category: str | None = Field(default=None, min_length=2, max_length=60)
    occurred_on: date | None = None
    account_id: int | None = Field(default=None, gt=0)


@app.post("/transactions/bulk", tags=["Lançamentos"])
def bulk_transactions(payload: TransactionBulk):
    """Apply one action to several selected transactions; each one is validated on its own."""
    if payload.action == "update" and not (payload.category or payload.occurred_on or payload.account_id):
        raise HTTPException(status_code=422, detail="Escolha o que alterar: categoria, data ou conta.")
    done, failed = 0, []
    for transaction_id in dict.fromkeys(payload.ids):
        try:
            if payload.action == "delete":
                delete_transaction(transaction_id)
            else:
                patch: dict[str, Any] = {}
                if payload.category:
                    patch["category"] = payload.category.strip()
                if payload.account_id:
                    patch["account_id"] = payload.account_id
                if payload.occurred_on:
                    with get_connection() as conn:
                        row = conn.execute("SELECT occurred_at FROM transactions WHERE id=?", (transaction_id,)).fetchone()
                    if not row:
                        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
                    clock = str(row["occurred_at"])[11:19] if len(str(row["occurred_at"])) >= 19 else "12:00:00"
                    patch["occurred_at"] = f"{payload.occurred_on.isoformat()}T{clock}"
                update_transaction(transaction_id, patch)
            done += 1
        except HTTPException as exc:
            failed.append({"id": transaction_id, "detail": exc.detail})
    verb = "excluído" if payload.action == "delete" else "atualizado"
    message = f"{done} lançamento{'s' if done != 1 else ''} {verb}{'s' if done != 1 else ''}."
    if failed:
        message += f" {len(failed)} não {'puderam' if len(failed) != 1 else 'pôde'} ser alterado{'s' if len(failed) != 1 else ''}: {failed[0]['detail']}"
    return {"done": done, "failed": failed, "message": message}


@app.get("/transactions/similar", tags=["Lançamentos"])
def similar_transactions(account_id: int = Query(gt=0, lt=2**63), amount: str = Query(max_length=30),
                         occurred_on: date = Query(), kind: Literal["income", "expense"] = "expense",
                         exclude_id: int | None = Query(default=None, gt=0, lt=2**63)):
    """Possible duplicates: same account, type and amount within two days."""
    try:
        cents = to_cents(_positive_money(Decimal(amount.replace(",", "."))))
    except (InvalidOperation, ValueError):
        return []
    start, end = occurred_on - timedelta(days=2), occurred_on + timedelta(days=2)
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT id,description,occurred_at,amount_cents FROM transactions
               WHERE account_id=? AND kind=? AND amount_cents=? AND substr(occurred_at,1,10) BETWEEN ? AND ? AND id<>?
               ORDER BY ABS(julianday(substr(occurred_at,1,10))-julianday(?)),id DESC LIMIT 3""",
            (account_id, kind, cents, start.isoformat(), end.isoformat(), exclude_id or 0, occurred_on.isoformat())).fetchall()
    return [{"id": r["id"], "description": r["description"], "date": str(r["occurred_at"])[:10], "amount": money(r["amount_cents"])} for r in rows]


@app.get("/transactions/{transaction_id}", tags=["Lançamentos"])
def get_transaction_detail(transaction_id: int):
    with get_connection() as conn:
        row = conn.execute(
            """SELECT t.*,a.name account_name,a.account_type,
               COALESCE(pm.name,CASE t.payment_method WHEN 'debit' THEN 'Débito' WHEN 'credit' THEN 'Crédito' WHEN 'pix' THEN 'Pix' WHEN 'cash' THEN 'Dinheiro' WHEN 'boleto' THEN 'Boleto' WHEN 'transfer' THEN 'Transferência' ELSE 'Não informado' END) payment_method_display,
               (SELECT COUNT(*) FROM transaction_splits s WHERE s.transaction_id=t.id) split_count
               FROM transactions t JOIN accounts a ON a.id=t.account_id
               LEFT JOIN payment_methods pm ON pm.id=t.payment_method_id WHERE t.id=?""",
            (transaction_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        return transaction_to_dict(row)


@app.get("/transactions/{transaction_id}/installments", tags=["Lançamentos"])
def get_transaction_installments(transaction_id: int):
    with get_connection() as conn:
        current = conn.execute("SELECT installment_group_id FROM transactions WHERE id=?", (transaction_id,)).fetchone()
        if current is None:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        group_id = current["installment_group_id"]
        if not group_id:
            raise HTTPException(status_code=422, detail="Este lançamento não pertence a um parcelamento.")
        rows = conn.execute(
            """SELECT t.*,a.name account_name,a.account_type,
               COALESCE(pm.name,CASE t.payment_method WHEN 'debit' THEN 'Débito' WHEN 'credit' THEN 'Crédito' WHEN 'pix' THEN 'Pix' WHEN 'cash' THEN 'Dinheiro' WHEN 'boleto' THEN 'Boleto' WHEN 'transfer' THEN 'Transferência' ELSE 'Não informado' END) payment_method_display,
               (SELECT COUNT(*) FROM transaction_splits s WHERE s.transaction_id=t.id) split_count
               FROM transactions t JOIN accounts a ON a.id=t.account_id
               LEFT JOIN payment_methods pm ON pm.id=t.payment_method_id
               WHERE t.installment_group_id=? ORDER BY t.installment_number,t.id""",
            (group_id,),
        ).fetchall()
        return [transaction_to_dict(row) for row in rows]


@app.get("/transactions/{transaction_id}/splits", tags=["Lançamentos"])
def get_transaction_splits(transaction_id: int):
    with get_connection() as conn:
        transaction = conn.execute(
            "SELECT id,description,amount_cents,installment_group_id,is_opening_balance FROM transactions WHERE id=?",
            (transaction_id,),
        ).fetchone()
        if transaction is None:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        rows = conn.execute(
            "SELECT id,description,category,amount_cents FROM transaction_splits WHERE transaction_id=? ORDER BY id",
            (transaction_id,),
        ).fetchall()
        return {"transaction_id": transaction_id, "description": transaction["description"],
                "amount": money(transaction["amount_cents"]),
                "items": [{"id": row["id"], "description": row["description"],
                           "category": row["category"], "amount": money(row["amount_cents"])} for row in rows]}


@app.put("/transactions/{transaction_id}/splits", tags=["Lançamentos"])
def update_transaction_splits(transaction_id: int, payload: TransactionSplitsUpdate):
    with get_connection() as conn:
        transaction = conn.execute("SELECT * FROM transactions WHERE id=?", (transaction_id,)).fetchone()
        if transaction is None:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        if transaction["installment_group_id"]:
            raise HTTPException(status_code=422, detail="Para dividir um gasto, escolha uma movimentação simples, fora de um parcelamento.")
        if bool(transaction["is_opening_balance"]):
            raise HTTPException(status_code=422, detail="O saldo inicial de fatura não pode ser dividido em categorias.")
        items = []
        total_cents = 0
        for item in payload.items:
            amount_cents = to_cents(item.amount)
            if amount_cents <= 0:
                raise HTTPException(status_code=422, detail="Cada parte precisa ter um valor maior que zero.")
            description = item.description.strip()
            category = item.category.strip()
            if len(description) < 2 or len(category) < 2:
                raise HTTPException(status_code=422, detail="Informe descrição e categoria em cada parte.")
            items.append((description[:160], category[:60], amount_cents))
            total_cents += amount_cents
        if total_cents != int(transaction["amount_cents"]):
            difference = int(transaction["amount_cents"]) - total_cents
            direction = "faltam" if difference > 0 else "sobram"
            raise HTTPException(status_code=422, detail=f"A divisão precisa somar exatamente {money(transaction['amount_cents'])}. {direction.capitalize()} {money(abs(difference))}.")
        conn.execute("DELETE FROM transaction_splits WHERE transaction_id=?", (transaction_id,))
        conn.executemany(
            "INSERT INTO transaction_splits(transaction_id,description,category,amount_cents) VALUES(?,?,?,?)",
            [(transaction_id, description, category, amount) for description, category, amount in items],
        )
        return {"transaction_id": transaction_id, "split_count": len(items),
                "total": money(total_cents), "message": "Divisão salva. O saldo da conta não foi alterado."}


@app.delete("/transactions/{transaction_id}/splits", tags=["Lançamentos"])
def delete_transaction_splits(transaction_id: int):
    with get_connection() as conn:
        transaction = conn.execute("SELECT id FROM transactions WHERE id=?", (transaction_id,)).fetchone()
        if transaction is None:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        conn.execute("DELETE FROM transaction_splits WHERE transaction_id=?", (transaction_id,))
        return {"message": "Divisão removida. A categoria original voltou a ser usada nos relatórios."}


def _clean_transaction_patch(data: dict[str, Any]) -> dict[str, Any]:
    """Validate the free-form PATCH body so bad input becomes a clear 422, never corrupt rows."""
    def fail(message: str):
        raise HTTPException(status_code=422, detail=message)

    if "amount" in data:
        try:
            amount = Decimal(str(data["amount"]).strip().replace(",", "."))
        except (InvalidOperation, ValueError):
            fail("Informe um valor numérico válido.")
        if not amount.is_finite() or amount <= 0 or amount > Decimal("999999999.99"):
            fail("O valor precisa ser maior que zero.")
        data["amount"] = amount
    if "occurred_at" in data:
        raw = data["occurred_at"]
        try:
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError
            datetime.fromisoformat(raw.strip())
        except ValueError:
            fail("Informe uma data válida.")
        data["occurred_at"] = raw.strip()
    for key, label, low, high in (("description", "A descrição", 2, 160), ("category", "A categoria", 2, 60)):
        if key in data:
            value = str(data[key] if data[key] is not None else "").strip()
            if not low <= len(value) <= high:
                fail(f"{label} precisa ter de {low} a {high} caracteres.")
            data[key] = value
    if "notes" in data and data["notes"] is not None:
        data["notes"] = str(data["notes"]).strip()[:500] or None
    if "kind" in data and data["kind"] not in ("income", "expense"):
        fail("Tipo de lançamento inválido.")
    for key in ("account_id", "payment_method_id", "installments_total"):
        if key in data and data[key] is not None:
            try:
                data[key] = int(data[key])
            except (TypeError, ValueError):
                fail("Identificador inválido no lançamento.")
    if data.get("account_id", 1) is None:
        fail("Escolha uma conta para o lançamento.")
    if "payment_method_id" in data and not data["payment_method_id"]:
        # An empty select (e.g. the transaction keeps an archived method) means "unchanged".
        data.pop("payment_method_id")
    return data


@app.patch("/transactions/{transaction_id}", tags=["Lançamentos"])
def update_transaction(transaction_id: int, payload: dict[str, Any] = Body(...)):
    apply_to_group = bool(payload.get("apply_to_installment_group", False))
    allowed = {"description", "category", "notes", "occurred_at", "amount", "account_id", "kind",
               "payment_method", "payment_method_id", "installments_total", "installment_amount_mode",
               "is_opening_balance"}
    data = {k: v for k, v in payload.items() if k in allowed}
    if not data:
        raise HTTPException(status_code=422, detail="Nenhum campo editável foi informado.")
    data = _clean_transaction_patch(data)

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM transactions WHERE id=?", (transaction_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        linked_settlement = conn.execute(
            "SELECT id FROM friend_settlements WHERE transaction_id=? LIMIT 1", (transaction_id,)
        ).fetchone()
        if linked_settlement:
            protected_fields = {
                "amount", "kind", "account_id", "payment_method", "payment_method_id",
                "occurred_at", "installments_total", "installment_amount_mode", "is_opening_balance",
            }
            if protected_fields.intersection(data):
                raise HTTPException(
                    status_code=409,
                    detail="Este lançamento está vinculado a um pagamento/recebimento de Devendo / A receber. Para preservar o histórico, valor, data, conta e forma de pagamento não podem ser alterados aqui.",
                )

        group_id = row["installment_group_id"]
        has_splits = conn.execute("SELECT 1 FROM transaction_splits WHERE transaction_id=? LIMIT 1", (transaction_id,)).fetchone()
        if has_splits and "amount" in data and to_cents(Decimal(str(data["amount"]))) != int(row["amount_cents"]):
            raise HTTPException(status_code=422, detail="Este lançamento está dividido. Remova ou ajuste a divisão antes de alterar o valor total.")
        group_rows = []
        if apply_to_group:
            if not group_id:
                raise HTTPException(status_code=422, detail="Este lançamento não pertence a uma compra parcelada.")
            group_rows = conn.execute(
                "SELECT * FROM transactions WHERE installment_group_id=? ORDER BY installment_number,id", (group_id,)
            ).fetchall()
            if not group_rows:
                raise HTTPException(status_code=409, detail="As parcelas desta compra não foram encontradas.")

            first = group_rows[0]
            installments = int(data.get("installments_total") or first["installments_total"] or len(group_rows))
            # Preserve the installment numbers already stored. This keeps legacy purchases
            # such as 5/12..12/12 editable without asking users for a "next" or "remaining" count.
            installment_numbers = [int(item["installment_number"] or index + 1)
                                   for index, item in enumerate(group_rows)]
            if installments < 1 or installments > 120 or not installment_numbers:
                raise HTTPException(status_code=422, detail="A compra pode ter de 1 a 120 parcelas.")
            if any(number < 1 or number > installments for number in installment_numbers):
                raise HTTPException(status_code=422, detail="A sequência salva desta compra está inconsistente.")
            account_id = int(data.get("account_id", first["account_id"]))
            if account_id == int(first["account_id"]):
                account = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            else:
                account = get_account_or_404(conn, account_id)
            kind = data.get("kind", first["kind"])
            method = data.get("payment_method", first["payment_method"])
            method_id = data.get("payment_method_id", first["payment_method_id"] if "payment_method_id" in first.keys() else None)
            if method_id:
                pm = conn.execute("SELECT * FROM payment_methods WHERE id=? AND active=1", (int(method_id),)).fetchone()
                if not pm:
                    raise HTTPException(status_code=422, detail="Forma de pagamento inválida ou inativa.")
                method = pm["code"]
                method_id = pm["id"]
            if kind != "expense" or method != "credit":
                raise HTTPException(status_code=422, detail="Compras parceladas precisam continuar como despesas no crédito.")
            if account["account_type"] == "credit_card" and method != "credit":
                raise HTTPException(status_code=422, detail="Para uma conta de cartão antiga, use Crédito.")
            entered_cents = to_cents(Decimal(str(data["amount"]))) if "amount" in data else int(first["amount_cents"])
            if entered_cents <= 0:
                raise HTTPException(status_code=422, detail="O valor informado precisa ser maior que zero.")
            amount_mode = data.get("installment_amount_mode", "per_installment")
            if amount_mode == "purchase_total":
                base, remainder_cents = divmod(entered_cents, installments)
                installment_values = [base + (1 if number <= remainder_cents else 0)
                                      for number in installment_numbers]
            else:
                installment_values = [entered_cents] * len(group_rows)
            if any(value <= 0 for value in installment_values):
                raise HTTPException(status_code=422, detail="O valor total é muito baixo para a quantidade de parcelas informada.")
            start_value = as_iso(data.get("occurred_at", first["occurred_at"]))
            start_date = datetime.fromisoformat(start_value).date()
            old_description = str(first["description"])
            old_description = re.sub(r"\s+\(\d+/\d+\)$", "", old_description)
            description = str(data.get("description", old_description)).strip()
            if len(description) < 2:
                raise HTTPException(status_code=422, detail="A descrição precisa ter pelo menos 2 caracteres.")
            category = str(data.get("category", first["category"]) or "Outros").strip()
            notes = data.get("notes", first["notes"])

            # Rebuild the existing schedule while preserving its original installment numbers.
            for index, actual_number in enumerate(installment_numbers):
                due_date = month_add(start_date, index)
                installment_description = f"{description} ({actual_number}/{installments})"
                values = (account_id, kind, installment_values[index], installment_description[:160], category, method,
                          method_id, due_date.isoformat() + "T12:00:00", notes, group_id, actual_number, installments,
                          0)
                conn.execute(
                    """UPDATE transactions SET account_id=?,kind=?,amount_cents=?,description=?,category=?,
                       payment_method=?,payment_method_id=?,occurred_at=?,notes=?,installment_group_id=?,installment_number=?,installments_total=?,is_opening_balance=?
                       WHERE id=?""", (*values, group_rows[index]["id"])
                )
            updated = conn.execute(
                "SELECT t.*,a.name account_name,a.account_type FROM transactions t JOIN accounts a ON a.id=t.account_id WHERE t.id=?",
                (group_rows[0]["id"],),
            ).fetchone()
            if "category" in data and str(data["category"]).strip() != str(first["category"]).strip():
                save_category_preference(conn, description, category)
            total_cents = sum(installment_values)
            first_amount = installment_values[0]
            first_number = installment_numbers[0]
            last_number = installment_numbers[-1]
            if first_number == 1 and last_number == installments and len(installment_numbers) == installments:
                message = (
                    f"Compra atualizada: {installments}x de R$ {format_brl(Decimal(first_amount) / 100)} "
                    f"(total R$ {format_brl(Decimal(total_cents) / 100)})."
                )
            else:
                message = "Compra parcelada atualizada. A sequência original foi preservada."
            return {"item": transaction_to_dict(updated), "message": message,
                    "updated_installments": len(installment_numbers), "installment_amount": money(first_amount),
                    "total_amount": money(total_cents), "remaining_amount": money(total_cents)}

        # Editing a single non-grouped transaction (or one installment only).
        data.pop("installments_total", None)
        data.pop("installment_amount_mode", None)
        if "occurred_at" in data:
            data["occurred_at"] = as_iso(data["occurred_at"])
        if "amount" in data:
            cents = to_cents(Decimal(str(data.pop("amount"))))
            if cents <= 0:
                raise HTTPException(status_code=422, detail="O valor precisa ser maior que zero.")
            data["amount_cents"] = cents
        account_id = int(data.get("account_id", row["account_id"]))
        if account_id == int(row["account_id"]):
            # Keeping the current (possibly archived) account must not block editing other fields.
            account = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        else:
            account = get_account_or_404(conn, account_id)
        if data.get("kind", row["kind"]) not in ("income", "expense"):
            raise HTTPException(status_code=422, detail="Tipo de lançamento inválido.")
        method = data.get("payment_method", row["payment_method"])
        current_method_id = row["payment_method_id"] if "payment_method_id" in row.keys() else None
        if "payment_method_id" not in data and "payment_method" in data and method != row["payment_method"]:
            # Changing only the method code must also move the linked method record.
            by_code = conn.execute(
                "SELECT id FROM payment_methods WHERE code=? AND active=1 ORDER BY is_system DESC,id LIMIT 1", (method,)
            ).fetchone()
            data["payment_method_id"] = by_code["id"] if by_code else None
        method_id = data.get("payment_method_id", current_method_id)
        if method_id:
            # Only a *newly chosen* method must be active. A lançamento that keeps
            # its archived method stays editable (description, category, notes...).
            changed_method = int(method_id) != int(current_method_id or 0)
            pm = conn.execute(
                "SELECT * FROM payment_methods WHERE id=?" + (" AND active=1" if changed_method else ""),
                (int(method_id),),
            ).fetchone()
            if not pm:
                raise HTTPException(status_code=422, detail="Forma de pagamento inválida ou inativa.")
            method = pm["code"]
            data["payment_method"] = method
        if method not in ("debit", "credit", "pix", "cash", "boleto", "transfer", "other"):
            method = "other"
            data["payment_method"] = method
        effective_kind = data.get("kind", row["kind"])
        if row["installment_group_id"] and (effective_kind != "expense" or method != "credit"):
            raise HTTPException(status_code=422, detail="Parcelas precisam continuar como despesas no crédito.")
        if "is_opening_balance" in data:
            opening = bool(data["is_opening_balance"])
            if opening and row["installment_group_id"]:
                raise HTTPException(status_code=422, detail="Saldo inicial de fatura deve ser uma despesa única no crédito.")
            data["is_opening_balance"] = 1 if opening else 0
        if bool(data.get("is_opening_balance", row["is_opening_balance"])) and (effective_kind != "expense" or method != "credit"):
            raise HTTPException(status_code=422, detail="Saldo inicial de fatura deve ser uma despesa única no crédito.")
        if account["account_type"] == "credit_card" and method != "credit":
            raise HTTPException(status_code=422, detail="Para uma conta de cartão antiga, use Crédito.")
        columns = ",".join(f"{k}=?" for k in data)
        conn.execute(f"UPDATE transactions SET {columns} WHERE id=?", (*data.values(), transaction_id))
        if "category" in data and str(data["category"]).strip() != str(row["category"]).strip():
            save_category_preference(conn, str(data.get("description", row["description"])), str(data["category"]))
        updated = conn.execute("SELECT t.*,a.name account_name,a.account_type FROM transactions t JOIN accounts a ON a.id=t.account_id WHERE t.id=?", (transaction_id,)).fetchone()
        return transaction_to_dict(updated)


class InstallmentCancel(BaseModel):
    cancel_from: date


@app.post("/transactions/{transaction_id}/cancel-installments", tags=["Lançamentos"])
def cancel_installments(transaction_id: int, payload: InstallmentCancel):
    """Cancelled purchase: remove the installments from a date on, keep those already charged.

    The bank's refund of installments already charged is registered separately as an
    income on credit (estorno) when it shows up on the statement.
    """
    with get_connection() as conn:
        row = conn.execute("SELECT installment_group_id FROM transactions WHERE id=?", (transaction_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        if not row["installment_group_id"]:
            raise HTTPException(status_code=422, detail="Este lançamento não é uma compra parcelada.")
        group = row["installment_group_id"]
        cutoff = payload.cancel_from.isoformat()
        if conn.execute(
            """SELECT 1 FROM friend_settlements s JOIN transactions t ON t.id=s.transaction_id
               WHERE t.installment_group_id=? AND substr(t.occurred_at,1,10)>=? LIMIT 1""", (group, cutoff)).fetchone():
            raise HTTPException(status_code=409, detail="Uma das parcelas está vinculada a um acerto em Devendo / A receber.")
        deleted = conn.execute(
            "DELETE FROM transactions WHERE installment_group_id=? AND substr(occurred_at,1,10)>=?", (group, cutoff)
        ).rowcount
        kept = conn.execute("SELECT COUNT(*) FROM transactions WHERE installment_group_id=?", (group,)).fetchone()[0]
    if not deleted:
        raise HTTPException(status_code=422, detail="Nenhuma parcela a partir dessa data.")
    message = f"{plural(deleted, 'parcela cancelada', 'parcelas canceladas')}."
    if kept:
        message += (f" {plural(kept, 'parcela já cobrada foi mantida', 'parcelas já cobradas foram mantidas')}: quando o banco devolver o valor, registre o estorno "
                    "como receita no Crédito (ou use “Cadastrar” na comparação com o CSV).")
    return {"deleted": deleted, "kept": kept, "message": message}


@app.delete("/transactions/{transaction_id}", tags=["Lançamentos"])
def delete_transaction(transaction_id: int, delete_installment_group: bool = False):
    with get_connection() as conn:
        row = conn.execute("SELECT installment_group_id FROM transactions WHERE id=?", (transaction_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        if delete_installment_group and row["installment_group_id"]:
            linked = conn.execute(
                """SELECT 1 FROM friend_settlements s JOIN transactions t ON t.id=s.transaction_id
                   WHERE t.installment_group_id=? LIMIT 1""", (row["installment_group_id"],)
            ).fetchone()
        else:
            linked = conn.execute(
                "SELECT 1 FROM friend_settlements WHERE transaction_id=? LIMIT 1", (transaction_id,)
            ).fetchone()
        if linked:
            raise HTTPException(
                status_code=409,
                detail="Este lançamento está vinculado a um acerto em Devendo / A receber e não pode ser excluído por aqui. Preserve o histórico do pagamento/recebimento.",
            )
        if delete_installment_group and row["installment_group_id"]:
            cursor = conn.execute("DELETE FROM transactions WHERE installment_group_id=?", (row["installment_group_id"],))
        else:
            cursor = conn.execute("DELETE FROM transactions WHERE id=?", (transaction_id,))
        return {"message": "Lançamento excluído.", "deleted": cursor.rowcount}


@app.post("/transfers", tags=["Transferências"], status_code=201)
def create_transfer(payload: TransferCreate):
    amount = to_cents(payload.amount)
    if amount <= 0:
        raise HTTPException(status_code=422, detail="O valor precisa ser maior que zero.")
    with get_connection() as conn:
        if payload.from_account_id == payload.to_account_id:
            raise HTTPException(status_code=422, detail="A conta de origem e a de destino precisam ser diferentes.")
        source = get_account_or_404(conn, payload.from_account_id)
        dest = get_account_or_404(conn, payload.to_account_id)
        if source["account_type"] == "credit_card":
            raise HTTPException(status_code=422, detail="Não é possível transferir dinheiro de um cartão. Use uma conta de origem.")
        cursor = conn.execute(
            "INSERT INTO transfers(from_account_id,to_account_id,amount_cents,description,occurred_at) VALUES(?,?,?,?,?)",
            (payload.from_account_id, payload.to_account_id, amount, payload.description.strip(), as_iso(payload.occurred_at)),
        )
        # Never block (the user may register the income afterwards), but say so when
        # the origin account ends up negative: the usual cause is a forgotten initial balance.
        effective = max(date.today(), datetime.fromisoformat(as_iso(payload.occurred_at)).date())
        balance_after = calculate_account_balance(conn, source, as_of=effective)
        warning = None
        if balance_after < 0:
            warning = (f"A conta {source['name']} ficou com saldo negativo (R$ {format_brl(Decimal(balance_after) / 100)}). "
                       "Se ela já tinha dinheiro antes de você usar o Luca, ajuste o saldo inicial em Minhas contas → Editar.")
        return {"id": cursor.lastrowid, "from_account": source["name"], "to_account": dest["name"], "amount": money(amount), "description": payload.description, "occurred_at": as_iso(payload.occurred_at), "warning": warning}


@app.get("/transfers", tags=["Transferências"])
def list_transfers(limit: int = Query(default=100, ge=1, le=500)):
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT tr.*,a.name from_name,b.name to_name FROM transfers tr
               JOIN accounts a ON a.id=tr.from_account_id JOIN accounts b ON b.id=tr.to_account_id
               ORDER BY tr.occurred_at DESC,tr.id DESC LIMIT ?""", (limit,)
        ).fetchall()
        return [{"id":r["id"],"from_account_id":r["from_account_id"],"to_account_id":r["to_account_id"],"from_account":r["from_name"],"to_account":r["to_name"],"amount":money(r["amount_cents"]),"description":r["description"],"occurred_at":r["occurred_at"]} for r in rows]


@app.delete("/transfers/{transfer_id}", tags=["Transferências"])
def delete_transfer(transfer_id: int):
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM transfers WHERE id=?", (transfer_id,))
        if not cur.rowcount:
            raise HTTPException(status_code=404, detail="Transferência não encontrada.")
        return {"message": "Transferência excluída."}


@app.get("/summary", tags=["Relatórios"])
def get_summary():
    with get_connection() as conn:
        today = date.today()
        cutoff = today.isoformat()
        accounts = conn.execute("SELECT * FROM accounts WHERE active=1 ORDER BY name").fetchall()
        # Account values represent money effective today, never future-dated entries.
        rows = [account_to_dict(conn, item, as_of=today) for item in accounts]
        assets = sum(a["balance_cents"] for a in rows if a["account_type"] != "credit_card")
        card_balances = [a["balance_cents"] for a in rows if a["account_type"] == "credit_card"]
        # Credit debt is split by the month registered for each purchase/installment.
        # Payments and refunds are allocated to the oldest outstanding entries first.
        credit_breakdown = credit_debt_breakdown(conn, as_of=today)
        statement_overview = credit_statement_overview(conn, as_of=today)
        debt = credit_breakdown["total_cents"]
        card_credit = sum(max(0, -value) for value in card_balances)
        month_report = report_data(conn, today.year, today.month, realized_until=today)
        friend_rows = list_friend_entries(conn, include_settled=False)
        receivable_cents = sum(item["remaining_cents"] for item in friend_rows if item["direction"] == "receivable")
        payable_cents = sum(item["remaining_cents"] for item in friend_rows if item["direction"] == "payable")
        return {"as_of_date": cutoff, "assets_total": money(assets), "credit_card_debt_total": money(debt),
                "card_credit_balance_total": money(card_credit), "net_worth": money(assets-debt+card_credit), "accounts": rows,
                "friend_receivable_total": money(receivable_cents), "friend_payable_total": money(payable_cents),
                "credit_previous_open": money(credit_breakdown["previous_cents"]),
                "credit_due_this_month": money(credit_breakdown["current_cents"]),
                "credit_future_installments": money(credit_breakdown["future_cents"]),
                "credit_future_installments_count": credit_breakdown["future_installments_count"],
                "credit_previous_installments_count": credit_breakdown["previous_installments_count"],
                "credit_current_installments_count": credit_breakdown["current_installments_count"],
                "credit_current_items_count": credit_breakdown["current_items_count"],
                "credit_statement_overview": statement_overview,
                "month_income": month_report["income_total"], "month_expenses": month_report["expense_total"],
                "month_result": month_report["monthly_result"]}


@app.get("/reports/monthly", tags=["Relatórios"])
def monthly_report(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12),
                    account_id: int | None = None, realized_until: date | None = None):
    with get_connection() as conn:
        return report_data(conn, year, month, account_id, realized_until=realized_until)


@app.get("/reports/trend", tags=["Relatórios"])
def report_trend(months: int = Query(default=6, ge=2, le=24)):
    today = date.today().replace(day=1)
    periods = []
    with get_connection() as conn:
        for offset in range(months-1, -1, -1):
            period = month_add(today, -offset)
            report = report_data(conn, period.year, period.month,
                                 realized_until=date.today() if (period.year, period.month) == (today.year, today.month) else None)
            periods.append({"period": period.strftime("%Y-%m"), "income": report["income_total"], "expense": report["expense_total"], "result": report["monthly_result"]})
    return periods


def _budget_usage(conn: sqlite3.Connection, category: str, year: int, month: int) -> dict[str, Any] | None:
    """Spending vs. limit for one category/month (realized until today), or None without a limit."""
    budget = conn.execute(
        "SELECT amount_cents FROM budgets WHERE category=? COLLATE NOCASE AND year=? AND month=?",
        (category, year, month),
    ).fetchone()
    if not budget:
        return None
    period_year, period_month, cutoff = f"{year:04d}", f"{month:02d}", date.today().isoformat()
    spent = conn.execute("""SELECT COALESCE(SUM(amount_cents),0) FROM (
        SELECT t.amount_cents FROM transactions t
        WHERE t.kind='expense' AND COALESCE(t.is_opening_balance,0)=0 AND t.category=? COLLATE NOCASE
          AND substr(t.occurred_at,1,4)=? AND substr(t.occurred_at,6,2)=? AND substr(t.occurred_at,1,10)<=?
          AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id)
        UNION ALL
        SELECT s.amount_cents FROM transaction_splits s JOIN transactions t ON t.id=s.transaction_id
        WHERE t.kind='expense' AND COALESCE(t.is_opening_balance,0)=0 AND s.category=? COLLATE NOCASE
          AND substr(t.occurred_at,1,4)=? AND substr(t.occurred_at,6,2)=? AND substr(t.occurred_at,1,10)<=?
    )""", (category, period_year, period_month, cutoff, category, period_year, period_month, cutoff)).fetchone()[0]
    limit_cents = int(budget["amount_cents"])
    return {"category": category, "limit_cents": limit_cents, "spent_cents": int(spent or 0),
            "percent": round(int(spent or 0) / limit_cents * 100, 1) if limit_cents else 0.0}


def budget_alert_for(conn: sqlite3.Connection, items: list[dict[str, Any]]) -> str | None:
    """Message shown right after an expense when its category limit reaches 80% or more."""
    today = date.today()
    for item in items:
        occurred = str(item.get("occurred_at") or "")[:10]
        if item.get("kind") != "expense" or item.get("is_opening_balance") or occurred > today.isoformat():
            continue
        if occurred[:7] != today.strftime("%Y-%m"):
            continue
        usage = _budget_usage(conn, str(item.get("category") or ""), today.year, today.month)
        if not usage or usage["percent"] < 80:
            continue
        spent, limit = format_brl(Decimal(usage["spent_cents"]) / 100), format_brl(Decimal(usage["limit_cents"]) / 100)
        if usage["spent_cents"] > usage["limit_cents"]:
            return f"Limite de {usage['category']} ultrapassado: R$ {spent} de R$ {limit} ({usage['percent']:.0f}%)."
        return f"Você já usou {usage['percent']:.0f}% do limite de {usage['category']} (R$ {spent} de R$ {limit})."
    return None


@app.get("/insights/overview", tags=["Relatórios"])
def insights_overview(days: int = Query(default=30, ge=7, le=90)):
    """Agenda of the next days, an end-of-month balance estimate and attention points.

    Nothing here is stored: it is computed from scheduled transactions, active
    recurrences, card statements, people's commitments and budgets.
    """
    today = date.today()
    horizon = today + timedelta(days=days)
    month_end = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    upcoming: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []
    with get_connection() as conn:
        accounts = [account_to_dict(conn, row, as_of=today) for row in
                    conn.execute("SELECT * FROM accounts WHERE active=1 ORDER BY name").fetchall()]
        cash_now = sum(a["balance_cents"] for a in accounts if a["account_type"] != "credit_card")

        # 1) Future-dated transactions. Credit purchases belong to a card bill, not to cash.
        for row in conn.execute(
            """SELECT t.kind,t.amount_cents,t.description,t.occurred_at,a.name account_name
               FROM transactions t JOIN accounts a ON a.id=t.account_id
               WHERE a.active=1 AND a.account_type<>'credit_card' AND t.payment_method<>'credit'
                 AND COALESCE(t.is_opening_balance,0)=0
                 AND substr(t.occurred_at,1,10)>? AND substr(t.occurred_at,1,10)<=?
               ORDER BY t.occurred_at,t.id""", (today.isoformat(), horizon.isoformat())).fetchall():
            upcoming.append({"date": row["occurred_at"][:10], "type": "scheduled", "label": "Lançamento agendado",
                             "description": row["description"], "account": row["account_name"],
                             "direction": "in" if row["kind"] == "income" else "out",
                             "amount_cents": int(row["amount_cents"])})

        # 2) Active recurrences that will still be generated (credit ones are part of the bill forecast).
        rules = conn.execute(
            """SELECT r.*,a.name account_name,a.active account_active FROM recurring_rules r
               JOIN accounts a ON a.id=r.account_id WHERE r.active=1 ORDER BY r.next_due_date,r.id"""
        ).fetchall()
        for rule in rules:
            if not rule["account_active"]:
                alerts.append({"level": "warning", "go": "recurring",
                               "title": f"Recorrência parada: {rule['description']}",
                               "detail": f"Ela está ligada à conta arquivada {rule['account_name']} e não está sendo gerada. Edite a recorrência ou restaure a conta."})
                continue
            if rule["payment_method"] == "credit":
                continue
            for occurrence in recurring_occurrences_between(rule, today, horizon):
                if conn.execute("SELECT 1 FROM recurring_occurrences WHERE rule_id=? AND due_date=?",
                                (rule["id"], occurrence.isoformat())).fetchone():
                    continue
                upcoming.append({"date": occurrence.isoformat(), "type": "recurring", "label": "Recorrência",
                                 "description": rule["description"], "account": rule["account_name"],
                                 "direction": "in" if rule["kind"] == "income" else "out",
                                 "amount_cents": int(rule["amount_cents"])})

        # 3) Card bills: the current statement and next cycles that fall inside the horizon.
        statement = credit_statement_overview(conn, as_of=today)
        current_bill = to_cents(Decimal(statement["current_total"]))
        if current_bill > 0 and statement["current_due_date"] and statement["current_due_date"] <= horizon.isoformat():
            bill_closed = statement.get("current_status") == "closed"
            upcoming.append({"date": statement["current_due_date"], "type": "card_bill", "label": "Fatura do cartão",
                             "description": "Fatura fechada" if bill_closed else "Fatura aberta", "account": None,
                             "direction": "out", "amount_cents": current_bill})
            days_left = (date.fromisoformat(statement["current_due_date"]) - today).days
            if bill_closed and days_left <= 5:
                alerts.append({"level": "warning", "go": "accounts",
                               "title": "Fatura vence " + ("hoje" if days_left == 0 else "amanhã" if days_left == 1 else f"em {days_left} dias"),
                               "detail": f"R$ {format_brl(Decimal(current_bill) / 100)} com vencimento em {date.fromisoformat(statement['current_due_date']).strftime('%d/%m')}. Registre o pagamento em Lançamentos → Pagar fatura do cartão."})
        for period in statement["future_periods"]:
            if period["due_date"] and period["due_date"] <= horizon.isoformat():
                upcoming.append({"date": period["due_date"], "type": "card_bill", "label": "Fatura do cartão",
                                 "description": "Próxima fatura (" + ", ".join(period["cards"]) + ")", "account": None,
                                 "direction": "out", "amount_cents": to_cents(Decimal(period["total"]))})
        previous_open = to_cents(Decimal(statement["previous_open"]))
        if previous_open > 0:
            # Still has to be paid: it belongs in the expected outflows (before 1.9.0 it was left out,
            # so the month-end estimate looked better than reality).
            upcoming.append({"date": today.isoformat(), "type": "card_bill", "label": "Fatura do cartão",
                             "description": "Fatura vencida sem pagamento registrado", "account": None,
                             "direction": "out", "amount_cents": previous_open})
            alerts.append({"level": "danger", "go": "accounts", "title": "Fatura anterior em aberto",
                           "detail": f"R$ {format_brl(Decimal(previous_open) / 100)} de faturas já vencidas sem pagamento registrado."})

        # 4) Commitments with people.
        for entry in list_friend_entries(conn, include_settled=False):
            if entry["status"] == "overdue":
                who = "receber de" if entry["direction"] == "receivable" else "pagar a"
                alerts.append({"level": "warning", "go": "friends", "title": f"Acerto atrasado: {entry['person_name']}",
                               "detail": f"R$ {format_brl(Decimal(entry['remaining_cents']) / 100)} a {who} {entry['person_name']} ({entry['description']}), venceu em {date.fromisoformat(entry['due_date']).strftime('%d/%m')}."})
            elif entry["due_date"] and today.isoformat() <= entry["due_date"] <= horizon.isoformat():
                upcoming.append({"date": entry["due_date"], "type": "friend",
                                 "label": "A receber" if entry["direction"] == "receivable" else "A pagar",
                                 "description": f"{entry['person_name']}: {entry['description']}", "account": None,
                                 "direction": "in" if entry["direction"] == "receivable" else "out",
                                 "amount_cents": int(entry["remaining_cents"])})

        # 5) Accounts and budgets.
        for account in accounts:
            limit_cents = to_cents(Decimal(account.get("credit_limit") or "0"))
            if limit_cents > 0 and account.get("credit_used") is not None:
                used = to_cents(Decimal(account["credit_used"]))
                percent = used * 100 / limit_cents
                if percent >= 80:
                    alerts.append({"level": "danger" if used >= limit_cents else "warning", "go": "accounts",
                                   "title": f"Limite do cartão {account['name']} " + ("esgotado" if used >= limit_cents else f"em {percent:.0f}%"),
                                   "detail": f"R$ {format_brl(Decimal(used) / 100)} comprometidos de R$ {format_brl(Decimal(limit_cents) / 100)} (inclui parcelas futuras). Disponível: R$ {format_brl(Decimal(max(0, limit_cents - used)) / 100)}."})
            if account["account_type"] != "credit_card" and account["balance_cents"] < 0:
                alerts.append({"level": "danger", "go": "accounts", "title": f"{account['name']} está negativa",
                               "detail": f"Saldo de R$ {format_brl(Decimal(account['balance_cents']) / 100)}. Se a conta já tinha dinheiro antes do Luca, confira o saldo inicial em Minhas contas → Editar."})
        for budget in conn.execute("SELECT category FROM budgets WHERE year=? AND month=? ORDER BY category",
                                   (today.year, today.month)).fetchall():
            usage = _budget_usage(conn, budget["category"], today.year, today.month)
            if not usage or usage["percent"] < 80:
                continue
            over = usage["spent_cents"] > usage["limit_cents"]
            alerts.append({"level": "danger" if over else "warning", "go": "budgets",
                           "title": f"Limite de {usage['category']} " + ("ultrapassado" if over else f"em {usage['percent']:.0f}%"),
                           "detail": f"R$ {format_brl(Decimal(usage['spent_cents']) / 100)} gastos de R$ {format_brl(Decimal(usage['limit_cents']) / 100)} neste mês."})

    upcoming.sort(key=lambda item: (item["date"], item["direction"] != "out", item["description"]))
    # People's commitments are uncertain, so they appear in the agenda but not in the estimate.
    in_month = [item for item in upcoming if item["date"] <= month_end.isoformat() and item["type"] != "friend"]
    expected_in = sum(item["amount_cents"] for item in in_month if item["direction"] == "in")
    expected_out = sum(item["amount_cents"] for item in in_month if item["direction"] == "out")
    level_order = {"danger": 0, "warning": 1, "info": 2}
    alerts.sort(key=lambda item: level_order.get(item["level"], 3))
    return {
        "today": today.isoformat(), "horizon": horizon.isoformat(),
        "upcoming": [{**item, "amount": money(item.pop("amount_cents"))} for item in upcoming],
        "projection": {
            "month_end": month_end.isoformat(), "current_balance": money(cash_now),
            "expected_in": money(expected_in), "expected_out": money(expected_out),
            "projected_balance": money(cash_now + expected_in - expected_out),
        },
        "alerts": alerts,
    }


@app.get("/monthly-review", tags=["Fechamento mensal"])
def get_monthly_review(period: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")):
    defaults = {"transactions": False, "statements": False, "recurring": False, "budgets": False, "transfers": False}
    with get_connection() as conn:
        row = conn.execute("SELECT checks_json,notes,updated_at FROM monthly_reviews WHERE period=?", (period,)).fetchone()
        if row is None:
            return {"period": period, "checks": defaults, "notes": "", "completed": 0,
                    "total": len(defaults), "updated_at": None}
        try:
            saved = json.loads(row["checks_json"] or "{}")
        except (TypeError, ValueError):
            saved = {}
        checks = {key: bool(saved.get(key, False)) for key in defaults}
        return {"period": period, "checks": checks, "notes": row["notes"] or "",
                "completed": sum(checks.values()), "total": len(checks), "updated_at": row["updated_at"]}


@app.patch("/monthly-review", tags=["Fechamento mensal"])
def update_monthly_review(payload: MonthlyReviewUpdate):
    period = payload.period
    defaults = {"transactions", "statements", "recurring", "budgets", "transfers"}
    with get_connection() as conn:
        row = conn.execute("SELECT checks_json,notes FROM monthly_reviews WHERE period=?", (period,)).fetchone()
        try:
            checks = json.loads(row["checks_json"] or "{}") if row else {}
        except (TypeError, ValueError):
            checks = {}
        checks = {key: bool(checks.get(key, False)) for key in defaults}
        if payload.checks is not None:
            unknown = set(payload.checks) - defaults
            if unknown:
                raise HTTPException(status_code=422, detail="A lista contém uma etapa de conferência desconhecida.")
            checks.update(payload.checks)
        notes = payload.notes if payload.notes is not None else (row["notes"] if row else "")
        conn.execute(
            "INSERT INTO monthly_reviews(period,checks_json,notes,updated_at) VALUES(?,?,?,CURRENT_TIMESTAMP) "
            "ON CONFLICT(period) DO UPDATE SET checks_json=excluded.checks_json,notes=excluded.notes,updated_at=CURRENT_TIMESTAMP",
            (period, json.dumps(checks, ensure_ascii=False), notes[:2000]),
        )
        return {"period": period, "checks": checks, "notes": notes[:2000],
                "completed": sum(checks.values()), "total": len(checks)}


@app.get("/cards", tags=["Cartões"])
def list_cards():
    with get_connection() as conn:
        cards = conn.execute("SELECT * FROM accounts WHERE active=1 AND (account_type='credit_card' OR closing_day IS NOT NULL) ORDER BY name").fetchall()
        today = date.today()
        output = []
        for card in cards:
            info = account_to_dict(conn, card)
            closing = card["closing_day"]
            due = card["due_day"]
            if closing:
                end_month = today.replace(day=1)
                if today.day >= closing:   # the closing day already belongs to the next statement
                    end_month = month_add(end_month, 1)
                close = date(end_month.year, end_month.month, min(closing, calendar.monthrange(end_month.year,end_month.month)[1]))
                prev_month = month_add(close.replace(day=1), -1)
                start = date(prev_month.year, prev_month.month, min(closing, calendar.monthrange(prev_month.year,prev_month.month)[1]))
                end = close - timedelta(days=1)
                bill = conn.execute("SELECT COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE -amount_cents END),0) total FROM transactions WHERE account_id=? AND payment_method='credit' AND COALESCE(is_opening_balance,0)=0 AND date(occurred_at) BETWEEN ? AND ? AND substr(occurred_at,1,10)<=?", (card["id"], start.isoformat(), end.isoformat(), today.isoformat())).fetchone()["total"]
            else:
                bill = conn.execute("SELECT COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE -amount_cents END),0) total FROM transactions WHERE account_id=? AND payment_method='credit' AND COALESCE(is_opening_balance,0)=0 AND substr(occurred_at,1,7)=? AND substr(occurred_at,1,10)<=?", (card["id"], today.strftime("%Y-%m"), today.isoformat())).fetchone()["total"]
            info["current_period_purchases"] = money(bill)
            info["closing_day"] = closing
            info["due_day"] = due
            output.append(info)
        return output


def _card_statement_dates(card, year: int, month: int) -> tuple[date, date, date | None]:
    closing_day = card["closing_day"] or 31
    close_date = date(year, month, min(closing_day, calendar.monthrange(year, month)[1]))
    previous_month = month_add(close_date.replace(day=1), -1)
    previous_close = date(previous_month.year, previous_month.month, min(closing_day, calendar.monthrange(previous_month.year, previous_month.month)[1]))
    # Each purchase belongs to exactly one statement. As in Nubank ("melhor dia de compra"),
    # a purchase made on the closing day already goes to the next statement, so a statement
    # covers [previous closing day, closing day - 1]. Before 1.8.7 both closing days were
    # included and boundary purchases were listed in two statements.
    start_date = previous_close
    period_end = close_date - timedelta(days=1)
    due_date = None
    due_day = card["due_day"]
    if due_day:
        due_month = month_add(close_date.replace(day=1), 1) if due_day <= close_date.day else close_date.replace(day=1)
        due_date = date(due_month.year, due_month.month, min(due_day, calendar.monthrange(due_month.year, due_month.month)[1]))
    return start_date, period_end, due_date


def _parse_nubank_csv_date(raw: str) -> date | None:
    value = (raw or "").strip()
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _parse_nubank_csv_amount(raw: str) -> int | None:
    value = (raw or "").strip().replace("R$", "").replace("−", "-").replace(" ", "")
    if not value:
        return None
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    try:
        return int((Decimal(value) * 100).quantize(Decimal("1")))
    except (InvalidOperation, ValueError):
        return None


def _normalize_match_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", value.lower())


@app.post("/cards/{card_id}/reconciliation/preview", tags=["Cartões"])
async def preview_card_reconciliation(
    card_id: int,
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    file: UploadFile = File(...),
):
    """Compare a Nubank CSV with Luca's credit entries without writing or changing data.

    Matching is done by amount first; dates, names and installment numbers rank the
    candidates (see app/reconciliation.py). The response explains the whole difference
    between the bank total and the statement total shown by Luca.
    """
    from .reconciliation import reconcile

    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="O CSV precisa ter até 5 MB.")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail="Não consegui ler o arquivo. Exporte o CSV em UTF-8.")
    reader = csv.DictReader(io.StringIO(decoded))
    if not reader.fieldnames or not {"date", "title", "amount"}.issubset({h.strip().lower() for h in reader.fieldnames}):
        raise HTTPException(status_code=422, detail="CSV do Nubank precisa conter as colunas date, title e amount.")
    header_map = {h.strip().lower(): h for h in reader.fieldnames}
    with get_connection() as conn:
        card = get_account_or_404(conn, card_id)
        if card["account_type"] != "credit_card" and not card["closing_day"]:
            raise HTTPException(status_code=422, detail="Configure o dia de fechamento da fatura antes de conciliar.")
        start_date, end_date, due_date = _card_statement_dates(card, year, month)
        margin = timedelta(days=5)
        bank_rows: list[dict[str, Any]] = []
        ignored_rows = outside_period = 0
        for line_number, item in enumerate(reader, start=2):
            transaction_date = _parse_nubank_csv_date(item.get(header_map["date"], ""))
            amount_cents = _parse_nubank_csv_amount(item.get(header_map["amount"], ""))
            title = (item.get(header_map["title"], "") or "").strip()
            if not transaction_date or amount_cents is None or not title:
                ignored_rows += 1
                continue
            normalized_title = _normalize_match_text(title)
            # Bill repayments are bank-account movements, not purchases in the statement.
            if "pagamentorecebido" in normalized_title or "pagamentodefatura" in normalized_title:
                ignored_rows += 1
                continue
            # The file is usually the statement itself; only lines far from this cycle are left out.
            if not (start_date - margin <= transaction_date <= end_date + margin):
                outside_period += 1
                continue
            bank_rows.append({"source_line": line_number, "date": transaction_date, "title": title, "signed_cents": amount_cents})

        # Luca entries of this cycle plus a few days before it: a purchase registered on the
        # closing day may have been charged by the bank in this statement.
        luca_raw = conn.execute(
            """SELECT t.id,t.kind,t.amount_cents,t.description,t.occurred_at,t.installment_number,t.installments_total,
                      EXISTS(SELECT 1 FROM recurring_occurrences o WHERE o.transaction_id=t.id) AS is_recurring
               FROM transactions t
               WHERE t.account_id=? AND t.payment_method='credit' AND COALESCE(t.is_opening_balance,0)=0
                 AND date(t.occurred_at) BETWEEN ? AND ? ORDER BY t.occurred_at,t.id""",
            (card_id, (start_date - margin).isoformat(), end_date.isoformat()),
        ).fetchall()
        luca_rows = [{
            "id": row["id"], "date": date.fromisoformat(row["occurred_at"][:10]), "title": row["description"],
            "signed_cents": row["amount_cents"] if row["kind"] == "expense" else -row["amount_cents"],
            "installment_number": row["installment_number"], "installments_total": row["installments_total"],
            "is_recurring": bool(row["is_recurring"]),
            "before_period": row["occurred_at"][:10] < start_date.isoformat(),
        } for row in luca_raw]
        opening_balance_cents = sum(
            (r["amount_cents"] if r["kind"] == "expense" else -r["amount_cents"]) for r in conn.execute(
                """SELECT kind,amount_cents FROM transactions WHERE account_id=? AND payment_method='credit'
                   AND COALESCE(is_opening_balance,0)=1 AND date(occurred_at) BETWEEN ? AND ?""",
                (card_id, start_date.isoformat(), end_date.isoformat())).fetchall())

        # Credit recurrences expected in this cycle and not launched yet (same rule as "Ver fatura").
        forecasts: list[dict[str, Any]] = []
        rules = conn.execute(
            """SELECT r.id,r.account_id,r.kind,r.description,r.amount_cents,r.next_due_date,r.frequency,r.anchor_day,r.anchor_month
               FROM recurring_rules r JOIN accounts a ON a.id=r.account_id
               WHERE r.account_id=? AND r.active=1 AND a.active=1 AND r.kind='expense' AND r.payment_method='credit'""",
            (card_id,)).fetchall()
        for rule in rules:
            for occurrence in recurring_occurrences_between(rule, max(start_date, date.today()), end_date):
                if not _has_matching_recurring_transaction(conn, rule, occurrence):
                    forecasts.append({"recurring_rule_id": int(rule["id"]), "date": occurrence,
                                      "title": rule["description"], "signed_cents": int(rule["amount_cents"])})

        link_rows = conn.execute(
            "SELECT transaction_id,bank_key FROM reconciliation_links WHERE account_id=? ORDER BY id", (card_id,)
        ).fetchall()
    links: dict[int, list[str]] = {}
    for link in link_rows:
        links.setdefault(int(link["transaction_id"]), []).append(link["bank_key"])
    result = reconcile(bank_rows, luca_rows, forecasts,
                       [{"luca_id": luca_id, "bank_keys": keys} for luca_id, keys in links.items()])
    luca_by_id = {row["id"]: row for row in luca_rows}
    in_period = [row for row in luca_rows if not row["before_period"]]
    launched_cents = sum(row["signed_cents"] for row in in_period) + opening_balance_cents
    forecast_cents = sum(row["signed_cents"] for row in forecasts)
    luca_total = launched_cents + forecast_cents          # the total shown in "Ver fatura"
    bank_total = sum(row["signed_cents"] for row in bank_rows)

    # Explain the difference bank − Luca, line by line.
    explanation: list[dict[str, Any]] = []
    def explain(kind: str, label: str, cents: int) -> None:
        explanation.append({"kind": kind, "label": label, "amount": money(cents), "amount_cents": cents})
    counted_earlier: set[int] = set()
    for item in result["bank_items"]:
        if item["status"] == "only_nubank":
            suggested = f", sugerido para “{item['suggested_for']}”" if item.get("suggested_for") else ""
            explain("only_bank", f"Só no Nubank{suggested}: {item['title']} ({date.fromisoformat(item['date']).strftime('%d/%m')})", item["signed_cents"])
        elif item.get("luca_id") in luca_by_id and luca_by_id[item["luca_id"]]["before_period"]:
            earlier = luca_by_id[item["luca_id"]]
            # Lets the panel offer a one-click date fix for the Luca entry.
            item["move_luca_id"] = earlier["id"]
            item["suggested_date"] = max(start_date, date.fromisoformat(item["date"])).isoformat()
            item["notes"] = item.get("notes", []) + [
                f"No Luca está em {earlier['date'].strftime('%d/%m')}, na fatura anterior. Ajuste a data para "
                f"{max(start_date, date.fromisoformat(item['date'])).strftime('%d/%m')} para que entre nesta fatura."]
            if earlier["id"] not in counted_earlier:
                counted_earlier.add(earlier["id"])
                explain("earlier_statement", f"Cobrado nesta fatura, mas lançado no Luca na anterior: {earlier['title']} ({earlier['date'].strftime('%d/%m')})", earlier["signed_cents"])
    for row in result["luca_only"]:
        explain("only_luca", f"Só no Luca: {row['title']} ({row['date'].strftime('%d/%m')})", -row["signed_cents"])
    for row in result["pending_forecasts"]:
        explain("pending_forecast", f"Previsto no Luca e ainda não cobrado: {row['title']} ({row['date'].strftime('%d/%m')})", -row["signed_cents"])
    for item in result["differences"]:
        label = "Agrupado por você com valor diferente" if item["kind"] == "linked_group" else "Valor diferente"
        explain("amount_difference", f"{label}: {item['luca_title']} (banco R$ {format_brl(Decimal(item['bank_cents']) / 100)}, "
                f"Luca R$ {format_brl(Decimal(item['luca_cents']) / 100)})", item["bank_cents"] - item["luca_cents"])
    if opening_balance_cents:
        explain("opening_balance", "Saldo inicial de fatura cadastrado no Luca", -opening_balance_cents)
    difference = bank_total - luca_total
    unexplained = difference - sum(item["amount_cents"] for item in explanation)

    statuses = ("matched", "matched_group", "matched_forecast", "only_nubank")
    counts = {status: sum(1 for item in result["bank_items"] if item["status"] == status) for status in statuses}
    counts.update({
        "only_luca": len(result["luca_only"]), "pending_forecasts": len(result["pending_forecasts"]),
        "to_review": sum(1 for item in result["bank_items"] if item.get("confidence") in {"medium", "low"}),
        "ignored_rows": ignored_rows, "outside_period": outside_period, "ambiguous": 0,
    })
    return {
        "card": card["name"], "period_start": start_date.isoformat(), "period_end": end_date.isoformat(),
        "due_date": due_date.isoformat() if due_date else None,
        "bank_total": money(bank_total), "luca_total": money(luca_total),
        "luca_launched_total": money(launched_cents), "luca_forecast_total": money(forecast_cents),
        "opening_balance_adjustment": money(opening_balance_cents),
        "difference": money(difference), "unexplained_difference": money(unexplained),
        "explanation": explanation, "counts": counts,
        "bank_items": [{k: v for k, v in item.items() if k != "signed_cents"} for item in result["bank_items"]],
        "luca_only": [{"id": row["id"], "date": row["date"].isoformat(), "title": row["title"],
                       "amount": money(abs(row["signed_cents"])), "kind": "expense" if row["signed_cents"] >= 0 else "income"}
                      for row in result["luca_only"]],
        "pending_forecasts": [{"title": row["title"], "date": row["date"].isoformat(), "amount": money(row["signed_cents"])}
                              for row in result["pending_forecasts"]],
        "suggestions": result["suggestions"],
        "read_only": True,
    }


_BANK_PREFIX_NAMES = {"ifd": "iFood", "pg": "", "mp": "", "pag": "", "infpay": "", "glx": "", "ec": "", "dl": "", "ebn": ""}


def clean_bank_title(title: str) -> str:
    """Readable description from a bank line: 'Ifd*45.684.132 Sandra' -> 'iFood Sandra'."""
    text = re.sub(r"(?i)\s*-\s*parcela\s*\d{1,2}\s*/\s*\d{1,2}\s*$", "", (title or "").strip())
    quoted = re.match(r'(?i)^(estorno|iof|cr[eé]dito)\s+de\s+"(.+?)"', text)
    if quoted:
        label = {"estorno": "Estorno", "iof": "IOF"}.get(quoted.group(1).casefold(), "Crédito")
        return f"{label} {clean_bank_title(quoted.group(2))}"[:160]
    if "*" in text:
        left, right = (part.strip() for part in text.split("*", 1))
        mapped = _BANK_PREFIX_NAMES.get(left.casefold())
        if mapped is not None:
            text = f"{mapped} {right}".strip()
        elif right.casefold().replace(" ", "") in left.casefold().replace(" ", "") or left.casefold().startswith(right.casefold()):
            text = left
        else:
            text = f"{left} {right}"
    text = re.sub(r"\b\d{2}\.\d{3}\.\d{3}\b", " ", text)      # CNPJ fragments
    text = re.sub(r"\s+", " ", text).strip(" -*")
    return (text or title or "Compra")[:160]


class StatementImportLine(BaseModel):
    date: date
    title: str = Field(min_length=1, max_length=200)
    amount: PositiveMoney
    kind: Literal["expense", "income"]


class StatementImport(BaseModel):
    lines: list[StatementImportLine] = Field(min_length=1, max_length=300)


@app.post("/cards/{card_id}/reconciliation/import", tags=["Cartões"])
def import_statement_lines(card_id: int, payload: StatementImport):
    """Register bank lines missing in Luca as credit entries on this account.

    Categories come from the profile's history, then from the pt-BR dictionary; refunds go to
    "Reembolsos". A first installment ("Parcela 1/6") creates the whole installment plan.
    """
    from .assistant import _detect_category
    from .reconciliation import installment_of

    created, skipped = 0, 0
    with get_connection() as conn:
        account = get_account_or_404(conn, card_id)
        for line in payload.lines:
            description = clean_bank_title(line.title)
            amount_cents = to_cents(line.amount)
            if conn.execute(
                """SELECT 1 FROM transactions WHERE account_id=? AND kind=? AND amount_cents=? AND payment_method='credit'
                   AND date(occurred_at)=? AND (description=? OR notes LIKE ?) LIMIT 1""",
                (card_id, line.kind, amount_cents, line.date.isoformat(), description, f"%{line.title[:80]}%"),
            ).fetchone():
                skipped += 1   # already imported (double click, or a second import of the same file)
                continue
            plain = line.title.casefold()
            if line.kind == "income":
                category = "Reembolsos"
            elif plain.startswith("iof"):
                category = "Tarifas e encargos"
            else:
                suggestion = suggest_category_from_history(conn, description, kind="expense")
                category = suggestion["category"] if suggestion else _detect_category(line.title, description)
            installment = installment_of(line.title)
            total = installment[1] if installment and installment[0] == 1 and line.kind == "expense" else 1
            if installment and total == 1:
                description = f"{description} ({installment[0]}/{installment[1]})"[:160]
            create_transaction_rows(conn, {
                "account_id": account["id"], "kind": line.kind, "amount": line.amount, "description": description,
                "category": category, "payment_method": "credit", "occurred_at": line.date.isoformat() + "T12:00:00",
                "notes": f"Importado do CSV do banco: {line.title}"[:500], "installments_total": total,
                "installment_amount_mode": "per_installment",
            })
            created += 1
    message = f"{plural(created, 'lançamento cadastrado', 'lançamentos cadastrados')} a partir do CSV."
    if skipped:
        message += f" {plural(skipped, 'já existia e não foi duplicado', 'já existiam e não foram duplicados')}."
    return {"created": created, "skipped": skipped, "message": message}


class ReconciliationLink(BaseModel):
    transaction_id: int = Field(gt=0)
    bank_keys: list[str] = Field(min_length=1, max_length=40)


@app.post("/cards/{card_id}/reconciliation/links", tags=["Cartões"])
def save_reconciliation_link(card_id: int, payload: ReconciliationLink):
    """Remember that these bank lines are the Luca entry (e.g. everything consumed at a party)."""
    keys = list(dict.fromkeys(key.strip() for key in payload.bank_keys if key and key.strip()))
    if not keys or any(len(key) > 300 or key.count("|") < 2 for key in keys):
        raise HTTPException(status_code=422, detail="Linhas do banco inválidas.")
    with get_connection() as conn:
        get_account_or_404(conn, card_id)
        transaction = conn.execute(
            "SELECT id,description FROM transactions WHERE id=? AND account_id=? AND payment_method='credit'",
            (payload.transaction_id, card_id),
        ).fetchone()
        if not transaction:
            raise HTTPException(status_code=404, detail="Lançamento no crédito desta conta não encontrado.")
        # A bank line belongs to one entry only: moving it to a new group removes it from the old one.
        conn.execute("DELETE FROM reconciliation_links WHERE account_id=? AND transaction_id=?", (card_id, payload.transaction_id))
        conn.executemany(
            "INSERT INTO reconciliation_links(account_id,transaction_id,bank_key) VALUES(?,?,?) "
            "ON CONFLICT(account_id,bank_key) DO UPDATE SET transaction_id=excluded.transaction_id",
            [(card_id, payload.transaction_id, key) for key in keys],
        )
    return {"transaction_id": payload.transaction_id, "linked": len(keys),
            "message": f"{plural(len(keys), 'linha do banco agrupada', 'linhas do banco agrupadas')} com “{transaction['description']}”."}


@app.delete("/cards/{card_id}/reconciliation/links/{transaction_id}", tags=["Cartões"])
def delete_reconciliation_link(card_id: int, transaction_id: int):
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM reconciliation_links WHERE account_id=? AND transaction_id=?", (card_id, transaction_id))
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="Agrupamento não encontrado.")
    return {"message": "Agrupamento desfeito."}


@app.get("/cards/{card_id}/statement", tags=["Cartões"])
def card_statement(card_id: int, year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12)):
    with get_connection() as conn:
        card = get_account_or_404(conn, card_id)
        if card["account_type"] != "credit_card" and not card["closing_day"]:
            raise HTTPException(status_code=422, detail="Configure o dia de fechamento para usar a conta na conciliação de fatura.")
        start_date, close_date, due_date = _card_statement_dates(card, year, month)
        rows = conn.execute("""SELECT t.*,a.name account_name,a.account_type,pm.name payment_method_display
            FROM transactions t JOIN accounts a ON a.id=t.account_id
            LEFT JOIN payment_methods pm ON pm.id=t.payment_method_id
            WHERE t.account_id=? AND t.payment_method='credit'
              AND date(t.occurred_at) BETWEEN ? AND ?
            ORDER BY COALESCE(t.is_opening_balance,0) DESC,t.occurred_at,t.id""",
            (card_id, start_date.isoformat(), close_date.isoformat())).fetchall()
        items = [transaction_to_dict(r) | {"is_forecast": False} for r in rows]
        total = sum(r["amount_cents"] if r["kind"]=="expense" else -r["amount_cents"] for r in rows)
        opening_total = sum((r["amount_cents"] if r["kind"]=="expense" else -r["amount_cents"])
                            for r in rows if bool(r["is_opening_balance"]))

        # Project every active credit recurrence occurrence that falls in this
        # statement cycle. The next_due_date is a seed; projecting future dates
        # does not advance the persisted rule. A generated/manual transaction
        # replaces its forecast when date, amount and description match.
        recurring_rules = conn.execute("""SELECT r.id,r.account_id,r.kind,r.description,r.category,
                    r.amount_cents,r.next_due_date,r.frequency,r.anchor_day,r.anchor_month,
                    a.name account_name,pm.name payment_method_display
            FROM recurring_rules r
            JOIN accounts a ON a.id=r.account_id
            LEFT JOIN payment_methods pm ON pm.id=r.payment_method_id
            WHERE r.account_id=? AND r.active=1 AND a.active=1
              AND r.kind='expense' AND r.payment_method='credit'
            ORDER BY r.next_due_date,r.id""", (card_id,)).fetchall()
        forecast_count = 0
        recurring_forecast_total = 0
        forecast_start = max(start_date, date.today())
        for rule in recurring_rules:
            for occurrence_date in recurring_occurrences_between(rule, forecast_start, close_date):
                if _has_matching_recurring_transaction(conn, rule, occurrence_date):
                    continue
                amount_cents = int(rule["amount_cents"] or 0)
                items.append({
                    "id": None,
                    "recurring_rule_id": int(rule["id"]),
                    "description": rule["description"],
                    "category": rule["category"],
                    "account_name": rule["account_name"],
                    "kind": "expense",
                    "amount": money(amount_cents),
                    "payment_method": "credit",
                    "payment_method_display": rule["payment_method_display"] or "Crédito",
                    "occurred_at": occurrence_date.isoformat(),
                    "is_opening_balance": False,
                    "is_forecast": True,
                    "is_recurring_forecast": True,
                })
                total += amount_cents
                recurring_forecast_total += amount_cents
                forecast_count += 1

        items.sort(key=lambda item: (str(item.get("occurred_at") or ""),
                                     0 if item.get("is_opening_balance") else 1,
                                     1 if item.get("is_forecast") else 0,
                                     int(item.get("id") or 0)))
        today_iso = date.today().isoformat()
        # Future-dated single purchases are not on the bank's bill yet. Installments are: banks
        # charge each installment when the cycle opens, whatever date Luca shows for it.
        scheduled_cents = sum(int(r["amount_cents"]) if r["kind"] == "expense" else -int(r["amount_cents"])
                              for r in rows if str(r["occurred_at"])[:10] > today_iso
                              and int(r["installments_total"] or 1) <= 1 and not r["is_opening_balance"])
        payments: list[dict[str, Any]] = []
        if due_date:
            previous_month = month_add(date(year, month, 1), -1)
            previous_due = _card_statement_dates(card, previous_month.year, previous_month.month)[2]
            window_start = (previous_due or start_date).isoformat()
            for pay in conn.execute(
                """SELECT p.id,p.amount_cents,p.occurred_at,p.description,a.name from_account
                   FROM credit_payments p JOIN accounts a ON a.id=p.from_account_id
                   WHERE p.credit_account_id=? AND substr(p.occurred_at,1,10)>? AND substr(p.occurred_at,1,10)<=?
                   ORDER BY p.occurred_at,p.id""", (card_id, window_start, due_date.isoformat())).fetchall():
                payments.append({"id": pay["id"], "amount": money(pay["amount_cents"]), "date": str(pay["occurred_at"])[:10],
                                 "description": pay["description"], "from_account": pay["from_account"]})
        payments_cents = sum(to_cents(Decimal(p["amount"])) for p in payments)
        actual_cents = total - recurring_forecast_total
        # Same rule as the account cards: payments and credits settle the oldest bills first.
        # Everything charged up to this closing, minus everything paid (or credited after the
        # closing) up to this due date, is what is still open; it can't exceed this bill.
        period_end_iso = close_date.isoformat()
        # A bill paid late is still paid: count everything up to today (or up to the due date).
        settle_until = max((due_date or close_date).isoformat(), date.today().isoformat())
        charged_through = int(conn.execute(
            """SELECT COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE -amount_cents END),0)
               FROM transactions WHERE account_id=? AND payment_method='credit' AND substr(occurred_at,1,10)<=?""",
            (card_id, period_end_iso)).fetchone()[0])
        if card["account_type"] == "credit_card":
            charged_through += int(card["initial_balance_cents"] or 0)
        paid_through = int(conn.execute(
            "SELECT COALESCE(SUM(amount_cents),0) FROM credit_payments WHERE credit_account_id=? AND substr(occurred_at,1,10)<=?",
            (card_id, settle_until)).fetchone()[0])
        credits_after_close = int(conn.execute(
            """SELECT COALESCE(SUM(amount_cents),0) FROM transactions
               WHERE account_id=? AND payment_method='credit' AND kind='income'
                 AND substr(occurred_at,1,10)>? AND substr(occurred_at,1,10)<=?""",
            (card_id, period_end_iso, settle_until)).fetchone()[0])
        remaining_cents = max(0, min(total, charged_through + recurring_forecast_total - paid_through - credits_after_close))
        settled_cents = max(0, total - remaining_cents)
        closed = close_date.isoformat() < today_iso
        if closed and remaining_cents == 0 and actual_cents > 0:
            status = "paid"
        elif closed:
            status = "overdue" if due_date and due_date.isoformat() < today_iso else "closed"
        else:
            status = "open"
        return {"card": card["name"], "period_start": start_date.isoformat(), "period_end": close_date.isoformat(),
                "status": status, "payments": payments, "payments_total": money(payments_cents),
                "remaining": money(remaining_cents), "settled_total": money(settled_cents),
                "not_yet_charged_total": money(recurring_forecast_total + max(0, scheduled_cents)),
                "charged_total": money(actual_cents - max(0, scheduled_cents)),
                "due_date": due_date.isoformat() if due_date else None,
                "total": money(total), "opening_balance_total": money(opening_total),
                "actual_total": money(total - recurring_forecast_total),
                "recurring_forecast_total": money(recurring_forecast_total),
                "forecast_count": forecast_count, "items": items}


@app.get("/budgets", tags=["Limites mensais"])
def list_budgets(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12)):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM budgets WHERE year=? AND month=? ORDER BY category", (year,month)).fetchall()
        result = []
        for row in rows:
            spent = conn.execute("""SELECT COALESCE(SUM(amount_cents),0) total FROM (
                SELECT t.amount_cents FROM transactions t
                WHERE t.kind='expense' AND COALESCE(t.is_opening_balance,0)=0
                  AND t.category=? COLLATE NOCASE AND substr(t.occurred_at,1,4)=?
                  AND substr(t.occurred_at,6,2)=? AND substr(t.occurred_at,1,10)<=?
                  AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id)
                UNION ALL
                SELECT s.amount_cents FROM transaction_splits s JOIN transactions t ON t.id=s.transaction_id
                WHERE t.kind='expense' AND COALESCE(t.is_opening_balance,0)=0
                  AND s.category=? COLLATE NOCASE AND substr(t.occurred_at,1,4)=?
                  AND substr(t.occurred_at,6,2)=? AND substr(t.occurred_at,1,10)<=?
            )""", (row["category"],f"{year:04d}",f"{month:02d}",date.today().isoformat(),row["category"],f"{year:04d}",f"{month:02d}",date.today().isoformat())).fetchone()["total"]
            result.append({"id":row["id"],"category":row["category"],"year":year,"month":month,"amount":money(row["amount_cents"]),"spent":money(spent),"remaining":money(row["amount_cents"]-spent),"percent":round(spent/row["amount_cents"]*100,1)})
        return result


@app.post("/budgets", tags=["Limites mensais"], status_code=201)
def upsert_budget(payload: BudgetCreate):
    amount = to_cents(payload.amount)
    if amount <= 0: raise HTTPException(status_code=422, detail="O limite precisa ser maior que zero.")
    with get_connection() as conn:
        conn.execute("INSERT INTO budgets(category,year,month,amount_cents) VALUES(?,?,?,?) ON CONFLICT(category,year,month) DO UPDATE SET amount_cents=excluded.amount_cents", (payload.category.strip(),payload.year,payload.month,amount))
        row = conn.execute("SELECT * FROM budgets WHERE category=? COLLATE NOCASE AND year=? AND month=?", (payload.category.strip(),payload.year,payload.month)).fetchone()
        return {"id":row["id"],"category":row["category"],"year":row["year"],"month":row["month"],"amount":money(row["amount_cents"])}


class BudgetCopy(BaseModel):
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    source_year: int | None = Field(default=None, ge=2000, le=2100)
    source_month: int | None = Field(default=None, ge=1, le=12)


@app.post("/budgets/copy", tags=["Limites mensais"])
def copy_budgets(payload: BudgetCopy):
    """Repeat another month's limits (default: the previous month) without overwriting existing ones."""
    if (payload.source_year is None) != (payload.source_month is None):
        raise HTTPException(status_code=422, detail="Informe o ano e o mês de origem, ou nenhum dos dois.")
    if payload.source_year is None:
        previous = month_add(date(payload.year, payload.month, 1), -1)
        source_year, source_month = previous.year, previous.month
    else:
        source_year, source_month = payload.source_year, payload.source_month
    if (source_year, source_month) == (payload.year, payload.month):
        raise HTTPException(status_code=422, detail="Escolha um mês de origem diferente do mês de destino.")
    with get_connection() as conn:
        available = conn.execute("SELECT COUNT(*) FROM budgets WHERE year=? AND month=?", (source_year, source_month)).fetchone()[0]
        cursor = conn.execute(
            """INSERT OR IGNORE INTO budgets(category,year,month,amount_cents)
               SELECT category,?,?,amount_cents FROM budgets WHERE year=? AND month=?""",
            (payload.year, payload.month, source_year, source_month),
        )
        copied = max(0, cursor.rowcount)
    source_label = f"{source_month:02d}/{source_year}"
    if not available:
        message = f"Não há limites cadastrados em {source_label} para copiar."
    elif not copied:
        message = f"Os limites de {source_label} já existem neste mês."
    else:
        message = f"{plural(copied, 'limite copiado', 'limites copiados')} de {source_label}."
    return {"copied": copied, "available": int(available), "source_period": f"{source_year:04d}-{source_month:02d}", "message": message}


@app.delete("/budgets/{budget_id}", tags=["Limites mensais"])
def delete_budget(budget_id: int):
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM budgets WHERE id=?", (budget_id,))
        if not cur.rowcount: raise HTTPException(status_code=404, detail="Limite não encontrado.")
        return {"message":"Limite removido."}


@app.get("/goals", tags=["Metas"])
def list_goals():
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM goals WHERE active=1 ORDER BY created_at DESC").fetchall()
        return [{"id":r["id"],"name":r["name"],"target_amount":money(r["target_cents"]),"current_amount":money(r["current_cents"]),"remaining":money(max(0,r["target_cents"]-r["current_cents"])),"percent":round(min(100,r["current_cents"]/r["target_cents"]*100),1),"target_date":r["target_date"],"notes":r["notes"]} for r in rows]


@app.post("/goals", tags=["Metas"], status_code=201)
def create_goal(payload: GoalCreate):
    target = to_cents(payload.target_amount); current = to_cents(payload.current_amount)
    if current > target: current = target
    with get_connection() as conn:
        cur = conn.execute("INSERT INTO goals(name,target_cents,current_cents,target_date,notes) VALUES(?,?,?,?,?)", (payload.name.strip(),target,current,payload.target_date.isoformat() if payload.target_date else None,payload.notes))
        if current:
            conn.execute("INSERT INTO goal_movements(goal_id,kind,amount_cents,description,occurred_at) VALUES(?,?,?,?,?)", (cur.lastrowid,"contribution",current,"Saldo inicial da meta",date.today().isoformat()))
        return {"id":cur.lastrowid,"name":payload.name,"target_amount":money(target),"current_amount":money(current)}


@app.post("/goals/{goal_id}/movements", tags=["Metas"])
def goal_movement(goal_id: int, payload: dict[str, Any] = Body(...)):
    kind = payload.get("kind", "contribution")
    if kind not in ("contribution", "withdrawal"):
        raise HTTPException(status_code=422, detail="Tipo deve ser contribution ou withdrawal.")
    try: amount = to_cents(_positive_money(Decimal(str(payload.get("amount")))))
    except Exception: raise HTTPException(status_code=422, detail="Informe um valor válido, entre R$ 0,01 e R$ 999.999.999,99.")
    if amount <= 0: raise HTTPException(status_code=422, detail="O valor precisa ser maior que zero.")
    if payload.get("occurred_at"):
        try:
            datetime.fromisoformat(str(payload["occurred_at"]))
        except ValueError:
            raise HTTPException(status_code=422, detail="Informe uma data válida para a movimentação da meta.")
    with get_connection() as conn:
        goal = conn.execute("SELECT * FROM goals WHERE id=? AND active=1", (goal_id,)).fetchone()
        if not goal: raise HTTPException(status_code=404, detail="Meta não encontrada.")
        new_value = goal["current_cents"] + amount if kind=="contribution" else goal["current_cents"] - amount
        if new_value < 0: raise HTTPException(status_code=422, detail="A retirada supera o valor acumulado na meta.")
        conn.execute("UPDATE goals SET current_cents=? WHERE id=?", (new_value,goal_id))
        conn.execute("INSERT INTO goal_movements(goal_id,kind,amount_cents,description,occurred_at) VALUES(?,?,?,?,?)", (goal_id,kind,amount,payload.get("description"),as_iso(payload.get("occurred_at"))))
        return {"goal_id":goal_id,"current_amount":money(new_value),"target_amount":money(goal["target_cents"])}


@app.delete("/goals/{goal_id}", tags=["Metas"])
def archive_goal(goal_id: int):
    with get_connection() as conn:
        cur = conn.execute("UPDATE goals SET active=0 WHERE id=?", (goal_id,))
        if not cur.rowcount: raise HTTPException(status_code=404, detail="Meta não encontrada.")
        return {"message":"Meta arquivada."}


@app.get("/investments/overview", tags=["Economias e investimentos"])
def investments_overview():
    """Portfolio view built from existing savings/investment accounts, avoiding duplicate balances."""
    with get_connection() as conn:
        account_rows = conn.execute(
            "SELECT * FROM accounts WHERE active=1 AND account_type IN ('savings','investment') ORDER BY account_type,name COLLATE NOCASE"
        ).fetchall()
        accounts = [account_to_dict(conn, row) for row in account_rows]
        savings = sum(item["balance_cents"] for item in accounts if item["account_type"] == "savings")
        invested = sum(item["balance_cents"] for item in accounts if item["account_type"] == "investment")
        goals_rows = conn.execute("SELECT * FROM goals WHERE active=1 ORDER BY created_at DESC").fetchall()
        goals = []
        for goal in goals_rows:
            target = int(goal["target_cents"] or 0)
            current = int(goal["current_cents"] or 0)
            goals.append({
                "id": goal["id"], "name": goal["name"], "target_amount": money(target),
                "current_amount": money(current), "remaining": money(max(0, target-current)),
                "percent": round(min(100, current/target*100), 1) if target else 0,
                "target_date": goal["target_date"],
            })
        return {
            "savings_total": money(savings), "investment_total": money(invested),
            "combined_total": money(savings+invested), "savings_accounts": [a for a in accounts if a["account_type"] == "savings"],
            "investment_accounts": [a for a in accounts if a["account_type"] == "investment"],
            "goals": goals,
        }


@app.get("/recurring", tags=["Recorrências"])
def list_recurring(include_inactive: bool = False):
    with get_connection() as conn:
        where = "" if include_inactive else "WHERE r.active=1"
        rows = conn.execute(f"""SELECT r.*,a.name account_name,pm.name payment_method_display
            FROM recurring_rules r JOIN accounts a ON a.id=r.account_id
            LEFT JOIN payment_methods pm ON pm.id=r.payment_method_id
            {where} ORDER BY r.active DESC,r.next_due_date""").fetchall()
        return [{"id":r["id"],"account_id":r["account_id"],"account_name":r["account_name"],"kind":r["kind"],
                 "amount":money(r["amount_cents"]),"description":r["description"],"category":r["category"],
                 "payment_method":r["payment_method"],"payment_method_id":r["payment_method_id"],
                 "payment_method_display":r["payment_method_display"] or r["payment_method"],
                 "frequency":r["frequency"],"next_due_date":r["next_due_date"],"active":bool(r["active"])} for r in rows]


@app.post("/recurring", tags=["Recorrências"], status_code=201)
def create_recurring(payload: RecurringCreate):
    amount = to_cents(payload.amount)
    with get_connection() as conn:
        account = get_account_or_404(conn, payload.account_id)
        method_id = payload.payment_method_id
        method_code = payload.payment_method
        # An explicitly selected method must win over the account/profile default.
        # Use the configured default only when the API caller omitted both fields.
        if method_id is None and method_code is None:
            default = default_payment_method_for(conn, payload.account_id)
            method_id = int(default["id"]) if default else None
        if method_id is not None:
            pm = conn.execute("SELECT * FROM payment_methods WHERE id=? AND active=1", (method_id,)).fetchone()
            if not pm:
                raise HTTPException(status_code=422, detail="Forma de pagamento não encontrada ou inativa.")
            method_code = pm["code"]
        else:
            method_code = method_code or "other"
            pm = conn.execute("SELECT * FROM payment_methods WHERE code=? AND active=1 ORDER BY is_system DESC,id LIMIT 1", (method_code,)).fetchone()
            method_id = pm["id"] if pm else None
        if account["account_type"] == "credit_card" and method_code != "credit":
            raise HTTPException(status_code=422, detail="Contas antigas de cartão devem usar a forma Crédito.")
        if len(payload.description.strip()) < 2 or len(payload.category.strip()) < 2:
            raise HTTPException(status_code=422, detail="Informe descrição e categoria da recorrência.")
        cur = conn.execute("""INSERT INTO recurring_rules(account_id,kind,amount_cents,description,category,payment_method,payment_method_id,frequency,next_due_date,anchor_day,anchor_month)
          VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (payload.account_id,payload.kind,amount,payload.description.strip(),payload.category.strip(),method_code,method_id,payload.frequency,payload.next_due_date.isoformat(),payload.next_due_date.day,payload.next_due_date.month))
        return {"id":cur.lastrowid,"message":"Recorrência cadastrada."}


@app.patch("/recurring/{rule_id}", tags=["Recorrências"])
def update_recurring(rule_id: int, payload: RecurringUpdate):
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=422, detail="Informe ao menos um campo para atualizar.")
    required_values = {"account_id", "kind", "amount", "description", "category", "frequency", "next_due_date"}
    if any(key in data and data[key] is None for key in required_values):
        raise HTTPException(status_code=422, detail="Os campos informados não podem ficar vazios.")

    with get_connection() as conn:
        current = conn.execute("SELECT * FROM recurring_rules WHERE id=?", (rule_id,)).fetchone()
        if current is None:
            raise HTTPException(status_code=404, detail="Recorrência não encontrada.")

        account_id = data.get("account_id", current["account_id"])
        account = get_account_or_404(conn, account_id)
        kind = data.get("kind", current["kind"])
        amount_cents = to_cents(data["amount"]) if "amount" in data else current["amount_cents"]
        description = data.get("description", current["description"])
        category = data.get("category", current["category"])
        frequency = data.get("frequency", current["frequency"])
        next_due_date = data.get("next_due_date", date.fromisoformat(current["next_due_date"]))

        method_id = data.get("payment_method_id", current["payment_method_id"])
        method_code = data.get("payment_method", current["payment_method"])
        if method_id is not None:
            method = conn.execute("SELECT * FROM payment_methods WHERE id=? AND active=1", (method_id,)).fetchone()
            if method is None:
                raise HTTPException(status_code=422, detail="Forma de pagamento não encontrada ou inativa.")
            method_code = method["code"]
        elif "payment_method" in data:
            method = conn.execute(
                "SELECT * FROM payment_methods WHERE code=? AND active=1 ORDER BY is_system DESC,id LIMIT 1",
                (method_code,),
            ).fetchone()
            method_id = method["id"] if method else None

        if account["account_type"] == "credit_card" and method_code != "credit":
            raise HTTPException(status_code=422, detail="Contas antigas de cartão devem usar a forma Crédito.")

        anchor_day = next_due_date.day if "next_due_date" in data else int(current["anchor_day"] or next_due_date.day)
        anchor_month = next_due_date.month if "next_due_date" in data else int(current["anchor_month"] or next_due_date.month)
        active = int(bool(data.get("active", current["active"])))
        conn.execute(
            """UPDATE recurring_rules SET account_id=?,kind=?,amount_cents=?,description=?,category=?,
               payment_method=?,payment_method_id=?,frequency=?,next_due_date=?,anchor_day=?,anchor_month=?,active=? WHERE id=?""",
            (account_id, kind, amount_cents, description.strip(), category, method_code, method_id,
             frequency, next_due_date.isoformat(), anchor_day, anchor_month, active, rule_id),
        )
        return {"id": rule_id, "active": bool(active), "message": "Recorrência atualizada."}


@app.post("/recurring/generate", tags=["Recorrências"])
def generate_recurring(through: date | None = None):
    through = through or date.today()
    with get_connection() as conn:
        generated = _generate_recurring_for_connection(conn, through)
    return {"generated": generated, "through": through.isoformat()}


@app.delete("/recurring/{rule_id}", tags=["Recorrências"])
def delete_recurring(rule_id: int):
    with get_connection() as conn:
        cur = conn.execute("UPDATE recurring_rules SET active=0 WHERE id=?", (rule_id,))
        if not cur.rowcount: raise HTTPException(status_code=404, detail="Recorrência não encontrada.")
        return {"message":"Recorrência desativada."}


# Friend commitments have their own ledger; every new settlement also creates a linked bank movement.
@app.get("/friends/overview", tags=["Devendo / A receber"])
def friends_overview(include_settled: bool = True):
    with get_connection() as conn:
        entries = list_friend_entries(conn, include_settled=include_settled)
        receivable = sum(item["remaining_cents"] for item in entries if item["direction"] == "receivable")
        payable = sum(item["remaining_cents"] for item in entries if item["direction"] == "payable")
        by_person: dict[str, dict[str, Any]] = {}
        for item in entries:
            person = by_person.setdefault(item["person_name"], {"person_name": item["person_name"], "receivable_cents": 0, "payable_cents": 0, "open_items": 0})
            key = "receivable_cents" if item["direction"] == "receivable" else "payable_cents"
            person[key] += item["remaining_cents"]
            person["open_items"] += 1 if item["remaining_cents"] else 0
        people = []
        for person in sorted(by_person.values(), key=lambda p: p["person_name"].casefold()):
            people.append({**person, "receivable": money(person["receivable_cents"]), "payable": money(person["payable_cents"]), "net": money(person["receivable_cents"]-person["payable_cents"])})
        return {"receivable_total": money(receivable), "payable_total": money(payable), "net_total": money(receivable-payable),
                "receivable_cents": receivable, "payable_cents": payable, "net_cents": receivable-payable,
                "open_count": sum(1 for item in entries if item["remaining_cents"] > 0),
                "entries": entries, "people": people}


@app.post("/friends/entries", tags=["Devendo / A receber"], status_code=201)
def create_friend_entry(payload: FriendEntryCreate):
    amount_cents = to_cents(payload.amount)
    if amount_cents <= 0:
        raise HTTPException(status_code=422, detail="O valor precisa ser maior que zero.")
    person_name = " ".join(payload.person_name.split())
    if not person_name:
        raise HTTPException(status_code=422, detail="Informe o nome da pessoa.")
    remind_on = payload.remind_on or payload.due_date
    with get_connection() as conn:
        # SQLite's built-in NOCASE collation is ASCII-only; casefold handles accented names too.
        existing = next((row for row in conn.execute("SELECT id,name FROM friends WHERE active=1").fetchall()
                         if row["name"].casefold() == person_name.casefold()), None)
        if existing:
            friend_id = existing["id"]
        else:
            cursor = conn.execute("INSERT INTO friends(name) VALUES(?)", (person_name,))
            friend_id = cursor.lastrowid
        cursor = conn.execute(
            """INSERT INTO friend_entries(friend_id,direction,description,amount_cents,due_date,remind_on,reminder_enabled,notes)
               VALUES(?,?,?,?,?,?,?,?)""",
            (friend_id, payload.direction, payload.description.strip(), amount_cents,
             payload.due_date.isoformat() if payload.due_date else None,
             remind_on.isoformat() if remind_on else None,
             1 if payload.reminder_enabled and remind_on else 0, payload.notes),
        )
        return friend_entry_dict(conn, cursor.lastrowid)


@app.patch("/friends/entries/{entry_id}", tags=["Devendo / A receber"])
def update_friend_entry(entry_id: int, payload: FriendEntryUpdate):
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=422, detail="Nenhuma alteração informada.")
    if any(data.get(key, "") is None for key in ("description", "amount", "reminder_enabled")):
        raise HTTPException(status_code=422, detail="Descrição, valor e lembrete não podem ficar vazios.")
    if "description" in data:
        data["description"] = data["description"].strip()
    if "reminder_enabled" in data:
        data["reminder_enabled"] = 1 if data["reminder_enabled"] else 0
    with get_connection() as conn:
        current = conn.execute("SELECT * FROM friend_entries WHERE id=?", (entry_id,)).fetchone()
        if current is None:
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        if "amount" in data:
            cents = to_cents(data.pop("amount"))
            paid = conn.execute("SELECT COALESCE(SUM(amount_cents),0) total FROM friend_settlements WHERE entry_id=?", (entry_id,)).fetchone()["total"]
            if cents < paid:
                raise HTTPException(status_code=422, detail="O valor total não pode ser menor que o que já foi pago/recebido.")
            data["amount_cents"] = cents
        if "due_date" in data:
            data["due_date"] = data["due_date"].isoformat() if data["due_date"] else None
        if "remind_on" in data:
            data["remind_on"] = data["remind_on"].isoformat() if data["remind_on"] else None
        if data.get("reminder_enabled") and data.get("remind_on", current["remind_on"]) is None:
            data["remind_on"] = data.get("due_date", current["due_date"])
        if not data.get("reminder_enabled", current["reminder_enabled"]):
            data["last_reminded_on"] = None
        if data:
            assignments = ",".join(f"{key}=?" for key in data)
            conn.execute(f"UPDATE friend_entries SET {assignments} WHERE id=?", (*data.values(), entry_id))
        return friend_entry_dict(conn, entry_id)


@app.post("/friends/entries/{entry_id}/settlements", tags=["Devendo / A receber"], status_code=201)
def create_friend_settlement(entry_id: int, payload: FriendSettlementCreate):
    amount_cents = to_cents(payload.amount)
    if amount_cents <= 0:
        raise HTTPException(status_code=422, detail="O valor precisa ser maior que zero.")
    with get_connection() as conn:
        current = friend_entry_dict(conn, entry_id)
        # Future-dated settlements reserve part of the amount, but only affect
        # today's bank balance when their effective date arrives.
        committed = conn.execute(
            "SELECT COALESCE(SUM(amount_cents),0) total FROM friend_settlements WHERE entry_id=?",
            (entry_id,),
        ).fetchone()["total"]
        original = conn.execute("SELECT amount_cents FROM friend_entries WHERE id=?", (entry_id,)).fetchone()["amount_cents"]
        available_to_schedule = max(0, int(original) - int(committed or 0))
        if amount_cents > available_to_schedule:
            raise HTTPException(status_code=422, detail=f"O valor ultrapassa o saldo ainda não comprometido de R$ {format_brl(Decimal(available_to_schedule)/100)}.")

        # A settlement and its optional bank movement are saved atomically.
        # Automatic movement creation is on by default, but can be disabled when
        # the user has already registered that cash movement manually.
        transaction = None
        account = None
        account_id = None
        payment_method_id = None
        transaction_kind = "income" if current["direction"] == "receivable" else "expense"
        transaction_description = (
            f"Recebimento de {current['person_name']}: {current['description']}"
            if current["direction"] == "receivable" else
            f"Pagamento para {current['person_name']}: {current['description']}"
        )[:160]
        transaction_category = "Reembolsos" if current["direction"] == "receivable" else "Dívidas e financiamentos"

        if payload.create_transaction:
            account_id = payload.account_id or get_default_account_id(conn)
            if not account_id:
                raise HTTPException(status_code=422, detail="Cadastre uma conta bancária antes de registrar pagamentos ou recebimentos.")
            account = get_account_or_404(conn, int(account_id))
            if account["account_type"] == "credit_card":
                raise HTTPException(status_code=422, detail="Escolha uma conta bancária, carteira ou poupança. Acertos entre pessoas não podem ser lançados no cartão de crédito.")

            payment_method_id = payload.payment_method_id
            if payment_method_id:
                method = conn.execute(
                    "SELECT id,code FROM payment_methods WHERE id=? AND active=1", (int(payment_method_id),)
                ).fetchone()
                if not method:
                    raise HTTPException(status_code=422, detail="Forma de pagamento não encontrada ou inativa.")
            else:
                method = default_payment_method_for(conn, int(account_id))
                if not method or method["code"] == "credit":
                    method = conn.execute(
                        "SELECT id,code FROM payment_methods WHERE active=1 AND code<>'credit' "
                        "ORDER BY CASE code WHEN 'pix' THEN 0 WHEN 'debit' THEN 1 WHEN 'cash' THEN 2 ELSE 3 END, is_system DESC,id LIMIT 1"
                    ).fetchone()
                payment_method_id = int(method["id"]) if method else None
            if method and method["code"] == "credit":
                raise HTTPException(status_code=422, detail="Use uma forma de pagamento diferente de Crédito para registrar este acerto.")
            payment_method = method["code"] if method else "other"

            occurred_at = datetime.combine(payload.settled_at, datetime.min.time()).replace(hour=12)
            transaction = create_transaction_rows(conn, {
                "account_id": int(account_id),
                "kind": transaction_kind,
                "amount": Decimal(amount_cents) / Decimal(100),
                "description": transaction_description,
                "category": transaction_category,
                "payment_method": payment_method,
                "payment_method_id": payment_method_id,
                "occurred_at": occurred_at,
                "notes": f"Gerado automaticamente pelo acerto entre pessoas #{entry_id}.",
                "installments_total": 1,
            })[0]

        cursor = conn.execute(
            "INSERT INTO friend_settlements(entry_id,amount_cents,settled_at,description,transaction_id) VALUES(?,?,?,?,?)",
            (entry_id, amount_cents, payload.settled_at.isoformat(), payload.description, transaction["id"] if transaction else None),
        )
        result = friend_entry_dict(conn, entry_id)
        result["created_transaction"] = ({
            "id": transaction["id"],
            "kind": transaction_kind,
            "amount": money(amount_cents),
            "description": transaction_description,
            "account_id": int(account_id),
            "account_name": account["name"],
            "payment_method_id": payment_method_id,
            "payment_method": payment_method,
            "settled_at": payload.settled_at.isoformat(),
        } if transaction else None)
        result["transaction_created"] = bool(transaction)
        result["settlement_id"] = cursor.lastrowid
        return result


@app.delete("/friends/entries/{entry_id}/settlements/{settlement_id}", tags=["Devendo / A receber"])
def delete_friend_settlement(entry_id: int, settlement_id: int):
    """Undo a settlement and its automatically-linked bank movement together."""
    with get_connection() as conn:
        if not conn.execute("SELECT 1 FROM friend_entries WHERE id=?", (entry_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        settlement = conn.execute(
            "SELECT id,transaction_id FROM friend_settlements WHERE id=? AND entry_id=?",
            (settlement_id, entry_id),
        ).fetchone()
        if not settlement:
            raise HTTPException(status_code=404, detail="Baixa não encontrada para este compromisso.")

        # Remove the link first (the FK uses ON DELETE RESTRICT), then remove
        # the exact automatic movement in the same database transaction.
        conn.execute("DELETE FROM friend_settlements WHERE id=?", (settlement_id,))
        transaction_id = settlement["transaction_id"]
        if transaction_id is not None:
            conn.execute("DELETE FROM transactions WHERE id=?", (transaction_id,))
        result = friend_entry_dict(conn, entry_id)
        result["deleted_transaction"] = transaction_id is not None
        result["deleted_transaction_id"] = transaction_id
        result["deleted_settlement_id"] = settlement_id
        return result


@app.get("/friends/entries/{entry_id}/settlements", tags=["Devendo / A receber"])
def list_friend_settlements(entry_id: int):
    with get_connection() as conn:
        if not conn.execute("SELECT 1 FROM friend_entries WHERE id=?", (entry_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        rows = conn.execute(
            """SELECT s.id,s.amount_cents,s.settled_at,s.description,s.created_at,s.transaction_id,
                      t.account_id,a.name AS account_name,t.description AS transaction_description
               FROM friend_settlements s
               LEFT JOIN transactions t ON t.id=s.transaction_id
               LEFT JOIN accounts a ON a.id=t.account_id
               WHERE s.entry_id=? ORDER BY s.settled_at DESC,s.id DESC""", (entry_id,)
        ).fetchall()
        return [{
            "id": row["id"], "amount": money(row["amount_cents"]), "settled_at": row["settled_at"],
            "description": row["description"], "created_at": row["created_at"],
            "transaction_id": row["transaction_id"], "account_id": row["account_id"],
            "account_name": row["account_name"], "transaction_description": row["transaction_description"],
        } for row in rows]


@app.delete("/friends/entries/{entry_id}", tags=["Devendo / A receber"])
def delete_friend_entry(entry_id: int):
    with get_connection() as conn:
        exists = conn.execute("SELECT 1 FROM friend_entries WHERE id=?", (entry_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        settlements = conn.execute("SELECT COUNT(*) total FROM friend_settlements WHERE entry_id=?", (entry_id,)).fetchone()["total"]
        if settlements:
            raise HTTPException(status_code=409, detail="Este registro já tem pagamentos. Preserve o histórico; edite os dados ou deixe o saldo zerado.")
        conn.execute("DELETE FROM friend_entries WHERE id=?", (entry_id,))
        return {"message": "Registro removido."}


@app.get("/friends/reminders", tags=["Lembretes"])
def friend_reminders():
    today = date.today().isoformat()
    with get_connection() as conn:
        all_open = list_friend_entries(conn, include_settled=False)
        due = [item for item in all_open if item["reminder_enabled"] and item["remind_on"] and item["remind_on"] <= today and item["last_reminded_on"] != today]
        return {"today": today, "count": len(due), "items": due}


@app.post("/friends/entries/{entry_id}/reminder/acknowledge", tags=["Lembretes"])
def acknowledge_friend_reminder(entry_id: int):
    today = date.today().isoformat()
    with get_connection() as conn:
        cursor = conn.execute("UPDATE friend_entries SET last_reminded_on=? WHERE id=? AND reminder_enabled=1", (today, entry_id))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Lembrete não encontrado ou desativado.")
        return {"message": "Lembrete dispensado por hoje."}


@app.get("/settings", tags=["Configurações"])
def get_settings():
    with get_connection() as conn:
        rows = conn.execute("SELECT key,value FROM settings").fetchall()
        values = {r["key"]:r["value"] for r in rows}
        default_method = values.get("default_payment_method_id")
        try:
            default_method_id = int(default_method) if default_method and str(default_method).isdigit() else None
        except (TypeError, ValueError):
            default_method_id = None
        if not default_method_id or not conn.execute("SELECT 1 FROM payment_methods WHERE id=? AND active=1", (default_method_id,)).fetchone():
            debit = conn.execute("SELECT id FROM payment_methods WHERE code='debit' AND active=1 ORDER BY is_system DESC,id LIMIT 1").fetchone()
            default_method_id = int(debit["id"]) if debit else None
            if default_method_id is not None:
                conn.execute("INSERT INTO settings(key,value) VALUES('default_payment_method_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(default_method_id),))
        return {"default_account_id":get_default_account_id(conn),"default_payment_method_id":default_method_id,
                "assistant_name":values.get("assistant_name","Luca"),
                "font_family": values.get("font_family", "Inter"), "font_scale": values.get("font_scale", "1.0"),
                "density": values.get("density", "comfortable"),
                "ollama_enabled":bool(os.getenv("OLLAMA_ENABLED","0")=="1"),"ollama_model":os.getenv("OLLAMA_MODEL","qwen2.5:3b"),"telegram_configured":bool(os.getenv("TELEGRAM_BOT_TOKEN"))}


@app.patch("/settings", tags=["Configurações"])
def update_settings(payload: dict[str, Any] = Body(...)):
    with get_connection() as conn:
        if "default_account_id" in payload:
            value = payload["default_account_id"]
            if value is not None:
                try:
                    value = int(value)
                except (TypeError, ValueError) as exc:
                    raise HTTPException(status_code=422, detail="Conta padrão inválida.") from exc
                account = get_account_or_404(conn, value)
                if account["account_type"] == "credit_card":
                    raise HTTPException(status_code=422, detail="Cartões de crédito não podem ser a conta padrão de novos lançamentos.")
            set_default_account(conn,int(value) if value is not None else None)
        if "default_payment_method_id" in payload:
            value = payload["default_payment_method_id"]
            if value is not None:
                try:
                    value = int(value)
                except (TypeError, ValueError) as exc:
                    raise HTTPException(status_code=422, detail="Forma de pagamento padrão inválida.") from exc
                method = conn.execute("SELECT id FROM payment_methods WHERE id=? AND active=1", (value,)).fetchone()
                if not method:
                    raise HTTPException(status_code=422, detail="A forma de pagamento padrão não existe ou está inativa.")
                value = str(value)
            else:
                raise HTTPException(status_code=422, detail="Escolha uma forma de pagamento padrão. O Luca mantém exatamente uma opção padrão por perfil.")
            conn.execute("INSERT INTO settings(key,value) VALUES('default_payment_method_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (value,))
        if "assistant_name" in payload:
            name = str(payload["assistant_name"]).strip()[:40] or "Luca"
            conn.execute("INSERT INTO settings(key,value) VALUES('assistant_name',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (name,))
        appearance_options = {
            "font_family": {"Inter", "Manrope", "Space Grotesk", "System"},
            "font_scale": {"0.9", "1.0", "1.1", "1.2"},
            "density": {"comfortable", "compact"},
        }
        for key, allowed in appearance_options.items():
            if key in payload:
                value = str(payload[key])
                if value not in allowed:
                    raise HTTPException(status_code=422, detail=f"Preferência de aparência inválida: {key}.")
                conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    return get_settings()


@app.get("/assistant/status", tags=["Assistente"])
def assistant_status():
    enabled = os.getenv("OLLAMA_ENABLED", "0") == "1"
    base_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    try:
        req = urllib.request.Request(base_url + "/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as response:
            data = json.loads(response.read().decode("utf-8"))
        models = [item.get("name", "") for item in data.get("models", [])]
        installed = any(name == model or name.startswith(model + ":") or model.startswith(name.split(":")[0] + ":") for name in models)
        return {"enabled":enabled,"running":True,"model":model,"model_installed":installed,"available_models":models}
    except Exception:
        return {"enabled":enabled,"running":False,"model":model,"model_installed":False,"available_models":[]}


@app.post("/assistant/parse", tags=["Assistente"])
def assistant_parse(payload: dict[str, str] = Body(...)):
    text = str(payload.get("text", "")).strip()
    if not text or len(text) > 1000:
        raise HTTPException(status_code=422, detail="Envie uma mensagem de até 1.000 caracteres.")
    with get_connection() as conn:
        accounts = [account_to_dict(conn,r) for r in conn.execute("SELECT * FROM accounts WHERE active=1").fetchall()]
        parsed = smart_parse(text, accounts, get_default_account_id(conn))
        if parsed.get("kind") in {"expense", "income"} and not explicit_category_requested(conn, text):
            suggestion = suggest_category_from_history(
                conn, str(parsed.get("description") or ""), kind=str(parsed.get("kind") or "expense")
            )
            if suggestion:
                parsed["category"] = suggestion["category"]
                parsed["category_learning"] = suggestion
        parsed = apply_default_payment_method(conn, parsed)
    return parsed


@app.post("/assistant/chat", tags=["Assistente"])
def assistant_chat(payload: dict[str, str] = Body(...)):
    question = str(payload.get("message", "")).strip()
    if not question or len(question)>1000:
        raise HTTPException(status_code=422, detail="Envie uma pergunta de até 1.000 caracteres.")
    lower = question.casefold()
    today = date.today()
    with get_connection() as conn:
        summary = get_summary()
        report = report_data(conn,today.year,today.month,realized_until=today)
        accounts = [account_to_dict(conn, row) for row in conn.execute("SELECT * FROM accounts WHERE active=1 ORDER BY name").fetchall()]

        # Answer friend-ledger questions from outstanding balances only, never from
        # original amounts or the linked bank movements (which would double-count).
        friend_entries = list_friend_entries(conn, include_settled=False)
        friend_names = [row["name"] for row in conn.execute("SELECT name FROM friends WHERE active=1").fetchall()]
        named_friend = next((name for name in sorted(friend_names, key=len, reverse=True) if name.casefold() in lower), None)
        asks_spending_question = any(word in lower for word in ["gastei", "gastos", "despesas", "despesa", "quanto foi", "quanto gastei"])
        asks_friend_balance = any(word in lower for word in ["saldo", "devo", "deve", "devendo", "devem", "receber", "pagar", "acerto", "pendente", "em aberto"])
        asks_friend_balance = asks_friend_balance or ("quanto" in lower and " com " in f" {lower} " and not asks_spending_question)
        if named_friend and asks_friend_balance and not asks_spending_question:
            person_entries = [item for item in friend_entries if item["person_name"].casefold() == named_friend.casefold()]
            receivable_cents = sum(item["remaining_cents"] for item in person_entries if item["direction"] == "receivable")
            payable_cents = sum(item["remaining_cents"] for item in person_entries if item["direction"] == "payable")
            net_cents = receivable_cents - payable_cents
            reply = (f"Com {named_friend}, você tem R$ {format_brl(Decimal(receivable_cents) / Decimal(100))} a receber e "
                     f"R$ {format_brl(Decimal(payable_cents) / Decimal(100))} a pagar. "
                     f"O saldo líquido é R$ {format_brl(Decimal(abs(net_cents)) / Decimal(100))} "
                     f"{'a seu favor' if net_cents >= 0 else 'a pagar' }.")
            return {"reply":reply, "source":"database"}

        asks_receivable = any(phrase in lower for phrase in ["a receber", "me devem", "tenho para receber", "tenho que receber", "tenho a receber"])
        asks_payable = any(phrase in lower for phrase in ["a pagar", "vou pagar", "devo pagar", "preciso pagar", "tenho que pagar", "devo aos", "devo para", "devo a "])
        if asks_receivable or asks_payable:
            receivable_cents = sum(item["remaining_cents"] for item in friend_entries if item["direction"] == "receivable")
            payable_cents = sum(item["remaining_cents"] for item in friend_entries if item["direction"] == "payable")
            if asks_receivable and not asks_payable:
                reply = f"Você tem R$ {format_brl(Decimal(receivable_cents) / Decimal(100))} a receber de amigos, considerando apenas valores ainda pendentes."
            elif asks_payable and not asks_receivable:
                reply = f"Você tem R$ {format_brl(Decimal(payable_cents) / Decimal(100))} a pagar a amigos, considerando apenas valores ainda pendentes."
            else:
                reply = (f"Você tem R$ {format_brl(Decimal(receivable_cents) / Decimal(100))} a receber e "
                         f"R$ {format_brl(Decimal(payable_cents) / Decimal(100))} a pagar. "
                         f"O saldo líquido é R$ {format_brl(Decimal(abs(receivable_cents-payable_cents)) / Decimal(100))} "
                         f"{'a seu favor' if receivable_cents >= payable_cents else 'a pagar'}.")
            return {"reply":reply, "source":"database"}

        # Prefer a specifically named account over a consolidated balance answer.
        named_account = next((a for a in sorted(accounts, key=lambda item: len(item["name"]), reverse=True)
                              if a["name"].casefold() in lower), None)
        if named_account and any(word in lower for word in ["saldo", "quanto tenho", "quanto tem", "disponível", "disponivel"]):
            if named_account["account_type"] == "credit_card":
                return {"reply":f"O saldo devedor registrado no {named_account['name']} é R$ {format_brl(named_account['balance'])}.", "source":"database"}
            return {"reply":f"O saldo registrado em {named_account['name']} é R$ {format_brl(named_account['balance'])}.", "source":"database"}

        # A category-specific question must not fall through to the overall monthly total.
        category_names = [row["category"] for row in conn.execute("SELECT DISTINCT category FROM transactions WHERE kind='expense' AND COALESCE(is_opening_balance,0)=0").fetchall()]
        requested_category = next((name for name in sorted(category_names, key=len, reverse=True) if name.casefold() in lower), None)
        asks_spending = any(word in lower for word in ["gastei", "gastos", "despesas", "despesa", "quanto foi", "quanto gastei"])
        if requested_category and asks_spending:
            row = conn.execute(
                "SELECT COALESCE(SUM(amount_cents),0) total FROM transactions WHERE kind='expense' AND COALESCE(is_opening_balance,0)=0 AND lower(category)=lower(?) AND substr(occurred_at,1,7)=? AND substr(occurred_at,1,10)<=?",
                (requested_category, today.strftime("%Y-%m"), today.isoformat()),
            ).fetchone()
            total = money(row["total"])
            return {"reply":f"Neste mês, seus gastos registrados em {requested_category} somam R$ {format_brl(total)}.", "source":"database"}

        if any(k in lower for k in ["saldo", "quanto tenho", "patrimônio", "patrimonio", "total nas contas"]):
            return {"reply":f"Somando suas contas, você tem R$ {format_brl(summary['assets_total'])} disponíveis. As compras registradas como crédito e ainda não quitadas somam R$ {format_brl(summary['credit_card_debt_total'])}. Seu patrimônio líquido registrado é R$ {format_brl(summary['net_worth'])}.", "source":"database"}
        if asks_spending:
            return {"reply":f"Neste mês, suas despesas registradas somam R$ {format_brl(report['expense_total'])}. Suas receitas somam R$ {format_brl(report['income_total'])}. O resultado registrado é R$ {format_brl(report['monthly_result'])}.","source":"database","report":report}
        if any(k in lower for k in ["categoria", "maiores gastos", "onde gasto"]):
            categories = report["expenses_by_category"][:5]
            if categories:
                lines = "\n".join(f"• {r['category']}: R$ {format_brl(r['amount'])}" for r in categories)
                return {"reply":"Suas maiores categorias de despesas neste mês são:\n"+lines,"source":"database","report":report}
        friend_by_person: dict[str, dict[str, Any]] = {}
        for item in friend_entries:
            person = friend_by_person.setdefault(item["person_name"], {"name":item["person_name"],"receivable_cents":0,"payable_cents":0})
            key = "receivable_cents" if item["direction"] == "receivable" else "payable_cents"
            person[key] += item["remaining_cents"]
        friend_receivable = sum(item["remaining_cents"] for item in friend_entries if item["direction"] == "receivable")
        friend_payable = sum(item["remaining_cents"] for item in friend_entries if item["direction"] == "payable")
        context = {
            "summary":summary,
            "month_report":report,
            "budgets":list_budgets(today.year,today.month),
            "goals":list_goals(),
            "friends_ledger": {
                "receivable_total":money(friend_receivable),
                "payable_total":money(friend_payable),
                "net_total":money(friend_receivable-friend_payable),
                "people":[{"name":p["name"],"receivable":money(p["receivable_cents"]),"payable":money(p["payable_cents"])} for p in friend_by_person.values()],
            },
        }
    ai_enabled = os.getenv("OLLAMA_ENABLED","0")=="1"
    if ai_enabled:
        reply = ollama_chat([
            {"role":"system","content":"Você é Luca, assistente de organização financeira pessoal. Responda em português brasileiro, com clareza e sem inventar números. Use somente o contexto JSON fornecido para fatos financeiros. Não dê recomendação de investimento nem peça credenciais bancárias. Diferencie saldo disponível, compras no crédito pendentes, limites mensais e metas."},
            {"role":"user","content":"Contexto financeiro atual (JSON): "+json.dumps(context,ensure_ascii=False)+"\n\nPergunta: "+question},
        ])
        if reply:
            return {"reply":reply,"source":"ollama"}
    return {"reply":"Posso consultar seus saldos, gastos do mês, categorias e valores pendentes a receber ou pagar aos amigos. Para respostas mais conversacionais, ative a IA local do Ollama nas configurações do projeto. Nenhum dado foi alterado.","source":"fallback"}


@app.post("/assistant/transcribe", tags=["Assistente"])
async def assistant_transcribe(file: UploadFile = File(...)):
    suffix = Path(file.filename or "audio.webm").suffix or ".webm"
    content = await file.read(25*1024*1024 + 1)
    if len(content)>25*1024*1024:
        raise HTTPException(status_code=413, detail="O áudio deve ter no máximo 25 MB.")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False,suffix=suffix) as temp:
            temp.write(content); temp_path=temp.name
        try:
            text = transcribe_audio(temp_path)
        except (AudioTranscriptionUnavailable, AudioTranscriptionError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not text:
            raise HTTPException(status_code=422, detail="Não consegui identificar fala no áudio.")
        return {"text":text}
    finally:
        if temp_path and os.path.exists(temp_path): os.unlink(temp_path)


@app.get("/assistant/audio/status", tags=["Assistente"])
def assistant_audio_status():
    """Diagnose audio support using the exact interpreter running this API."""
    import importlib.util
    import sys
    from importlib import metadata

    installed = importlib.util.find_spec("faster_whisper") is not None
    configured_model = os.getenv("WHISPER_MODEL", "medium")
    try:
        from app.audio_setup import whisper_model_is_cached
        model_cached = whisper_model_is_cached(configured_model)
    except Exception:
        model_cached = False
    result: dict[str, Any] = {
        "installed": installed,
        "import_ready": False,
        "automatic_setup": True,
        "model_cached": model_cached,
        "model_download_policy": "first_audio_use",
        "python_executable": sys.executable,
        "model": configured_model,
        "device": os.getenv("WHISPER_DEVICE", "cpu"),
        "compute_type": os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
        "package_version": None,
        "ctranslate2_version": None,
        "decoder": {"installed": False, "ready": False, "version": None, "libraries": {}, "error": None},
        "import_error": None,
    }
    if not installed:
        result["import_error"] = "faster-whisper não está instalado neste ambiente Python."
    else:
        try:
            import faster_whisper  # noqa: F401
            import ctranslate2
            result["import_ready"] = True
            try:
                result["package_version"] = metadata.version("faster-whisper")
            except metadata.PackageNotFoundError:
                result["package_version"] = getattr(faster_whisper, "__version__", "desconhecida")
            result["ctranslate2_version"] = getattr(ctranslate2, "__version__", "desconhecida")
        except Exception as exc:
            result["import_error"] = f"{type(exc).__name__}: {str(exc)[:500]}"

    try:
        import av
        av_version = str(getattr(av, "__version__", "desconhecida"))
        try:
            av_major = int(av_version.split(".", 1)[0])
            whisper_compatible = av_major < 19
        except (TypeError, ValueError):
            whisper_compatible = None
        result["decoder"] = {
            "installed": True,
            "ready": True,
            "version": av_version,
            "libraries": {name: ".".join(map(str, version)) for name, version in getattr(av, "library_versions", {}).items()},
            "faster_whisper_compatible": whisper_compatible,
            "compatibility_warning": (
                "PyAV 19+ não é compatível com faster-whisper 1.2.1: execute instalar_audio.bat "
                "para instalar PyAV <19."
                if whisper_compatible is False else None
            ),
            "error": None,
        }
    except Exception as exc:
        result["decoder"] = {
            "installed": False,
            "ready": False,
            "version": None,
            "libraries": {},
            "faster_whisper_compatible": False,
            "compatibility_warning": "PyAV não pôde ser importado neste ambiente.",
            "error": f"{type(exc).__name__}: {str(exc)[:500]}",
        }
    return result


def _transaction_filters(conn: sqlite3.Connection, *, account_id=None, kind=None, category=None, payment_method_id=None,
                         year=None, month=None, start_date=None, end_date=None, search=None) -> tuple[str, list[Any]]:
    """WHERE clause shared by the export, mirroring the filters of the Lançamentos screen."""
    conditions: list[str] = []
    params: list[Any] = []
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="A data inicial precisa ser anterior à data final.")
    if account_id:
        conditions.append("t.account_id=?"); params.append(account_id)
    if kind:
        conditions.append("t.kind=?"); params.append(kind)
    if category:
        conditions.append("(t.category=? COLLATE NOCASE OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND s.category=? COLLATE NOCASE))")
        params.extend([category, category])
    if year:
        conditions.append("substr(t.occurred_at,1,4)=?"); params.append(f"{year:04d}")
    if month:
        conditions.append("substr(t.occurred_at,6,2)=?"); params.append(f"{month:02d}")
    if start_date:
        conditions.append("date(t.occurred_at)>=?"); params.append(start_date.isoformat())
    if end_date:
        conditions.append("date(t.occurred_at)<=?"); params.append(end_date.isoformat())
    if search:
        conditions.append("(t.description LIKE ? OR t.category LIKE ? OR a.name LIKE ? OR EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id AND (s.description LIKE ? OR s.category LIKE ?)))")
        term = f"%{search}%"; params.extend([term] * 5)
    if payment_method_id:
        method = conn.execute("SELECT id,code FROM payment_methods WHERE id=?", (payment_method_id,)).fetchone()
        if not method:
            raise HTTPException(status_code=422, detail="Forma de pagamento não encontrada.")
        if method["code"] in {"debit", "credit", "pix"}:
            conditions.append("(t.payment_method_id=? OR (t.payment_method_id IS NULL AND t.payment_method=?))")
            params.extend([payment_method_id, method["code"]])
        else:
            conditions.append("t.payment_method_id=?"); params.append(payment_method_id)
    return ("WHERE " + " AND ".join(conditions)) if conditions else "", params


@app.get("/export/transactions.csv", tags=["Importação e exportação"])
def export_transactions_csv(
    account_id: int | None = None,
    kind: Literal["income", "expense"] | None = None,
    category: str | None = None,
    payment_method_id: int | None = Query(default=None, ge=1),
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    start_date: date | None = None,
    end_date: date | None = None,
    search: str | None = None,
):
    """Export all lançamentos, or only those matching the same filters used on screen."""
    with get_connection() as conn:
        where, params = _transaction_filters(
            conn, account_id=account_id, kind=kind, category=category, payment_method_id=payment_method_id,
            year=year, month=month, start_date=start_date, end_date=end_date, search=search)
        rows = conn.execute(f"""SELECT t.occurred_at,t.kind,t.description,t.category,t.amount_cents amount,
          t.payment_method,a.name account,t.installment_number,t.installments_total,t.notes
          FROM transactions t JOIN accounts a ON a.id=t.account_id {where} ORDER BY t.occurred_at,t.id""", params).fetchall()
        account_name = None
        if account_id:
            found = conn.execute("SELECT name FROM accounts WHERE id=?", (account_id,)).fetchone()
            account_name = found["name"] if found else None
        output = io.StringIO(); writer = csv.writer(output,delimiter=";")
        writer.writerow(["data","tipo","descricao","categoria","valor","forma_pagamento","conta","parcela","total_parcelas","observacoes"])
        for row in rows:
            values = list(row)
            values[4] = money(values[4])
            writer.writerow(values)
        content = "\ufeff" + output.getvalue()
    suffix = ""
    if account_name:
        suffix = "-" + (re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", account_name).encode("ascii", "ignore").decode().lower()).strip("-") or "conta")
    return Response(content,media_type="text/csv; charset=utf-8",headers={"Content-Disposition":f"attachment; filename=luca-lancamentos{suffix}.csv"})


@app.get("/backup", tags=["Importação e exportação"])
def backup_database():
    source_path = get_db_path()
    if not source_path.exists(): raise HTTPException(status_code=404,detail="Banco de dados ainda não foi criado.")
    temp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    temp_path = temp.name; temp.close()
    try:
        with sqlite3.connect(source_path) as source, sqlite3.connect(temp_path) as target:
            source.backup(target)
        return FileResponse(temp_path,media_type="application/octet-stream",filename=f"luca-backup-{date.today().isoformat()}.db",background=BackgroundTask(os.unlink,temp_path))
    except Exception:
        if os.path.exists(temp_path): os.unlink(temp_path)
        raise


@app.post("/import/transactions-csv", tags=["Importação e exportação"])
async def import_transactions_csv(file: UploadFile = File(...), account_id: int = Query(gt=0)):
    raw = await file.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="O CSV ultrapassa o limite de 10 MB.")
    source_hash = hashlib.sha256(raw).hexdigest()
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="Não consegui ler o CSV. Salve o arquivo em UTF-8 e tente novamente.") from exc
    reader = csv.DictReader(io.StringIO(decoded), delimiter=";")
    required = {"data", "tipo", "descricao", "categoria", "valor", "forma_pagamento"}
    if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
        raise HTTPException(status_code=422, detail="CSV precisa ter as colunas: data;tipo;descricao;categoria;valor;forma_pagamento")
    inserted = 0
    with get_connection() as conn:
        account = get_account_or_404(conn, account_id)
        duplicate = conn.execute(
            "SELECT imported_count,created_at FROM csv_import_batches WHERE account_id=? AND source_hash=?",
            (account_id, source_hash),
        ).fetchone()
        if duplicate:
            return {"imported": 0, "account": account["name"], "already_imported": True,
                    "previous_imported": int(duplicate["imported_count"]),
                    "message": "Este mesmo arquivo já foi importado para esta conta. Nenhum lançamento foi duplicado."}
        kinds = {"income": "income", "receita": "income", "entrada": "income",
                 "expense": "expense", "despesa": "expense", "saida": "expense"}
        methods = {"debit": "debit", "debito": "debit", "credit": "credit", "credito": "credit",
                   "pix": "pix", "cash": "cash", "dinheiro": "cash", "boleto": "boleto",
                   "transfer": "transfer", "transferencia": "transfer", "other": "other", "outro": "other"}

        def plain(value: str | None) -> str:
            text = unicodedata.normalize("NFKD", (value or "").strip().lower())
            return "".join(char for char in text if not unicodedata.combining(char))

        # Validate the whole file first: either every valid line is imported or
        # nothing is, and the user learns exactly which lines need attention.
        payloads: list[dict[str, Any]] = []
        errors: list[str] = []
        skipped = 0
        for line_number, row in enumerate(reader, start=2):
            if not any((value or "").strip() for value in row.values() if isinstance(value, str)):
                continue
            kind = kinds.get(plain(row.get("tipo")))
            if not kind:
                skipped += 1
                continue
            amount_cents = _parse_nubank_csv_amount(row.get("valor") or "")
            if amount_cents is None or amount_cents <= 0:
                errors.append(f"linha {line_number}: valor inválido “{(row.get('valor') or '').strip()[:20]}”")
                continue
            raw_date = (row.get("data") or "").strip()
            occurred = _parse_nubank_csv_date(raw_date) if raw_date else date.today()
            if occurred is None:
                errors.append(f"linha {line_number}: data inválida “{raw_date[:20]}” (use aaaa-mm-dd ou dd/mm/aaaa)")
                continue
            description = (row.get("descricao") or "").strip()
            if len(description) < 2:
                errors.append(f"linha {line_number}: descrição vazia")
                continue
            payloads.append({"account_id": account_id, "kind": kind, "amount": Decimal(amount_cents) / 100,
                             "description": description[:160],
                             "category": ((row.get("categoria") or "").strip() or "Outros")[:60],
                             "payment_method": methods.get(plain(row.get("forma_pagamento")), "other"),
                             "occurred_at": occurred.isoformat() + "T12:00:00",
                             "notes": ((row.get("observacoes") or "").strip() or None),
                             "installments_total": 1})
        if errors:
            extra = f" (e mais {len(errors) - 5})" if len(errors) > 5 else ""
            raise HTTPException(status_code=422, detail="Nada foi importado. Corrija o CSV: " + "; ".join(errors[:5]) + extra + ".")
        for payload in payloads:
            if payload["notes"]:
                payload["notes"] = payload["notes"][:500]
            create_transaction_rows(conn, payload)
            inserted += 1
        conn.execute(
            "INSERT INTO csv_import_batches(account_id,source_hash,file_name,imported_count) VALUES(?,?,?,?)",
            (account_id, source_hash, (file.filename or "")[:255], inserted),
        )
    message = f"{plural(inserted, 'lançamento importado', 'lançamentos importados')}."
    if skipped:
        message += f" {plural(skipped, 'linha ignorada', 'linhas ignoradas')} por não ter tipo receita/despesa."
    return {"imported": inserted, "skipped": skipped, "account": account["name"], "already_imported": False,
            "message": message}
