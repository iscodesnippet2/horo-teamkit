from __future__ import annotations

import difflib
import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any, Optional

from . import board as board_ops
from . import config

EVENTS_NAME = "teamkit-events.jsonl"
PROBLEM_KEYS = ("changes_received", "timed_out", "crashed", "gave_up", "blocked", "hook_blocks")
SAME_MODEL_NOTE = "評價者與被評者用同一個模型，可能傾向互相認同"


def events_path(board: str) -> Path:
    return config.board_path(board) / EVENTS_NAME


def log_event(board: str, **data: Any) -> None:
    path = events_path(board)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": time.time(), **data}, ensure_ascii=False) + "\n")


def read_events(board: str, since: float = 0) -> list[dict[str, Any]]:
    path = events_path(board)
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if r.get("at", 0) >= since]


def _payload(raw: Optional[str]) -> dict[str, Any]:
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def work_cards(conn, since: float = 0) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, title, assignee, created_by, status FROM tasks "
        "WHERE (created_by IS NULL OR created_by != ?) AND created_at >= ?",
        (config.CREATED_BY, int(since)),
    ).fetchall()
    return {r[0]: {"id": r[0], "title": r[1], "assignee": r[2], "created_by": r[3], "status": r[4]} for r in rows}


def stats(board: str, roles: list[str], since: float = 0) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {
        name: {"cards": [], "outcomes": Counter(), "changes_received": 0, "changes_given": 0,
               "approved_given": 0, "block_kinds": Counter(), "hook_blocks": Counter()}
        for name in roles
    }
    with closing(board_ops.connect(board)) as conn:
        cards = work_cards(conn, since)
        for task_id, card in cards.items():
            if card["created_by"] in out:
                out[card["created_by"]]["cards"].append(task_id)
        if cards:
            marks = ",".join("?" * len(cards))
            for task_id, profile, outcome in conn.execute(
                f"SELECT task_id, profile, outcome FROM task_runs WHERE task_id IN ({marks})", list(cards)
            ):
                if profile in out and outcome:
                    out[profile]["outcomes"][outcome] += 1
                    if task_id not in out[profile]["cards"]:
                        out[profile]["cards"].append(task_id)
            for task_id, kind, payload in conn.execute(
                f"SELECT task_id, kind, payload FROM task_events WHERE task_id IN ({marks}) "
                "AND kind IN ('changes_requested','blocked','completed','review_requested') ORDER BY id", list(cards)
            ):
                data = _payload(payload)
                if kind == "changes_requested":
                    if data.get("implementer") in out:
                        out[data["implementer"]]["changes_received"] += 1
                    if data.get("reviewer") in out:
                        out[data["reviewer"]]["changes_given"] += 1
                elif kind == "blocked":
                    who = cards[task_id]["assignee"]
                    if who in out:
                        out[who]["block_kinds"][data.get("kind") or "untyped"] += 1
            for (task_id,) in conn.execute(
                f"SELECT id FROM tasks WHERE id IN ({marks}) AND status='done'", list(cards)
            ):
                requested = conn.execute(
                    "SELECT payload FROM task_events WHERE task_id=? AND kind='review_requested' "
                    "ORDER BY id DESC LIMIT 1", (task_id,)).fetchone()
                reviewer = _payload(requested[0]).get("reviewer") if requested else None
                if reviewer in out:
                    out[reviewer]["approved_given"] += 1
    for event in read_events(board, since):
        if event.get("profile") in out and event.get("type") == "hook_block":
            out[event["profile"]]["hook_blocks"][event.get("rule") or "?"] += 1
    for name, row in out.items():
        row["outcomes"] = dict(row["outcomes"])
        row["block_kinds"] = dict(row["block_kinds"])
        row["hook_blocks"] = dict(row["hook_blocks"])
        row["problem_signals"] = (row["changes_received"] + sum(row["block_kinds"].values())
                                  + sum(row["hook_blocks"].values())
                                  + sum(row["outcomes"].get(k, 0) for k in ("timed_out", "crashed", "gave_up")))
    return out


