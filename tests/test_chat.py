import json
import subprocess
import time
from contextlib import closing

from hermes_cli.kanban_db import block_task, complete_task, create_task

from hermes_teamkit import board as board_ops
from hermes_teamkit import chat


def _task(board, **kw):
    with closing(board_ops.connect(board)) as conn:
        return create_task(conn, title=kw.pop("title", "work"), assignee=kw.pop("assignee", "t-worker"),
                           created_by=kw.pop("created_by", "t-owner"), board=board, **kw)


class FakeHermes:
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def __call__(self, args):
        self.calls.append(args)
        out = json.dumps({"type": "result", "session_id": "s123"}) if "stream-json" in args else "ok"
        return subprocess.CompletedProcess(args, 0 if self.ok else 1, out, "")


def test_open_conversation_creates_titles_and_pins_through_the_cli(board, cfg):
    hermes = FakeHermes()
    assert chat.open_conversation(board, cfg, runner=hermes)["session"] == "s123"
    assert hermes.calls[0][:6] == ["--profile", "t-owner", "chat", "--source", "cli", "-q"]
    assert hermes.calls[1] == ["--profile", "t-owner", "sessions", "rename", "s123", f"{board} 看板"]
    assert hermes.calls[2] == ["--profile", "t-owner", "sessions", "pin", "s123"]


def test_reopening_moves_the_old_conversation_out_of_the_way(board, cfg):
    hermes = FakeHermes()
    chat.save_state(board, {"session": "old999", "owner": "t-owner"})
    chat.open_conversation(board, cfg, runner=hermes)
    assert hermes.calls[1] == ["--profile", "t-owner", "sessions", "rename", "old999", f"{board} 看板（舊 old999）"]
    assert hermes.calls[2] == ["--profile", "t-owner", "sessions", "unpin", "old999"]
    assert hermes.calls[3] == ["--profile", "t-owner", "sessions", "rename", "s123", f"{board} 看板"]


def test_push_sends_owner_questions_and_followed_completions_once(board, cfg):
    hermes = FakeHermes()
    chat.open_conversation(board, cfg, runner=hermes)
    assert chat.push(board, cfg, runner=hermes) == 0
    ask = _task(board, assignee="t-owner", title="重啟?")
    goal = _task(board, title="驗收:可以看畫面")
    planned = _task(board, assignee="t-owner", title="目標:可以看畫面")
    other = _task(board, title="小修")
    with closing(board_ops.connect(board)) as conn:
        block_task(conn, ask, reason="要重啟遊戲嗎？A/B", kind="needs_input")
        complete_task(conn, goal, result="ok", summary="C1 C2 PASS")
        complete_task(conn, planned, result="ok", summary="鏈已排好")
        complete_task(conn, other, result="ok", summary="ignored")
    hermes.calls.clear()
    assert chat.push(board, cfg, runner=hermes) == 2
    (call,) = hermes.calls
    assert call[:7] == ["--profile", "t-owner", "chat", "--source", "cli", "--resume", "s123"]
    text = call[-1].split("teamkit 讀到的看板")[0]
    assert "要重啟遊戲嗎？A/B" in text and "C1 C2 PASS" in text and "小修" not in text and "鏈已排好" not in text
    assert chat.push(board, cfg, runner=hermes) == 0 and len(hermes.calls) == 1


def test_failed_push_is_retried(board, cfg):
    chat.open_conversation(board, cfg, runner=FakeHermes())
    chat.push(board, cfg, runner=FakeHermes())
    goal = _task(board, title="驗收:x")
    with closing(board_ops.connect(board)) as conn:
        complete_task(conn, goal, result="ok")
    assert chat.push(board, cfg, runner=FakeHermes(ok=False)) == 0
    assert chat.push(board, cfg, runner=FakeHermes()) == 1


def test_tick_opens_the_conversation_only_when_enabled(board, cfg, monkeypatch):
    hermes = FakeHermes()
    monkeypatch.setattr(chat.open_conversation, "__defaults__", (hermes,))
    monkeypatch.setattr(chat.push, "__defaults__", (hermes,))
    assert "conversation" not in board_ops.tick(board, cfg)
    assert board_ops.tick(board, {**cfg, "conversation": True})["conversation"]["session"] == "s123"



def test_progress_table_rides_on_events_and_is_sent_on_the_clock_when_the_board_changed(board, cfg):
    hermes = FakeHermes()
    cfg = {**cfg, "progress_minutes": 30}
    start = (chat._slot(2_000_000_000, 1800) + 1) * 1800 - time.localtime(2_000_000_000).tm_gmtoff
    chat.open_conversation(board, cfg, runner=hermes)
    chat.push(board, cfg, runner=hermes, now=start + 60)
    work = _task(board, title="修 add")
    check = _task(board, title="驗收:add 正確")
    with closing(board_ops.connect(board)) as conn:
        complete_task(conn, check, result="ok", summary="PASS")
    hermes.calls.clear()
    assert chat.push(board, cfg, runner=hermes, now=start + 120) == 1
    text = hermes.calls[-1][-1]
    assert "PASS" in text and "| 卡號 |" in text and f"| {work} | 修 add | t-worker |" in text

    hermes.calls.clear()
    _task(board, title="新卡")
    assert chat.push(board, cfg, runner=hermes, now=start + 1500) == 0 and not hermes.calls
    assert chat.push(board, cfg, runner=hermes, now=start + 1800) == 0
    (call,) = hermes.calls
    assert call[-1].startswith("[看板進度") and "新卡" in call[-1]
    assert chat.push(board, cfg, runner=hermes, now=start + 3600) == 0 and len(hermes.calls) == 1


def test_progress_off_sends_only_events(board, cfg):
    hermes = FakeHermes()
    cfg = {**cfg, "progress_minutes": 0}
    chat.open_conversation(board, cfg, runner=hermes)
    chat.push(board, cfg, runner=hermes, now=0)
    _task(board, title="x")
    hermes.calls.clear()
    assert chat.push(board, cfg, runner=hermes, now=99999) == 0 and not hermes.calls


def test_acceptance_verdict_is_named_in_the_push(board, cfg):
    hermes = FakeHermes()
    chat.open_conversation(board, cfg, runner=hermes)
    chat.push(board, cfg, runner=hermes)
    cards = {s: _task(board, title=f"驗收:{s}") for s in ("ok", "bad", "odd")}
    with closing(board_ops.connect(board)) as conn:
        complete_task(conn, cards["ok"], result="ok", summary="C1 C2 PASS")
        complete_task(conn, cards["bad"], result="ok", summary="獨立驗收未通過：Enter 答錯，C1 PASS 其餘 FAIL")
        complete_task(conn, cards["odd"], result="ok", summary="已重跑")
    hermes.calls.clear()
    assert chat.push(board, cfg, runner=hermes) == 3
    text = hermes.calls[-1][-1]
    assert f"- 驗收通過 {cards['ok']}" in text and f"- 驗收未通過 {cards['bad']}" in text
    assert f"- 驗收結束(結論看摘要) {cards['odd']}" in text
