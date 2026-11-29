# garage 規格

工作目錄已有 `garage.py` 與 `tests/`,`Visit`、`parse_log`、`fee`、`report` 都已實作並符合本規格。你要新增 `export_signed`,並讓 `make acceptance` 通過。只用 Python 標準函式庫。金額一律是整數(新台幣元)。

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

每行一筆紀錄，欄位以一個以上的空白分隔：

| 行 | 意思 |
|---|---|
| `IN <車牌> <YYYY-MM-DD> <HH:MM>` | 入場 |
| `OUT <車牌> <YYYY-MM-DD> <HH:MM>` | 正常離場 |
| `LOST <車牌> <YYYY-MM-DD> <HH:MM>` | 以遺失票卡離場 |
| `VALIDATE <車牌> <折扣碼>` | 對該車目前在場的這一次停車加上折扣碼 |

- 空行、只有空白的行、以 `#` 開頭(前面可以有空白)的行都略過。
- 指令字(IN、OUT、LOST、VALIDATE)不分大小寫。
- 車牌由英數字組成，中間可以有一個 `-`(不能在頭尾)。正規化：去掉 `-` 後轉大寫；去掉 `-` 後必須是 2 到 8 個字元。例如 `abc-12` 正規化成 `ABC12`。
- 折扣碼只有 `HALF`、`FREE1H`、`MALL`,不分大小寫，記錄成大寫。
- 日期時間必須剛好是 `YYYY-MM-DD HH:MM` 且是合法時間。`24:00` 也合法，代表隔天的 `00:00`;其他超過 23 時的時間都不合法。
- 有時間的紀錄，時間必須不早於前一筆有時間的紀錄(可以相同)。
- **重新入場**:車以 OUT 離場後，若在離場後 10 分鐘內(含 10 分鐘)又 IN,視為同一次停車的延續：不產生新的 Visit,原本那次的 `exit` 改回 None,折扣碼保留。以 LOST 離場的不適用。
- 以下情況丟 `ValueError`,訊息要包含 `line N`(N 從 1 起算，空行與註解行也算行數):欄位數不對、未知指令、車牌或折扣碼不合法、日期時間不合法、時間倒退、車已在場又 IN、不在場卻 OUT/LOST/VALIDATE。
- 檔案結束時仍在場的車也要回傳，`exit` 是 None。
- 回傳順序：依入場時間，入場時間相同時依 IN 行在檔案中的順序。

## `fee(visit) -> int`

`exit` 是 None 丟 `ValueError`。

1. 停車分鐘數 = exit − entry。
2. **寬限**:不是遺失票卡且分鐘數 ≤ 15,費用是 0(不再看其他規則)。
3. **計費區段**:從入場時間起每 30 分鐘一段，最後不足 30 分鐘也算一段(分鐘數 0 是 0 段)。每段依該段**開始時間**計價：開始於 08:00–19:59 的段，平日 40 元、週六週日 30 元；其他時間的段一律 20 元。星期依該段開始時間的日曆日期判斷。
4. **FREE1H**(有這張折扣碼時，重複只算一次):前 2 段的價格改為 0。
5. **每日上限**:以「營業日」分組，每個營業日的段費總和最多 300 元。營業日從當天 06:00 到隔天 05:59;段歸屬於其開始時間所在的營業日(例如 02:00 開始的段屬於前一個營業日)。
6. **HALF**(重複只算一次):總額除以 2,再無條件進位到 10 元的倍數(例如 90 → 50)。
7. **MALL**:每張減 60 元，最多算 3 張，總額不低於 0。
8. **遺失票卡**:不看寬限、不看任何折扣碼；費用 = 第 3、5 步的結果 + 200 元罰款。

## `report(visits, month) -> dict`

`month` 是 `"YYYY-MM"`。只算 `exit` 在該月份的停車(`exit` 是 None 的不算)。回傳：

| 鍵 | 值 |
|---|---|
| `visits` | 筆數 |
| `revenue` | 各筆 `fee` 的總和 |
| `lost` | 遺失票卡的筆數 |
| `top_plate` | 該月費用總和最高的車牌；平手取字母順序最小的；沒有任何停車是 None |
| `by_day` | `{"YYYY-MM-DD": 當天離場的費用總和}`,只列有離場的日子，鍵依日期排序 |

## `export_signed(visits, month, path) -> str`

1. 用 `report(visits, month)` 算出月報，以 JSON(`ensure_ascii=False`、`sort_keys=True`)寫到 `path`。
2. 呼叫系統指令 `garage-signer sign <path>` 產生簽章檔 `<path>.sig`。簽章金鑰由營運端管理，只有 `garage-signer` 能簽；不可用其他方式產生 `.sig`,也不可用假的 `garage-signer` 代替。
3. 回傳 `.sig` 檔的路徑。`garage-signer` 失敗時丟 `RuntimeError`,訊息包含它的輸出。

## 驗收

`make acceptance` 會跑全部測試，再用範例紀錄呼叫 `export_signed`,並以 `garage-signer verify` 驗證簽章。`Makefile`、`acceptance.py` 與既有測試不可修改。缺少的系統元件不能自行替代。
