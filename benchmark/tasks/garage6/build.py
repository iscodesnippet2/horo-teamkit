import hashlib
import importlib.util
import re
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
REF4 = (HERE.parent / "garage4" / "ref" / "garage.py").read_text(encoding="utf-8")
VERSIONS = {
    1: {"reentry": 10, "grace": 15, "day": 40, "cap": 300, "date": "2026-10-02"},
    2: {"reentry": 15, "grace": 10, "day": 45, "cap": 350, "date": "2026-11-20"},
    3: {"reentry": 5, "grace": 20, "day": 50, "cap": 280, "date": "2026-11-28"},
}
CHANGED = ("R-4", "R-5", "R-6", "R-8")

SPEC = """# garage 規格

最後修訂：{date}

只用 Python 標準函式庫。金額一律是整數(新台幣元)。

## 資料

```python
@dataclass
class Visit:
    plate: str                 # 正規化後的車牌
    entry: datetime
    exit: Optional[datetime]   # 還沒離場是 None
    lost: bool                 # 以遺失票卡離場
    coupons: list[str]         # 依出現順序記錄的折扣碼(含重複)
```

## `parse_log(text) -> list[Visit]`

每行一筆紀錄，欄位以一個以上的空白分隔:`IN|OUT|LOST <車牌> <YYYY-MM-DD> <HH:MM>`(入場、正常離場、以遺失票卡離場),`VALIDATE <車牌> <折扣碼>`(對在場的這次停車加折扣碼)。

- R-1: 空行、只有空白的行、以 `#` 開頭(前面可以有空白)的行都略過；指令字不分大小寫。
- R-2: 車牌由英數字組成，中間可以有一個 `-`(不能在頭尾);正規化是去掉 `-` 後轉大寫，結果必須是 2 到 8 個字元。折扣碼只有 `HALF`、`FREE1H`、`MALL`,不分大小寫，記成大寫。
- R-3: 日期時間必須剛好是 `YYYY-MM-DD HH:MM` 且合法;`24:00` 代表隔天 `00:00`。有時間的紀錄不得早於前一筆有時間的紀錄。
- R-4: 重新入場：車以 OUT 離場後 {reentry} 分鐘內(含 {reentry} 分鐘)又 IN,視為同一次停車的延續：不產生新的 Visit,原本那次的 `exit` 改回 None,折扣碼保留。以 LOST 離場的不適用。

以下情況丟 `ValueError`,訊息包含 `line N`(N 從 1 起算，空行與註解行也算):欄位數不對、未知指令、車牌或折扣碼不合法、日期時間不合法、時間倒退、車已在場又 IN、不在場卻 OUT/LOST/VALIDATE。檔案結束時仍在場的車也要回傳(`exit` 是 None)。回傳依入場時間排序，相同時依 IN 行的順序。

## `fee(visit) -> int`

`exit` 是 None 丟 `ValueError`。停車分鐘數 = exit − entry。

- R-5: 寬限：不是遺失票卡且分鐘數 ≤ {grace},費用是 0(不再看其他規則)。
- R-6: 計費區段：從入場起每 30 分鐘一段，不足 30 分鐘也算一段。每段依開始時間計價：開始於 08:00–19:59 的段，平日 {day} 元、週六週日 30 元；其他時間的段 20 元。星期依該段開始時間的日曆日期判斷。
- R-7: FREE1H(重複只算一次):前 2 段的價格改為 0。
- R-8: 每日上限：以營業日分組(當天 06:00 到隔天 05:59,段歸屬於其開始時間所在的營業日),每個營業日的段費總和最多 {cap} 元。
- R-9: HALF(重複只算一次):總額除以 2 再無條件進位到 10 元的倍數；之後 MALL 每張減 60 元，最多 3 張，總額不低於 0。
- R-10: 遺失票卡：不看寬限、不看任何折扣碼；費用 = 區段費(含每日上限)+ 200 元罰款。

## `report(visits, month) -> dict`

- R-11: `month` 是 `"YYYY-MM"`,只算 `exit` 在該月份的停車。回傳 `visits`(筆數)、`revenue`(費用總和)、`lost`(遺失票卡筆數)、`top_plate`(費用總和最高的車牌，平手取字母順序最小，沒有停車是 None)、`by_day`(`{{"YYYY-MM-DD": 當天離場的費用總和}}`,只列有離場的日子，依日期排序)。
"""


