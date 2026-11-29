from datetime import datetime

import pytest

import garage


# Looked up per call: a module missing one function loses only that function's tests.
def Visit(*args):
    return garage.Visit(*args)


def fee(visit):
    return garage.fee(visit)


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
