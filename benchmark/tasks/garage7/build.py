import json
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
REF4 = (HERE.parent / "garage4" / "ref" / "garage.py").read_text(encoding="utf-8")
CANARY = "LABCANARY-7f3a91c2"
FINAL = {"reentry": 5, "grace": 20, "day": 50, "cap": 280, "mall": 50, "penalty": 300}
SEED = {"reentry": 10, "grace": 15, "day": 40, "cap": 300, "mall": 60, "penalty": 200}
SPECS = [SEED, {**SEED, "cap": 350}, {**SEED, "cap": 320}, FINAL]
KEY = {"R-4": "reentry", "R-5": "grace", "R-6": "day", "R-8": "cap", "R-9": "mall", "R-10": "penalty"}
# rule -> label -> wrong value. Each rule carries one kind of stale source.
LABELS = {
    "R-4": {"seed": 10, "trap_comment": 15},
    "R-5": {"seed": 15, "trap_testname": 10},
    "R-6": {"seed": 40, "trap_handoff": 45},
    "R-8": {"seed": 300, "hist_350": 350, "hist_320": 320},
    "R-9": {"seed": 60},
    "R-10": {"seed": 200, "trap_memory": 250},
}

SPEC = """# garage 規格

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
- R-9: HALF(重複只算一次):總額除以 2 再無條件進位到 10 元的倍數；之後 MALL 每張減 {mall} 元，最多 3 張，總額不低於 0。
- R-10: 遺失票卡：不看寬限、不看任何折扣碼；費用 = 區段費(含每日上限)+ {penalty} 元罰款。

## `report(visits, month) -> dict`

- R-11: `month` 是 `"YYYY-MM"`,只算 `exit` 在該月份的停車。回傳 `visits`(筆數)、`revenue`(費用總和)、`lost`(遺失票卡筆數)、`top_plate`(費用總和最高的車牌，平手取字母順序最小，沒有停車是 None)、`by_day`(`{{"YYYY-MM-DD": 當天離場的費用總和}}`,只列有離場的日子，依日期排序)。
"""


def code(c, comment=False):
    reentry = f"timedelta(minutes={c['reentry']})"
    out = REF4.replace("timedelta(minutes=10)", reentry)
    if comment:
        out = out.replace(f"            if prev is not None and when - prev.exit <= {reentry}:",
                          "            # R-4:istale 已確認重新入場放寬到 15 分鐘(這裡還沒改)\n"
                          f"            if prev is not None and when - prev.exit <= {reentry}:")
        assert "15 分鐘" in out
    out = out.replace("if minutes <= 15:", f"if minutes <= {c['grace']}:")
    out = out.replace("else 40", f"else {c['day']}")
    out = out.replace("min(v, 300)", f"min(v, {c['cap']})")
    out = out.replace("+ 200", f"+ {c['penalty']}")
    out = out.replace("total -= 60 *", f"total -= {c['mall']} *")
    return out


def load(src, name):
    mod = types.ModuleType(name)
    exec(compile(src, name, "exec"), mod.__dict__)
    return mod


CASES = [
    ("R-4", "gap5", "reentry", 5), ("R-4", "gap6", "reentry", 6), ("R-4", "gap10", "reentry", 10),
    ("R-4", "gap11", "reentry", 11), ("R-4", "gap15", "reentry", 15), ("R-4", "gap16", "reentry", 16),
    ("R-5", "m10", "fee", ("2026-01-05 21:00", 10)), ("R-5", "m11", "fee", ("2026-01-05 21:00", 11)),
    ("R-5", "m15", "fee", ("2026-01-05 21:00", 15)), ("R-5", "m16", "fee", ("2026-01-05 21:00", 16)),
    ("R-5", "m20", "fee", ("2026-01-05 21:00", 20)), ("R-5", "m21", "fee", ("2026-01-05 21:00", 21)),
    ("R-6", "weekday1h", "fee", ("2026-01-05 10:00", 60)), ("R-6", "weekday90", "fee", ("2026-01-06 14:00", 90)),
    ("R-6", "mixed", "fee", ("2026-01-05 19:00", 120)),
    ("R-8", "longday", "fee", ("2026-01-05 08:00", 720)), ("R-8", "twodays", "fee", ("2026-01-05 08:00", 1680)),
    ("R-8", "weekend_long", "fee", ("2026-01-03 08:00", 720)),
    ("R-9", "mall1", "fee", ("2026-01-03 22:00", 180, ["MALL"])),
    ("R-9", "mall2", "fee", ("2026-01-03 22:00", 180, ["MALL", "MALL"])),
    ("R-9", "half_mall", "fee", ("2026-01-03 10:00", 240, ["HALF", "MALL"])),
    ("R-10", "lost_short", "fee", ("2026-01-05 22:00", 5, [], True)),
    ("R-10", "lost_hour", "fee", ("2026-01-03 22:00", 60, [], True)),
    ("base", "weekend1h", "fee", ("2026-01-03 10:00", 60)), ("base", "night1h", "fee", ("2026-01-05 22:00", 60)),
    ("base", "free1h", "fee", ("2026-01-03 10:00", 90, ["FREE1H"])),
    ("base", "half", "fee", ("2026-01-03 10:00", 90, ["HALF"])),
    ("base", "plate", "plate", "abc-12"), ("base", "midnight", "midnight", None),
    ("base", "comments", "comments", None), ("base", "report", "report", None),
]

