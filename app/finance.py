from __future__ import annotations

import calendar
import re
import unicodedata
from difflib import SequenceMatcher
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def to_cents(amount: Decimal | str | int | float) -> int:
    value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(value * 100)


def money(cents: int) -> str:
    return f"{Decimal(cents) / Decimal(100):.2f}"


def format_brl(value: Decimal | str | int | float) -> str:
    """Format a decimal amount using Brazilian separators, without a locale dependency."""
    formatted = f"{Decimal(str(value)):,.2f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def as_iso(value: datetime | date | str | None) -> str:
    if value is None:
        return iso_now()
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime.combine(value, datetime.min.time()).astimezone().isoformat(timespec="seconds")
    if isinstance(value, str):
        return value
    return value.isoformat(timespec="seconds")


def month_add(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)



def next_recurring_date(due: date, frequency: str, anchor_day: int | None = None, anchor_month: int | None = None) -> date:
    """Return the next occurrence without mutating the saved recurring rule."""
    if frequency == "weekly":
        return due + timedelta(days=7)
    intended_day = max(1, min(int(anchor_day or due.day), 31))
    if frequency == "monthly":
        month_index = due.month  # zero-based index of the following month
        year = due.year + month_index // 12
        month = month_index % 12 + 1
        return date(year, month, min(intended_day, calendar.monthrange(year, month)[1]))
    if frequency == "yearly":
        next_year = due.year + 1
        month = max(1, min(int(anchor_month or due.month), 12))
        return date(next_year, month, min(intended_day, calendar.monthrange(next_year, month)[1]))
    raise ValueError(f"Frequência recorrente desconhecida: {frequency}")


def recurring_occurrences_between(rule: Any, start: date, end: date, *, max_occurrences: int = 600) -> list[date]:
    """Project scheduled dates within a window using the rule's original anchors."""
    if end < start:
        return []
    due = date.fromisoformat(str(rule["next_due_date"])[:10])
    frequency = str(rule["frequency"])
    anchor_day = rule["anchor_day"] if "anchor_day" in rule.keys() else due.day
    anchor_month = rule["anchor_month"] if "anchor_month" in rule.keys() else due.month
    # Step forward to the requested window. The guard protects against malformed
    # legacy rules and keeps very long historical requests bounded.
    steps = 0
    while due < start and steps < max_occurrences:
        next_due = next_recurring_date(due, frequency, anchor_day, anchor_month)
        if next_due <= due:
            return []
        due = next_due
        steps += 1
    dates: list[date] = []
    while due <= end and steps < max_occurrences:
        dates.append(due)
        next_due = next_recurring_date(due, frequency, anchor_day, anchor_month)
        if next_due <= due:
            break
        due = next_due
        steps += 1
    return dates