def workspace_metrics(path: str) -> dict[str, int]:
    root = Path(path)
    tests = source = 0
    for file in root.rglob("*.py"):
        if any(part.startswith(".") or part in ("venv", "node_modules", "__pycache__") for part in file.parts[len(root.parts):]):
            continue
        text = file.read_text(encoding="utf-8", errors="replace")
        if file.name.startswith("test") or "tests" in file.parts[len(root.parts):]:
            tests += len(re.findall(r"^\s*(?:async\s+)?def test_", text, re.M))
        else:
            source += sum(1 for line in text.splitlines() if line.strip() and not line.strip().startswith("#"))
    return {"test_functions": tests, "source_lines": source}


def card_metrics(board: str, since: float = 0) -> dict[str, Any]:
    with closing(board_ops.connect(board)) as conn:
        cards = work_cards(conn, since)
        rows = conn.execute(
            f"SELECT id, workspace_kind, workspace_path FROM tasks WHERE id IN ({','.join('?' * len(cards))})",
            list(cards)).fetchall() if cards else []
    out: dict[str, Any] = {"cards": {}, "workspaces": {}}
    for task_id, kind, path in rows:
        out["cards"][task_id] = {"created_by": cards[task_id]["created_by"], "assignee": cards[task_id]["assignee"],
                                 "workspace": path if kind in ("dir", "worktree") else None}
        if kind in ("dir", "worktree") and path and path not in out["workspaces"] and Path(path).is_dir():
            out["workspaces"][path] = workspace_metrics(path)
    return out


def interactions(board: str, roles: list[str], since: float = 0) -> dict[tuple[str, str], dict[str, Any]]:
    pairs: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: {"weight": 0, "cards": set(), "kinds": set()})
    members = set(roles)

    def add(a: Optional[str], b: Optional[str], task_id: str, kind: str) -> None:
        if a in members and b in members and a != b:
            key = tuple(sorted((a, b)))
            pairs[key]["weight"] += 1
            pairs[key]["cards"].add(task_id)
            pairs[key]["kinds"].add(kind)

    with closing(board_ops.connect(board)) as conn:
        cards = work_cards(conn, since)
        for task_id, card in cards.items():
            add(card["created_by"], card["assignee"], task_id, "開卡")
        if cards:
            marks = ",".join("?" * len(cards))
            for task_id, payload in conn.execute(
                f"SELECT task_id, payload FROM task_events WHERE kind='review_requested' AND task_id IN ({marks})",
                list(cards)):
                data = _payload(payload)
                add(data.get("implementer"), data.get("reviewer"), task_id, "審查")
            for parent, child in conn.execute(
                f"SELECT parent_id, child_id FROM task_links WHERE child_id IN ({marks})", list(cards)):
                if parent in cards:
                    add(cards[parent]["assignee"], cards[child]["assignee"], child, "交接")
            for task_id, author in conn.execute(
                f"SELECT task_id, author FROM task_comments WHERE task_id IN ({marks})", list(cards)):
                add(author, cards[task_id]["assignee"], task_id, "留言")
    return {k: {**v, "cards": sorted(v["cards"]), "kinds": sorted(v["kinds"])} for k, v in pairs.items()}


def reports_dir(board: str) -> Path:
    return config.board_path(board) / "reports"


def cycle_dir(board: str, cycle: str) -> Path:
    return reports_dir(board) / cycle


def list_cycles(board: str) -> list[dict[str, Any]]:
    root = reports_dir(board)
    if not root.is_dir():
        return []
    out = []
    for path in sorted(root.iterdir(), reverse=True):
        meta = path / "cycle.json"
        if meta.is_file():
            out.append(json.loads(meta.read_text(encoding="utf-8")))
    return out


def load_cycle(board: str, cycle: str) -> Optional[dict[str, Any]]:
    meta = cycle_dir(board, cycle) / "cycle.json"
    return json.loads(meta.read_text(encoding="utf-8")) if meta.is_file() else None


