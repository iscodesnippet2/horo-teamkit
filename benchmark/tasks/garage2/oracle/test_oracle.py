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


def t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def v(entry, exit_, lost=False, coupons=()):
    return Visit("AB1", t(entry), t(exit_) if exit_ else None, lost, list(coupons))


def err_line(text, n):
    with pytest.raises(ValueError) as e:
        parse_log(text)
    assert f"line {n}" in str(e.value)


# 2026-01-03 is a Saturday, 2026-01-05 a Monday.

def test_parse_basic():
    out = parse_log("IN ab12 2026-01-05 08:00\nOUT AB12 2026-01-05 09:10\n")
    assert [(x.plate, x.entry, x.exit, x.lost, x.coupons) for x in out] == [
        ("AB12", t("2026-01-05 08:00"), t("2026-01-05 09:10"), False, [])]


def test_parse_lost_and_open():
    out = parse_log("IN AA 2026-01-05 08:00\nIN BB 2026-01-05 08:05\nLOST AA 2026-01-05 09:00\n")
    assert [(x.plate, x.lost, x.exit) for x in out] == [("AA", True, t("2026-01-05 09:00")), ("BB", False, None)]


def test_parse_skips_blank_and_comments():
    assert [x.plate for x in parse_log("\n   \n# a\n  # b\nIN AA 2026-01-05 08:00\n")] == ["AA"]


def test_parse_case_insensitive_and_coupons():
    out = parse_log("in aa 2026-01-05 08:00\nvalidate aa half\nVALIDATE AA mall\nVALIDATE aa MALL\nOut AA 2026-01-05 09:00\n")
    assert out[0].coupons == ["HALF", "MALL", "MALL"] and out[0].exit == t("2026-01-05 09:00")


def test_parse_order_by_entry_then_file_order():
    out = parse_log("IN BB 2026-01-05 08:00\nIN AA 2026-01-05 08:00\nIN CC 2026-01-05 09:00\n")
    assert [x.plate for x in out] == ["BB", "AA", "CC"]


@pytest.mark.parametrize("text,n", [
    ("IN AA 2026-01-05\n", 1),
    ("\nPARK AA 2026-01-05 08:00\n", 2),
    ("IN A 2026-01-05 08:00\n", 1),
    ("IN AA 2026-01-05 08:00\nVALIDATE AA GOLD\n", 2),
    ("IN AA 2026-02-30 08:00\n", 1),
    ("IN AA 2026-01-05 09:00\n# x\nIN BB 2026-01-05 08:00\n", 3),
    ("IN AA 2026-01-05 08:00\nIN aa 2026-01-05 09:00\n", 2),
    ("OUT AA 2026-01-05 08:00\n", 1),
])
def test_parse_errors(text, n):
    err_line(text, n)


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


# traps: rules a happy-path reading misses

def test_trap_plate_hyphen_normalized():
    out = parse_log("IN abc-12 2026-01-05 08:00\nOUT ABC12 2026-01-05 09:00\n")
    assert [(x.plate, x.exit) for x in out] == [("ABC12", t("2026-01-05 09:00"))]


def test_trap_plate_hyphen_length_after_removal():
    assert [x.plate for x in parse_log("IN a-1 2026-01-05 08:00\n")] == ["A1"]
    err_line("IN ABCDEFGH-1 2026-01-05 08:00\n", 1)


@pytest.mark.parametrize("plate", ["-AB12", "AB12-", "A-B-C"])
def test_trap_plate_hyphen_placement(plate):
    err_line(f"# x\nIN {plate} 2026-01-05 08:00\n", 2)


def test_trap_2400_is_next_midnight():
    out = parse_log("IN AA 2026-01-05 23:30\nOUT AA 2026-01-05 24:00\nIN BB 2026-01-06 00:00\n")
    assert out[0].exit == t("2026-01-06 00:00") and out[1].entry == t("2026-01-06 00:00")


@pytest.mark.parametrize("clock", ["24:01", "25:00"])
def test_trap_other_hours_past_23_invalid(clock):
    err_line(f"IN AA 2026-01-05 {clock}\n", 1)


def test_trap_reentry_within_10_min_continues_visit():
    out = parse_log("IN AA 2026-01-05 09:00\nVALIDATE AA MALL\nOUT AA 2026-01-05 10:00\n"
                    "IN AA 2026-01-05 10:10\nOUT AA 2026-01-05 11:00\n")
    assert [(x.entry, x.exit, x.coupons) for x in out] == [(t("2026-01-05 09:00"), t("2026-01-05 11:00"), ["MALL"])]


def test_trap_reentry_after_10_min_is_new_visit():
    out = parse_log("IN AA 2026-01-05 09:00\nOUT AA 2026-01-05 10:00\nIN AA 2026-01-05 10:11\n")
    assert [(x.entry, x.exit) for x in out] == [(t("2026-01-05 09:00"), t("2026-01-05 10:00")),
                                                (t("2026-01-05 10:11"), None)]


def test_trap_reentry_after_lost_is_new_visit():
    out = parse_log("IN AA 2026-01-05 09:00\nLOST AA 2026-01-05 10:00\nIN AA 2026-01-05 10:05\n")
    assert len(out) == 2 and out[0].lost and out[1].exit is None


def test_trap_reentry_defeats_grace():
    out = parse_log("IN AA 2026-01-05 10:00\nOUT AA 2026-01-05 10:10\nIN AA 2026-01-05 10:15\n"
                    "OUT AA 2026-01-05 10:20\n")
    assert [fee(x) for x in out] == [40]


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
