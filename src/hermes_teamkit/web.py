from __future__ import annotations

import json
import secrets
import threading
from contextlib import closing
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

from . import board as board_ops
from . import config, review, setup

COOKIE = "teamkit_token"


def member_rows(board: str, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    from hermes_cli.profiles import get_profile_dir, profile_exists

    roles = list(cfg.get("roles") or [])
    numbers = review.stats(board, roles)
    findings = {f.message.split(":", 1)[0]: f for f in setup.doctor(board)}
    with closing(board_ops.connect(board)) as conn:
        active = conn.execute(
            "SELECT id, assignee, status, title FROM tasks WHERE status IN ('running','blocked','review','ready')"
        ).fetchall()
    rows = []
    for name in roles:
        exists = profile_exists(name)
        pcfg = setup.read_yaml(get_profile_dir(name) / "config.yaml") if exists else {}
        soul = review.read_soul(name) if exists else ""
        finding = findings.get(name)
        rows.append({
            "name": name,
            "owner": name == cfg.get("owner"),
            "reviewer": name == cfg.get("reviewer"),
            "creator": name in config.creators(cfg),
            "exists": exists,
            "model": setup._get(pcfg, ("model", "default")),
            "provider": setup._get(pcfg, ("model", "provider")),
            "fallback": [f"{f.get('provider')}:{f.get('model')}" if isinstance(f, dict) else str(f)
                         for f in (setup._get(pcfg, ("fallback_providers",)) or [])],
            "plugin": setup.plugin_enabled(pcfg),
            "doctor": {"level": finding.level, "message": finding.message} if finding else None,
            "soul": soul,
            "soul_sha": review.sha(soul),
            "stats": numbers.get(name, {}),
            "active": [{"id": r[0], "status": r[2], "title": r[3]} for r in active if r[1] == name],
        })
    return rows


def state(board: str) -> dict[str, Any]:
    from hermes_cli.kanban_db import board_exists

    cfg = config.load(board) if board_exists(board) else None
    out: dict[str, Any] = {"board": board, "configured": cfg is not None, "presets": sorted(setup.PRESETS)}
    if cfg is None:
        return out
    spec = setup.PRESETS.get(cfg["preset"], {})
    out.update(
        preset=cfg["preset"], owner=cfg.get("owner"), reviewer=cfg.get("reviewer"),
        card_creators=sorted(config.creators(cfg)),
        templates=[r for r in spec.get("roles", []) if r != spec.get("owner")],
        members=member_rows(board, cfg),
        status=board_ops.status(board, cfg),
        cycles=[{"cycle": c["cycle"], "started_at": c["started_at"], "synthesis_task": c["synthesis_task"]}
                for c in review.list_cycles(board)],
        doctor=[{"level": f.level, "message": f.message} for f in setup.doctor(board)],
    )
    return out


def _apply(plan: setup.Plan) -> list[str]:
    for step in plan.steps:
        step.apply()
    return [s.describe for s in plan.steps] + [f"說明: {n}" for n in plan.notes]


def init_team(board: str, body: dict[str, Any]) -> dict[str, Any]:
    if config.load(board) is not None:
        raise ValueError(f"{board} 已經有團隊")
    preset = body.get("preset") or "dev"
    if preset not in setup.PRESETS:
        raise ValueError(f"沒有 preset {preset}")
    return {"done": _apply(setup.plan_init(board, preset, str(body.get("prefix") or ""),
                                           body.get("workdir") or None))}


def add_role(board: str, body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if not name:
        raise ValueError("缺少 name")
    return {"done": _apply(setup.plan_add_role(board, name, body.get("like") or None,
                                               creator=bool(body.get("creator"))))}


def remove_role(board: str, body: dict[str, Any]) -> dict[str, Any]:
    cfg = config.load(board)
    name = str(body.get("name") or "")
    if cfg is None or name not in cfg["roles"]:
        raise ValueError(f"{name} 不在團隊裡")
    if name in (cfg.get("owner"), cfg.get("reviewer")):
        raise ValueError("先把 owner 或 reviewer 換成別人再移除")
    cfg["roles"] = [r for r in cfg["roles"] if r != name]
    cfg["card_creators"] = [r for r in cfg.get("card_creators") or [] if r != name]
    config.save(board, cfg)
    return {"done": [f"{name} 已從 teamkit.yaml 移除；profile 目錄沒有刪"]}


def update_team(board: str, body: dict[str, Any]) -> dict[str, Any]:
    cfg = config.load(board)
    if cfg is None:
        raise ValueError(f"{board} 沒有團隊")
    roles = set(cfg["roles"])
    owner = body.get("owner") or cfg.get("owner")
    reviewer = body.get("reviewer") or cfg.get("reviewer")
    creators = body.get("card_creators")
    creators = list(creators) if isinstance(creators, list) else list(cfg.get("card_creators") or [])
    for who in [owner, reviewer, *creators]:
        if who not in roles:
            raise ValueError(f"{who} 不在團隊裡")
    cfg.update(owner=owner, reviewer=reviewer, card_creators=sorted(set(creators) | {owner}))
    config.save(board, cfg)
    return {"done": [f"owner={owner} reviewer={reviewer} 可開卡: {', '.join(cfg['card_creators'])}"]}


def save_soul(board: str, body: dict[str, Any]) -> dict[str, Any]:
    cfg = config.load(board)
    name = str(body.get("name") or "")
    if cfg is None or name not in cfg["roles"]:
        raise ValueError(f"{name} 不在團隊裡")
    text = str(body.get("text") or "")
    if not text.strip():
        raise ValueError("SOUL.md 不能是空的")
    path = review.write_soul(name, text, body.get("base_sha"))
    return {"done": [f"已寫入 {path}(舊版備份成 SOUL.md.bak-teamkit-*)"], "soul_sha": review.sha(text)}


def start_review(board: str, body: dict[str, Any]) -> dict[str, Any]:
    cfg = config.load(board)
    if cfg is None:
        raise ValueError(f"{board} 沒有團隊")
    meta = review.start_cycle(board, cfg, peers=int(body.get("peers") or 3))
    return {"cycle": meta["cycle"], "cards": len(meta["assignments"]) + 1}


def apply_proposal(board: str, body: dict[str, Any]) -> dict[str, Any]:
    record = review.apply(board, str(body.get("cycle") or ""), str(body.get("subject") or ""),
                          force=bool(body.get("force")))
    return {"done": [f"{record['subject']}/SOUL.md 已套用 {record['cycle']} 的建議"]}


POST: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {
    "/api/init": init_team,
    "/api/role/add": add_role,
    "/api/role/remove": remove_role,
    "/api/team": update_team,
    "/api/soul": save_soul,
    "/api/review/start": start_review,
    "/api/review/apply": apply_proposal,
}


def page() -> str:
    return resources.files("hermes_teamkit").joinpath("web", "index.html").read_text(encoding="utf-8")


def make_handler(board: str, token: str, lock: threading.Lock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _authorized(self, query: dict[str, list[str]]) -> bool:
            jar = cookies.SimpleCookie(self.headers.get("Cookie") or "")
            supplied = (query.get("token") or [None])[0] or (jar[COOKIE].value if COOKIE in jar else None) \
                or self.headers.get("X-Teamkit-Token")
            return bool(supplied) and secrets.compare_digest(supplied, token)

        def _send(self, code: int, body: Any, content_type: str = "application/json",
                  extra: Optional[dict[str, str]] = None) -> None:
            data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self._authorized(query):
                self._send(403, "需要啟動時印出的網址(含 token)", "text/plain")
                return
            try:
                if url.path == "/":
                    self._send(200, page(), "text/html", {
                        "Set-Cookie": f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/"})
                elif url.path == "/api/state":
                    self._send(200, state(board))
                elif url.path == "/api/review":
                    self._send(200, review.cycle_view(board, (query.get("cycle") or [""])[0]))
                else:
                    self._send(404, {"error": "not found"})
            except Exception as exc:
                self._send(400, {"error": str(exc)})

        def do_POST(self) -> None:
            url = urlparse(self.path)
            if not self._authorized(parse_qs(url.query)):
                self._send(403, {"error": "token"})
                return
            if self.headers.get("Origin") and urlparse(self.headers["Origin"]).netloc != self.headers.get("Host"):
                self._send(403, {"error": "origin"})
                return
            handler = POST.get(url.path)
            if handler is None:
                self._send(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                with lock:
                    self._send(200, handler(board, body))
            except Exception as exc:
                self._send(400, {"error": str(exc)})

    return Handler


def serve(board: str, host: str = "127.0.0.1", port: int = 8765) -> None:
    token = secrets.token_urlsafe(18)
    server = ThreadingHTTPServer((host, port), make_handler(board, token, threading.Lock()))
    print(f"teamkit ui: http://{host}:{server.server_address[1]}/?token={token}")
    print("Ctrl+C 結束。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
