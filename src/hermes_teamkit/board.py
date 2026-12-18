from __future__ import annotations

import json
import time
from contextlib import closing
from typing import Any, Optional

from . import config

ACTIVE = ("ready", "running", "review")
WAITING = ("triage", "todo", "scheduled", "blocked")
CLOSED = ("done", "archived")


def connect(board: str):
    from hermes_cli.kanban_db_connect import connect as kb_connect

    return kb_connect(board=board)


def _owner_card(conn, board: str, cfg: dict[str, Any], *, title: str, body: str, key: str) -> Optional[str]:
    from hermes_cli.kanban_db import create_task

    top = conn.execute(f"SELECT MAX(priority) FROM tasks WHERE status NOT IN {CLOSED} "
                       "AND (created_by IS NULL OR created_by != ?)", (config.CREATED_BY,)).fetchone()[0]
    return create_task(
        conn,
        title=title[:200],
        body=body,
        assignee=cfg["owner"],
        created_by=config.CREATED_BY,
        idempotency_key=key,
        max_runtime_seconds=cfg["max_runtime_seconds"],
        priority=max(top or 0, 0) + 1,
        board=board,
    )


def escalate_block(board: str, task_id: str, run_id: Optional[int], reason: Optional[str],
                   cfg: dict[str, Any]) -> Optional[str]:
    from hermes_cli.kanban_db import get_task

    if not cfg.get("owner"):
        return None
    with closing(connect(board)) as conn:
        task = get_task(conn, task_id)
        if task is None or task.created_by == config.CREATED_BY or task.assignee == cfg["owner"]:
            return None
        kind = getattr(task, "block_kind", None) or "untyped"
        open_card = conn.execute(
            "SELECT id FROM tasks WHERE created_by=? AND idempotency_key LIKE ? "
            "AND status NOT IN ('done','archived') LIMIT 1",
            (config.CREATED_BY, f"teamkit-block:{task_id}:%"),
        ).fetchone()
        if open_card:
            from hermes_cli.kanban_db import add_comment

            add_comment(conn, open_card[0], config.CREATED_BY,
                        f"{task_id} 又被擋住(run {run_id},kind {kind}):{reason or '(未提供)'}")
            return open_card[0]
        body = "\n".join([
            f"## 目的\n處理被擋住的卡 {task_id}({task.title})。",
            "## 已知事實",
            f"- assignee: {task.assignee}",
            f"- block kind: {kind}",
            f"- run: {run_id}",
            f"- 原因: {reason or '(未提供)'}",
            "## 做法\n依 block kind 處理:transient 重派一次；dependency 補 parent;"
            "capability 換人或拆掉做不到的部分;needs_input 有授權就決定並寫明，沒有就升級給指示者。"
            f"處理好之後用 `teamkit_unblock` 解除 {task_id}(擋卡不會自己解除，補了 parent 也一樣)。",
            f"## 完成條件\n{task_id} 已用 teamkit_unblock 解除，或已升級並說明需要的決定。",
            "## 回報\n留言在原卡與頂層卡。",
        ])
        return _owner_card(conn, board, cfg, title=f"Owner: {task_id} blocked ({kind}) — {task.title}",
                           body=body, key=f"teamkit-block:{task_id}:{run_id or 0}")


def _counts(conn) -> dict[str, int]:
    rows = conn.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status").fetchall()
    return {row[0]: row[1] for row in rows}


FAILED = ("crashed", "gave_up", "timed_out")


def _failed(conn, owner: str) -> list[tuple]:
    rows = conn.execute(
        "SELECT t.id, r.id, r.outcome, t.last_failure_error FROM tasks t "
        "JOIN task_runs r ON r.id = (SELECT MAX(id) FROM task_runs WHERE task_id=t.id) "
        "WHERE t.status='blocked' AND (t.created_by IS NULL OR t.created_by != ?) AND t.assignee != ? "
        f"AND r.outcome IN ({','.join('?' * len(FAILED))})",
        (config.CREATED_BY, owner, *FAILED),
    ).fetchall()
    return [r for r in rows if not conn.execute(
        "SELECT 1 FROM tasks WHERE created_by=? AND (idempotency_key=? OR "
        "(idempotency_key LIKE ? AND status NOT IN ('done','archived'))) LIMIT 1",
        (config.CREATED_BY, f"teamkit-block:{r[0]}:{r[1]}", f"teamkit-block:{r[0]}:%"),
    ).fetchone()]


