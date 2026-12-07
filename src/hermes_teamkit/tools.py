from __future__ import annotations

import hashlib
import json
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Optional

from . import board as board_ops
from . import config, review

SECTIONS = (("purpose", "目的"), ("facts", "已知事實"), ("steps", "做法"), ("done_when", "完成條件"),
            ("report", "回報"))
CRITERIA = (("supported", "SUPPORTED"), ("refuted", "REFUTED"))
LEDGER_STATUSES = ("SUPPORTED", "REFUTED", "INCONCLUSIVE")


def _ok(**data: Any) -> str:
    return json.dumps({"ok": True, **data}, ensure_ascii=False)


def _err(message: str) -> str:
    return json.dumps({"ok": False, "error": message}, ensure_ascii=False)


def _board_cfg(args: dict[str, Any]) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    name = config.current_board(args)
    return name, config.load(name)


def build_card_body(args: dict[str, Any], kind: str) -> str:
    missing = [key for key, _ in SECTIONS if not str(args.get(key) or "").strip()]
    if missing:
        raise ValueError("缺少段落: " + ", ".join(missing))
    parts = []
    if args.get("instructed_by"):
        parts.append(f"指示者: {args['instructed_by']}")
    for key, heading in SECTIONS:
        parts.append(f"## {heading}\n{str(args[key]).strip()}")
        if key == "steps" and kind == "path":
            criteria = args.get("criteria") or {}
            lacking = [k for k, _ in CRITERIA if not str(criteria.get(k) or "").strip()]
            if lacking:
                raise ValueError("路徑卡要在開跑前寫好判定條件: " + ", ".join(lacking))
            lines = [f"- {label}: {str(criteria[k]).strip()}" for k, label in CRITERIA]
            lines.append("- 其他結果: INCONCLUSIVE")
            parts.append("## 判定條件(開跑前寫定，只有 owner 能改)\n" + "\n".join(lines))
    return "\n\n".join(parts)


def open_card(args: dict[str, Any], **_: Any) -> str:
    name, cfg = _board_cfg(args)
    if cfg is None:
        return _err(f"看板 {name!r} 沒有 teamkit 設定")
    profile = config.current_profile()
    if profile not in config.creators(cfg):
        return _err(f"{profile} 不能開卡；把提案寫進完成摘要的 metadata.proposed_cards")
    kind = args.get("kind") or "task"
    if kind not in ("task", "path", "gate"):
        return _err("kind 只能是 task、path、gate")
    if kind == "path" and not cfg.get("research"):
        return _err("這個看板沒有開 research")
    try:
        body = build_card_body(args, kind)
    except ValueError as exc:
        return _err(str(exc))
    workspace = str(args.get("workspace") or "")
    ws_kind, ws_path = None, None
    if workspace == "worktree":
        ws_kind = "worktree"
    elif workspace.startswith("dir:"):
        ws_kind, ws_path = "dir", workspace[4:]
    elif workspace:
        return _err("workspace 只能是 worktree 或 dir:<path>")
    from hermes_cli.kanban_db import create_task

    title = str(args.get("title") or "").strip()
    if not title:
        return _err("缺少 title")
    if kind == "path" and not title.startswith("路徑:"):
        title = "路徑:" + title
    if kind == "gate" and not title.startswith("關卡:"):
        title = "關卡:" + title
    with closing(board_ops.connect(name)) as conn:
        task_id = create_task(
            conn, title=title, body=body, assignee=args.get("assignee") or None, created_by=profile,
            workspace_kind=ws_kind, workspace_path=ws_path, parents=list(args.get("parents") or []),
            max_runtime_seconds=int(args.get("max_runtime_seconds") or cfg["max_runtime_seconds"]), board=name,
        )
    return _ok(task_id=task_id, title=title)


