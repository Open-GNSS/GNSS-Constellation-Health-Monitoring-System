"""Costs: what OpenGNSS has paid, what it pays each month, and where each figure comes from.

Everything is read from the append-only ledger evidence/costs_ledger.csv (evidence/costs.py does the sums). Money paid
(an invoice, a receipt, the founder's word, a provider's API) and money expected (a price list) are kept apart: in the
pictures an expected part is drawn lighter, and the words say "price list".
"""
from html import escape

import streamlit as st

from console import common, pages
from evidence import costs, costs_settings
from ui import console

PAGE = pages.COSTS

rows = costs.read_rows()
today = common.now().date()
since = costs.paid_start(rows, today)
paid_count = costs.paid_count(rows, today)
monthly_parts = costs.monthly_now_parts(rows, today)
planned_items = costs.planned_rows(rows, today)
month_expected = costs.expected_rest_of_month(rows, today)
month_parts = ([{"service": service, "amount": amount, "expected": False}
                for service, amount in costs.paid_by_service(costs.paid_this_month_rows(rows, today), today).items()]
               + [part for part in monthly_parts if part["expected"] and part["row"].get("every") == "month"])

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


with body:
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
        console.tile("info", "Each month now", "", costs.monthly_words(rows, today).removesuffix(" a month"),
                     "the share of each bill that falls in one month"
                     + "".join(f"; {p['service']} {p['item']} adds {costs.money(p['amount'])} from when it is turned on"
                               for p in planned_items),
                     console.donut(costs.donut_parts(monthly_parts), "Each month now, by service")),
    ]), right=f"for {today.day} {today:%b %Y}"))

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