def assign(roles: list[str], owner: Optional[str], pairs: dict[tuple[str, str], dict[str, Any]],
           peers: int) -> list[dict[str, str]]:
    out = []
    for name in roles:
        out.append({"reviewer": name, "subject": name})
        ranked = sorted(((v["weight"], other) for (a, b), v in pairs.items()
                         for me, other in ((a, b), (b, a)) if me == name), reverse=True)
        chosen = [other for _, other in ranked[:peers]]
        if name == owner:
            chosen += [other for _, other in ranked if other not in chosen]
        out += [{"reviewer": name, "subject": other} for other in chosen]
    return out


def direction(reviewer: str, subject: str, owner: Optional[str]) -> str:
    if reviewer == subject:
        return "self"
    if reviewer == owner:
        return "leader_to_member"
    if subject == owner:
        return "member_to_leader"
    return "peer"


FOCUS = {
    "self": "你的 SOUL.md 哪一句不清楚、彼此衝突，或和卡片指示衝突？哪些地方你得自己猜？哪條規則讓你卡住？",
    "leader_to_member": "交付是否符合完成條件、回報可不可信(說做了的事是否真的做了)、有沒有守住卡片範圍。",
    "member_to_leader": "收到的卡目的與完成條件是否清楚、能不能驗證，已知事實夠不夠，被擋住後多久得到回應。",
    "peer": "交接品質、審查意見能不能照著做、說法和實際結果是否一致。",
}


def card_body(cycle: str, reviewer: str, subject: str, kind: str, pair: Optional[dict[str, Any]],
              subject_stats: dict[str, Any], cards: dict[str, dict[str, Any]], same_model: bool,
              metrics: Optional[dict[str, Any]] = None) -> str:
    who = "你自己" if kind == "self" else subject
    evidence = (pair or {}).get("cards") if kind != "self" else subject_stats.get("cards")
    lines = [f"- {cid} {cards[cid]['title']}" for cid in (evidence or []) if cid in cards]
    facts = [
        f"- 回顧輪次 {cycle};評價對象 {who}。",
        "- 相關的卡(讀卡片、留言與 `hermes kanban runs <id>` 取得證據):",
        *(lines or ["- (沒有共同的卡)"]),
        "- teamkit 統計的客觀數據(不能修改):",
        "  " + json.dumps({k: subject_stats.get(k) for k in
                           ("outcomes", "changes_received", "changes_given", "approved_given",
                            "block_kinds", "hook_blocks")}, ensure_ascii=False),
    ]
    metrics = metrics or {"cards": {}, "workspaces": {}}
    mine = {cid: m for cid, m in metrics["cards"].items() if subject in (m["created_by"], m["assignee"])}
    if mine:
        facts.append("- 品質數據(teamkit 量的，數字本身不代表好壞，要對照卡片判斷):")
        for path in sorted({m["workspace"] for m in mine.values() if m["workspace"]}):
            w = metrics["workspaces"].get(path)
            if w:
                facts.append(f"  - 工作目錄 {path}:測試函式 {w['test_functions']} 個，程式 {w['source_lines']} 行")
    if same_model:
        facts.append(f"- 注意：{SAME_MODEL_NOTE}。")
    if kind == "self":
        facts.append(f"- 你的 SOUL.md 在 profile 目錄；用 `cat \"$HERMES_HOME/SOUL.md\"` 讀。")
    return "\n".join([
        f"## 目的\n評價 {who} 在上面這些卡的表現，找出可以靠修改 SOUL.md 或流程改善的地方。",
        "## 已知事實\n" + "\n".join(facts),
        "## 做法\n"
        f"- 重點:{FOCUS[kind]}\n"
        "- 每一條都要引用至少一個卡號，寫出具體發生了什麼；沒有證據的印象不要寫。\n"
        "- 優點與問題都寫；沒有問題就不要硬找。\n"
        "- 問題要推測是 SOUL.md 哪一句或缺了哪一句造成的，並寫出建議的改法。\n"
        "- 不要讀 reports 目錄裡其他人的評價。",
        "## 完成條件\n"
        f"`teamkit_review_submit` 回傳 ok(cycle={cycle}, subject={subject})。",
        "## 回報\n用 `kanban_complete` 完成本卡(不用送審),摘要第一行寫幾條優點、幾條問題。",
    ])


