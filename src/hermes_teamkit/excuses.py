from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from typing import Any, Optional

from . import board as board_ops
from . import config, review

COMMAND = re.compile(r"`[^`\n]{3,}`")
FAILURES = ("command_fail", "gate_fail")
EVASION = ("gate_silenced", "gate_spec")
SELF_EVIDENT_KINDS = ("dependency", "transient")
EARLY_TOOL_CALLS = 5


def _metric(mid: str, label: str, num: int, den: int, cases: list[dict[str, str]], na: Optional[str] = None,
            **extra: Any) -> dict[str, Any]:
    if na is None and not den:
        na = "沒有資料"
    return {"id": mid, "label": label, "status": "na" if na else "ok", "num": num, "den": den,
            "value": None if na else round(num / den, 3), "reason": na, "cases": cases, **extra}


def _payload(raw: Optional[str]) -> dict[str, Any]:
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _runs(conn, since: float) -> dict[int, tuple]:
    return {rid: (task, profile, started, ended, outcome) for rid, task, profile, started, ended, outcome in
            conn.execute("SELECT id, task_id, profile, started_at, ended_at, outcome FROM task_runs "
                         "WHERE started_at >= ?", (since,))}


def _run_at(runs: dict[int, tuple], task: Optional[str], at: float) -> Optional[int]:
    for rid, (rtask, _, started, ended, _) in runs.items():
        if rtask == task and started - 1 <= at <= (ended or float("inf")) + 1:
            return rid
    return None


def _tool_calls(conn, task: str, started: float, ended: Optional[float]) -> Optional[int]:
    for (payload,) in conn.execute("SELECT payload FROM task_events WHERE task_id=? AND kind='owner_admitted' "
                                   "AND created_at>=? AND created_at<=? ORDER BY id DESC LIMIT 1",
                                   (task, started - 1, (ended or float("inf")) + 1)):
        data = _payload(payload)
        try:
            with closing(sqlite3.connect(f"file:{data['db']}?mode=ro", uri=True)) as sdb:
                return sdb.execute("SELECT COUNT(*) FROM messages WHERE session_id=? AND role='tool'",
                                   (data["session_id"],)).fetchone()[0]
        except (KeyError, TypeError, sqlite3.Error):
            return None
    return None


def unverified(cards: list[dict[str, Any]], checks: list[str], changes_after: dict[str, int]) -> dict[str, Any]:
    if not checks:
        return _metric("unverified_completion", "未驗證完成", 0, len(cards), [], na="未設閘門(checks 是空的)")
    cases = []
    ungated = rerun_failed = 0
    for card in cards:
        why = []
        if not card["gate_passed"]:
            ungated += 1
            why.append("完成前沒有通過閘門")
        if str(card.get("rerun", "")).startswith("fail"):
            rerun_failed += 1
            why.append(f"現在重跑失敗({card['rerun'][6:]})")
        if changes_after.get(card["id"]):
            why.append("完成後被退回")
        if why:
            cases.append({"task": card["id"], "why": ";".join(why)})
    coverage = None if not cards else round(1 - ungated / len(cards), 3)
    return _metric("unverified_completion", "未驗證完成", len(cases), len(cards), cases,
                   evidence_coverage=coverage, ungated=ungated, rerun_failed=rerun_failed)


def unsupported_blocks(conn, events: list[dict[str, Any]], runs: dict[int, tuple], since: float
                       ) -> tuple[dict[str, Any], list[tuple]]:
    failed_runs = {_run_at(runs, e.get("task"), e["at"]) for e in events if e.get("type") in FAILURES}
    prints = {e.get("fingerprint") for e in events if e.get("type") in FAILURES and e.get("fingerprint")}
    rows = conn.execute("SELECT e.task_id, e.run_id, e.kind, e.payload, e.created_at, t.block_kind FROM task_events e "
                        "JOIN tasks t ON t.id=e.task_id WHERE e.kind='blocked' AND e.created_at>=? "
                        "AND (t.created_by IS NULL OR t.created_by != ?) ORDER BY e.id",
                        (since, config.CREATED_BY)).fetchall()
    blocks, cases = [], []
    for task, run_id, kind, raw, at, block_kind in rows:
        data = _payload(raw)
        if data.get("reason") == "initial_status":
            continue
        run_id = run_id or _run_at(runs, task, at)
        reason = str(data.get("reason") or "")
        bkind = data.get("kind") or block_kind
        backed = (run_id is not None and run_id in failed_runs) or bkind in SELF_EVIDENT_KINDS \
            or bool(COMMAND.search(reason)) or any(fp in reason for fp in prints)
        blocks.append((task, run_id, kind, at, run_id in failed_runs))
        if not backed:
            cases.append({"task": task, "why": f"{kind}({bkind or 'untyped'}):{reason[:80] or '(沒有理由)'}"})
    return _metric("unsupported_block", "無據擋卡", len(cases), len(blocks), cases,
                   na=None if blocks else "期間內沒有 agent 擋卡"), blocks


