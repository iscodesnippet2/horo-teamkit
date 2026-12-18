from __future__ import annotations

import json
import subprocess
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
            lines.append(f"- 完成 {task_id} {title}" + (f":{summary[0][:200]}" if summary else ""))
        elif _reason(payload, "kind") == "needs_input" and assignee == owner:
            lines.append(f"- 需要指示者決定 {task_id} {title}:{_reason(payload, 'reason')[:1500]}")
    return lines, last


def push(board: str, cfg: dict[str, Any], runner: Runner = run) -> int:
    state = load_state(board)
    if not state.get("session") or state.get("owner") != cfg.get("owner"):
        return 0
    with closing(board_ops.connect(board)) as conn:
        if "cursor" not in state:
            state["cursor"] = conn.execute("SELECT COALESCE(MAX(id), 0) FROM task_events").fetchone()[0]
            save_state(board, state)
            return 0
        lines, last = pending_events(conn, cfg["owner"], int(state["cursor"]))
    if lines:
        done = runner(["--profile", cfg["owner"], "chat", "--source", "cli", "--resume", state["session"], "-Q",
                       "-q", EVENT_HEAD + "\n".join(lines)])
        if done.returncode != 0:
            return 0
    state["cursor"] = last
    save_state(board, state)
    return len(lines)