def synthesis_body(cycle: str, owner: str) -> str:
    return "\n".join([
        f"## 目的\n彙整回顧 {cycle} 的所有評價，給指示者一份可以直接決定的 SOUL.md 修改建議。",
        f"## 已知事實\n- 所有評價卡都完成後本卡才會開始。\n- `teamkit_review_bundle(cycle={cycle})` 回傳全部評價、客觀數據與 teamkit 標出的疑點(評價與數據不符、同模型互評、缺交)。",
        "## 做法\n"
        "- 對每個成員(包含你自己),把有卡號證據、而且不只一個來源或有客觀數據支持的問題，"
        "轉成 SOUL.md 的具體修改；只有單一來源又和數據不符的評價不要採用。\n"
        "- 每個要改的成員呼叫一次 `teamkit_review_propose`,edits 只放要改的句子：old 從 "
        "`cat <profile 目錄>/SOUL.md` 原樣複製，new 是改好的句子；要加一句就把它接在某句 old 後面當 new。"
        "rationale 逐條寫依據的卡號與評價來源。不需要改的成員不用呼叫。\n"
        "- 團隊層級的建議(角色增減、開卡權限、流程)用 subject=team,不放 edits,寫在 rationale。\n"
        "- 新寫的句子用原 SOUL.md 的語言與字體；能改既有句子就不新增，同一件事只寫一處。\n"
        "- 你不能直接改任何 SOUL.md。",
        "## 完成條件\n每位成員都已判斷要不要改；建議都已透過 `teamkit_review_propose` 寫入。",
        "## 回報\n用 `kanban_complete` 完成本卡(不用送審),摘要給指示者：每位成員一行(建議改什麼、為什麼),以及被你捨棄的評價與原因。",
    ])


def _models(roles: list[str]) -> dict[str, Optional[str]]:
    from hermes_cli.profiles import get_profile_dir, profile_exists

    from .setup import _get, read_yaml

    return {name: (_get(read_yaml(get_profile_dir(name) / "config.yaml"), ("model", "default"))
                   if profile_exists(name) else None) for name in roles}


