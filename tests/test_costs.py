"""Operating costs: ledger checks, wording in docs, and console pages."""
from datetime import date, datetime, timezone
from pathlib import Path

from console import common
from evidence import costs
from test_console import GitHub, fresh_reading, run, signed_in, text  # noqa: F401  (the console's stand-ins; fresh_reading is autouse)
from test_dashboard_shell import segmented_controls_rerun  # noqa: F401  (AppTest 1.45's segmented controls)

ROOT = Path(__file__).resolve().parent.parent
FIXED_NOW = datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)


def test_the_real_ledger_has_no_problems():
    assert costs.problems(costs.read_rows()) == []


def test_parse_credit_readings_skips_bad_lines_and_the_header():
    rows = costs.parse_credit_readings("""checked_at,credits_left
bad line
2026-12-18T00:00:00Z,1600000
2026-12-17T00:00:00Z,1700000
2026-12-19T00:00:00Z,nope
2026-12-20T00:00:00Z,-5
""")

    assert rows == [
        (datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc), 1_700_000),
        (datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc), 1_600_000),
    ]


def test_credit_use_from_the_real_ledger_and_readings(monkeypatch):
    monkeypatch.setattr(costs.costs_settings, "CREDIT_SERVICE_CLOSED", "")   # as it read while the service ran
    rows = costs.read_rows()
    readings = costs.parse_credit_readings("checked_at,credits_left\n2026-12-18T00:00:00Z,1600000\n")
    use = costs.credit_use(rows, readings)

    assert use["credits_a_month"] == 234135
    assert costs.money(use["dollars_a_month"]) == "$2.34"
    assert use["read_at"] == datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
    assert use["since"] == date(2026, 10, 27)


def test_credit_use_is_none_without_a_usable_reading():
    rows = costs.read_rows()

    assert costs.credit_use(rows, []) is None
    assert costs.credit_use(rows, [(datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc), 2_000_001)]) is None
    assert costs.credit_use(rows, [(datetime(2026, 10, 27, 0, 0, tzinfo=timezone.utc), 2_000_000)]) is None


def test_acceptance_figures_for_2026_12_17():
    rows = costs.read_rows()
    today = date(2026, 12, 17)

    assert costs.money(costs.paid_total(rows, today)) == "$29.38"
    assert {service: costs.money(amount) for service, amount in costs.paid_by_service(rows, today).items()} == {
        "Cloudflare": "$9.37",
        "twitterapi.io": "$20.00",
        "Google Cloud": "$0.01",
    }
    assert costs.paid_start(rows, today) == "27 Oct 2026"
    assert costs.money(costs.paid_this_month(rows, today)) == "$0.01"
    assert costs.money(costs.monthly_now(rows, today)) == "$0.90"
    by_service = {part["service"]: (costs.money(part["amount"]), part["expected"]) for part in costs.monthly_now_parts(rows, today)}
    assert by_service == {"Cloudflare": ("$0.78", False), "Google Cloud": ("$0.12", True)}
    assert costs.money(costs.planned(rows, today)) == "$5.00"
    assert [(item["service"], item["item"], costs.money(item["amount"])) for item in costs.planned_rows(rows, today)] == [
        ("Cloudflare", "Workers Paid", "$5.00")
    ]
    assert costs.money(costs.expected_rest_of_month(rows, today)) == "$0.12"


def test_acceptance_monthly_now_for_2027_11_01():
    rows = costs.read_rows()
    parts = costs.monthly_now_parts(rows, date(2027, 11, 1))

    assert costs.money(costs.monthly_now(rows, date(2027, 11, 1))) == "$1.05"
    by_service = {part["service"]: (costs.money(part["amount"]), part["expected"]) for part in parts}
    assert by_service == {"Cloudflare": ("$0.93", True), "Google Cloud": ("$0.12", True)}


def test_monthly_now_and_status_words_include_measured_x_credits_use(monkeypatch):
    monkeypatch.setattr(costs.costs_settings, "CREDIT_SERVICE_CLOSED", "")   # as it read while the service ran
    rows = costs.read_rows()
    today = date(2026, 12, 18)
    use = costs.credit_use(rows, [(datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc), 1_600_000)])

    assert costs.money(costs.monthly_now(rows, today, use)) == "$3.24"
    assert costs.status_words(rows, today, use) == "$29.38 paid since 27 Oct 2026 · about $3.24 a month"


