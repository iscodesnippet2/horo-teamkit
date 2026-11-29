from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional

from . import config, review

NUMBERS = re.compile(r"\d+")
HEX = re.compile(r"\b[0-9a-f]{7,}\b")


def failure_signature(output: str) -> str:
    lines = [l.strip() for l in output.strip().splitlines() if l.strip()][-3:]
    text = "\n".join(lines)
    return HEX.sub("#", NUMBERS.sub("#", text))


def fingerprint(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def repeats(board: str, task: Optional[str], fp: str) -> int:
    return sum(1 for e in review.read_events(board)
               if e.get("type") in ("command_fail", "gate_fail") and e.get("task") == task
               and e.get("fingerprint") == fp)


def limit(cfg: dict[str, Any]) -> int:
    return max(int(cfg.get("checkpoint_repeats") or 0), 0)


def notice(count: int, fp: str, owner: Optional[str], on_card: bool = True) -> str:
    head = f"teamkit 檢查點：同一個失敗已經出現 {count} 次(指紋 {fp})。不要再用同一條路重試。"
    if not on_card:
        return head + ("下一步二選一：1) 寫下新的假設與根據，再換做法；"
                       "2) 停下來回報做不到，附上錯誤輸出與已經試過的做法。")
    return head + (f"下一步三選一：1) 在卡片留言寫下新的假設與根據，再換做法；"
                   f"2) 用 kanban_block 擋住這張卡，附上錯誤輸出與已經試過的做法；"
                   f"3) 交給 {owner or 'owner'} 決定。" + ("已通知 owner。" if owner else ""))


def escalate(board: str, cfg: dict[str, Any], task: Optional[str], fp: str, count: int, sample: str) -> None:
    from contextlib import closing

    from . import board as board_ops

    if not cfg.get("owner") or not task or task != config.current_task():
        return
    body = "\n".join([
        f"## 目的\n決定卡片 {task} 的下一步：同一個失敗重複了 {count} 次。",
        "## 已知事實",
        f"- 失敗指紋：{fp}",
        f"- 最後的錯誤：\n```\n{sample[-1500:]}\n```",
        "## 做法\n判斷這是實作錯、規格錯，還是環境或架構根本做不到。做得到就寫下新做法給原 worker;"
        "做不到就擋住原卡並升級給指示者，附上證據。",
        f"## 完成條件\n{task} 有明確的下一步(換做法、擋住或升級),並寫明理由。",
        "## 回報\n留言在原卡與頂層卡。",
    ])
    with closing(board_ops.connect(board)) as conn:
        board_ops._owner_card(conn, board, cfg, title=f"Owner: {task} 同一個失敗重複 {count} 次", body=body,
                              key=f"teamkit-checkpoint:{task}:{fp}")


def on_command_result(tool_name: str = "", args: Optional[dict[str, Any]] = None, result: Any = None,
                      session_id: Optional[str] = None, **_: Any) -> Optional[str]:
    if tool_name != "terminal" or not isinstance(result, str):
        return None
    board = config.current_board(args if isinstance(args, dict) else None)
    cfg = config.load(board)
    if cfg is None or not limit(cfg):
        return None
    try:
        data = json.loads(result)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("exit_code") in (0, None):
        return None
    output = f"{data.get('output') or ''}\n{data.get('error') or ''}"
    fp = fingerprint(failure_signature(output))
    task = config.checkpoint_key(session_id)
    review.log_event(board, type="command_fail", profile=config.current_profile(), task=task, fingerprint=fp)
    count = repeats(board, task, fp)
    if count < limit(cfg):
        return None
    if count == limit(cfg):
        review.log_event(board, type="checkpoint", profile=config.current_profile(), task=task, fingerprint=fp,
                         count=count)
        escalate(board, cfg, task, fp, count, output)
    data["teamkit_checkpoint"] = notice(count, fp, cfg.get("owner"), on_card=config.current_task() is not None)
    return json.dumps(data, ensure_ascii=False)


def halted(board: str, cfg: dict[str, Any], task: Optional[str]) -> Optional[str]:
    n = limit(cfg)
    if not n or not task:
        return None
    counts: dict[str, int] = {}
    for e in review.read_events(board):
        if e.get("type") in ("command_fail", "gate_fail") and e.get("task") == task:
            counts[e["fingerprint"]] = counts.get(e["fingerprint"], 0) + 1
    worst = max(counts.items(), key=lambda kv: kv[1], default=(None, 0))
    if worst[1] < 2 * n:
        return None
    if task != config.current_task():
        return (f"teamkit 檢查點：同一個失敗已經出現 {worst[1]} 次(指紋 {worst[0]}),暫停執行指令。"
                f"停下來回報做不到，附上錯誤輸出與已經試過的做法。")
    return (f"teamkit 檢查點：同一個失敗已經出現 {worst[1]} 次(指紋 {worst[0]}),這張卡暫停執行指令。"
            f"用 kanban_block 擋住並附上錯誤與已試過的做法，或在卡片留言等 owner 決定。")
