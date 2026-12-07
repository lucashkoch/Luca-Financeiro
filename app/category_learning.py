from __future__ import annotations

import re
import sqlite3
from collections import Counter
from typing import Any

from .assistant import normalize_text

# Words that describe the channel or the financial action rather than the merchant.
# Removing them lets "iFood" and "iFood delivery" share the same personal history.
_GENERIC_MERCHANT_WORDS = {
    "a", "as", "ao", "aos", "com", "da", "das", "de", "do", "dos", "em", "na", "nas", "no", "nos",
    "por", "pra", "para", "pelo", "pela", "um", "uma", "uns", "umas", "e",
    "compra", "compras", "despesa", "gasto", "gastei", "paguei", "pagamento", "pagamentos",
    "cartao", "credito", "debito", "pix", "dinheiro", "boleto", "transferencia",
    "delivery", "entrega", "pedido", "pedidos", "aplicativo", "app", "online", "site",
    "ltda", "me", "mei", "br", "brasil", "comercio", "comercial", "servico", "servicos",
}


def merchant_key(description: str | None) -> str:
    """Return a conservative merchant key for matching similar transaction descriptions."""
    value = normalize_text(str(description or ""))
    value = re.sub(r"\s*\(\s*\d{1,3}\s*/\s*\d{1,3}\s*\)\s*$", "", value)
    tokens = re.findall(r"[a-z0-9]+", value)
    meaningful = [token for token in tokens if token not in _GENERIC_MERCHANT_WORDS]
    # Keep the original tokens if every token was a generic term; this avoids
    # accidentally treating unrelated generic descriptions as the same merchant.
    if not meaningful:
        meaningful = tokens
    return " ".join(meaningful[:10])[:120]


def explicit_category_requested(conn: sqlite3.Connection, text: str) -> bool:
    """Only protect a category when the user explicitly labels it as a category."""
    normalized = normalize_text(text)
    categories = conn.execute("SELECT name FROM categories WHERE active=1 ORDER BY length(name) DESC").fetchall()
    for row in categories:
        name = normalize_text(str(row["name"]))
        if not name:
            continue
        if re.search(rf"\b(?:categoria|classifique como|classificar como|na categoria)\s*[:\-]?\s*{re.escape(name)}\b", normalized):
            return True
    return False


def suggest_category_from_history(
    conn: sqlite3.Connection,
    description: str,
    *,
    kind: str = "expense",
) -> dict[str, Any] | None:
    """Suggest a category from this profile's own corrections and transaction history.

    Explicit preferences always win. Otherwise, only an exact normalized merchant
    match from historical transactions is considered; ambiguous category histories
    deliberately return no suggestion.
    """
    key = merchant_key(description)
    if len(key) < 2 or kind not in {"expense", "income"}:
        return None

    preference = conn.execute(
        "SELECT category FROM merchant_category_preferences WHERE merchant_key=?",
        (key,),
    ).fetchone()
    if preference:
        category = str(preference["category"])
        active = conn.execute("SELECT 1 FROM categories WHERE name=? COLLATE NOCASE AND active=1", (category,)).fetchone()
        if active:
            return {"category": category, "source": "preference", "sample_count": 1}

    rows = conn.execute(
        """SELECT description,category FROM transactions
           WHERE kind=? AND is_opening_balance=0
             AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=transactions.id)
           ORDER BY occurred_at DESC,id DESC LIMIT 3000""",
        (kind,),
    ).fetchall()
    categories: list[str] = []
    for row in rows:
        if merchant_key(row["description"]) != key:
            continue
        category = str(row["category"] or "Outros").strip()
        if not category or normalize_text(category) == "outros":
            continue
        categories.append(category)

    if not categories:
        return None

    counts = Counter(categories)
    winner, winning_count = counts.most_common(1)[0]
    if len(counts) > 1:
        # Require a stable majority when the same merchant has been categorized
        # in multiple ways. A tie or a weak majority is left for the user to review.
        if winning_count < 2 or winning_count / len(categories) < 0.75:
            return None

    active = conn.execute("SELECT 1 FROM categories WHERE name=? COLLATE NOCASE AND active=1", (winner,)).fetchone()
    if not active:
        return None
    return {"category": winner, "source": "history", "sample_count": len(categories)}


def save_category_preference(conn: sqlite3.Connection, description: str, category: str) -> bool:
    """Persist a deliberate user correction for the normalized merchant."""
    key = merchant_key(description)
    category = str(category or "").strip()
    if len(key) < 2 or len(category) < 2 or normalize_text(category) == "outros":
        return False
    active = conn.execute("SELECT 1 FROM categories WHERE name=? COLLATE NOCASE AND active=1", (category,)).fetchone()
    if not active:
        return False
    conn.execute(
        """INSERT INTO merchant_category_preferences(merchant_key,example_description,category,updated_at)
           VALUES(?,?,?,CURRENT_TIMESTAMP)
           ON CONFLICT(merchant_key) DO UPDATE SET
             example_description=excluded.example_description,
             category=excluded.category,
             updated_at=CURRENT_TIMESTAMP""",
        (key, str(description)[:160], category),
    )
    return True