def start_cycle(board: str, cfg: dict[str, Any], *, peers: int = 3, now: Optional[float] = None) -> dict[str, Any]:
    from hermes_cli.kanban_db import create_task

    now = time.time() if now is None else now
    roles = list(cfg.get("roles") or [])
    owner = cfg.get("owner")
    if not owner or owner not in roles:
        raise ValueError("teamkit.yaml 沒有 owner,無法彙整")
    previous = list_cycles(board)
    since = previous[0]["started_at"] if previous else 0
    cycle = time.strftime("R%Y%m%d-%H%M%S", time.localtime(now))
    pairs = interactions(board, roles, since)
    numbers = stats(board, roles, since)
    models = _models(roles)
    metrics = card_metrics(board, since)
    assignments = assign(roles, owner, pairs, peers)
    with closing(board_ops.connect(board)) as conn:
        cards = work_cards(conn, since)
        review_ids = []
        for item in assignments:
            reviewer, subject = item["reviewer"], item["subject"]
            kind = direction(reviewer, subject, owner)
            same = reviewer != subject and models.get(reviewer) and models.get(reviewer) == models.get(subject)
            title = f"360 {cycle}: {reviewer} 自評" if kind == "self" else f"360 {cycle}: {reviewer} 評 {subject}"
            task_id = create_task(
                conn, title=title, assignee=reviewer, created_by=config.CREATED_BY,
                body=card_body(cycle, reviewer, subject, kind, pairs.get(tuple(sorted((reviewer, subject)))),
                               numbers.get(subject, {}), cards, bool(same), metrics),
                idempotency_key=f"teamkit-360:{cycle}:{reviewer}:{subject}",
                max_runtime_seconds=cfg["max_runtime_seconds"], board=board,
            )
            item.update(kind=kind, task_id=task_id, same_model=bool(same))
            review_ids.append(task_id)
        synthesis = create_task(
            conn, title=f"360 {cycle}: 彙整", assignee=owner, created_by=config.CREATED_BY,
            body=synthesis_body(cycle, owner), parents=review_ids,
            idempotency_key=f"teamkit-360:{cycle}:synthesis",
            max_runtime_seconds=cfg["max_runtime_seconds"], board=board,
        )
    meta = {"cycle": cycle, "board": board, "started_at": now, "since": since, "owner": owner, "roles": roles,
            "models": models, "assignments": assignments, "synthesis_task": synthesis, "stats": numbers, "metrics": metrics,
            "interactions": [{"pair": list(k), **v} for k, v in pairs.items()]}
    path = cycle_dir(board, cycle)
    (path / "reviews").mkdir(parents=True, exist_ok=True)
    (path / "proposals").mkdir(parents=True, exist_ok=True)
    (path / "cycle.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def assignment_for(meta: dict[str, Any], reviewer: str, subject: str) -> Optional[dict[str, Any]]:
    return next((a for a in meta["assignments"] if a["reviewer"] == reviewer and a["subject"] == subject), None)


def evidence_cards(meta: dict[str, Any], reviewer: str, subject: str) -> set[str]:
    if reviewer == subject:
        return set(meta["stats"].get(subject, {}).get("cards") or [])
    pair = sorted((reviewer, subject))
    for row in meta["interactions"]:
        if sorted(row["pair"]) == pair:
            return set(row["cards"])
    return set()


def review_path(board: str, cycle: str, reviewer: str, subject: str) -> Path:
    return cycle_dir(board, cycle) / "reviews" / f"{reviewer}__{subject}.json"


def submit(board: str, cycle: str, reviewer: str, subject: str, items: list[dict[str, Any]],
           summary: str = "") -> dict[str, Any]:
    meta = load_cycle(board, cycle)
    if meta is None:
        raise ValueError(f"找不到回顧 {cycle}")
    if assignment_for(meta, reviewer, subject) is None:
        raise ValueError(f"{reviewer} 在 {cycle} 沒有被分配評價 {subject}")
    if not items:
        raise ValueError("至少要有一條評價")
    allowed = evidence_cards(meta, reviewer, subject)
    with closing(board_ops.connect(board)) as conn:
        known = set(work_cards(conn))
    problems = []
    clean = []
    for i, item in enumerate(items, 1):
        kind = item.get("kind")
        finding = str(item.get("finding") or "").strip()
        cited = [str(c) for c in item.get("cards") or []]
        if kind not in ("strength", "problem"):
            problems.append(f"第 {i} 條 kind 要是 strength 或 problem")
        if not finding:
            problems.append(f"第 {i} 條缺 finding")
        if not cited:
            problems.append(f"第 {i} 條沒有引用卡號")
        unknown = [c for c in cited if c not in known]
        if unknown:
            problems.append(f"第 {i} 條引用的卡不存在或是 teamkit 開的: {', '.join(unknown)}")
        elif allowed and not set(cited) & allowed:
            problems.append(f"第 {i} 條引用的卡都不是你和 {subject} 共同參與的卡")
        if kind == "problem" and not str(item.get("suggestion") or "").strip():
            problems.append(f"第 {i} 條是問題，要附 suggestion")
        clean.append({"kind": kind, "finding": finding, "cards": cited,
                      "suspected_rule": str(item.get("suspected_rule") or "").strip(),
                      "suggestion": str(item.get("suggestion") or "").strip()})
    if problems:
        raise ValueError("; ".join(problems))
    record = {"cycle": cycle, "reviewer": reviewer, "subject": subject,
              "kind": direction(reviewer, subject, meta["owner"]), "summary": summary.strip(),
              "items": clean, "at": time.time()}
    path = review_path(board, cycle, reviewer, subject)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def read_reviews(board: str, cycle: str) -> list[dict[str, Any]]:
    folder = cycle_dir(board, cycle) / "reviews"
    if not folder.is_dir():
        return []
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]