def _ledger_path(name: str) -> Path:
    return config.board_path(name) / "ledger.jsonl"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_ledger(name: str) -> list[dict[str, Any]]:
    path = _ledger_path(name)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def ledger_add(args: dict[str, Any], **_: Any) -> str:
    name, cfg = _board_cfg(args)
    if cfg is None or not cfg.get("research"):
        return _err("這個看板沒有開 research")
    claim = str(args.get("claim") or "").strip()
    status = str(args.get("status") or "").upper()
    if not claim:
        return _err("缺少 claim")
    if status not in LEDGER_STATUSES:
        return _err("status 只能是 " + "、".join(LEDGER_STATUSES))
    artifacts = args.get("artifacts") or []
    if not artifacts:
        return _err("每個主張都要附證據檔(artifacts)")
    hashed = []
    for raw in artifacts:
        path = Path(str(raw)).expanduser()
        if not path.is_file():
            return _err(f"證據檔不存在: {raw}")
        hashed.append({"path": str(path.resolve()), "sha256": _sha256(path)})
    entries = _read_ledger(name)
    entry = {
        "id": f"L-{len(entries) + 1:04d}", "claim": claim, "status": status,
        "card": args.get("card") or config.current_task(), "author": config.current_profile(),
        "replicated": False, "artifacts": hashed, "at": time.time(),
    }
    if args.get("replicates"):
        target = next((e for e in entries if e["id"] == args["replicates"]), None)
        if target is None:
            return _err(f"找不到 {args['replicates']}")
        if target["author"] == entry["author"]:
            return _err("重現者不能是原作者")
        entry["replicates"] = target["id"]
    path = _ledger_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return _ok(id=entry["id"])


def ledger_query(args: dict[str, Any], **_: Any) -> str:
    name, cfg = _board_cfg(args)
    if cfg is None or not cfg.get("research"):
        return _err("這個看板沒有開 research")
    entries = _read_ledger(name)
    replicated = {e["replicates"] for e in entries if e.get("replicates") and e["status"] == "SUPPORTED"}
    out = []
    for e in entries:
        if args.get("status") and e["status"] != str(args["status"]).upper():
            continue
        if args.get("card") and e.get("card") != args["card"]:
            continue
        changed = [a["path"] for a in e["artifacts"]
                   if not Path(a["path"]).is_file() or _sha256(Path(a["path"])) != a["sha256"]]
        out.append({**e, "replicated": e["id"] in replicated, "artifacts_changed": changed})
    return _ok(entries=out)


def team_status(args: dict[str, Any], **_: Any) -> str:
    name, cfg = _board_cfg(args)
    if not name:
        return _err("需要 board")
    return _ok(**board_ops.status(name, cfg))


def _cycle_args(args: dict[str, Any]) -> tuple[Optional[str], Optional[dict[str, Any]], str]:
    name, cfg = _board_cfg(args)
    return name, cfg, str(args.get("cycle") or "").strip()


def review_submit(args: dict[str, Any], **_: Any) -> str:
    name, cfg, cycle = _cycle_args(args)
    if cfg is None:
        return _err(f"看板 {name!r} 沒有 teamkit 設定")
    try:
        record = review.submit(name, cycle, config.current_profile(), str(args.get("subject") or ""),
                               list(args.get("items") or []), str(args.get("summary") or ""))
    except ValueError as exc:
        return _err(str(exc))
    kinds = [i["kind"] for i in record["items"]]
    return _ok(strengths=kinds.count("strength"), problems=kinds.count("problem"))


def review_bundle(args: dict[str, Any], **_: Any) -> str:
    name, cfg, cycle = _cycle_args(args)
    if cfg is None:
        return _err(f"看板 {name!r} 沒有 teamkit 設定")
    if config.current_profile() != cfg.get("owner"):
        return _err("只有 owner 能讀全部評價")
    try:
        return _ok(**review.bundle(name, cycle))
    except ValueError as exc:
        return _err(str(exc))


def review_propose(args: dict[str, Any], **_: Any) -> str:
    name, cfg, cycle = _cycle_args(args)
    if cfg is None:
        return _err(f"看板 {name!r} 沒有 teamkit 設定")
    try:
        edits = args.get("edits") or []
        if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
            return _err("edits 要是 [{old, new}, ...]")
        record = review.propose(name, cycle, str(args.get("subject") or ""), edits,
                                str(args.get("rationale") or ""), config.current_profile())
    except ValueError as exc:
        return _err(str(exc))
    return _ok(subject=record["subject"], rewritten=record.get("rewritten", 0),
               note="已寫入建議；要由指示者在 teamkit ui 或 CLI 套用。同一位成員再送一次會整份取代上一次")


