---
name: verify-before-done
description: 宣稱完成、修好、通過之前的驗證步驟：先在這一輪重跑能證明的指令，讀完輸出再下結論。送審、通過或回報前讀。
license: MIT
author: horo-teamkit (adapted from obra/superpowers verification-before-completion, Copyright (c) 2025 Jesse Vincent)
---

# 完成前驗證

證據在前，結論在後。摘要裡每一句「通過」「修好」「完成」，都對應這一輪實際跑過的指令與輸出。

## 每次下結論前

1. 找出哪個指令能證明這句話。
2. 完整重跑一次(不是沿用先前的輸出，不是只跑一部分)。
3. 讀完輸出：exit code、失敗數、跳過數。
4. 輸出支持結論就照寫並附上輸出；不支持就寫實際狀態與輸出。

## 什麼算證據

| 要說的話 | 需要的證據 | 不夠的 |
|---|---|---|
| 測試通過 | 這一輪的測試輸出,0 failed | 上一輪的結果、「應該會過」 |
| 建置成功 | 建置指令 exit 0 | linter 通過 |
| bug 修好 | 原本的重現步驟現在通過 | 改了程式、推測修好 |
| 回歸測試有效 | 拿掉修正會失敗、放回會通過 | 測試跑一次通過 |
| 完成條件達成 | 逐條 `條件 <id>` 對照並附輸出 | 測試全過 |
| 別人說做好了 | `git diff`/`git log` 看到改動並自己重跑 | 對方的摘要 |

## 用在看板上

- coder 呼叫 `kanban_request_review` 或 `kanban_complete` 前：照上面的步驟，把指令與輸出放進摘要與 `metadata.tests_run`。
- reviewer 呼叫 `kanban_complete` 前：不採信送審摘要裡的輸出，自己在受審的 commit 上重跑。
- 輸出顯示失敗時，摘要第一行就寫失敗與數量，再寫其餘進度。
- 摘要裡出現「應該」「大概」「看起來」時，代表那一句還沒驗證：去跑指令，或把那句改成待確認。
