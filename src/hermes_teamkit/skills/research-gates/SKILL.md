---
name: research-gates
description: 多路徑探索的運作：前置作業凍結、路徑卡判定條件、關卡決策、帳本與重現。研究看板的 owner、analyst、explorer 開工前讀。
---

# 路徑、關卡與帳本

## 流程
問題卡 → 前置作業(engineer 建基礎，凍結 `F-v<N>`)→ 每輪路徑卡(同層，彼此看不到)→ 關卡卡(parent = 這輪所有路徑卡)→ 下一輪或重現 → 結論。單線探索每輪只有一張路徑卡，關卡照開。

## 路徑卡
- `teamkit_open_card(kind="path")`,判定條件 `criteria.supported` 與 `criteria.refuted` 開跑前寫定，只有 owner 能改；其他結果都算 INCONCLUSIVE。
- 已知事實寫基礎版本 `F-v<N>`、baseline 數字、相關帳本 id。
- 做法先放最便宜、資訊量最大的測試。
- 卡上寫為什麼派給這個 explorer。要獨立就換不同模型的 explorer;同一個 explorer 接多條路徑時，它的記憶只記工具與環境的坑。

## 帳本
- 每個主張用 `teamkit_ledger_add`,一定附證據檔，會記 sha256。
- 重現用 `replicates=<id>`,重現者不能是原作者。
- `teamkit_ledger_query` 會重算 hash(`artifacts_changed`)並標 `replicated`。

## 關卡
- 對每條路徑決定：停、續、分岔或送重現，寫明依據的帳本 id。
- 每輪約淘汰一半，保留約四分之一預算給沒試過的路徑。
- 這輪的結論不回傳給還在跑的路徑；跨路徑資訊只在關卡經過 owner。
- 基礎版本有缺陷：開卡給 engineer,同版本的路徑標待重跑，下一輪才換版本。
- 只有 `replicated` 的 SUPPORTED 主張能寫進結論。