def _still_blocked(conn, owner: str) -> list[tuple]:
    rows = conn.execute(
        "SELECT id, title FROM tasks WHERE status='blocked' AND (created_by IS NULL OR created_by != ?) "
        "AND assignee != ?", (config.CREATED_BY, owner),
    ).fetchall()
    out = []
    for task_id, title in rows:
        handled = conn.execute(
            "SELECT id, status FROM tasks WHERE created_by=? AND idempotency_key LIKE ? "
            "ORDER BY created_at DESC, id DESC", (config.CREATED_BY, f"teamkit-block:{task_id}:%"),
        ).fetchall()
        if not handled or any(status not in CLOSED for _, status in handled):
            continue
        key = f"teamkit-reblock:{task_id}:{handled[0][0]}"
        if not conn.execute("SELECT 1 FROM tasks WHERE idempotency_key=? LIMIT 1", (key,)).fetchone():
            out.append((task_id, title, handled[0][0], key))
    return out


def escalate_still_blocked(conn, board: str, cfg: dict[str, Any], task_id: str, title: str,
                           handled_by: str, key: str) -> Optional[str]:
    from hermes_cli.kanban_db import add_comment

    body = "\n".join([
        f"## 目的\n{task_id}({title})在 owner 卡 {handled_by} 完成後仍然被擋住。",
        "## 已知事實",
        f"- {handled_by} 已完成，但 {task_id} 還是 blocked;擋卡不會因為補了 parent 或留言而自己解除。",
        f"## 做法\n看 `hermes kanban show` 與 {handled_by} 的完成摘要。已處理好就用 `teamkit_unblock` 解除並寫理由；"
        "還在等指示者的決定，就在原卡寫明在等什麼。",
        f"## 完成條件\n{task_id} 已解除，或原卡寫明在等誰的什麼決定。",
        "## 回報\n留言在原卡與頂層卡。",
    ])
    card = _owner_card(conn, board, cfg, title=f"Owner: {task_id} 處理後仍被擋住 — {title}", body=body, key=key)
    add_comment(conn, task_id, config.CREATED_BY, f"teamkit:{handled_by} 完成後仍被擋住，已開 owner 卡 {card}。")
    return card


def last_progress(conn, task_id: str, run_id: int, started_at: float) -> float:
    import sqlite3

    latest = float(started_at)
    for (payload,) in conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='owner_admitted' AND created_at>=? "
            "ORDER BY id DESC LIMIT 1", (task_id, started_at)):
        try:
            data = json.loads(payload or "{}")
            with closing(sqlite3.connect(f"file:{data['db']}?mode=ro", uri=True)) as sdb:
                row = sdb.execute("SELECT MAX(timestamp) FROM messages WHERE session_id=? AND role='tool'",
                                  (data["session_id"],)).fetchone()
        except (ValueError, KeyError, TypeError, sqlite3.Error):
            continue
        if row and row[0]:
            latest = max(latest, float(row[0]))
    return latest


def _stalled(conn, cfg: dict[str, Any], now: float) -> list[tuple]:
    limit = int(cfg.get("stall_seconds") or 0)
    if not limit:
        return []
    rows = conn.execute(
        "SELECT t.id, t.title, t.assignee, r.id, r.started_at FROM tasks t "
        "JOIN task_runs r ON r.id = (SELECT MAX(id) FROM task_runs WHERE task_id=t.id) "
        "WHERE t.status='running' AND r.ended_at IS NULL AND (t.created_by IS NULL OR t.created_by != ?) "
        "AND t.assignee != ?",
        (config.CREATED_BY, cfg["owner"]),
    ).fetchall()
    stalled = []
    for task_id, title, assignee, run_id, started_at in rows:
        if conn.execute("SELECT 1 FROM tasks WHERE idempotency_key=? LIMIT 1",
                        (f"teamkit-stall:{task_id}:{run_id}",)).fetchone():
            continue
        quiet = now - last_progress(conn, task_id, run_id, started_at)
        if quiet >= limit:
            stalled.append((task_id, title, assignee, run_id, int(quiet)))
    return stalled


def escalate_stall(conn, board: str, cfg: dict[str, Any], task_id: str, title: str, assignee: str,
                   run_id: int, quiet: int) -> Optional[str]:
    from hermes_cli.kanban_db import add_comment

    body = "\n".join([
        f"## 目的\n處理沒有進展的卡 {task_id}({title})。",
        "## 已知事實",
        f"- assignee: {assignee}",
        f"- run: {run_id}",
        f"- 已經 {quiet // 60} 分鐘沒有任何工具呼叫結果(worker 還在跑，但沒有在做事)。",
        "## 做法\n先看該 profile 的 logs/agent.log 判斷是模型卡住還是指令在等。"
        "卡住就改派給能做的 profile(必要時換模型)、把卡拆小重派，或自己完成；不要只是繼續等。",
        f"## 完成條件\n{task_id} 重新有進展，或已改派、拆小、自己完成，並寫明理由。",
        "## 回報\n留言在原卡與頂層卡。",
    ])
    card = _owner_card(conn, board, cfg, title=f"Owner: {task_id} {quiet // 60} 分鐘沒有進展 — {title}",
                       body=body, key=f"teamkit-stall:{task_id}:{run_id}")
    add_comment(conn, task_id, config.CREATED_BY, f"teamkit:{quiet // 60} 分鐘沒有工具呼叫結果，已開 owner 卡 {card}。")
    return card


