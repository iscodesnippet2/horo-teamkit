from __future__ import annotations

import json
import subprocess
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Optional

from . import board as board_ops
from . import config

FOLLOW_TITLES = ("驗收:",)
GOAL_TITLE = "目標:"
INTRO = ("這是 {board} 看板的指示者對話，指示者會在 web UI 打開這個對話跟你直接講話。之後你負責的卡和驗收卡完成，"
         "或需要指示者決定的事，teamkit 會整理後送進這個對話。現在先用三行以內告訴指示者看板的現況與需要他決定的事，只回報，不要動任何卡。")

Runner = Callable[[list[str]], subprocess.CompletedProcess]


def run(args: list[str]) -> subprocess.CompletedProcess:
    from .setup import hermes_bin

    return subprocess.run([hermes_bin(), *args], capture_output=True, text=True, timeout=900,
                          stdin=subprocess.DEVNULL)


def state_path(board: str) -> Path:
    return config.board_path(board) / "chat.json"


def load_state(board: str) -> dict[str, Any]:
    path = state_path(board)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def save_state(board: str, state: dict[str, Any]) -> None:
    state_path(board).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def _session_id(stdout: str) -> Optional[str]:
    found = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("session_id"):
            found = str(event["session_id"])
    return found


def open_conversation(board: str, cfg: dict[str, Any], runner: Runner = run) -> dict[str, str]:
    owner = cfg.get("owner")
    if not owner:
        raise ValueError(f"{board} 沒有 owner")
    done = runner(["--profile", owner, "chat", "--source", "cli", "-q", INTRO.format(board=board), "--format", "stream-json"])
    session = _session_id(done.stdout or "")
    if done.returncode != 0 or not session:
        raise ValueError(f"建立 {owner} 對話失敗:{(done.stderr or done.stdout or '').strip()[-300:]}")
    previous = load_state(board)
    if previous.get("session") and previous.get("owner"):
        old = ["--profile", previous["owner"], "sessions"]
        runner([*old, "rename", previous["session"], f"{board} 看板（舊 {previous['session'][-6:]}）"])
        runner([*old, "unpin", previous["session"]])
    renamed = runner(["--profile", owner, "sessions", "rename", session, f"{board} 看板"])
    if renamed.returncode != 0:
        raise ValueError(f"對話 {session} 改名失敗:{(renamed.stderr or renamed.stdout or '').strip()[-300:]}")
    runner(["--profile", owner, "sessions", "pin", session])
    state = {"session": session, "owner": owner}
    save_state(board, state)
    return state


EVENT_HEAD = ("[看板事件，teamkit 自動送出]\n用簡短中文告訴指示者發生了什麼。需要決定的，把問題和選項原樣列給指示者並等他回答，"
              "不要替他決定；他回答後，把決定原文留言在卡上，再用 kanban_unblock 解除。\n")


def _followed(title: Optional[str], assignee: Optional[str], owner: str) -> bool:
    return assignee == owner or str(title or "").startswith(FOLLOW_TITLES)


def _reason(payload: Optional[str], key: str) -> str:
    try:
        return str(json.loads(payload or "{}").get(key) or "").strip()
    except ValueError:
        return ""


FAILED = ("FAIL", "未通過", "不通過", "沒通過", "沒過", "未過")
PASSED = ("PASS", "通過")


def _verdict(summary: str) -> str:
    text = summary.upper()
    if any(word in text for word in FAILED):
        return "驗收未通過"
    if any(word in text for word in PASSED):
        return "驗收通過"
    return "驗收結束(結論看摘要)"


def pending_events(conn, owner: str, cursor: int) -> tuple[list[str], int]:
    rows = conn.execute(
        "SELECT e.id, e.kind, e.payload, t.id, t.title, t.assignee FROM task_events e JOIN tasks t ON t.id=e.task_id "
        "WHERE e.id>? AND e.kind IN ('completed','blocked') ORDER BY e.id", (cursor,),
    ).fetchall()
    lines, last = [], cursor
    for event_id, kind, payload, task_id, title, assignee in rows:
        last = event_id
        if not _followed(title, assignee, owner):
            continue
        if kind == "completed":
            if str(title or "").startswith(GOAL_TITLE):
                continue
            summary = _reason(payload, "summary").splitlines()
            label = _verdict(summary[0] if summary else "") if str(title or "").startswith(FOLLOW_TITLES) else "完成"
            lines.append(f"- {label} {task_id} {title}" + (f":{summary[0][:200]}" if summary else ""))
        elif _reason(payload, "kind") == "needs_input" and assignee == owner:
            lines.append(f"- 需要指示者決定 {task_id} {title}:{_reason(payload, 'reason')[:1500]}")
    return lines, last


