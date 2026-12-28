"""Costs: what OpenGNSS has paid, what it pays each month, and where each figure comes from.

Everything is read from the append-only ledger evidence/costs_ledger.csv (evidence/costs.py does the sums). Money paid
(an invoice, a receipt, the founder's word, a provider's API) and money expected (a price list) are kept apart: in the
pictures an expected part is drawn lighter, and the words say "price list".
"""
from html import escape

import streamlit as st

from console import common, pages
from evidence import costs, costs_settings, news_engine
from ui import console

PAGE = pages.COSTS

seen = common.read_page(PAGE.path)
rows = costs.read_rows()
today = common.now().date()
since = costs.paid_start(rows, today)
paid_count = costs.paid_count(rows, today)
use = costs.credit_use(rows, seen.get("credit_readings", []))
monthly_parts = costs.monthly_now_parts(rows, today, use)
planned_items = costs.planned_rows(rows, today)
month_expected = costs.expected_rest_of_month(rows, today, use)
month_parts = ([{"service": service, "amount": amount, "expected": False}
                for service, amount in costs.paid_by_service(costs.paid_this_month_rows(rows, today), today).items()]
               + [part for part in monthly_parts if part["expected"] and (part["row"] or {}).get("every") == "month"])

body, actions = common.layout(PAGE.path, "What OpenGNSS has paid, what it pays each month, and where each figure comes from.")


def amount_words(row):
    amount = costs.money(costs.amount(row))
    if row.get("basis") != "price list":
        return amount
    return f"about {amount} a {row.get('every')}" if row.get("every") in ("month", "year") else f"about {amount}"


def covers_words(row):
    start, end = row.get("covers_from"), row.get("covers_to")
    if start and end:
        return f"{costs.day_words(start)} – {costs.day_words(end)}"
    if start:
        return f"from {costs.day_words(start)}"
    return "when it is turned on" if costs.is_planned(row) else "–"


def item_html(row):
    item = escape(row.get("item", ""))
    return f'<span title="{escape(row.get("note", ""), quote=True)}">{item}</span>' if row.get("note") else item


def from_html(row):
    source = f'<br><span class="muted">{escape(row.get("source", ""))}</span>' if row.get("source") else ""
    return escape(row.get("basis", "")) + source


def credits_tile(use_reading, readings):
    if costs_settings.CREDIT_SERVICE_CLOSED:   # its balance is gone with it: say when it was last read, never a figure
        closed = costs.day_words(costs_settings.CREDIT_SERVICE_CLOSED)
        last = f"balance last read {console.when(max(readings)[0])} UTC" if readings else "balance never read"
        back = costs.refund_for(rows, costs_settings.CREDIT_SERVICE)
        refund = (f"{costs.money(-costs.amount(back))} refunded on {costs.charged_words(back.get('charged_on'))}" if back else
                  "a refund of the unused credit is being calculated, as its refund page said on "
                  f"{costs.day_words(costs_settings.CREDIT_REFUND_SEEN)}")
        return console.tile("info", "X posts (twitterapi.io)", "", f"closed {closed}",
                            f"twitterapi.io shut down for good; X is no longer read; {last}; {refund}")
    if not use_reading:
        return console.tile("info", "X posts (twitterapi.io)", "", "not read yet",
                            "the archive's next X run reads twitterapi.io's balance")
    rounded_credits = ((use_reading["credits_a_month"] + 50) // 100) * 100
    since_words = costs.day_words(use_reading["since"].isoformat())
    last_read = f"{console.when(use_reading['read_at'])} UTC"
    return console.tile(
        "info",
        "X posts (twitterapi.io)",
        "",
        f"about {rounded_credits:,} credits a month",
        f"about {costs.money(use_reading['dollars_a_month'])} a month, averaged since {since_words} from "
        f"twitterapi.io's balance, last read {last_read}",
    )


def news_tile():
    """What AI news reading cost this month, from the news engine's own record: no figure of it is kept here."""
    record, trouble = common.news_record()
    if trouble:
        return console.tile("info", "News read by AI", "", "not known", trouble)
    return console.tile("info", "News read by AI", "", f"${news_engine.month_cost(record, common.now()):.4f}",
                        f"{today:%B %Y}, from the news engine's own record; not in the totals above, as it is paid from Sumanth's own DeepSeek account")


with body:
    for problem in seen["problems"]:
        st.html(console.notice(problem, "warn"))
    for problem in costs.problems(rows):
        st.html(console.notice(problem, "warn"))
    st.html(console.hero(costs.money(costs.paid_total(rows, today)), f"paid since {since}", "info"))

    st.html(console.section("At a glance", console.tiles([
        console.tile("info", "Paid, by service", "", f"{paid_count} payment{'' if paid_count == 1 else 's'}",
                     f"since {since}",
                     console.donut(costs.donut_parts([{"service": s, "amount": a, "expected": False}
                                                      for s, a in costs.paid_by_service(rows, today).items()]),
                                   "Paid by service")),
        console.tile("info", "This month so far", "", costs.money(costs.paid_this_month(rows, today)),
                     f"{today:%B %Y}; about {costs.money(month_expected)} more expected from the price list"
                     if month_expected else f"{today:%B %Y}",
                     console.donut(costs.donut_parts(month_parts), "Paid and expected this month")),
        console.tile("info", "Each month now", "", costs.monthly_words(rows, today, use).removesuffix(" a month"),
                     "each bill's share of one month" + (", and the X credit used" if use else "")
                     + "".join(f"; {p['service']} {p['item']} adds {costs.money(p['amount'])} from when it is turned on"
                               for p in planned_items),
                     console.donut(costs.donut_parts(monthly_parts), "Each month now, by service")),
        credits_tile(use, seen.get("credit_readings", [])),
        news_tile(),
    ], columns=2), right=f"for {today.day} {today:%b %Y}"))

    # paid lines first, newest first; then the price list, planned lines last
    ordered = sorted(rows, key=lambda row: (row.get("basis", "") == "price list", costs.is_planned(row),
                                            -costs.sort_day(row).toordinal()))
    st.html(console.section("Ledger", console.list_view(
        ["Date", "Service", "Item", "Kind", "Amount", "Covers", "From"],
        [[escape(costs.charged_words(row.get("charged_on", "")) if row.get("charged_on") else costs.day_words(row.get("covers_from"))),
          escape(row.get("service", "")), item_html(row), escape(row.get("kind", "")), escape(amount_words(row)), escape(covers_words(row)),
          from_html(row)] for row in ordered], numeric=("Amount",)),
        right="every line in evidence/costs_ledger.csv", flush=True))
    st.html(console.notice(costs_settings.NOT_COUNTED, "info"))

with actions:
    st.html('<p class="c-actions-sub">On GitHub</p>')
    st.link_button("The ledger on GitHub", costs_settings.LEDGER_URL, icon=":material/open_in_new:")
    st.caption(costs_settings.HOW_TO_ADD)
