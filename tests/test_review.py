import json
import time
from contextlib import closing

import pytest

from hermes_teamkit import board as board_ops
from hermes_teamkit import config, review, tools

ROLES = ["t-owner", "t-coder", "t-verifier"]


@pytest.fixture
def team(board):
    from hermes_cli.profiles import create_profile, profile_exists

    for name in ROLES:
        if not profile_exists(name):
            create_profile(name, no_alias=True)
        review.soul_path(name).write_text(f"你是 {name}。\n", encoding="utf-8")
    data = {**config.DEFAULTS, "preset": "trio", "owner": "t-owner", "reviewer": "t-verifier", "roles": ROLES,
            "card_creators": ["t-owner"]}
    config.save(board, data)
    return board, config.load(board)


def _work(board, title, rejected=False):
    from hermes_cli.kanban_db import _append_event, create_task

    with closing(board_ops.connect(board)) as conn:
        task_id = create_task(conn, title=title, assignee="t-coder", created_by="t-owner", board=board)
        with conn:
            conn.execute("INSERT INTO task_runs (task_id, profile, status, started_at, outcome) "
                         "VALUES (?, 't-coder', 'done', ?, 'review_requested')", (task_id, int(time.time())))
            _append_event(conn, task_id, "review_requested", {"implementer": "t-coder", "reviewer": "t-verifier"})
            if rejected:
                _append_event(conn, task_id, "changes_requested",
                              {"implementer": "t-coder", "reviewer": "t-verifier", "reason": "x"})
            conn.execute("UPDATE tasks SET status='done' WHERE id=?", (task_id,))
    return task_id


def test_stats_and_interactions(team):
    board, cfg = team
    ok, bad = _work(board, "a"), _work(board, "b", rejected=True)
    review.log_event(board, type="hook_block", profile="t-coder", rule="開卡權限")
    numbers = review.stats(board, ROLES)
    assert numbers["t-coder"]["changes_received"] == 1 and numbers["t-verifier"]["changes_given"] == 1
    assert numbers["t-verifier"]["approved_given"] == 2
    assert numbers["t-coder"]["hook_blocks"] == {"開卡權限": 1}
    assert numbers["t-coder"]["problem_signals"] == 2
    pairs = review.interactions(board, ROLES)
    assert set(pairs[("t-coder", "t-verifier")]["cards"]) == {ok, bad}
    assert pairs[("t-coder", "t-owner")]["kinds"] == ["開卡"]
    assert ("t-owner", "t-verifier") not in pairs


def test_cycle_cards_and_blind_submission(team, as_profile):
    board, cfg = team
    ok, bad = _work(board, "a"), _work(board, "b", rejected=True)
    meta = review.start_cycle(board, cfg)
    kinds = {(a["reviewer"], a["subject"]): a["kind"] for a in meta["assignments"]}
    assert kinds[("t-owner", "t-coder")] == "leader_to_member"
    assert kinds[("t-coder", "t-owner")] == "member_to_leader"
    assert kinds[("t-verifier", "t-coder")] == "peer"
    assert all(kinds[(n, n)] == "self" for n in ROLES)
    assert ("t-owner", "t-verifier") not in kinds
    from hermes_cli.kanban_db import get_task

    with closing(board_ops.connect(board)) as conn:
        assert get_task(conn, meta["synthesis_task"]).status == "todo"
    cycle = meta["cycle"]
    as_profile("t-verifier")
    call = lambda **a: json.loads(tools.review_submit({"board": board, "cycle": cycle, **a}))
    assert "沒有引用卡號" in call(subject="t-coder", items=[{"kind": "strength", "finding": "x", "cards": []}])["error"]
    assert "沒有被分配" in call(subject="t-owner", items=[{"kind": "strength", "finding": "x", "cards": [ok]}])["error"]
    assert "suggestion" in call(subject="t-coder", items=[{"kind": "problem", "finding": "x", "cards": [ok]}])["error"]
    assert call(subject="t-coder", items=[{"kind": "strength", "finding": "穩", "cards": [bad]}])["ok"]
    as_profile("t-coder")
    assert not json.loads(tools.review_bundle({"board": board, "cycle": cycle}))["ok"]
    as_profile("t-owner")
    data = json.loads(tools.review_bundle({"board": board, "cycle": cycle}))
    messages = " ".join(f["message"] for f in data["flags"])
    assert "曾被退件" in messages and "沒有交出" in messages


