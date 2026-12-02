import json
import time
from contextlib import closing

from hermes_cli.kanban_db import add_comment, create_task, get_task

from hermes_teamkit import board as board_ops
from hermes_teamkit import config, gate, hooks, spec

SPEC_V1 = """# garage

## 計費
- R-1: 每小時 40 元，不足一小時以一小時計。
- R-2: 同一車牌 10 分鐘內再進場，視為同一次停車。
  跨日也一樣。

## 其他
說明文字不是規則。
"""
SPEC_V2 = SPEC_V1.replace("每小時 40 元", "每小時 50 元")


def _project(tmp_path, text=SPEC_V1, markers=None):
    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "SPEC.md").write_text(text, encoding="utf-8")
    rules = spec.parse(text)
    markers = markers if markers is not None else {rid: spec.digest(t) for rid, t in rules.items()}
    body = "\n".join(f"def test_{rid[2:]}():\n    # spec: {rid}@{h}\n    pass\n" for rid, h in markers.items())
    (root / "tests" / "test_rules.py").write_text(body, encoding="utf-8")
    return root


def _cfg(board, root):
    data = {**config.load(board), "spec_files": ["SPEC.md"], "spec_root": str(root)}
    config.save(board, data)
    return config.load(board)


def test_parse_reads_bullet_rules_with_continuation_lines():
    rules = spec.parse(SPEC_V1)
    assert set(rules) == {"R-1", "R-2"}
    assert rules["R-2"] == "同一車牌 10 分鐘內再進場，視為同一次停車。 跨日也一樣。"


def test_sync_records_changed_rule_and_keeps_old_version(board, cfg, tmp_path):
    root = _project(tmp_path)
    cfg = _cfg(board, root)
    assert spec.sync(board, cfg, now=100.0) == []
    old = spec.load_state(board)["rules"]["R-1"]["hash"]
    (root / "SPEC.md").write_text(SPEC_V2, encoding="utf-8")
    changes = spec.sync(board, cfg, now=200.0)
    assert changes == [{"id": "R-1", "old": old, "new": spec.digest(spec.parse(SPEC_V2)["R-1"])}]
    state = spec.load_state(board)
    assert state["history"]["R-1"][0]["hash"] == old and state["rules"]["R-1"]["since"] == 200.0
    assert spec.sync(board, cfg, now=300.0) == []


def test_coverage_flags_missing_stale_and_deleted_rules(tmp_path):
    cfg = {"spec_files": ["SPEC.md"], "spec_tests": ["*test_*.py"]}
    root = _project(tmp_path)
    assert spec.coverage(str(root), cfg) == []
    (root / "SPEC.md").write_text(SPEC_V2.replace("- R-2", "- R-3"), encoding="utf-8")
    problems = spec.coverage(str(root), cfg)
    assert any("R-1@" in p and "舊版" in p for p in problems)
    assert any("R-2 已從規格刪除" in p for p in problems)
    assert any(p.startswith("R-3@") and "沒有任何測試" in p for p in problems)


def test_gate_blocks_completion_when_tests_follow_old_spec(board, cfg, tmp_path):
    root = _project(tmp_path)
    cfg = _cfg(board, root)
    assert gate.evaluate("kanban_complete", cfg, None, path=str(root))["result"] == "pass"
    (root / "SPEC.md").write_text(SPEC_V2, encoding="utf-8")
    record = gate.evaluate("kanban_complete", cfg, None, path=str(root))
    assert record["result"] == "spec" and record["fingerprint"]
    assert "50 元" in gate.message(record, "t-owner")


def _changed(board, cfg, root):
    spec.sync(board, cfg, now=time.time() - 100)
    old = spec.load_state(board)["rules"]["R-1"]["hash"]
    (root / "SPEC.md").write_text(SPEC_V2, encoding="utf-8")
    spec.sync(board, cfg)
    return old


def test_card_and_file_results_show_only_current_version(board, cfg, tmp_path, as_profile):
    as_profile("t-worker")
    root = _project(tmp_path)
    cfg = _cfg(board, root)
    old = _changed(board, cfg, root)
    card = json.dumps({"task": {"title": "做 R-1", "body": f"照 R-1@{old} 實作", "created_at": time.time() - 50}},
                      ensure_ascii=False)
    out = hooks.on_tool_result("kanban_show", {"board": board}, card)
    assert f"R-1@{old}" not in out and "50 元" in out and "寫好之後，規格改了 R-1" in out
    raw = json.dumps({"content": f"# spec: R-1@{old}"})
    shown = hooks.on_tool_result("read_file", {"board": board}, raw)
    assert shown.startswith(raw) and "已作廢" in shown and "50 元" in shown
    assert hooks.on_tool_result("read_file", {"board": board}, json.dumps({"content": "nothing"})) is None


def test_first_turn_context_lists_changed_rules_and_precedence(board, cfg, tmp_path, as_profile, monkeypatch):
    as_profile("t-worker")
    root = _project(tmp_path)
    cfg = _cfg(board, root)
    _changed(board, cfg, root)
    monkeypatch.setattr(config, "current_board", lambda args=None: board)
    ctx = hooks.pre_llm_call(is_first_turn=True)["context"]
    assert "50 元" in ctx and "R-2" not in ctx and "以規格的現行版本" in ctx
    assert hooks.pre_llm_call(is_first_turn=False) is None


def test_tick_opens_one_owner_card_listing_leftovers(board, cfg, tmp_path, monkeypatch):
    root = _project(tmp_path)
    cfg = _cfg(board, root)
    mem = tmp_path / "MEMORY.md"
    mem.write_text("計費：每小時 40 元，不足一小時以一小時計。", encoding="utf-8")
    monkeypatch.setattr(spec, "_profile_files", lambda name: [mem] if name == "t-worker" else [])
    spec.sync(board, cfg, now=time.time() - 100)
    with closing(board_ops.connect(board)) as conn:
        tid = create_task(conn, title="計費", body="照 R-1 做", assignee="t-worker", created_by="t-owner",
                          board=board)
        add_comment(conn, tid, "t-owner", "注意 R-1")
    (root / "SPEC.md").write_text(SPEC_V2, encoding="utf-8")
    woke = board_ops.tick(board, cfg)
    assert woke["spec_leftovers"] >= 3
    with closing(board_ops.connect(board)) as conn:
        body = get_task(conn, woke["spec_card"]).body
    assert tid in body and "MEMORY.md" in body and "test_rules.py" in body
    again = board_ops.tick(board, cfg)
    assert again["spec_card"] == woke["spec_card"]


def test_first_turn_context_warns_worker_whose_card_predates_change(board, cfg, tmp_path, monkeypatch):
    root = _project(tmp_path)
    cfg = _cfg(board, root)
    spec.sync(board, cfg, now=time.time() - 100)
    with closing(board_ops.connect(board)) as conn:
        tid = create_task(conn, title="計費", body="照 R-1 做", assignee="t-worker", created_by="t-owner",
                          board=board)
    (root / "SPEC.md").write_text(SPEC_V2, encoding="utf-8")
    monkeypatch.setattr(config, "current_board", lambda args=None: board)
    monkeypatch.setattr(config, "current_task", lambda: tid)
    ctx = hooks.pre_llm_call(is_first_turn=True)["context"]
    assert "這張卡寫好之後，規格改了 R-1" in ctx