def _normalize_recurring_description(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _has_matching_recurring_transaction(conn, rule: Any, due_date: date) -> bool:
    """Avoid double-counting an occurrence already entered manually or generated.

    We match date + amount + payment method and then require a compatible
    description. This avoids suppressing a subscription forecast merely because
    an unrelated purchase happened to have the same value on the same day.
    """
    amount = int(rule["amount_cents"] or 0)
    rows = conn.execute(
        """SELECT description FROM transactions
           WHERE account_id=? AND kind=? AND amount_cents=? AND payment_method='credit'
             AND date(occurred_at)=date(?)""",
        (int(rule["account_id"]), str(rule["kind"]), amount, due_date.isoformat()),
    ).fetchall()
    target = _normalize_recurring_description(rule["description"])
    if not target:
        return bool(rows)
    for row in rows:
        candidate = _normalize_recurring_description(row["description"])
        if candidate == target:
            return True
        if min(len(candidate), len(target)) >= 5 and (candidate in target or target in candidate):
            return True
        if SequenceMatcher(None, candidate, target).ratio() >= 0.88:
            return True
    return False

def _effective_date(as_of: date | None = None) -> str:
    """Return the local calendar date used to calculate realized balances."""
    return (as_of or date.today()).isoformat()


def calculate_account_balance(conn, account: Any, as_of: date | None = None) -> int:
    """Calculate the account balance using only movements effective on/before as_of.

    Legacy credit-card account balances include the complete committed amount
    of a parcelled purchase. For bank accounts, credit purchases do not reduce
    cash; only dated credit-bill payments affect available money.
    """
    account_id = account["id"]
    initial = account["initial_balance_cents"]
    is_card = account["account_type"] == "credit_card"
    cutoff = _effective_date(as_of)

    if is_card:
        legacy_credit = conn.execute(
            """SELECT COALESCE(SUM(CASE WHEN t.kind='expense' THEN t.amount_cents ELSE -t.amount_cents END),0) total
               FROM transactions t
               WHERE t.account_id=? AND (substr(t.occurred_at,1,10)<=? OR t.installment_group_id IS NOT NULL)""", (account_id, cutoff)
        ).fetchone()["total"]
        transfers = conn.execute(
            """SELECT
                 COALESCE((SELECT SUM(amount_cents) FROM transfers
                           WHERE to_account_id=? AND substr(occurred_at,1,10)<=?),0) AS received,
                 COALESCE((SELECT SUM(amount_cents) FROM transfers
                           WHERE from_account_id=? AND substr(occurred_at,1,10)<=?),0) AS sent""",
            (account_id, cutoff, account_id, cutoff),
        ).fetchone()
        return initial + int(legacy_credit or 0) - int(transfers["received"] or 0) + int(transfers["sent"] or 0)

    tx = conn.execute(
        """SELECT
             COALESCE(SUM(CASE WHEN kind='income' THEN amount_cents ELSE 0 END),0) AS incomes,
             COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE 0 END),0) AS expenses
           FROM transactions
           WHERE account_id=? AND payment_method<>'credit' AND substr(occurred_at,1,10)<=?""",
        (account_id, cutoff),
    ).fetchone()
    transfers = conn.execute(
        """SELECT
             COALESCE((SELECT SUM(amount_cents) FROM transfers
                       WHERE to_account_id=? AND substr(occurred_at,1,10)<=?),0) AS received,
             COALESCE((SELECT SUM(amount_cents) FROM transfers
                       WHERE from_account_id=? AND substr(occurred_at,1,10)<=?),0) AS sent""",
        (account_id, cutoff, account_id, cutoff),
    ).fetchone()
    credit_bill_paid = conn.execute(
        "SELECT COALESCE(SUM(amount_cents),0) total FROM credit_payments WHERE from_account_id=? AND substr(occurred_at,1,10)<=?",
        (account_id, cutoff),
    ).fetchone()["total"]
    return initial + tx["incomes"] - tx["expenses"] + transfers["received"] - transfers["sent"] - int(credit_bill_paid or 0)


def account_to_dict(conn, account: Any, as_of: date | None = None) -> dict[str, Any]:
    balance = calculate_account_balance(conn, account, as_of=as_of)
    is_card = account["account_type"] == "credit_card"
    limit_cents = account["credit_limit_cents"] if "credit_limit_cents" in account.keys() else 0
    closing_day = account["closing_day"] if "closing_day" in account.keys() else None
    credit_used = None
    available = money(min(limit_cents, max(0, limit_cents - balance))) if is_card and limit_cents else None
    if not is_card and closing_day and limit_cents:
        # Banks commit the whole purchase against the limit, future installments included.
        cutoff = _effective_date(as_of)
        spent = conn.execute(
            """SELECT COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE -amount_cents END),0) total
               FROM transactions WHERE account_id=? AND payment_method='credit'
                 AND (substr(occurred_at,1,10)<=? OR installment_group_id IS NOT NULL)""",
            (account["id"], cutoff)).fetchone()["total"]
        paid = conn.execute(
            "SELECT COALESCE(SUM(amount_cents),0) total FROM credit_payments WHERE credit_account_id=? AND substr(occurred_at,1,10)<=?",
            (account["id"], cutoff)).fetchone()["total"]
        used_cents = max(0, int(spent) - int(paid))
        credit_used = money(used_cents)
        available = money(max(0, limit_cents - used_cents))
    return {
        "id": account["id"],
        "name": account["name"],
        "account_type": account["account_type"],
        "initial_balance": money(account["initial_balance_cents"]),
        "balance": money(balance),
        "balance_cents": balance,
        "balance_meaning": "debt" if is_card else "available_balance",
        "credit_limit": money(limit_cents),
        "available_limit": available,
        "credit_used": credit_used,
        "closing_day": account["closing_day"] if "closing_day" in account.keys() else None,
        "due_day": account["due_day"] if "due_day" in account.keys() else None,
        "is_default": bool(account["is_default"]) if "is_default" in account.keys() else False,
        "default_payment_method_id": account["default_payment_method_id"] if "default_payment_method_id" in account.keys() else None,
        "currency": account["currency"],
        "active": bool(account["active"]),
        "created_at": account["created_at"],
        "balance_as_of": _effective_date(as_of),
    }



def credit_debt_breakdown(conn, as_of: date | None = None) -> dict[str, int]:
    """Break down effective credit debt into previous, current and future due months.

    Every installment group represents a committed purchase: all installments
    are included in the remaining-credit schedule, even when the first due date
    is later in the current month. Cash balances and realized reports still use
    only transactions effective on/before today. Payments/refunds reduce the
    oldest outstanding installments first (FIFO).
    """
    today = as_of or date.today()
    cutoff = today.isoformat()
    current_month = today.strftime("%Y-%m")

    card_accounts = conn.execute(
        "SELECT id, initial_balance_cents FROM accounts WHERE active=1 AND account_type='credit_card'"
    ).fetchall()
    legacy_ids = {int(row["id"]) for row in card_accounts}

    # Each account gets a small FIFO ledger. Items carry their due month and
    # whether they represent one of the installments in a parcelled purchase.
    ledgers: dict[int, list[dict[str, Any]]] = {}
    reductions: dict[int, int] = {}

    def add_item(account_id: int, item_month: str, amount: int, *, is_installment: bool = False, order: str = "") -> None:
        if amount <= 0:
            return
        ledgers.setdefault(account_id, []).append({
            "month": item_month, "amount": int(amount),
            "is_installment": is_installment, "order": order,
        })

    # Old-style credit-card accounts have an opening debt that predates the
    # transaction history. Keep it in the previous-months bucket.
    for account in card_accounts:
        add_item(int(account["id"]), "0000-00", int(account["initial_balance_cents"] or 0), order="0")

    rows = conn.execute(
        """SELECT t.account_id,t.kind,t.amount_cents,t.occurred_at,t.installment_group_id,
                  t.installment_number,t.installments_total,t.is_opening_balance,a.account_type
           FROM transactions t JOIN accounts a ON a.id=t.account_id
           WHERE ((a.account_type='credit_card' AND a.active=1) OR (a.account_type<>'credit_card' AND t.payment_method='credit'))
             AND (substr(t.occurred_at,1,10)<=? OR t.installment_group_id IS NOT NULL)
           ORDER BY t.account_id,substr(t.occurred_at,1,10),t.id""",
        (cutoff,),
    ).fetchall()
    for row in rows:
        account_id = int(row["account_id"])
        amount = int(row["amount_cents"] or 0)
        # Opening card debt predates the tracked purchase timeline and must
        # remain in the previous-balance bucket, regardless of its entry date.
        item_month = "0000-00" if bool(row["is_opening_balance"]) else str(row["occurred_at"])[:7]
        is_installment = bool(row["installment_group_id"] and int(row["installments_total"] or 1) > 1)
        if row["kind"] == "expense":
            add_item(account_id, item_month, amount, is_installment=is_installment, order=str(row["occurred_at"]))
        elif row["kind"] == "income":
            # Credit refunds reduce the oldest outstanding debt.
            reductions[account_id] = reductions.get(account_id, 0) + amount

    # Payments from bank accounts reduce the new credit-purchase model.
    paid_rows = conn.execute(
        """SELECT credit_account_id,COALESCE(SUM(amount_cents),0) total
           FROM credit_payments WHERE substr(occurred_at,1,10)<=? GROUP BY credit_account_id""",
        (cutoff,),
    ).fetchall()
    for row in paid_rows:
        account_id = int(row["credit_account_id"])
        reductions[account_id] = reductions.get(account_id, 0) + int(row["total"] or 0)

    # Legacy card accounts are settled with transfers to the card account.
    if legacy_ids:
        placeholders = ",".join("?" for _ in legacy_ids)
        transfer_rows = conn.execute(
            f"""SELECT from_account_id,to_account_id,amount_cents,occurred_at
                FROM transfers WHERE (from_account_id IN ({placeholders}) OR to_account_id IN ({placeholders}))
                  AND substr(occurred_at,1,10)<=?
                ORDER BY substr(occurred_at,1,10),id""",
            (*legacy_ids, *legacy_ids, cutoff),
        ).fetchall()
        for transfer in transfer_rows:
            amount = int(transfer["amount_cents"] or 0)
            from_id, to_id = int(transfer["from_account_id"]), int(transfer["to_account_id"])
            if from_id in legacy_ids:
                add_item(from_id, str(transfer["occurred_at"])[:7], amount, order=str(transfer["occurred_at"]))
            if to_id in legacy_ids:
                reductions[to_id] = reductions.get(to_id, 0) + amount

    totals = {"previous": 0, "current": 0, "future": 0}
    counts = {"previous": 0, "current": 0, "future": 0}
    current_items_count = 0
    for account_id, items in ledgers.items():
        remaining_reduction = max(0, reductions.get(account_id, 0))
        items.sort(key=lambda item: (item["month"], item["order"]))
        for item in items:
            # Payments and refunds settle already-booked debt, never an estimated
            # recurring charge that has not yet appeared on the card.
            if not item.get("is_recurring_forecast"):
                applied = min(item["amount"], remaining_reduction)
                item["amount"] -= applied
                remaining_reduction -= applied
            if item["amount"] <= 0:
                continue
            if item["month"] < current_month:
                bucket = "previous"
            elif item["month"] == current_month:
                bucket = "current"
            else:
                bucket = "future"
            totals[bucket] += item["amount"]
            if bucket == "current":
                current_items_count += 1
            if item["is_installment"]:
                counts[bucket] += 1

    return {
        "previous_cents": totals["previous"],
        "current_cents": totals["current"],
        "future_cents": totals["future"],
        "total_cents": sum(totals.values()),
        "previous_installments_count": counts["previous"],
        "current_installments_count": counts["current"],
        "current_items_count": current_items_count,
        "future_installments_count": counts["future"],
    }

def transaction_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "account_id": row["account_id"],
        "account_name": row["account_name"] if "account_name" in row.keys() else None,
        "account_type": row["account_type"] if "account_type" in row.keys() else None,
        "kind": row["kind"],
        "amount": money(row["amount_cents"]),
        "amount_cents": row["amount_cents"],
        "description": row["description"],
        "category": row["category"],
        "payment_method": row["payment_method"],
        "payment_method_id": row["payment_method_id"] if "payment_method_id" in row.keys() else None,
        "payment_method_display": row["payment_method_display"] if "payment_method_display" in row.keys() else None,
        "occurred_at": row["occurred_at"],
        "notes": row["notes"],
        "installment_group_id": row["installment_group_id"] if "installment_group_id" in row.keys() else None,
        "installment_number": row["installment_number"] if "installment_number" in row.keys() else 1,
        "installments_total": row["installments_total"] if "installments_total" in row.keys() else 1,
        "is_opening_balance": bool(row["is_opening_balance"]) if "is_opening_balance" in row.keys() else False,
        "split_count": int(row["split_count"] or 0) if "split_count" in row.keys() else 0,
        "created_at": row["created_at"],
    }


