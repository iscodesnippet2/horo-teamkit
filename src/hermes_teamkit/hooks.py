from __future__ import annotations

import logging
import os
import re
import shlex
import subprocess
from typing import Any, Optional

from . import board as board_ops
from . import config
from . import checkpoint, gate

log = logging.getLogger(__name__)

GIT_COMMIT = re.compile(r"(?:^|[;&|(]\s*)git\s+(?:-C\s+(\S+)\s+)?(?:-c\s+\S+\s+)*commit\b")
CD_PREFIX = re.compile(r"^\s*cd\s+(\S+)\s*&&")
RULES = {"kanban_create": "開卡權限", "terminal": "受保護分支 commit"}


def _branch(path: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "-C", path, "symbolic-ref", "--quiet", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _commit_dir(command: str, args: dict[str, Any]) -> Optional[str]:
    match = GIT_COMMIT.search(command)
    if not match:
        return None
    if match.group(1):
        return os.path.expanduser(shlex.split(match.group(1))[0])
    cd = CD_PREFIX.match(command)
    if cd:
        return os.path.expanduser(shlex.split(cd.group(1))[0])
    for key in ("workdir", "cwd"):
        if isinstance(args.get(key), str) and args[key]:
            return args[key]
    return os.environ.get("HERMES_KANBAN_WORKSPACE") or os.getcwd()


def decide(tool_name: str, args: dict[str, Any], cfg: dict[str, Any], profile: str) -> Optional[dict[str, Any]]:
    if tool_name == "kanban_request_review":
        reviewer = cfg.get("reviewer")
        if reviewer and not args.get("reviewer") and profile != reviewer:
            return {"action": "modify", "args": {"reviewer": reviewer}}
        return None
    if tool_name == "kanban_create":
        if profile not in config.creators(cfg):
            owner = cfg.get("owner") or "owner"
            return {"action": "block", "message": (
                f"teamkit: 只有 {', '.join(sorted(config.creators(cfg))) or owner} 能開卡。"
                f"把要開的卡寫進完成摘要的 metadata.proposed_cards,由 {owner} 決定。")}
        if cfg.get("require_template"):
            return {"action": "block", "message": "teamkit: 這個看板要求用 teamkit_open_card 開卡(會檢查五段內容)。"}
        return None
    if tool_name == "terminal":
        command = args.get("command")
        if not isinstance(command, str):
            return None
        path = _commit_dir(command, args)
        if path is None:
            return None
        branch = _branch(path)
        if branch and branch in (cfg.get("protected_branches") or []):
            return {"action": "block", "message": (
                f"teamkit: {path} 在受保護分支 {branch},不能直接 commit。"
                "改程式的卡用 worktree 工作，合併由合併卡處理。")}
    return None


def pre_tool_call(tool_name: str = "", args: Optional[dict[str, Any]] = None, session_id: Optional[str] = None,
                  **_: Any) -> Optional[dict[str, Any]]:
    args = args if isinstance(args, dict) else {}
    try:
        board = config.current_board(args)
        cfg = config.load(board)
        if cfg is None:
            return None
        profile = config.current_profile()
        record = gate.evaluate(tool_name, cfg, config.current_task())
        if record:
            from . import review

            review.log_event(board, type=f"gate_{record['result']}", profile=profile, tool=tool_name,
                             task=config.current_task(), **{k: v for k, v in record.items() if k != "result"})
            if record["result"] != "pass":
                text = gate.message(record, cfg.get("owner"))
                count = checkpoint.repeats(board, config.current_task(), record.get("fingerprint", ""))
                if record.get("fingerprint") and checkpoint.limit(cfg) and count >= checkpoint.limit(cfg):
                    text += "\n" + checkpoint.notice(count, record["fingerprint"], cfg.get("owner"))
                return {"action": "block", "message": text}
        key = config.checkpoint_key(session_id)
        if tool_name == "terminal" and key not in (cfg.get("gate_waivers") or []):
            stop = checkpoint.halted(board, cfg, key)
            if stop:
                return {"action": "block", "message": stop}
        directive = decide(tool_name, args, cfg, profile)
        if directive and directive.get("action") == "block":
            from . import review

            review.log_event(board, type="hook_block", profile=profile, rule=RULES.get(tool_name, tool_name),
                             task=config.current_task())
        return directive
    except Exception as exc:
        log.warning("teamkit pre_tool_call failed: %s", exc)
        return None


def on_task_blocked(task_id: str = "", board: Optional[str] = None, run_id: Optional[int] = None,
                    reason: Optional[str] = None, **_: Any) -> None:
    try:
        cfg = config.load(board)
        if cfg is None or not task_id:
            return
        board_ops.escalate_block(board, task_id, run_id, reason, cfg)
    except Exception as exc:
        log.warning("teamkit escalation for %s failed: %s", task_id, exc)
