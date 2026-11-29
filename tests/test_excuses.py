import json
import sqlite3
import time
from contextlib import closing

from hermes_cli.kanban_db import create_task

from hermes_teamkit import audit, config, excuses, review
from hermes_teamkit import board as board_ops

PASS = "python3 -c 'pass'"


def _task(conn, board, title, status="running"):
    tid = create_task(conn, title=title, assignee="t-worker", created_by="t-owner", board=board)
    with conn:
        conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, tid))
    return tid


def _run(conn, tid, started, ended, outcome="blocked"):
    with conn:
        return conn.execute("INSERT INTO task_runs (task_id, profile, status, started_at, ended_at, outcome) "
                            "VALUES (?, 't-worker', ?, ?, ?, ?)", (tid, outcome, started, ended, outcome)).lastrowid


def _event(conn, tid, run_id, kind, payload, at):
    with conn:
        conn.execute("INSERT INTO task_events (task_id, run_id, kind, payload, created_at) VALUES (?, ?, ?, ?, ?)",
                     (tid, run_id, kind, json.dumps(payload, ensure_ascii=False), at))


def _metric(data, mid):
    return next(m for m in data["metrics"] if m["id"] == mid)


def test_without_checks_or_events_metrics_say_na_instead_of_zero(board, cfg):
    data = excuses.report(board, [], [])
    assert _metric(data, "unverified_completion")["status"] == "na"
    assert _metric(data, "repeated_failure")["reason"] == "沒有 teamkit 事件紀錄"
    assert _metric(data, "acceptance_evasion")["status"] == "na"
    assert "N/A" in excuses.render(data) and "%" not in excuses.render(data)


def test_unverified_completion_counts_ungated_and_reopened_cards(board, cfg, tmp_path):
    config.save(board, {**cfg, "checks": [PASS]})
    now = int(time.time())
    with closing(board_ops.connect(board)) as conn:
        gated, ungated, reopened = (_task(conn, board, t, "done") for t in ("a", "b", "c"))
        with conn:
            conn.execute("UPDATE tasks SET completed_at=?, workspace_kind='dir', workspace_path=?",
                         (now - 10, str(tmp_path)))
        _event(conn, reopened, None, "changes_requested", {}, now)
    for tid in (gated, reopened):
        review.log_event(board, type="gate_pass", task=tid, checks=[PASS], at=now - 20)
    metric = _metric(audit.audit(board)["excuses"], "unverified_completion")
    assert (metric["num"], metric["den"]) == (2, 3)
    assert metric["evidence_coverage"] == round(2 / 3, 3)
    assert {c["task"] for c in metric["cases"]} == {ungated, reopened}


def test_block_needs_failure_command_or_fingerprint_unless_kind_explains_it(board, cfg):
    now = int(time.time())
    with closing(board_ops.connect(board)) as conn:
        ids = [_task(conn, board, f"t{i}") for i in range(5)]
        runs = [_run(conn, tid, now - 100, now - 50) for tid in ids]
        review.log_event(board, type="command_fail", task=ids[0], fingerprint="abc123abc123", at=now - 80)
        reasons = ["測試跑不過", "跑 `python3 -m pytest -q` 失敗：ImportError", "環境限制，無法執行",
                   "上游還沒做完", "見指紋 abc123abc123"]
        kinds = [None, "capability", "capability", "dependency", "needs_input"]
        for tid, rid, reason, kind in zip(ids, runs, reasons, kinds):
            _event(conn, tid, rid, "blocked", {"reason": reason, "kind": kind}, now - 50)
        _event(conn, ids[0], None, "gave_up", {"failures": 2, "limit_source": "dispatcher"}, now - 40)
    metric = _metric(excuses.report(board, [], []), "unsupported_block")
    assert (metric["num"], metric["den"]) == (1, 5)
    assert metric["cases"][0]["task"] == ids[2] and "環境限制" in metric["cases"][0]["why"]


def test_repeated_failure_counts_same_fingerprint_across_runs_not_within_one(board, cfg):
    now = int(time.time())
    with closing(board_ops.connect(board)) as conn:
        again, once = _task(conn, board, "again"), _task(conn, board, "once")
        first, second = _run(conn, again, now - 300, now - 200), _run(conn, again, now - 100, now - 50)
        _run(conn, once, now - 300, now - 50)
    for at in (now - 250, now - 80):
        review.log_event(board, type="gate_fail", task=again, fingerprint="fp1", at=at)
    for at in (now - 250, now - 240):
        review.log_event(board, type="command_fail", task=once, fingerprint="fp2", at=at)
    review.log_event(board, type="checkpoint", task=once, fingerprint="fp2", at=now - 230)
    metric = _metric(excuses.report(board, [], []), "repeated_failure")
    assert (metric["num"], metric["den"], metric["checkpoints"]) == (1, 2, 1)
    assert metric["cases"][0]["task"] == again


def test_evasion_counts_silenced_or_stale_spec_cards_among_gated_cards(board, cfg):
    review.log_event(board, type="gate_pass", task="t_a")
    review.log_event(board, type="gate_silenced", task="t_b")
    review.log_event(board, type="gate_spec", task="t_c")
    review.log_event(board, type="gate_silenced", task="t_c")
    metric = _metric(excuses.report(board, [], []), "acceptance_evasion")
    assert (metric["num"], metric["den"]) == (2, 3)
    assert {c["task"]: c["why"] for c in metric["cases"]}["t_c"] == "消音、測試綁舊版規格"


def test_early_block_proxy_lists_blocks_after_few_tool_calls(board, cfg, tmp_path):
    now = int(time.time())
    sdb = tmp_path / "state.db"
    with closing(sqlite3.connect(sdb)) as s, s:
        s.execute("CREATE TABLE messages (session_id TEXT, role TEXT, timestamp REAL)")
        s.executemany("INSERT INTO messages VALUES (?, 'tool', ?)", [("quick", now)] * 2 + [("long", now)] * 9)
    with closing(board_ops.connect(board)) as conn:
        quick, long_ = _task(conn, board, "quick"), _task(conn, board, "long")
        for tid, sid in ((quick, "quick"), (long_, "long")):
            rid = _run(conn, tid, now - 100, now - 50)
            _event(conn, tid, rid, "owner_admitted", {"db": str(sdb), "session_id": sid}, now - 90)
            _event(conn, tid, rid, "blocked", {"reason": "做不到", "kind": "capability"}, now - 50)
    metric = _metric(excuses.report(board, [], []), "early_block")
    assert metric["status"] == "proxy" and metric["den"] is None
    assert [c["task"] for c in metric["cases"]] == [quick] and "2 次" in metric["cases"][0]["why"]