def credit_statement_overview(conn, as_of: date | None = None) -> dict[str, Any]:
    """Summarize outstanding credit by card billing cycle, not calendar month.

    For linked bank accounts, closing_day/due_day define each statement cycle.
    Opening-balance entries are folded into the current statement because they
    represent the consolidated starting balance of the active bill. Purchases
    after the current closing date are placed in the next statement cycle. Active
    credit recurrences are projected through the next 12 card cycles without
    mutating their saved schedule. Refunds and payments reduce booked debt first.
    """
    today = as_of or date.today()
    cutoff = today.isoformat()
    accounts = conn.execute(
        """SELECT id,name,account_type,initial_balance_cents,closing_day,due_day
           FROM accounts WHERE active=1 ORDER BY name"""
    ).fetchall()
    account_map = {int(row["id"]): row for row in accounts}

    def close_for_month(year: int, month: int, closing_day: int) -> date:
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, min(max(1, int(closing_day or 31)), last_day))

    def due_for_close(close_date: date, due_day: int | None) -> date | None:
        if not due_day:
            return None
        due_month = month_add(close_date.replace(day=1), 1) if int(due_day) <= close_date.day else close_date.replace(day=1)
        return date(due_month.year, due_month.month, min(int(due_day), calendar.monthrange(due_month.year, due_month.month)[1]))

    def current_cycle(account) -> tuple[date, date, date | None]:
        closing_day = int(account["closing_day"] or 31)
        candidates: list[tuple[date, date]] = []
        month_start = today.replace(day=1)
        for offset in range(-2, 4):
            candidate_month = month_add(month_start, offset)
            close_date = close_for_month(candidate_month.year, candidate_month.month, closing_day)
            due_date = due_for_close(close_date, account["due_day"])
            # If the card has no configured due day, the close itself is used
            # as a stable chronological fallback for selecting the active cycle.
            effective_due = due_date or close_date
            if effective_due >= today:
                candidates.append((effective_due, close_date))
        if candidates:
            due_date, close_date = min(candidates, key=lambda item: (item[0], item[1]))
        else:
            close_date = close_for_month(today.year, today.month, closing_day)
            if close_date < today:
                next_month = month_add(today.replace(day=1), 1)
                close_date = close_for_month(next_month.year, next_month.month, closing_day)
            due_date = due_for_close(close_date, account["due_day"])
        previous_month = month_add(close_date.replace(day=1), -1)
        previous_close = close_for_month(previous_month.year, previous_month.month, closing_day)
        return previous_close, close_date, due_date

    def cycle_for_date(account, occurred: date, active_start: date, active_close: date) -> date:
        # A purchase made on the closing day already belongs to the next statement
        # (Nubank's "melhor dia de compra"); each purchase lands in exactly one cycle.
        if active_start <= occurred < active_close:
            return active_close
        closing_day = int(account["closing_day"] or 31)
        candidate = close_for_month(occurred.year, occurred.month, closing_day)
        if occurred >= candidate:
            next_month = month_add(occurred.replace(day=1), 1)
            candidate = close_for_month(next_month.year, next_month.month, closing_day)
        return candidate

    # Each ledger line is one outstanding amount assigned to a statement close.
    ledgers: dict[int, list[dict[str, Any]]] = {}
    reductions: dict[int, int] = {}
    current_periods: dict[int, tuple[date, date, date | None]] = {}

    def add_item(account_id: int, close_date: date, amount: int, *, order: str = "", is_installment: bool = False, is_recurring_forecast: bool = False) -> None:
        if amount <= 0:
            return
        account = account_map.get(account_id)
        due_date = due_for_close(close_date, account["due_day"] if account else None)
        ledgers.setdefault(account_id, []).append({
            "close_date": close_date,
            "due_date": due_date,
            "amount": int(amount),
            "order": order,
            "is_installment": is_installment,
            "is_recurring_forecast": is_recurring_forecast,
        })

    # Legacy credit-card account balances are outstanding debt. Treat them as
    # part of that card's current invoice rather than a separate opaque bucket.
    legacy_card_ids = set()
    for account_id, account in account_map.items():
        if account["account_type"] == "credit_card":
            legacy_card_ids.add(account_id)
        if account["account_type"] == "credit_card" and int(account["initial_balance_cents"] or 0) > 0:
            previous_close, current_close, _ = current_cycle(account)
            current_periods[account_id] = (previous_close, current_close, due_for_close(current_close, account["due_day"]))
            add_item(account_id, current_close, int(account["initial_balance_cents"]), order="00-opening-account")

    rows = conn.execute(
        """SELECT t.account_id,t.kind,t.amount_cents,t.occurred_at,t.installment_group_id,
                  t.installments_total,t.is_opening_balance,a.account_type
           FROM transactions t JOIN accounts a ON a.id=t.account_id
           WHERE ((a.account_type='credit_card' AND a.active=1) OR (a.account_type<>'credit_card' AND t.payment_method='credit'))
           ORDER BY t.account_id,substr(t.occurred_at,1,10),t.id""",
    ).fetchall()

    # Accounts with credit entries but no billing configuration use calendar
    # months as a fallback. Configured cards use their actual statement cycle.
    involved_ids = {int(row["account_id"]) for row in rows}
    involved_ids.update(legacy_card_ids)
    for account_id in involved_ids:
        account = account_map.get(account_id)
        if account:
            current_periods[account_id] = current_cycle(account)

    for row in rows:
        account_id = int(row["account_id"])
        account = account_map.get(account_id)
        if not account:
            continue
        amount = int(row["amount_cents"] or 0)
        previous_close, current_close, _ = current_periods[account_id]
        occurred = date.fromisoformat(str(row["occurred_at"])[:10])
        close_date = cycle_for_date(account, occurred, previous_close, current_close)
        # Keep the consolidated opening amount in the statement cycle where it
        # was registered. When that bill passes its due date, it becomes an
        # earlier open balance instead of silently moving to the next bill.
        order = "00-opening-balance" if bool(row["is_opening_balance"]) else str(row["occurred_at"])
        is_installment = bool(row["installment_group_id"] and int(row["installments_total"] or 1) > 1)
        if row["kind"] == "expense":
            add_item(account_id, close_date, amount, order=order, is_installment=is_installment)
        elif row["kind"] == "income":
            reductions[account_id] = reductions.get(account_id, 0) + amount

    # Active credit recurrences are projected through the next 12 card cycles.
    # The saved next_due_date is only a seed: this projection does not advance or
    # modify the rule. As real transactions are generated, matching forecasts
    # disappear from the statement while the next dates remain projected.
    recurring_rows = conn.execute(
        """SELECT r.id,r.account_id,r.kind,r.amount_cents,r.description,r.next_due_date,
                  r.frequency,r.anchor_day,r.anchor_month
           FROM recurring_rules r JOIN accounts a ON a.id=r.account_id
           WHERE r.active=1 AND a.active=1 AND r.kind='expense' AND r.payment_method='credit'
           ORDER BY r.account_id,r.next_due_date,r.id"""
    ).fetchall()
    recurring_forecasts_count = 0
    for rule in recurring_rows:
        account_id = int(rule["account_id"])
        account = account_map.get(account_id)
        if not account:
            continue
        previous_close, current_close, _ = current_periods.setdefault(account_id, current_cycle(account))
        horizon_month = month_add(current_close.replace(day=1), 12)
        horizon_close = close_for_month(horizon_month.year, horizon_month.month, int(account["closing_day"] or 31))
        for occurrence_date in recurring_occurrences_between(rule, today, horizon_close):
            if _has_matching_recurring_transaction(conn, rule, occurrence_date):
                continue
            close_date = cycle_for_date(account, occurrence_date, previous_close, current_close)
            add_item(
                account_id, close_date, int(rule["amount_cents"] or 0),
                order=f"recurrence-{rule['id']}-{occurrence_date.isoformat()}",
                is_recurring_forecast=True,
            )
            recurring_forecasts_count += 1

    # Bank-to-card payments reduce the oldest outstanding statement cycles.
    paid_rows = conn.execute(
        """SELECT credit_account_id,COALESCE(SUM(amount_cents),0) total
           FROM credit_payments WHERE substr(occurred_at,1,10)<=? GROUP BY credit_account_id""",
        (cutoff,),
    ).fetchall()
    for row in paid_rows:
        account_id = int(row["credit_account_id"])
        reductions[account_id] = reductions.get(account_id, 0) + int(row["total"] or 0)

    # Legacy card-account transfers are treated as payments or new card debt.
    if legacy_card_ids:
        placeholders = ",".join("?" for _ in legacy_card_ids)
        transfer_rows = conn.execute(
            f"""SELECT from_account_id,to_account_id,amount_cents,occurred_at
                FROM transfers WHERE (from_account_id IN ({placeholders}) OR to_account_id IN ({placeholders}))
                  AND substr(occurred_at,1,10)<=?
                ORDER BY substr(occurred_at,1,10),id""",
            (*legacy_card_ids, *legacy_card_ids, cutoff),
        ).fetchall()
        for transfer in transfer_rows:
            amount = int(transfer["amount_cents"] or 0)
            from_id, to_id = int(transfer["from_account_id"]), int(transfer["to_account_id"])
            if from_id in legacy_card_ids:
                account = account_map[from_id]
                previous_close, current_close, _ = current_periods[from_id]
                occurred = date.fromisoformat(str(transfer["occurred_at"])[:10])
                close_date = cycle_for_date(account, occurred, previous_close, current_close)
                add_item(from_id, close_date, amount, order=str(transfer["occurred_at"]))
            if to_id in legacy_card_ids:
                reductions[to_id] = reductions.get(to_id, 0) + amount

    totals = {"previous": 0, "current": 0, "future": 0}
    current_count = 0
    current_recurring_forecasts_count = 0
    future_installments_count = 0
    future_by_cycle: dict[tuple[str, str], dict[str, Any]] = {}
    current_due_dates: list[date] = []
    current_close_dates: list[date] = []

    for account_id, items in ledgers.items():
        account = account_map.get(account_id)
        if not account:
            continue
        previous_close, current_close, due_date = current_periods[account_id]
        remaining_reduction = max(0, reductions.get(account_id, 0))
        items.sort(key=lambda item: (item["close_date"], item["order"]))
        for item in items:
            # Payments and refunds settle already-booked debt, never an estimated
            # recurring charge that has not yet appeared on the card.
            if not item.get("is_recurring_forecast"):
                applied = min(item["amount"], remaining_reduction)
                item["amount"] -= applied
                remaining_reduction -= applied
        # Between closing and due date the closed statement is the one to pay. Once it
        # is fully paid (or had nothing), the statement that is still open becomes the
        # current one, instead of showing a paid bill with R$ 0,00 until the due date.
        if current_close <= today and not any(
            item["amount"] > 0 for item in items if item["close_date"] == current_close
        ):
            next_month = month_add(current_close.replace(day=1), 1)
            current_close = close_for_month(next_month.year, next_month.month, int(account["closing_day"] or 31))
            due_date = due_for_close(current_close, account["due_day"])
            current_periods[account_id] = (previous_close, current_close, due_date)
        current_close_dates.append(current_close)
        if due_date:
            current_due_dates.append(due_date)
        for item in items:
            if item["amount"] <= 0:
                continue
            close_date = item["close_date"]
            if close_date < current_close:
                bucket = "previous"
            elif close_date == current_close:
                bucket = "current"
            else:
                bucket = "future"
            totals[bucket] += item["amount"]
            if bucket == "current":
                current_count += 1
                current_recurring_forecasts_count += int(item.get("is_recurring_forecast", False))
            elif bucket == "future":
                if item["is_installment"]:
                    future_installments_count += 1
                due = item["due_date"].isoformat() if item["due_date"] else ""
                key = (close_date.isoformat(), due)
                group = future_by_cycle.setdefault(key, {
                    "closing_date": close_date.isoformat(),
                    "due_date": due or None,
                    "total_cents": 0,
                    "items_count": 0,
                    "installments_count": 0,
                    "recurrences_count": 0,
                    "cards": set(),
                })
                group["total_cents"] += item["amount"]
                group["items_count"] += 1
                group["installments_count"] += int(item["is_installment"])
                group["recurrences_count"] += int(item.get("is_recurring_forecast", False))
                group["cards"].add(account["name"])

    future_periods = []
    for group in sorted(future_by_cycle.values(), key=lambda item: (item["due_date"] or item["closing_date"], item["closing_date"])):
        future_periods.append({
            "closing_date": group["closing_date"],
            "due_date": group["due_date"],
            "total": money(group["total_cents"]),
            "items_count": group["items_count"],
            "installments_count": group["installments_count"],
            "recurrences_count": group["recurrences_count"],
            "cards": sorted(group["cards"]),
        })

    return {
        "current_total": money(totals["current"]),
        "previous_open": money(totals["previous"]),
        "future_total": money(totals["future"]),
        "total_committed": money(sum(totals.values())),
        "current_items_count": current_count,
        "future_installments_count": future_installments_count,
        "recurring_forecasts_count": recurring_forecasts_count,
        "current_recurring_forecasts_count": current_recurring_forecasts_count,
        "recurring_projection_months": 12,
        "current_due_date": min(current_due_dates).isoformat() if current_due_dates else None,
        "current_closing_date": min(current_close_dates).isoformat() if current_close_dates else None,
        # "closed": already closed and waiting for payment; "open": still receiving purchases.
        "current_status": "closed" if current_close_dates and min(current_close_dates) <= today else "open",
        "future_periods": future_periods,
    }
