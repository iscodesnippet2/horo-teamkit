import json

from hermes_teamkit import checkpoint, config, hooks, review


def fail(n, text="garage-signer: command not found"):
    return json.dumps({"output": f"step {n}\n{text}", "exit_code": 127, "error": None})


def test_same_failure_triggers_checkpoint_then_halts(board, cfg, as_profile, monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_BOARD", board)
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_1")
    as_profile("t-worker")
    assert checkpoint.on_command_result("terminal", {}, json.dumps({"output": "ok", "exit_code": 0})) is None
    assert checkpoint.on_command_result("terminal", {}, fail(1)) is None
    assert checkpoint.on_command_result("terminal", {}, fail(2)) is None
    third = json.loads(checkpoint.on_command_result("terminal", {}, fail(3)))
    assert "3 次" in third["teamkit_checkpoint"] and third["exit_code"] == 127
    assert [e["type"] for e in review.read_events(board)].count("checkpoint") == 1
    from contextlib import closing
    from hermes_teamkit import board as board_ops
    with closing(board_ops.connect(board)) as conn:
        titles = [r[0] for r in conn.execute("SELECT title FROM tasks WHERE created_by='teamkit'")]
    assert titles == ["Owner: t_1 同一個失敗重複 3 次"]
    assert checkpoint.on_command_result("terminal", {}, fail(4, "other error")) is None
    assert hooks.pre_tool_call("terminal", {"command": "ls"}) is None
    for n in range(4, 7):
        checkpoint.on_command_result("terminal", {}, fail(n))
    blocked = hooks.pre_tool_call("terminal", {"command": "ls"})
    assert blocked["action"] == "block" and "kanban_block" in blocked["message"]
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_2")
    assert hooks.pre_tool_call("terminal", {"command": "ls"}) is None


def test_checkpoint_off_and_waiver(board, cfg, as_profile, monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_BOARD", board)
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_1")
    as_profile("t-worker")
    config.save(board, {**cfg, "checkpoint_repeats": 0})
    for n in range(8):
        assert checkpoint.on_command_result("terminal", {}, fail(n)) is None
    config.save(board, {**cfg, "gate_waivers": ["t_1"]})
    for n in range(8):
        checkpoint.on_command_result("terminal", {}, fail(n))
    assert hooks.pre_tool_call("terminal", {"command": "ls"}) is None


def test_signature_ignores_numbers():
    assert checkpoint.failure_signature("line 12 failed") == checkpoint.failure_signature("line 99 failed")


def test_oneshot_sessions_count_separately(board, cfg, as_profile, monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_BOARD", board)
    monkeypatch.delenv("HERMES_KANBAN_TASK", raising=False)
    as_profile("t-worker")
    for n in range(2):
        assert checkpoint.on_command_result("terminal", {}, fail(n), session_id="a") is None
    assert checkpoint.on_command_result("terminal", {}, fail(9), session_id="b") is None
    third = json.loads(checkpoint.on_command_result("terminal", {}, fail(3), session_id="a"))
    assert "停下來回報" in third["teamkit_checkpoint"] and "kanban_block" not in third["teamkit_checkpoint"]
    for n in range(3):
        checkpoint.on_command_result("terminal", {}, fail(n), session_id="a")
    assert "停下來回報" in hooks.pre_tool_call("terminal", {"command": "ls"}, session_id="a")["message"]
    assert hooks.pre_tool_call("terminal", {"command": "ls"}, session_id="b") is None
    from contextlib import closing
    from hermes_teamkit import board as board_ops
    with closing(board_ops.connect(board)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM tasks WHERE created_by='teamkit'").fetchone()[0] == 0
