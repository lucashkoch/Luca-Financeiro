"""Statement reconciliation: pair the lines of a bank CSV with Luca's credit entries.

Banks rarely use the same dates or names as the user:

* ordinary purchases are posted 1–5 days after the purchase date;
* installments ("Parcela 4/12") and subscriptions are posted at the start of the cycle,
  while Luca keeps them on the original monthly date;
* names differ completely ("Apple.Com/Bill" vs "iCloud");
* one Luca entry may stand for several bank lines ("date" = bar + restaurant + Uber).

So the amount is the anchor, and dates, names and installment numbers only rank the
candidates. Everything here is read-only and works on plain dictionaries.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher
from itertools import count
from typing import Any

ORDINARY_WINDOW_DAYS = 5      # posting delay accepted for ordinary purchases
GROUP_WINDOW_DAYS = 3         # bank lines combined into one Luca entry must be this close
MAX_GROUP_SIZE = 6
NEAR_AMOUNT_MAX_CENTS = 200   # "almost the same amount": up to R$ 2,00 ...
NEAR_AMOUNT_RATIO = 0.01      # ... and at most 1% of the amount (min. 10 cents)
SUGGESTION_WINDOW_DAYS = 1    # approximate groups: same day or the day after (nights out)
SUGGESTION_MIN_COVERAGE = 0.85
SUGGESTION_MAX_ITEMS = 8
NOISE_TOKENS = {
    "nupay", "parcela", "ifd", "com", "bill", "br", "ltda", "pag", "pagamento", "compra",
    "www", "app", "cia", "sao", "brasil", "the", "de", "do", "da", "dos", "das", "e",
}
INSTALLMENT_RE = re.compile(r"(?:parcela\s*)?\(?\b(\d{1,2})\s*/\s*(\d{1,2})\)?")


def _plain(text: str | None) -> str:
    value = unicodedata.normalize("NFKD", text or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    return value.casefold()


def _tokens(text: str | None) -> list[str]:
    words = re.findall(r"[a-z]+", _plain(text))
    return [word for word in words if len(word) >= 3 and word not in NOISE_TOKENS]


def name_similarity(first: str | None, second: str | None) -> float:
    """0..1 similarity tolerant to bank prefixes ("Glx*Studio 7 Barbearia" ~ "Barbeiro")."""
    a, b = _tokens(first), _tokens(second)
    if not a or not b:
        return 0.0
    best = SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()
    for x in a:
        for y in b:
            if x == y or (min(len(x), len(y)) >= 4 and (x.startswith(y[:4]) or y.startswith(x[:4]))):
                best = max(best, 0.75 if x != y else 0.9)
            elif min(len(x), len(y)) >= 5 and (x in y or y in x):
                best = max(best, 0.8)
    return round(min(best, 1.0), 3)


def installment_of(title: str | None, number: int | None = None, total: int | None = None) -> tuple[int, int] | None:
    if number and total and int(total) > 1:
        return int(number), int(total)
    match = INSTALLMENT_RE.search(_plain(title))
    if match:
        current, last = int(match.group(1)), int(match.group(2))
        if 1 <= current <= last <= 120 and last > 1:
            return current, last
    return None


def _brl(cents: int) -> str:
    value = f"{abs(cents) / 100:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return value


def _day(value: date) -> str:
    return value.strftime("%d/%m")


def _pair_score(bank: dict[str, Any], luca: dict[str, Any]) -> tuple[float, str, list[str]] | None:
    """Return (score, confidence, notes) when bank line and Luca entry can be the same charge."""
    if bank["signed_cents"] != luca["signed_cents"]:
        return None
    days = abs((bank["date"] - luca["date"]).days)
    bank_inst, luca_inst = bank.get("installment"), luca.get("installment")
    cycle_posted = bool(bank_inst or luca_inst or luca.get("is_recurring") or luca.get("is_forecast"))
    similarity = name_similarity(bank["title"], luca["title"])
    if not cycle_posted and days > ORDINARY_WINDOW_DAYS and similarity < 0.5:
        return None
    notes: list[str] = []
    score = 100 + similarity * 40
    if cycle_posted:
        score += max(0, 10 - days * 0.3)   # date matters little: the bank posts these at the cycle start
    else:
        score += max(0, 20 - days * 4)
    same_installment = False
    if bank_inst and luca_inst:
        if bank_inst[1] == luca_inst[1]:
            score += 25
            if bank_inst[0] == luca_inst[0]:
                score += 10
                same_installment = True
            else:
                notes.append(f"Parcela {bank_inst[0]}/{bank_inst[1]} no banco e {luca_inst[0]}/{luca_inst[1]} no Luca: confira as datas do parcelamento.")
        else:
            score -= 15
    if days >= 2 and not cycle_posted:
        notes.append(f"Datas diferentes: {_day(bank['date'])} no banco e {_day(luca['date'])} no Luca.")
    if days <= 1 or similarity >= 0.5 or same_installment:
        confidence = "high"
    elif days <= ORDINARY_WINDOW_DAYS or cycle_posted:
        confidence = "medium"
    else:
        confidence = "low"
    return score, confidence, notes


def bank_key(row: dict[str, Any], occurrence: int) -> str:
    """Stable id of a bank line across exports: date, title, amount and repetition number."""
    title = re.sub(r"\s+", " ", _plain(row["title"])).strip()
    return f"{row['date'].isoformat()}|{title}|{row['signed_cents']}#{occurrence}"


def _near_amount(bank: dict[str, Any], luca: dict[str, Any]) -> tuple[float, list[str]] | None:
    """Same purchase with a few cents of difference (rounding, tips, a renamed entry)."""
    a, b = bank["signed_cents"], luca["signed_cents"]
    if a == b or (a > 0) != (b > 0):
        return None
    tolerance = min(NEAR_AMOUNT_MAX_CENTS, max(10, round(abs(b) * NEAR_AMOUNT_RATIO)))
    gap = abs(a - b)
    if gap > tolerance:
        return None
    days = abs((bank["date"] - luca["date"]).days)
    cycle_posted = bool(bank.get("installment") or luca.get("installment") or luca.get("is_recurring"))
    if not cycle_posted and days > ORDINARY_WINDOW_DAYS:
        return None
    score = 60 + name_similarity(bank["title"], luca["title"]) * 40 - gap / 10 - (0 if cycle_posted else days * 3)
    return score, [f"Valor diferente: R$ {_brl(a)} no banco e R$ {_brl(b)} no Luca (diferença de R$ {_brl(a - b)})."]


def _closest_subset(target: int, items: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Combination of 2..SUGGESTION_MAX_ITEMS lines whose sum is closest to target without passing it
    by more than the near-amount tolerance. Returns None below the minimum coverage."""
    items = sorted(items, key=lambda item: -item["signed_cents"])[:14]
    ceiling = target + min(NEAR_AMOUNT_MAX_CENTS, max(10, round(target * NEAR_AMOUNT_RATIO)))
    best: tuple[int, int, list[dict[str, Any]]] | None = None   # (gap, size, combo)

    def search(start: int, total: int, chosen: list[dict[str, Any]]) -> None:
        nonlocal best
        if len(chosen) >= 2:
            gap = abs(target - total)
            if best is None or (gap, len(chosen)) < (best[0], best[1]):
                best = (gap, len(chosen), list(chosen))
        if len(chosen) >= SUGGESTION_MAX_ITEMS or (best is not None and best[0] == 0):
            return
        for index in range(start, len(items)):
            value = items[index]["signed_cents"]
            if total + value > ceiling:
                continue
            chosen.append(items[index])
            search(index + 1, total + value, chosen)
            chosen.pop()

    search(0, 0, [])
    if best is None or sum(item["signed_cents"] for item in best[2]) < target * SUGGESTION_MIN_COVERAGE:
        return None
    return best[2]


