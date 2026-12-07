"""Automatic installation and validation of Luca's optional local audio stack.

The base application can start without audio support. When the audio packages are
missing or incompatible, the service attempts to install the constrained set once
at startup. A failed optional installation is logged but does not prevent text,
finance, or Telegram features from starting.
"""
from __future__ import annotations

import argparse
import importlib
import logging
import os
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
AUDIO_REQUIREMENTS = ROOT / "requirements-audio.txt"
LOGGER = logging.getLogger("luca.audio_setup")
INSTALL_TIMEOUT_SECONDS = 600


def _major_version(value: str | None) -> int | None:
    if not value:
        return None
    match = re.match(r"\s*(\d+)", str(value))
    return int(match.group(1)) if match else None


def inspect_audio_support() -> dict[str, Any]:
    """Check installed distributions, native imports, and known PyAV compatibility."""
    result: dict[str, Any] = {
        "ready": False,
        "faster_whisper": None,
        "ctranslate2": None,
        "av": None,
        "reason": None,
        "import_error": None,
    }

    for distribution, key in (
        ("faster-whisper", "faster_whisper"),
        ("ctranslate2", "ctranslate2"),
        ("av", "av"),
    ):
        try:
            result[key] = metadata.version(distribution)
        except metadata.PackageNotFoundError:
            result["reason"] = f"Pacote ausente: {distribution}"
            return result
        except Exception as exc:  # pragma: no cover - unusual broken metadata
            result["reason"] = f"Não foi possível consultar {distribution}: {type(exc).__name__}: {exc}"
            return result

    av_major = _major_version(result["av"])
    if av_major is None or av_major < 11 or av_major >= 19:
        result["reason"] = f"Versão do PyAV incompatível: {result['av']} (requerida >=11 e <19)"
        return result

    try:
        importlib.import_module("faster_whisper")
        importlib.import_module("ctranslate2")
        importlib.import_module("av")
    except Exception as exc:
        result["reason"] = "Falha ao importar dependência de áudio"
        result["import_error"] = f"{type(exc).__name__}: {str(exc)[:500]}"
        return result

    result["ready"] = True
    result["reason"] = "Dependências instaladas e compatíveis"
    return result


def whisper_model_is_cached(model_name: str | None = None) -> bool:
    """Return whether the configured model already exists in the Hugging Face cache.

    The model is deliberately not downloaded during startup: its first download can
    be large and should happen only when the user sends the first voice message.
    """
    model = (model_name or os.getenv("WHISPER_MODEL", "medium")).strip() or "medium"
    local_model = Path(model).expanduser()
    if local_model.exists():
        return True

    explicit_cache = os.getenv("HUGGINGFACE_HUB_CACHE") or os.getenv("HF_HUB_CACHE")
    if explicit_cache:
        cache_root = Path(explicit_cache).expanduser()
    elif os.getenv("HF_HOME"):
        cache_root = Path(os.environ["HF_HOME"]).expanduser() / "hub"
    else:
        cache_root = Path.home() / ".cache" / "huggingface" / "hub"

    repo_id = model if "/" in model else f"Systran/faster-whisper-{model}"
    cache_name = "models--" + repo_id.replace("/", "--")
    snapshots = cache_root / cache_name / "snapshots"
    try:
        return snapshots.is_dir() and any(path.is_dir() for path in snapshots.iterdir())
    except OSError:
        return False


def ensure_audio_dependencies(
    *,
    strict: bool = False,
    python_executable: str | None = None,
    requirements_file: Path | None = None,
    checker: Callable[[], dict[str, Any]] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    logger: logging.Logger | None = None,
) -> bool:
    """Ensure audio dependencies exist; return False without blocking the base app.

    ``strict=True`` is used by the manual repair script and yields a non-zero CLI
    result. The server uses the default non-strict mode so a network/package outage
    does not keep the financial panel and text bot offline.
    """
    log = logger or LOGGER
    check = checker or inspect_audio_support
    run = runner or subprocess.run
    python = python_executable or sys.executable
    requirements = requirements_file or AUDIO_REQUIREMENTS

    status = check()
    if status.get("ready"):
        log.info(
            "Suporte de áudio pronto (faster-whisper %s; CTranslate2 %s; PyAV %s).",
            status.get("faster_whisper"), status.get("ctranslate2"), status.get("av"),
        )
        model = os.getenv("WHISPER_MODEL", "medium")
        if whisper_model_is_cached(model):
            log.info("Modelo Whisper '%s' já está no cache local.", model)
        else:
            log.info(
                "Modelo Whisper '%s' ainda não está em cache; será baixado automaticamente no primeiro áudio.",
                model,
            )
        return True

    log.warning("Suporte de áudio ausente ou incompatível: %s", status.get("reason") or "motivo não identificado")
    if status.get("import_error"):
        log.warning("Detalhe da importação: %s", status["import_error"])

    if not requirements.is_file():
        log.error("Arquivo de dependências de áudio não encontrado: %s", requirements)
        return False

    command = [
        python,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "-r",
        str(requirements),
    ]
    log.info("Instalando/corrigindo suporte de áudio no ambiente Python atual...")
    try:
        completed = run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=INSTALL_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        log.error("A instalação do áudio excedeu %s segundos.", INSTALL_TIMEOUT_SECONDS)
        return False
    except OSError as exc:
        log.exception("Não foi possível executar pip para preparar o áudio: %s", exc)
        return False

    output = "\n".join((completed.stdout or "", completed.stderr or "")).strip()
    if output:
        for line in output.splitlines()[-35:]:
            log.info("[pip áudio] %s", line[:800])

    # Check the actual runtime imports again; a successful pip exit code alone is
    # not enough when native wheels/DLLs fail to load on Windows.
    final_status = check()
    if completed.returncode == 0 and final_status.get("ready"):
        log.info(
            "Suporte de áudio preparado com sucesso (faster-whisper %s; CTranslate2 %s; PyAV %s).",
            final_status.get("faster_whisper"), final_status.get("ctranslate2"), final_status.get("av"),
        )
        model = os.getenv("WHISPER_MODEL", "medium")
        if whisper_model_is_cached(model):
            log.info("Modelo Whisper '%s' já está no cache local.", model)
        else:
            log.info("Modelo Whisper '%s' será baixado automaticamente no primeiro áudio.", model)
        return True

    log.error(
        "Não foi possível preparar o suporte de áudio (pip exit=%s; estado=%s). "
        "O Luca continuará iniciando sem transcrição de áudio; o painel e mensagens de texto continuam disponíveis.",
        completed.returncode,
        final_status.get("reason") or final_status.get("import_error") or "dependências ainda indisponíveis",
    )
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verifica e prepara o suporte de áudio do Luca.")
    parser.add_argument("--strict", action="store_true", help="Retorna erro se o áudio não ficar pronto.")
    parser.add_argument("--check", action="store_true", help="Somente verifica; não instala dependências.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.check:
        status = inspect_audio_support()
        print(f"Suporte de áudio: {'OK' if status.get('ready') else 'INDISPONÍVEL'}")
        for key in ("faster_whisper", "ctranslate2", "av", "reason", "import_error"):
            if status.get(key):
                print(f"{key}: {status[key]}")
        model = os.getenv("WHISPER_MODEL", "medium")
        print(f"Modelo '{model}' em cache: {'sim' if whisper_model_is_cached(model) else 'não (baixa no primeiro áudio)'}")
        return 0 if status.get("ready") else 1

    ready = ensure_audio_dependencies(strict=args.strict)
    return 0 if ready or not args.strict else 1


if __name__ == "__main__":
    raise SystemExit(main())