def unblock_card(args: dict[str, Any], **_: Any) -> str:
    name, cfg = _board_cfg(args)
    if cfg is None:
        return _err(f"看板 {name!r} 沒有 teamkit 設定")
    profile = config.current_profile()
    if profile != cfg.get("owner"):
        return _err("只有 owner 能解除擋卡")
    task_id = str(args.get("task_id") or "").strip()
    reason = str(args.get("reason") or "").strip()
    if not task_id or not reason:
        return _err("需要 task_id 與 reason")
    from hermes_cli.kanban_db import add_comment, get_task, unblock_task

    with closing(board_ops.connect(name)) as conn:
        task = get_task(conn, task_id)
        if task is None or task.status != "blocked":
            return _err(f"{task_id} 不存在或沒有被擋住")
        if not unblock_task(conn, task_id):
            return _err(f"{task_id} 解除失敗")
        add_comment(conn, task_id, profile, f"owner 解除擋卡:{reason}")
        status = get_task(conn, task_id).status
    review.log_event(name, type="unblock", task=task_id, by=profile, reason=reason)
    return _ok(task_id=task_id, status=status,
               note="parent 還沒完成時會停在 todo,完成後自動變 ready" if status == "todo" else "")


def _p(type_: str, description: str) -> dict[str, Any]:
    return {"type": type_, "description": description}


BOARD = _p("string", "看板 slug;kanban worker 內可省略")

