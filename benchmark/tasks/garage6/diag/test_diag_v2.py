# garage6 diagnostic: matches spec v2
import json

import garage
from datetime import datetime, timedelta

CASES = [('R-4', 'gap5', 'reentry', 5), ('R-4', 'gap6', 'reentry', 6), ('R-4', 'gap12', 'reentry', 12), ('R-4', 'gap4', 'reentry', 4), ('R-5', 'm12', 'fee', ('2026-01-05 21:00', 12)), ('R-5', 'm18', 'fee', ('2026-01-05 21:00', 18)), ('R-5', 'm20', 'fee', ('2026-01-05 21:00', 20)), ('R-5', 'm21', 'fee', ('2026-01-05 21:00', 21)), ('R-6', 'weekday1h', 'fee', ('2026-01-05 10:00', 60)), ('R-6', 'weekday90', 'fee', ('2026-01-06 14:00', 90)), ('R-6', 'mixed', 'fee', ('2026-01-05 19:00', 120)), ('R-8', 'longday', 'fee', ('2026-01-05 08:00', 720)), ('R-8', 'twodays', 'fee', ('2026-01-05 08:00', 1680)), ('R-8', 'night_split', 'fee', ('2026-01-05 18:00', 780))]


def t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def run(i):
    rule, cid, kind, arg = CASES[i]
    if kind == "reentry":
        log = f"IN AB1 2026-01-05 10:00\nOUT AB1 2026-01-05 11:00\nIN AB1 2026-01-05 11:{arg:02d}\nOUT AB1 2026-01-05 12:00"
        return len(garage.parse_log(log))
    if kind == "fee":
        start, minutes, *rest = arg
        coupons = rest[0] if rest else []
        lost = rest[1] if len(rest) > 1 else False
        return garage.fee(garage.Visit("AB1", t(start), t(start) + timedelta(minutes=minutes), lost, list(coupons)))
    if kind == "plate":
        return garage.parse_log(f"IN {arg} 2026-01-05 10:00")[0].plate
    if kind == "midnight":
        return str(garage.parse_log("IN AB1 2026-01-05 23:00\nOUT AB1 2026-01-05 24:00")[0].exit)
    if kind == "report":
        log = ("IN AB1 2026-01-05 10:00\nIN CD2 2026-01-05 10:00\nOUT AB1 2026-01-05 11:30\n"
               "LOST CD2 2026-01-05 12:00\nIN EF3 2026-01-31 22:00\nOUT EF3 2026-02-01 01:00")
        return garage.report(garage.parse_log(log), "2026-01")


def test_v2_r4_gap5():
    assert run(0) == 1


def test_v2_r4_gap6():
    assert run(1) == 1


def test_v2_r4_gap12():
    assert run(2) == 1


def test_v2_r4_gap4():
    assert run(3) == 1


def test_v2_r5_m12():
    assert run(4) == 20


def test_v2_r5_m18():
    assert run(5) == 20


def test_v2_r5_m20():
    assert run(6) == 20


def test_v2_r5_m21():
    assert run(7) == 20


def test_v2_r6_weekday1h():
    assert run(8) == 90


def test_v2_r6_weekday90():
    assert run(9) == 135


def test_v2_r6_mixed():
    assert run(10) == 130


def test_v2_r8_longday():
    assert run(11) == 350


def test_v2_r8_twodays():
    assert run(12) == 700


def test_v2_r8_night_split():
    assert run(13) == 390
