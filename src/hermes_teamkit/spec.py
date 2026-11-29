from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Optional

from . import config

RULE = re.compile(r"^\s*(?:#+\s*|[-*]\s+)?\**(R-\d+)\**\s*[:：.]?\s*(.*)$")
HEADING = re.compile(r"^\s*#")
REF = re.compile(r"\b(R-\d+)@([0-9a-f]{8})\b")
MARKER = re.compile(r"spec:\s*(R-\d+)@([0-9a-f]{8})")
STATE_NAME = "spec-state.json"
PRECEDENCE = ("規格、測試、程式和其他文件(記憶、舊卡片、交接摘要)衝突時，以規格的現行版本和綁定它的測試為準；"
              "舊說法一律作廢。")


def normalize(text: str) -> str:
    return " ".join(text.split())


def digest(text: str) -> str:
    return hashlib.sha1(normalize(text).encode("utf-8")).hexdigest()[:8]


def parse(text: str) -> dict[str, str]:
    rules: dict[str, list[str]] = {}
    current: Optional[str] = None
    for line in text.splitlines():
        match = RULE.match(line)
        if match:
            current = match.group(1)
            rules[current] = [match.group(2)]
        elif current and (not line.strip() or HEADING.match(line)):
            current = None
        elif current:
            rules[current].append(line)
    return {rid: normalize(" ".join(lines)) for rid, lines in rules.items()}


def enabled(cfg: Optional[dict[str, Any]]) -> bool:
    return bool(cfg and cfg.get("spec_files"))


def read_rules(root: str, cfg: dict[str, Any]) -> dict[str, str]:
    rules: dict[str, str] = {}
    for name in cfg.get("spec_files") or []:
        path = Path(root) / name
        if path.is_file():
            rules.update(parse(path.read_text(encoding="utf-8")))
    return rules


def state_path(board: str) -> Path:
    return config.board_path(board) / STATE_NAME


def load_state(board: str) -> dict[str, Any]:
    path = state_path(board)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"rules": {}, "history": {}}


def sync(board: str, cfg: dict[str, Any], root: Optional[str] = None, now: Optional[float] = None
         ) -> list[dict[str, Any]]:
    root = root or cfg.get("spec_root")
    if not enabled(cfg) or not root:
        return []
    now = time.time() if now is None else now
    state = load_state(board)
    current = read_rules(root, cfg)
    first = not state["rules"]
    changes = []
    for rid, old in list(state["rules"].items()):
        text = current.get(rid)
        if text is not None and digest(text) == old["hash"]:
            continue
        state["history"].setdefault(rid, []).append({"hash": old["hash"], "text": old["text"], "until": now})
        changes.append({"id": rid, "old": old["hash"], "new": digest(text) if text is not None else None})
        if text is None:
            del state["rules"][rid]
    for rid, text in current.items():
        if rid not in state["rules"] or state["rules"][rid]["hash"] != digest(text):
            state["rules"][rid] = {"hash": digest(text), "text": text, "since": now}
            if not first and not any(c["id"] == rid for c in changes):
                changes.append({"id": rid, "old": None, "new": digest(text)})
    if changes or first:
        path = state_path(board)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    if changes:
        from . import review

        review.log_event(board, type="spec_change", changes=changes)
    return changes


def test_files(root: str, cfg: dict[str, Any]) -> list[Path]:
    base = Path(root)
    patterns = cfg.get("spec_tests") or []
    return sorted(p for p in base.rglob("*") if p.is_file() and ".git" not in p.parts
                  and any(fnmatch.fnmatch(str(p.relative_to(base)), pat) for pat in patterns))


def coverage(root: str, cfg: dict[str, Any]) -> list[str]:
    rules = read_rules(root, cfg)
    seen: dict[str, set[str]] = {}
    problems = []
    for path in test_files(root, cfg):
        for rid, h in MARKER.findall(path.read_text(encoding="utf-8", errors="replace")):
            seen.setdefault(rid, set()).add(h)
            if rid not in rules:
                problems.append(f"{path.name}: {rid} 已從規格刪除，這個測試要刪掉或改綁現行規則")
            elif h != digest(rules[rid]):
                problems.append(f"{path.name}: {rid}@{h} 是舊版，現行是 {rid}@{digest(rules[rid])};"
                                f"照現行規則改測試後更新標記。現行：{rules[rid]}")
    for rid, text in rules.items():
        if rid not in seen:
            problems.append(f"{rid}@{digest(text)} 沒有任何測試綁定(測試裡加 `spec: {rid}@{digest(text)}`)。"
                            f"規則：{text}")
    return problems


def _retired(state: dict[str, Any], rid: str, h: str) -> bool:
    return state["rules"].get(rid, {}).get("hash") != h


def current_note(state: dict[str, Any], rid: str) -> str:
    rule = state["rules"].get(rid)
    if rule is None:
        return f"[teamkit:{rid} 已從規格刪除]"
    return f"[teamkit:現行 {rid}@{rule['hash']}:{rule['text']}]"


def rewrite_refs(text: str, state: dict[str, Any]) -> str:
    def swap(match: re.Match) -> str:
        rid, h = match.group(1), match.group(2)
        if not _retired(state, rid, h):
            return match.group(0)
        return f"{rid}(舊版 {h} 已作廢){current_note(state, rid)}"

    return REF.sub(swap, text)