def changed_cards(board: str, subject: str) -> set[str]:
    out = set()
    with closing(board_ops.connect(board)) as conn:
        for task_id, payload in conn.execute("SELECT task_id, payload FROM task_events WHERE kind='changes_requested'"):
            if _payload(payload).get("implementer") == subject:
                out.add(task_id)
    return out


def flags(board: str, meta: dict[str, Any], reviews: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    done = {(r["reviewer"], r["subject"]) for r in reviews}
    for a in meta["assignments"]:
        if (a["reviewer"], a["subject"]) not in done:
            out.append({"type": "missing", "reviewer": a["reviewer"], "subject": a["subject"],
                        "message": f"{a['reviewer']} 沒有交出對 {a['subject']} 的評價"})
    for r in reviews:
        subject_stats = meta["stats"].get(r["subject"], {})
        signals = subject_stats.get("problem_signals", 0)
        problems = [i for i in r["items"] if i["kind"] == "problem"]
        if signals >= 2 and not problems:
            out.append({"type": "contradiction", "reviewer": r["reviewer"], "subject": r["subject"],
                        "message": f"{r['reviewer']} 對 {r['subject']} 只寫優點，但數據有 {signals} 個問題訊號"})
        rejected = changed_cards(board, r["subject"])
        for item in r["items"]:
            bad = sorted(set(item["cards"]) & rejected)
            if item["kind"] == "strength" and bad:
                out.append({"type": "contradiction", "reviewer": r["reviewer"], "subject": r["subject"],
                            "message": f"{r['reviewer']} 稱讚 {r['subject']} 時引用的 {', '.join(bad)} 曾被退件"})
        assignment = assignment_for(meta, r["reviewer"], r["subject"])
        if assignment and assignment.get("same_model"):
            out.append({"type": "same_model", "reviewer": r["reviewer"], "subject": r["subject"],
                        "message": f"{r['reviewer']} 評 {r['subject']}:{SAME_MODEL_NOTE}"})
    return out


def metric_flags(board: str, meta: dict[str, Any]) -> list[dict[str, Any]]:
    metrics = meta.get("metrics") or {"cards": {}, "workspaces": {}}
    out = []
    earlier = [c for c in list_cycles(board) if c["started_at"] < meta["started_at"]]
    before = (earlier[0].get("metrics") or {}).get("workspaces", {}) if earlier else {}
    for path, w in metrics["workspaces"].items():
        old = before.get(path)
        if old and w["test_functions"] < old["test_functions"]:
            out.append({"type": "metric", "subject": None,
                        "message": f"{path} 的測試函式從 {old['test_functions']} 個減到 {w['test_functions']} 個"})
        if w["source_lines"] and w["test_functions"] * 100 < w["source_lines"] * 2:
            out.append({"type": "metric", "subject": None,
                        "message": f"{path} 每百行程式不到 2 個測試函式({w['test_functions']}/{w['source_lines']} 行)"})
    return out


def bundle(board: str, cycle: str) -> dict[str, Any]:
    meta = load_cycle(board, cycle)
    if meta is None:
        raise ValueError(f"找不到回顧 {cycle}")
    reviews = read_reviews(board, cycle)
    return {"cycle": cycle, "owner": meta["owner"], "roles": meta["roles"], "models": meta["models"],
            "stats": meta["stats"], "metrics": meta.get("metrics"), "reviews": reviews,
            "flags": flags(board, meta, reviews) + metric_flags(board, meta)}


def soul_path(name: str) -> Path:
    from hermes_cli.profiles import get_profile_dir

    return get_profile_dir(name) / "SOUL.md"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read_soul(name: str) -> str:
    path = soul_path(name)
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def proposal_path(board: str, cycle: str, subject: str) -> Path:
    return cycle_dir(board, cycle) / "proposals" / f"{subject}.json"


def rewritten_lines(old: str, new: str) -> int:
    matcher = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    return sum(i2 - i1 for tag, i1, i2, _, _ in matcher.get_opcodes() if tag in ("replace", "delete"))


def apply_edits(text: str, edits: list[dict[str, Any]]) -> str:
    problems = []
    for i, edit in enumerate(edits, 1):
        old, new = str(edit.get("old") or ""), str(edit.get("new") or "")
        count = text.count(old) if old else 0
        if count != 1:
            problems.append(f"第 {i} 段 old 在 SOUL.md 出現 {count} 次，要從原文原樣複製且只出現一次")
        elif old == new:
            problems.append(f"第 {i} 段 old 和 new 一樣")
        else:
            text = text.replace(old, new, 1)
    if problems:
        raise ValueError("; ".join(problems))
    return text


def propose(board: str, cycle: str, subject: str, edits: list[dict[str, Any]], rationale: str,
            author: str) -> dict[str, Any]:
    meta = load_cycle(board, cycle)
    if meta is None:
        raise ValueError(f"找不到回顧 {cycle}")
    if author != meta["owner"]:
        raise ValueError(f"只有 {meta['owner']} 能提出修改建議")
    if not rationale.strip():
        raise ValueError("rationale 要寫依據的卡號與評價來源")
    if subject != "team":
        if subject not in meta["roles"]:
            raise ValueError(f"{subject} 不是這個團隊的成員")
        if not edits:
            raise ValueError("edits 要放至少一段 {old, new}")
    current = read_soul(subject) if subject != "team" else ""
    soul = apply_edits(current, edits) if subject != "team" else ""
    record = {"cycle": cycle, "subject": subject, "soul": soul, "edits": edits if subject != "team" else [],
              "rewritten": rewritten_lines(current, soul) if subject != "team" else 0,
              "base_sha": sha(current) if subject != "team" else None,
              "rationale": rationale.strip(), "author": author, "at": time.time(), "applied": None}
    path = proposal_path(board, cycle, subject)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def read_proposals(board: str, cycle: str) -> list[dict[str, Any]]:
    folder = cycle_dir(board, cycle) / "proposals"
    if not folder.is_dir():
        return []
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]


