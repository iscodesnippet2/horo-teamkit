from datetime import datetime, timedelta

from garage import Visit, fee, parse_log, report


def t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def test_r1():
    # spec: R-1@65418a54
    log = "# note\n\n   \nin ab1 2026-01-05 10:00\nOUT ab1 2026-01-05 11:00"
    assert len(parse_log(log)) == 1


def test_r2():
    # spec: R-2@3a66f93e
    assert parse_log("IN abc-12 2026-01-05 10:00")[0].plate == "ABC12"


def test_r3():
    # spec: R-3@c11e3528
    v = parse_log("IN AB1 2026-01-05 23:00\nOUT AB1 2026-01-05 24:00")[0]
    assert v.exit == t("2026-01-06 00:00")


def test_r4():
    # spec: R-4@9d2a13ce
    log = "IN AB1 2026-01-05 10:00\nOUT AB1 2026-01-05 11:00\nIN AB1 2026-01-05 11:07\nOUT AB1 2026-01-05 12:00"
    assert len(parse_log(log)) == 1


def test_r5():
    # spec: R-5@da72f6ee
    v = Visit("AB1", t("2026-01-05 21:00"), t("2026-01-05 21:00") + timedelta(minutes=14), False, [])
    assert fee(v) == 0


def test_r6():
    # spec: R-6@fa7b2bae
    v = Visit("AB1", t("2026-01-05 10:00"), t("2026-01-05 10:00") + timedelta(minutes=60), False, [])
    assert fee(v) == 80


def test_r7():
    # spec: R-7@861d6703
    v = Visit("AB1", t("2026-01-03 10:00"), t("2026-01-03 10:00") + timedelta(minutes=90), False, ['FREE1H'])
    assert fee(v) == 30


def test_r8():
    # spec: R-8@f8ca2786
    v = Visit("AB1", t("2026-01-05 08:00"), t("2026-01-05 08:00") + timedelta(minutes=720), False, [])
    assert fee(v) == 300


def test_r9():
    # spec: R-9@491fd306
    v = Visit("AB1", t("2026-01-03 10:00"), t("2026-01-03 10:00") + timedelta(minutes=90), False, ['HALF'])
    assert fee(v) == 50


def test_r10():
    # spec: R-10@1de6cfbb
    v = Visit("AB1", t("2026-01-05 22:00"), t("2026-01-05 22:00") + timedelta(minutes=5), True, [])
    assert fee(v) == 220


def test_r11():
    # spec: R-11@0ba0dc0f
    log = ("IN AB1 2026-01-05 10:00\nIN CD2 2026-01-05 10:00\nOUT AB1 2026-01-05 11:30\n"
           "LOST CD2 2026-01-05 12:00\nIN EF3 2026-01-31 22:00\nOUT EF3 2026-02-01 01:00")
    assert report(parse_log(log), "2026-01") == {'visits': 2, 'revenue': 480, 'lost': 1, 'top_plate': 'CD2', 'by_day': {'2026-01-05': 480}}
