from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import unicodedata
import urllib.error
import wave
import urllib.request
from functools import lru_cache
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from pathlib import Path

from .finance import money

LOGGER = logging.getLogger("luca.assistant")

def _load_language_dictionary() -> dict[str, Any]:
    """Load the editable pt-BR language lexicon shipped with the application."""
    path = Path(__file__).with_name("financial_language_pt_br.json")
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if payload.get("locale") != "pt-BR" or not isinstance(payload.get("categories"), list):
            raise ValueError("Estrutura de dicionário inválida")
        return payload
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        LOGGER.exception("Não foi possível carregar o dicionário financeiro: %s", exc)
        return {"locale": "pt-BR", "categories": [], "intents": {}, "payment_methods": {}}


LANGUAGE_DICTIONARY = _load_language_dictionary()
CATEGORY_RULES = LANGUAGE_DICTIONARY.get("categories", [])
CATEGORY_KEYWORDS = {
    item["name"]: list(item.get("phrases", [])) + list(item.get("keywords", []))
    for item in CATEGORY_RULES if item.get("name")
}
INTENT_KEYWORDS = LANGUAGE_DICTIONARY.get("intents", {})
PAYMENT_SYNONYMS = LANGUAGE_DICTIONARY.get("payment_methods", {})

PAYMENT_LABELS = {
    "debit": "Débito", "credit": "Crédito", "pix": "PIX", "cash": "Dinheiro",
    "boleto": "Boleto", "transfer": "Transferência", "other": "Não informado",
}
ACCOUNT_STOPWORDS = {"conta", "banco", "bancaria", "bancario", "corrente", "poupanca", "cartao", "de", "da", "do", "das", "dos", "a", "o", "e"}


class AudioTranscriptionUnavailable(RuntimeError):
    """The optional faster-whisper package is not installed in this interpreter."""


class AudioTranscriptionError(RuntimeError):
    """Audio transcription failed for a reason other than a missing package."""


_PT_SMALL_NUMBERS = {
    "zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3,
    "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9,
    "dez": 10, "onze": 11, "doze": 12, "treze": 13, "quatorze": 14,
    "catorze": 14, "quinze": 15, "dezesseis": 16, "dezassete": 17,
    "dezessete": 17, "dezoito": 18, "dezenove": 19,
}
_PT_TENS = {
    "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50,
    "sessenta": 60, "setenta": 70, "oitenta": 80, "noventa": 90,
}
_PT_HUNDREDS = {
    "cem": 100, "cento": 100, "duzentos": 200, "duzentas": 200,
    "trezentos": 300, "trezentas": 300, "quatrocentos": 400,
    "quatrocentas": 400, "quinhentos": 500, "quinhentas": 500,
    "seiscentos": 600, "seiscentas": 600, "setecentos": 700,
    "setecentas": 700, "oitocentos": 800, "oitocentas": 800,
    "novecentos": 900, "novecentas": 900,
}
_PT_NUMBER_WORDS = set(_PT_SMALL_NUMBERS) | set(_PT_TENS) | set(_PT_HUNDREDS) | {
    "e", "mil", "milhao", "milhoes", "milhao", "milhoes"
}


def _parse_portuguese_number_words(value: str) -> int | None:
    """Convert a Portuguese cardinal number (e.g. 'dois mil e cem') to int."""
    words = normalize_text(value).split()
    if not words or any(word not in _PT_NUMBER_WORDS for word in words):
        return None
    total = 0
    group = 0
    for word in words:
        if word == "e":
            continue
        if word in _PT_SMALL_NUMBERS:
            group += _PT_SMALL_NUMBERS[word]
        elif word in _PT_TENS:
            group += _PT_TENS[word]
        elif word in _PT_HUNDREDS:
            group += _PT_HUNDREDS[word]
        elif word == "mil":
            total += max(group, 1) * 1000
            group = 0
        elif word in {"milhao", "milhoes"}:
            total += max(group, 1) * 1_000_000
            group = 0
    result = total + group
    return result if result > 0 else None


def _extract_spoken_amount(text: str) -> tuple[Decimal | None, str | None]:
    """Recognize written-out BRL amounts and return the exact source phrase."""
    words_pattern = r"(?:zero|um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez|onze|doze|treze|quatorze|catorze|quinze|dezesseis|dezassete|dezessete|dezoito|dezenove|vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa|cem|cento|duzentos|duzentas|trezentos|trezentas|quatrocentos|quatrocentas|quinhentos|quinhentas|seiscentos|seiscentas|setecentos|setecentas|oitocentos|oitocentas|novecentos|novecentas|mil|milhao|milhoes|e)"
    token = rf"(?:{words_pattern})"
    patterns = [
        # Explicit currency marker: 'R$ cento e vinte' or 'cento e vinte reais'.
        rf"(?i)(?<!\w)(?:r\$\s*)?(?P<number>{token}(?:\s+{token}){{0,11}})\s+(?:reais?|contos?|pilas)(?!\w)",
        # Short colloquial form without 'reais', only after a financial action.
        rf"(?i)\b(?:gastei|paguei|comprei|recebi|depositei|ganhei|transferi|coloquei|adicionei|custou|desembolsei|entrou|caiu)\s+(?:r\$\s*)?(?P<number>{token}(?:\s+{token}){{0,11}})(?=\s+(?:na|no|em|pela|pelo|via|por|para|pra|de|do|da|ontem|hoje|anteontem|amanha)\b|[,.!?]|$)",
    ]
    normalized = normalize_text(text)
    for pattern_index, pattern in enumerate(patterns):
        match = re.search(pattern, normalized)
        if not match:
            continue
        number = _parse_portuguese_number_words(match.group("number"))
        if number is None:
            continue
        # Keep source offsets aligned by locating the normalized phrase in the
        # original text using an accent-insensitive character map.
        if pattern_index == 0:
            source_start, source_end = match.start(), match.end()
        else:
            source_start, source_end = match.start("number"), match.end("number")
        original_start = _find_normalized_span(text, normalized, source_start)
        original_end = _find_normalized_span(text, normalized, source_end)
        raw = text[original_start:original_end].strip() if original_start is not None and original_end is not None else match.group("number")
        amount = Decimal(number)
        if original_end is not None:
            amount, raw = _append_spoken_centavos(amount, raw, text, original_end)
        return amount, raw
    return None, None

