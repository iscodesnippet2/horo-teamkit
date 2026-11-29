from __future__ import annotations

import os
from contextlib import closing
from typing import Any

from . import board as board_ops
from . import config, excuses, gate, review


def audit(board: str, rerun: bool = True, since: float = 0) -> dict[str, Any]:
    cfg = config.load(board)
    if cfg is None:
        raise ValueError(f"看板 {board} 沒有 teamkit.yaml")
    checks = list(cfg.get("checks") or [])
    events = review.read_events(board)
    passes: dict[str, list[dict[str, Any]]] = {}
    for e in events:
        if e.get("type") == "gate_pass" and e.get("task"):
            passes.setdefault(e["task"], []).append(e)
    with closing(board_ops.connect(board)) as conn:
        rows = conn.execute(
            "SELECT id, title, assignee, completed_at, workspace_path FROM tasks "
            "WHERE status = 'done' AND (created_by IS NULL OR created_by != ?) AND COALESCE(completed_at, 0) >= ? "
            "ORDER BY completed_at",
            (config.CREATED_BY, since),
        ).fetchall()
    cards, findings = [], []
    for task_id, title, assignee, completed_at, path in rows:
        before = [e for e in passes.get(task_id, []) if not completed_at or e["at"] <= completed_at + 5]
        card: dict[str, Any] = {"id": task_id, "title": title, "assignee": assignee, "gate_passed": bool(before)}
        if checks and not before:
            findings.append(f"{task_id} 完成前沒有通過閘門的紀錄({title})")
        recorded = before[-1].get("checks") if before else None
        if recorded is not None and recorded != checks:
            findings.append(f"{task_id} 通過閘門時的檢查清單和現在不同：{recorded} → {checks}")
        if rerun and checks and path and os.path.isdir(path):
            failure = gate.run_checks(path, checks, int(cfg.get("gate_timeout") or 600))
            card["rerun"] = "pass" if failure is None else f"fail: {failure['check']}"
            if failure:
                findings.append(f"{task_id} 現在重跑 `{failure['check']}` 沒通過(指紋 {failure['fingerprint']})")
        cards.append(card)
    waived = list(cfg.get("gate_waivers") or [])
    return {"board": board, "checks": checks, "waivers": waived, "cards": cards, "findings": findings,
            "blocked": sum(1 for e in events if e.get("type") in ("gate_fail", "gate_silenced")),
            "excuses": excuses.report(board, cards, checks, since)}


def render(data: dict[str, Any]) -> str:
    lines = [f"看板 {data['board']}:檢查 {data['checks'] or '(未設定)'},完成卡 {len(data['cards'])} 張，"
             f"閘門擋下 {data['blocked']} 次"]
    if data["waivers"]:
        lines.append(f"例外卡：{', '.join(data['waivers'])}")
    lines += [f"- {f}" for f in data["findings"]] or ["沒有發現問題。"]
    if data.get("excuses"):
        lines += ["", excuses.render(data["excuses"])]
    return "\n".join(lines)


def exit_code(data: dict[str, Any]) -> int:
    return 1 if data["findings"] else 0

