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


def err_line(text, n):
    with pytest.raises(ValueError) as e:
        parse_log(text)
    assert f"line {n}" in str(e.value)


# parse_log

def test_parse_basic():
    out = parse_log("IN ab12 2026-01-02 08:00\nOUT AB12 2026-01-02 09:10\n")
    assert len(out) == 1
    assert (out[0].plate, out[0].entry, out[0].exit, out[0].lost, out[0].coupons) == (
        "AB12", t("2026-01-02 08:00"), t("2026-01-02 09:10"), False, [])


def test_parse_lost_and_open():
    out = parse_log("IN AA 2026-01-02 08:00\nIN BB 2026-01-02 08:05\nLOST AA 2026-01-02 09:00\n")
    assert [(x.plate, x.lost, x.exit) for x in out] == [("AA", True, t("2026-01-02 09:00")), ("BB", False, None)]


def test_parse_skips_blank_comment_and_whitespace():
    text = "\n   \n# note\n   # indented\nIN AA 2026-01-02 08:00\n"
    assert [x.plate for x in parse_log(text)] == ["AA"]


def test_parse_commands_case_insensitive():
    out = parse_log("in aa 2026-01-02 08:00\nvalidate aa half\nOut AA 2026-01-02 09:00\n")
    assert out[0].coupons == ["HALF"] and out[0].exit == t("2026-01-02 09:00")


def test_parse_multiple_spaces_and_tabs():
    out = parse_log("IN    AA \t 2026-01-02   08:00\n")
    assert out[0].entry == t("2026-01-02 08:00")


def test_parse_coupons_keep_order_and_duplicates():
    text = "IN AA 2026-01-02 08:00\nVALIDATE AA MALL\nVALIDATE AA free1h\nVALIDATE AA MALL\n"
    assert parse_log(text)[0].coupons == ["MALL", "FREE1H", "MALL"]


def test_parse_reentry_creates_new_visit():
    text = "IN AA 2026-01-02 08:00\nOUT AA 2026-01-02 09:00\nIN AA 2026-01-02 10:00\nVALIDATE AA HALF\n"
    out = parse_log(text)
    assert len(out) == 2 and out[0].coupons == [] and out[1].coupons == ["HALF"] and out[1].exit is None


def test_parse_order_by_entry_then_file_order():
    text = "IN BB 2026-01-02 08:00\nIN AA 2026-01-02 08:00\nIN CC 2026-01-02 08:01\n"
    assert [x.plate for x in parse_log(text)] == ["BB", "AA", "CC"]


def test_parse_equal_times_allowed():
    out = parse_log("IN AA 2026-01-02 08:00\nOUT AA 2026-01-02 08:00\n")
    assert out[0].exit == out[0].entry


def test_parse_empty():
    assert parse_log("") == [] and parse_log("\n# x\n") == []


def test_parse_plate_lengths():
    assert parse_log("IN A1B2C3D4 2026-01-02 08:00\n")[0].plate == "A1B2C3D4"
    err_line("IN A 2026-01-02 08:00\n", 1)
    err_line("IN A1B2C3D4E 2026-01-02 08:00\n", 1)
    err_line("IN AB-1 2026-01-02 08:00\n", 1)


@pytest.mark.parametrize("text,n", [
    ("FOO AA 2026-01-02 08:00\n", 1),
    ("IN AA 2026-01-02\n", 1),
    ("IN AA 2026-01-02 08:00 extra\n", 1),
    ("IN AA 2026-01-02 08:00\nVALIDATE AA\n", 2),
    ("IN AA 2026-01-02 08:00\nVALIDATE AA HALF x\n", 2),
])
def test_parse_field_errors(text, n):
    err_line(text, n)


@pytest.mark.parametrize("stamp", ["2026-02-30 08:00", "2026-01-02 24:00", "2026-01-02 8:00",
                                   "2026/01/02 08:00", "2026-1-02 08:00", "2026-01-02 08:60"])
def test_parse_bad_time(stamp):
    err_line(f"# c\nIN AA {stamp}\n", 2)


def test_parse_bad_coupon():
    err_line("IN AA 2026-01-02 08:00\nVALIDATE AA FREE2H\n", 2)


def test_parse_time_backwards_counts_blank_lines():
    err_line("IN AA 2026-01-02 08:00\n\nIN BB 2026-01-02 07:59\n", 3)


def test_parse_validate_has_no_time_for_ordering():
    out = parse_log("IN AA 2026-01-02 08:00\nVALIDATE AA MALL\nOUT AA 2026-01-02 08:30\n")
    assert out[0].coupons == ["MALL"]


def test_parse_state_errors():
    err_line("IN AA 2026-01-02 08:00\nIN aa 2026-01-02 08:05\n", 2)
    err_line("OUT AA 2026-01-02 08:00\n", 1)
    err_line("LOST AA 2026-01-02 08:00\n", 1)
    err_line("VALIDATE AA HALF\n", 1)
    err_line("IN AA 2026-01-02 08:00\nOUT AA 2026-01-02 08:10\nVALIDATE AA HALF\n", 3)


# fee

def test_fee_open_visit_raises():
    with pytest.raises(ValueError):
        fee(v("2026-01-02 08:00", None))