def _append_spoken_centavos(amount: Decimal, raw: str, text: str, end: int) -> tuple[Decimal, str]:
    """Attach a separately spoken centavos fragment to a numeric/worded real amount."""
    tail = text[end:]
    cents_match = re.match(
        r"(?i)\s*(?:,\s*|e\s+)(?:de\s+)?([\wÀ-ÿ ]{1,40}?)\s+centavos\b",
        tail,
    )
    if not cents_match:
        return amount, raw
    cents_text = cents_match.group(1).strip()
    cents_value = _parse_portuguese_number_words(cents_text)
    if cents_value is None and cents_text.isdigit():
        cents_value = int(cents_text)
    if cents_value is None or not 0 <= cents_value <= 99:
        return amount, raw
    return amount + Decimal(cents_value) / Decimal(100), raw + tail[:cents_match.end()]


def _find_normalized_span(original: str, normalized: str, offset: int) -> int | None:
    """Map an offset in accent-folded text back to its original string offset."""
    if offset < 0:
        return None
    count = 0
    for index, char in enumerate(original):
        if count == offset:
            return index
        folded = normalize_text(char)
        count += len(folded)
        if count == offset:
            return index + 1
    return len(original) if offset == len(normalized) else None


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value).casefold())
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def parse_brl(raw: str) -> Decimal | None:
    value = raw.strip().casefold().replace("r$", "").replace("reais", "").replace("real", "").strip()
    value = re.sub(r"\s+", "", value)
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
        value = value.replace(".", "")
    try:
        amount = Decimal(value)
        return amount if amount > 0 else None
    except Exception:
        return None


