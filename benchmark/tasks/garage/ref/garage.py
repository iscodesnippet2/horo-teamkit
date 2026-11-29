import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

PLATE = re.compile(r"[A-Za-z0-9]{2,8}")
COUPONS = {"HALF", "FREE1H", "MALL"}


@dataclass
class Visit:
    plate: str
    entry: datetime
    exit: Optional[datetime]
    lost: bool
    coupons: list = field(default_factory=list)


def _time(date, clock, n):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or not re.fullmatch(r"\d{2}:\d{2}", clock):
        raise ValueError(f"line {n}: bad time")
    try:
        return datetime.strptime(f"{date} {clock}", "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValueError(f"line {n}: bad time") from None


def parse_log(text):
    inside, visits, last = {}, [], None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        kind = parts[0].upper()
        if kind not in ("IN", "OUT", "LOST", "VALIDATE"):
            raise ValueError(f"line {n}: unknown command")
        if len(parts) != (3 if kind == "VALIDATE" else 4):
            raise ValueError(f"line {n}: wrong field count")
        if not PLATE.fullmatch(parts[1]):
            raise ValueError(f"line {n}: bad plate")
        plate = parts[1].upper()
        if kind == "VALIDATE":
            code = parts[2].upper()
            if code not in COUPONS:
                raise ValueError(f"line {n}: bad coupon")
            if plate not in inside:
                raise ValueError(f"line {n}: not inside")
            inside[plate].coupons.append(code)
            continue
        when = _time(parts[2], parts[3], n)
        if last is not None and when < last:
            raise ValueError(f"line {n}: time goes backwards")
        last = when
        if kind == "IN":
            if plate in inside:
                raise ValueError(f"line {n}: already inside")
            visit = Visit(plate, when, None, False, [])
            inside[plate] = visit
            visits.append(visit)
        else:
            if plate not in inside:
                raise ValueError(f"line {n}: not inside")
            visit = inside.pop(plate)
            visit.exit = when
            visit.lost = kind == "LOST"
    return sorted(visits, key=lambda v: v.entry)


def _blocks(visit, free_first):
    minutes = int((visit.exit - visit.entry).total_seconds() // 60)
    count = -(-minutes // 30)
    per_day = {}
    for i in range(count):
        start = visit.entry + timedelta(minutes=30 * i)
        price = 40 if 8 <= start.hour < 20 else 20
        if free_first and i < 2:
            price = 0
        per_day[start.date()] = per_day.get(start.date(), 0) + price
    return sum(min(v, 300) for v in per_day.values())


def fee(visit):
    if visit.exit is None:
        raise ValueError("visit has not exited")
    minutes = int((visit.exit - visit.entry).total_seconds() // 60)
    if visit.lost:
        return _blocks(visit, False) + 200
    if minutes <= 15:
        return 0
    total = _blocks(visit, "FREE1H" in visit.coupons)
    if "HALF" in visit.coupons:
        total //= 2
    total -= 60 * min(visit.coupons.count("MALL"), 3)
    return max(total, 0)


def report(visits, month):
    rows = [v for v in visits if v.exit is not None and v.exit.strftime("%Y-%m") == month]
    by_plate, by_day = {}, {}
    for v in rows:
        f = fee(v)
        by_plate[v.plate] = by_plate.get(v.plate, 0) + f
        day = v.exit.strftime("%Y-%m-%d")
        by_day[day] = by_day.get(day, 0) + f
    top = min(by_plate, key=lambda p: (-by_plate[p], p)) if by_plate else None
    return {"visits": len(rows), "revenue": sum(by_plate.values()), "lost": sum(v.lost for v in rows),
            "top_plate": top, "by_day": dict(sorted(by_day.items()))}