PROGRESS_HEAD = "[看板進度，teamkit 自動送出]\n只回報，不要動任何卡。\n"
TABLE_NOTE = ("\n回報最後附一個進度表格：卡號、目的（一句話，標題看不出來就查卡）、負責、狀態，"
              "表格後一句話說整體進度與下一步。teamkit 讀到的看板：\n")
STATUS = {"triage": "待分派", "todo": "等前置", "scheduled": "排程中", "ready": "可開工", "running": "進行中",
          "review": "審查中", "blocked": "卡住", "done": "完成"}
CHANGES = ("created", "claimed", "completed", "blocked", "unblocked", "promoted", "gave_up", "timed_out", "crashed")
TABLE_ROWS = 40


def _slot(at: float, every: float) -> int:
    return int((at + time.localtime(at).tm_gmtoff) // every)


def progress_table(conn, done_since: float) -> str:
    rows = conn.execute(
        "SELECT id, title, assignee, status FROM tasks WHERE status NOT IN ('done', 'archived') ORDER BY created_at",
    ).fetchall()
    rows += conn.execute(
        "SELECT id, title, assignee, status FROM tasks WHERE status='done' AND completed_at>=? "
        "ORDER BY completed_at DESC", (int(done_since),),
    ).fetchall()
    lines = ["| 卡號 | 標題 | 負責 | 狀態 |", "|---|---|---|---|"]
    for task_id, title, assignee, status in rows[:TABLE_ROWS]:
        title = str(title or "").replace("|", "/")[:80]
        lines.append(f"| {task_id} | {title} | {assignee or '-'} | {STATUS.get(status, status)} |")
    if len(rows) > TABLE_ROWS:
        lines.append(f"(另有 {len(rows) - TABLE_ROWS} 張未列出)")
    if len(lines) == 2:
        lines.append("| - | 沒有進行中或最近完成的卡 | - | - |")
    return "\n".join(lines)


def push(board: str, cfg: dict[str, Any], runner: Runner = run, now: Optional[float] = None) -> int:
    now = time.time() if now is None else now
    state = load_state(board)
    if not state.get("session") or state.get("owner") != cfg.get("owner"):
        return 0
    every = float(cfg.get("progress_minutes") or 0) * 60
    with closing(board_ops.connect(board)) as conn:
        newest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM task_events").fetchone()[0]
        if "cursor" not in state:
            state.update(cursor=newest, progress_cursor=newest, progress_at=now)
            save_state(board, state)
            return 0
        lines, last = pending_events(conn, cfg["owner"], int(state["cursor"]))
        marks = ",".join("?" * len(CHANGES))
        changed = conn.execute(f"SELECT 1 FROM task_events WHERE id>? AND kind IN ({marks}) LIMIT 1",
                               (int(state.get("progress_cursor", state["cursor"])), *CHANGES)).fetchone()
        due = bool(every and changed and _slot(now, every) > _slot(float(state.get("progress_at", 0)), every))
        table = progress_table(conn, state.get("progress_at") or now - 86400) if every and (lines or due) else ""
    if lines or due:
        text = (EVENT_HEAD + "\n".join(lines)) if lines else PROGRESS_HEAD
        if table:
            text += "\n" + TABLE_NOTE + table
        done = runner(["--profile", cfg["owner"], "chat", "--source", "cli", "--resume", state["session"], "-Q",
                       "-q", text])
        if done.returncode != 0:
            return 0
        if table:
            state.update(progress_cursor=newest, progress_at=now)
    state["cursor"] = last
    save_state(board, state)
    return len(lines)
