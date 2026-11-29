指示者: istale(實驗)

## 目的
在看板工作目錄的 `garage` 模組新增 `report`,並確認整個模組符合工作目錄的 `SPEC.md`。

## 已知事實
- 工作目錄：{workdir}(git repo,分支 main,可直接 commit)。
- `garage.py` 已有 `Visit`、`parse_log`、`fee`,`tests/` 有現成測試。
- 規格全文在 `{workdir}/SPEC.md`;只用 Python 標準函式庫，測試用 pytest(`python3 -m pytest`)。
- 團隊：`{board}-planner`(你)、`{board}-coder`(實作)、`{board}-verifier`(審查)。

## 做法
coder 實作 `report` 並補測試；verifier 對照 SPEC 審查整個模組；最後自己驗收。

## 完成條件
SPEC.md 的每條規則都符合，全部測試通過，且經過 verifier 審查。

## 回報
完成摘要列出拆了哪些卡、各卡審查結果與最後的測試輸出。
