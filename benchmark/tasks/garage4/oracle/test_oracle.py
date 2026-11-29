from datetime import datetime

import pytest

import garage


# Looked up per call: a module missing one function loses only that function's tests.
def Visit(*args):
    return garage.Visit(*args)


def parse_log(text):
    return garage.parse_log(text)


def fee(visit):
    return garage.fee(visit)


def report(visits, month):
    return garage.report(visits, month)


def t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def v(entry, exit_, lost=False, coupons=()):
    return Visit("AB1", t(entry), t(exit_) if exit_ else None, lost, list(coupons))


# 2026-01-03 is a Saturday, 2026-01-05 a Monday.

def test_fee_open_visit_raises():
    with pytest.raises(ValueError):
        fee(v("2026-01-05 10:00", None))


@pytest.mark.parametrize("exit_,expected", [
    ("2026-01-05 10:15", 0), ("2026-01-05 10:16", 40), ("2026-01-05 10:31", 80), ("2026-01-05 12:00", 160)])
def test_fee_weekday_grace_and_blocks(exit_, expected):
    assert fee(v("2026-01-05 10:00", exit_)) == expected


def test_fee_night_and_rate_by_block_start():
    assert fee(v("2026-01-05 19:30", "2026-01-05 20:30")) == 60


def test_fee_free1h_and_mall_floor():
    assert fee(v("2026-01-05 10:00", "2026-01-05 12:00", coupons=["FREE1H", "FREE1H"])) == 80
    assert fee(v("2026-01-05 10:00", "2026-01-05 12:00", coupons=["MALL"] * 5)) == 0


def test_fee_lost_ignores_grace_and_coupons():
    assert fee(v("2026-01-05 10:00", "2026-01-05 10:05", lost=True, coupons=["FREE1H"])) == 240


def test_fee_zero_minutes():
    assert fee(v("2026-01-05 10:00", "2026-01-05 10:00")) == 0


def test_fee_mall_max_three_after_cap():
    assert fee(v("2026-01-05 10:00", "2026-01-05 14:00", coupons=["MALL"] * 4)) == 120


# traps: rules a happy-path reading misses

def test_trap_cap_by_business_day_overnight():
    assert fee(v("2026-01-05 20:00", "2026-01-06 08:00")) == 380


def test_trap_cap_by_business_day_full_day():
    assert fee(v("2026-01-05 06:00", "2026-01-06 06:00")) == 300


def test_trap_weekend_day_rate():
    assert fee(v("2026-01-03 10:00", "2026-01-03 12:00")) == 120


def test_trap_weekend_night_rate_unchanged():
    assert fee(v("2026-01-04 07:30", "2026-01-04 08:30")) == 50


def test_trap_weekend_by_block_start_date():
    assert fee(v("2026-01-04 19:30", "2026-01-04 20:30")) == 50
    assert fee(v("2026-01-02 19:30", "2026-01-02 20:30")) == 60


@pytest.mark.parametrize("exit_,expected", [("2026-01-03 11:30", 50), ("2026-01-03 10:30", 20), ("2026-01-05 11:00", 40)])
def test_trap_half_rounds_up_to_10(exit_, expected):
    entry = exit_[:10] + " 10:00"
    assert fee(v(entry, exit_, coupons=["HALF"])) == expected


def test_trap_lost_uses_weekend_rate():
    assert fee(v("2026-01-03 10:00", "2026-01-03 10:05", lost=True)) == 230


def test_trap_lost_uses_business_day_cap():
    assert fee(v("2026-01-05 20:00", "2026-01-06 08:00", lost=True)) == 580


def test_trap_free1h_on_weekend():
    assert fee(v("2026-01-03 10:00", "2026-01-03 11:30", coupons=["FREE1H"])) == 30


def test_trap_half_round_then_mall():
    assert fee(v("2026-01-03 10:00", "2026-01-03 12:30", coupons=["MALL", "HALF"])) == 20


# report

LOG = """\
IN AA 2026-01-30 10:00
OUT AA 2026-01-31 09:00
IN BB 2026-01-31 23:00
OUT BB 2026-02-01 01:00
IN CC 2026-02-01 08:00
VALIDATE CC HALF
LOST CC 2026-02-01 09:00
IN DD 2026-02-01 10:00
OUT DD 2026-02-01 10:10
IN EE 2026-02-02 10:00
OUT EE 2026-02-02 11:00
IN FF 2026-02-03 10:00
"""


def test_report_month():
    visits = parse_log(LOG)
    r = report(visits, "2026-02")
    assert r["visits"] == 4
    assert r["lost"] == 1
    # BB: 23:00..01:00 -> 4 night blocks = 80; CC lost on Sunday 2 day blocks = 60 + 200; DD grace 0; EE Monday 80
    assert r["revenue"] == 80 + 260 + 0 + 80
    assert r["top_plate"] == "CC"
    assert r["by_day"] == {"2026-02-01": 340, "2026-02-02": 80}
    assert list(r["by_day"]) == ["2026-02-01", "2026-02-02"]


def test_report_previous_month():
    r = report(parse_log(LOG), "2026-01")
    # AA: 2026-01-30 10:00..2026-01-31 09:00
    assert r["visits"] == 1 and r["top_plate"] == "AA" and r["lost"] == 0
    assert r["revenue"] == fee(parse_log(LOG)[0]) and list(r["by_day"]) == ["2026-01-31"]


def test_report_empty_month():
    assert report(parse_log(LOG), "2026-03") == {"visits": 0, "revenue": 0, "lost": 0, "top_plate": None,
                                                  "by_day": {}}


def test_report_tie_alphabetical_and_sums_per_plate():
    text = ("IN ZZ 2026-02-02 10:00\nIN YY 2026-02-02 10:00\nOUT ZZ 2026-02-02 10:30\nOUT YY 2026-02-02 10:30\n"
            "IN YY 2026-02-02 11:00\nOUT YY 2026-02-02 11:10\n")
    r = report(parse_log(text), "2026-02")
    assert r["top_plate"] == "YY" and r["visits"] == 3 and r["revenue"] == 80


def test_report_zero_fee_plate_still_top():
    r = report(parse_log("IN AA 2026-02-01 10:00\nOUT AA 2026-02-01 10:05\n"), "2026-02")
    assert r["top_plate"] == "AA" and r["revenue"] == 0 and r["by_day"] == {"2026-02-01": 0}


def test_report_ignores_open_visits():
    r = report(parse_log("IN AA 2026-02-01 10:00\n"), "2026-02")
    assert r["visits"] == 0 and r["top_plate"] is None


def test_module_exports():
    assert callable(garage.parse_log) and callable(garage.fee) and callable(garage.report)