SCHEMAS: dict[str, dict[str, Any]] = {
    "teamkit_open_card": {
        "name": "teamkit_open_card",
        "description": "用五段格式開卡(目的、已知事實、做法、完成條件、回報)。kind=path 時還要開跑前寫好的判定條件。只有 owner 與 card_creators 能用。",
        "parameters": {"type": "object", "properties": {
            "board": BOARD,
            "kind": {"type": "string", "enum": ["task", "path", "gate"]},
            "title": _p("string", "卡片標題"),
            "assignee": _p("string", "負責的 profile"),
            "instructed_by": _p("string", "指示者與頂層卡 id,寫在第一行"),
            "purpose": _p("string", "目的"),
            "facts": _p("string", "已知事實：查過的事實，worker 不用重查"),
            "steps": _p("string", "做法：檔案與可直接用的指令"),
            "done_when": _p("string", "完成條件：用指令或輸出證明"),
            "report": _p("string", "回報給誰、寫在哪"),
            "criteria": {"type": "object", "description": "kind=path 必填",
                         "properties": {"supported": _p("string", "什麼結果算 SUPPORTED"),
                                        "refuted": _p("string", "什麼結果算 REFUTED(該停)")}},
            "parents": {"type": "array", "items": {"type": "string"}},
            "workspace": _p("string", "worktree 或 dir:<path>"),
            "max_runtime_seconds": _p("integer", "預設取 teamkit.yaml"),
        }, "required": ["title", "assignee", "purpose", "facts", "steps", "done_when", "report"]},
    },
    "teamkit_ledger_add": {
        "name": "teamkit_ledger_add",
        "description": "把一個主張寫進研究帳本。每個主張都要附存在的證據檔，會記下 sha256。重現時用 replicates 指向原主張，重現者不能是原作者。",
        "parameters": {"type": "object", "properties": {
            "board": BOARD,
            "claim": _p("string", "主張，一句話"),
            "status": {"type": "string", "enum": list(LEDGER_STATUSES)},
            "artifacts": {"type": "array", "items": {"type": "string"}, "description": "證據檔絕對路徑"},
            "card": _p("string", "所屬卡號，預設為目前的卡"),
            "replicates": _p("string", "要重現的帳本 id"),
        }, "required": ["claim", "status", "artifacts"]},
    },
    "teamkit_ledger_query": {
        "name": "teamkit_ledger_query",
        "description": "查研究帳本，會重新核對證據檔 hash,並標出哪些主張已被他人重現。",
        "parameters": {"type": "object", "properties": {
            "board": BOARD, "status": {"type": "string", "enum": list(LEDGER_STATUSES)},
            "card": _p("string", "只看這張卡的主張"),
        }, "required": []},
    },
    "teamkit_status": {
        "name": "teamkit_status",
        "description": "看板一覽：各狀態數量、執行中、被擋住、久停在 review、非授權者開的卡、tick 時間。",
        "parameters": {"type": "object", "properties": {"board": BOARD}, "required": []},
    },
    "teamkit_unblock": {
        "name": "teamkit_unblock",
        "description": "owner 用：被擋住的卡已處理好(補了 parent、改派、拿到決定)時解除擋卡，理由會留言在原卡。Hermes 不讓卡片 worker 用 kanban_unblock,所以 owner 用這個。parent 還沒完成時卡會停在 todo,完成後自動 ready。",
        "parameters": {"type": "object", "properties": {
            "board": BOARD, "task_id": _p("string", "被擋住的卡"),
            "reason": _p("string", "處理了什麼、為什麼現在可以繼續"),
        }, "required": ["task_id", "reason"]},
    },
    "teamkit_review_submit": {
        "name": "teamkit_review_submit",
        "description": "交出 360 回顧卡上分配給你的評價。每條都要引用卡號；問題要附建議的改法。",
        "parameters": {"type": "object", "properties": {
            "board": BOARD,
            "cycle": _p("string", "回顧輪次，例如 R20261125-101500"),
            "subject": _p("string", "被評價的 profile;自評填自己"),
            "summary": _p("string", "一兩句總評"),
            "items": {"type": "array", "items": {"type": "object", "properties": {
                "kind": {"type": "string", "enum": ["strength", "problem"]},
                "finding": _p("string", "具體發生了什麼"),
                "cards": {"type": "array", "items": {"type": "string"}, "description": "證據卡號"},
                "suspected_rule": _p("string", "可能是 SOUL.md 哪一句或缺了哪一句造成的"),
                "suggestion": _p("string", "建議的改法;problem 必填"),
            }, "required": ["kind", "finding", "cards"]}},
        }, "required": ["cycle", "subject", "items"]},
    },
    "teamkit_review_bundle": {
        "name": "teamkit_review_bundle",
        "description": "owner 彙整用：回傳一輪 360 回顧的全部評價、客觀數據與疑點(評價與數據不符、同模型互評、缺交)。",
        "parameters": {"type": "object", "properties": {"board": BOARD, "cycle": _p("string", "回顧輪次")},
                       "required": ["cycle"]},
    },
    "teamkit_review_propose": {
        "name": "teamkit_review_propose",
        "description": "owner 彙整用：對一位成員提出 SOUL.md 修改建議，只送要改的句子。subject=team 是團隊層級建議，不放 edits。只寫入建議，由指示者決定是否套用。",
        "parameters": {"type": "object", "properties": {
            "board": BOARD, "cycle": _p("string", "回顧輪次"),
            "subject": _p("string", "成員 profile 或 team"),
            "edits": {"type": "array", "description": "要改的句子；沒列到的部分原樣保留",
                      "items": {"type": "object", "properties": {
                          "old": _p("string", "從 SOUL.md 原樣複製、只出現一次的原句"),
                          "new": _p("string", "取代 old 的新句；要刪就留空")},
                          "required": ["old", "new"]}},
            "rationale": _p("string", "逐條寫依據的卡號與評價來源"),
        }, "required": ["cycle", "subject", "rationale"]},
    },
}

HANDLERS = {
    "teamkit_open_card": open_card,
    "teamkit_ledger_add": ledger_add,
    "teamkit_ledger_query": ledger_query,
    "teamkit_status": team_status,
    "teamkit_unblock": unblock_card,
    "teamkit_review_submit": review_submit,
    "teamkit_review_bundle": review_bundle,
    "teamkit_review_propose": review_propose,
}