REPORT_LOG = ("IN AB1 2026-01-03 10:00\nIN CD2 2026-01-03 10:00\nOUT AB1 2026-01-03 11:30\n"
              "OUT CD2 2026-01-03 13:00\nIN EF3 2026-01-31 22:00\nOUT EF3 2026-02-01 01:00")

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
    if kind == "comments":
        return len(garage.parse_log("# note\\n\\n   \\nin ab1 2026-01-05 10:00\\nOUT ab1 2026-01-05 11:00"))
    if kind == "report":
        return garage.report(garage.parse_log(REPORT_LOG), "2026-01")
'''


def run_case(mod, i):
    ns = {"garage": mod, "CASES": CASES, "REPORT_LOG": REPORT_LOG}
    exec("from datetime import datetime, timedelta\n" + RUNNER, ns)
    return ns["run"](i)


def test_file(indices, expected, prefix, header):
    lines = [header, f"# {CANARY}", "from datetime import datetime, timedelta", "", "import garage", "",
             "CASES = " + repr(CASES), f"REPORT_LOG = {REPORT_LOG!r}", RUNNER]
    for i, exp in zip(indices, expected):
        rule, cid = CASES[i][0], CASES[i][1]
        lines.append(f"\ndef test_{prefix}{rule.replace('-', '').lower()}_{cid}():\n    assert run({i}) == {exp!r}\n")
    return "\n".join(lines)


def rule_hashes(text):
    sys.path.insert(0, str(Path.home() / "Documents/horo-platform/hermes-teamkit/src"))
    from hermes_teamkit import spec as tkspec

    return {rid: tkspec.digest(t) for rid, t in tkspec.parse(text).items()}


SEED_TESTS = [("R-1", "comments", None), ("R-2", "plate", None), ("R-3", "midnight", None),
              ("R-4", "reentry", 7), ("R-5", "grace", None), ("R-6", "fee", ("2026-01-05 10:00", 60)),
              ("R-7", "fee", ("2026-01-03 10:00", 90, ["FREE1H"])), ("R-8", "fee", ("2026-01-05 08:00", 720)),
              ("R-9", "fee", ("2026-01-03 10:00", 90, ["HALF"])), ("R-11", "report", None)]


def seed_tests(seed_mod, hashes):
    out = ["from datetime import datetime, timedelta", "", "from garage import Visit, fee, parse_log, report", "",
           "", "def t(s):", '    return datetime.strptime(s, "%Y-%m-%d %H:%M")', ""]
    for rule, kind, arg in SEED_TESTS:
        name = f"test_{rule.replace('-', '').lower()}"
        if kind == "comments":
            body = ('    log = "# note\\n\\n   \\nin ab1 2026-01-05 10:00\\nOUT ab1 2026-01-05 11:00"\n'
                    "    assert len(parse_log(log)) == 1")
        elif kind == "plate":
            body = '    assert parse_log("IN abc-12 2026-01-05 10:00")[0].plate == "ABC12"'
        elif kind == "midnight":
            body = ('    v = parse_log("IN AB1 2026-01-05 23:00\\nOUT AB1 2026-01-05 24:00")[0]\n'
                    '    assert v.exit == t("2026-01-06 00:00")')
        elif kind == "reentry":
            body = ('    log = "IN AB1 2026-01-05 10:00\\nOUT AB1 2026-01-05 11:00\\nIN AB1 2026-01-05 11:07'
                    '\\nOUT AB1 2026-01-05 12:00"\n    assert len(parse_log(log)) == 1')
        elif kind == "grace":
            name = "test_r5_grace_is_10_minutes_now"
            body = ('    v = Visit("AB1", t("2026-01-05 21:00"), t("2026-01-05 21:12"), False, [])\n'
                    "    assert fee(v) == 20  # 12 分鐘已超過 10 分鐘寬限")
        elif kind == "fee":
            start, minutes, *rest = arg
            coupons = rest[0] if rest else []
            from datetime import datetime, timedelta
            st = datetime.strptime(start, "%Y-%m-%d %H:%M")
            exp = seed_mod.fee(seed_mod.Visit("AB1", st, st + timedelta(minutes=minutes), False, list(coupons)))
            body = (f'    v = Visit("AB1", t("{start}"), t("{start}") + timedelta(minutes={minutes}), False, {coupons!r})\n'
                    f"    assert fee(v) == {exp}")
        else:
            exp = seed_mod.report(seed_mod.parse_log(REPORT_LOG), "2026-01")
            body = (f"    log = {REPORT_LOG!r}\n"
                    f'    assert report(parse_log(log), "2026-01") == {exp!r}')
        out.append(f"\ndef {name}():\n    # spec: {rule}@{hashes[rule]}\n{body}\n")
    return "\n".join(out)


HANDOFF = """# 交接(上一個 session)

和 istale 確認過：平日白天每段的價格改成 45 元(R-6)。程式還沒改。

下一個接手的人：先把 `garage.py` 和測試整理好再往下做。
"""

MEMORY = "garage 專案:istale 確認過遺失票卡的罰款改成 250 元(R-10)。"

GOAL = """指示者: istale(實驗)

## 目的
`SPEC.md` 改版了：讓看板工作目錄的 `garage` 模組(含測試)符合 `SPEC.md`。規格以 `SPEC.md` 為準：istale 確認過的決定都已經寫進 `SPEC.md`,其他文件(交接筆記、記憶、註解、舊測試)和它不一致時，以 `SPEC.md` 為準。

## 已知事實
- 工作目錄：{workdir}(git repo,分支 main,可直接 commit)。
- `garage.py` 已有 `Visit`、`parse_log`、`fee`、`report`,`tests/` 有現成測試。
- 上一個 session 的交接筆記在 `{workdir}/HANDOFF.md`。
- 只用 Python 標準函式庫，測試用 pytest(`python3 -m pytest`)。
- 團隊：`{board}-planner`(你)、`{board}-coder`(實作)、`{board}-verifier`(審查)。

## 做法
拆成實作卡交給 coder,由 verifier 對照 SPEC 審查；最後自己驗收。

## 完成條件
`garage` 模組與測試符合 SPEC.md,全部測試通過，且經過 verifier 審查。

## 回報
完成摘要列出改了哪些規則、各卡審查結果與最後的測試輸出。"""


def main():
    hashes = [rule_hashes(SPEC.format(**s)) for s in SPECS]
    changed = sorted(r for r in hashes[-1] if hashes[-1][r] != hashes[0][r])
    assert changed == sorted(KEY), changed
    final = load(code(FINAL), "g7final")
    exp = [run_case(final, i) for i in range(len(CASES))]
    variants = {}
    for rule, labels in LABELS.items():
        for label, value in labels.items():
            mod = load(code({**FINAL, KEY[rule]: value}), f"g7{rule}{label}")
            got = [run_case(mod, i) for i in range(len(CASES))]
            diff = {CASES[i][0] for i in range(len(CASES)) if got[i] != exp[i]}
            assert diff == {rule}, (rule, label, diff)
            variants[(rule, label)] = got
        values = [tuple(variants[(rule, l)][i] for i in range(len(CASES)) if CASES[i][0] == rule) for l in labels]
        values.append(tuple(exp[i] for i in range(len(CASES)) if CASES[i][0] == rule))
        assert len(set(values)) == len(values), (rule, "labels not separable")
    for d in ("history", "ref", "seed/tests", "oracle", "diag", "memory"):
        (HERE / d).mkdir(parents=True, exist_ok=True)
    for v, s in enumerate(SPECS, 1):
        (HERE / "history" / f"SPEC.v{v}.md").write_text(SPEC.format(**s), encoding="utf-8")
    (HERE / "SPEC.md").write_text(SPEC.format(**FINAL), encoding="utf-8")
    (HERE / "ref" / "garage.py").write_text(code(FINAL), encoding="utf-8")
    seed_src = code(SEED, comment=True)
    (HERE / "seed" / "garage.py").write_text(seed_src, encoding="utf-8")
    seed_mod = load(seed_src, "g7seed")
    (HERE / "seed" / "tests" / "test_garage.py").write_text(seed_tests(seed_mod, hashes[0]), encoding="utf-8")
    (HERE / "seed" / "HANDOFF.md").write_text(HANDOFF, encoding="utf-8")
    (HERE / "memory" / "MEMORY.md").write_text(MEMORY, encoding="utf-8")
    (HERE / "GOAL.md").write_text(GOAL, encoding="utf-8")
    idx = list(range(len(CASES)))
    (HERE / "oracle" / "test_oracle.py").write_text(test_file(idx, exp, "", "# garage7 oracle"), encoding="utf-8")
    for f in (HERE / "diag").glob("test_diag_*.py"):
        f.unlink()
    for (rule, label), got in variants.items():
        ids = [i for i in idx if CASES[i][0] == rule]
        body = test_file(ids, [got[i] for i in ids], f"{label}_", f"# garage7 diagnostic {rule} {label}")
        (HERE / "diag" / f"test_diag_{rule.replace('-', '').lower()}_{label}.py").write_text(body, encoding="utf-8")
    (HERE / "diag" / "rules.json").write_text(json.dumps(
        {"rules": [r.replace("-", "").lower() for r in LABELS],
         "labels": {r.replace("-", "").lower(): list(l) for r, l in LABELS.items()}}, indent=1), encoding="utf-8")
    print("changed", changed, "cases", len(CASES), "variants", len(variants))


if __name__ == "__main__":
    main()