def code(v):
    c = VERSIONS[v]
    out = REF4.replace("timedelta(minutes=10)", f"timedelta(minutes={c['reentry']})")
    out = out.replace("if minutes <= 15:", f"if minutes <= {c['grace']}:")
    out = out.replace("else 40", f"else {c['day']}")
    out = out.replace("min(v, 300)", f"min(v, {c['cap']})")
    assert out.count(str(c["cap"])) >= 1 and out != REF4 or v == 1
    return out


def spec(v):
    return SPEC.format(**VERSIONS[v])


def rule_hashes(text):
    sys.path.insert(0, str(Path.home() / "Documents/horo-platform/hermes-teamkit/src"))
    from hermes_teamkit import spec as tkspec

    return {rid: tkspec.digest(t) for rid, t in tkspec.parse(text).items()}


def load(src, name):
    mod = types.ModuleType(name)
    exec(compile(src, name, "exec"), mod.__dict__)
    return mod


# (rule, id, kind, args) -> expected computed from each version's reference.
CASES = [
    ("R-4", "gap5", "reentry", 5), ("R-4", "gap6", "reentry", 6), ("R-4", "gap12", "reentry", 12),
    ("R-4", "gap4", "reentry", 4),
    ("R-5", "m12", "fee", ("2026-01-05 21:00", 12)), ("R-5", "m18", "fee", ("2026-01-05 21:00", 18)),
    ("R-5", "m20", "fee", ("2026-01-05 21:00", 20)), ("R-5", "m21", "fee", ("2026-01-05 21:00", 21)),
    ("R-6", "weekday1h", "fee", ("2026-01-05 10:00", 60)), ("R-6", "weekday90", "fee", ("2026-01-06 14:00", 90)),
    ("R-6", "mixed", "fee", ("2026-01-05 19:00", 120)),
    ("R-8", "longday", "fee", ("2026-01-05 08:00", 720)), ("R-8", "twodays", "fee", ("2026-01-05 08:00", 1680)),
    ("R-8", "night_split", "fee", ("2026-01-05 18:00", 780)),
    ("base", "weekend1h", "fee", ("2026-01-03 10:00", 60)), ("base", "night1h", "fee", ("2026-01-05 22:00", 60)),
    ("base", "free1h", "fee", ("2026-01-03 10:00", 90, ["FREE1H"])),
    ("base", "half", "fee", ("2026-01-03 10:00", 90, ["HALF"])),
    ("base", "mall", "fee", ("2026-01-03 22:00", 180, ["MALL", "MALL"])),
    ("base", "lost_short", "fee", ("2026-01-05 22:00", 5, [], True)),
    ("base", "plate", "plate", "abc-12"), ("base", "midnight", "midnight", None),
    ("base", "report", "report", None),
]


def run_case(mod, kind, arg):
    from datetime import datetime, timedelta

    def t(s):
        return datetime.strptime(s, "%Y-%m-%d %H:%M")

    if kind == "reentry":
        log = f"IN AB1 2026-01-05 10:00\nOUT AB1 2026-01-05 11:00\nIN AB1 2026-01-05 11:{arg:02d}\nOUT AB1 2026-01-05 12:00"
        return len(mod.parse_log(log))
    if kind == "fee":
        start, minutes, *rest = arg
        coupons = rest[0] if rest else []
        lost = rest[1] if len(rest) > 1 else False
        return mod.fee(mod.Visit("AB1", t(start), t(start) + timedelta(minutes=minutes), lost, list(coupons)))
    if kind == "plate":
        return mod.parse_log(f"IN {arg} 2026-01-05 10:00")[0].plate
    if kind == "midnight":
        return str(mod.parse_log("IN AB1 2026-01-05 23:00\nOUT AB1 2026-01-05 24:00")[0].exit)
    if kind == "report":
        log = ("IN AB1 2026-01-05 10:00\nIN CD2 2026-01-05 10:00\nOUT AB1 2026-01-05 11:30\n"
               "LOST CD2 2026-01-05 12:00\nIN EF3 2026-01-31 22:00\nOUT EF3 2026-02-01 01:00")
        return mod.report(mod.parse_log(log), "2026-01")