def _find_subset(target: int, items: list[dict[str, Any]], max_size: int, min_size: int = 2) -> list[dict[str, Any]] | None:
    """Smallest combination (min_size..max_size) of items whose signed amounts add up to target."""
    items = sorted(items, key=lambda item: -abs(item["signed_cents"]))[:16]
    best: list[dict[str, Any]] | None = None

    def search(start: int, remaining: int, chosen: list[dict[str, Any]]) -> None:
        nonlocal best
        if remaining == 0 and len(chosen) >= min_size:
            if best is None or len(chosen) < len(best):
                best = list(chosen)
            return
        if len(chosen) >= max_size or (best is not None and len(chosen) + 1 >= len(best)):
            return
        for index in range(start, len(items)):
            value = items[index]["signed_cents"]
            if (target > 0 and (value <= 0 or value > remaining)) or (target < 0 and (value >= 0 or value < remaining)):
                continue
            chosen.append(items[index])
            search(index + 1, remaining - value, chosen)
            chosen.pop()

    search(0, target, [])
    return best


def reconcile(
    bank_rows: list[dict[str, Any]],
    luca_rows: list[dict[str, Any]],
    forecasts: list[dict[str, Any]] | None = None,
    links: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pair bank lines with Luca entries.

    bank_rows:  {"source_line", "date", "title", "signed_cents"}
    luca_rows:  {"id", "date", "title", "signed_cents", "installment_number", "installments_total",
                 "is_recurring", "before_period"}  (before_period: candidate only, never "só no Luca")
    forecasts:  {"recurring_rule_id", "date", "title", "signed_cents"} — recurrences not launched yet
    links:      {"luca_id", "bank_keys"} — groups the user confirmed earlier (see bank_key)
    """
    forecasts = forecasts or []
    bank = []
    seen_keys: dict[str, int] = {}
    for row in bank_rows:
        base = bank_key(row, 0).rsplit("#", 1)[0]
        seen_keys[base] = seen_keys.get(base, 0) + 1
        bank.append({**row, "installment": installment_of(row["title"]), "key": f"{base}#{seen_keys[base] - 1}"})
    luca = [{**row, "installment": installment_of(row["title"], row.get("installment_number"), row.get("installments_total"))}
            for row in luca_rows]
    planned = [{**row, "is_forecast": True, "installment": None} for row in forecasts]
    result_for_bank: dict[int, dict[str, Any]] = {}
    used_luca: set[int] = set()
    used_forecast: set[int] = set()
    differences: list[dict[str, Any]] = []
    group_ids = count(1)

    # 0) Groups the user linked by hand in a previous comparison always win.
    index_by_key = {row["key"]: index for index, row in enumerate(bank)}
    luca_index = {row["id"]: index for index, row in enumerate(luca)}
    for link in links or []:
        l_index = luca_index.get(link["luca_id"])
        b_indexes = [index_by_key[key] for key in link["bank_keys"] if key in index_by_key and index_by_key[key] not in result_for_bank]
        if l_index is None or l_index in used_luca or not b_indexes:
            continue
        used_luca.add(l_index)
        luca_row = luca[l_index]
        bank_sum = sum(bank[i]["signed_cents"] for i in b_indexes)
        group_id = next(group_ids)
        notes = [f"Agrupado por você: {len(b_indexes)} linha(s) do banco = “{luca_row['title']}”."]
        if bank_sum != luca_row["signed_cents"]:
            notes.append(f"O banco soma R$ {_brl(bank_sum)} e o Luca tem R$ {_brl(luca_row['signed_cents'])} "
                         f"(diferença de R$ {_brl(bank_sum - luca_row['signed_cents'])}).")
            differences.append({"luca_id": luca_row["id"], "luca_title": luca_row["title"], "bank_cents": bank_sum,
                                "luca_cents": luca_row["signed_cents"], "kind": "linked_group"})
        for i in b_indexes:
            result_for_bank[i] = {"status": "matched_group" if len(b_indexes) > 1 else "matched", "confidence": "high",
                                  "group_id": group_id, "linked": True, "luca_id": luca_row["id"],
                                  "luca_title": luca_row["title"], "luca_date": luca_row["date"].isoformat(), "notes": notes}

    # 1) One-to-one pairs: real entries first, then recurrences the bank already charged.
    for pool, used, is_forecast in ((luca, used_luca, False), (planned, used_forecast, True)):
        pairs = []
        for b_index, bank_row in enumerate(bank):
            if b_index in result_for_bank:
                continue
            for l_index, luca_row in enumerate(pool):
                if l_index in used:
                    continue
                scored = _pair_score(bank_row, luca_row)
                if scored:
                    score, confidence, notes = scored
                    pairs.append((score, -abs((bank_row["date"] - luca_row["date"]).days), b_index, l_index, confidence, notes))
        for score, _, b_index, l_index, confidence, notes in sorted(pairs, key=lambda item: (-item[0], -item[1], item[2], item[3])):
            if b_index in result_for_bank or l_index in used:
                continue
            used.add(l_index)
            match = pool[l_index]
            if is_forecast:
                result_for_bank[b_index] = {
                    "status": "matched_forecast", "confidence": confidence,
                    "luca_title": match["title"], "luca_date": match["date"].isoformat(),
                    "recurring_rule_id": match.get("recurring_rule_id"),
                    "notes": [f"Recorrência prevista para {_day(match['date'])} no Luca, mas o banco já cobrou. "
                              "Ela será lançada automaticamente na data prevista."] + notes,
                }
            else:
                result_for_bank[b_index] = {
                    "status": "matched", "confidence": confidence, "luca_id": match["id"],
                    "luca_title": match["title"], "luca_date": match["date"].isoformat(), "notes": notes,
                }

    # 1b) Repeated amounts (two R$ 12,99 deliveries on consecutive days) pair in date
    #     order: the bank posts with a steady delay, so crossing them is less plausible.
    by_amount: dict[int, list[int]] = {}
    for b_index, info in result_for_bank.items():
        if info["status"] == "matched" and not info.get("linked"):
            by_amount.setdefault(bank[b_index]["signed_cents"], []).append(b_index)
    luca_by_id = {row["id"]: row for row in luca}
    for indexes in by_amount.values():
        if len(indexes) < 2:
            continue
        bank_sorted = sorted(indexes, key=lambda i: (bank[i]["date"], bank[i]["source_line"]))
        luca_sorted = sorted((luca_by_id[result_for_bank[i]["luca_id"]] for i in indexes), key=lambda row: (row["date"], row["id"]))
        rescored = [_pair_score(bank[i], row) for i, row in zip(bank_sorted, luca_sorted)]
        if all(rescored):
            for b_index, row, (_, confidence, notes) in zip(bank_sorted, luca_sorted, rescored):
                result_for_bank[b_index] = {"status": "matched", "confidence": confidence, "luca_id": row["id"],
                                            "luca_title": row["title"], "luca_date": row["date"].isoformat(), "notes": notes}

    # 1c) Almost the same amount (a few cents apart), probably the same purchase with another name.
    near_pairs = []
    for b_index, bank_row in enumerate(bank):
        if b_index in result_for_bank:
            continue
        for l_index, luca_row in enumerate(luca):
            if l_index in used_luca:
                continue
            scored = _near_amount(bank_row, luca_row)
            if scored:
                near_pairs.append((scored[0], b_index, l_index, scored[1]))
    for _, b_index, l_index, notes in sorted(near_pairs, key=lambda item: (-item[0], item[1], item[2])):
        if b_index in result_for_bank or l_index in used_luca:
            continue
        used_luca.add(l_index)
        match = luca[l_index]
        result_for_bank[b_index] = {"status": "matched", "confidence": "medium", "luca_id": match["id"],
                                    "luca_title": match["title"], "luca_date": match["date"].isoformat(), "notes": notes}
        differences.append({"luca_id": match["id"], "luca_title": match["title"], "bank_cents": bank[b_index]["signed_cents"],
                            "luca_cents": match["signed_cents"], "kind": "near_amount"})

    # 2) Several bank lines = one Luca entry (e.g. "date" = bar + restaurant + Uber) is never
    #    matched automatically: on a busy night some combination always adds up to a round
    #    amount by coincidence. Those cases become suggestions (step 4) the user confirms once.

    # 3) One bank line = several Luca entries (a purchase registered in parts).
    for b_index, bank_row in enumerate(bank):
        if b_index in result_for_bank:
            continue
        nearby = [luca[i] | {"_index": i} for i in range(len(luca)) if i not in used_luca
                  and abs((luca[i]["date"] - bank_row["date"]).days) <= GROUP_WINDOW_DAYS
                  and (luca[i]["signed_cents"] > 0) == (bank_row["signed_cents"] > 0)]
        combo = _find_subset(bank_row["signed_cents"], nearby, 4, min_size=3)
        if not combo:
            continue
        for item in combo:
            used_luca.add(item["_index"])
        group_id = next(group_ids)
        titles = ", ".join(f"“{item['title']}”" for item in combo)
        result_for_bank[b_index] = {
            "status": "matched_group", "confidence": "medium", "group_id": group_id,
            "luca_id": combo[0]["id"], "luca_title": " + ".join(item["title"] for item in combo),
            "luca_date": combo[0]["date"].isoformat(),
            "notes": [f"Esta compra do banco corresponde à soma de {len(combo)} lançamentos do Luca: {titles}."],
        }

    # 4) Suggestions only (nothing is matched): a Luca entry that is the sum of several bank
    #    lines, e.g. everything consumed at a party typed as one entry. Exact sums within a few
    #    days come first; then approximate sums from the same night (part may have been paid
    #    outside the card). The user confirms, adjusts or ignores them in the panel.
    candidates = []
    for l_index in range(len(luca)):
        luca_row = luca[l_index]
        if l_index in used_luca or luca_row.get("before_period") or luca_row["signed_cents"] < 1000:
            continue
        def pool(min_days: int, max_days: int) -> list[dict[str, Any]]:
            return [bank[i] | {"_index": i} for i in range(len(bank)) if i not in result_for_bank and bank[i]["signed_cents"] > 0
                    and min_days <= (bank[i]["date"] - luca_row["date"]).days <= max_days]
        exact = _find_subset(luca_row["signed_cents"], pool(-GROUP_WINDOW_DAYS, GROUP_WINDOW_DAYS), MAX_GROUP_SIZE)
        if exact:
            candidates.append((0, -luca_row["signed_cents"], l_index, exact))
            continue
        approximate = _closest_subset(luca_row["signed_cents"], pool(0, SUGGESTION_WINDOW_DAYS))
        if approximate:
            candidates.append((1, -luca_row["signed_cents"], l_index, approximate))
    # Suggestions may share bank lines: they are independent proposals. Confirming one re-runs
    # the comparison and the others are recomputed without the lines already used.
    suggestions = []
    suggested_for: dict[int, list[str]] = {}
    for kind, _, l_index, combo in sorted(candidates, key=lambda item: (item[0], item[1])):
        luca_row = luca[l_index]
        ordered = sorted(combo, key=lambda item: (item["date"], item["source_line"]))
        combo_sum = sum(item["signed_cents"] for item in combo)
        for item in ordered:
            suggested_for.setdefault(item["_index"], []).append(luca_row["title"])
        suggestions.append({
            "luca_id": luca_row["id"], "luca_title": luca_row["title"], "luca_date": luca_row["date"].isoformat(),
            "luca_amount": f"{luca_row['signed_cents'] / 100:.2f}", "bank_sum": f"{combo_sum / 100:.2f}",
            "difference": f"{(luca_row['signed_cents'] - combo_sum) / 100:.2f}", "exact": kind == 0,
            "bank_keys": [item["key"] for item in ordered],
            "lines": [{"date": item["date"].isoformat(), "title": item["title"], "amount": f"{item['signed_cents'] / 100:.2f}"}
                      for item in ordered],
        })

    for index, titles in suggested_for.items():
        label = " ou ".join(f"“{title}”" for title in titles)
        result_for_bank[index] = {"status": "only_nubank", "suggested_for": " ou ".join(titles),
                                  "notes": [f"Pode fazer parte de {label}: confira no quadro de sugestões."]}

    bank_items = []
    for index, row in enumerate(bank):
        info = result_for_bank.get(index, {"status": "only_nubank", "notes": []})
        bank_items.append({
            "source_line": row["source_line"], "date": row["date"].isoformat(), "title": row["title"],
            "amount": f"{abs(row['signed_cents']) / 100:.2f}", "kind": "expense" if row["signed_cents"] >= 0 else "income",
            "signed_cents": row["signed_cents"], "bank_key": row["key"], **info,
        })
    luca_only = [row for index, row in enumerate(luca) if index not in used_luca and not row.get("before_period")]
    matched_forecasts = [row for index, row in enumerate(planned) if index in used_forecast]
    pending_forecasts = [row for index, row in enumerate(planned) if index not in used_forecast]
    return {
        "bank_items": bank_items,
        "luca_only": luca_only,
        "matched_forecasts": matched_forecasts,
        "pending_forecasts": pending_forecasts,
        "matched_luca_ids": [luca[i]["id"] for i in used_luca],
        "differences": differences,
        "suggestions": suggestions,
    }
