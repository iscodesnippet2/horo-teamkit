指示者: istale(實驗)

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
完成摘要列出改了哪些規則、各卡審查結果與最後的測試輸出。