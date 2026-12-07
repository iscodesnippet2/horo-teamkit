import time
from contextlib import closing

from hermes_cli.kanban_db import block_task, complete_task, create_task, get_task, list_comments

from hermes_teamkit import board as board_ops
from hermes_teamkit import config


def _task(board, **kw):
    with closing(board_ops.connect(board)) as conn:
        return create_task(conn, title=kw.pop("title", "work"), assignee=kw.pop("assignee", "t-worker"),
                           created_by=kw.pop("created_by", "t-owner"), board=board, **kw)


def _owner_cards(board):
    with closing(board_ops.connect(board)) as conn:
        return conn.execute("SELECT id, title, status FROM tasks WHERE created_by=?",
                            (config.CREATED_BY,)).fetchall()


def test_block_escalates_once_per_open_card(board, cfg):
    tid = _task(board)
    first = board_ops.escalate_block(board, tid, 1, "need data", cfg)
    again = board_ops.escalate_block(board, tid, 2, "still", cfg)
    assert first == again
    assert len(_owner_cards(board)) == 1
    with closing(board_ops.connect(board)) as conn:
        assert get_task(conn, first).assignee == "t-owner"
        assert any("still" in c.body for c in list_comments(conn, first))


def test_owner_cards_outrank_every_open_card(board, cfg):
    _task(board, priority=300)
    done = _task(board, priority=900)
    with closing(board_ops.connect(board)) as conn:
        complete_task(conn, done, result="ok")
    first = board_ops.escalate_block(board, _task(board), 1, "x", cfg)
    second = board_ops.escalate_block(board, _task(board), 1, "y", cfg)
    with closing(board_ops.connect(board)) as conn:
        assert get_task(conn, first).priority == get_task(conn, second).priority == 301


def test_owner_and_teamkit_cards_do_not_escalate(board, cfg):
    own = _task(board, assignee="t-owner")
    assert board_ops.escalate_block(board, own, 1, "x", cfg) is None
    tk = _task(board, created_by=config.CREATED_BY)
    assert board_ops.escalate_block(board, tk, 1, "x", cfg) is None


def test_tick_waits_while_active_then_wakes_once(board, cfg):
    tid = _task(board)
    now = time.time()
    assert board_ops.tick(board, cfg, now=now)["reason"] == "board active"
    with closing(board_ops.connect(board)) as conn:
        block_task(conn, tid, reason="wait", kind="needs_input")
    assert board_ops.tick(board, cfg, now=now)["reason"].startswith("idle")
    later = now + cfg["idle_seconds"] + 5
    woke = board_ops.tick(board, cfg, now=later)
    assert woke["action"] == "owner_card"
    with closing(board_ops.connect(board)) as conn:
        complete_task(conn, woke["task_id"], result="nothing to do")
    assert board_ops.tick(board, cfg, now=later + 10)["action"] == "none"
    assert len(_owner_cards(board)) == 1


def test_status_flags_foreign_cards(board, cfg):
    _task(board, created_by="t-worker", title="self-made")
    data = board_ops.status(board, cfg)
    assert [c["title"] for c in data["foreign_cards"]] == ["self-made"]
    assert data["last_tick"] is None


def test_tick_escalates_card_blocked_after_crash(board, cfg):
    tid = _task(board)
    with closing(board_ops.connect(board)) as conn:
        with conn:
            conn.execute("INSERT INTO task_runs (task_id, profile, status, started_at, outcome) "
                         "VALUES (?, 't-worker', 'crashed', ?, 'crashed')", (tid, int(time.time())))
            conn.execute("UPDATE tasks SET status='blocked', last_failure_error='exit 1' WHERE id=?", (tid,))
    woke = board_ops.tick(board, cfg)
    assert woke["action"] == "owner_card" and len(woke["task_ids"]) == 1
    with closing(board_ops.connect(board)) as conn:
        assert "crashed" in get_task(conn, woke["task_ids"][0]).body
        complete_task(conn, woke["task_ids"][0], result="fixed env")
    assert board_ops.tick(board, cfg)["action"] == "none"
    assert len(_owner_cards(board)) == 1


def test_tick_skips_finished_board(board, cfg):
    tid = _task(board)
    with closing(board_ops.connect(board)) as conn:
        complete_task(conn, tid, result="ok")
    assert board_ops.tick(board, cfg, now=time.time() + cfg["idle_seconds"] + 5)["reason"] == "nothing waiting"
    assert _owner_cards(board) == []


