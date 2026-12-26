from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.parse

import httpx
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .database import get_connection

LOGGER = logging.getLogger("luca.telegram")
# HTTPX INFO logs include Telegram's bot token in the request URL. Keep these
# request lines out of normal logs; application-level events remain available.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


def _positive_int(value: str | None) -> int | None:
    if not value:
        return None
    try:
        parsed = int(value.strip())
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)) or default)
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def telegram_settings() -> dict[str, Any]:
    return {
        "token": os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        # Telegram identities are authorized through one-time per-profile link codes.
        # The old TELEGRAM_ALLOWED_USER_ID setting is intentionally no longer used.
        "allowed_user_id": None,
        "poll_timeout": _env_int("TELEGRAM_POLL_TIMEOUT", 25, 5, 50),
        "reminder_check_seconds": _env_int("TELEGRAM_REMINDER_CHECK_SECONDS", 60, 30, 3600),
        "max_audio_mb": _env_int("TELEGRAM_MAX_AUDIO_MB", 20, 1, 20),
        "offline_threshold_seconds": _env_int("TELEGRAM_OFFLINE_THRESHOLD_SECONDS", 120, 30, 3600),
        "recovered_text_mode": (os.getenv("TELEGRAM_RECOVERED_TEXT_MODE", "mixed").strip().casefold()
                                if os.getenv("TELEGRAM_RECOVERED_TEXT_MODE", "mixed").strip().casefold() in {"mixed", "confirm"}
                                else "mixed"),
        "profile_photo_enabled": os.getenv("TELEGRAM_PROFILE_PHOTO_ENABLED", "1").strip().casefold() not in {"0", "false", "no", "off"},
        "profile_photo_path": os.getenv("TELEGRAM_PROFILE_PHOTO_PATH", "branding/luca-telegram-avatar.jpg").strip(),
    }


def _brl(value: Any) -> str:
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
        return f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (InvalidOperation, TypeError, ValueError):
        return str(value)


def _iso_date(value: str | None) -> str:
    if not value:
        return "não informada"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except ValueError:
        return value


class TelegramAPIError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = bool(retryable)


class RetryableInboxError(RuntimeError):
    """A transient operation failed; keep the durable inbox item for retry."""


