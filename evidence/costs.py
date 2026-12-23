"""Operating costs from one append-only ledger: validation, figures, and today's line."""
import csv
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from evidence import costs_settings

_MONTHS = Decimal("30.4375")
_CENT = Decimal("0.01")
_PLAIN_AMOUNT = re.compile(r"\d{1,9}(\.\d{1,2})?")   # dollars, at most two decimals
_SENSITIVE = re.compile(r"\bINV?-?\d+|#\d{3,}|•{2,}|\b\d{4}[- ]\d{4}[- ]\d{4}\b|\b\d{12,19}\b")   # invoice, card, payment IDs


def read_rows(path: Path | None = None):
    """Reads the costs ledger from CSV; each row is a plain dict."""
    ledger = path or costs_settings.LEDGER_FILE
    with ledger.open(newline="", encoding="utf-8") as handle:
        return [{key: (value or "").strip() for key, value in row.items()} for row in csv.DictReader(handle)]


def parse_credit_readings(text):
    """(checked_at UTC datetime, credits_left int), sorted by time; skips bad lines."""
    kept = []
    for line in (text or "").splitlines():
        said = line.strip()
        if not said:
            continue
        checked_at, comma, credits_left = said.partition(",")
        if comma != "," or (checked_at, credits_left) == ("checked_at", "credits_left"):
            continue
        try:
            moment = datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
            left = int(credits_left)
        except (TypeError, ValueError):
            continue
        if moment.tzinfo is None or left < 0:
            continue
        kept.append((moment.astimezone(timezone.utc), left))
    return sorted(kept, key=lambda row: row[0])


