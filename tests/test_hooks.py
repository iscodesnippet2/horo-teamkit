import subprocess

from hermes_teamkit import config, hooks

CFG = {"owner": "o", "reviewer": "r", "card_creators": ["c"], "require_template": False,
       "protected_branches": ["main"]}


def test_review_without_reviewer_gets_default():
    assert hooks.decide("kanban_request_review", {"summary": "s"}, CFG, "dev") == {
        "action": "modify", "args": {"reviewer": "r"}}


def test_review_keeps_explicit_reviewer_and_reviewer_self():
    assert hooks.decide("kanban_request_review", {"reviewer": "x"}, CFG, "dev") is None
    assert hooks.decide("kanban_request_review", {}, CFG, "r") is None


def test_only_creators_open_cards():
    assert hooks.decide("kanban_create", {}, CFG, "dev")["action"] == "block"
    assert hooks.decide("kanban_create", {}, CFG, "o") is None
    assert hooks.decide("kanban_create", {}, CFG, "c") is None


def test_require_template_blocks_raw_create_for_owner():
    assert hooks.decide("kanban_create", {}, {**CFG, "require_template": True}, "o")["action"] == "block"


def test_commit_on_protected_branch(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    blocked = hooks.decide("terminal", {"command": f"cd {tmp_path} && git commit -m x"}, CFG, "dev")
    assert blocked["action"] == "block"
    assert hooks.decide("terminal", {"command": f"git -C {tmp_path} commit -m x"}, CFG, "dev")["action"] == "block"
    subprocess.run(["git", "-C", str(tmp_path), "checkout", "-q", "-b", "wt/t_1"], check=True)
    assert hooks.decide("terminal", {"command": f"cd {tmp_path} && git commit -m x"}, CFG, "dev") is None


def test_other_commands_pass(tmp_path):
    assert hooks.decide("terminal", {"command": "git status"}, CFG, "dev") is None
    assert hooks.decide("terminal", {"command": "echo git commit"}, CFG, "dev") is None
    assert hooks.decide("read_file", {}, CFG, "dev") is None


def test_pre_tool_call_ignores_boards_without_config(monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_BOARD", "no-such-board")
    assert hooks.pre_tool_call("kanban_create", {}) is None


def test_board_comes_from_the_profiles_team_not_the_gateway_env(board, monkeypatch):
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_boards import create_board

    other = f"{board}x"
    create_board(other)
    config.save(board, {**config.DEFAULTS, "owner": "solo-owner", "roles": ["solo-owner"]})
    monkeypatch.setenv("HERMES_KANBAN_BOARD", other)
    monkeypatch.setattr(config, "current_profile", lambda: "solo-owner")
    assert config.current_board() == board
    assert config.current_board({"board": other}) == other
    monkeypatch.setattr(config, "current_profile", lambda: "stranger")
    with kb.scoped_current_board(board):
        assert config.current_board() == board


def test_workspace_falls_back_to_board_workdir_outside_a_worker(board, monkeypatch, tmp_path):
    from hermes_cli.kanban_db_boards import write_board_metadata

    monkeypatch.delenv("HERMES_KANBAN_WORKSPACE", raising=False)
    write_board_metadata(board, default_workdir=str(tmp_path))
    assert config.workspace(board) == str(tmp_path)
    monkeypatch.setenv("HERMES_KANBAN_WORKSPACE", "/worker/ws")
    assert config.workspace(board) == "/worker/ws"


def test_rules_skip_profiles_outside_the_team_unless_they_run_a_card(board, cfg, as_profile, monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_BOARD", board)
    monkeypatch.delenv("HERMES_KANBAN_TASK", raising=False)
    create = {"title": "x", "assignee": "t-worker"}
    as_profile("someone-else")
    assert config.session_config() == (board, None)
    assert hooks.pre_tool_call("kanban_create", create) is None
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_1")
    assert hooks.pre_tool_call("kanban_create", create)["action"] == "block"
    monkeypatch.delenv("HERMES_KANBAN_TASK")
    as_profile("t-worker")
    assert hooks.pre_tool_call("kanban_create", create)["action"] == "block"
