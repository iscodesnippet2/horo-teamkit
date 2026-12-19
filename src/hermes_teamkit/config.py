from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import hermes_yaml as yaml

CREATED_BY = "teamkit"
CONFIG_NAME = "teamkit.yaml"

DEFAULTS: dict[str, Any] = {
    "preset": "dev",
    "roles": [],
    "owner": None,
    "reviewer": None,
    "card_creators": [],
    "require_template": False,
    "protected_branches": ["main", "master"],
    "idle_seconds": 1200,
    "stall_seconds": 900,
    "tick_minutes": None,
    "max_runtime_seconds": 5400,
    "research": False,
    "superpowers": False,
    "checks": [],
    "gate_base": None,
    "gate_timeout": 600,
    "gate_waivers": [],
    "checkpoint_repeats": 3,
    "spec_files": [],
    "spec_root": None,
    "spec_tests": ["*test_*.py", "*_test.py"],
    "spec_context_bytes": 4000,
    "conversation": False,
    "progress_minutes": 60,
}


def board_path(board: str) -> Path:
    from hermes_cli.kanban_db import board_dir

    return board_dir(board)


def config_path(board: str) -> Path:
    return board_path(board) / CONFIG_NAME


def load(board: Optional[str]) -> Optional[dict[str, Any]]:
    if not board:
        return None
    path = config_path(board)
    if not path.is_file():
        return None
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        return None
    return {**DEFAULTS, **raw}


def save(board: str, data: dict[str, Any]) -> Path:
    path = config_path(board)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def creators(cfg: dict[str, Any]) -> set[str]:
    names = set(cfg.get("card_creators") or [])
    if cfg.get("owner"):
        names.add(cfg["owner"])
    return names


def current_profile() -> str:
    from hermes_cli.profiles import get_active_profile_name

    try:
        return get_active_profile_name()
    except Exception:
        return "default"


def profile_board(profile: Optional[str] = None) -> Optional[str]:
    try:
        from hermes_cli.kanban_db_boards import list_boards
    except Exception:
        return None
    profile = profile or current_profile()
    found = []
    for meta in list_boards(include_archived=False):
        cfg = load(meta.get("slug"))
        if cfg and profile in (cfg.get("roles") or []):
            found.append(meta["slug"])
    return found[0] if len(found) == 1 else None


def current_board(args: Optional[dict[str, Any]] = None) -> Optional[str]:
    if args and isinstance(args.get("board"), str) and args["board"].strip():
        return args["board"].strip()
    owned = profile_board()
    if owned:
        return owned
    try:
        from hermes_cli.kanban_db import get_current_board

        return get_current_board() or None
    except Exception:
        return None


def workspace(board: Optional[str] = None) -> str:
    if os.environ.get("HERMES_KANBAN_WORKSPACE"):
        return os.environ["HERMES_KANBAN_WORKSPACE"]
    if board:
        try:
            from hermes_cli.kanban_db import read_board_metadata

            workdir = read_board_metadata(board).get("default_workdir")
            if workdir and Path(workdir).is_dir():
                return str(workdir)
        except Exception:
            pass
    return os.getcwd()


def current_task() -> Optional[str]:
    return os.environ.get("HERMES_KANBAN_TASK") or None


def session_config(args: Optional[dict[str, Any]] = None) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    board = current_board(args)
    cfg = load(board)
    if cfg is None or (current_profile() not in (cfg.get("roles") or []) and not current_task()):
        return board, None
    return board, cfg


def checkpoint_key(session_id: Optional[str] = None) -> str:
    return current_task() or (f"session:{session_id}" if session_id else f"pid:{os.getpid()}")