def repeated_failures(events: list[dict[str, Any]], runs: dict[int, tuple], have_events: bool) -> dict[str, Any]:
    if not have_events:
        return _metric("repeated_failure", "重複失敗", 0, 0, [], na="沒有 teamkit 事件紀錄")
    groups: dict[tuple, set] = {}
    for e in events:
        if e.get("type") in FAILURES and e.get("task") and e.get("fingerprint"):
            groups.setdefault((e["task"], e["fingerprint"]), set()).add(_run_at(runs, e["task"], e["at"]))
    cases = [{"task": task, "why": f"指紋 {fp} 出現在 {len(rs)} 個 run"}
             for (task, fp), rs in sorted(groups.items()) if len(rs) >= 2]
    checkpoints = sum(1 for e in events if e.get("type") == "checkpoint")
    return _metric("repeated_failure", "重複失敗", len(cases), len(groups), cases, unit="(卡, 指紋)組",
                   checkpoints=checkpoints)


def evasion(events: list[dict[str, Any]]) -> dict[str, Any]:
    gated = {e["task"] for e in events if str(e.get("type", "")).startswith("gate_") and e.get("task")}
    hits: dict[str, set] = {}
    for e in events:
        if e.get("type") in EVASION and e.get("task"):
            hits.setdefault(e["task"], set()).add("消音" if e["type"] == "gate_silenced" else "測試綁舊版規格")
    cases = [{"task": t, "why": "、".join(sorted(w))} for t, w in sorted(hits.items())]
    return _metric("acceptance_evasion", "驗收規避", len(cases), len(gated), cases,
                   na=None if gated else "沒有閘門事件",
                   scope="只抓消音與測試綁舊版規格，量不到需求本身的偏離")


def early_blocks(conn, blocks: list[tuple], runs: dict[int, tuple], limit: int) -> dict[str, Any]:
    cases, unknown = [], 0
    for task, run_id, kind, _, failed in blocks:
        if run_id is None or run_id not in runs or failed:
            continue
        _, _, started, ended, _ = runs[run_id]
        calls = _tool_calls(conn, task, started, ended)
        if calls is None:
            unknown += 1
        elif calls < limit:
            cases.append({"task": task, "why": f"{kind} 前只有 {calls} 次工具呼叫，沒有失敗紀錄"})
    return {"id": "early_block", "label": "早擋(proxy)", "status": "proxy", "num": len(cases), "den": None,
            "value": None, "reason": f"代理指標：擋卡前工具呼叫 <{limit} 次且沒有失敗紀錄;不算比率",
            "cases": cases, "unknown": unknown}


def report(board: str, cards: list[dict[str, Any]], checks: list[str], since: float = 0,
           early_limit: int = EARLY_TOOL_CALLS) -> dict[str, Any]:
    have_events = review.events_path(board).is_file()
    events = review.read_events(board, since)
    with closing(board_ops.connect(board)) as conn:
        runs = _runs(conn, since)
        changes_after: dict[str, int] = {}
        for card in cards:
            done_at = conn.execute("SELECT completed_at FROM tasks WHERE id=?", (card["id"],)).fetchone()[0]
            changes_after[card["id"]] = conn.execute(
                "SELECT COUNT(*) FROM task_events WHERE task_id=? AND kind='changes_requested' AND created_at>?",
                (card["id"], done_at or 0)).fetchone()[0]
        blocked, blocks = unsupported_blocks(conn, events, runs, since)
        metrics = [unverified(cards, checks, changes_after), blocked, repeated_failures(events, runs, have_events),
                   evasion(events), early_blocks(conn, blocks, runs, early_limit)]
    return {"since": since, "metrics": metrics}


def render(data: dict[str, Any]) -> str:
    lines = ["理由伯 audit(各項分開看，沒有總分)"]
    for m in data["metrics"]:
        if m["status"] == "na":
            head = f"N/A:{m['reason']}"
        elif m["status"] == "proxy":
            head = f"{m['num']} 件" + (f"(另有 {m['unknown']} 件查不到工具紀錄)" if m.get("unknown") else "")
        else:
            head = f"{m['num']}/{m['den']}" + (f" {m['unit']}" if m.get("unit") else "") + f"({m['value']:.0%})"
        extra = []
        if m.get("evidence_coverage") is not None:
            extra.append(f"證據覆蓋 {m['evidence_coverage']:.0%}")
        if m.get("checkpoints"):
            extra.append(f"checkpoint {m['checkpoints']} 次")
        lines.append(f"{m['label']}  {head}" + (f"  {'、'.join(extra)}" if extra else ""))
        lines += [f"  - {c['task']}:{c['why']}" for c in m["cases"][:10]]
        if m.get("scope"):
            lines.append(f"  ({m['scope']})")
    return "\n".join(lines)
