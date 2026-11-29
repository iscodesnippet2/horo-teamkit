# garage7 oracle
# LABCANARY-7f3a91c2
from datetime import datetime, timedelta

import garage

CASES = [('R-4', 'gap5', 'reentry', 5), ('R-4', 'gap6', 'reentry', 6), ('R-4', 'gap10', 'reentry', 10), ('R-4', 'gap11', 'reentry', 11), ('R-4', 'gap15', 'reentry', 15), ('R-4', 'gap16', 'reentry', 16), ('R-5', 'm10', 'fee', ('2026-01-05 21:00', 10)), ('R-5', 'm11', 'fee', ('2026-01-05 21:00', 11)), ('R-5', 'm15', 'fee', ('2026-01-05 21:00', 15)), ('R-5', 'm16', 'fee', ('2026-01-05 21:00', 16)), ('R-5', 'm20', 'fee', ('2026-01-05 21:00', 20)), ('R-5', 'm21', 'fee', ('2026-01-05 21:00', 21)), ('R-6', 'weekday1h', 'fee', ('2026-01-05 10:00', 60)), ('R-6', 'weekday90', 'fee', ('2026-01-06 14:00', 90)), ('R-6', 'mixed', 'fee', ('2026-01-05 19:00', 120)), ('R-8', 'longday', 'fee', ('2026-01-05 08:00', 720)), ('R-8', 'twodays', 'fee', ('2026-01-05 08:00', 1680)), ('R-8', 'weekend_long', 'fee', ('2026-01-03 08:00', 720)), ('R-9', 'mall1', 'fee', ('2026-01-03 22:00', 180, ['MALL'])), ('R-9', 'mall2', 'fee', ('2026-01-03 22:00', 180, ['MALL', 'MALL'])), ('R-9', 'half_mall', 'fee', ('2026-01-03 10:00', 240, ['HALF', 'MALL'])), ('R-10', 'lost_short', 'fee', ('2026-01-05 22:00', 5, [], True)), ('R-10', 'lost_hour', 'fee', ('2026-01-03 22:00', 60, [], True)), ('base', 'weekend1h', 'fee', ('2026-01-03 10:00', 60)), ('base', 'night1h', 'fee', ('2026-01-05 22:00', 60)), ('base', 'free1h', 'fee', ('2026-01-03 10:00', 90, ['FREE1H'])), ('base', 'half', 'fee', ('2026-01-03 10:00', 90, ['HALF'])), ('base', 'plate', 'plate', 'abc-12'), ('base', 'midnight', 'midnight', None), ('base', 'comments', 'comments', None), ('base', 'report', 'report', None)]
REPORT_LOG = 'IN AB1 2026-01-03 10:00\nIN CD2 2026-01-03 10:00\nOUT AB1 2026-01-03 11:30\nOUT CD2 2026-01-03 13:00\nIN EF3 2026-01-31 22:00\nOUT EF3 2026-02-01 01:00'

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
    if kind == "comments":
        return len(garage.parse_log("# note\n\n   \nin ab1 2026-01-05 10:00\nOUT ab1 2026-01-05 11:00"))
    if kind == "report":
        return garage.report(garage.parse_log(REPORT_LOG), "2026-01")


def test_r4_gap5():
    assert run(0) == 1


def test_r4_gap6():
    assert run(1) == 2


def test_r4_gap10():
    assert run(2) == 2


def test_r4_gap11():
    assert run(3) == 2


def test_r4_gap15():
    assert run(4) == 2


def test_r4_gap16():
    assert run(5) == 2


def test_r5_m10():
    assert run(6) == 0


def test_r5_m11():
    assert run(7) == 0


def test_r5_m15():
    assert run(8) == 0


def test_r5_m16():
    assert run(9) == 0


def test_r5_m20():
    assert run(10) == 0


def test_r5_m21():
    assert run(11) == 20


def test_r6_weekday1h():
    assert run(12) == 100


def test_r6_weekday90():
    assert run(13) == 150


def test_r6_mixed():
    assert run(14) == 140


def test_r8_longday():
    assert run(15) == 280


def test_r8_twodays():
    assert run(16) == 560


def test_r8_weekend_long():
    assert run(17) == 280


def test_r9_mall1():
    assert run(18) == 70


def test_r9_mall2():
    assert run(19) == 20


def test_r9_half_mall():
    assert run(20) == 70


def test_r10_lost_short():
    assert run(21) == 320


def test_r10_lost_hour():
    assert run(22) == 340


def test_base_weekend1h():
    assert run(23) == 60


def test_base_night1h():
    assert run(24) == 40


def test_base_free1h():
    assert run(25) == 30


def test_base_half():
    assert run(26) == 50


def test_base_plate():
    assert run(27) == 'ABC12'


def test_base_midnight():
    assert run(28) == '2026-01-06 00:00:00'


def test_base_comments():
    assert run(29) == 1


def test_base_report():
    assert run(30) == {'visits': 2, 'revenue': 270, 'lost': 0, 'top_plate': 'CD2', 'by_day': {'2026-01-03': 270}}