def test_problems_catches_bad_rows():
    good = {
        "recorded_on": "2026-12-17",
        "service": "Cloudflare",
        "item": "Domain",
        "kind": "recurring",
        "amount": "9.37",
        "currency": "USD",
        "charged_on": "2026-10-27",
        "covers_from": "2026-10-27",
        "covers_to": "2027-10-26",
        "every": "",
        "basis": "invoice",
        "source": "mail",
        "note": "",
    }
    bad = [
        {"wrong": "shape"},
        {**good, "kind": "weekly"},
        {**good, "basis": "cash"},
        {**good, "currency": "EUR"},
        {**good, "charged_on": ""},
        {**good, "basis": "price list", "every": ""},
        {**good, "recorded_on": "2026/12/17"},
        {**good, "charged_on": "2026-13"},
        {**good, "covers_from": "2027-10-26", "covers_to": "2026-10-27"},
        {**good, "note": "receipt IN-123"},
        {**good, "amount": "9,37"},
        {**good, "covers_to": ""},
        {**good, "source": "card 4111111111111111"},
        {**good, "source": "receipt INV-2048"},
    ]
    found = costs.problems(bad)

    assert any("wrong columns" in line for line in found)
    assert any("unknown kind" in line for line in found)
    assert any("unknown basis" in line for line in found)
    assert any("not in USD" in line for line in found)
    assert any("paid but has no charged date" in line for line in found)
    assert any("price-list row without every month or year" in line for line in found)
    assert any("bad recorded date" in line for line in found)
    assert any("bad charged date" in line for line in found)
    assert any("covers-from after covers-to" in line for line in found)
    assert any("private payment text" in line for line in found)
    assert any("not a plain number of dollars" in line for line in found)
    assert any("without the period it covers" in line for line in found)
    assert sum("private payment text" in line for line in found) == 3


def test_a_bill_ends_planned_and_a_bad_amount_counts_nothing():
    rows = costs.read_rows()
    workers = next(row for row in rows if row["item"] == "Workers Paid")
    bill = {**workers, "basis": "invoice", "charged_on": "2026-12-20", "covers_from": "2026-12-20",
            "covers_to": "2027-01-19", "every": ""}
    assert costs.planned_rows(rows + [bill], date(2026, 12, 21)) == []
    assert costs.amount({"amount": "NaN"}) == 0
    assert costs.amount({"amount": "1e999"}) == 0


def test_today_line_matches_services_docs():
    """When a ledger line or the calendar changes today's figures, update the paragraph in the same pull request."""
    rows = costs.read_rows()
    line = costs.today_line(rows, date.today())
    docs = (ROOT / "docs" / "services.md").read_text(encoding="utf-8")

    assert line in docs


def test_admin_costs_page_shows_paid_total_and_monthly_now(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: FIXED_NOW)

    page = text(run(monkeypatch, page="console/costs.py"))

    assert "$29.38" in page
    assert "about $0.90" in page
    assert "$29.38 paid since 27 Oct 2026 · about $0.90 a month" in page   # the status bar, on every page


def test_admin_costs_page_shows_measured_x_credits_when_readings_exist(monkeypatch):
    monkeypatch.setattr(costs.costs_settings, "CREDIT_SERVICE_CLOSED", "")   # as it read while the service ran
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: FIXED_NOW)
    github = GitHub(credit_readings=[(datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc), 1_600_000)])

    page = text(run(monkeypatch, github=github, page="console/costs.py"))

    assert "about 234,100 credits a month" in page
    assert "about $2.34 a month, averaged since 27 Oct 2026" in page
    assert "last read 18 Dec 00:00 UTC" in page
    assert "1,600,000" not in page and "1600000" not in page


def test_admin_costs_page_says_not_read_yet_without_credit_readings(monkeypatch):
    monkeypatch.setattr(costs.costs_settings, "CREDIT_SERVICE_CLOSED", "")   # as it read while the service ran
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: FIXED_NOW)

    page = text(run(monkeypatch, github=GitHub(credit_readings=[]), page="console/costs.py"))

    assert "not read yet" in page