def test_propose_and_apply_with_conflict_check(team, as_profile):
    board, cfg = team
    _work(board, "a")
    cycle = review.start_cycle(board, cfg)["cycle"]
    as_profile("t-coder")
    edit = [{"old": "你是 t-coder。", "new": "你是 t-coder。送審前跑全部測試。"}]
    assert not json.loads(tools.review_propose({"board": board, "cycle": cycle, "subject": "t-coder",
                                                "edits": edit, "rationale": "y"}))["ok"]
    as_profile("t-owner")
    assert json.loads(tools.review_propose({"board": board, "cycle": cycle, "subject": "t-coder",
                                            "edits": edit, "rationale": "卡 a"}))["ok"]
    view = review.cycle_view(board, cycle)
    assert "+你是 t-coder。送審前跑全部測試。" in view["proposals"][0]["diff"]
    review.soul_path("t-coder").write_text("手改過\n", encoding="utf-8")
    with pytest.raises(ValueError):
        review.apply(board, cycle, "t-coder")
    review.apply(board, cycle, "t-coder", force=True)
    assert review.read_soul("t-coder").startswith("你是 t-coder。送審前")
    assert list(review.soul_path("t-coder").parent.glob("SOUL.md.bak-teamkit-*"))


def test_hook_block_is_logged(team, as_profile, monkeypatch):
    from hermes_teamkit import hooks

    board, cfg = team
    monkeypatch.setenv("HERMES_KANBAN_BOARD", board)
    as_profile("t-coder")
    assert hooks.pre_tool_call("kanban_create", {"title": "x"})["action"] == "block"
    assert review.read_events(board)[-1]["rule"] == "開卡權限"


def test_synthesis_asks_for_same_language_and_no_bloat():
    body = review.synthesis_body("R1", "t-owner")
    assert "原 SOUL.md 的語言" in body and "只寫一處" in body


def test_propose_edits_keep_untouched_lines(team, as_profile):
    board, cfg = team
    _work(board, "a")
    review.soul_path("t-coder").write_text("你是 t-coder。\n## 規則\n- 跑測試。\n", encoding="utf-8")
    cycle = review.start_cycle(board, cfg)["cycle"]
    as_profile("t-owner")
    call = lambda edits: json.loads(tools.review_propose({"board": board, "cycle": cycle, "subject": "t-coder",
                                                           "edits": edits, "rationale": "卡 a"}))
    assert "出現 0 次" in call([{"old": "- 跑测试。", "new": "- 跑全部测试。"}])["error"]
    assert "出現 2 次" in call([{"old": "。", "new": "."}])["error"]
    added = call([{"old": "- 跑測試。", "new": "- 跑測試。\n- 送審前跑全部測試。"}])
    assert added["ok"] and added["rewritten"] == 0
    soul = review.read_proposals(board, cycle)[0]["soul"]
    assert soul == "你是 t-coder。\n## 規則\n- 跑測試。\n- 送審前跑全部測試。\n"


def test_metrics_reach_review_cards_and_flags(team):
    from hermes_cli.kanban_db import create_task, get_task

    board, cfg = team
    work = config.board_path(board) / "work"
    (work / "tests").mkdir(parents=True)
    (work / "lib.py").write_text("\n".join(f"x{i} = {i}" for i in range(200)), encoding="utf-8")
    (work / "tests" / "test_lib.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    with closing(board_ops.connect(board)) as conn:
        task_id = create_task(conn, title="做 lib", assignee="t-coder", created_by="t-owner", board=board,
                              body="## 目的\nx\n## 完成條件\n通過。\n## 回報\ny", workspace_kind="dir",
                              workspace_path=str(work))
    meta = review.start_cycle(board, cfg)
    assert meta["metrics"]["cards"][task_id]["workspace"] == str(work)
    assert meta["metrics"]["workspaces"][str(work)] == {"test_functions": 1, "source_lines": 200}
    card = next(a for a in meta["assignments"] if a["reviewer"] == "t-coder" and a["subject"] == "t-coder")
    with closing(board_ops.connect(board)) as conn:
        assert "測試函式 1 個" in get_task(conn, card["task_id"]).body
    messages = " ".join(f["message"] for f in review.bundle(board, meta["cycle"])["flags"])
    assert "不到 2 個測試函式" in messages
