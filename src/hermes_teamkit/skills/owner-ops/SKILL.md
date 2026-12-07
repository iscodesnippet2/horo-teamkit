---
name: owner-ops
description: 看板 owner 的例外處理：卡片被擋、逾時、閒置喚醒、review 卡住、非授權開卡。收到 teamkit 開的 owner 卡時讀。
---

# Owner 例外處理

## 被擋住的卡(依 block kind)
- `transient`:重派一次。
- `dependency`:補 parent;不要把支援卡 link 成被擋卡的 child,會互等。
- `capability`:換 assignee,或把做不到的部分拆成另一張卡。
- `needs_input`:有授權就決定並寫明理由；超出授權才升級，附證據、選項與需要的決定。
- 處理好後用 `teamkit_unblock` 解除並寫理由。擋卡不會因為補了 parent 或留言自己解除；Hermes 不給卡片 worker 用 `kanban_unblock`。owner 卡完成後卡還被擋住，tick 會再開一張 owner 卡(只一次)。

## 逾時
有進度(交接留言或新 commit)就提高 max_turns 接著跑，只延一次；沒進度就拆小或補事實重派；同一張第二次逾時才回報指示者。

## 閒置喚醒
`hermes teamkit tick` 每段閒置期只開一張 owner 卡。回報「沒有可推進的卡」後，要等看板上有新事件(開卡、留言)才會再被叫醒。

## review 久停
`hermes teamkit status` 列出久停在 review 的卡時，先看最後事件；限流後殘留的錯誤會讓審查不派工，換 assignee 可清掉：
`hermes kanban reassign <id> none` 再 `hermes kanban reassign <id> <reviewer>`。

## 非授權者開的卡
status 的「非授權者開的卡」不是你或指示者開的。讀過再決定保留、改派或封存，並在卡上寫明。