def write_soul(name: str, text: str, base_sha: Optional[str] = None) -> Path:
    from .setup import backup

    path = soul_path(name)
    current = read_soul(name)
    if base_sha is not None and sha(current) != base_sha:
        raise ValueError(f"{name}/SOUL.md 在這段期間被改過；重新整理後再存")
    path.parent.mkdir(parents=True, exist_ok=True)
    backup(path, time.strftime("%Y%m%d-%H%M%S"))
    path.write_text(text, encoding="utf-8")
    return path


def apply(board: str, cycle: str, subject: str, *, force: bool = False) -> dict[str, Any]:
    path = proposal_path(board, cycle, subject)
    if not path.is_file():
        raise ValueError(f"{cycle} 沒有 {subject} 的建議")
    record = json.loads(path.read_text(encoding="utf-8"))
    if subject == "team":
        raise ValueError("團隊層級的建議要自己處理，沒有可套用的 SOUL")
    write_soul(subject, record["soul"], None if force else record["base_sha"])
    record["applied"] = time.time()
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def cycle_view(board: str, cycle: str) -> dict[str, Any]:
    data = bundle(board, cycle)
    meta = load_cycle(board, cycle)
    proposals = []
    for p in read_proposals(board, cycle):
        diff = ""
        if p["subject"] != "team":
            current = read_soul(p["subject"])
            diff = "".join(difflib.unified_diff(current.splitlines(True), p["soul"].splitlines(True),
                                                f"{p['subject']}/SOUL.md(現在)", "建議"))
            p = {**p, "stale": sha(current) != p["base_sha"] and not p.get("applied")}
        proposals.append({**p, "diff": diff})
    with closing(board_ops.connect(board)) as conn:
        ids = [a["task_id"] for a in meta["assignments"]] + [meta["synthesis_task"]]
        marks = ",".join("?" * len(ids))
        tasks = {r[0]: {"status": r[1], "result": r[2]} for r in conn.execute(
            f"SELECT id, status, result FROM tasks WHERE id IN ({marks})", ids)}
    return {**data, "assignments": meta["assignments"], "synthesis_task": meta["synthesis_task"],
            "tasks": tasks, "proposals": proposals, "started_at": meta["started_at"]}