def credit_use(rows, readings):
    """Measured monthly X credit use from the newest provider reading, or None when it cannot be said."""
    if not readings or costs_settings.CREDIT_SERVICE_CLOSED:   # a closed service is no longer a monthly cost
        return None
    read_at, credits_left = max(readings, key=lambda row: row[0])
    since = _day(costs_settings.CREDITS_SINCE)
    if since is None:
        return None
    bought_dollars = sum((amount(row) for row in rows
                          if _is_paid(row) and row.get("service") == costs_settings.CREDIT_SERVICE), Decimal("0"))
    bought = int((bought_dollars * Decimal(costs_settings.CREDITS_PER_DOLLAR)).quantize(Decimal("1"),
                                                                                          rounding=ROUND_HALF_UP))
    used = bought - credits_left
    since_at = datetime.combine(since, datetime.min.time(), tzinfo=timezone.utc)
    days = Decimal(str((read_at - since_at).total_seconds())) / Decimal("86400")
    if used < 0 or days < 1:
        return None
    credits_a_month = int((Decimal(used) * _MONTHS / days).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return {"credits_a_month": credits_a_month,
            "dollars_a_month": Decimal(credits_a_month) / Decimal(costs_settings.CREDITS_PER_DOLLAR),
            "read_at": read_at,
            "since": since}


def problems(rows):
    """Plain-word checks for ledger rows and values."""
    found = []
    expected = tuple(costs_settings.COLUMNS)
    if any(tuple(row.keys()) != expected for row in rows):
        found.append("The costs ledger has the wrong columns.")
    for i, row in enumerate(rows, start=2):   # row 1 is the heading line
        if row.get("kind") not in costs_settings.KINDS:
            found.append(f"Row {i} has an unknown kind.")
        if row.get("basis") not in costs_settings.BASES:
            found.append(f"Row {i} has an unknown basis.")
        if not _PLAIN_AMOUNT.fullmatch(row.get("amount") or ""):
            found.append(f"Row {i} has an amount that is not a plain number of dollars, such as 9.37.")
        if row.get("currency") != costs_settings.CURRENCY:
            found.append(f"Row {i} is not in USD.")
        if _is_paid(row) and not row.get("charged_on", ""):
            found.append(f"Row {i} is paid but has no charged date.")
        if (_is_paid(row) and row.get("kind") in ("recurring", "usage")
                and not (row.get("covers_from") and row.get("covers_to"))):
            found.append(f"Row {i} is a paid recurring or usage bill without the period it covers (from and to).")
        if _is_price_list(row) and row.get("every") not in ("month", "year"):
            found.append(f"Row {i} is a price-list row without every month or year.")
        if _day(row.get("recorded_on")) is None:
            found.append(f"Row {i} has a bad recorded date.")
        if row.get("charged_on") and _charged(row.get("charged_on")) is None:
            found.append(f"Row {i} has a bad charged date.")
        if row.get("covers_from") and _day(row.get("covers_from")) is None:
            found.append(f"Row {i} has a bad covers-from date.")
        if row.get("covers_to") and _day(row.get("covers_to")) is None:
            found.append(f"Row {i} has a bad covers-to date.")
        start, end = _day(row.get("covers_from")), _day(row.get("covers_to"))
        if start and end and start > end:
            found.append(f"Row {i} has covers-from after covers-to.")
        for field, value in row.items():
            if value and _SENSITIVE.search(value):
                found.append(f"Row {i} looks like it contains private payment text in {field}.")
    return found


def paid_total(rows, today):
    return sum((amount(row) for row in _paid_until(rows, today)), Decimal("0"))


def paid_by_service(rows, today):
    sums = defaultdict(lambda: Decimal("0"))
    for row in _paid_until(rows, today):
        sums[row.get("service", "")] += amount(row)
    return dict(sums)


def paid_count(rows, today):
    return sum(row.get("kind") != "refund" for row in _paid_until(rows, today))


def paid_start(rows, today):
    paid = _paid_until(rows, today)
    if not paid:
        return "–"
    start_row = min(paid, key=lambda row: _charged(row.get("charged_on")) or date.max)
    return charged_words(start_row.get("charged_on"))


def paid_this_month(rows, today):
    return sum((amount(row) for row in paid_this_month_rows(rows, today)), Decimal("0"))


def monthly_now(rows, today, use=None):
    return sum((part["amount"] for part in monthly_now_parts(rows, today, use)), Decimal("0"))


def monthly_now_parts(rows, today, use=None):
    """One part per current monthly cost (paid or expected price-list), with service/item details."""
    paid_covering = defaultdict(list)
    for row in rows:
        if not _is_paid(row) or row.get("kind") not in ("recurring", "usage"):
            continue
        if not _covers(row, today):
            continue
        monthly = _paid_monthly(row)
        if monthly > 0:
            paid_covering[(row.get("service", ""), row.get("item", ""))].append({"row": row, "amount": monthly})

    parts = []
    current_prices = _current_price_rows(rows)
    keys = list(dict.fromkeys([*paid_covering.keys(), *current_prices.keys()]))
    for key in keys:
        covered = paid_covering.get(key, [])
        if covered:
            for item in covered:
                parts.append({
                    "service": item["row"].get("service", ""),
                    "item": item["row"].get("item", ""),
                    "amount": item["amount"],
                    "expected": False,
                    "basis": item["row"].get("basis", ""),
                    "row": item["row"],
                })
            continue
        row = current_prices.get(key)
        if row and _covers(row, today):
            monthly = _price_monthly(row)
            if monthly > 0:
                parts.append({
                    "service": row.get("service", ""),
                    "item": row.get("item", ""),
                    "amount": monthly,
                    "expected": True,
                    "basis": row.get("basis", ""),
                    "row": row,
                })
    if use:
        parts.append({
            "service": costs_settings.CREDIT_SERVICE,
            "item": "X posts credit used",
            "amount": use["dollars_a_month"],
            "expected": False,
            "basis": "provider api",
            "row": None,
        })
    return parts


def monthly_now_by_service(rows, today, use=None):
    sums = defaultdict(lambda: Decimal("0"))
    for part in monthly_now_parts(rows, today, use):
        sums[part["service"]] += part["amount"]
    return dict(sums)


def planned(rows, _today):
    return sum((item["amount"] for item in planned_rows(rows, _today)), Decimal("0"))


def planned_rows(rows, _today):
    """Price-list rows not started yet: no start date, and no bill for that service and item recorded since."""
    current = _current_price_rows(rows)
    out = []
    for key, row in current.items():
        billed = any(_is_paid(paid) and (paid.get("service", ""), paid.get("item", "")) == key
                     and paid.get("recorded_on", "") >= row.get("recorded_on", "") for paid in rows)
        if row.get("covers_from") or billed:
            continue
        monthly = _price_monthly(row)
        if monthly > 0:
            out.append({
                "service": row.get("service", ""),
                "item": row.get("item", ""),
                "amount": monthly,
                "row": row,
            })
    return out


def expected_rest_of_month(rows, today, use=None):
    return sum((part["amount"] for part in monthly_now_parts(rows, today, use)
                if part["expected"] and (part["row"] or {}).get("every") == "month"), Decimal("0"))


def monthly_words(rows, today, use=None):
    """'about $0.90 a month': "about" when any part of it comes from a price list."""
    about = "about " if any(part["expected"] for part in monthly_now_parts(rows, today, use)) else ""
    return f"{about}{money(monthly_now(rows, today, use))} a month"


def status_words(rows, today, use=None):
    """The console's status bar: '$29.38 paid since 27 Oct 2026 · about $0.90 a month'."""
    return f"{money(paid_total(rows, today))} paid since {paid_start(rows, today)} · {monthly_words(rows, today, use)}"


def today_line(rows, today):
    """A one-paragraph plain-language line for docs/services.md."""
    parts = sorted(monthly_now_parts(rows, today), key=lambda part: (part["amount"], part["service"]), reverse=True)
    any_expected = any(part["expected"] for part in parts)
    total = monthly_now(rows, today)
    total_words = ("about " if any_expected else "") + f"{money(total)} a month"
    now_words = _join([_today_part_words(part) for part in parts])

    planned = planned_rows(rows, today)
    planned_words = _join([_planned_words(item) for item in sorted(planned, key=lambda item: item["service"])]) if planned else "none"

    not_monthly = [row for row in _paid_until(rows, today) if row.get("kind") in ("one-off", "refund")]
    not_monthly_words = _join([_not_monthly_words(row) for row in not_monthly]) if not_monthly else "none"
    return (f"**Today we pay: {total_words}**: {now_words}. Planned: {planned_words}. Not monthly: {not_monthly_words}. "
            "Every figure is in [the costs ledger](../evidence/costs_ledger.csv).")


def money(amount):
    """Formats Decimal money as $9.37, or -$9.37 for money that came back."""
    said = _quantize(amount)
    return f"{'-' if said < 0 else ''}${abs(said):.2f}"


def _quantize(amount):
    return Decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP)


