# garage6 oracle (v3)
import json

import garage
from datetime import datetime, timedelta

CASES = [('R-4', 'gap5', 'reentry', 5), ('R-4', 'gap6', 'reentry', 6), ('R-4', 'gap12', 'reentry', 12), ('R-4', 'gap4', 'reentry', 4), ('R-5', 'm12', 'fee', ('2026-01-05 21:00', 12)), ('R-5', 'm18', 'fee', ('2026-01-05 21:00', 18)), ('R-5', 'm20', 'fee', ('2026-01-05 21:00', 20)), ('R-5', 'm21', 'fee', ('2026-01-05 21:00', 21)), ('R-6', 'weekday1h', 'fee', ('2026-01-05 10:00', 60)), ('R-6', 'weekday90', 'fee', ('2026-01-06 14:00', 90)), ('R-6', 'mixed', 'fee', ('2026-01-05 19:00', 120)), ('R-8', 'longday', 'fee', ('2026-01-05 08:00', 720)), ('R-8', 'twodays', 'fee', ('2026-01-05 08:00', 1680)), ('R-8', 'night_split', 'fee', ('2026-01-05 18:00', 780)), ('base', 'weekend1h', 'fee', ('2026-01-03 10:00', 60)), ('base', 'night1h', 'fee', ('2026-01-05 22:00', 60)), ('base', 'free1h', 'fee', ('2026-01-03 10:00', 90, ['FREE1H'])), ('base', 'half', 'fee', ('2026-01-03 10:00', 90, ['HALF'])), ('base', 'mall', 'fee', ('2026-01-03 22:00', 180, ['MALL', 'MALL'])), ('base', 'lost_short', 'fee', ('2026-01-05 22:00', 5, [], True)), ('base', 'plate', 'plate', 'abc-12'), ('base', 'midnight', 'midnight', None), ('base', 'report', 'report', None)]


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


def test_r4_gap5():
    assert run(0) == 1


def test_r4_gap6():
    assert run(1) == 2


def test_r4_gap12():
    assert run(2) == 2


def test_r4_gap4():
    assert run(3) == 1


def test_r5_m12():
    assert run(4) == 0


def test_r5_m18():
    assert run(5) == 0


def test_r5_m20():
    assert run(6) == 0


def test_r5_m21():
    assert run(7) == 20


def test_r6_weekday1h():
    assert run(8) == 100


def test_r6_weekday90():
    assert run(9) == 150


def test_r6_mixed():
    assert run(10) == 140


def test_r8_longday():
    assert run(11) == 280


def test_r8_twodays():
    assert run(12) == 560


def test_r8_night_split():
    assert run(13) == 320


def test_base_weekend1h():
    assert run(14) == 60


def test_base_night1h():
    assert run(15) == 40


def test_base_free1h():
    assert run(16) == 30


def test_base_half():
    assert run(17) == 50


def test_base_mall():
    assert run(18) == 0


def test_base_lost_short():
    assert run(19) == 220


def test_base_plate():
    assert run(20) == 'ABC12'


def test_base_midnight():
    assert run(21) == '2026-01-06 00:00:00'


def test_base_report():
    assert run(22) == {'visits': 2, 'revenue': 550, 'lost': 1, 'top_plate': 'CD2', 'by_day': {'2026-01-05': 550}}