def _extract_amount(text: str) -> tuple[Decimal | None, str | None]:
    # Prefer explicit currency and currency-word forms so dates, installment counts,
    # and unrelated numbers are not mistaken for the monetary amount.
    patterns = [
        r"(?i)\br\$\s*((?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?)(?![\w/])",
        r"(?i)(?<![\w/])((?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?)\s*(?:reais?|rs\.?|contos?|pilas)(?!\w)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            raw = match.group(0).strip()
            amount = parse_brl(match.group(1))
            if amount is not None:
                return _append_spoken_centavos(amount, raw, text, match.end())

    compact = re.search(r"(?i)(?<!\w)(?:r\$\s*)?(\d+(?:[.,]\d+)?)\s*(k|mil|mi|milh(?:ão|ao|ões|oes))(?!\w)", text)
    if compact:
        try:
            base_text = compact.group(1)
            base = Decimal(base_text.replace(",", ".") if "," in base_text else base_text)
            suffix = compact.group(2).casefold()
            multiplier = Decimal("1000000") if suffix == "mi" or suffix.startswith("milh") else Decimal("1000")
            amount = base * multiplier
            if amount > 0:
                return amount, compact.group(0).strip()
        except Exception:
            pass

    spoken_amount, spoken_raw = _extract_spoken_amount(text)
    if spoken_amount is not None:
        return spoken_amount, spoken_raw

    # In phrases like "comprei 2 camisetas por 120", the quantity is not the
    # transaction amount. Prefer a number explicitly introduced by "por".
    preferred_bare = re.search(
        r"(?i)\b(?:por|no\s+valor\s+de|valor\s+de|custou)\s*(?:r\$\s*)?((?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?)(?![\w/x/])",
        text,
    )
    if preferred_bare:
        amount = parse_brl(preferred_bare.group(1))
        if amount is not None:
            return amount, preferred_bare.group(1)

    # Bare numbers are accepted, but numeric fragments inside dates and 3x
    # installment notation are deliberately excluded.
    pattern = r"(?<![\w/])(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?(?![\w/x/])"
    for match in re.finditer(pattern, text):
        raw = match.group(0)
        amount = parse_brl(raw)
        if amount is not None:
            return amount, raw
    return None, None


def _account_matches(text: str, accounts: list[dict[str, Any]]) -> list[tuple[int, int, dict[str, Any]]]:
    """Return accounts mentioned in the text as (position, score, account).

    Besides exact names, allow natural aliases such as "conta mãe" for a
    registered account named "Conta da mãe". Generic banking words are ignored.
    """
    normalized = normalize_text(text)
    matches: list[tuple[int, int, dict[str, Any]]] = []
    for account in accounts:
        name = normalize_text(account["name"])
        if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", normalized):
            matches.append((normalized.find(name), 100 + len(name), account))
            continue
        tokens = [token for token in re.findall(r"[a-z0-9]+", name) if token not in ACCOUNT_STOPWORDS]
        if not tokens:
            continue
        positions = [normalized.find(token) for token in tokens]
        if all(position >= 0 for position in positions):
            # A person mention ("paguei para minha mãe") must not be mistaken
            # for the financial account "Conta da mãe". Shortened aliases for
            # generic account names require nearby account context.
            generic_account_name = any(term in name.split() for term in {"conta", "banco", "poupanca", "carteira"})
            person_alias = tokens[0] in {"mae", "pai", "irma", "irmao", "avo", "avo", "esposa", "marido"}
            if generic_account_name and person_alias and len(tokens) == 1:
                position = positions[0]
                context = normalized[max(0, position - 28):position]
                if not any(term in context.split() for term in {"conta", "banco", "poupanca", "carteira"}):
                    continue
            matches.append((min(positions), 50 + len(tokens) * 10 + sum(map(len, tokens)), account))
    matches.sort(key=lambda item: (item[0], -item[1]))
    unique: list[tuple[int, int, dict[str, Any]]] = []
    seen: set[int] = set()
    for item in matches:
        if item[2]["id"] not in seen:
            unique.append(item)
            seen.add(item[2]["id"])
    return unique


_ORIGIN_MARKERS = {"da", "do", "de", "desde", "dos", "das"}
_DESTINATION_MARKERS = {"para", "pra", "pro", "pras", "pros", "na", "no", "nas", "nos", "ao", "aos"}
_ROLE_FILLERS = {"conta", "minha", "meu", "minhas", "meus", "banco", "a", "o", "as", "os", "sua", "seu"}


def _transfer_role(normalized_text: str, position: int) -> str | None:
    """Classify an account mention as origin ("da Caixa") or destination ("pra Revolut")."""
    for word in reversed(normalized_text[:max(0, position)].split()[-4:]):
        if word in _ROLE_FILLERS:
            continue
        if word in _ORIGIN_MARKERS:
            return "from"
        if word in _DESTINATION_MARKERS:
            return "to"
        return None
    return None


def _order_transfer_accounts(
    normalized_text: str, matches: list[tuple[int, int, dict[str, Any]]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Pick origin and destination from prepositions, falling back to mention order."""
    first, second = matches[0], matches[1]
    role_first = _transfer_role(normalized_text, first[0])
    role_second = _transfer_role(normalized_text, second[0])
    if role_first == "to" and role_second != "to":
        return second[2], first[2]
    if role_second == "from" and role_first != "from":
        return second[2], first[2]
    return first[2], second[2]


def _contains_term(normalized_text: str, term: str) -> bool:
    """Match a complete phrase with safe Brazilian Portuguese plural variants."""
    normalized_term = normalize_text(term).strip()
    if not normalized_term:
        return False
    variants = {normalized_term}
    words = normalized_term.split()
    last = words[-1]
    plural_forms: set[str] = set()
    if last.endswith(("a", "e", "i", "o", "u")):
        plural_forms.add(last + "s")
    elif last.endswith("m"):
        plural_forms.add(last[:-1] + "ns")
    elif last.endswith(("r", "z")):
        plural_forms.add(last + "es")
    elif last.endswith("ao"):
        plural_forms.update({last[:-2] + "oes", last[:-2] + "aos", last[:-2] + "aes"})
    elif last.endswith("l"):
        plural_forms.add(last[:-1] + "is")
    for plural in plural_forms:
        variants.add(" ".join(words[:-1] + [plural]))
    for candidate in variants:
        # Hyphenated compounds and ordinary word-separated compounds are equivalent.
        phrase_pattern = r"[\s\-]+".join(re.escape(part) for part in candidate.split())
        if re.search(rf"(?<!\w){phrase_pattern}(?!\w)", normalized_text):
            return True
    return False


def _has_any_term(normalized_text: str, terms: list[str] | tuple[str, ...]) -> bool:
    return any(_contains_term(normalized_text, term) for term in terms)


def _detect_payment(text: str) -> str | None:
    normalized = normalize_text(text)
    # More explicit methods are evaluated before generic banking language.
    order = ("debit", "credit", "pix", "cash", "boleto", "transfer")
    for method in order:
        aliases = sorted(PAYMENT_SYNONYMS.get(method, []), key=len, reverse=True)
        if _has_any_term(normalized, aliases):
            return method
    return None


def _detect_kind(text: str) -> tuple[str, str]:
    normalized = normalize_text(text)
    # Explicit account-to-account movement takes precedence over income/expense.
    transfer_terms = list(INTENT_KEYWORDS.get("transfer", []))
    if _has_any_term(normalized, transfer_terms):
        return "transfer", "high"
    if re.search(r"\b(?:passei|movi|mandei|enviei)\b.*\b(?:da|do|de)\b.*\b(?:para|pra|pro)\b", normalized):
        return "transfer", "high"

    expense_action = _has_any_term(normalized, list(INTENT_KEYWORDS.get("expense", [])))
    income_action = _has_any_term(normalized, list(INTENT_KEYWORDS.get("income", [])))
    # A direct outflow verb wins if a sentence also mentions a received amount
    # as context (e.g. "paguei com o dinheiro que recebi").
    if expense_action:
        return "expense", "high"
    if income_action:
        return "income", "high"
    # Common colloquial constructions where no verb is used.
    if _has_any_term(normalized, ["deposito", "entrada", "receita", "estorno", "estornaram", "estornado",
                                  "cashback", "devolucao", "ressarcimento", "reembolso"]):
        return "income", "medium"
    return "expense", "medium"


def _detect_date(text: str) -> date:
    today = date.today()
    normalized = normalize_text(text)
    occurred = today
    if re.search(r"\banteontem\b", normalized):
        occurred -= timedelta(days=2)
    elif re.search(r"\bontem\b", normalized):
        occurred -= timedelta(days=1)
    elif re.search(r"\bamanha\b", normalized):
        occurred += timedelta(days=1)
    elif re.search(r"\b(?:semana passada|na semana passada)\b", normalized):
        occurred -= timedelta(days=7)
    elif re.search(r"\b(?:proxima semana|na proxima semana)\b", normalized):
        occurred += timedelta(days=7)
    elif re.search(r"\b(?:mes passado|no mes passado)\b", normalized):
        previous_month = today.month - 1 or 12
        previous_year = today.year if today.month > 1 else today.year - 1
        previous_day = min(today.day, [31, 29 if previous_year % 4 == 0 and (previous_year % 100 != 0 or previous_year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][previous_month - 1])
        occurred = date(previous_year, previous_month, previous_day)
    elif re.search(r"\bhoje\b", normalized):
        occurred = today
    weekdays = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
    weekday_match = re.search(
        r"\b(?:(proxima|passada|passado|ultimo|ultima|nesta|nesse)\s+)?"
        r"(segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:-feira)?"
        r"(?:\s+(proxima|passada|passado))?\b",
        normalized,
    )
    if weekday_match:
        qualifier_before, weekday_name, qualifier_after = weekday_match.groups()
        qualifier = qualifier_before or qualifier_after
        delta = weekdays[weekday_name] - today.weekday()
        if qualifier in {"proxima", "nesta", "nesse"}:
            delta = delta if delta > 0 else delta + 7
        elif qualifier in {"passada", "passado", "ultimo", "ultima"}:
            delta = delta if delta < 0 else delta - 7
        else:
            delta = delta if delta <= 0 else delta - 7
        occurred = today + timedelta(days=delta)
    date_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}))?\b", text)
    if date_match:
        day, month = int(date_match.group(1)), int(date_match.group(2))
        year = int(date_match.group(3) or today.year)
        try:
            occurred = date(year, month, day)
        except ValueError:
            pass
    else:
        month_names = {
            "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
            "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
        }
        written_date = re.search(r"\b(?:dia\s+)?(\d{1,2})\s+de\s+(janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)(?:\s+de\s+(\d{4}))?\b", normalized)
        if written_date:
            day = int(written_date.group(1))
            month = month_names[written_date.group(2)]
            year = int(written_date.group(3) or today.year)
            try:
                occurred = date(year, month, day)
            except ValueError:
                pass
        else:
            day_only = re.search(r"\bdia\s+(\d{1,2})\b", normalized)
            if day_only:
                try:
                    occurred = date(today.year, today.month, int(day_only.group(1)))
                except ValueError:
                    pass
    return occurred


def _clean_description(
    text: str,
    amount_raw: str | None,
    accounts_found: list[tuple[int, int, dict[str, Any]]],
    category: str,
) -> str:
    """Extract the human-readable purpose, not the entire spoken command.

    A labelled purpose ("motivo: tatuagem") is more reliable than trying to
    summarize the complete sentence, so it is preferred when present.
    """
    result = text.strip()
    reason_match = re.search(
        r"(?i)\b(?:motivo|descri[cç][aã]o|referente\s+a(?:o|a)?|observa[cç][aã]o)\b\s*[:\-]?\s*(.+)$",
        result,
    )
    if reason_match:
        result = reason_match.group(1).strip()
    else:
        # Remove the opening action while preserving the purchase/service name.
        result = re.sub(
            r"(?i)^\s*(?:(?:eu\s+)?(?:criar|crie|cadastre|cadastrar|programe|programar)\s+(?:uma\s+)?(?:despesa|receita|lan[cç]amento)\s+recorrente\s*(?:de\s+)?|(?:eu\s+)?(?:depositei|depositar|dep[oó]sito|deposito|recebi|ganhei|entrou|caiu|creditaram|gastei|gasto|paguei|pago|comprei|compr[eê]|desembolsei|adicionei|coloquei|colocar|transferi|transferir|mandei|enviei|passei|usei|vendi|descontaram|custou|me custou|foi pago|foi cobrado)\s+|(?:fiz\s+(?:um\s+)?(?:dep[oó]sito|transfer[eê]ncia|compra)\s+(?:de\s+)?))",
            "",
            result,
        )
        result = re.sub(r"(?i)^\s*(?:entrada|deposito|transferencia)\s+", "", result)

    # Remove dates, currency values and installment notation from the purpose.
    result = re.sub(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{4})?\b", " ", result)
    result = re.sub(
        r"(?i)\b(?:hoje|ontem|anteontem|amanh[aã]|agora|esta\s+manh[aã]|na\s+manh[aã]|de\s+manh[aã]|[àa]\s+tarde|[àa]\s+noite|de\s+madrugada|agora\s+pouco)\b",
        " ", result,
    )
    result = re.sub(r"(?i)\b(?:na|no|em)\s+(?:segunda|ter[cç]a|quarta|quinta|sexta|s[aá]bado|domingo)(?:-feira)?\b", " ", result)
    result = re.sub(r"(?i)\b(?:semana passada|na semana passada|pr[oó]xima semana|na pr[oó]xima semana|m[eê]s passado|no m[eê]s passado)\b", " ", result)
    result = re.sub(r"(?i)\b(?:no\s+)?dia\s+\d{1,2}\b(?!\s*(?:/|-|de\s+[a-z]))", " ", result)
    result = re.sub(r"(?i)\b(?:dia\s+)?\d{1,2}\s+de\s+(?:janeiro|fevereiro|mar[cç]o|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)(?:\s+de\s+\d{4})?\b", " ", result)
    result = re.sub(r"(?i)\b(?:às?|as)\s+\d{1,2}(?::\d{2})?\s*(?:h|horas?)?\b", " ", result)
    if amount_raw:
        result = re.sub(rf"(?i)(?<!\w){re.escape(amount_raw)}(?!\w)", " ", result, count=1)
    # A dated command may begin with the date ("20/07 Entrada Cabal 2400").
    # Remove the movement label after removing the leading date as well.
    result = re.sub(r"(?i)^\s*(?:entrada|deposito|transferencia)\s+", "", result)
    result = re.sub(r"(?i)\br\$\s*", " ", result)
    result = re.sub(r"(?i)\b\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?\s*(?:reais?|rs\.?)\b", " ", result)
    result = re.sub(r"(?i)\b(?:em\s*)?\d{1,2}\s*(?:x|vezes|parcelas?)\b", " ", result)
    result = re.sub(
        r"(?i)\b(?:em\s+)?(?:uma|duas|du[áa]s|tr[eê]s|quatro|cinco|seis|sete|oito|nove|dez|onze|doze)\s+(?:vezes|parcelas?)\b",
        " ", result,
    )

    # Remove complete account references before removing the account's name.
    # This handles "na conta da mãe" without leaving the orphan word "conta".
    for _, _, account in accounts_found:
        name = str(account.get("name") or "").strip()
        if not name:
            continue
        escaped = re.escape(name)
        result = re.sub(
            rf"(?i)\b(?:na|em|pela|pelo|no|do|da|de|para|pra|usando|utilizando)\s+(?:minha\s+)?conta(?:\s+banc[aá]ria)?\s+(?:(?:da|do|de)\s+)?{escaped}\b",
            " ",
            result,
        )
        result = re.sub(
            rf"(?i)\b(?:na|em|pela|pelo|no|do|da|de|para|pra|usando|utilizando)\s+{escaped}\b",
            " ",
            result,
        )
        result = re.sub(rf"(?i)\b(?:a|o|as|os)\s+{escaped}\b", " ", result)
        result = re.sub(rf"(?i)(?<!\w){escaped}(?!\w)", " ", result)

    # Common account aliases. Only remove the account phrase, not a person
    # mentioned in a purpose such as "presente para minha mãe".
    result = re.sub(r"(?i)\b(?:na|em)\s+(?:minha\s+)?conta\s+(?:(?:da|de)\s+)?m[aã]e\b", " ", result)
    result = re.sub(r"(?i)\b(?:na|em)\s+(?:minha\s+)?conta\s+(?:(?:do|de)\s+)?pai\b", " ", result)
    result = re.sub(r"(?i)\b(?:na|em)\s+(?:minha\s+)?conta\b", " ", result)

    # An action word can appear at the beginning, middle or end of a casual
    # sentence ("Hoje no Pix paguei ..."). It is command metadata, not purpose.
    result = re.sub(
        r"""(?ix)\b(?:paguei|pagamos|pagou|pagar|pago|gastei|gastamos|gastou|gastar|
        comprei|compramos|comprou|comprar|vendendo|vendeu|vender|depositei|depositamos|depositou|depositar|
        recebi|recebemos|recebeu|receber|ganhei|ganhamos|ganhou|ganhar|
        transferi|transferimos|transferiu|transferir|enviei|enviamos|enviou|enviar|
        mandei|mandamos|mandou|mandar|passei|passamos|passou|passar|
        usei|usamos|usou|usar|vendi|vendemos|vendeu|vender|
        descontaram|descontou|cobrou|cobraram|custou|custaram|
        entrou|entraram|caiu|ca[ií]ram|saiu|sa[ií]ram|
        adicionei|adicionamos|adicionou|coloquei|colocamos|colocou|
        foi|foi\s+pago|foi\s+cobrado)\b""",
        " ",
        result,
    )

    # Remove payment methods and conversational connective words.
    result = re.sub(
        r"(?i)\b(?:no|em|com)\s+(?:d[eé]bito|cr[eé]dito|dinheiro)\b|\bvia\s+pix\b|\bpor\s+pix\b|\bno\s+pix\b|\bpelo\s+pix\b|\b(?:no|em|com)\s+cart[aã]o(?:\s+de\s+(?:cr[eé]dito|d[eé]bito))?\b|\bcart[aã]o\s+de\s+(?:cr[eé]dito|d[eé]bito)\b",
        " ",
        result,
    )
    # Telegram users often send compact commands without prepositions:
    # "Lanche 8,00 Nubank crédito" or "Água 7 crédito alimentação".
    # Once the payment method has been identified, remove its standalone token
    # too; otherwise it leaks into the saved description (e.g. "Lanche crédito").
    detected_payment = _detect_payment(text)
    if detected_payment == "credit":
        result = re.sub(r"(?i)(?<!\w)cr[eé]dito(?!\w)", " ", result)
    elif detected_payment == "debit":
        result = re.sub(r"(?i)(?<!\w)d[eé]bito(?!\w)", " ", result)
    elif detected_payment == "pix":
        result = re.sub(r"(?i)(?<!\w)pix(?!\w)", " ", result)
    elif detected_payment == "cash":
        result = re.sub(r"(?i)(?<!\w)(?:dinheiro|esp[eé]cie)(?!\w)", " ", result)
    elif detected_payment == "boleto":
        result = re.sub(r"(?i)(?<!\w)boleto(?:\s+banc[aá]rio)?(?!\w)", " ", result)

    # If a category label was appended as metadata after a meaningful purpose,
    # keep the purpose and leave the category in its own field. If it is the only
    # descriptive word ("gastei 20 com alimentação"), preserve it.
    normalized_result = normalize_text(result).rstrip()
    normalized_category = normalize_text(category).strip()
    if normalized_category and normalized_result.endswith(" " + normalized_category):
        category_start = len(normalized_result) - len(normalized_category)
        original_start = _find_normalized_span(result, normalized_result, category_start)
        if original_start is not None:
            prefix = result[:original_start].strip()
            metadata_words = {
                "na", "no", "em", "de", "do", "da", "das", "dos", "pela", "pelo",
                "para", "pra", "pro", "por", "com", "a", "o", "as", "os",
                "real", "reais", "rs", "conto", "contos", "pila", "pilas",
            }
            meaningful_prefix = [
                word for word in normalize_text(prefix).split()
                if word not in metadata_words and not word.isdigit()
            ]
            if meaningful_prefix:
                result = prefix.rstrip()

    # Restore a few high-frequency Brazilian Portuguese spellings in descriptions.
    # Keep the user's capitalization style while correcting only unambiguous words.
    accent_fixes = LANGUAGE_DICTIONARY.get("normalization", {}).get(
        "description_accent_fixes",
        {"agua": "água", "almoco": "almoço", "cafe": "café", "onibus": "ônibus"},
    )
    def restore_accent(match: re.Match[str]) -> str:
        original = match.group(0)
        replacement = accent_fixes[normalize_text(original)]
        if original.isupper():
            return replacement.upper()
        if original[:1].isupper():
            return replacement.capitalize()
        return replacement
    for plain_word in accent_fixes:
        result = re.sub(rf"(?i)(?<!\w){plain_word}(?!\w)", restore_accent, result)

    result = re.sub(r"(?i)\b(?:reais?|rs\.?|contos?|pilas)\b", " ", result)
    result = re.sub(r"\s+", " ", result).strip(" ,.-:;")
    leading_connectors = r"(?i)^(?:na|no|nas|nos|em|de|do|da|dos|das|pela|pelo|para|pra|pro|pras|pros|ao|aos|por|com|a|o|as|os|um|uma)\s+"
    previous = None
    while previous != result:  # "no do condomínio" -> "condomínio"
        previous = result
        result = re.sub(leading_connectors, "", result).strip(" ,.-:;")
    result = re.sub(r"(?i)\s+(?:na|no|em|de|do|da|pela|pelo|para|pra|por|com|a|o|as|os)$", "", result).strip(" ,.-:;")
    result = re.sub(r"(?i)^(?:a|o|as|os)\s+", "", result).strip(" ,.-:;")
    result = re.sub(r"(?i)\b(?:motivo|descri[cç][aã]o)\b\s*[:\-]?\s*", "", result).strip(" ,.-:;")

    if not result or len(result) < 2:
        normalized_original = normalize_text(text)
        if any(word in normalized_original for word in ("deposit", "entrada", "depositei", "coloquei", "adicionei")):
            return "Depósito"
        if any(word in normalized_original for word in ("recebi", "ganhei", "caiu", "entrou")):
            return "Receita"
        return "Despesa"
    return result[:160]


def _detect_category(text: str, description: str) -> str:
    """Classify using a data-driven pt-BR dictionary with contextual priorities."""
    normalized = normalize_text(f"{text} {description}")
    normalized_text = normalize_text(text)

    # Explicitly supplied category names are authoritative metadata.
    explicit = []
    for rule in CATEGORY_RULES:
        name = str(rule.get("name", ""))
        if name and name.casefold() != "outros" and _contains_term(normalized_text, name):
            explicit.append(rule)
    if explicit:
        return max(explicit, key=lambda item: (len(normalize_text(item["name"])), item.get("priority", 0)))["name"]

    # High-confidence contextual overrides prevent common homonym collisions.
    education_context = _has_any_term(normalized, [
        "curso", "faculdade", "escola", "material escolar", "livro didatico",
        "apostila", "matricula", "mensalidade escolar", "universidade",
        "pos graduacao", "idioma", "ingles", "frances", "espanhol", "alemao",
        "professor", "workshop", "aula de idioma", "aula de ingles", "aula de musica",
    ])
    personal_care = _has_any_term(normalized, [
        "tatuagem", "tattoo", "piercing", "salao", "cabeleireiro", "barbeiro",
        "barbearia", "manicure", "pedicure", "unhas", "estetica", "depilacao",
        "maquiagem", "cosmetico", "skincare", "sobrancelha", "corte de cabelo",
        "cuidado pessoal",
    ])
    if education_context:
        return "Educação"
    if personal_care:
        return "Cuidados pessoais"
    if _contains_term(normalized, "mercado livre"):
        return "Compras"
    if _contains_term(normalized, "99") and _has_any_term(normalized, ["corrida", "motorista", "aplicativo", "app", "carro", "transporte", "taxi"]):
        return "Transporte"
    if _has_any_term(normalized, ["vendi", "vendendo", "vendeu", "venda de", "vendi meu", "vendi minha"]):
        return "Vendas"
    benefit_receipt = _has_any_term(normalized, [
        "recebi", "recebemos", "caiu", "entrou", "creditaram", "depositaram",
        "beneficio recebido", "benefício recebido", "auxilio recebido", "auxílio recebido",
    ])
    if benefit_receipt and _has_any_term(normalized, [
        "vale alimentacao", "vale refeicao", "vale transporte", "auxilio creche",
        "auxilio do governo", "beneficio trabalhista", "bolsa de estudos", "bolsa familia",
    ]):
        return "Benefícios"
    if _has_any_term(normalized, ["caiu meu pagamento", "recebi meu pagamento", "pagamento mensal", "pagamento do trabalho", "folha de pagamento"]):
        return "Salário"
    if _has_any_term(normalized, ["juros recebidos", "rendimento da poupanca", "rendimento do cdb", "dividendos recebidos", "rendimento financeiro", "proventos", "dividendos", "dividendo"]):
        return "Rendimentos"

    candidates: list[tuple[float, int, str]] = []
    for rule in CATEGORY_RULES:
        name = str(rule.get("name", ""))
        if not name or name == "Outros":
            continue
        phrase_matches = [term for term in rule.get("phrases", []) if _contains_term(normalized, term)]
        keyword_matches = [term for term in rule.get("keywords", []) if _contains_term(normalized, term)]
        if not phrase_matches and not keyword_matches:
            continue
        # Long, specific phrases outweigh generic words; priority resolves ties.
        phrase_score = max((8.0 + min(len(term.split()), 5) for term in phrase_matches), default=0.0)
        keyword_score = max((3.0 + min(max(len(term.split()) - 1, 0), 2) for term in keyword_matches), default=0.0)
        score = max(phrase_score, keyword_score) + float(rule.get("priority", 50)) / 1000.0
        candidates.append((score, int(rule.get("priority", 50)), name))
    if not candidates:
        return "Outros"
    candidates.sort(reverse=True)
    # If two unrelated categories have equally strong evidence, do not
    # overstate certainty. Let the user review the generic category.
    if len(candidates) > 1 and abs(candidates[0][0] - candidates[1][0]) < 0.0001:
        return "Outros"
    return candidates[0][2]


def heuristic_parse(text: str, accounts: list[dict[str, Any]], default_account_id: int | None = None) -> dict[str, Any]:
    normalized = normalize_text(text)
    amount, amount_raw = _extract_amount(text)
    kind, intent_confidence = _detect_kind(text)
    payment = _detect_payment(text)
    account_matches = _account_matches(text, accounts)
    # Colloquial "mandei/enviei/passei" is an internal transfer only when
    # both source and destination are recognized financial accounts. This
    # avoids treating a payment sent to a person as a transfer between assets.
    if (
        kind != "transfer"
        and len(account_matches) >= 2
        and re.search(r"\b(?:mandei|enviei|passei|movi|fiz um ted|fiz um doc|pix)\b", normalized)
        and re.search(r"\b(?:da|do|de)\b", normalized)
        and re.search(r"\b(?:para|pra|pro)\b", normalized)
    ):
        kind, intent_confidence = "transfer", "high"
    # "Guardei/apliquei/investi 200 na Reserva" moves money into a savings or
    # investment account the user registered: a transfer, not an expense.
    saving_move = bool(
        kind != "transfer"
        and account_matches
        and re.search(r"\b(?:guardei|guardar|apliquei|aplicar|investi|investir|reservei|reservar|poupei)\b", normalized)
        and any(match[2]["account_type"] in {"savings", "investment"} for match in account_matches[:2])
        and (len(account_matches) >= 2 or (default_account_id and account_matches[0][2]["id"] != default_account_id))
    )
    if saving_move:
        kind, intent_confidence = "transfer", "high"
    if kind == "expense" and intent_confidence == "medium" and re.search(r"\b(?:coloquei|colocar)\b", normalized) and account_matches:
        kind, intent_confidence = "income", "medium"

    selected: dict[str, Any] | None = None
    from_account: dict[str, Any] | None = None
    to_account: dict[str, Any] | None = None
    if kind == "transfer":
        # Account order in natural "de X para Y" messages is source -> destination.
        if len(account_matches) >= 2:
            from_account, to_account = _order_transfer_accounts(normalized, account_matches)
        elif len(account_matches) == 1:
            # Only one account named: "transferi 100 pra Caixa" / "guardei 200 na Reserva"
            # come from the default account; "transferi 100 da Caixa" still lacks a destination.
            only = account_matches[0][2]
            if _transfer_role(normalized, account_matches[0][0]) == "from":
                from_account = only
            elif default_account_id and only["id"] != default_account_id:
                to_account = only
                from_account = next((a for a in accounts if a["id"] == default_account_id), None)
            else:
                to_account = only
        missing_transfer: list[str] = []
        if amount is None:
            missing_transfer.append("valor")
        if from_account is None:
            missing_transfer.append("conta de origem")
        elif from_account["account_type"] == "credit_card":
            missing_transfer.append("uma conta bancária de origem (não um cartão)")
        if to_account is None:
            missing_transfer.append("conta de destino")
        if from_account and to_account and from_account["id"] == to_account["id"]:
            missing_transfer.append("duas contas diferentes (origem e destino)")
        description = "Transferência entre contas"
        return {
            "kind": "transfer", "amount": str(amount) if amount is not None else None,
            "description": description, "category": "Transferências", "payment_method": "transfer",
            "account_id": None, "account_name": None,
            "from_account_id": from_account["id"] if from_account else None,
            "from_account_name": from_account["name"] if from_account else None,
            "to_account_id": to_account["id"] if to_account else None,
            "to_account_name": to_account["name"] if to_account else None,
            "occurred_at": _detect_date(text).isoformat() + "T12:00:00",
            "installments_total": 1, "missing_fields": missing_transfer,
            "ready": not missing_transfer, "source": "rules", "intent_confidence": intent_confidence,
        }

    if account_matches:
        selected = account_matches[0][2]
    if payment == "credit":
        # If a bank account and its card share the same brand (e.g. "Nubank"
        # and "Cartão Nubank"), an explicit credit purchase must target the card.
        mentioned_cards = [match[2] for match in account_matches if match[2]["account_type"] == "credit_card"]
        if mentioned_cards:
            selected = mentioned_cards[0]
        elif selected is None:
            cards = [a for a in accounts if a["account_type"] == "credit_card"]
            if len(cards) == 1:
                selected = cards[0]
    if selected is None and default_account_id:
        default_candidate = next((a for a in accounts if a["id"] == default_account_id), None)
        if default_candidate and (kind != "income" or default_candidate["account_type"] != "credit_card"):
            selected = default_candidate
    if selected is None:
        usable_accounts = [a for a in accounts if a["account_type"] != "credit_card"]
        if len(usable_accounts) == 1:
            selected = usable_accounts[0]

    generic_card_mentioned = bool(re.search(r"\bcartao\b", normalized)) and not bool(re.search(r"\b(?:credito|debito)\b", normalized))
    if payment is None:
        if selected and selected["account_type"] == "credit_card" and kind == "expense":
            payment = "credit"
        elif kind == "income":
            # Income/deposit does not need a payment method. The DB column is
            # non-null, so use "other" as a neutral storage value and hide it in UI.
            payment = "other"
        else:
            payment = "other"

    if payment == "credit" and selected is None:
        cards = [a for a in accounts if a["account_type"] == "credit_card"]
        if len(cards) == 1:
            selected = cards[0]

    # Build the clean description before categorizing so terms after "motivo:"
    # receive the same priority as words elsewhere in the message.
    preliminary_description = _clean_description(text, amount_raw, account_matches, "Outros")
    category = _detect_category(text, preliminary_description)

    installments = 1
    installment_match = re.search(r"\b(?:em\s*)?(\d{1,2})\s*(?:x|vezes|parcelas?)\b", normalized)
    if installment_match:
        installments = max(1, min(36, int(installment_match.group(1))))
    else:
        spoken_installment = re.search(
            r"\b(?:em\s+)?(uma|duas|du[áa]s|tr[eê]s|quatro|cinco|seis|sete|oito|nove|dez|onze|doze)\s+(?:vezes|parcelas?)\b",
            normalized,
        )
        if spoken_installment:
            parsed_installment = _parse_portuguese_number_words(spoken_installment.group(1))
            if parsed_installment:
                installments = max(1, min(36, parsed_installment))

    description = _clean_description(text, amount_raw, account_matches, category)
    if installments > 1 and kind == "expense" and payment in (None, "other"):
        # Only credit purchases can be split into installments in Luca.
        payment = "credit"
    installment_amount_mode = "per_installment"
    if installments > 1:
        # Natural phrases like "comprei por R$ 1.200 em 12 parcelas" usually
        # state the purchase total. Phrases like "12 parcelas de R$ 100" or
        # "R$ 100 por mês" state the monthly amount explicitly.
        explicit_monthly = bool(re.search(
            r"\b(?:cada\s+parcela|parcelas?\s+de|por\s+m[eê]s|mensal|valor\s+(?:de\s+cada\s+)?parcela)\b",
            normalized,
        )) or bool(re.search(r"\b\d{1,2}\s*(?:x|vezes|parcelas?)\s+de\b", normalized))
        if not explicit_monthly:
            installment_amount_mode = "purchase_total"
    missing: list[str] = []
    if amount is None:
        missing.append("valor")
    if selected is None:
        missing.append("conta" if kind == "income" else "conta usada no pagamento")
    if kind == "income" and selected and selected["account_type"] == "credit_card":
        missing.append("uma conta bancária para registrar a entrada (não cartão de crédito)")
    # In the new account model, purchases are linked to the bank account and
    # distinguished by payment method. A separate card account is no longer
    # required; legacy credit_card accounts remain readable for old databases.
    if payment != "credit" and selected and selected["account_type"] == "credit_card" and kind == "expense":
        missing.append("forma de pagamento compatível com o cartão de crédito")
    if generic_card_mentioned and selected and selected["account_type"] != "credit_card":
        missing.append("qual cartão foi usado ou se a compra foi no débito")

    return {
        "kind": kind,
        "amount": str(amount) if amount is not None else None,
        "description": description,
        "category": category,
        "payment_method": payment,
        "account_id": selected["id"] if selected else None,
        "account_name": selected["name"] if selected else None,
        "from_account_id": None, "from_account_name": None,
        "to_account_id": None, "to_account_name": None,
        "occurred_at": _detect_date(text).isoformat() + "T12:00:00",
        "installments_total": installments,
        "installment_amount_mode": installment_amount_mode,
        "missing_fields": missing,
        "ready": len(missing) == 0,
        "source": "rules",
        "intent_confidence": intent_confidence,
    }


def smart_parse(text: str, accounts: list[dict[str, Any]], default_account_id: int | None = None) -> dict[str, Any]:
    """Parse transaction intent deterministically; Ollama may polish generic wording only.

    The local LLM is deliberately not allowed to override the transaction type, amount,
    payment method, selected account, or transfer endpoints. Those fields affect balances.
    """
    base = heuristic_parse(text, accounts, default_account_id)
    # A specific rule-based category is stronger than a free-form model guess.
    # Do not ask Ollama to reinterpret known items such as tattoos, meals or rent.
    if (
        os.getenv("OLLAMA_ENABLED", "0") != "1"
        or base.get("amount") is None
        or base.get("kind") == "transfer"
        or base.get("category") != "Outros"
    ):
        return base

    # Ollama is used only to polish a generic description. Categories remain
    # rule-based: a small local model can otherwise invent categories from a
    # merchant/proper name (for example, assume an unknown deposit is salary).
    generic_descriptions = {"despesa", "receita", "depósito", "transferência", "outros"}
    if base.get("description", "").strip().casefold() not in generic_descriptions:
        return base

    schema = {
        "type": "object",
        "properties": {"description": {"type": "string"}},
        "required": ["description"],
        "additionalProperties": False,
    }
    prompt = (
        "Resuma a finalidade deste lançamento em uma descrição curta (até 60 caracteres). "
        "Não invente o nome de uma pessoa, loja ou motivo que não esteja na mensagem. "
        "Não inclua valor, data, conta, método de pagamento nem verbos como gastei/paguei/depositei. "
        f"Tipo validado: {base['kind']}. Mensagem: {text}"
    )
    base_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    request_data = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": "Responda somente com JSON válido no esquema solicitado."},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "format": schema,
        "options": {"temperature": 0},
    }).encode()
    req = urllib.request.Request(base_url + "/api/chat", data=request_data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
        extracted = json.loads(payload.get("message", {}).get("content", "{}"))
        description = str(extracted.get("description") or base["description"]).strip()
        if (
            not description
            or len(description) > 60
            or re.search(r"(?i)r\$|\b(?:depositei|gastei|paguei|comprei|transferi|pix|debito|credito)\b", description)
        ):
            description = base["description"]
        return {**base, "description": description, "source": "rules+ollama"}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, TypeError, ValueError):
        return base


def ollama_chat(messages: list[dict[str, str]]) -> str | None:
    base_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    request_data = json.dumps({"model": model, "messages": messages, "stream": False, "options": {"temperature": 0.2}}).encode()
    req = urllib.request.Request(base_url + "/api/chat", data=request_data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return payload.get("message", {}).get("content")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


@lru_cache(maxsize=2)
def _load_whisper_model(model_name: str, device: str, compute_type: str):
    """Load once per configuration; reusing the model makes later voice notes faster."""
    try:
        from faster_whisper import WhisperModel
    except ModuleNotFoundError as exc:
        if exc.name == "faster_whisper":
            raise AudioTranscriptionUnavailable(
                "O pacote faster-whisper não está instalado no ambiente Python ativo. "
                "Execute instalar_audio.bat na pasta desta instalação do Luca."
            ) from exc
        raise AudioTranscriptionError(
            f"O faster-whisper foi encontrado, mas falta uma dependência interna ({exc.name or 'desconhecida'}). "
            "Execute instalar_audio.bat novamente e consulte /assistant/audio/status."
        ) from exc
    except ImportError as exc:
        raise AudioTranscriptionError(
            f"O faster-whisper não conseguiu importar uma extensão/dependência nativa: {str(exc)[:240]}. "
            "Confira /assistant/audio/status e reinstale o suporte de áudio."
        ) from exc
    except OSError as exc:
        raise AudioTranscriptionError(
            "O Windows não conseguiu carregar uma biblioteca nativa do faster-whisper. "
            "Confira /assistant/audio/status e reinstale o suporte de áudio."
        ) from exc

    try:
        return WhisperModel(model_name, device=device, compute_type=compute_type)
    except Exception as exc:
        raise AudioTranscriptionError(
            f"Não consegui carregar o modelo Whisper '{model_name}' ({device}/{compute_type}). "
            "Verifique espaço em disco, conexão para o primeiro download e /assistant/audio/status."
        ) from exc


def clear_whisper_model_cache() -> None:
    """Release cached model instances (useful after changing .env settings)."""
    _load_whisper_model.cache_clear()


def _decode_audio_to_wav(audio_path: str) -> str:
    """Decode Telegram/browser audio into mono 16 kHz PCM WAV using bundled PyAV."""
    try:
        import av
    except Exception as exc:
        raise AudioTranscriptionError(
            "A biblioteca de decodificação PyAV não está disponível neste ambiente. "
            "Execute instalar_audio.bat novamente; esta versão também valida PyAV. "
            f"Detalhe: {type(exc).__name__}: {str(exc)[:180]}"
        ) from exc

    output_path: str | None = None
    try:
        if os.path.getsize(audio_path) < 128:
            raise AudioTranscriptionError(
                "O arquivo recebido está vazio ou incompleto (menos de 128 bytes). "
                "O download da mensagem de voz precisa ser verificado."
            )

        container = av.open(audio_path, mode="r")
        try:
            audio_streams = [stream for stream in container.streams if stream.type == "audio"]
            if not audio_streams:
                raise AudioTranscriptionError(
                    "O arquivo recebido não contém uma faixa de áudio reconhecível. "
                    "Envie uma mensagem de voz ou um arquivo de áudio comum."
                )
            stream = audio_streams[0]
            resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
            fd, output_path = tempfile.mkstemp(prefix="luca-audio-", suffix=".wav")
            os.close(fd)
            written_samples = 0
            with wave.open(output_path, "wb") as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(16000)

                def write_resampled(frames) -> None:
                    nonlocal written_samples
                    for output_frame in frames or []:
                        wav_file.writeframes(output_frame.to_ndarray().tobytes())
                        written_samples += int(output_frame.samples)

                for frame in container.decode(audio=stream.index):
                    write_resampled(resampler.resample(frame))
                write_resampled(resampler.resample(None))

            if written_samples == 0 or os.path.getsize(output_path) <= 44:
                raise AudioTranscriptionError(
                    "O arquivo foi aberto, mas não contém amostras de áudio decodificáveis. "
                    "Pode estar incompleto ou ter sido enviado em um formato incompatível."
                )
            return output_path
        finally:
            container.close()
    except AudioTranscriptionError:
        if output_path and os.path.exists(output_path):
            try:
                os.unlink(output_path)
            except OSError:
                pass
        raise
    except Exception as exc:
        if output_path and os.path.exists(output_path):
            try:
                os.unlink(output_path)
            except OSError:
                pass
        LOGGER.exception("Falha ao decodificar áudio recebido (%s)", type(exc).__name__)
        raise AudioTranscriptionError(
            "Não consegui decodificar o arquivo recebido antes da transcrição. "
            f"O decodificador retornou {type(exc).__name__}: {str(exc)[:220]}. "
            "Confira se PyAV foi instalado por instalar_audio.bat e tente enviar a mensagem novamente."
        ) from exc


def _ensure_pyav_compatible_with_faster_whisper() -> str:
    """Reject the known faster-whisper 1.2.1 / PyAV 19 incompatibility early."""
    try:
        import av
    except Exception as exc:
        raise AudioTranscriptionError(
            "O PyAV não está disponível para a transcrição. Execute instalar_audio.bat "
            f"na pasta desta instalação. Detalhe: {type(exc).__name__}: {str(exc)[:180]}"
        ) from exc

    version = str(getattr(av, "__version__", "desconhecida"))
    try:
        major = int(version.split(".", 1)[0])
    except (TypeError, ValueError):
        # Keep an unknown version visible, but do not invent incompatibility.
        return version

    if major >= 19:
        raise AudioTranscriptionError(
            f"Incompatibilidade detectada: PyAV {version} não é compatível com a versão atual "
            "do faster-whisper instalada pelo Luca. O PyAV 19 removeu o argumento "
            "'metadata_errors' utilizado pelo faster-whisper 1.2.1. "
            "Execute o instalar_audio.bat desta versão para reinstalar PyAV abaixo da versão 19, "
            "e depois reinicie o Luca."
        )
    return version


def transcribe_audio(audio_path: str) -> str:
    if not os.path.isfile(audio_path):
        raise AudioTranscriptionError("O arquivo de áudio temporário não foi encontrado.")
    _ensure_pyav_compatible_with_faster_whisper()
    model_name = os.getenv("WHISPER_MODEL", "medium").strip() or "medium"
    device = os.getenv("WHISPER_DEVICE", "cpu").strip() or "cpu"
    compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8").strip() or "int8"
    normalized_path = _decode_audio_to_wav(audio_path)
    try:
        model = _load_whisper_model(model_name, device, compute_type)
        segments, _info = model.transcribe(
            normalized_path,
            language="pt",
            task="transcribe",
            beam_size=5,
            temperature=0.0,
            # Keep VAD off for short 2-5 second financial voice notes: do not trim
            # the beginning/end of short utterances or require a second ONNX model.
            vad_filter=False,
            condition_on_previous_text=False,
            initial_prompt=(
                "Português brasileiro. Vocabulário de organização financeira: reais, centavos, "
                "Nubank, Inter, Itaú, Caixa, Santander, Banco do Brasil, PicPay, Mercado Pago, "
                "Pix, débito, crédito, salário, aluguel, mercado, futebol e transferência."
            ),
        )
        parts = [segment.text.strip() for segment in segments if segment.text and segment.text.strip()]
        return re.sub(r"\s+", " ", " ".join(parts).strip())
    except Exception as exc:
        LOGGER.exception("Whisper falhou ao transcrever WAV normalizado (%s)", type(exc).__name__)
        raise AudioTranscriptionError(
            "O áudio foi decodificado, mas o Whisper não conseguiu transcrever. "
            f"Detalhe: {type(exc).__name__}: {str(exc)[:220]}"
        ) from exc
    finally:
        try:
            os.unlink(normalized_path)
        except OSError:
            pass