class TelegramBot:
    """Long-polling Telegram adapter. No webhook, public URL or extra package required."""

    def __init__(self, token: str, allowed_user_id: int | None = None, poll_timeout: int = 25,
                 reminder_check_seconds: int = 60, max_audio_mb: int = 20,
                 offline_threshold_seconds: int = 120, recovered_text_mode: str = "mixed",
                 profile_photo_enabled: bool = True,
                 profile_photo_path: str | Path = "branding/luca-telegram-avatar.jpg") -> None:
        self.token = token.strip()
        self.allowed_user_id = allowed_user_id
        self.poll_timeout = max(5, min(50, poll_timeout))
        self.reminder_check_seconds = max(30, reminder_check_seconds)
        self.max_audio_bytes = max(1, min(20, max_audio_mb)) * 1024 * 1024
        self.offline_threshold_seconds = max(30, min(3600, int(offline_threshold_seconds)))
        self.recovered_text_mode = recovered_text_mode if recovered_text_mode in {"mixed", "confirm"} else "mixed"
        self.profile_photo_enabled = bool(profile_photo_enabled)
        configured_photo = Path(profile_photo_path).expanduser()
        self.profile_photo_path = configured_photo if configured_photo.is_absolute() else Path(__file__).resolve().parent.parent / configured_photo
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._audio_worker_thread: threading.Thread | None = None
        self._inbox_event = threading.Event()
        self._audio_inbox_event = threading.Event()
        self._bot_ready_event = threading.Event()
        self._bot_id: int | None = None
        self._running = False
        self._last_error: str | None = None
        self._last_update_at: str | None = None
        self._last_reminder_check = 0.0
        self._me: dict[str, Any] | None = None
        self._state_lock = threading.Lock()
        self._http_client_lock = threading.Lock()
        self._http_client: httpx.Client | None = None
        # Keep getFile and media downloads on an audio-only pool. Long polling
        # can hold an API connection open; audio must not compete with it.
        self._audio_http_client_lock = threading.Lock()
        self._audio_http_client: httpx.Client | None = None
        self._last_api_success: dict[str, Any] | None = None
        self._last_api_failure: dict[str, Any] | None = None
        self._last_audio_failure: dict[str, Any] | None = None

    @classmethod
    def from_environment(cls) -> "TelegramBot":
        cfg = telegram_settings()
        return cls(
            token=cfg["token"], allowed_user_id=cfg["allowed_user_id"],
            poll_timeout=cfg["poll_timeout"], reminder_check_seconds=cfg["reminder_check_seconds"],
            max_audio_mb=cfg["max_audio_mb"],
            offline_threshold_seconds=cfg["offline_threshold_seconds"],
            recovered_text_mode=cfg["recovered_text_mode"],
            profile_photo_enabled=cfg["profile_photo_enabled"],
            profile_photo_path=cfg["profile_photo_path"],
        )

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            result = {
                "enabled": self.enabled,
                "running": self._running,
                "bot_username": self._me.get("username") if self._me else None,
                "last_error": self._last_error,
                "last_update_at": self._last_update_at,
                "transport": "HTTPX com pools separados para polling/texto e áudio",
                "last_api_success": dict(self._last_api_success) if self._last_api_success else None,
                "last_api_failure": dict(self._last_api_failure) if self._last_api_failure else None,
                "last_audio_failure": dict(self._last_audio_failure) if self._last_audio_failure else None,
                "inbox_mode": "SQLite persistente com workers separados para texto e áudio",
                "workers": {"general": bool(self._worker_thread and self._worker_thread.is_alive()),
                            "audio": bool(self._audio_worker_thread and self._audio_worker_thread.is_alive())},
                "offline_threshold_seconds": self.offline_threshold_seconds,
                "recovered_text_mode": self.recovered_text_mode,
                "profile_photo_enabled": self.profile_photo_enabled,
                "profile_photo_path_exists": self.profile_photo_path.is_file() if self.profile_photo_enabled else None,
            }
        try:
            from .auth import telegram_inbox_summary
            result["inbox"] = telegram_inbox_summary(self._bot_id) if self._bot_id else {
                "queued": 0, "processing": 0, "processed": 0, "failed": 0, "ignored": 0,
                "oldest_pending_at": None,
            }
        except Exception:
            LOGGER.exception("Não foi possível consultar o status da caixa de entrada Telegram")
            result["inbox"] = {"status_error": "Não foi possível consultar a fila."}
        return result

    @staticmethod
    def _create_http_client(*, user_agent: str, max_connections: int, max_keepalive: int, keepalive_expiry: float) -> httpx.Client:
        transport = httpx.HTTPTransport(
            retries=0,
            trust_env=True,
            limits=httpx.Limits(
                max_connections=max_connections,
                max_keepalive_connections=max_keepalive,
                keepalive_expiry=keepalive_expiry,
            ),
        )
        return httpx.Client(
            transport=transport,
            trust_env=True,
            follow_redirects=False,
            headers={"User-Agent": user_agent},
        )

    def _get_http_client(self) -> httpx.Client:
        """Reusable pool for polling, commands and Telegram text messages."""
        if self._http_client is None or self._http_client.is_closed:
            with self._http_client_lock:
                if self._http_client is None or self._http_client.is_closed:
                    self._http_client = self._create_http_client(
                        user_agent="Luca-Finance-Assistant/1.9.0",
                        max_connections=16,
                        max_keepalive=8,
                        keepalive_expiry=30.0,
                    )
        return self._http_client

    def _get_audio_http_client(self) -> httpx.Client:
        """Dedicated pool for getFile and media downloads, isolated from long polling."""
        if self._audio_http_client is None or self._audio_http_client.is_closed:
            with self._audio_http_client_lock:
                if self._audio_http_client is None or self._audio_http_client.is_closed:
                    self._audio_http_client = self._create_http_client(
                        user_agent="Luca-Finance-Assistant/1.9.0-Audio",
                        max_connections=4,
                        max_keepalive=2,
                        keepalive_expiry=15.0,
                    )
        return self._audio_http_client

    @staticmethod
    def _http_timeout(seconds: int | float) -> httpx.Timeout:
        value = max(1.0, float(seconds))
        return httpx.Timeout(
            connect=min(15.0, value),
            read=value,
            write=min(30.0, value),
            pool=min(15.0, value),
        )

    def _safe_error_text(self, value: Any, limit: int = 240) -> str:
        text = str(value or "")
        if self.token:
            text = text.replace(self.token, "[token ocultado]")
        return text[:limit]

    def _record_api_success(self, method: str, elapsed_ms: int, attempts: int) -> None:
        event = {
            "method": method,
            "elapsed_ms": elapsed_ms,
            "attempts": attempts,
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        with self._state_lock:
            self._last_api_success = event

    def _record_api_failure(self, method: str, elapsed_ms: int, attempts: int, error: str) -> None:
        event = {
            "method": method,
            "elapsed_ms": elapsed_ms,
            "attempts": attempts,
            "error": self._safe_error_text(error),
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        with self._state_lock:
            self._last_api_failure = event

    def start(self) -> bool:
        if not self.enabled:
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._get_http_client()
        self._stop_event.clear()
        self._bot_ready_event.clear()
        self._me = None
        self._bot_id = None
        self._inbox_event.set()
        self._audio_inbox_event.set()
        self._worker_thread = threading.Thread(
            target=self._worker_loop, kwargs={"worker_kind": "general"},
            name="luca-telegram-inbox-text", daemon=True
        )
        self._audio_worker_thread = threading.Thread(
            target=self._worker_loop, kwargs={"worker_kind": "audio"},
            name="luca-telegram-inbox-audio", daemon=True
        )
        self._thread = threading.Thread(
            target=self._poll_loop, name="luca-telegram-polling", daemon=True
        )
        self._worker_thread.start()
        self._audio_worker_thread.start()
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()
        self._inbox_event.set()
        self._audio_inbox_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=self.poll_timeout + 8)
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=20)
        if self._audio_worker_thread and self._audio_worker_thread.is_alive():
            self._audio_worker_thread.join(timeout=130)
        with self._state_lock:
            self._running = False
        self._bot_ready_event.clear()
        self._me = None
        self._bot_id = None
        with self._http_client_lock:
            if self._http_client is not None:
                self._http_client.close()
                self._http_client = None
        with self._audio_http_client_lock:
            if self._audio_http_client is not None:
                self._audio_http_client.close()
                self._audio_http_client = None

    def api_call(self, method: str, params: dict[str, Any] | None = None, timeout: int = 20) -> Any:
        """Call Telegram through a pooled HTTP client, retrying only idempotent operations."""
        if not self.token:
            raise TelegramAPIError("Token do Telegram não configurado.")
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        safe_to_retry = method in {"getMe", "getFile", "getUpdates", "setMyCommands"}
        # getFile is idempotent and has its own connection pool and worker. Keep
        # the 30-second read window used before v1.6.3; short attempts caused
        # avoidable failures on slower Telegram/API routes. The durable inbox
        # schedules another pass with backoff if all three attempts fail.
        max_attempts = 3 if safe_to_retry else 1
        started = time.monotonic()
        last_error: str | None = None
        client = self._get_audio_http_client() if method == "getFile" else self._get_http_client()

        for attempt in range(1, max_attempts + 1):
            try:
                response = client.post(url, json=params or {}, timeout=self._http_timeout(timeout))
                try:
                    payload = response.json()
                except ValueError:
                    payload = {}

                if response.status_code == 429 or response.status_code >= 500:
                    description = str(payload.get("description") or f"HTTP {response.status_code}")
                    retry_after = (payload.get("parameters") or {}).get("retry_after")
                    last_error = description
                    if safe_to_retry and attempt < max_attempts:
                        delay = min(20.0, float(retry_after)) if isinstance(retry_after, (int, float)) else float(attempt)
                        LOGGER.warning("Telegram %s respondeu %s; nova tentativa %s/%s em %.1fs", method, response.status_code, attempt + 1, max_attempts, delay)
                        time.sleep(delay)
                        continue
                    elapsed = int((time.monotonic() - started) * 1000)
                    self._record_api_failure(method, elapsed, attempt, description)
                    raise TelegramAPIError(
                        f"Telegram {method}: {description} (HTTP {response.status_code}; {attempt} tentativa(s)).",
                        retryable=safe_to_retry,
                    )

                if response.is_error:
                    description = str(payload.get("description") or f"HTTP {response.status_code}")
                    elapsed = int((time.monotonic() - started) * 1000)
                    self._record_api_failure(method, elapsed, attempt, description)
                    raise TelegramAPIError(f"Telegram {method}: {description} (HTTP {response.status_code}).")

                if not payload.get("ok"):
                    description = str(payload.get("description", "resposta inválida da API"))
                    elapsed = int((time.monotonic() - started) * 1000)
                    self._record_api_failure(method, elapsed, attempt, description)
                    raise TelegramAPIError(description[:240])

                elapsed = int((time.monotonic() - started) * 1000)
                self._record_api_success(method, elapsed, attempt)
                return payload.get("result")

            except TelegramAPIError:
                raise
            except httpx.TimeoutException as exc:
                phase = type(exc).__name__
                last_error = self._safe_error_text(f"{phase}: {str(exc) or 'tempo de rede esgotado'}")
            except httpx.TransportError as exc:
                phase = type(exc).__name__
                last_error = self._safe_error_text(f"{phase}: {str(exc)[:140]}")
            except (ValueError, OSError) as exc:
                phase = type(exc).__name__
                last_error = self._safe_error_text(f"{phase}: {str(exc)[:140]}")

            if safe_to_retry and attempt < max_attempts:
                delay = float(attempt)
                LOGGER.warning("Falha transitória em Telegram %s (%s); nova tentativa %s/%s em %.1fs", method, phase, attempt + 1, max_attempts, delay)
                time.sleep(delay)
                continue

            elapsed = int((time.monotonic() - started) * 1000)
            self._record_api_failure(method, elapsed, attempt, last_error or "falha desconhecida")
            raise TelegramAPIError(
                f"Falha de rede ao chamar {method} no Telegram após {attempt} tentativa(s); "
                f"connect/read timeout configurado: {timeout}s. Detalhe: {last_error or 'falha desconhecida'}.",
                retryable=safe_to_retry,
            )

        elapsed = int((time.monotonic() - started) * 1000)
        self._record_api_failure(method, elapsed, max_attempts, last_error or "sem resposta")
        raise TelegramAPIError(f"Telegram {method} não respondeu após {max_attempts} tentativas: {last_error or 'sem resposta'}")

    def send_text(self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> Any:
        params: dict[str, Any] = {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True}
        if reply_markup:
            params["reply_markup"] = reply_markup
        return self.api_call("sendMessage", params, timeout=20)

    def _profile_photo_marker_path(self) -> Path:
        return Path(__file__).resolve().parent.parent / "data" / "telegram-profile-photo.sha256"

    def _sync_bot_profile_photo(self) -> bool:
        """Upload the branded avatar once, and again only when the image changes."""
        if not self.profile_photo_enabled:
            return False
        if not self._bot_id:
            raise TelegramAPIError("Não foi possível definir a foto: identificador do bot indisponível.")
        if not self.profile_photo_path.is_file():
            LOGGER.warning("Foto de perfil do bot não encontrada em %s", self.profile_photo_path)
            return False

        import hashlib

        photo_bytes = self.profile_photo_path.read_bytes()
        if not photo_bytes:
            LOGGER.warning("Arquivo da foto de perfil do bot está vazio: %s", self.profile_photo_path)
            return False
        digest = hashlib.sha256(photo_bytes).hexdigest()
        marker_path = self._profile_photo_marker_path()
        marker_value = f"{self._bot_id}:{digest}"
        try:
            if marker_path.read_text(encoding="utf-8").strip() == marker_value:
                return False
        except FileNotFoundError:
            pass
        except OSError as exc:
            LOGGER.warning("Não foi possível ler o marcador da foto do bot: %s", self._safe_error_text(exc))

        # Bot API expects InputProfilePhotoStatic and a new JPG upload via multipart.
        url = f"https://api.telegram.org/bot{self.token}/setMyProfilePhoto"
        profile_photo = json.dumps(
            {"type": "static", "photo": "attach://luca_profile_photo"},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        response = self._get_http_client().post(
            url,
            data={"photo": profile_photo},
            files={"luca_profile_photo": ("luca-telegram-avatar.jpg", photo_bytes, "image/jpeg")},
            timeout=self._http_timeout(30),
        )
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if response.is_error or not payload.get("ok"):
            description = self._safe_error_text(payload.get("description") or f"HTTP {response.status_code}")
            raise TelegramAPIError(f"Telegram setMyProfilePhoto: {description}")

        marker_path.parent.mkdir(parents=True, exist_ok=True)
        marker_path.write_text(marker_value, encoding="utf-8")
        LOGGER.info("Foto de perfil do bot @%s atualizada com a marca Luca.", (self._me or {}).get("username", "desconhecido"))
        return True

    def _poll_loop(self) -> None:
        from . import auth

        next_reminder_check = 0.0
        with self._state_lock:
            self._running = True
        try:
            while not self._stop_event.is_set():
                try:
                    if self._me is None:
                        self._me = self.api_call("getMe", timeout=15)
                        self._bot_id = int(self._me.get("id", 0)) or None
                        if not self._bot_id:
                            self._me = None
                            raise TelegramAPIError("O Telegram não retornou o identificador do bot.")
                        try:
                            self._sync_bot_profile_photo()
                        except Exception as exc:
                            # Branding must never prevent financial messages or polling from starting.
                            LOGGER.warning("Não foi possível sincronizar a foto de perfil do bot: %s", self._safe_error_text(exc))
                        # Recover rows leased by a process that was terminated
                        # (power loss, Windows restart, forced close) before
                        # enabling the worker. The Telegram payload remains in
                        # SQLite, so it is safe to put those rows back in queue.
                        recovered_count = auth.recover_processing_telegram_updates(self._bot_id)
                        if recovered_count:
                            LOGGER.warning("Telegram: %s mensagem(ns) voltaram para a fila após reinício", recovered_count)
                        auth.get_telegram_poll_state(self._bot_id)
                        self._bot_ready_event.set()
                        self._inbox_event.set()
                        self._audio_inbox_event.set()
                        with self._state_lock:
                            self._last_error = None
                        try:
                            commands = [
                                {"command": "start", "description": "Iniciar e ver status do Luca"},
                                {"command": "vincular", "description": "Vincular este Telegram ao seu perfil"},
                                {"command": "ajuda", "description": "Ver exemplos de mensagens"},
                                {"command": "saldo", "description": "Consultar saldo consolidado"},
                                {"command": "agenda", "description": "Próximos vencimentos, previsão e alertas"},
                                {"command": "contas", "description": "Consultar e cadastrar contas"},
                                {"command": "credito", "description": "Consultar compras no crédito pendentes"},
                                {"command": "lancamentos", "description": "Ver lançamentos recentes e seus IDs"},
                                {"command": "limites", "description": "Consultar limites mensais"},
                                {"command": "metas", "description": "Consultar metas de economia"},
                                {"command": "devendo", "description": "Consultar valores a pagar e receber"},
                                {"command": "novoacerto", "description": "Cadastrar valor a receber ou a pagar"},
                                {"command": "formas", "description": "Consultar formas de pagamento"},
                                {"command": "recorrencias", "description": "Consultar lançamentos recorrentes"},
                                {"command": "lembretes", "description": "Ver cobranças e acertos com lembrete"},
                                {"command": "fila", "description": "Consultar mensagens recuperadas e falhas"},
                                {"command": "reprocessar", "description": "Tentar novamente mensagens que falharam"},
                                {"command": "confirmar", "description": "Confirmar ação pendente"},
                                {"command": "cancelar", "description": "Cancelar ação pendente"},
                            ]
                            self.api_call("setMyCommands", {"commands": commands}, timeout=15)
                        except TelegramAPIError as exc:
                            # Command menu registration is cosmetic. A temporary
                            # failure must never leave the durable inbox worker
                            # permanently blocked after getMe succeeded.
                            LOGGER.warning("Não foi possível atualizar os comandos do bot: %s", exc)
                        LOGGER.info("Bot Telegram conectado como @%s (id=%s)", self._me.get("username", "desconhecido"), self._bot_id)

                    if not self._bot_id:
                        raise TelegramAPIError("O Telegram não retornou o identificador do bot.")

                    poll_started_at = datetime.now(timezone.utc)
                    state = auth.get_telegram_poll_state(self._bot_id)
                    updates = self.api_call("getUpdates", {
                        "offset": int(state.get("next_offset") or 0),
                        "limit": 100,
                        "timeout": self.poll_timeout,
                        "allowed_updates": ["message", "callback_query"],
                    }, timeout=self.poll_timeout + 10)

                    if updates:
                        result = auth.persist_telegram_updates(
                            self._bot_id,
                            list(updates),
                            poll_started_at=poll_started_at,
                            offline_threshold_seconds=self.offline_threshold_seconds,
                        )
                        LOGGER.info(
                            "Telegram: %s atualização(ões) persistida(s); próximo offset=%s; intervalo sem polling=%ss",
                            result["inserted"], result["next_offset"], result["offline_gap_seconds"],
                        )
                        self._inbox_event.set()
                        self._audio_inbox_event.set()
                    else:
                        auth.record_telegram_poll_success(self._bot_id)

                    now = time.monotonic()
                    if now >= next_reminder_check:
                        try:
                            self._send_due_reminders()
                        except Exception:
                            LOGGER.exception("Falha ao verificar lembretes Telegram")
                        next_reminder_check = now + self.reminder_check_seconds

                except TelegramAPIError as exc:
                    message = str(exc)
                    with self._state_lock:
                        self._last_error = message
                    LOGGER.warning("Telegram polling indisponível: %s", message)
                    if not self._bot_ready_event.is_set():
                        self._me = None
                        self._bot_id = None
                    self._stop_event.wait(10 if "Conflict" in message or "webhook" in message.casefold() else 5)
                except Exception as exc:
                    LOGGER.exception("Falha inesperada no polling Telegram (%s)", type(exc).__name__)
                    with self._state_lock:
                        self._last_error = f"Falha no polling: {type(exc).__name__}: {str(exc)[:180]}"
                    if not self._bot_ready_event.is_set():
                        self._me = None
                        self._bot_id = None
                    self._stop_event.wait(5)
        finally:
            self._bot_ready_event.clear()
            with self._state_lock:
                # The worker may still be draining an item; stop() joins it.
                self._running = False

    def _worker_loop(self, *, worker_kind: str = "general") -> None:
        """Process one durable inbox partition; slow audio never blocks text."""
        from . import auth

        kind = worker_kind if worker_kind in {"general", "audio"} else "general"
        wake_event = self._audio_inbox_event if kind == "audio" else self._inbox_event
        self._bot_ready_event.wait(timeout=60)
        while not self._stop_event.is_set():
            try:
                if not self._bot_ready_event.is_set() or not self._bot_id:
                    wake_event.wait(timeout=1)
                    wake_event.clear()
                    continue

                row = auth.claim_telegram_inbox_update(self._bot_id, worker_kind=kind)
                if row is None:
                    wait_seconds = auth.telegram_inbox_wait_seconds(self._bot_id, worker_kind=kind)
                    wake_event.wait(timeout=wait_seconds)
                    wake_event.clear()
                    continue

                update_id = int(row["update_id"])
                attempts = int(row.get("attempts", 1))
                try:
                    update = json.loads(row["payload_json"])
                    outcome = self.handle_update(
                        update,
                        from_inbox=True,
                        recovered=bool(row.get("recovered")),
                    )
                    if outcome is False:
                        detail = "A mensagem foi recebida, mas não pôde ser processada. Consulte o erro e use /reprocessar após corrigir a causa."
                        with self._state_lock:
                            if self._last_audio_failure:
                                detail = str(self._last_audio_failure.get("message") or detail)
                        result = auth.fail_telegram_inbox_update(
                            self._bot_id, update_id, detail, attempts=attempts, retryable=False
                        )
                        if result == "failed":
                            self._notify_terminal_inbox_failure(row, detail)
                    else:
                        auth.complete_telegram_inbox_update(self._bot_id, update_id)
                        with self._state_lock:
                            self._last_update_at = datetime.now().isoformat(timespec="seconds")
                            self._last_error = None
                except Exception as exc:
                    LOGGER.exception("Falha no worker %s ao processar update Telegram %s (%s)", kind, update_id, type(exc).__name__)
                    retryable = self._is_retryable_inbox_error(exc)
                    try:
                        result = auth.fail_telegram_inbox_update(
                            self._bot_id,
                            update_id,
                            f"{type(exc).__name__}: {str(exc)[:420]}",
                            attempts=attempts,
                            retryable=retryable,
                        )
                        if result == "failed":
                            self._notify_terminal_inbox_failure(row, exc)
                    except Exception:
                        # A secondary failure while marking the row must not kill
                        # the worker permanently. Its lease is recovered on restart.
                        LOGGER.exception("Falha ao atualizar o estado da fila Telegram %s", update_id)
                        self._stop_event.wait(1)
                    with self._state_lock:
                        self._last_error = f"Falha ao processar update {update_id}: {type(exc).__name__}"
            except Exception as exc:
                # Protect the long-lived worker from DB/queue bugs outside the
                # per-message handler. Polling and the other worker keep running.
                LOGGER.exception("Worker Telegram %s encontrou erro e continuará ativo (%s)", kind, type(exc).__name__)
                with self._state_lock:
                    self._last_error = f"Worker {kind}: {type(exc).__name__}: {str(exc)[:160]}"
                wake_event.wait(timeout=2)
                wake_event.clear()

    @staticmethod
    def _is_retryable_inbox_error(error: Exception) -> bool:
        if isinstance(error, RetryableInboxError):
            return True
        if isinstance(error, TelegramAPIError):
            return bool(error.retryable)
        if isinstance(error, (httpx.TimeoutException, httpx.TransportError, TimeoutError)):
            return True
        # SQLite may temporarily return SQLITE_BUSY/locked when Windows is
        # shutting down or antivirus/backup software holds the database file.
        if type(error).__name__ == "OperationalError" and any(
            token in str(error).casefold() for token in ("locked", "busy", "temporarily")
        ):
            return True
        return False

    def _notify_terminal_inbox_failure(self, row: dict[str, Any], error: Exception | str) -> None:
        try:
            update = json.loads(row.get("payload_json") or "{}")
            message = update.get("message") or update.get("edited_message") or {}
            callback = update.get("callback_query") or {}
            chat = (message.get("chat") or {}) if message else ((callback.get("message") or {}).get("chat") or {})
            chat_id = chat.get("id")
            if isinstance(chat_id, int):
                self.send_text(
                    chat_id,
                    "Não consegui processar uma mensagem recuperada depois de várias tentativas. "
                    "Ela ficou guardada na fila; corrija a causa e envie /reprocessar. "
                    f"Detalhe: {str(error)[:220]}.",
                )
        except Exception:
            LOGGER.exception("Não foi possível avisar sobre falha terminal na fila Telegram")

    @staticmethod
    def _command_of(text: str) -> str:
        parts = str(text or "").strip().split()
        return parts[0].split("@", 1)[0].casefold() if parts else ""

    def handle_update(
        self,
        update: dict[str, Any],
        *,
        from_inbox: bool = False,
        recovered: bool = False,
    ) -> bool:
        update_id = update.get("update_id")
        source_update_id = int(update_id) if from_inbox and update_id is not None else None
        if update_id is not None and not from_inbox:
            # Compatibility for callers/tests that dispatch updates directly.
            # The production poller uses telegram_inbox as the source of truth.
            from .auth import record_telegram_update
            if not record_telegram_update(int(update_id)):
                return True

        callback = update.get("callback_query")
        if callback:
            self._handle_callback(callback)
            return True

        message = update.get("message") or update.get("edited_message")
        if not message:
            return True
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        user_id = sender.get("id")
        chat_id = chat.get("id")
        if not isinstance(user_id, int) or not isinstance(chat_id, int):
            return True
        # A finance bot must never process messages in groups or supergroups.
        if chat.get("type") != "private" or chat.get("id") != user_id:
            return True

        text = str(message.get("text") or "").strip()
        command = self._command_of(text)
        if command in ("/vincular", "/link"):
            parts = text.split(maxsplit=1)
            if len(parts) != 2:
                self.send_text(chat_id, "Para vincular: entre no painel Luca → Configurações → Telegram → Gerar código. Depois envie /vincular CÓDIGO aqui. O código dura 10 minutos e só pode ser usado uma vez.")
                return True
            from .auth import link_telegram_user
            try:
                user = link_telegram_user(user_id, parts[1])
            except Exception:
                LOGGER.exception("Falha ao vincular Telegram")
                user = None
            if not user:
                self.send_text(chat_id, "Código inválido, expirado ou já utilizado. Gere outro código em Configurações → Telegram.")
            else:
                self.send_text(chat_id, f"""✅ Telegram vinculado ao perfil de {user['display_name']}!

Seus dados financeiros estão separados dos outros usuários. Envie /ajuda para conhecer as funções.""")
            return True

        from .auth import get_user_by_telegram, user_db_path
        from .database import database_path_context, get_connection, ensure_pending_actions_schema, ensure_telegram_wizard_schema
        user = get_user_by_telegram(user_id)
        if not user:
            if command in ("/start", "/id", "/ajuda", "/help"):
                self.send_text(chat_id, """Olá! Sou o Luca, seu assistente financeiro.

Para conectar esta conversa ao seu perfil:
1. Entre no painel Luca com seu usuário.
2. Abra Configurações → Luca no Telegram.
3. Gere um código de vínculo.
4. Envie /vincular CÓDIGO aqui.

Cada pessoa usa seu próprio perfil e banco de dados. Nenhuma informação financeira é acessada antes do vínculo.""")
            return True

        # Every Telegram identity runs against its own isolated SQLite database.
        with database_path_context(user_db_path(user)):
            # Self-heal the exact tenant DB used by this Telegram identity before
            # any source_update_id query. This covers restored/legacy profile DBs.
            with get_connection() as conn:
                ensure_pending_actions_schema(conn)
                ensure_telegram_wizard_schema(conn)
            return self._handle_authorized_message(
                user_id, chat_id, message,
                source_update_id=source_update_id,
                recovered=recovered,
            )

    def _handle_authorized_message(
        self,
        user_id: int,
        chat_id: int,
        message: dict[str, Any],
        *,
        source_update_id: int | None = None,
        recovered: bool = False,
    ) -> bool:
        text = str(message.get("text") or "").strip()
        if text:
            if self._consume_pending_edit_input(user_id, chat_id, text):
                return True
            command = text.split()[0].split("@", 1)[0].casefold()
            if command == "/start":
                self.send_text(chat_id, "Olá! Sou o Luca, seu assistente financeiro.\n\nEnvie uma mensagem ou áudio para registrar uma movimentação. Nas mensagens normais, mostro uma prévia para você confirmar. Se eu recuperar textos claros que chegaram enquanto estava offline, posso registrá-los automaticamente conforme a configuração do Luca. Áudios e mensagens ambíguas sempre pedem confirmação.\n\nPara acertos entre pessoas, você pode escrever ‘Cobrar R$ 80 do João’, ‘João me devendo R$ 80’ ou ‘Pagar R$ 50 para João’. Use /novoacerto para o cadastro guiado, /devendo para consultar pendências e /ajuda para ver todos os exemplos.")
                return True
            if command in ("/ajuda", "/help"):
                self.send_text(chat_id, self.help_text())
                return True
            if command == "/id":
                self.send_text(chat_id, f"Seu Telegram ID autorizado é {user_id}.")
                return True
            if command in ("/cancelar", "/cancel") or text.casefold() in ("cancelar", "cancela"):
                if not self._cancel_friend_wizard(user_id, chat_id):
                    self.cancel_pending(user_id, chat_id)
                return True
            if command in ("/novoacerto", "/acerto", "/novodevendo"):
                parts = text.split(maxsplit=1)
                from .assistant import normalize_text
                direction_arg = normalize_text(parts[1]) if len(parts) > 1 else ""
                direction = None
                if direction_arg in {"receber", "a receber", "me devem", "cobrar"}:
                    direction = "receivable"
                elif direction_arg in {"pagar", "a pagar", "eu devo", "devo"}:
                    direction = "payable"
                self._start_friend_wizard(user_id, chat_id, direction=direction)
                return True
            if command in ("/confirmar", "/confirm") or text.casefold() in ("confirmar", "confirmo"):
                self.confirm_pending(user_id, chat_id)
                return True
            if command == "/saldo":
                self._answer_question(chat_id, "Qual meu saldo total?")
                return True
            if command == "/contas":
                self._send_accounts(chat_id)
                return True
            if command == "/credito":
                self._send_credit_summary(chat_id)
                return True
            if command in ("/lancamentos", "/ultimos"):
                self._send_recent_transactions(chat_id)
                return True
            if command == "/limites":
                self._send_budgets(chat_id)
                return True
            if command == "/metas":
                self._send_goals(chat_id)
                return True
            if command in ("/devendo", "/receber", "/pagaramigos"):
                self._send_friends(chat_id)
                return True
            if command in ("/formas", "/pagamentos"):
                self._send_payment_methods(chat_id)
                return True
            if command in ("/recorrencias", "/recorrentes"):
                self._send_recurring(chat_id)
                return True
            if command in ("/agenda", "/previsao", "/atencao"):
                self._send_agenda(chat_id)
                return True
            if command == "/lembretes":
                self._send_due_reminders(force=True, chat_id=chat_id, user_id=user_id)
                return True
            if command == "/fila":
                self._send_inbox_status(user_id, chat_id)
                return True
            if command == "/reprocessar":
                self._reprocess_failed_updates(user_id, chat_id)
                return True
            if command.startswith("/"):
                self.send_text(chat_id, "Não reconheci esse comando. Use /ajuda para ver o que posso fazer.")
                return True
            if self._consume_friend_wizard_text(user_id, chat_id, text):
                return True
            if self._looks_like_question(text):
                self._answer_question(chat_id, text)
                return True
            self._process_financial_text(
                user_id, chat_id, text,
                source_update_id=source_update_id,
                recovered=recovered,
            )
            return True

        media = message.get("voice") or message.get("audio")
        if media:
            # Audio always remains confirmation-based, even when it was recovered.
            return self._process_voice(
                user_id, chat_id, media,
                source_update_id=source_update_id,
                recovered=recovered,
            )
        document = message.get("document") or {}
        if str(document.get("mime_type", "")).startswith("audio/"):
            return self._process_voice(
                user_id, chat_id, document,
                source_update_id=source_update_id,
                recovered=recovered,
            )
        if message.get("photo"):
            self.send_text(chat_id, "Recebi uma imagem, mas nesta versão ainda não extraio lançamentos de comprovantes. Envie o valor por texto ou áudio.")
        return True

    def _send_inbox_status(self, user_id: int, chat_id: int) -> None:
        from .auth import telegram_inbox_user_summary
        summary = telegram_inbox_user_summary(self._bot_id, user_id) if self._bot_id else {}
        self.send_text(
            chat_id,
            "📥 Fila do Luca\n\n"
            f"Aguardando: {summary.get('queued', 0)}\n"
            f"Em processamento: {summary.get('processing', 0)}\n"
            f"Com falha: {summary.get('failed', 0)}\n\n"
            "Mensagens com falha permanecem guardadas. Use /reprocessar depois de corrigir o problema.",
        )

    def _reprocess_failed_updates(self, user_id: int, chat_id: int) -> None:
        from .auth import requeue_failed_telegram_updates
        if not self._bot_id:
            self.send_text(chat_id, "O serviço Telegram ainda não está conectado.")
            return
        count = requeue_failed_telegram_updates(self._bot_id, user_id)
        if count:
            self._inbox_event.set()
            self._audio_inbox_event.set()
            self.send_text(chat_id, f"Coloquei {count} mensagem(ns) com falha novamente na fila. Vou tentar processá-las.")
        else:
            self.send_text(chat_id, "Não encontrei mensagens com falha para reprocessar.")

    @staticmethod
    def help_text() -> str:
        return """Sou o Luca, seu assistente financeiro. Posso registrar, consultar e organizar seus dados financeiros.

MOVIMENTAÇÕES
• Depositei R$ 2.400 na conta da mãe
• Gastei R$ 45,90 no almoço no débito pela Nubank
• Paguei R$ 120 de internet via Pix pela Caixa
• Transferi R$ 500 da Nubank para a Caixa
• Comprei um monitor de R$ 1.500 em 5x no crédito pela Nubank
• Paguei R$ 350 da fatura do crédito da Nubank pela Caixa

CADASTROS
• Cadastrar conta Nubank corrente com saldo inicial de R$ 500
• Cadastrar forma de pagamento Vale-refeição
• Criar limite mensal de R$ 600 para Alimentação
• Criar meta de R$ 5.000 para viagem
• Guardei R$ 150 na meta viagem
• Retirei R$ 50 da meta viagem
• Definir Nubank como conta padrão
• Rafael me deve R$ 80 do jantar
• Rafael me devendo R$ 80 do jantar
• Cobrar R$ 80 João (ou: Cobrar R$ 80 do João pelo jantar)
• João me devendo R$ 80 (ou: João me deve R$ 80 do jantar)
• Devo R$ 50 para Rafael pela pizza
• Pagar R$ 50 para João (ou: Pagar R$ 50 para João pela pizza)
• Rafael me pagou R$ 40
• Paguei R$ 50 para Rafael
• /novoacerto para cadastrar passo a passo um valor a receber ou a pagar
• Criar despesa recorrente de R$ 120 de internet na Caixa todo mês via Pix

MANUTENÇÃO COM CONFIRMAÇÃO
• Arquivar conta Nubank (só se o saldo estiver zerado)
• Desativar forma de pagamento Vale-refeição
• Remover limite mensal de Alimentação
• Arquivar meta viagem
• Desativar recorrência internet
• Excluir lançamento ID 123 ou compromisso ID 123
• Corrigir lançamento 123 descrição para Almoço

CONSULTAS
• /lancamentos para ver os IDs recentes
• /credito para ver o saldo de compras no crédito ainda não quitado
• Quanto tenho somando minhas contas?
• Quanto gastei com alimentação este mês?
• Quanto tenho a receber e quanto preciso pagar?
• /agenda para ver vencimentos dos próximos 30 dias, saldo previsto e alertas

COMANDOS: /saldo, /agenda, /contas, /credito, /lancamentos, /limites, /metas, /devendo, /novoacerto, /formas, /recorrencias, /lembretes, /fila, /reprocessar, /confirmar e /cancelar. Para vincular: /vincular CÓDIGO.
Antes de confirmar uma prévia, toque em ✏️ Editar para corrigir valor, descrição, categoria, conta, pagamento, data, parcelas ou observações.
Mensagens claras recebidas enquanto o Luca estava offline podem ser registradas automaticamente; áudios e mensagens ambíguas pedem confirmação."""

    @staticmethod
    def _looks_like_question(text: str) -> bool:
        normalized = text.casefold()
        return (
            normalized.endswith("?")
            or normalized.startswith(("quanto", "qual", "quais", "como", "onde", "me mostra", "mostre", "resumo", "relatório", "relatorio"))
            or any(term in normalized for term in (
                "saldo", "meus gastos", "minhas despesas", "quanto devo", "quanto tenho a receber",
                "maiores gastos", "como estou financeiramente", "patrimônio", "patrimonio", "crédito pendente", "credito pendente",
                "orçamento", "orcamento", "fatura", "categorias", "contas a pagar",
            ))
        )

    def _answer_question(self, chat_id: int, question: str) -> None:
        from . import main
        try:
            result = main.assistant_chat({"message": question})
            self.send_text(chat_id, str(result.get("reply", "Não consegui consultar isso agora.")))
        except Exception as exc:
            LOGGER.exception("Falha em consulta financeira Telegram (%s)", type(exc).__name__)
            self.send_text(chat_id, "Não consegui consultar os dados agora. Tente novamente em instantes.")

    def _send_accounts(self, chat_id: int) -> None:
        from .finance import account_to_dict
        with get_connection() as conn:
            rows = conn.execute("SELECT * FROM accounts WHERE active=1 ORDER BY name").fetchall()
            accounts = [account_to_dict(conn, row) for row in rows]
        if not accounts:
            self.send_text(chat_id, "Você ainda não cadastrou contas. Abra o painel do Luca e adicione suas contas primeiro.")
            return
        lines = ["💼 Saldos registrados por conta:"]
        for account in accounts:
            label = "Dívida do cartão" if account["account_type"] == "credit_card" else "Saldo disponível"
            lines.append(f"• {account['name']}: R$ {_brl(account['balance'])} ({label})")
        self.send_text(chat_id, "\n".join(lines))

    def _send_agenda(self, chat_id: int) -> None:
        """Next 30 days, end-of-month estimate and attention points (same data as the panel)."""
        from .main import insights_overview
        data = insights_overview(30)
        projection = data["projection"]
        lines = ["📅 Próximos 30 dias"]
        if data["upcoming"]:
            for item in data["upcoming"][:15]:
                sign = "+" if item["direction"] == "in" else "−"
                lines.append(f"• {_iso_date(item['date'])} · {item['label']}: {item['description']} {sign}R$ {_brl(item['amount'])}")
            if len(data["upcoming"]) > 15:
                lines.append(f"… e mais {len(data['upcoming']) - 15} item(ns) no painel.")
        else:
            lines.append("Nada agendado. Recorrências, faturas e acertos com vencimento aparecem aqui.")
        lines.append("")
        lines.append(f"🔮 Saldo previsto em {_iso_date(projection['month_end'])}: R$ {_brl(projection['projected_balance'])}")
        lines.append(f"Hoje R$ {_brl(projection['current_balance'])} + entradas R$ {_brl(projection['expected_in'])} − saídas R$ {_brl(projection['expected_out'])} (estimativa).")
        if data["alerts"]:
            lines.append("")
            lines.append("⚠️ Atenção")
            lines.extend(f"• {alert['title']} — {alert['detail']}" for alert in data["alerts"][:8])
        self.send_text(chat_id, "\n".join(lines))

    def _send_credit_summary(self, chat_id: int) -> None:
        """Show credit purchases that have not yet been settled from an account."""
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT a.id,a.name,
                    COALESCE(SUM(CASE WHEN t.kind='expense' THEN t.amount_cents ELSE -t.amount_cents END),0) AS spent,
                    COALESCE((SELECT SUM(cp.amount_cents) FROM credit_payments cp WHERE cp.credit_account_id=a.id),0) AS paid
                FROM accounts a JOIN transactions t ON t.account_id=a.id
                WHERE a.active=1 AND a.account_type!='credit_card' AND t.payment_method='credit'
                GROUP BY a.id,a.name ORDER BY a.name COLLATE NOCASE"""
            ).fetchall()
        items = []
        total = 0
        for row in rows:
            balance = max(0, int(row["spent"] or 0) - int(row["paid"] or 0))
            if balance:
                items.append((row["name"], balance))
                total += balance
        if not items:
            self.send_text(chat_id, "💳 Não há compras no crédito pendentes registradas em suas contas.")
            return
        lines = ["💳 Compras no crédito ainda não quitadas:"]
        lines.extend(f"• {name}: R$ {_brl(Decimal(cents) / 100)}" for name, cents in items)
        lines.append(f"\nTotal pendente: R$ {_brl(Decimal(total) / 100)}")
        from .finance import credit_statement_overview
        with get_connection() as conn:
            statement = credit_statement_overview(conn)
        if statement.get("current_closing_date"):
            due = _iso_date(statement["current_due_date"]) if statement.get("current_due_date") else "sem vencimento"
            if statement.get("current_status") == "closed":
                lines.append(f"Fatura fechada: R$ {_brl(statement['current_total'])} · vence em {due}")
            else:
                lines.append(f"Fatura aberta: R$ {_brl(statement['current_total'])} · fecha em {_iso_date(statement['current_closing_date'])} · vence em {due}")
        lines.append("Para registrar a quitação: ‘Paguei R$ 350 da fatura do crédito da Nubank pela Caixa’.")
        self.send_text(chat_id, "\n".join(lines))

    def _send_recent_transactions(self, chat_id: int) -> None:
        from .main import list_transactions
        rows = list_transactions(limit=15)
        if not rows:
            self.send_text(chat_id, "Você ainda não tem lançamentos registrados.")
            return
        lines = ["🧾 Lançamentos recentes (use o ID para corrigir ou excluir):"]
        for item in rows:
            sign = "+" if item.get("kind") == "income" else "−"
            lines.append(f"#{item['id']} · {sign} R$ {_brl(item['amount'])} · {item['description']} · {item.get('account_name', 'Conta')} · {_iso_date(item.get('occurred_at'))}")
        lines.append("Para excluir: ‘excluir lançamento ID 123’. A remoção sempre pede confirmação.")
        self.send_text(chat_id, "\n".join(lines))

    def _send_budgets(self, chat_id: int) -> None:
        from datetime import date
        from .main import list_budgets
        today = date.today()
        rows = list_budgets(year=today.year, month=today.month)
        if not rows:
            self.send_text(chat_id, "Você ainda não cadastrou limites mensais para este mês. Exemplo: ‘Criar limite mensal de R$ 600 para Alimentação’.")
            return
        lines = [f"📊 Limites mensais · {today.strftime('%m/%Y')}"]
        for item in rows[:30]:
            lines.append(f"• {item['category']}: gasto R$ {_brl(item['spent'])} / limite R$ {_brl(item['amount'])} · {item['percent']}%")
        self.send_text(chat_id, "\n".join(lines))

    def _send_goals(self, chat_id: int) -> None:
        from .main import list_goals
        rows = list_goals()
        if not rows:
            self.send_text(chat_id, "Você ainda não tem metas. Exemplo: ‘Criar meta de R$ 5.000 para viagem’.")
            return
        lines = ["🎯 Suas metas de economia:"]
        for item in rows[:30]:
            lines.append(f"• {item['name']}: R$ {_brl(item['current_amount'])} de R$ {_brl(item['target_amount'])} ({item['percent']}%)")
        self.send_text(chat_id, "\n".join(lines))

    def _send_friends(self, chat_id: int) -> None:
        from .main import friends_overview, list_friend_entries
        result = friends_overview(include_settled=False)
        lines = ["🤝 Devendo / A receber", f"A receber: R$ {_brl(result['receivable_total'])}", f"A pagar: R$ {_brl(result['payable_total'])}", f"Saldo líquido: R$ {_brl(result['net_total'])}"]
        with get_connection() as conn:
            entries = list_friend_entries(conn, include_settled=False)
        if entries:
            lines.append("\nCompromissos em aberto:")
            for item in entries[:20]:
                direction = "A receber de" if item["direction"] == "receivable" else "A pagar a"
                due = f" · vence {_iso_date(item['due_date'])}" if item.get("due_date") else ""
                lines.append(f"• {direction} {item['person_name']} — {item['description']}: R$ {_brl(item['remaining_amount'])}{due}")
            if len(entries) > 20:
                lines.append(f"… e mais {len(entries) - 20} " + ("compromisso" if len(entries) - 20 == 1 else "compromissos") + ". Consulte o painel para ver todos.")
        else:
            lines.append("\nNenhum compromisso em aberto.")
        lines.append("\nPara cadastrar um novo valor, toque em uma das opções abaixo ou use /novoacerto.")
        keyboard = {"inline_keyboard": [
            [
                {"text": "💰 Novo valor a receber", "callback_data": "friendwizard:receivable"},
                {"text": "💸 Novo valor a pagar", "callback_data": "friendwizard:payable"},
            ]
        ]}
        self.send_text(chat_id, "\n".join(lines), keyboard)

    @staticmethod
    def _friend_wizard_key(user_id: int) -> str:
        return f"telegram:{user_id}"

    def _save_friend_wizard(self, user_id: int, step: str, payload: dict[str, Any] | None = None) -> None:
        key = self._friend_wizard_key(user_id)
        expires_at = (datetime.now() + timedelta(minutes=20)).isoformat()
        with get_connection() as conn:
            conn.execute(
                """INSERT INTO telegram_wizard_states(channel_user_id,wizard_type,step,payload_json,expires_at,updated_at)
                   VALUES(?,'friend_entry',?,?,?,CURRENT_TIMESTAMP)
                   ON CONFLICT(channel_user_id) DO UPDATE SET wizard_type='friend_entry',step=excluded.step,
                       payload_json=excluded.payload_json,expires_at=excluded.expires_at,updated_at=CURRENT_TIMESTAMP""",
                (key, step, json.dumps(payload or {}, ensure_ascii=False), expires_at),
            )

    def _get_friend_wizard(self, user_id: int) -> dict[str, Any] | None:
        key = self._friend_wizard_key(user_id)
        with get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM telegram_wizard_states WHERE channel_user_id=? AND wizard_type='friend_entry'",
                (key,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] <= datetime.now().isoformat():
                conn.execute("DELETE FROM telegram_wizard_states WHERE channel_user_id=?", (key,))
                return {"expired": True}
            return {**dict(row), "payload": json.loads(row["payload_json"] or "{}")}

    def _cancel_friend_wizard(self, user_id: int, chat_id: int, *, notify: bool = True) -> bool:
        key = self._friend_wizard_key(user_id)
        with get_connection() as conn:
            cursor = conn.execute("DELETE FROM telegram_wizard_states WHERE channel_user_id=?", (key,))
        if cursor.rowcount and notify:
            self.send_text(chat_id, "Cadastro de acerto cancelado. Nenhum valor foi registrado.")
        return bool(cursor.rowcount)

    def _start_friend_wizard(self, user_id: int, chat_id: int, *, direction: str | None = None) -> None:
        if direction in {"receivable", "payable"}:
            self._save_friend_wizard(user_id, "person", {"direction": direction})
            label = "a receber" if direction == "receivable" else "a pagar"
            self.send_text(chat_id, f"🤝 Novo acerto {label}.\n\nQual é o nome da pessoa?\nExemplo: Rafael")
            return
        self._save_friend_wizard(user_id, "direction", {})
        keyboard = {"inline_keyboard": [
            [
                {"text": "💰 Alguém me deve", "callback_data": "friendwizard:receivable"},
                {"text": "💸 Eu estou devendo", "callback_data": "friendwizard:payable"},
            ],
            [{"text": "✖ Cancelar", "callback_data": "friendwizard:cancel"}],
        ]}
        self.send_text(chat_id, "🤝 Vamos cadastrar um acerto.\n\nQual situação você quer registrar?", keyboard)

    def _consume_friend_wizard_text(self, user_id: int, chat_id: int, text: str) -> bool:
        state = self._get_friend_wizard(user_id)
        if not state:
            return False
        if state.get("expired"):
            if not text.strip().startswith("/"):
                self.send_text(chat_id, "O cadastro de acerto expirou e nada foi salvo. Comece novamente com /novoacerto.")
                return True
            return False
        # Keep normal slash commands available while a wizard is open.
        if text.strip().startswith("/"):
            return False
        payload = state["payload"]
        step = state["step"]
        value = text.strip()
        if step == "direction":
            self.send_text(chat_id, "Escolha uma das opções acima: alguém te deve ou você está devendo. Se preferir, use /cancelar.")
            return True
        if step == "person":
            person = re.sub(r"\s+", " ", value).strip(" .,:;-'\"“”")
            if len(person) < 2 or len(person) > 80 or re.search(r"\d", person):
                self.send_text(chat_id, "Me envie somente o nome da pessoa (de 2 a 80 caracteres). Exemplo: Rafael Lima.")
                return True
            payload["person_name"] = person
            self._save_friend_wizard(user_id, "details", payload)
            self.send_text(
                chat_id,
                f"Certo, {person}. Qual é o valor e o motivo do acerto?\n\n"
                "Exemplo: R$ 80,00 do jantar\n"
                "Opcional: inclua ‘vence em 20/11/2026’ e ‘me lembre em 19/11/2026’.\n\n"
                "Você poderá revisar tudo antes de salvar.",
            )
            return True
        if step == "details":
            from .assistant import _extract_amount
            amount, amount_raw = _extract_amount(value)
            if amount is None:
                self.send_text(chat_id, "Não consegui identificar o valor. Envie, por exemplo: ‘R$ 80,00 do jantar’. O cadastro continua aberto.")
                return True
            date_pattern = r"(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})"
            due_match = re.search(rf"(?i)\b(?:vence|vencimento|prazo|até|ate)\s+(?:em\s+)?{date_pattern}", value)
            remind_match = re.search(rf"(?i)\b(?:me\s+lembre|lembrete|lembrar|me\s+avise)\s+(?:em|no\s+dia|para|dia)?\s*{date_pattern}", value)

            def parse_wizard_date(match):
                if not match:
                    return None
                raw = match.group(1)
                try:
                    parsed = datetime.strptime(raw, "%d/%m/%Y").date() if "/" in raw else datetime.strptime(raw, "%Y-%m-%d").date()
                    return parsed.isoformat()
                except ValueError:
                    return "invalid"

            due_date = parse_wizard_date(due_match)
            remind_on = parse_wizard_date(remind_match) if remind_match else due_date
            if due_date == "invalid" or remind_on == "invalid":
                self.send_text(chat_id, "A data parece inválida. Use DD/MM/AAAA, por exemplo 20/11/2026. O cadastro continua aberto.")
                return True

            description = value
            if amount_raw:
                description = re.sub(re.escape(amount_raw), " ", description, count=1, flags=re.I)
            for match in (due_match, remind_match):
                if match:
                    description = description.replace(match.group(0), " ")
            description = re.sub(r"(?i)\b(?:vence|vencimento|prazo|até|ate|me lembre|lembrete|lembrar|me avise)\b", " ", description)
            description = re.sub(r"\s+", " ", description).strip(" .,:;-–")
            description = re.sub(r"(?i)^(?:do|da|de|por|pelo|pela|referente a)\s+", "", description).strip()
            description = description or "Acerto entre amigos"
            direction = payload.get("direction")
            if direction not in {"receivable", "payable"}:
                self._cancel_friend_wizard(user_id, chat_id, notify=False)
                self.send_text(chat_id, "O tipo do acerto não ficou definido. Comece novamente com /novoacerto.")
                return True
            data = {
                "person_name": payload["person_name"],
                "direction": direction,
                "description": description[:160],
                "amount": str(amount),
                "due_date": due_date,
                "remind_on": remind_on,
                "reminder_enabled": bool(remind_on),
            }
            direction_label = "A receber" if direction == "receivable" else "A pagar"
            preview = (
                f"🤝 Novo compromisso · {direction_label}\n\n"
                f"Pessoa: {data['person_name']}\nDescrição: {data['description']}\nValor: R$ {_brl(amount)}"
            )
            if due_date:
                preview += f"\nVencimento: {_iso_date(due_date)}"
            if remind_on:
                preview += f"\nLembrete: {_iso_date(remind_on)}"
            preview += "\n\nEste acerto fica separado das receitas e despesas da sua conta."
            self._queue_management_action(user_id, chat_id, "friend_entry_create", data, preview)
            self._cancel_friend_wizard(user_id, chat_id, notify=False)
            return True
        self._cancel_friend_wizard(user_id, chat_id, notify=False)
        return False

    def _send_payment_methods(self, chat_id: int) -> None:
        with get_connection() as conn:
            rows = conn.execute("SELECT name FROM payment_methods WHERE active=1 ORDER BY is_system DESC,name COLLATE NOCASE").fetchall()
        self.send_text(chat_id, "💳 Formas de pagamento cadastradas:\n" + ("\n".join(f"• {row['name']}" for row in rows) if rows else "Nenhuma forma cadastrada."))

    def _send_recurring(self, chat_id: int) -> None:
        from .main import list_recurring
        rows = list_recurring()
        if not rows:
            self.send_text(chat_id, "Você ainda não tem recorrências cadastradas.")
            return
        lines = ["⟳ Lançamentos recorrentes:"]
        for item in rows[:30]:
            lines.append(f"• {item['description']}: R$ {_brl(item['amount'])} · {item['frequency']} · próxima data {_iso_date(item['next_due_date'])}")
        self.send_text(chat_id, "\n".join(lines))

    @staticmethod
    def _management_text(value: str) -> str:
        from .assistant import normalize_text
        return normalize_text(value)

    @staticmethod
    def _extract_short_name(value: str) -> str:
        value = re.sub(r"(?i)^\s*(?:chamada|chamado|com nome|nome|de nome)\s+", "", value).strip()
        value = re.split(r"(?i)\b(?:com saldo|saldo inicial|do tipo|tipo|corrente|poupan[cç]a|poupanca|carteira|investimento|como padr[aã]o|padr[aã]o|principal)\b", value, maxsplit=1)[0]
        return re.sub(r"\s+", " ", value).strip(" .,:;-'\"“”")[:80]

    def _queue_management_action(
        self,
        user_id: int,
        chat_id: int,
        action_type: str,
        data: dict[str, Any],
        preview: str,
        *,
        source_update_id: int | None = None,
        recovered: bool = False,
    ) -> None:
        channel_key = f"telegram:{user_id}"
        payload = {"action_type": action_type, "data": data, "channel": "telegram"}
        expires_at = datetime.now() + (timedelta(days=7) if recovered else timedelta(minutes=15))
        expiry_label = "7 dias" if recovered else "15 minutos"
        with get_connection() as conn:
            existing = None
            if source_update_id is not None:
                existing = conn.execute(
                    "SELECT id FROM pending_actions WHERE channel_user_id=? AND source_update_id=?",
                    (channel_key, int(source_update_id)),
                ).fetchone()
            if existing:
                pending_id = int(existing["id"])
            else:
                cursor = conn.execute(
                    """INSERT INTO pending_actions
                       (channel_user_id,payload_json,expires_at,source_update_id)
                       VALUES(?,?,?,?)""",
                    (channel_key, json.dumps(payload, ensure_ascii=False),
                     expires_at.isoformat(), source_update_id),
                )
                pending_id = int(cursor.lastrowid)
        keyboard = {"inline_keyboard": [[
            {"text": "✅ Confirmar", "callback_data": f"confirm:{pending_id}"},
            {"text": "✖ Cancelar", "callback_data": f"cancel:{pending_id}"},
        ]]}
        try:
            self.send_text(chat_id, preview + f"\n\nConfirme para salvar. Este resumo expira em {expiry_label}.", keyboard)
        except Exception:
            # Keep the same pending action for durable-inbox retries. A second
            # attempt must reuse its ID rather than create a duplicate action.
            if source_update_id is None:
                with get_connection() as conn:
                    conn.execute("DELETE FROM pending_actions WHERE id=? AND channel_user_id=?", (pending_id, channel_key))
            raise

    def _parse_management_action(self, chat_id: int, text: str, accounts: list[dict[str, Any]], default_id: int | None) -> tuple[str, dict[str, Any], str] | None:
        """Recognize explicit CRUD intents for the most-used Luca modules.

        It intentionally requires clear verbs and confirmation. Unclear phrases fall
        through to the regular transaction parser or a clarifying question.
        """
        from .assistant import (
            CATEGORY_KEYWORDS, _account_matches, _detect_category, _detect_date,
            _detect_payment, _extract_amount, _clean_description, normalize_text,
        )
        from .main import get_default_account_id
        normalized = normalize_text(text)
        today = datetime.now().date()

        # Register a payment of credit purchases. This is not a new expense: it
        # reduces the pending credit balance and the cash account used to pay.
        credit_bill = re.search(
            r"(?i)\b(?:fatura\s+(?:do\s+)?(?:cart[aã]o\s+)?(?:de\s+)?cr[eé]dito|compras\s+no\s+cr[eé]dito|saldo\s+do\s+cr[eé]dito)\b",
            text,
        )
        credit_pay_verb = re.search(r"(?i)\b(?:paguei|pagar|pague|quitei|quitar|quite|liquidei|liquidar)\b", text)
        if credit_bill and credit_pay_verb:
            amount, _ = _extract_amount(text)
            matched_accounts = _account_matches(text, accounts)
            usable_matches = [item[2] for item in matched_accounts if item[2].get("account_type") != "credit_card"]
            if amount is None:
                self.send_text(chat_id, "Qual foi o valor pago da fatura? Exemplo: ‘Paguei R$ 350 da fatura do crédito da Nubank pela Caixa’.")
                return ("handled", {}, "")
            if len(usable_matches) != 2:
                self.send_text(chat_id, "Para registrar a quitação, preciso identificar duas contas: a conta onde as compras no crédito foram registradas e a conta de onde saiu o dinheiro. Exemplo: ‘Paguei R$ 350 da fatura do crédito da Nubank pela Caixa’.")
                return ("handled", {}, "")
            credit_account, from_account = usable_matches
            if int(credit_account["id"]) == int(from_account["id"]):
                self.send_text(chat_id, "A conta das compras e a conta usada para pagar precisam ser diferentes. Informe as duas contas.")
                return ("handled", {}, "")
            data = {
                "credit_account_id": int(credit_account["id"]),
                "from_account_id": int(from_account["id"]),
                "amount": str(amount),
                "occurred_at": today.isoformat(),
                "description": "Pagamento de compras no crédito",
            }
            preview = (
                f"💳 Pagamento de compras no crédito\n\nValor: R$ {_brl(amount)}"
                f"\nCompras registradas em: {credit_account['name']}"
                f"\nDinheiro retirado de: {from_account['name']}"
                f"\nData: {today.strftime('%d/%m/%Y')}"
                "\n\nO pagamento reduz o saldo de crédito pendente e o saldo da conta de origem. Não cria uma segunda despesa."
            )
            return ("credit_payment", data, preview)

        # Record a contribution or withdrawal from an existing savings goal.
        goal_move = re.match(r"(?is)^\s*(guardei|adicionei|coloquei|contribui|contribuí|retirei|saquei|resgatei)\s+(.+?)\s+(?:na|para a|para minha|da)\s+meta\s+(.+?)\s*[.!]?\s*$", text)
        if goal_move:
            amount, _ = _extract_amount(goal_move.group(2))
            goal_name = self._extract_short_name(goal_move.group(3))
            if amount is None:
                self.send_text(chat_id, "Qual valor devo lançar na meta? Exemplo: ‘Guardei R$ 150 na meta viagem’. ")
                return ("handled", {}, "")
            with get_connection() as conn:
                goal_rows = conn.execute("SELECT id,name FROM goals WHERE active=1 ORDER BY name").fetchall()
            matches = [dict(row) for row in goal_rows if normalize_text(row["name"]) == normalize_text(goal_name)]
            if not matches:
                matches = [dict(row) for row in goal_rows if normalize_text(goal_name) in normalize_text(row["name"]) or normalize_text(row["name"]) in normalize_text(goal_name)]
            if len(matches) != 1:
                self.send_text(chat_id, "Não consegui identificar uma única meta com esse nome. Use /metas para conferir os nomes e tente novamente.")
                return ("handled", {}, "")
            goal = matches[0]
            verb = normalize_text(goal_move.group(1))
            kind = "withdrawal" if verb in {"retirei", "saquei", "resgatei"} else "contribution"
            data = {"goal_id": int(goal["id"]), "goal_name": goal["name"], "kind": kind, "amount": str(amount),
                    "description": "Movimentação registrada pelo Telegram", "occurred_at": today.isoformat()}
            label = "Retirada" if kind == "withdrawal" else "Contribuição"
            return ("goal_movement", data, f"🎯 {label} na meta\n\nMeta: {goal['name']}\nValor: R$ {_brl(amount)}\nData: {today.strftime('%d/%m/%Y')}")

        # Explicit destructive and maintenance actions; all require a confirmation button.
        account_admin = re.match(r"(?is)^\s*(arquive|arquivar|desative|desativar)\s+conta\s+(.+?)\s*[.!]?\s*$", text)
        if account_admin:
            target = normalize_text(account_admin.group(2))
            candidates = [a for a in accounts if normalize_text(a["name"]) == target or target in normalize_text(a["name"])]
            if len(candidates) != 1:
                self.send_text(chat_id, "Não identifiquei uma única conta. Use /contas para conferir os nomes cadastrados.")
                return ("handled", {}, "")
            account = candidates[0]
            return ("account_archive", {"account_id": int(account["id"])}, f"🗄️ Arquivar conta\n\nConta: {account['name']}\nO histórico será preservado. A conta precisa estar com saldo zerado.")

        default_match = re.match(r"(?is)^\s*(?:defina|definir|coloque|colocar|torne|tornar)\s+(.+?)\s+como\s+(?:minha\s+)?conta\s+padr[aã]o\s*[.!]?\s*$", text)
        if default_match:
            target = normalize_text(default_match.group(1))
            candidates = [a for a in accounts if normalize_text(a["name"]) == target or target in normalize_text(a["name"])]
            if len(candidates) != 1:
                self.send_text(chat_id, "Não identifiquei uma única conta. Use /contas para conferir os nomes cadastrados.")
                return ("handled", {}, "")
            account = candidates[0]
            return ("account_default", {"account_id": int(account["id"])}, f"⭐ Definir conta padrão\n\nConta: {account['name']}")

        method_admin = re.match(r"(?is)^\s*(?:arquive|arquivar|desative|desativar|remova|remover)\s+forma\s+de\s+pagamento\s+(.+?)\s*[.!]?\s*$", text)
        if method_admin:
            name = self._extract_short_name(method_admin.group(1))
            with get_connection() as conn:
                rows = conn.execute("SELECT id,name,is_system FROM payment_methods WHERE active=1").fetchall()
            matches = [dict(r) for r in rows if normalize_text(r["name"]) == normalize_text(name)]
            if len(matches) != 1:
                self.send_text(chat_id, "Não encontrei uma única forma de pagamento com esse nome. Use /formas para conferir a lista.")
                return ("handled", {}, "")
            method = matches[0]
            if method["is_system"]:
                self.send_text(chat_id, "Débito, Crédito e Pix são formas padrão e não podem ser desativadas.")
                return ("handled", {}, "")
            return ("payment_method_archive", {"method_id": int(method["id"])}, f"💳 Desativar forma de pagamento\n\nForma: {method['name']}\nOs lançamentos antigos continuarão preservados.")

        budget_admin = re.match(r"(?is)^\s*(?:remova|remover|exclua|excluir|apague|apagar)\s+limite(?:\s+mensal)?\s+(?:de|para)\s+(.+?)\s*[.!]?\s*$", text)
        if budget_admin:
            category_name = self._extract_short_name(budget_admin.group(1))
            category = next((item for item in CATEGORY_KEYWORDS if normalize_text(item) == normalize_text(category_name)), None)
            if not category:
                self.send_text(chat_id, "Informe o nome exato da categoria do limite. Exemplo: ‘Remover limite de Alimentação’. ")
                return ("handled", {}, "")
            with get_connection() as conn:
                row = conn.execute("SELECT id FROM budgets WHERE category=? COLLATE NOCASE AND year=? AND month=?", (category,today.year,today.month)).fetchone()
            if not row:
                self.send_text(chat_id, f"Não encontrei limite ativo para {category} em {today.strftime('%m/%Y')}.")
                return ("handled", {}, "")
            return ("budget_delete", {"budget_id": int(row["id"])}, f"📊 Remover limite mensal\n\nCategoria: {category}\nPeríodo: {today.strftime('%m/%Y')}")

        goal_admin = re.match(r"(?is)^\s*(?:arquive|arquivar|exclua|excluir)\s+meta\s+(.+?)\s*[.!]?\s*$", text)
        if goal_admin:
            name = self._extract_short_name(goal_admin.group(1))
            with get_connection() as conn:
                rows = conn.execute("SELECT id,name FROM goals WHERE active=1").fetchall()
            matches = [dict(r) for r in rows if normalize_text(r["name"]) == normalize_text(name)]
            if len(matches) != 1:
                self.send_text(chat_id, "Não identifiquei uma única meta. Use /metas para conferir os nomes.")
                return ("handled", {}, "")
            goal = matches[0]
            return ("goal_archive", {"goal_id": int(goal["id"])}, f"🎯 Arquivar meta\n\nMeta: {goal['name']}\nO histórico de contribuições será preservado.")

        recurring_admin = re.match(r"(?is)^\s*(?:desative|desativar|pause|pausar|arquive|arquivar)\s+recorr[eê]ncia\s+(.+?)\s*[.!]?\s*$", text)
        if recurring_admin:
            name = self._extract_short_name(recurring_admin.group(1))
            with get_connection() as conn:
                rows = conn.execute("SELECT id,description FROM recurring_rules WHERE active=1").fetchall()
            matches = [dict(r) for r in rows if normalize_text(r["description"]) == normalize_text(name) or normalize_text(name) in normalize_text(r["description"])]
            if len(matches) != 1:
                self.send_text(chat_id, "Não identifiquei uma única recorrência. Use /recorrencias para conferir as descrições.")
                return ("handled", {}, "")
            rule = matches[0]
            return ("recurring_archive", {"rule_id": int(rule["id"])}, f"⟳ Desativar recorrência\n\nDescrição: {rule['description']}\nOs lançamentos já gerados serão mantidos.")

        tx_delete = re.match(r"(?is)^\s*(?:exclua|excluir|apague|apagar|delete|deletar)\s+(?:o\s+)?lan[cç]amento\s+(?:id\s*)?#?(\d+)\s*[.!]?\s*$", text)
        if tx_delete:
            transaction_id = int(tx_delete.group(1))
            with get_connection() as conn:
                row = conn.execute("SELECT t.id,t.description,t.amount_cents,t.kind,a.name account_name FROM transactions t JOIN accounts a ON a.id=t.account_id WHERE t.id=?", (transaction_id,)).fetchone()
            if not row:
                self.send_text(chat_id, "Não encontrei esse lançamento. Use /lancamentos para consultar os IDs recentes.")
                return ("handled", {}, "")
            item = dict(row)
            return ("transaction_delete", {"transaction_id": transaction_id, "delete_installment_group": False}, f"🗑️ Excluir lançamento #{transaction_id}\n\n{item['description']}\nConta: {item['account_name']}\nValor: R$ {_brl(Decimal(item['amount_cents'])/100)}\n\nEsta ação não pode ser desfeita pelo bot.")

        # Add or withdraw money from an existing goal.
        goal_move = re.match(r"(?is)^\s*(guardei|adicionei|coloquei|contribui|contribuí|retirei|saquei|resgatei)\s+(.+?)\s+(?:na|para a|para minha|da)\s+meta\s+(.+?)\s*[.!]?\s*$", text)
        if goal_move:
            amount, _ = _extract_amount(goal_move.group(2))
            goal_name = self._extract_short_name(goal_move.group(3))
            if amount is None:
                self.send_text(chat_id, "Qual valor devo lançar na meta? Exemplo: ‘Guardei R$ 150 na meta viagem’.")
                return ("handled", {}, "")
            with get_connection() as conn:
                goal_rows = conn.execute("SELECT id,name FROM goals WHERE active=1 ORDER BY name").fetchall()
            matches = [dict(row) for row in goal_rows if normalize_text(row["name"]) == normalize_text(goal_name)]
            if not matches:
                matches = [dict(row) for row in goal_rows if normalize_text(goal_name) in normalize_text(row["name"]) or normalize_text(row["name"]) in normalize_text(goal_name)]
            if len(matches) != 1:
                self.send_text(chat_id, "Não identifiquei uma única meta com esse nome. Use /metas para conferir os nomes e tente novamente.")
                return ("handled", {}, "")
            goal = matches[0]
            verb = normalize_text(goal_move.group(1))
            kind = "withdrawal" if verb in {"retirei", "saquei", "resgatei"} else "contribution"
            data = {"goal_id": int(goal["id"]), "goal_name": goal["name"], "kind": kind, "amount": str(amount),
                    "description": "Movimentação registrada pelo Telegram", "occurred_at": today.isoformat()}
            label = "Retirada" if kind == "withdrawal" else "Contribuição"
            return ("goal_movement", data, f"🎯 {label} na meta\n\nMeta: {goal['name']}\nValor: R$ {_brl(amount)}\nData: {today.strftime('%d/%m/%Y')}")

        # Explicit maintenance operations. Every change is confirmed before it is applied.
        account_admin = re.match(r"(?is)^\s*(arquive|arquivar|desative|desativar)\s+conta\s+(.+?)\s*[.!]?\s*$", text)
        if account_admin:
            target = normalize_text(account_admin.group(2))
            candidates = [a for a in accounts if normalize_text(a["name"]) == target or target in normalize_text(a["name"])]
            if len(candidates) != 1:
                self.send_text(chat_id, "Não identifiquei uma única conta. Use /contas para conferir os nomes.")
                return ("handled", {}, "")
            account = candidates[0]
            return ("account_archive", {"account_id": int(account["id"])}, f"🗄️ Arquivar conta\n\nConta: {account['name']}\nO histórico será preservado. A conta precisa estar com saldo zerado.")

        default_match = re.match(r"(?is)^\s*(?:defina|definir|coloque|colocar|torne|tornar)\s+(.+?)\s+como\s+(?:minha\s+)?conta\s+padr[aã]o\s*[.!]?\s*$", text)
        if default_match:
            target = normalize_text(default_match.group(1))
            candidates = [a for a in accounts if normalize_text(a["name"]) == target or target in normalize_text(a["name"])]
            if len(candidates) != 1:
                self.send_text(chat_id, "Não identifiquei uma única conta. Use /contas para conferir os nomes.")
                return ("handled", {}, "")
            account = candidates[0]
            return ("account_default", {"account_id": int(account["id"])}, f"⭐ Definir conta padrão\n\nConta: {account['name']}")

        method_admin = re.match(r"(?is)^\s*(?:arquive|arquivar|desative|desativar|remova|remover)\s+forma\s+de\s+pagamento\s+(.+?)\s*[.!]?\s*$", text)
        if method_admin:
            name = self._extract_short_name(method_admin.group(1))
            with get_connection() as conn:
                method_rows = conn.execute("SELECT id,name,is_system FROM payment_methods WHERE active=1").fetchall()
            matches = [dict(row) for row in method_rows if normalize_text(row["name"]) == normalize_text(name)]
            if len(matches) != 1:
                self.send_text(chat_id, "Não encontrei uma única forma de pagamento. Use /formas para conferir a lista.")
                return ("handled", {}, "")
            method = matches[0]
            if method["is_system"]:
                self.send_text(chat_id, "Débito, Crédito e Pix são formas padrão e não podem ser desativadas.")
                return ("handled", {}, "")
            return ("payment_method_archive", {"method_id": int(method["id"])}, f"💳 Desativar forma de pagamento\n\nForma: {method['name']}\nO histórico antigo será preservado.")

        budget_admin = re.match(r"(?is)^\s*(?:remova|remover|exclua|excluir|apague|apagar)\s+limite(?:\s+mensal)?\s+(?:de|para)\s+(.+?)\s*[.!]?\s*$", text)
        if budget_admin:
            category_name = self._extract_short_name(budget_admin.group(1))
            category = next((item for item in CATEGORY_KEYWORDS if normalize_text(item) == normalize_text(category_name)), None)
            if not category:
                self.send_text(chat_id, "Informe o nome exato da categoria. Exemplo: ‘Remover limite de Alimentação’.")
                return ("handled", {}, "")
            with get_connection() as conn:
                budget_row = conn.execute("SELECT id FROM budgets WHERE category=? COLLATE NOCASE AND year=? AND month=?", (category,today.year,today.month)).fetchone()
            if not budget_row:
                self.send_text(chat_id, f"Não encontrei limite para {category} em {today.strftime('%m/%Y')}.")
                return ("handled", {}, "")
            return ("budget_delete", {"budget_id": int(budget_row['id'])}, f"📊 Remover limite mensal\n\nCategoria: {category}\nPeríodo: {today.strftime('%m/%Y')}")

        goal_admin = re.match(r"(?is)^\s*(?:arquive|arquivar|exclua|excluir)\s+meta\s+(.+?)\s*[.!]?\s*$", text)
        if goal_admin:
            name = self._extract_short_name(goal_admin.group(1))
            with get_connection() as conn:
                goal_rows = conn.execute("SELECT id,name FROM goals WHERE active=1").fetchall()
            matches = [dict(row) for row in goal_rows if normalize_text(row["name"]) == normalize_text(name)]
            if len(matches) != 1:
                self.send_text(chat_id, "Não identifiquei uma única meta. Use /metas para conferir os nomes.")
                return ("handled", {}, "")
            goal = matches[0]
            return ("goal_archive", {"goal_id": int(goal['id'])}, f"🎯 Arquivar meta\n\nMeta: {goal['name']}\nO histórico de contribuições será preservado.")

        recurring_admin = re.match(r"(?is)^\s*(?:desative|desativar|pause|pausar|arquive|arquivar)\s+recorr[eê]ncia\s+(.+?)\s*[.!]?\s*$", text)
        if recurring_admin:
            name = self._extract_short_name(recurring_admin.group(1))
            with get_connection() as conn:
                rule_rows = conn.execute("SELECT id,description FROM recurring_rules WHERE active=1").fetchall()
            matches = [dict(row) for row in rule_rows if normalize_text(row['description']) == normalize_text(name) or normalize_text(name) in normalize_text(row['description'])]
            if len(matches) != 1:
                self.send_text(chat_id, "Não identifiquei uma única recorrência. Use /recorrencias para conferir as descrições.")
                return ("handled", {}, "")
            rule = matches[0]
            return ("recurring_archive", {"rule_id": int(rule['id'])}, f"⟳ Desativar recorrência\n\nDescrição: {rule['description']}\nLançamentos já gerados serão mantidos.")

        tx_delete = re.match(r"(?is)^\s*(?:exclua|excluir|apague|apagar|delete|deletar)\s+(?:o\s+)?lan[cç]amento\s+(?:id\s*)?#?(\d+)\s*[.!]?\s*$", text)
        if tx_delete:
            transaction_id = int(tx_delete.group(1))
            with get_connection() as conn:
                tx_row = conn.execute("SELECT t.id,t.description,t.amount_cents,t.kind,a.name account_name FROM transactions t JOIN accounts a ON a.id=t.account_id WHERE t.id=?", (transaction_id,)).fetchone()
            if not tx_row:
                self.send_text(chat_id, "Não encontrei esse lançamento. Use /lancamentos para consultar os IDs.")
                return ("handled", {}, "")
            item = dict(tx_row)
            return ("transaction_delete", {"transaction_id": transaction_id, "delete_installment_group": False}, f"🗑️ Excluir lançamento #{transaction_id}\n\n{item['description']}\nConta: {item['account_name']}\nValor: R$ {_brl(Decimal(item['amount_cents']) / 100)}\nEsta ação não pode ser desfeita pelo bot.")

        friend_delete = re.match(r"(?is)^\s*(?:exclua|excluir|apague|apagar)\s+(?:o\s+)?compromisso\s+(?:id\s*)?#?(\d+)\s*[.!]?\s*$", text)
        if friend_delete:
            entry_id = int(friend_delete.group(1))
            with get_connection() as conn:
                row = conn.execute("SELECT e.id,e.description,e.amount_cents,e.direction,f.name person_name FROM friend_entries e JOIN friends f ON f.id=e.friend_id WHERE e.id=?", (entry_id,)).fetchone()
            if not row:
                self.send_text(chat_id, "Não encontrei esse compromisso. Use /devendo e confira os registros no painel.")
                return ("handled", {}, "")
            item = dict(row)
            return ("friend_entry_delete", {"entry_id": entry_id}, f"🗑️ Excluir compromisso #{entry_id}\n\n{item['person_name']} · {item['description']} · R$ {_brl(Decimal(item['amount_cents']) / 100)}\nSó é possível remover registros sem pagamentos parciais.")

        tx_update = re.match(r"(?is)^\s*(?:corrija|corrigir|edite|editar|altere|alterar)\s+(?:o\s+)?lan[cç]amento\s+(?:id\s*)?#?(\d+)\s+(descri[cç][aã]o|categoria|valor)\s+(?:para|como)\s+(.+?)\s*[.!]?\s*$", text)
        if tx_update:
            transaction_id, field, value = int(tx_update.group(1)), normalize_text(tx_update.group(2)), tx_update.group(3).strip()
            key = {"descricao": "description", "categoria": "category", "valor": "amount"}[field]
            if key == "amount":
                amount, _ = _extract_amount(value)
                if amount is None:
                    self.send_text(chat_id, "Informe o novo valor, por exemplo: ‘Corrigir lançamento 123 valor para R$ 75’.")
                    return ("handled", {}, "")
                value = str(amount)
            with get_connection() as conn:
                row = conn.execute("SELECT t.id,t.description,t.amount_cents,t.category FROM transactions t WHERE t.id=?", (transaction_id,)).fetchone()
            if not row:
                self.send_text(chat_id, "Não encontrei esse lançamento. Use /lancamentos para consultar os IDs.")
                return ("handled", {}, "")
            data = {"transaction_id": transaction_id, "changes": {key: value}}
            return ("transaction_update", data, f"✏️ Corrigir lançamento #{transaction_id}\n\nCampo: {field}\nNovo valor: {value}")

        # Create or register a bank/wallet account.
        account_match = re.match(
            r"(?is)^\s*(?:(?:por favor)\s+)?(?:cadastre|cadastrar|crie|criar|adicione|adicionar|nova|novo)\s+(?:uma\s+)?conta\b\s*(.*?)\s*$", text
        )
        if account_match:
            remainder = account_match.group(1).strip()
            name = self._extract_short_name(remainder)
            if normalize_text(name).startswith("da ") or normalize_text(name).startswith("do "):
                name = "Conta " + name
            elif normalize_text(name) in {"mae", "mãe"}:
                name = "Conta da mãe"
            if len(name) < 2:
                self.send_text(chat_id, "Qual nome devo usar para a conta? Exemplo: ‘Cadastrar conta Nubank corrente com saldo inicial de R$ 500’.")
                return ("handled", {}, "")
            name_norm = normalize_text(remainder)
            account_type = "checking"
            if re.search(r"\b(?:poupanca|poupanca)\b", name_norm): account_type = "savings"
            elif re.search(r"\b(?:carteira|dinheiro em especie)\b", name_norm): account_type = "wallet"
            elif re.search(r"\b(?:investimento|corretora)\b", name_norm): account_type = "investment"
            elif re.search(r"\b(?:outro|outra)\b", name_norm): account_type = "other"
            amount = None
            if re.search(r"\bsaldo inicial\b", name_norm): amount, _ = _extract_amount(text)
            initial_balance = str(amount or Decimal("0.00"))
            data = {"name": name, "account_type": account_type, "initial_balance": initial_balance,
                    "credit_limit": "0", "is_default": bool(re.search(r"\b(?:padrao|principal)\b", name_norm))}
            preview = f"🏦 Nova conta\n\nNome: {name}\nTipo: {account_type}\nSaldo inicial: R$ {_brl(initial_balance)}\nConta padrão: {'Sim' if data['is_default'] else 'Não'}"
            return ("account_create", data, preview)

        # Register a custom payment method.
        method_match = re.match(
            r"(?is)^\s*(?:cadastre|cadastrar|crie|criar|adicione|adicionar|nova)\s+(?:uma\s+)?forma\s+de\s+pagamento\b\s*(.*?)\s*$", text
        )
        if method_match:
            name = self._extract_short_name(method_match.group(1))
            if len(name) < 2:
                self.send_text(chat_id, "Qual nome devo dar à forma de pagamento? Exemplo: ‘Cadastrar forma de pagamento Vale-refeição’.")
                return ("handled", {}, "")
            return ("payment_method_create", {"name": name}, f"💳 Nova forma de pagamento\n\nNome: {name}")

        # Create/update a monthly spending limit.
        budget_match = re.match(r"(?is)^\s*(?:crie|criar|defina|definir|cadastre|cadastrar)\s+(?:um\s+)?limite(?:\s+mensal)?\b", text)
        if budget_match:
            amount, _ = _extract_amount(text)
            category = _detect_category(text, text)
            if category == "Outros":
                tail = re.search(r"(?i)\bpara\s+(.+?)(?:\s+(?:de|no valor de)\s+r?\$?\s*[\d.,]+|\s+r?\$\s*[\d.,]+|\s+\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?)?$", text)
                if tail:
                    requested = normalize_text(tail.group(1)).strip()
                    category = next((k for k in CATEGORY_KEYWORDS if normalize_text(k) == requested), "Outros")
            if amount is None or category == "Outros":
                missing = "valor" if amount is None else "categoria reconhecida"
                self.send_text(chat_id, f"Para criar o limite, preciso da {missing}. Exemplo: ‘Criar limite mensal de R$ 600 para Alimentação’.")
                return ("handled", {}, "")
            data = {"category": category, "year": today.year, "month": today.month, "amount": str(amount)}
            return ("budget_create", data, f"📊 Novo limite mensal\n\nCategoria: {category}\nLimite: R$ {_brl(amount)}\nPeríodo: {today.strftime('%m/%Y')}")

        # Create a savings goal.
        goal_match = re.match(r"(?is)^\s*(?:crie|criar|cadastre|cadastrar|defina|definir)\s+(?:uma\s+)?meta\b(.*)$", text)
        if goal_match:
            amount, _ = _extract_amount(text)
            name_match = re.search(r"(?i)\b(?:para|chamada|com nome|de nome)\s+(.+)$", goal_match.group(1))
            name = self._extract_short_name(name_match.group(1)) if name_match else ""
            if amount is None or len(name) < 2:
                self.send_text(chat_id, "Para criar a meta, informe o valor e o objetivo. Exemplo: ‘Criar meta de R$ 5.000 para viagem’.")
                return ("handled", {}, "")
            data = {"name": name, "target_amount": str(amount), "current_amount": "0"}
            return ("goal_create", data, f"🎯 Nova meta de economia\n\nObjetivo: {name}\nValor desejado: R$ {_brl(amount)}")

        # Create a receivable/payable between friends. Accept both conversational
        # phrases and the short commands shown in /ajuda:
        #   "João me deve / me devendo R$ 80"
        #   "Cobrar R$ 80 do João" or "Cobrar 80 João"
        #   "Pagar R$ 50 para João" / "Devo R$ 50 para João"
        person_pattern = (
            r"[\wÀ-ÿ]+(?:\s+(?!me\b|do\b|da\b|de\b|por\b|pelo\b|pela\b|"
            r"referente\b|vence\b|vencimento\b|prazo\b|até\b|ate\b|lembrete\b)[\wÀ-ÿ]+)?"
        )
        friend_match = None
        direction = "receivable"
        person = ""
        amount, amount_raw = _extract_amount(text)
        intent_remainder = ""

        # Person-first: "João me deve R$ 80" / "João me devendo R$ 80".
        friend_match = re.search(rf"(?i)\b({person_pattern})\s+me\s+dev(?:e|endo)\b", text)
        if friend_match:
            person = friend_match.group(1).strip()
        else:
            # Verb-first receivable: "Cobrar R$ 80 do João" or "Cobrar 80 João".
            cobrar_match = re.match(r"(?is)^\s*cobrar\b", text)
            if cobrar_match:
                direction = "receivable"
                intent_remainder = text[cobrar_match.end():]
                friend_match = cobrar_match
            else:
                # Verb-first payable: "Pagar R$ 50 para João".
                pagar_match = re.match(r"(?is)^\s*pagar\b", text)
                if pagar_match:
                    direction = "payable"
                    intent_remainder = text[pagar_match.end():]
                    friend_match = pagar_match
                else:
                    # Existing phrase: "Devo R$ 50 para João".
                    friend_match = re.search(
                        rf"(?i)\b(?:eu\s+)?devo\s+(?:r\$\s*)?[\d.,]+\s+"
                        rf"(?:para|pra|pro|ao|à)\s+({person_pattern})",
                        text,
                    )
                    if friend_match:
                        direction = "payable"
                        person = friend_match.group(1).strip()

        if friend_match:
            if intent_remainder:
                # Remove the amount, then strip a linking preposition and read the
                # person's name from the remaining text. Stop before description/date.
                candidate = intent_remainder
                if amount_raw:
                    candidate = re.sub(re.escape(amount_raw), " ", candidate, count=1, flags=re.I)
                candidate = re.sub(r"(?i)^\s*(?:do|da|de|para|pra|pro|ao|à)\s+", "", candidate)
                candidate = candidate.strip(" .,:;-–")
                name_match = re.match(rf"(?i)({person_pattern})", candidate)
                if name_match:
                    person = name_match.group(1).strip(" .,:;-–")
                else:
                    person = ""

            if amount is None:
                if person:
                    self.send_text(chat_id, f"Entendi que o acerto é com {person}, mas não encontrei o valor. Exemplo: ‘Cobrar R$ 80 do {person}’.")
                else:
                    self.send_text(chat_id, "Qual valor e qual pessoa devo registrar? Exemplo: ‘Cobrar R$ 80 do João’ ou ‘Pagar R$ 50 para João’.")
                return ("handled", {}, "")
            if not person or len(person) < 2:
                self.send_text(chat_id, "Com quem é esse acerto? Exemplo: ‘Cobrar R$ 80 do João’ ou ‘Pagar R$ 50 para João’.")
                return ("handled", {}, "")

            purpose_match = re.search(r"(?i)\b(?:referente\s+a|por|pelo|pela|do|da|de)\s+(.+)$", text)
            description = purpose_match.group(1).strip() if purpose_match else "Acerto entre amigos"
            # The `do/da` in "do João" identifies the person, not the reason.
            if person and description != "Acerto entre amigos":
                description = re.sub(rf"(?i)\b{re.escape(person)}\b", " ", description)
                description = re.sub(r"(?i)^\s*(?:do|da|de|por|pelo|pela|referente\s+a)\s+", "", description)
            if amount_raw:
                description = re.sub(rf"(?<!\w)r?\$?\s*{re.escape(amount_raw)}(?!\w)", " ", description, count=1, flags=re.I)
            description = re.sub(r"(?i)\b(?:para|pra|pro|ao)\s+[\wÀ-ÿ]+\b", " ", description).strip(" .,:;-–")
            description = description or "Acerto entre amigos"
            date_pattern = r"(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})"
            due_match = re.search(rf"(?i)\b(?:vence|vencimento|prazo|até|ate)\s+(?:em\s+)?{date_pattern}", text)
            remind_match = re.search(rf"(?i)\b(?:me\s+lembre|lembrete|lembrar|me\s+avise)\s+(?:em|no dia|para|dia)?\s*{date_pattern}", text)
            def parse_friend_date(match):
                if not match: return None
                raw_date = match.group(1)
                return datetime.strptime(raw_date, "%d/%m/%Y").date().isoformat() if "/" in raw_date else datetime.strptime(raw_date, "%Y-%m-%d").date().isoformat()
            due_date = parse_friend_date(due_match)
            remind_on = parse_friend_date(remind_match) if remind_match else due_date
            description = re.sub(rf"(?i)\b(?:vence|vencimento|prazo|até|ate)\s+(?:em\s+)?{date_pattern}", " ", description)
            description = re.sub(rf"(?i)\b(?:me\s+lembre|lembrete|lembrar|me\s+avise)\s+(?:em|no dia|para|dia)?\s*{date_pattern}", " ", description).strip(" .,:;-–") or "Acerto entre amigos"
            data = {"person_name": person, "direction": direction, "description": description[:160], "amount": str(amount),
                    "due_date": due_date, "remind_on": remind_on, "reminder_enabled": bool(remind_on)}
            label = "A receber" if direction == "receivable" else "A pagar"
            preview = f"🤝 Novo compromisso · {label}\n\nPessoa: {person}\nDescrição: {description}\nValor: R$ {_brl(amount)}"
            if due_date: preview += f"\nVencimento: {_iso_date(due_date)}"
            if remind_on: preview += f"\nLembrete: {_iso_date(remind_on)}"
            preview += "\n\nEste acerto fica separado das receitas e despesas da sua conta."
            return ("friend_entry_create", data, preview)

        # Settle an amount you owe to a friend (payable direction).
        payable_settlement = re.search(r"(?i)\bpaguei\s+(?:r\$\s*)?([\d.,]+)\s+(?:para|pra|pro|ao)\s+([\wÀ-ÿ]+(?:\s+(?!pelo\b|pela\b|por\b|do\b|da\b|de\b)[\wÀ-ÿ]+)?)", text)
        if payable_settlement:
            amount, _ = _extract_amount(text)
            person = payable_settlement.group(2).strip()
            if amount is None:
                self.send_text(chat_id, f"Qual valor você pagou a {person}?")
                return ("handled", {}, "")
            with get_connection() as conn:
                rows = conn.execute("""SELECT e.id,e.description,e.amount_cents-COALESCE((SELECT SUM(s.amount_cents) FROM friend_settlements s WHERE s.entry_id=e.id),0) AS remaining
                    FROM friend_entries e JOIN friends f ON f.id=e.friend_id WHERE f.name=? COLLATE NOCASE AND e.direction='payable' ORDER BY e.id""", (person,)).fetchall()
            open_rows = [dict(row) for row in rows if int(row["remaining"]) > 0]
            if len(open_rows) != 1:
                self.send_text(chat_id, f"Encontrei {len(open_rows)} compromissos a pagar a {person}. Para evitar quitar o registro errado, selecione o compromisso no painel.")
                return ("handled", {}, "")
            row = open_rows[0]
            data = {"entry_id": int(row["id"]), "amount": str(amount), "settled_at": today.isoformat(), "description": "Pagamento registrado pelo Telegram"}
            return ("friend_settlement", data, f"💸 Registrar pagamento a {person}\n\nCompromisso: {row['description']}\nValor pago: R$ {_brl(amount)}\nSaldo pendente atual: R$ {_brl(Decimal(row['remaining']) / 100)}")

        # Settle one open receivable from a clear repayment phrase.
        settlement_pattern = re.search(r"(?i)\b(?:([\wÀ-ÿ]+(?:\s+[\wÀ-ÿ]+)?)\s+me\s+pagou|recebi\s+(?:r\$\s*[\d.,]+\s+)?de\s+([\wÀ-ÿ]+(?:\s+[\wÀ-ÿ]+)?))\b", text)
        if settlement_pattern:
            person = (settlement_pattern.group(1) or settlement_pattern.group(2)).strip()
            amount, _ = _extract_amount(text)
            if amount is None:
                self.send_text(chat_id, f"Quanto {person} pagou? Exemplo: ‘{person} me pagou R$ 50’.")
                return ("handled", {}, "")
            with get_connection() as conn:
                rows = conn.execute("""SELECT e.id,e.description,e.amount_cents-COALESCE((SELECT SUM(s.amount_cents) FROM friend_settlements s WHERE s.entry_id=e.id),0) AS remaining
                    FROM friend_entries e JOIN friends f ON f.id=e.friend_id WHERE f.name=? COLLATE NOCASE AND e.direction='receivable' ORDER BY e.id""", (person,)).fetchall()
            open_rows = [dict(row) for row in rows if int(row["remaining"]) > 0]
            if len(open_rows) != 1:
                self.send_text(chat_id, f"Encontrei {len(open_rows)} compromissos a receber de {person}. Para evitar quitar o registro errado, abra Devendo / A receber no painel e selecione o compromisso específico.")
                return ("handled", {}, "")
            row = open_rows[0]
            data = {"entry_id": int(row["id"]), "amount": str(amount), "settled_at": today.isoformat(), "description": "Recebido pelo Telegram"}
            return ("friend_settlement", data, f"💰 Registrar recebimento\n\nPessoa: {person}\nCompromisso: {row['description']}\nValor recebido: R$ {_brl(amount)}\nSaldo pendente atual: R$ {_brl(Decimal(row['remaining']) / 100)}")

        # Create a recurring income/expense. Ask for account when there is no safe default.
        recurring_match = re.match(r"(?is)^\s*(?:crie|criar|cadastre|cadastrar|programe|programar)\s+(?:uma\s+)?(despesa|receita|lan[cç]amento)\s+recorrente\b", text)
        if recurring_match:
            amount, _ = _extract_amount(text)
            kind = "income" if normalize_text(recurring_match.group(1)) == "receita" else "expense"
            matches = _account_matches(text, accounts)
            explicit_account_mention = bool(re.search(r"(?i)\b(?:na|no|pela|pelo|em)\s+[A-ZÀ-Ý][\wÀ-ÿ-]+", text))
            account = matches[0][2] if matches else (None if explicit_account_mention else next((a for a in accounts if a["id"] == default_id and a["account_type"] != "credit_card"), None))
            payment = _detect_payment(text) or "other"
            if amount is None or account is None:
                missing = "valor" if amount is None else "conta bancária"
                self.send_text(chat_id, f"Para criar a recorrência, preciso informar o {missing}. Exemplo: ‘Criar despesa recorrente de R$ 120 de internet na Caixa todo mês via Pix’.")
                return ("handled", {}, "")
            if account["account_type"] == "credit_card":
                self.send_text(chat_id, "Para novas recorrências, escolha uma conta bancária e informe Crédito como forma de pagamento, sem cadastrar uma conta de cartão separada.")
                return ("handled", {}, "")
            frequency = "weekly" if re.search(r"\b(?:toda semana|semanal|semanalmente)\b", normalized) else "yearly" if re.search(r"\b(?:todo ano|anual|anualmente)\b", normalized) else "monthly"
            _, amount_raw = _extract_amount(text)
            description = _clean_description(text, amount_raw, matches, _detect_category(text, text))
            description = re.sub(r"(?i)\b(?:todo mês|todos os meses|mensalmente|toda semana|toda semana|semanalmente|todo ano|anualmente)\b", " ", description).strip(" .,:;-–")
            if len(description) < 2: description = "Lançamento recorrente"
            data = {"account_id": int(account["id"]), "kind": kind, "amount": str(amount), "description": description,
                    "category": _detect_category(text, description), "payment_method": payment, "frequency": frequency,
                    "next_due_date": _detect_date(text).isoformat()}
            return ("recurring_create", data, f"⟳ Nova recorrência\n\nTipo: {'Receita' if kind == 'income' else 'Despesa'}\nDescrição: {description}\nValor: R$ {_brl(amount)}\nConta: {account['name']}\nPagamento: {payment}\nFrequência: {frequency}\nPróxima data: {_iso_date(data['next_due_date'])}")

        return None

    @staticmethod
    def _format_financial_preview(parsed: dict[str, Any]) -> str:
        if parsed["kind"] == "transfer":
            return (
                "🔁 Transferência entre contas\n\n"
                f"Valor: R$ {_brl(parsed['amount'])}\n"
                f"Origem: {parsed['from_account_name']}\n"
                f"Destino: {parsed['to_account_name']}\n"
                f"Data: {_iso_date(parsed.get('occurred_at'))}\n\n"
                "A transferência não será contabilizada como receita ou despesa."
            )
        kind_label = "Receita / entrada" if parsed["kind"] == "income" else "Despesa"
        amount_label = "Valor da compra" if parsed.get("installment_amount_mode") == "purchase_total" and int(parsed.get("installments_total", 1)) > 1 else ("Valor de cada parcela" if int(parsed.get("installments_total", 1)) > 1 else "Valor")
        preview = (
            f"{'🟢' if parsed['kind'] == 'income' else '🔴'} {kind_label}\n\n"
            f"{amount_label}: R$ {_brl(parsed['amount'])}\n"
            f"Descrição: {parsed['description']}\n"
            f"Categoria: {parsed['category']}\n"
            f"Conta: {parsed['account_name']}\n"
            f"Data: {_iso_date(parsed.get('occurred_at'))}"
        )
        learning = parsed.get("category_learning") or {}
        if learning:
            sample_count = int(learning.get("sample_count") or 0)
            if learning.get("source") == "preference":
                preview += "\n🧠 Categoria aprendida de uma correção sua anterior."
            else:
                sample_label = "lançamento semelhante" if sample_count == 1 else "lançamentos semelhantes"
                preview += f"\n🧠 Sugestão baseada em {sample_count} {sample_label} do seu histórico."
        if parsed["kind"] == "expense":
            payment = parsed.get("payment_method_display") or {
                "debit": "Débito", "credit": "Crédito", "pix": "PIX", "cash": "Dinheiro",
                "boleto": "Boleto", "transfer": "Transferência", "other": "Não informada",
            }.get(parsed.get("payment_method"), "Não informada")
            preview += f"\nPagamento: {payment}"
        if int(parsed.get("installments_total", 1)) > 1:
            preview += f"\nParcelas: {parsed['installments_total']}x"
            if parsed.get("installment_amount_mode") == "purchase_total":
                preview += f"\nValor aproximado por parcela: R$ {_brl(Decimal(str(parsed['amount'])) / int(parsed['installments_total']))}"
        if str(parsed.get("notes") or "").strip():
            preview += f"\nObservações: {str(parsed['notes']).strip()[:300]}"
        return preview

    @staticmethod
    def _financial_pending_keyboard(pending_id: int) -> dict[str, Any]:
        return {"inline_keyboard": [
            [
                {"text": "✅ Confirmar", "callback_data": f"confirm:{pending_id}"},
                {"text": "✖ Cancelar", "callback_data": f"cancel:{pending_id}"},
            ],
            [{"text": "✏️ Editar", "callback_data": f"edit:{pending_id}"}],
        ]}

    @staticmethod
    def _is_clear_recovered_transaction(parsed: dict[str, Any]) -> bool:
        """Conservative gate for mixed-mode automatic processing of recovered text.

        Only deterministic, complete messages with an explicit intent and a specific
        category are auto-recorded. Voice transcripts and ambiguous messages always
        use the usual confirmation preview.
        """
        if not parsed.get("ready") or parsed.get("intent_confidence") != "high":
            return False
        if parsed.get("amount") is None or not str(parsed.get("description") or "").strip():
            return False
        if parsed.get("kind") == "transfer":
            return bool(parsed.get("from_account_id") and parsed.get("to_account_id"))
        if parsed.get("kind") not in {"income", "expense"}:
            return False
        if not parsed.get("account_id") or parsed.get("category") in {None, "", "Outros", "Transferências"}:
            return False
        if parsed.get("kind") == "expense" and parsed.get("payment_method") in {None, "other"}:
            return False
        return True

    def _auto_register_recovered_text(
        self,
        parsed: dict[str, Any],
        user_id: int,
        chat_id: int,
        source_update_id: int,
    ) -> None:
        """Commit one high-confidence offline text update exactly once per bot/update."""
        from .main import create_transaction_rows, get_account_or_404
        from .finance import as_iso, to_cents

        bot_id = int(self._bot_id or 0)
        already_applied = False
        created_count = 0
        with get_connection() as conn:
            already_applied = conn.execute(
                "SELECT 1 FROM telegram_applied_updates WHERE bot_id=? AND update_id=?",
                (bot_id, int(source_update_id)),
            ).fetchone() is not None
            if not already_applied:
                if parsed.get("kind") == "transfer":
                    from_id = int(parsed["from_account_id"])
                    to_id = int(parsed["to_account_id"])
                    if from_id == to_id:
                        raise ValueError("Origem e destino precisam ser contas diferentes.")
                    source = get_account_or_404(conn, from_id)
                    destination = get_account_or_404(conn, to_id)
                    if source["account_type"] == "credit_card":
                        raise ValueError("Cartões não podem ser usados como origem de transferência.")
                    conn.execute(
                        """INSERT INTO transfers
                           (from_account_id,to_account_id,amount_cents,description,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (from_id, to_id, to_cents(parsed["amount"]),
                         parsed.get("description") or "Transferência entre contas",
                         as_iso(parsed.get("occurred_at"))),
                    )
                    created_count = 1
                else:
                    created_count = len(create_transaction_rows(conn, parsed))
                conn.execute(
                    "INSERT INTO telegram_applied_updates(bot_id,update_id) VALUES(?,?)",
                    (bot_id, int(source_update_id)),
                )

        if already_applied:
            self.send_text(
                chat_id,
                "ℹ️ Essa mensagem recuperada já tinha sido registrada anteriormente. "
                "Não criei outro lançamento.",
            )
            return

        if parsed.get("kind") == "transfer":
            message = (
                f"✅ Mensagem recebida enquanto o Luca estava offline e registrada: "
                f"transferência de R$ {_brl(parsed['amount'])}, de {parsed['from_account_name']} "
                f"para {parsed['to_account_name']}."
            )
        else:
            kind_label = "Receita" if parsed["kind"] == "income" else "Despesa"
            message = (
                f"✅ Mensagem recebida enquanto o Luca estava offline e registrada: {kind_label} "
                f"de R$ {_brl(parsed['amount'])} em {parsed.get('account_name', 'sua conta')} — "
                f"{parsed['description']} ({parsed['category']})."
            )
            if created_count > 1:
                message += f" Foram criadas {created_count} parcelas."
        self.send_text(chat_id, message)

    def _process_financial_text(
        self,
        user_id: int,
        chat_id: int,
        text: str,
        *,
        source_update_id: int | None = None,
        recovered: bool = False,
        force_confirmation: bool = False,
    ) -> None:
        from .assistant import smart_parse
        from .finance import account_to_dict
        from .main import get_default_account_id, apply_default_payment_method

        with get_connection() as conn:
            rows = conn.execute("SELECT * FROM accounts WHERE active=1 ORDER BY name").fetchall()
            accounts = [account_to_dict(conn, row) for row in rows]
            default_id = get_default_account_id(conn)
        management = self._parse_management_action(chat_id, text, accounts, default_id)
        if management:
            action_type, data, preview = management
            if action_type == "handled":
                return
            self._queue_management_action(
                user_id, chat_id, action_type, data, preview,
                source_update_id=source_update_id,
                recovered=recovered,
            )
            return
        if not accounts:
            self.send_text(chat_id, "Antes de registrar movimentações, cadastre suas contas no painel do Luca.")
            return

        parsed = smart_parse(text, accounts, default_id)
        from .category_learning import explicit_category_requested, suggest_category_from_history
        with get_connection() as conn:
            if parsed.get("kind") in {"expense", "income"} and not explicit_category_requested(conn, text):
                suggestion = suggest_category_from_history(
                    conn, str(parsed.get("description") or ""), kind=str(parsed.get("kind") or "expense")
                )
                if suggestion:
                    parsed["category"] = suggestion["category"]
                    parsed["category_learning"] = suggestion
            parsed = apply_default_payment_method(conn, parsed)
        if not parsed.get("ready"):
            missing = ", ".join(parsed.get("missing_fields") or ["mais informações"])
            account_names = ", ".join(account["name"] for account in accounts if account["account_type"] != "credit_card")
            self.send_text(chat_id, f"Entendi a mensagem, mas preciso confirmar: {missing}.\n\nContas cadastradas: {account_names or 'nenhuma'}.\n\nExemplo: “Gastei R$ 45,90 no almoço no débito pela Nubank”.")
            return

        if (
            recovered
            and source_update_id is not None
            and self.recovered_text_mode == "mixed"
            and not force_confirmation
            and self._is_clear_recovered_transaction(parsed)
        ):
            self._auto_register_recovered_text(parsed, user_id, chat_id, source_update_id)
            return

        preview = self._format_financial_preview(parsed)
        channel_key = f"telegram:{user_id}"
        payload = dict(parsed)
        payload["channel"] = "telegram"
        expires_at = datetime.now() + (timedelta(days=7) if recovered else timedelta(minutes=15))
        expiry_label = "7 dias" if recovered else "15 minutos"
        with get_connection() as conn:
            existing = None
            if source_update_id is not None:
                existing = conn.execute(
                    "SELECT id FROM pending_actions WHERE channel_user_id=? AND source_update_id=?",
                    (channel_key, int(source_update_id)),
                ).fetchone()
            if existing:
                pending_id = int(existing["id"])
            else:
                cursor = conn.execute(
                    """INSERT INTO pending_actions
                       (channel_user_id,payload_json,expires_at,source_update_id)
                       VALUES(?,?,?,?)""",
                    (channel_key, json.dumps(payload, ensure_ascii=False),
                     expires_at.isoformat(), source_update_id),
                )
                pending_id = int(cursor.lastrowid)
        keyboard = self._financial_pending_keyboard(pending_id)
        try:
            sent = self.send_text(chat_id, preview + f"\n\nConfirme para salvar. Este resumo expira em {expiry_label}.", keyboard)
            self._store_preview_message(pending_id, chat_id, sent)
        except Exception:
            # Preserve the action for retries when it belongs to the durable inbox.
            # Direct, live calls retain the old cleanup behavior.
            if source_update_id is None:
                with get_connection() as conn:
                    conn.execute("DELETE FROM pending_actions WHERE id=? AND channel_user_id=?", (pending_id, channel_key))
            raise

    def _get_file_path(self, file_id: str) -> tuple[str, int | None]:
        """Ask Telegram for the file path; api_call owns safe retries and timing metrics."""
        try:
            meta = self.api_call("getFile", {"file_id": file_id}, timeout=30)
        except TelegramAPIError as exc:
            raise TelegramAPIError(
                "Não consegui obter os dados do áudio no Telegram. "
                f"Etapa: getFile. Detalhe: {self._safe_error_text(exc, 220)}",
                retryable=exc.retryable,
            ) from exc
        if not isinstance(meta, dict):
            raise TelegramAPIError("A API do Telegram retornou dados inválidos para o áudio (getFile).")
        path = str(meta.get("file_path", ""))
        size = meta.get("file_size")
        if not path:
            raise TelegramAPIError("A API do Telegram não retornou o caminho do áudio (getFile).")
        if isinstance(size, int) and size > self.max_audio_bytes:
            raise TelegramAPIError(f"O áudio ultrapassa o limite configurado de {self.max_audio_bytes // (1024 * 1024)} MB.")
        return path, size if isinstance(size, int) else None

    def _download_file(self, file_path: str, expected_size: int | None = None) -> str:
        """Stream Telegram media through the shared pool; retry idempotent GET failures."""
        safe_path = urllib.parse.quote(file_path, safe="/")
        url = f"https://api.telegram.org/file/bot{self.token}/{safe_path}"
        suffix = Path(file_path).suffix.lower()
        if suffix not in {".oga", ".ogg", ".opus", ".mp3", ".m4a", ".wav", ".webm", ".mp4"}:
            suffix = ".ogg"
        client = self._get_audio_http_client()
        last_error: str | None = None

        max_download_attempts = 2  # short immediate retry; durable inbox handles later backoff
        for attempt in range(1, max_download_attempts + 1):
            temp_path: str | None = None
            try:
                with client.stream(
                    "GET", url,
                    timeout=httpx.Timeout(connect=15.0, read=60.0, write=20.0, pool=15.0),
                    headers={"Accept": "application/octet-stream"},
                ) as response:
                    if response.status_code >= 400:
                        last_error = f"HTTP {response.status_code} ao baixar mídia"
                        if (response.status_code == 429 or response.status_code >= 500) and attempt < max_download_attempts:
                            retry_after = response.headers.get("Retry-After")
                            delay = min(20.0, float(retry_after)) if retry_after and retry_after.isdigit() else float(attempt)
                            LOGGER.warning("Download Telegram respondeu %s; nova tentativa %s/%s em %.1fs", response.status_code, attempt + 1, max_download_attempts, delay)
                            time.sleep(delay)
                            continue
                        raise TelegramAPIError(
                            f"O Telegram recusou o download do áudio ({last_error}).",
                            retryable=response.status_code == 429 or response.status_code >= 500,
                        )
                    content_length = response.headers.get("Content-Length")
                    if content_length and int(content_length) > self.max_audio_bytes:
                        raise TelegramAPIError("O áudio ultrapassa o limite de tamanho permitido.")
                    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp:
                        temp_path = temp.name
                        total = 0
                        for chunk in response.iter_bytes(chunk_size=64 * 1024):
                            total += len(chunk)
                            if total > self.max_audio_bytes:
                                raise TelegramAPIError("O áudio ultrapassa o limite de tamanho permitido.")
                            temp.write(chunk)
                    if expected_size is not None and total != expected_size:
                        if temp_path:
                            Path(temp_path).unlink(missing_ok=True)
                            temp_path = None
                        last_error = f"arquivo incompleto: esperado {expected_size} bytes, recebido {total}"
                        LOGGER.warning("Download Telegram incompleto (%s).", last_error)
                        if attempt < max_download_attempts:
                            time.sleep(float(attempt))
                            continue
                        raise TelegramAPIError(
                            f"O download do áudio ficou incompleto após {max_download_attempts} tentativas ({last_error}).",
                            retryable=True,
                        )
                    if total == 0:
                        if temp_path:
                            Path(temp_path).unlink(missing_ok=True)
                            temp_path = None
                        raise TelegramAPIError("O Telegram retornou um arquivo de áudio vazio.")
                    with self._state_lock:
                        self._last_api_success = {
                            "method": "downloadFile", "elapsed_ms": None, "attempts": attempt,
                            "bytes": total, "at": datetime.now().isoformat(timespec="seconds"),
                        }
                    return temp_path
            except TelegramAPIError:
                if temp_path:
                    Path(temp_path).unlink(missing_ok=True)
                raise
            except httpx.TimeoutException as exc:
                last_error = self._safe_error_text(f"{type(exc).__name__}: {str(exc) or 'tempo de download esgotado'}")
            except httpx.TransportError as exc:
                last_error = self._safe_error_text(f"{type(exc).__name__}: {str(exc)[:140]}")
            except (OSError, ValueError) as exc:
                last_error = self._safe_error_text(f"{type(exc).__name__}: {str(exc)[:140]}")
            if temp_path:
                Path(temp_path).unlink(missing_ok=True)
            if attempt < max_download_attempts:
                delay = float(attempt)
                LOGGER.warning("Falha transitória ao baixar áudio do Telegram (%s); nova tentativa %s/%s em %.1fs", last_error, attempt + 1, max_download_attempts, delay)
                time.sleep(delay)

        with self._state_lock:
            self._last_api_failure = {
                "method": "downloadFile", "attempts": max_download_attempts, "error": (last_error or "sem resposta")[:240],
                "at": datetime.now().isoformat(timespec="seconds"),
            }
        raise TelegramAPIError(
            "Não foi possível baixar o áudio do Telegram após 3 tentativas. "
            f"Detalhe: {last_error or 'sem resposta'}. Verifique a conexão entre o computador e api.telegram.org.",
            retryable=True,
        )

    def _process_voice(
        self,
        user_id: int,
        chat_id: int,
        media: dict[str, Any],
        *,
        source_update_id: int | None = None,
        recovered: bool = False,
    ) -> bool:
        from .assistant import AudioTranscriptionError, AudioTranscriptionUnavailable, transcribe_audio
        path: str | None = None
        stage = "identificar a mensagem de voz"
        successful = False
        with self._state_lock:
            self._last_audio_failure = None

        def report_error(message: str) -> None:
            with self._state_lock:
                self._last_audio_failure = {
                    "stage": stage,
                    "message": message[:360],
                    "at": datetime.now().isoformat(timespec="seconds"),
                }
            # The durable inbox worker sends one final diagnostic only after
            # retryable network failures are exhausted. Live/direct calls keep
            # the immediate response behavior.
            if source_update_id is None:
                try:
                    self.send_text(chat_id, message)
                except Exception:
                    LOGGER.exception("Também falhou o envio da mensagem de erro de áudio ao Telegram")

        try:
            file_id = str(media.get("file_id", ""))
            if not file_id:
                raise TelegramAPIError("Não consegui identificar o arquivo de áudio da mensagem.")

            stage = "solicitar os dados do áudio ao Telegram (getFile)"
            file_path, size = self._get_file_path(file_id)

            stage = "baixar o áudio do Telegram"
            path = self._download_file(file_path, size)

            stage = "decodificar o áudio e executar o Whisper localmente"
            transcript = transcribe_audio(path)
            if not transcript:
                report_error("Não consegui identificar fala nesse áudio. Tente gravar um pouco mais perto do microfone. Nenhum lançamento foi criado.")
                return False

            stage = "enviar a transcrição para a conversa"
            self.send_text(chat_id, f"🎧 Entendi o áudio como:\n“{transcript[:700]}”\n\nVou interpretar a mensagem:")

            stage = "interpretar a mensagem financeira e preparar a confirmação"
            self._process_financial_text(
                user_id, chat_id, transcript,
                source_update_id=source_update_id,
                recovered=recovered,
                force_confirmation=True,
            )
            successful = True
        except AudioTranscriptionUnavailable as exc:
            LOGGER.warning("Pacote de transcrição ausente no Python ativo: %s", exc)
            report_error("Não encontrei o faster-whisper no ambiente Python que está executando o Luca. Na pasta desta instalação, execute instalar_audio.bat e depois reinicie o Luca.\n\nNenhum lançamento foi criado.")
        except AudioTranscriptionError as exc:
            LOGGER.exception("Falha no mecanismo local de transcrição")
            report_error(
                "O áudio chegou ao Luca, mas falhou na etapa de decodificação/transcrição.\n"
                f"Detalhe: {str(exc)[:360]}\n\n"
                "Consulte http://127.0.0.1:8000/assistant/audio/status no computador do Luca. "
                "Nenhum lançamento foi criado."
            )
        except TelegramAPIError as exc:
            LOGGER.exception("Falha Telegram durante: %s", stage)
            if source_update_id is not None and exc.retryable:
                raise RetryableInboxError(f"{stage}: {exc}") from exc
            report_error(f"Não consegui concluir o áudio durante esta etapa: {stage}.\n{str(exc)[:240]}\n\nNenhum lançamento foi criado.")
        except (httpx.TimeoutException, httpx.TransportError, TimeoutError, OSError) as exc:
            LOGGER.exception("Falha de rede/tempo durante: %s (%s)", stage, type(exc).__name__)
            if source_update_id is not None:
                raise RetryableInboxError(f"{stage}: {type(exc).__name__}: {str(exc)[:160]}") from exc
            report_error(
                f"O tempo de espera acabou durante esta etapa: {stage}. "
                f"Detalhe: {type(exc).__name__}: {str(exc)[:160]}.\n\nNenhum lançamento foi criado."
            )
        except Exception as exc:
            LOGGER.exception("Falha inesperada no processamento de áudio durante: %s", stage)
            report_error(f"Erro inesperado durante {stage}: {type(exc).__name__}.\n\nNenhum lançamento foi criado.")
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
        return successful

    def _handle_callback(self, callback: dict[str, Any]) -> None:
        sender = callback.get("from") or {}
        message = callback.get("message") or {}
        chat = message.get("chat") or {}
        user_id = sender.get("id")
        chat_id = chat.get("id")
        if not isinstance(user_id, int) or not isinstance(chat_id, int) or chat.get("type") != "private" or chat_id != user_id:
            return
        from .auth import get_user_by_telegram, user_db_path
        from .database import database_path_context, get_connection, ensure_pending_actions_schema, ensure_telegram_wizard_schema
        user = get_user_by_telegram(user_id)
        if not user:
            self._answer_callback(callback, "Vincule seu Telegram pelo painel primeiro.")
            return

        data = str(callback.get("data", ""))
        match = re.fullmatch(r"(confirm|cancel|edit|editmenu):(\d+)", data)
        field_match = re.fullmatch(r"editfield:(\d+):([a-z_]+)", data)
        pick_match = re.fullmatch(r"editpick:(\d+):([a-z_]+):(\d+)", data)
        friend_wizard_match = re.fullmatch(r"friendwizard:(start|receivable|payable|cancel)", data)
        if not (match or field_match or pick_match or friend_wizard_match):
            self._answer_callback(callback, "Ação inválida.")
            return

        with database_path_context(user_db_path(user)):
            with get_connection() as conn:
                ensure_pending_actions_schema(conn)
                ensure_telegram_wizard_schema(conn)
            if friend_wizard_match:
                action = friend_wizard_match.group(1)
                if action == "cancel":
                    self._cancel_friend_wizard(user_id, chat_id)
                    self._answer_callback(callback, "Cadastro cancelado.")
                elif action == "start":
                    self._start_friend_wizard(user_id, chat_id)
                    self._answer_callback(callback, "Escolha o tipo de acerto.")
                else:
                    self._start_friend_wizard(user_id, chat_id, direction=action)
                    self._answer_callback(callback, "Vamos cadastrar o acerto.")
                return
            if match:
                action, raw_id = match.groups()
                pending_id = int(raw_id)
                if action == "confirm":
                    self._answer_callback(callback, "Salvando lançamento…")
                    self.confirm_pending(user_id, chat_id, pending_id)
                elif action == "cancel":
                    self._answer_callback(callback, "Cancelando lançamento…")
                    self.cancel_pending(user_id, chat_id, pending_id)
                elif action in {"edit", "editmenu"}:
                    self._answer_callback(callback, "Abrindo edição…")
                    self._show_pending_edit_menu(user_id, chat_id, pending_id)
                return
            if field_match:
                raw_id, field = field_match.groups()
                self._answer_callback(callback, "Selecione uma opção…" if field in {"category", "account", "payment", "from_account", "to_account"} else "Campo selecionado.")
                self._start_pending_edit(user_id, chat_id, int(raw_id), field)
                return
            if pick_match:
                raw_id, field, option_id = pick_match.groups()
                self._answer_callback(callback, "Atualizando prévia…")
                self._apply_pending_choice(user_id, chat_id, int(raw_id), field, int(option_id))

    def _answer_callback(self, callback: dict[str, Any], text: str) -> None:
        callback_id = callback.get("id")
        if not callback_id:
            return
        try:
            self.api_call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:180]}, timeout=10)
        except TelegramAPIError:
            LOGGER.warning("Não foi possível responder visualmente ao callback Telegram.")

    @staticmethod
    def _pending_edit_keyboard(pending_id: int, *, transfer: bool = False) -> dict[str, Any]:
        fields = [
            [("Valor", "amount"), ("Descrição", "description")],
        ]
        if transfer:
            fields.extend([
                [("Conta de origem", "from_account"), ("Conta de destino", "to_account")],
                [("Data", "date")],
            ])
        else:
            fields.extend([
                [("Categoria", "category"), ("Conta", "account")],
                [("Pagamento", "payment"), ("Data", "date")],
                [("Parcelas", "installments"), ("Observações", "notes")],
            ])
        keyboard = [[{"text": label, "callback_data": f"editfield:{pending_id}:{field}"} for label, field in row] for row in fields]
        keyboard.append([{"text": "↩ Voltar ao lançamento", "callback_data": f"editmenu:{pending_id}"}])
        return {"inline_keyboard": keyboard}

    def _show_pending_edit_menu(self, user_id: int, chat_id: int, pending_id: int) -> None:
        row = self._find_pending(user_id, pending_id)
        if not row:
            self.send_text(chat_id, "Esse resumo expirou ou já foi utilizado. Envie a mensagem novamente para gerar outro.")
            return
        payload = json.loads(row["payload_json"])
        if payload.get("action_type"):
            self.send_text(chat_id, "A edição pelo Telegram está disponível para lançamentos financeiros. Para alterar esse cadastro, use o painel do Luca.")
            return
        transfer = payload.get("kind") == "transfer"
        self.send_text(
            chat_id,
            "✏️ Editar lançamento\n\nEscolha o campo que deseja corrigir. A alteração só será gravada no banco depois que você confirmar o lançamento.",
            self._pending_edit_keyboard(pending_id, transfer=transfer),
        )

    def _start_pending_edit(self, user_id: int, chat_id: int, pending_id: int, field: str) -> None:
        row = self._find_pending(user_id, pending_id)
        if not row:
            self.send_text(chat_id, "Esse resumo expirou ou já foi utilizado.")
            return
        payload = json.loads(row["payload_json"])
        if payload.get("action_type"):
            self.send_text(chat_id, "Esse tipo de cadastro deve ser alterado pelo painel.")
            return
        transfer = payload.get("kind") == "transfer"
        allowed = {"amount", "description", "date"}
        if transfer:
            allowed.update({"from_account", "to_account"})
        else:
            allowed.update({"category", "account", "payment", "installments", "notes"})
        if field not in allowed:
            self.send_text(chat_id, "Esse campo não pode ser editado neste lançamento.")
            return
        if field in {"category", "account", "payment", "from_account", "to_account"}:
            self._send_pending_edit_options(user_id, chat_id, pending_id, field)
            return
        prompts = {
            "amount": "Envie o novo valor (ex.: 50,00).",
            "description": "Envie a nova descrição.",
            "date": "Envie a nova data no formato DD/MM/AAAA ou escreva hoje/ontem.",
            "installments": "Envie a quantidade de parcelas (de 1 a 120).",
            "notes": "Envie as observações. Para limpar, envie um hífen (-).",
        }
        with get_connection() as conn:
            conn.execute(
                "UPDATE pending_actions SET editing_field=? WHERE id=? AND channel_user_id=?",
                (field, pending_id, f"telegram:{user_id}"),
            )
        self.send_text(chat_id, prompts[field] + " Para sair sem alterar, envie /cancelar_edicao.")

    def _send_pending_edit_options(self, user_id: int, chat_id: int, pending_id: int, field: str) -> None:
        if field == "category":
            query = "SELECT id,name FROM categories WHERE active=1 ORDER BY name COLLATE NOCASE"
            title = "Escolha a categoria:"
        elif field in {"account", "from_account", "to_account"}:
            query = "SELECT id,name FROM accounts WHERE active=1 ORDER BY name COLLATE NOCASE"
            title = "Escolha a conta:"
        else:
            query = "SELECT id,name FROM payment_methods WHERE active=1 ORDER BY name COLLATE NOCASE"
            title = "Escolha a forma de pagamento:"
        with get_connection() as conn:
            rows = conn.execute(query).fetchall()
        if not rows:
            self.send_text(chat_id, "Não há opções ativas cadastradas para esse campo.")
            return
        buttons = []
        current_row = []
        for row in rows:
            current_row.append({
                "text": str(row["name"])[:32],
                "callback_data": f"editpick:{pending_id}:{field}:{int(row['id'])}",
            })
            if len(current_row) == 2:
                buttons.append(current_row)
                current_row = []
        if current_row:
            buttons.append(current_row)
        buttons.append([{"text": "↩ Voltar", "callback_data": f"edit:{pending_id}"}])
        self.send_text(chat_id, title, {"inline_keyboard": buttons})

    def _save_pending_payload(self, user_id: int, pending_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        with get_connection() as conn:
            cursor = conn.execute(
                "UPDATE pending_actions SET payload_json=?,editing_field=NULL WHERE id=? AND channel_user_id=? AND expires_at>?",
                (json.dumps(payload, ensure_ascii=False), pending_id, f"telegram:{user_id}", datetime.now().isoformat()),
            )
            if not cursor.rowcount:
                return None
            row = conn.execute("SELECT * FROM pending_actions WHERE id=?", (pending_id,)).fetchone()
            return dict(row) if row else None

    def _refresh_pending_preview(self, user_id: int, chat_id: int, pending_id: int, payload: dict[str, Any]) -> None:
        row = self._find_pending(user_id, pending_id)
        if not row:
            self.send_text(chat_id, "O resumo expirou. Envie a solicitação novamente.")
            return
        preview = "✅ Dados atualizados. Confira antes de confirmar:\n\n" + self._format_financial_preview(payload)
        try:
            expiry_at = datetime.fromisoformat(str(row.get("expires_at")))
            expiry_label = "7 dias" if (expiry_at - datetime.now()).total_seconds() > 24 * 60 * 60 else "15 minutos"
        except (TypeError, ValueError):
            expiry_label = "15 minutos"
        keyboard = self._financial_pending_keyboard(pending_id)
        preview_chat = int(row.get("preview_chat_id") or chat_id)
        previous_message = row.get("preview_message_id")

        # Always send a fresh preview at the bottom of the conversation. Editing
        # the original Telegram message in place forces the user to scroll back
        # through the chat to find the current Confirm button.
        result = self.send_text(
            chat_id,
            preview + f"\n\nConfirme para salvar. Este resumo expira em {expiry_label}.",
            keyboard,
        )
        self._store_preview_message(row["id"], chat_id, result)

        # Disable the previous preview's buttons after the new one was delivered.
        # Old cards remain readable as history, but cannot accidentally be used
        # to confirm/cancel an outdated view. If Telegram rejects this cleanup,
        # the server-side payload is still authoritative and remains current.
        if previous_message and int(preview_chat) == int(chat_id):
            try:
                self.api_call("editMessageReplyMarkup", {
                    "chat_id": preview_chat,
                    "message_id": int(previous_message),
                    "reply_markup": {"inline_keyboard": []},
                }, timeout=10)
            except TelegramAPIError as exc:
                LOGGER.info("Não foi possível remover os botões da prévia anterior: %s", type(exc).__name__)

    def _store_preview_message(self, pending_id: int, chat_id: int, result: Any) -> None:
        message_id = result.get("message_id") if isinstance(result, dict) else None
        if message_id:
            with get_connection() as conn:
                conn.execute(
                    "UPDATE pending_actions SET preview_chat_id=?,preview_message_id=? WHERE id=?",
                    (int(chat_id), int(message_id), int(pending_id)),
                )

    @staticmethod
    def _parse_edit_amount(value: str) -> str:
        raw = str(value or "").strip().replace("R$", "").replace(" ", "")
        if "," in raw and "." in raw:
            raw = raw.replace(".", "").replace(",", ".")
        elif "," in raw:
            raw = raw.replace(",", ".")
        amount = Decimal(raw)
        if not amount.is_finite() or amount <= 0 or amount > Decimal("999999999.99"):
            raise ValueError("Informe um valor maior que zero e dentro do limite permitido.")
        return format(amount.quantize(Decimal("0.01")), "f")

    @staticmethod
    def _parse_edit_date(value: str) -> str:
        from datetime import date
        text = str(value or "").strip().casefold()
        today = date.today()
        if text in {"hoje", "hj"}:
            return today.isoformat()
        if text in {"ontem", "ontem"}:
            return (today - timedelta(days=1)).isoformat()
        if text == "anteontem":
            return (today - timedelta(days=2)).isoformat()
        for pattern in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, pattern).date().isoformat()
            except ValueError:
                continue
        raise ValueError("Data inválida. Use DD/MM/AAAA, hoje ou ontem.")

    def _consume_pending_edit_input(self, user_id: int, chat_id: int, text: str) -> bool:
        channel_key = f"telegram:{user_id}"
        with get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM pending_actions WHERE channel_user_id=? AND editing_field IS NOT NULL AND expires_at>? ORDER BY id DESC LIMIT 1",
                (channel_key, datetime.now().isoformat()),
            ).fetchone()
        if not row:
            return False
        pending = dict(row)
        pending_id = int(pending["id"])
        field = str(pending["editing_field"])
        if text.casefold() in {"/cancelar_edicao", "/cancelar edição", "/cancelar"}:
            with get_connection() as conn:
                conn.execute("UPDATE pending_actions SET editing_field=NULL WHERE id=? AND channel_user_id=?", (pending_id, channel_key))
            self.send_text(chat_id, "Edição cancelada. O lançamento continua pendente, sem alterações.")
            return True
        # Let other bot commands work while an edit prompt is open; the selected
        # field remains active and can be filled after the command response.
        if text.startswith("/"):
            return False
        payload = json.loads(pending["payload_json"])
        try:
            if field == "amount":
                payload["amount"] = self._parse_edit_amount(text)
            elif field == "description":
                value = text.strip()
                if not value or len(value) > 140:
                    raise ValueError("A descrição precisa ter entre 1 e 140 caracteres.")
                payload["description"] = value
            elif field == "date":
                payload["occurred_at"] = self._parse_edit_date(text)
            elif field == "installments":
                try:
                    installments = int(text.strip())
                except ValueError as exc:
                    raise ValueError("Informe um número inteiro de parcelas, de 1 a 120.") from exc
                if not 1 <= installments <= 120:
                    raise ValueError("A quantidade de parcelas deve ficar entre 1 e 120.")
                if installments > 1 and (payload.get("kind") != "expense" or payload.get("payment_method") != "credit"):
                    raise ValueError("Parcelamento só está disponível para despesas no crédito. Ajuste o pagamento para Crédito antes.")
                payload["installments_total"] = installments
            elif field == "notes":
                value = "" if text.strip() == "-" else text.strip()
                if len(value) > 500:
                    raise ValueError("As observações podem ter no máximo 500 caracteres.")
                payload["notes"] = value
            else:
                raise ValueError("Esse campo não aceita texto livre. Selecione uma opção no menu.")
        except (ValueError, InvalidOperation) as exc:
            self.send_text(chat_id, f"Não consegui aplicar essa alteração: {exc} Tente novamente ou envie /cancelar_edicao.")
            return True

        updated = self._save_pending_payload(user_id, pending_id, payload)
        if not updated:
            self.send_text(chat_id, "Esse resumo expirou. Envie a mensagem novamente para criar outro.")
            return True
        self._refresh_pending_preview(user_id, chat_id, pending_id, payload)
        # _refresh_pending_preview sends a complete new card below the edit prompt,
        # including the current values and the current Confirm/Edit/Cancel buttons.
        return True

    def _apply_pending_choice(self, user_id: int, chat_id: int, pending_id: int, field: str, option_id: int) -> None:
        row = self._find_pending(user_id, pending_id)
        if not row:
            self.send_text(chat_id, "Esse resumo expirou ou já foi utilizado.")
            return
        payload = json.loads(row["payload_json"])
        with get_connection() as conn:
            if field == "category":
                option = conn.execute("SELECT name FROM categories WHERE id=? AND active=1", (option_id,)).fetchone()
                if option:
                    payload["category"] = str(option["name"])
                    payload["_category_user_selected"] = True
            elif field in {"account", "from_account", "to_account"}:
                option = conn.execute("SELECT id,name FROM accounts WHERE id=? AND active=1", (option_id,)).fetchone()
                if option:
                    if field == "account":
                        payload["account_id"] = int(option["id"])
                        payload["account_name"] = str(option["name"])
                    elif field == "from_account":
                        payload["from_account_id"] = int(option["id"])
                        payload["from_account_name"] = str(option["name"])
                    else:
                        payload["to_account_id"] = int(option["id"])
                        payload["to_account_name"] = str(option["name"])
            elif field == "payment":
                option = conn.execute("SELECT id,name,code FROM payment_methods WHERE id=? AND active=1", (option_id,)).fetchone()
                if option:
                    payload["payment_method"] = str(option["code"])
                    payload["payment_method_id"] = int(option["id"])
                    payload["payment_method_display"] = str(option["name"])
            else:
                option = None
        if not option:
            self.send_text(chat_id, "Essa opção não está mais disponível. Abra a edição novamente.")
            return
        updated = self._save_pending_payload(user_id, pending_id, payload)
        if not updated:
            self.send_text(chat_id, "Esse resumo expirou. Envie a mensagem novamente para criar outro.")
            return
        # Send the refreshed full preview as the newest message. It carries the
        # confirmation buttons, so a separate acknowledgement would only push it
        # out of view again.
        self._refresh_pending_preview(user_id, chat_id, pending_id, payload)

    def _find_pending(self, user_id: int, pending_id: int | None = None):
        channel_key = f"telegram:{user_id}"
        with get_connection() as conn:
            # Expired previews are never usable again; keep the table small.
            conn.execute(
                "DELETE FROM pending_actions WHERE channel_user_id=? AND expires_at<=?",
                (channel_key, datetime.now().isoformat()),
            )
            if pending_id is None:
                row = conn.execute(
                    "SELECT * FROM pending_actions WHERE channel_user_id=? AND expires_at>? ORDER BY id DESC LIMIT 1",
                    (channel_key, datetime.now().isoformat()),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM pending_actions WHERE id=? AND channel_user_id=? AND expires_at>?",
                    (pending_id, channel_key, datetime.now().isoformat()),
                ).fetchone()
            return dict(row) if row else None

    def cancel_pending(self, user_id: int, chat_id: int, pending_id: int | None = None) -> None:
        row = self._find_pending(user_id, pending_id)
        if not row:
            self.send_text(chat_id, "Não encontrei um lançamento pendente válido. Nenhum dado foi alterado.")
            return
        with get_connection() as conn:
            conn.execute("DELETE FROM pending_actions WHERE id=? AND channel_user_id=?", (row["id"], f"telegram:{user_id}"))
        self.send_text(chat_id, "Lançamento cancelado. Nenhuma movimentação foi registrada.")

    def confirm_pending(self, user_id: int, chat_id: int, pending_id: int | None = None) -> None:
        row = self._find_pending(user_id, pending_id)
        if not row:
            self.send_text(chat_id, "Esse resumo expirou ou já foi utilizado. Envie a solicitação novamente para gerar outra confirmação.")
            return
        payload = json.loads(row["payload_json"])
        channel_key = f"telegram:{user_id}"
        action_type = payload.get("action_type")
        try:
            if action_type:
                from . import main
                data = payload.get("data") or {}
                if action_type == "account_create":
                    result = main.create_account(main.AccountCreate(**data))
                    confirmation = f"✅ Conta cadastrada: {result['name']} (saldo atual R$ {_brl(result['balance'])})."
                elif action_type == "payment_method_create":
                    result = main.create_payment_method(main.PaymentMethodCreate(**data))
                    confirmation = f"✅ Forma de pagamento cadastrada: {result['name']}."
                elif action_type == "budget_create":
                    result = main.upsert_budget(main.BudgetCreate(**data))
                    confirmation = f"✅ Limite mensal salvo: {result['category']} — R$ {_brl(result['amount'])} ({result['month']:02d}/{result['year']})."
                elif action_type == "goal_create":
                    result = main.create_goal(main.GoalCreate(**data))
                    confirmation = f"✅ Meta criada: {result['name']} — objetivo de R$ {_brl(result['target_amount'])}."
                elif action_type == "friend_entry_create":
                    result = main.create_friend_entry(main.FriendEntryCreate(**data))
                    direction = "a receber" if result["direction"] == "receivable" else "a pagar"
                    confirmation = f"✅ Compromisso cadastrado: {direction} de {result['person_name']} — R$ {_brl(result['remaining_amount'])}."
                elif action_type == "friend_settlement":
                    result = main.create_friend_settlement(int(data["entry_id"]), main.FriendSettlementCreate(**data))
                    movement = result.get("created_transaction") or {}
                    movement_label = "Receita" if movement.get("kind") == "income" else "Despesa"
                    account_label = movement.get("account_name") or "conta padrão"
                    confirmation = (
                        f"✅ Acerto atualizado. Saldo pendente: R$ {_brl(result['remaining_amount'])}. "
                        f"{movement_label} de R$ {_brl(movement.get('amount', data.get('amount')))} "
                        f"registrada automaticamente em {account_label}."
                    )
                elif action_type == "credit_payment":
                    result = main.create_credit_payment(main.CreditPaymentCreate(**data))
                    confirmation = (
                        f"✅ Pagamento de crédito registrado: R$ {_brl(result['amount'])}. "
                        f"Compras em {result['credit_account']}; pagamento pela {result['from_account']}. "
                        "A despesa original não foi duplicada."
                    )
                elif action_type == "recurring_create":
                    result = main.create_recurring(main.RecurringCreate(**data))
                    frequency_label = {"weekly": "semanal", "monthly": "mensal", "yearly": "anual"}.get(data.get("frequency"), data.get("frequency", "recorrente"))
                    confirmation = f"✅ Recorrência cadastrada: {data.get('description', 'Lançamento')} — R$ {_brl(data.get('amount'))} · {frequency_label}."
                elif action_type == "goal_movement":
                    result = main.goal_movement(int(data["goal_id"]), data)
                    verb = "Contribuição adicionada" if data.get("kind") == "contribution" else "Retirada registrada"
                    confirmation = f"✅ {verb} na meta {data.get('goal_name', '')}: R$ {_brl(data.get('amount'))}. Saldo acumulado: R$ {_brl(result['current_amount'])}."
                elif action_type == "account_archive":
                    result = main.archive_account(int(data["account_id"]))
                    confirmation = f"✅ {result.get('message', 'Conta arquivada.')}"
                elif action_type == "account_default":
                    result = main.update_account(int(data["account_id"]), main.AccountUpdate(is_default=True))
                    confirmation = f"✅ {result['name']} agora é sua conta padrão."
                elif action_type == "payment_method_archive":
                    result = main.archive_payment_method(int(data["method_id"]))
                    confirmation = f"✅ {result.get('message', 'Forma de pagamento arquivada.')}"
                elif action_type == "budget_delete":
                    result = main.delete_budget(int(data["budget_id"]))
                    confirmation = f"✅ {result.get('message', 'Limite mensal removido.')}"
                elif action_type == "goal_archive":
                    result = main.archive_goal(int(data["goal_id"]))
                    confirmation = f"✅ {result.get('message', 'Meta arquivada.')}"
                elif action_type == "recurring_archive":
                    result = main.delete_recurring(int(data["rule_id"]))
                    confirmation = f"✅ {result.get('message', 'Recorrência desativada.')}"
                elif action_type == "transaction_delete":
                    result = main.delete_transaction(int(data["transaction_id"]), bool(data.get("delete_installment_group", False)))
                    confirmation = f"✅ Lançamento removido. Registros excluídos: {result.get('deleted', 1)}."
                elif action_type == "transaction_update":
                    result = main.update_transaction(int(data["transaction_id"]), data["changes"])
                    confirmation = f"✅ Lançamento #{data['transaction_id']} atualizado: {result['description']} — R$ {_brl(result['amount'])}."
                elif action_type == "friend_entry_delete":
                    result = main.delete_friend_entry(int(data["entry_id"]))
                    confirmation = f"✅ {result.get('message', 'Compromisso removido.')}"
                else:
                    raise ValueError("Tipo de ação não reconhecido.")
                with get_connection() as conn:
                    conn.execute("DELETE FROM pending_actions WHERE id=? AND channel_user_id=?", (row["id"], channel_key))
                self.send_text(chat_id, confirmation)
                return

            from .main import create_transaction_rows, get_account_or_404
            with get_connection() as conn:
                if payload.get("kind") == "transfer":
                    from_id = int(payload["from_account_id"])
                    to_id = int(payload["to_account_id"])
                    if from_id == to_id:
                        raise ValueError("Origem e destino precisam ser contas diferentes.")
                    source = get_account_or_404(conn, from_id)
                    destination = get_account_or_404(conn, to_id)
                    if source["account_type"] == "credit_card":
                        raise ValueError("Cartões não podem ser usados como origem de transferência.")
                    from .finance import as_iso, to_cents
                    cents = to_cents(payload["amount"])
                    conn.execute(
                        "INSERT INTO transfers(from_account_id,to_account_id,amount_cents,description,occurred_at) VALUES(?,?,?,?,?)",
                        (from_id, to_id, cents, payload.get("description") or "Transferência entre contas", as_iso(payload.get("occurred_at"))),
                    )
                    confirmation = f"✅ Transferência registrada: R$ {_brl(payload['amount'])}, de {source['name']} para {destination['name']}. Não foi contabilizada como receita ou despesa."
                    from .finance import calculate_account_balance
                    balance_after = calculate_account_balance(conn, source)
                    if balance_after < 0:
                        confirmation += (f"\n⚠️ {source['name']} ficou com saldo negativo (R$ {_brl(Decimal(balance_after) / 100)}). "
                                         "Se a conta já tinha dinheiro antes do Luca, ajuste o saldo inicial no painel.")
                else:
                    created = create_transaction_rows(conn, payload)
                    if payload.get("_category_user_selected"):
                        from .category_learning import save_category_preference
                        save_category_preference(conn, str(payload.get("description") or ""), str(payload.get("category") or ""))
                    kind = "receita" if payload["kind"] == "income" else "despesa"
                    confirmation = f"✅ {kind.capitalize()} registrada: R$ {_brl(payload['amount'])} em {payload.get('account_name', 'sua conta')} — {payload['description']}."
                    if len(created) > 1:
                        confirmation += f" Compra dividida em {len(created)} parcelas."
                    from .main import budget_alert_for
                    alert = budget_alert_for(conn, created)
                    if alert:
                        confirmation += f"\n⚠️ {alert}"
                conn.execute("DELETE FROM pending_actions WHERE id=? AND channel_user_id=?", (row["id"], channel_key))
            self.send_text(chat_id, confirmation)
        except Exception as exc:
            # Validation refusals (HTTPException/ValueError) carry a message written for
            # the user, e.g. "Esta conta ainda tem saldo". Show it instead of a generic error.
            detail = getattr(exc, "detail", None)
            if detail is None and isinstance(exc, ValueError):
                detail = str(exc)
            if isinstance(detail, str) and detail.strip():
                LOGGER.info("Ação Telegram recusada pela validação: %s", detail)
                self.send_text(chat_id, f"⚠️ Não salvei: {detail.strip()} Nenhum registro foi alterado.")
                return
            LOGGER.exception("Falha ao confirmar ação Telegram (%s)", type(exc).__name__)
            self.send_text(chat_id, "Não consegui salvar essa ação. Confira os dados no painel e tente novamente. Nenhum registro foi confirmado nesta tentativa.")

    def _send_reminders_for_user(self, user_id: int, chat_id: int, force: bool = False) -> None:
        from .main import acknowledge_friend_reminder, friend_reminders
        result = friend_reminders()
        items = result.get("items", [])
        if not items:
            if force:
                self.send_text(chat_id, "Você não tem lembretes de cobranças/acertos pendentes para hoje.")
            return
        lines = ["🔔 Lembretes de acertos:"]
        for item in items[:30]:
            direction = "A receber de" if item["direction"] == "receivable" else "A pagar a"
            lines.append(f"• {direction} {item['person_name']}: {item['description']} — R$ {_brl(item['remaining_amount'])} (lembrete: {_iso_date(item.get('remind_on'))})")
        self.send_text(chat_id, "\n".join(lines))
        # Acknowledge only after successful delivery, per user database.
        for item in items[:30]:
            try:
                acknowledge_friend_reminder(int(item["id"]))
            except Exception:
                LOGGER.exception("Falha ao marcar lembrete %s", item.get("id"))

    def _send_due_reminders(self, force: bool = False, chat_id: int | None = None, user_id: int | None = None) -> None:
        from .auth import get_user_by_telegram, list_telegram_links, user_db_path
        from .database import database_path_context
        try:
            if force and chat_id is not None and user_id is not None:
                user = get_user_by_telegram(user_id)
                if user:
                    with database_path_context(user_db_path(user)):
                        self._send_reminders_for_user(user_id, chat_id, force=True)
                return
            for user in list_telegram_links():
                telegram_id = int(user["telegram_user_id"])
                with database_path_context(user_db_path(user)):
                    try:
                        self._send_reminders_for_user(telegram_id, telegram_id, force=False)
                    except Exception:
                        LOGGER.exception("Falha ao enviar lembretes para usuário %s", user.get("id"))
        except Exception as exc:
            LOGGER.exception("Falha ao consultar lembretes Telegram (%s)", type(exc).__name__)
            if force and chat_id is not None:
                self.send_text(chat_id, "Não consegui consultar os lembretes agora. Tente novamente em instantes.")

