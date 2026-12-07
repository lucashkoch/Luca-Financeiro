from __future__ import annotations

import logging
import os
import socket
import sys
import threading
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent


def _already_running(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/health", timeout=1.5) as response:
            return response.status == 200
    except (URLError, TimeoutError, OSError):
        # A port may be occupied by another application. Check the socket separately
        # so this service never starts a second server on the same port.
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            return False


def main() -> int:
    os.chdir(ROOT)
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:
        pass
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    handler = RotatingFileHandler(logs / "luca-service.log", maxBytes=5 * 1024 * 1024, backupCount=4, encoding="utf-8")
    handlers: list[logging.Handler] = [handler]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    port = 8000
    if _already_running(port):
        logging.info("Luca já está em execução na porta %s. Nova instância não iniciada.", port)
        if os.getenv("LUCA_OPEN_BROWSER", "0") == "1":
            webbrowser.open(f"http://127.0.0.1:{port}")
        return 0

    # Prepare the optional audio stack before importing the API. This runs for
    # iniciar.bat, iniciar_servico.bat and the Windows scheduled task alike.
    # Audio installation is best-effort: a network/package outage must not keep
    # the financial panel and text-based Telegram bot offline.
    try:
        from app.audio_setup import ensure_audio_dependencies

        if not ensure_audio_dependencies(logger=logging.getLogger("luca.audio_setup")):
            logging.warning(
                "Luca seguirá sem transcrição de áudio nesta inicialização. "
                "O painel e as mensagens de texto continuam disponíveis."
            )
    except Exception:
        logging.exception("Não foi possível verificar automaticamente o suporte de áudio; iniciando sem áudio.")

    try:
        import uvicorn
        if os.getenv("LUCA_OPEN_BROWSER", "0") == "1":
            threading.Timer(2.0, webbrowser.open, args=(f"http://127.0.0.1:{port}",)).start()
        logging.info("Iniciando Luca em http://127.0.0.1:%s", port)
        uvicorn.run("app.main:app", host="127.0.0.1", port=port, log_config=None, access_log=False, log_level="info")
    except Exception:
        logging.exception("Não foi possível iniciar o serviço Luca.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
