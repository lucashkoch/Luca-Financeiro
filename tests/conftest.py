"""Shared test helpers.

`freeze_today` makes the application see a fixed calendar date. Tests that use fixed
dates such as "2026-11-23" must freeze the date, otherwise they silently start failing
once the real calendar passes those dates.
"""
from datetime import date, datetime

import pytest

APP_MODULES = ("app.main", "app.finance", "app.assistant", "app.telegram_bot", "app.auth")


def fake_date_types(fixed: date):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return cls(fixed.year, fixed.month, fixed.day)

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            real = datetime.now(tz)
            return cls.combine(fixed, real.timetz() if tz else real.time())

    return FakeDate, FakeDatetime


def patch_today(monkeypatch, fixed: date, extra_modules=()):
    import importlib

    fake_date, fake_datetime = fake_date_types(fixed)
    for name in (*APP_MODULES, *extra_modules):
        module = importlib.import_module(name) if isinstance(name, str) else name
        current_date, current_datetime = getattr(module, "date", None), getattr(module, "datetime", None)
        # Also replace an earlier fake, so a test's own freeze wins over a broader one.
        if isinstance(current_date, type) and issubclass(current_date, date) and not issubclass(current_date, datetime):
            monkeypatch.setattr(module, "date", fake_date)
        if isinstance(current_datetime, type) and issubclass(current_datetime, datetime):
            monkeypatch.setattr(module, "datetime", fake_datetime)
    return fake_date


@pytest.fixture
def freeze_today(monkeypatch, request):
    """Usage: freeze_today("2026-11-19"). Freezes the app and the calling test module."""
    def freeze(fixed):
        fixed = date.fromisoformat(fixed) if isinstance(fixed, str) else fixed
        return patch_today(monkeypatch, fixed, extra_modules=(request.module,))
    return freeze