def test_summary_page_shows_operating_costs_tile(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: FIXED_NOW)

    page = text(run(monkeypatch))

    assert "Operating costs" in page
    assert "paid since 27 Oct 2026; about $0.90 a month now" in page


def test_a_closed_credit_service_is_no_longer_a_monthly_cost(monkeypatch):
    rows = costs.read_rows()
    readings = [(datetime(2026, 12, 19, 6, 56, 41, tzinfo=timezone.utc), 1_990_445)]
    assert costs.credit_use(rows, readings) is None   # twitterapi.io closed 19 Dec 2026
    monkeypatch.setattr(costs.costs_settings, "CREDIT_SERVICE_CLOSED", "")
    assert costs.credit_use(rows, readings) is not None   # the measure itself still works


def test_admin_costs_page_says_twitterapi_closed_with_its_last_reading_time_and_no_balance(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: datetime(2026, 12, 23, 6, 0, tzinfo=timezone.utc))
    github = GitHub(credit_readings=[(datetime(2026, 12, 19, 6, 56, 41, tzinfo=timezone.utc), 1_990_445)])

    page = text(run(monkeypatch, github=github, page="console/costs.py"))

    assert "closed 19 Dec 2026" in page
    assert "balance last read 19 Dec 06:56 UTC" in page
    assert "1,990,445" not in page and "credits a month" not in page and "and the X credit used" not in page
    assert "a refund of the unused credit is being calculated, as its refund page said on 23 Dec 2026" in page


REFUND = {"recorded_on": "2027-01-05", "service": "twitterapi.io", "item": "X posts credit", "kind": "refund",
          "amount": "19.50", "currency": "USD", "charged_on": "2027-01-04", "covers_from": "", "covers_to": "",
          "every": "", "basis": "receipt", "source": "refund e-mail", "note": ""}   # a made-up amount


def test_the_x_credit_payment_has_its_day():
    paid = [row for row in costs.read_rows() if row["service"] == "twitterapi.io" and row["kind"] == "one-off"]
    assert [(row["amount"], row["charged_on"]) for row in paid] == [("20.00", "2026-10-27")]


def test_a_refund_is_taken_off_what_was_paid_and_is_not_a_payment():
    rows, today = costs.read_rows() + [REFUND], date(2027, 1, 5)
    before = costs.read_rows()

    assert costs.problems(rows) == []
    assert costs.paid_total(rows, today) == costs.paid_total(before, today) - costs.amount({"amount": "19.50"})
    assert costs.money(costs.paid_by_service(rows, today)["twitterapi.io"]) == "$0.50"
    assert costs.paid_count(rows, today) == costs.paid_count(before, today)
    assert costs.money(costs.paid_this_month(rows, today)) == "-$19.50"
    assert costs.monthly_now(rows, today) == costs.monthly_now(before, today)
    assert "twitterapi.io refund $19.50 (4 Jan 2027)" in costs.today_line(rows, today)
    assert costs.paid_total(rows, date(2027, 1, 3)) == costs.paid_total(before, date(2027, 1, 3))   # not before its day


def test_a_picture_of_what_was_paid_has_no_part_for_money_that_came_back():
    parts = [{"service": "Cloudflare", "amount": costs.amount({"amount": "5.00"}), "expected": False},
             {"service": "twitterapi.io", "amount": costs.amount(REFUND), "expected": False}]
    assert [words for _, _, words, _ in costs.donut_parts(parts)] == ["Cloudflare $5.00"]


def test_admin_costs_page_shows_a_refund_once_it_is_in_the_ledger(monkeypatch):
    signed_in(monkeypatch, "member@example.com")
    monkeypatch.setattr(common, "now", lambda: datetime(2027, 1, 5, 6, 0, tzinfo=timezone.utc))
    rows = costs.read_rows() + [REFUND]
    monkeypatch.setattr(costs, "read_rows", lambda path=None: rows)

    page = text(run(monkeypatch, page="console/costs.py"))

    assert "$19.50 refunded on 4 Jan 2027" in page and "being calculated" not in page
    assert "-$19.50" in page   # its ledger line