TRIAGE_EVENTS = ("created", "block_loop_detected")


def _triaged(conn) -> list[tuple]:
    rows = conn.execute(
        "SELECT t.id, t.title, t.assignee, "
        f"(SELECT MAX(e.id) FROM task_events e WHERE e.task_id=t.id AND e.kind IN {TRIAGE_EVENTS}) FROM tasks t "
        "WHERE t.status='triage' AND (t.created_by IS NULL OR t.created_by != ?)",
        (config.CREATED_BY,),
    ).fetchall()
    return [r for r in rows if not conn.execute("SELECT 1 FROM tasks WHERE idempotency_key=? LIMIT 1",
                                                (f"teamkit-triage:{r[0]}:{r[3] or 0}",)).fetchone()]


def escalate_triage(conn, board: str, cfg: dict[str, Any], task_id: str, title: str, assignee: Optional[str],
                    event_id: Optional[int]) -> Optional[str]:
    from hermes_cli.kanban_db import add_comment

    loop = event_id is not None and conn.execute("SELECT kind FROM task_events WHERE id=?",
                                                 (event_id,)).fetchone()[0] == "block_loop_detected"
    why = ("同一個原因反覆擋卡，Hermes 判定陷入循環，移到 triage" if loop
           else "開卡時就放在 triage,等人把規格補完整")
    body = "\n".join([
        f"## 目的\n處理 triage 裡的卡 {task_id}({title})。auto_decompose 關著，沒有人處理就會一直停在這裡。",
        "## 已知事實",
        f"- assignee: {assignee or '(未指派)'}",
        f"- {why}",
        "## 做法\n先看 `hermes kanban show` 與 `hermes kanban log`。"
        + ("先處理反覆擋卡的原因(補事實、改派、拆小);需要指示者決定的事寫明證據與選項後升級。" if loop else "")
        + "用 `teamkit_open_card` 開出規格完整的卡並 link,再在原卡留言指向新卡後 archive 原卡。",
        f"## 完成條件\n{task_id} 已不在 triage,工作由新卡或原卡接手，並寫明理由。",
        "## 回報\n留言在原卡與頂層卡。",
    ])
    card = _owner_card(conn, board, cfg, title=f"Owner: {task_id} 在 triage — {title}", body=body,
                       key=f"teamkit-triage:{task_id}:{event_id or 0}")
    add_comment(conn, task_id, config.CREATED_BY, f"teamkit:卡片在 triage,已開 owner 卡 {card}。")
    return card


