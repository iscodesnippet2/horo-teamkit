import time
from contextlib import closing

from hermes_teamkit import audit, config, review
from hermes_teamkit import board as board_ops

PASS = "python3 -c 'pass'"
FAIL = "python3 -c 'raise SystemExit(1)'"


def _done(board, title, path):
    from hermes_cli.kanban_db import create_task

    with closing(board_ops.connect(board)) as conn:
        task_id = create_task(conn, title=title, assignee="t-worker", created_by="t-owner", board=board,
                              workspace_kind="dir", workspace_path=str(path))
        with conn:
            conn.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=?", (int(time.time()), task_id))
    return task_id


def test_audit_finds_ungated_and_failing_cards(board, cfg, tmp_path):
    config.save(board, {**cfg, "checks": [PASS]})
    gated = _done(board, "有過閘門", tmp_path)
    review.log_event(board, type="gate_pass", task=gated, checks=[PASS], at=time.time() - 1)
    ungated = _done(board, "沒過閘門", tmp_path)
    data = audit.audit(board)
    assert [c["gate_passed"] for c in data["cards"]] == [True, False]
    assert len(data["findings"]) == 1 and ungated in data["findings"][0]
    assert audit.exit_code(data) == 1

    config.save(board, {**cfg, "checks": [FAIL]})
    messages = " ".join(audit.audit(board)["findings"])
    assert "檢查清單和現在不同" in messages and "現在重跑" in messages
    assert "現在重跑" not in " ".join(audit.audit(board, rerun=False)["findings"])


def test_audit_without_checks_reports_nothing(board, cfg, tmp_path):
    _done(board, "x", tmp_path)
    data = audit.audit(board)
    assert data["findings"] == [] and "沒有發現問題" in audit.render(data)
