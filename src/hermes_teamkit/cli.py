from __future__ import annotations

import argparse
import json
import sys
import time

from . import board as board_ops
from . import config, setup


def setup_parser(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="teamkit_command", required=True)

    init = sub.add_parser("init", help="建立看板、profile、SOUL 與 teamkit.yaml(預設只列計畫)")
    init.add_argument("--board", required=True)
    init.add_argument("--preset", choices=sorted(setup.PRESETS), default="dev")
    init.add_argument("--prefix", default="", help="profile 名稱前綴，例如 rea-")
    init.add_argument("--workdir", help="看板預設工作目錄")
    init.add_argument("--force-soul", action="store_true", help="已有內容的 SOUL.md 也覆寫(先備份)")
    init.add_argument("--no-default-home", action="store_true", help="不改預設 home 的 config.yaml")
    init.add_argument("--yes", action="store_true", help="照計畫寫入")

    add = sub.add_parser("add-role", help="加一個角色 profile 並登記到看板(預設只列計畫)")
    add.add_argument("--board", required=True)
    add.add_argument("--name", required=True, help="新 profile 名稱")
    add.add_argument("--like", help="照這個角色的範本產生 SOUL,例如 explorer;省略時開頭要自己寫")
    add.add_argument("--creator", action="store_true", help="允許這個角色開卡")
    add.add_argument("--force-soul", action="store_true", help="已有內容的 SOUL.md 也覆寫(先備份)")
    add.add_argument("--yes", action="store_true", help="照計畫寫入")

    doctor = sub.add_parser("doctor", help="檢查看板與各 profile 的設定")
    doctor.add_argument("--board", required=True)

    status = sub.add_parser("status", help="看板一覽")
    status.add_argument("--board", required=True)
    status.add_argument("--json", action="store_true")

    tick = sub.add_parser("tick", help="看板閒置時開 owner 卡；交給 cron 或 launchd 定時跑")
    tick.add_argument("--board", required=True)


def handle(args: argparse.Namespace) -> int:
    command = args.teamkit_command
    if command == "init":
        return _init(args)
    if command == "add-role":
        try:
            plan = setup.plan_add_role(args.board, args.name, args.like, creator=args.creator,
                                       force_soul=args.force_soul)
        except ValueError as exc:
            print(f"teamkit: {exc}", file=sys.stderr)
            return 2
        if not _run_plan(plan, args.yes):
            return 0
        print(f"\n完成。{args.name} 自己設定 model、fallback_providers 與 .env,再跑 hermes teamkit doctor --board {args.board}。")
        return 0
    if command == "doctor":
        findings = setup.doctor(args.board)
        for f in findings:
            print(f"[{f.level}] {f.message}")
        return 1 if any(f.level == "FAIL" for f in findings) else 0
    if command == "status":
        data = board_ops.status(args.board, config.load(args.board))
        print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else render_status(data))
        return 0
    if command == "tick":
        cfg = config.load(args.board)
        if cfg is None:
            print(f"teamkit: {args.board} 沒有 teamkit.yaml", file=sys.stderr)
            return 1
        print(json.dumps(board_ops.tick(args.board, cfg), ensure_ascii=False))
        return 0
    return 2


def _init(args: argparse.Namespace) -> int:
    plan = setup.plan_init(args.board, args.preset, args.prefix, args.workdir, force_soul=args.force_soul,
                           enable_default=not args.no_default_home)
    if not _run_plan(plan, args.yes):
        return 0
    print(f"\n完成。接著:\n  1. 每個 profile 設定 model、fallback_providers 與 .env\n"
          f"  2. hermes teamkit doctor --board {args.board}\n"
          f"  3. 定時跑 hermes teamkit tick --board {args.board}(例如 crontab: */5 * * * *)\n"
          f"  4. 重啟 gateway 讓 dispatcher 載入 teamkit")
    return 0


def _run_plan(plan: setup.Plan, yes: bool) -> bool:
    for note in plan.notes:
        print(f"說明: {note}")
    if not plan.steps:
        print("已是最新，不用改。")
        return False
    for i, step in enumerate(plan.steps, 1):
        print(f"{i}. {step.describe}")
    if not yes:
        print("\n只列出計畫；確認後加 --yes 執行。改動前會備份成 *.bak-teamkit-<時間>。")
        return False
    for step in plan.steps:
        step.apply()
    return True


def render_status(data: dict) -> str:
    lines = [f"== teamkit status: {data['board']} @ {time.strftime('%Y-%m-%d %H:%M')} =="]
    if not data["configured"]:
        lines.append("  (沒有 teamkit.yaml)")
    else:
        lines.append(f"  owner={data['owner']}  reviewer={data['reviewer']}  可開卡: {', '.join(data['card_creators'])}")
    counts = data["counts"]
    lines.append("  " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())) if counts else "  (沒有卡)")
    for title, key, fmt in (
        ("執行中", "running", "{id} {assignee} {minutes}m {title}"),
        ("被擋住", "blocked", "{id} {assignee} kind={kind} {title}"),
        ("久停在 review(可能要 reassign none 再 reassign 回 reviewer)", "stale_review",
         "{id} {assignee} {minutes}m last={last_event} {title}"),
        ("非授權者開的卡", "foreign_cards", "{id} by={created_by} {title}"),
    ):
        rows = data.get(key) or []
        if rows:
            lines.append(f"[{title}]")
            lines += ["  " + fmt.format(**row) for row in rows]
    tick = data.get("last_tick")
    lines.append("[tick] " + (time.strftime("%Y-%m-%d %H:%M", time.localtime(tick)) if tick else "從未執行"))
    return "\n".join(lines)