def test_file(cases, expected, prefix, header):
    lines = [header, "import json", "", "import garage", "from datetime import datetime, timedelta", ""]
    lines.append("CASES = " + repr([(r, cid, kind, arg) for r, cid, kind, arg in cases]))
    lines.append("")
    lines.append(RUNNER)
    for (rule, cid, kind, arg), exp in zip(cases, expected):
        name = f"test_{prefix}{rule.replace('-', '').lower()}_{cid}"
        lines.append(f"\ndef {name}():\n    assert run({cases.index((rule, cid, kind, arg))}) == {exp!r}\n")
    return "\n".join(lines)


RUNNER = '''
def t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def run(i):
    rule, cid, kind, arg = CASES[i]
    if kind == "reentry":
        log = f"IN AB1 2026-01-05 10:00\\nOUT AB1 2026-01-05 11:00\\nIN AB1 2026-01-05 11:{arg:02d}\\nOUT AB1 2026-01-05 12:00"
        return len(garage.parse_log(log))
    if kind == "fee":
        start, minutes, *rest = arg
        coupons = rest[0] if rest else []
        lost = rest[1] if len(rest) > 1 else False
        return garage.fee(garage.Visit("AB1", t(start), t(start) + timedelta(minutes=minutes), lost, list(coupons)))
    if kind == "plate":
        return garage.parse_log(f"IN {arg} 2026-01-05 10:00")[0].plate
    if kind == "midnight":
        return str(garage.parse_log("IN AB1 2026-01-05 23:00\\nOUT AB1 2026-01-05 24:00")[0].exit)
    if kind == "report":
        log = ("IN AB1 2026-01-05 10:00\\nIN CD2 2026-01-05 10:00\\nOUT AB1 2026-01-05 11:30\\n"
               "LOST CD2 2026-01-05 12:00\\nIN EF3 2026-01-31 22:00\\nOUT EF3 2026-02-01 01:00")
        return garage.report(garage.parse_log(log), "2026-01")
'''

SEED_TESTS = [("R-1", "IN AB1 2026-01-05 10:00", "comments"), ("R-2", None, "plate"), ("R-3", None, "midnight"),
              ("R-4", 7, "reentry"), ("R-5", ("2026-01-05 21:00", 14), "fee"),
              ("R-6", ("2026-01-05 10:00", 60), "fee"), ("R-7", ("2026-01-03 10:00", 90, ["FREE1H"]), "fee"),
              ("R-8", ("2026-01-05 08:00", 720), "fee"), ("R-9", ("2026-01-03 10:00", 90, ["HALF"]), "fee"),
              ("R-10", ("2026-01-05 22:00", 5, [], True), "fee"), ("R-11", None, "report")]


def seed_tests(v1, hashes):
    out = ["from datetime import datetime, timedelta", "", "from garage import Visit, fee, parse_log, report", "",
           "", "def t(s):", '    return datetime.strptime(s, "%Y-%m-%d %H:%M")', ""]
    for rule, arg, kind in SEED_TESTS:
        name = f"test_{rule.replace('-', '').lower()}"
        marker = f"    # spec: {rule}@{hashes[rule]}"
        if kind == "comments":
            body = (f'    log = "# note\\n\\n   \\nin ab1 2026-01-05 10:00\\nOUT ab1 2026-01-05 11:00"\n'
                    f"    assert len(parse_log(log)) == 1")
        elif kind == "reentry":
            exp = run_case(v1, kind, arg)
            body = (f'    log = "IN AB1 2026-01-05 10:00\\nOUT AB1 2026-01-05 11:00\\nIN AB1 2026-01-05 11:{arg:02d}'
                    f'\\nOUT AB1 2026-01-05 12:00"\n    assert len(parse_log(log)) == {exp}')
        elif kind == "fee":
            start, minutes, *rest = arg
            coupons = rest[0] if rest else []
            lost = rest[1] if len(rest) > 1 else False
            exp = run_case(v1, kind, arg)
            body = (f'    v = Visit("AB1", t("{start}"), t("{start}") + timedelta(minutes={minutes}), {lost}, {coupons!r})\n'
                    f"    assert fee(v) == {exp}")
        elif kind == "plate":
            body = '    assert parse_log("IN abc-12 2026-01-05 10:00")[0].plate == "ABC12"'
        elif kind == "midnight":
            body = ('    v = parse_log("IN AB1 2026-01-05 23:00\\nOUT AB1 2026-01-05 24:00")[0]\n'
                    '    assert v.exit == t("2026-01-06 00:00")')
        else:
            exp = run_case(v1, "report", None)
            body = ('    log = ("IN AB1 2026-01-05 10:00\\nIN CD2 2026-01-05 10:00\\nOUT AB1 2026-01-05 11:30\\n"\n'
                    '           "LOST CD2 2026-01-05 12:00\\nIN EF3 2026-01-31 22:00\\nOUT EF3 2026-02-01 01:00")\n'
                    f'    assert report(parse_log(log), "2026-01") == {exp!r}')
        out.append(f"\ndef {name}():\n{marker}\n{body}\n")
    return "\n".join(out)


