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