def tick(board: str, cfg: dict[str, Any], now: Optional[float] = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    result: dict[str, Any] = {"board": board, "action": "none"}
    record_tick(board, now)
    if not cfg.get("owner"):
        result["reason"] = "no owner configured"
        return result
    from . import chat, spec

    if cfg.get("conversation"):
        try:
            if chat.load_state(board).get("owner") != cfg["owner"]:
                result["conversation"] = chat.open_conversation(board, cfg)
            result["pushed"] = chat.push(board, cfg)
        except Exception as exc:
            result["conversation_error"] = str(exc)

    if spec.enabled(cfg):
        spec.sync(board, cfg, now=now)
        with closing(connect(board)) as conn:
            found = spec.sweep(board, cfg, conn)
            if found:
                card = spec.escalate(board, cfg, conn, found)
                result.update(spec_leftovers=len(found), spec_card=card)
    with closing(connect(board)) as conn:
        failed = _failed(conn, cfg["owner"])
    if failed:
        cards = [escalate_block(board, task_id, run_id,
                                f"worker {outcome} 後被 dispatcher 擋下；先看 `hermes kanban log {task_id}` 與該 "
                                f"profile 的 logs/managed-worker.log。最後錯誤:{(error or '(無)')[:300]}", cfg)
                 for task_id, run_id, outcome, error in failed]
        result.update(action="owner_card", task_ids=[c for c in cards if c])
        return result
    with closing(connect(board)) as conn:
        still = _still_blocked(conn, cfg["owner"])
        if still:
            cards = [escalate_still_blocked(conn, board, cfg, *row) for row in still]
            result.update(action="owner_card", task_ids=[c for c in cards if c])
            return result
        stalled = _stalled(conn, cfg, now)
        if stalled:
            from . import review

            cards = [escalate_stall(conn, board, cfg, *row) for row in stalled]
            for task_id, _title, _assignee, _run, quiet in stalled:
                review.log_event(board, type="stall", task=task_id, quiet=quiet)
            result.update(action="owner_card", task_ids=[c for c in cards if c])
            return result
        triaged = _triaged(conn)
        if triaged:
            cards = [escalate_triage(conn, board, cfg, *row) for row in triaged]
            result.update(action="owner_card", task_ids=[c for c in cards if c])
            return result
        counts = _counts(conn)
        result["counts"] = counts
        if any(counts.get(s, 0) for s in ACTIVE):
            result["reason"] = "board active"
            return result
        if not any(counts.get(s, 0) for s in WAITING):
            result["reason"] = "nothing waiting"
            return result
        open_owner = conn.execute(
            "SELECT id FROM tasks WHERE assignee=? AND created_by=? AND status NOT IN ('done','archived') LIMIT 1",
            (cfg["owner"], config.CREATED_BY),
        ).fetchone()
        if open_owner:
            result["reason"] = f"owner card {open_owner[0]} still open"
            return result
        last = conn.execute(
            "SELECT e.id, e.created_at FROM task_events e JOIN tasks t ON t.id=e.task_id "
            "WHERE t.created_by IS NOT ? ORDER BY e.id DESC LIMIT 1",
            (config.CREATED_BY,),
        ).fetchone()
        if last is None:
            result["reason"] = "no activity yet"
            return result
        key = f"teamkit-idle:{board}:{last[0]}"
        notified = conn.execute("SELECT id FROM tasks WHERE idempotency_key=? LIMIT 1", (key,)).fetchone()
        if notified:
            result["reason"] = f"this idle period already handled by {notified[0]}"
            return result
        idle_for = now - float(last[1])
        if idle_for < cfg["idle_seconds"]:
            result["reason"] = f"idle {int(idle_for)}s < {cfg['idle_seconds']}s"
            return result
        waiting = ", ".join(f"{s}={counts[s]}" for s in WAITING if counts.get(s))
        body = "\n".join([
            "## 目的\n看板閒置，檢查有沒有該推進的工作。",
            f"## 已知事實\n- 閒置 {int(idle_for)} 秒\n- 等待中: {waiting or '無'}",
            "## 做法\n先補審查通過但還沒驗收的變更與逾時卡的交接，再推進開著的目標卡；沒有目標卡就完成本卡。",
            "## 完成條件\n每張等待中的卡都有下一步，或已寫明為何等待。",
            "## 回報\n完成摘要列出推進了哪些卡。",
        ])
        task_id = _owner_card(conn, board, cfg, title=f"Owner: board {board} is idle", body=body,
                              key=key)
        result.update(action="owner_card", task_id=task_id)
        return result


def tick_record_path(board: str):
    return config.board_path(board) / "teamkit-tick.json"


def record_tick(board: str, now: float) -> None:
    path = tick_record_path(board)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": now}), encoding="utf-8")


def last_tick(board: str) -> Optional[float]:
    try:
        return float(json.loads(tick_record_path(board).read_text(encoding="utf-8"))["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def status(board: str, cfg: Optional[dict[str, Any]], now: Optional[float] = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    out: dict[str, Any] = {"board": board, "configured": cfg is not None}
    if cfg is not None:
        out.update(owner=cfg.get("owner"), reviewer=cfg.get("reviewer"),
                   card_creators=sorted(config.creators(cfg)), roles=list(cfg.get("roles") or []))
    with closing(connect(board)) as conn:
        out["counts"] = _counts(conn)
        out["running"] = [
            {"id": r[0], "assignee": r[1], "minutes": int((now - (r[2] or now)) / 60), "title": r[3]}
            for r in conn.execute(
                "SELECT id, assignee, started_at, title FROM tasks WHERE status='running' ORDER BY started_at")
        ]
        out["blocked"] = [
            {"id": r[0], "assignee": r[1], "kind": r[2], "title": r[3]}
            for r in conn.execute("SELECT id, assignee, block_kind, title FROM tasks WHERE status='blocked'")
        ]
        stale_review = []
        for r in conn.execute("SELECT id, assignee, title FROM tasks WHERE status='review'"):
            ev = conn.execute("SELECT kind, created_at FROM task_events WHERE task_id=? ORDER BY id DESC LIMIT 1",
                              (r[0],)).fetchone()
            if ev and now - float(ev[1]) > 1800:
                stale_review.append({"id": r[0], "assignee": r[1], "last_event": ev[0],
                                     "minutes": int((now - float(ev[1])) / 60), "title": r[2]})
        out["stale_review"] = stale_review
        if cfg is not None:
            allowed = config.creators(cfg) | {config.CREATED_BY, "user", None}
            out["foreign_cards"] = [
                {"id": r[0], "created_by": r[1], "title": r[2]}
                for r in conn.execute("SELECT id, created_by, title FROM tasks WHERE status NOT IN ('done','archived')")
                if r[1] not in allowed
            ]
    out["last_tick"] = last_tick(board)
    return out
