"""Guards against the 1.8.0 layout bug: a long label in a two-column form wraps and misaligns fields."""
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_two_column_form_labels_fit_on_one_line():
    page = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    too_long = []
    # Labels that share a row (no span-2 / check-label) must stay short enough for one line.
    for match in re.finditer(r'<label(?![^>]*(?:span-2|check-label))[^>]*>([^<]{1,200})<(?:select|input|textarea|span)', page):
        text = html.unescape(match.group(1)).strip()
        if len(text) > 32:
            too_long.append(text)
    assert not too_long, f"Rótulos longos demais para formulários em duas colunas: {too_long}"


def test_sidebar_can_scroll_on_short_screens():
    css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
    assert re.search(r"\.sidebar\{[^}]*overflow-y:auto", css)
