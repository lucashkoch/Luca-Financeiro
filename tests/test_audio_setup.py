from __future__ import annotations

import logging
import subprocess
import sys
import types
from pathlib import Path

from app import audio_setup


def test_audio_setup_skips_pip_when_dependencies_are_ready(monkeypatch, tmp_path):
    checked = {
        "ready": True,
        "faster_whisper": "1.2.1",
        "ctranslate2": "4.6.0",
        "av": "18.0.0",
        "reason": "Dependências instaladas e compatíveis",
    }
    calls = []
    monkeypatch.setattr(audio_setup, "whisper_model_is_cached", lambda _model: True)

    ready = audio_setup.ensure_audio_dependencies(
        checker=lambda: checked,
        runner=lambda *args, **kwargs: calls.append((args, kwargs)),
        requirements_file=tmp_path / "requirements-audio.txt",
        logger=logging.getLogger("test.audio"),
    )

    assert ready is True
    assert calls == []


def test_audio_setup_installs_missing_or_incompatible_dependencies(monkeypatch, tmp_path):
    requirements = tmp_path / "requirements-audio.txt"
    requirements.write_text("faster-whisper>=1.1,<2\nav>=11,<19\n", encoding="utf-8")
    states = iter([
        {"ready": False, "reason": "Versão do PyAV incompatível: 19.0.0"},
        {"ready": True, "faster_whisper": "1.2.1", "ctranslate2": "4.6.0", "av": "18.0.0"},
    ])
    commands = []
    monkeypatch.setattr(audio_setup, "whisper_model_is_cached", lambda _model: False)

    def runner(command, **kwargs):
        commands.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout="Successfully installed av-18.0.0", stderr="")

    ready = audio_setup.ensure_audio_dependencies(
        checker=lambda: next(states),
        runner=runner,
        python_executable="C:/Luca/.venv/Scripts/python.exe",
        requirements_file=requirements,
        logger=logging.getLogger("test.audio"),
    )

    assert ready is True
    assert len(commands) == 1
    command, kwargs = commands[0]
    assert command[:4] == ["C:/Luca/.venv/Scripts/python.exe", "-m", "pip", "install"]
    assert "-r" in command and str(requirements) in command
    assert kwargs["timeout"] == audio_setup.INSTALL_TIMEOUT_SECONDS


def test_audio_setup_failure_does_not_prevent_base_app_start(tmp_path):
    requirements = tmp_path / "requirements-audio.txt"
    requirements.write_text("faster-whisper>=1.1,<2\nav>=11,<19\n", encoding="utf-8")
    bad_state = {"ready": False, "reason": "PyAV ausente"}

    def runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="network unavailable")

    ready = audio_setup.ensure_audio_dependencies(
        checker=lambda: bad_state,
        runner=runner,
        requirements_file=requirements,
        logger=logging.getLogger("test.audio"),
    )
    assert ready is False


def test_audio_setup_returns_false_when_requirements_file_is_missing(tmp_path):
    ready = audio_setup.ensure_audio_dependencies(
        checker=lambda: {"ready": False, "reason": "faster-whisper ausente"},
        runner=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("pip should not run")),
        requirements_file=tmp_path / "not-found.txt",
        logger=logging.getLogger("test.audio"),
    )
    assert ready is False


def test_audio_setup_handles_pip_timeout(tmp_path):
    requirements = tmp_path / "requirements-audio.txt"
    requirements.write_text("faster-whisper>=1.1,<2\nav>=11,<19\n", encoding="utf-8")

    def runner(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    ready = audio_setup.ensure_audio_dependencies(
        checker=lambda: {"ready": False, "reason": "pacote ausente"},
        runner=runner,
        requirements_file=requirements,
        logger=logging.getLogger("test.audio"),
    )
    assert ready is False


def test_whisper_model_cache_detection_for_default_model(monkeypatch, tmp_path):
    cache = tmp_path / "hf-cache"
    snapshot = cache / "models--Systran--faster-whisper-medium" / "snapshots" / "abc123"
    snapshot.mkdir(parents=True)
    (snapshot / "model.bin").write_bytes(b"model")
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.delenv("HUGGINGFACE_HUB_CACHE", raising=False)
    monkeypatch.delenv("HF_HOME", raising=False)

    assert audio_setup.whisper_model_is_cached("medium") is True
    assert audio_setup.whisper_model_is_cached("large-v3") is False


def test_service_runs_audio_setup_before_starting_uvicorn(monkeypatch, tmp_path):
    from app import service

    monkeypatch.setattr(service, "ROOT", tmp_path)
    monkeypatch.setattr(service, "_already_running", lambda _port: False)
    monkeypatch.setenv("LUCA_OPEN_BROWSER", "0")
    called = []
    monkeypatch.setattr(audio_setup, "ensure_audio_dependencies", lambda **kwargs: called.append(kwargs) or False)

    fake_uvicorn = types.ModuleType("uvicorn")
    fake_uvicorn.run = lambda *args, **kwargs: None
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)

    assert service.main() == 0
    assert len(called) == 1
    assert "logger" in called[0]