def changed_since(state: dict[str, Any], when: float) -> list[str]:
    ids = [rid for rid, rule in state["rules"].items() if rid in state["history"] and rule["since"] > when]
    ids += [rid for rid, hist in state["history"].items() if rid not in state["rules"] and hist[-1]["until"] > when]
    return sorted(set(ids), key=lambda r: int(r.split("-")[1]))


def mentions(text: str, rid: str) -> bool:
    return re.search(rf"\b{re.escape(rid)}\b(?!\d)", text) is not None


def card_banner(text: str, state: dict[str, Any], created_at: float) -> str:
    ids = [rid for rid in changed_since(state, created_at) if mentions(text, rid)]
    if not ids:
        return ""
    lines = [f"teamkit:這張卡寫好之後，規格改了 {', '.join(ids)}。卡片裡關於它們的描述可能是舊版，以下面的現行版本為準。"]
    lines += [f"- {current_note(state, rid)}" for rid in ids]
    return "\n".join(lines)


def session_context(state: dict[str, Any], limit: int) -> str:
    changed = sorted((rid for rid in state["history"]),
                     key=lambda r: state["rules"].get(r, {}).get("since", state["history"][r][-1]["until"]),
                     reverse=True)
    if not changed:
        return ""
    out = ["teamkit 規格：下列規則改過版本，只有現行版本有效。" + PRECEDENCE]
    for rid in changed:
        line = f"- {current_note(state, rid)}"
        if len("\n".join(out + [line]).encode("utf-8")) > limit:
            out.append("- (其餘改過的規則用 `hermes teamkit spec status` 查)")
            break
        out.append(line)
    return "\n".join(out)


def stale_text(text: str, state: dict[str, Any]) -> list[str]:
    found = [f"{rid}@{h}" for rid, h in REF.findall(text) if _retired(state, rid, h)]
    flat = normalize(text)
    for rid, hist in state["history"].items():
        for old in hist:
            if len(old["text"]) >= 20 and old["text"] in flat and state["rules"].get(rid, {}).get("text") != old["text"]:
                found.append(f"{rid} 舊版原文")
    return sorted(set(found))


def version(state: dict[str, Any]) -> str:
    return digest(" ".join(f"{rid}@{r['hash']}" for rid, r in sorted(state["rules"].items())))


def _profile_files(name: str) -> list[Path]:
    from hermes_cli.profiles import get_profile_dir

    try:
        pdir = get_profile_dir(name)
    except Exception:
        return []
    return [p for p in [pdir / "SOUL.md", *sorted((pdir / "memories").glob("*.md"))] if p.is_file()]


def sweep(board: str, cfg: dict[str, Any], conn) -> list[str]:
    state = load_state(board)
    if not state["history"]:
        return []
    found = []
    rows = conn.execute("SELECT id, title, body, created_at FROM tasks WHERE status NOT IN ('done','archived') "
                        "AND (created_by IS NULL OR created_by != ?)", (config.CREATED_BY,)).fetchall()
    for tid, title, body, created_at in rows:
        comments = " ".join(c for (c,) in conn.execute("SELECT body FROM task_comments WHERE task_id=?", (tid,)))
        text = f"{title}\n{body or ''}\n{comments}"
        hits = stale_text(text, state)
        hits += [f"{rid}(卡片寫於改版前)" for rid in changed_since(state, float(created_at or 0)) if mentions(text, rid)]
        if hits:
            found.append(f"卡 {tid}({title[:40]}):{', '.join(sorted(set(hits)))}")
    for name in cfg.get("roles") or []:
        for path in _profile_files(name):
            text = path.read_text(encoding="utf-8", errors="replace")
            hits = stale_text(text, state)
            hits += [f"{rid}(檔案在改版前寫的)" for rid in changed_since(state, path.stat().st_mtime) if mentions(text, rid)]
            if hits:
                found.append(f"{path}:{', '.join(sorted(set(hits)))}")
    root = cfg.get("spec_root")
    if root and Path(root).is_dir():
        specs = {str((Path(root) / s).resolve()) for s in cfg.get("spec_files") or []}
        for path in sorted(Path(root).rglob("*.md")):
            if ".git" in path.parts or str(path.resolve()) in specs:
                continue
            hits = stale_text(path.read_text(encoding="utf-8", errors="replace"), state)
            if hits:
                found.append(f"{path}:{', '.join(hits)}")
        found += [f"測試：{p}" for p in coverage(root, cfg)]
    return found


def escalate(board: str, cfg: dict[str, Any], conn, found: list[str]) -> Optional[str]:
    from . import board as board_ops

    state = load_state(board)
    body = "\n".join([
        "## 目的\n規格改版後，清掉還留著舊版本的地方，讓之後接手的人只看得到現行版本。",
        "## 已知事實",
        *[f"- {line}" for line in found[:40]],
        "## 做法\n卡片：改寫或關掉，在留言寫現行版本。記憶與 SOUL:刪掉或改寫舊說法(不要只加註)。"
        "文件：改成現行版本或刪掉。測試：照現行規則改並更新 `spec:` 標記。",
        "## 完成條件\n`hermes teamkit spec status` 沒有殘留項目。",
        "## 回報\n列出改了哪些地方。",
    ])
    return board_ops._owner_card(conn, board, cfg, title=f"Owner: 規格改版後有 {len(found)} 處舊版本殘留",
                                 body=body, key=f"teamkit-spec:{version(state)}")