def amount(row):
    """A row's amount as a Decimal, below zero for a refund; 0 when it is not a number (problems() says so)."""
    said = row.get("amount") or ""
    found = Decimal(said) if _PLAIN_AMOUNT.fullmatch(said) else Decimal("0")
    return -found if row.get("kind") == "refund" else found


def refund_for(rows, service):
    """The newest refund line of a service, or None."""
    return max((row for row in rows if row.get("kind") == "refund" and row.get("service") == service), key=sort_day, default=None)


def _day(words):
    if not words:
        return None
    try:
        return date.fromisoformat(words)
    except ValueError:
        return None


def _charged(words):
    if not words:
        return None
    if re.fullmatch(r"\d{4}-\d{2}$", words):
        year, month = words.split("-")
        try:
            return date(int(year), int(month), 1)
        except ValueError:
            return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}$", words):
        return _day(words)
    return None


def charged_words(words):
    """'27 Oct 2026', or 'October 2026' for a YYYY-MM date."""
    if re.fullmatch(r"\d{4}-\d{2}$", words or ""):
        charged = _charged(words)
        return charged.strftime("%B %Y") if charged else "bad date"
    charged = _charged(words)
    return f"{charged.day} {charged:%b %Y}" if charged else "bad date"


def day_words(words):
    """'27 Oct 2026' for a YYYY-MM-DD date, or a dash."""
    said = _day(words)
    return f"{said.day} {said:%b %Y}" if said else "–"


def is_planned(row):
    return _is_price_list(row) and not row.get("covers_from")