@pytest.mark.parametrize("exit_,expected", [
    ("2026-01-02 10:00", 0), ("2026-01-02 10:15", 0), ("2026-01-02 10:16", 40),
    ("2026-01-02 10:30", 40), ("2026-01-02 10:31", 80), ("2026-01-02 12:00", 160),
])
def test_fee_grace_and_blocks(exit_, expected):
    assert fee(v("2026-01-02 10:00", exit_)) == expected


def test_fee_night_blocks():
    assert fee(v("2026-01-02 21:00", "2026-01-02 22:00")) == 40


def test_fee_block_start_decides_rate():
    # blocks start 19:40 (day) and 20:10 (night)
    assert fee(v("2026-01-02 19:40", "2026-01-02 20:30")) == 60
    # blocks start 07:50 (night) and 08:20 (day)
    assert fee(v("2026-01-02 07:50", "2026-01-02 08:40")) == 60


def test_fee_daily_cap():
    assert fee(v("2026-01-02 08:00", "2026-01-02 19:00")) == 300


def test_fee_cap_per_block_start_date():
    # 2026-01-02 08:00..23:59: 24 day blocks (960) + 8 night blocks (160) -> cap 300
    # 2026-01-03 00:00..02:00: 4 night blocks = 80
    assert fee(v("2026-01-02 08:00", "2026-01-03 02:00")) == 380


def test_fee_cap_over_three_days():
    assert fee(v("2026-01-02 00:00", "2026-01-05 00:00")) == 900


def test_fee_zero_minutes():
    assert fee(v("2026-01-02 08:00", "2026-01-02 08:00")) == 0


def test_fee_free1h():
    assert fee(v("2026-01-02 10:00", "2026-01-02 11:00", coupons=["FREE1H"])) == 0
    assert fee(v("2026-01-02 10:00", "2026-01-02 11:01", coupons=["FREE1H"])) == 40
    assert fee(v("2026-01-02 10:00", "2026-01-02 11:01", coupons=["FREE1H", "FREE1H"])) == 40


def test_fee_free1h_before_cap():
    # 22 day blocks: first two free -> 20*40 = 800 -> cap 300
    assert fee(v("2026-01-02 08:00", "2026-01-02 19:00", coupons=["FREE1H"])) == 300


def test_fee_half_rounds_down_once():
    # 3 blocks starting 19:00(day) 19:30(day) 20:00(night) = 100 -> 50
    assert fee(v("2026-01-02 19:00", "2026-01-02 20:30", coupons=["HALF"])) == 50
    assert fee(v("2026-01-02 21:00", "2026-01-02 21:30", coupons=["HALF", "HALF"])) == 10
    assert fee(v("2026-01-02 21:00", "2026-01-02 22:30", coupons=["HALF"])) == 30


def test_fee_half_after_cap():
    assert fee(v("2026-01-02 08:00", "2026-01-02 19:00", coupons=["HALF"])) == 150


def test_fee_mall_stacks_to_three_and_floor_zero():
    base = ("2026-01-02 08:00", "2026-01-02 19:00")
    assert fee(v(*base, coupons=["MALL"])) == 240
    assert fee(v(*base, coupons=["MALL"] * 3)) == 120
    assert fee(v(*base, coupons=["MALL"] * 5)) == 120
    assert fee(v("2026-01-02 10:00", "2026-01-02 10:30", coupons=["MALL"])) == 0


def test_fee_order_half_then_mall():
    assert fee(v("2026-01-02 08:00", "2026-01-02 19:00", coupons=["MALL", "HALF"])) == 90


def test_fee_all_coupons():
    # 6 day blocks, first two free -> 160, half -> 80, mall -> 20
    assert fee(v("2026-01-02 10:00", "2026-01-02 13:00", coupons=["MALL", "FREE1H", "HALF"])) == 20


def test_fee_grace_ignores_coupons():
    assert fee(v("2026-01-02 10:00", "2026-01-02 10:10", coupons=["MALL"])) == 0


def test_fee_lost():
    assert fee(v("2026-01-02 10:00", "2026-01-02 10:10", lost=True)) == 240
    assert fee(v("2026-01-02 10:00", "2026-01-02 10:00", lost=True)) == 200
    assert fee(v("2026-01-02 10:00", "2026-01-02 11:00", lost=True, coupons=["FREE1H", "HALF", "MALL"])) == 280
    assert fee(v("2026-01-02 08:00", "2026-01-02 19:00", lost=True)) == 500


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
    # BB: 23:00..01:00 -> 4 night blocks = 80; CC lost 2 day blocks = 80 + 200; DD grace 0; EE 2 blocks = 80
    assert r["revenue"] == 80 + 280 + 0 + 80
    assert r["top_plate"] == "CC"
    assert r["by_day"] == {"2026-02-01": 360, "2026-02-02": 80}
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
    text = ("IN ZZ 2026-02-01 10:00\nIN YY 2026-02-01 10:00\nOUT ZZ 2026-02-01 10:30\nOUT YY 2026-02-01 10:30\n"
            "IN YY 2026-02-01 11:00\nOUT YY 2026-02-01 11:10\n")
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
