import subprocess

from hermes_teamkit import hooks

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