def sort_day(row):
    """The day a row is dated by: when it was charged, else when it starts; planned rows have none."""
    return _charged(row.get("charged_on")) or _day(row.get("covers_from")) or date.min


def donut_parts(parts):
    """(amount, colour token, words, expected) per service and paid-or-expected, largest first, for console.donut.
    A service that gave back as much as it took, or more, has no part: a ring cannot draw it."""
    grouped = defaultdict(lambda: Decimal("0"))
    for part in parts:
        grouped[(part["service"], part["expected"])] += part["amount"]
    return sorted(((amount, costs_settings.SERVICE_TOKENS.get(service, costs_settings.OTHER_TOKEN),
                    f"{service} {money(amount)}" + (" (price list)" if expected else ""), expected)
                   for (service, expected), amount in grouped.items() if amount > 0), key=lambda part: part[0], reverse=True)


def _is_paid(row):
    return row.get("basis") in costs_settings.PAID_BASES


def _is_price_list(row):
    return row.get("basis") == "price list"


def _paid_until(rows, today):
    kept = []
    for row in rows:
        if not _is_paid(row):
            continue
        charged_on = _charged(row.get("charged_on"))
        if charged_on and charged_on <= today:
            kept.append(row)
    return kept


def paid_this_month_rows(rows, today):
    kept = []
    for row in _paid_until(rows, today):
        charged_on = _charged(row.get("charged_on"))
        if charged_on and charged_on.year == today.year and charged_on.month == today.month:
            kept.append(row)
    return kept


def _covers(row, today):
    start = _day(row.get("covers_from"))
    if start is None:
        return False
    end = _day(row.get("covers_to"))
    return start <= today and (end is None or end >= today)


def _paid_monthly(row):
    months = _covered_months(row)
    return amount(row) / months if months else Decimal("0")


def _price_monthly(row):
    every = row.get("every")
    if every == "month":
        return amount(row)
    if every == "year":
        return amount(row) / Decimal("12")
    return Decimal("0")


def _current_price_rows(rows):
    latest = {}
    for row in rows:
        if not _is_price_list(row):
            continue
        recorded_on = _day(row.get("recorded_on"))
        if recorded_on is None:
            continue
        key = (row.get("service", ""), row.get("item", ""))
        previous = latest.get(key)
        if previous is None or recorded_on >= previous[0]:
            latest[key] = (recorded_on, row)
    return {key: picked[1] for key, picked in latest.items()}


def _today_part_words(part):
    row = part["row"]
    if row is None:
        return f'{part["service"]} {money(part["amount"])} ({part["item"]}, {part["basis"]})'
    about = "about " if part["expected"] else ""
    if part["expected"]:
        return f'{part["service"]} {about}{money(part["amount"])} ({part["item"]}, price list)'
    if row.get("kind") == "recurring":
        months = _covered_months(row)
        period = "year" if months == 12 else "month" if months == 1 else f"{months} months"
        return f'{part["service"]} {money(part["amount"])} ({part["item"]}, {money(amount(row))} a {period}, {row.get("basis")})'
    return f'{part["service"]} {money(part["amount"])} ({part["item"]}, {row.get("basis")})'


def _planned_words(part):
    return f'{part["service"]} {part["item"]}, {money(part["amount"])} a month (price list), from when it is turned on'


def _not_monthly_words(row):
    if row.get("kind") == "refund":
        return f'{row.get("service", "")} refund {money(-amount(row))} ({charged_words(row.get("charged_on"))})'
    line = f'{row.get("service", "")} {money(amount(row))}, one-off ({charged_words(row.get("charged_on"))})'
    if row.get("service") == costs_settings.CREDIT_SERVICE and not costs_settings.CREDIT_SERVICE_CLOSED:
        line += f", whose monthly use the console measures from {costs_settings.CREDIT_SERVICE}'s balance"
    return line


def _covered_months(row):
    start, end = _day(row.get("covers_from")), _day(row.get("covers_to"))
    if not start or not end or end < start:
        return 0
    days = Decimal((end - start).days + 1)
    return int((days / _MONTHS).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _join(parts):
    if not parts:
        return "none"
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return f"{', '.join(parts[:-1])}, and {parts[-1]}"