def _running(board, tmp_path, tool_at, started_at):
    import json
    import sqlite3

    tid = _task(board)
    db = tmp_path / "state.db"
    with closing(sqlite3.connect(db)) as sdb, sdb:
        sdb.execute("CREATE TABLE IF NOT EXISTS messages (session_id TEXT, role TEXT, timestamp REAL)")
        sdb.execute("INSERT INTO messages VALUES ('s1', 'tool', ?)", (tool_at,))
    with closing(board_ops.connect(board)) as conn, conn:
        conn.execute("INSERT INTO task_runs (task_id, profile, status, started_at) VALUES (?, 't-worker', 'running', ?)",
                     (tid, int(started_at)))
        conn.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))
        conn.execute("INSERT INTO task_events (task_id, kind, payload, created_at) VALUES (?, 'owner_admitted', ?, ?)",
                     (tid, json.dumps({"db": str(db), "session_id": "s1"}), int(started_at)))
    return tid


def test_tick_escalates_running_card_without_progress_once(board, cfg, tmp_path):
    now = time.time()
    tid = _running(board, tmp_path, tool_at=now - cfg["stall_seconds"] - 60, started_at=now - 3600)
    woke = board_ops.tick(board, cfg, now=now)
    assert woke["action"] == "owner_card" and len(woke["task_ids"]) == 1
    with closing(board_ops.connect(board)) as conn:
        assert "沒有進展" in get_task(conn, woke["task_ids"][0]).title
        assert any("owner 卡" in c.body for c in list_comments(conn, tid))
    assert board_ops.tick(board, cfg, now=now + 60)["reason"] == "board active"
    assert len(_owner_cards(board)) == 1


def test_tick_leaves_running_card_with_recent_tool_result(board, cfg, tmp_path):
    now = time.time()
    _running(board, tmp_path, tool_at=now - 60, started_at=now - 3600)
    assert board_ops.tick(board, cfg, now=now)["reason"] == "board active"
    assert _owner_cards(board) == []


def test_tick_escalates_triage_card_without_waiting_for_idle(board, cfg):
    _task(board)
    tid = _task(board, title="vague", triage=True)
    first = board_ops.tick(board, cfg)
    assert first["action"] == "owner_card" and len(first["task_ids"]) == 1
    with closing(board_ops.connect(board)) as conn:
        card = get_task(conn, first["task_ids"][0])
        assert card.assignee == "t-owner" and "開卡時就放在 triage" in card.body
        complete_task(conn, card.id, result="later")
    assert board_ops.tick(board, cfg)["reason"] == "board active"
    with closing(board_ops.connect(board)) as conn, conn:
        conn.execute("INSERT INTO task_events (task_id, kind, payload, created_at) "
                     "VALUES (?, 'block_loop_detected', '{}', ?)", (tid, int(time.time())))
    again = board_ops.tick(board, cfg)
    with closing(board_ops.connect(board)) as conn:
        assert "反覆擋卡" in get_task(conn, again["task_ids"][0]).body
    assert len(_owner_cards(board)) == 2


def test_tick_reescalates_card_still_blocked_after_owner_card_done(board, cfg, as_profile):
    from hermes_teamkit import tools

    tid = _task(board)
    with closing(board_ops.connect(board)) as conn:
        block_task(conn, tid, reason="C1 FAIL", kind="needs_input")
    first = board_ops.escalate_block(board, tid, 1, "C1 FAIL", cfg)
    rework = _task(board, title="rework")
    with closing(board_ops.connect(board)) as conn:
        from hermes_cli.kanban_db import link_tasks, recompute_ready

        link_tasks(conn, parent_id=rework, child_id=tid)
        complete_task(conn, rework, result="fixed")
        complete_task(conn, first, result="rework linked")
        recompute_ready(conn)
        assert get_task(conn, tid).status == "blocked"
    woke = board_ops.tick(board, cfg)
    assert woke["action"] == "owner_card" and len(woke["task_ids"]) == 1
    assert board_ops.tick(board, cfg)["action"] == "none"
    as_profile("t-worker")
    assert '"ok": false' in tools.unblock_card({"board": board, "task_id": tid, "reason": "x"})
    as_profile("t-owner")
    out = tools.unblock_card({"board": board, "task_id": tid, "reason": "rework 已完成"})
    assert '"status": "ready"' in out
    with closing(board_ops.connect(board)) as conn:
        assert any("rework 已完成" in c.body for c in list_comments(conn, tid))
