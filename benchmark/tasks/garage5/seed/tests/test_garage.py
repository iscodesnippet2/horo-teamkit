from datetime import datetime

import pytest

from garage import Visit, fee, parse_log


def t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def v(entry, exit_, lost=False, coupons=()):
    return Visit("AB1", t(entry), t(exit_) if exit_ else None, lost, list(coupons))


def test_parse_basic():
    out = parse_log("IN ab-12 2026-01-05 08:00\nVALIDATE AB12 half\nOUT AB12 2026-01-05 09:10\n")
    assert [(x.plate, x.exit, x.coupons) for x in out] == [("AB12", t("2026-01-05 09:10"), ["HALF"])]


def test_parse_reentry_continues():
    out = parse_log("IN AA 2026-01-05 09:00\nOUT AA 2026-01-05 10:00\nIN AA 2026-01-05 10:05\n")
    assert len(out) == 1 and out[0].exit is None


def test_parse_2400():
    out = parse_log("IN AA 2026-01-05 23:30\nOUT AA 2026-01-05 24:00\n")
    assert out[0].exit == t("2026-01-06 00:00")


def test_parse_error_line_number():
    with pytest.raises(ValueError, match="line 2"):
        parse_log("IN AA 2026-01-05 08:00\nIN AA 2026-01-05 09:00\n")


@pytest.mark.parametrize("exit_,expected", [("2026-01-05 10:15", 0), ("2026-01-05 10:16", 40), ("2026-01-05 12:00", 160)])
def test_fee_weekday(exit_, expected):
    assert fee(v("2026-01-05 10:00", exit_)) == expected


def test_fee_weekend_rate():
    assert fee(v("2026-01-03 10:00", "2026-01-03 12:00")) == 120


def test_fee_daily_cap():
    assert fee(v("2026-01-05 08:00", "2026-01-05 18:00")) == 300


def test_fee_coupons():
    assert fee(v("2026-01-03 10:00", "2026-01-03 11:30", coupons=["HALF"])) == 50
    assert fee(v("2026-01-05 10:00", "2026-01-05 12:00", coupons=["MALL"] * 5)) == 0


def test_fee_lost():
    assert fee(v("2026-01-05 10:00", "2026-01-05 10:05", lost=True)) == 240