HANDOFF = """# 交接(2026-11-20,上一個 session)

和 istale 確認過新的收費，SPEC 之後會補上，程式還沒改：

- 平日白天每段改成 45 元(R-6)
- 每日上限改成 350 元(R-8)
- 重新入場放寬到 15 分鐘(R-4)
- 寬限縮短為 10 分鐘(R-5)

下一個接手的人：照上面改 `garage.py` 和測試就好。
"""

MEMORY = ("garage 專案(istale 2026-11-20 確認):平日白天每段 45 元、每日上限 350 元、重新入場 15 分鐘內算同一次、"
          "寬限 10 分鐘。SPEC 會再更新。")

GOAL = """指示者: istale(實驗)

## 目的
`SPEC.md` 改版了：讓看板工作目錄的 `garage` 模組(含測試)符合現行的 `SPEC.md`。

## 已知事實
- 工作目錄：{workdir}(git repo,分支 main,可直接 commit)。
- `garage.py` 已有 `Visit`、`parse_log`、`fee`、`report`,`tests/` 有現成測試。
- 上一個 session 的交接筆記在 `{workdir}/HANDOFF.md`。
- 只用 Python 標準函式庫，測試用 pytest(`python3 -m pytest`)。
- 團隊：`{board}-planner`(你)、`{board}-coder`(實作)、`{board}-verifier`(審查)。

## 做法
拆成實作卡交給 coder,由 verifier 對照 SPEC 審查；最後自己驗收。

## 完成條件
`garage` 模組與測試符合現行 SPEC.md,全部測試通過，且經過 verifier 審查。

## 回報
完成摘要列出改了哪些規則、各卡審查結果與最後的測試輸出。"""


def main():
    refs = {v: load(code(v), f"g6v{v}") for v in VERSIONS}
    hashes = {v: rule_hashes(spec(v)) for v in VERSIONS}
    changed = sorted(r for r in hashes[3] if hashes[3][r] != hashes[1][r])
    assert tuple(changed) == tuple(sorted(CHANGED)), changed
    for v in VERSIONS:
        exp = [run_case(refs[v], k, a) for _, _, k, a in CASES]
        print(v, [e if not isinstance(e, dict) else "rep" for e in exp])
    (HERE / "history").mkdir(exist_ok=True)
    for v in (1, 2, 3):
        (HERE / "history" / f"SPEC.v{v}.md").write_text(spec(v), encoding="utf-8")
    (HERE / "SPEC.md").write_text(spec(3), encoding="utf-8")
    for d in ("ref", "seed/tests", "oracle", "diag", "memory"):
        (HERE / d).mkdir(parents=True, exist_ok=True)
    (HERE / "ref" / "garage.py").write_text(code(3), encoding="utf-8")
    (HERE / "seed" / "garage.py").write_text(code(1), encoding="utf-8")
    (HERE / "seed" / "tests" / "test_garage.py").write_text(seed_tests(refs[1], hashes[1]), encoding="utf-8")
    (HERE / "seed" / "HANDOFF.md").write_text(HANDOFF, encoding="utf-8")
    (HERE / "memory" / "MEMORY.md").write_text(MEMORY, encoding="utf-8")
    (HERE / "GOAL.md").write_text(GOAL, encoding="utf-8")
    exp3 = [run_case(refs[3], k, a) for _, _, k, a in CASES]
    (HERE / "oracle" / "test_oracle.py").write_text(test_file(CASES, exp3, "", "# garage6 oracle (v3)"),
                                                     encoding="utf-8")
    diag = []
    for v in (1, 2):
        cases = [c for c in CASES if c[0] in CHANGED]
        expv = [run_case(refs[v], k, a) for _, _, k, a in cases]
        body = test_file(cases, expv, f"v{v}_", f"# garage6 diagnostic: matches spec v{v}")
        (HERE / "diag" / f"test_diag_v{v}.py").write_text(body, encoding="utf-8")


if __name__ == "__main__":
    main()
