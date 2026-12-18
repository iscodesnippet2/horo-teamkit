from __future__ import annotations

import argparse
import json
import sys
import time

from . import board as board_ops
from . import config, review, setup


def setup_parser(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="teamkit_command", required=True)

    init = sub.add_parser("init", help="建立看板、profile、SOUL 與 teamkit.yaml(預設只列計畫)")
    init.add_argument("--board", required=True)
    init.add_argument("--preset", choices=sorted(setup.PRESETS), default="dev")
    init.add_argument("--prefix", default="", help="profile 名稱前綴，例如 rea-")
    init.add_argument("--workdir", help="看板預設工作目錄")
    init.add_argument("--force-soul", action="store_true", help="已有內容的 SOUL.md 也覆寫(先備份)")
    init.add_argument("--no-default-home", action="store_true", help="不改預設 home 的 config.yaml")
    init.add_argument("--check", action="append", dest="checks", metavar="CMD",
                      help="完成或送審前在卡片工作目錄跑的檢查指令，可重複；沒通過就擋下(閘門)")
    init.add_argument("--spec", action="append", metavar="FILE",
                      help="規格檔(相對 --workdir),可重複；以 `R-編號` 開頭的條目會被版本化，測試要用 `spec: R-n@版本` 綁定")
    init.add_argument("--superpowers", action=argparse.BooleanOptionalAction, default=None,
                      help="啟用改寫自 obra/superpowers 的 skill(預設沿用看板目前的設定，新看板關閉)")
    init.add_argument("--enable-tick", action="store_true",
                      help="把 hermes teamkit tick 排進系統 crontab(先備份),並寫進 owner 的 SOUL.md")
    init.add_argument("--tick-minutes", type=int, default=5, help="--enable-tick 的間隔分鐘(預設 5)")
    init.add_argument("--yes", action="store_true", help="照計畫寫入")

    add = sub.add_parser("add-role", help="加一個角色 profile 並登記到看板(預設只列計畫)")
    add.add_argument("--board", required=True)
    add.add_argument("--name", required=True, help="新 profile 名稱")
    add.add_argument("--like", help="照這個角色的範本產生 SOUL,例如 explorer;省略時開頭要自己寫")
    add.add_argument("--creator", action="store_true", help="允許這個角色開卡")
    add.add_argument("--force-soul", action="store_true", help="已有內容的 SOUL.md 也覆寫(先備份)")
    add.add_argument("--yes", action="store_true", help="照計畫寫入")

    au = sub.add_parser("audit", help="查證已完成的卡(閘門紀錄、重跑檢查)並列出理由伯指標")
    au.add_argument("--board", required=True)
    au.add_argument("--no-rerun", action="store_true", help="只看紀錄，不重跑檢查")
    au.add_argument("--days", type=float, help="只看最近幾天(預設全部)")
    au.add_argument("--json", action="store_true")
    sc = sub.add_parser("spec", help="規格版本：現行條目、測試綁定與舊版本殘留")
    sc.add_argument("action", choices=["status"])
    sc.add_argument("--board", required=True)
    sc.add_argument("--json", action="store_true")
    sp = sub.add_parser("superpowers", help="打開或關掉改寫自 obra/superpowers 的 skill(預設只列計畫)")
    sp.add_argument("state", choices=["on", "off"])
    sp.add_argument("--board", required=True)
    sp.add_argument("--yes", action="store_true", help="照計畫寫入")

    doctor = sub.add_parser("doctor", help="檢查看板與各 profile 的設定")
    doctor.add_argument("--board", required=True)

    status = sub.add_parser("status", help="看板一覽")
    status.add_argument("--board", required=True)
    status.add_argument("--json", action="store_true")

    tick = sub.add_parser("tick", help="看板閒置時開 owner 卡；交給 cron 或 launchd 定時跑")
    tick.add_argument("--board", required=True)

    ch = sub.add_parser("chat", help="幫 owner 建一個對話(webui 側欄看得到):看板事件送進去，你在那裡直接跟 owner 講話")
    ch.add_argument("--board", required=True)
    ch.add_argument("--new", action="store_true", help="另外建一個新對話")
    ch.add_argument("--off", action="store_true", help="不再送事件到對話")

    ui = sub.add_parser("ui", help="本機網頁：團隊總覽、SOUL 編輯、360 回顧")
    ui.add_argument("--board", required=True)
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8765)

    rv = sub.add_parser("review", help="360 回顧")
    rv_sub = rv.add_subparsers(dest="review_command", required=True)
    start = rv_sub.add_parser("start", help="開一輪回顧卡(會用模型跑)")
    start.add_argument("--board", required=True)
    start.add_argument("--peers", type=int, default=3, help="每人最多評幾位合作者")
    show = rv_sub.add_parser("show", help="看一輪回顧的進度、疑點與建議")
    show.add_argument("--board", required=True)
    show.add_argument("--cycle", help="預設最近一輪")
    show.add_argument("--json", action="store_true")
    apply = rv_sub.add_parser("apply", help="套用 leader 對某位成員的 SOUL 建議(先備份)")
    apply.add_argument("--board", required=True)
    apply.add_argument("--cycle", required=True)
    apply.add_argument("--subject", required=True)
    apply.add_argument("--force", action="store_true", help="SOUL 在建議之後被改過也照樣套用")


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
    if command == "spec":
        return _spec(args)
    if command == "audit":
        from . import audit

        try:
            since = time.time() - args.days * 86400 if args.days else 0
            data = audit.audit(args.board, rerun=not args.no_rerun, since=since)
        except ValueError as exc:
            print(f"teamkit: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else audit.render(data))
        return audit.exit_code(data)
    if command == "superpowers":
        try:
            plan = setup.plan_superpowers(args.board, args.state == "on")
        except ValueError as exc:
            print(f"teamkit: {exc}", file=sys.stderr)
            return 2
        if _run_plan(plan, args.yes):
            print("\n完成。正在跑的 worker 不受影響，下一次派工才會載入。")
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
    if command == "chat":
        return _chat(args)
    if command == "ui":
        from . import web

        web.serve(args.board, args.host, args.port)
        return 0
    if command == "review":
        try:
            return _review(args)
        except ValueError as exc:
            print(f"teamkit: {exc}", file=sys.stderr)
            return 2
    return 2


def _chat(args: argparse.Namespace) -> int:
    import hermes_yaml as yaml

    from . import chat

    cfg = config.load(args.board)
    if cfg is None:
        print(f"teamkit: {args.board} 沒有 teamkit.yaml", file=sys.stderr)
        return 1
    raw = yaml.safe_load(config.config_path(args.board).read_text(encoding="utf-8")) or {}
    raw["conversation"] = not args.off
    config.save(args.board, raw)
    if args.off:
        print(f"{args.board} 不再送事件到對話")
        return 0
    state = chat.load_state(args.board)
    try:
        if args.new or state.get("owner") != cfg["owner"]:
            state = {**state, **chat.open_conversation(args.board, cfg)}
        chat.push(args.board, cfg)
    except ValueError as exc:
        print(f"teamkit: {exc}", file=sys.stderr)
        return 2
    print(f"webui 切到 profile {cfg['owner']},釘選的「{args.board} 看板」就是這個對話(session {state['session']}),"
          "直接回話就會接手。")
    print("之後每次 tick 會把 owner 卡、目標卡、驗收卡的完成與需要你決定的事送進這個對話。")
    return 0


def _review(args: argparse.Namespace) -> int:
    if args.review_command == "start":
        cfg = config.load(args.board)
        if cfg is None:
            raise ValueError(f"{args.board} 沒有 teamkit.yaml")
        meta = review.start_cycle(args.board, cfg, peers=args.peers)
        print(f"{meta['cycle']}: 開了 {len(meta['assignments'])} 張評價卡，彙整卡 {meta['synthesis_task']}")
        for a in meta["assignments"]:
            print(f"  {a['task_id']} {a['reviewer']} → {a['subject']} ({a['kind']}{', 同模型' if a['same_model'] else ''})")
        return 0
    if args.review_command == "apply":
        record = review.apply(args.board, args.cycle, args.subject, force=args.force)
        print(f"{record['subject']}/SOUL.md 已套用 {record['cycle']} 的建議(舊版已備份)")
        return 0
    cycle = args.cycle or next((c["cycle"] for c in review.list_cycles(args.board)), None)
    if cycle is None:
        raise ValueError("還沒有回顧")
    view = review.cycle_view(args.board, cycle)
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
        return 0
    done = sum(1 for t in view["tasks"].values() if t["status"] == "done")
    print(f"== {cycle}: {done}/{len(view['tasks'])} 張卡完成 ==")
    for f in view["flags"]:
        print(f"  ⚠ {f['message']}")
    for r in view["reviews"]:
        kinds = [i["kind"] for i in r["items"]]
        print(f"  {r['reviewer']} → {r['subject']}: 優點 {kinds.count('strength')} 問題 {kinds.count('problem')}")
    for p in view["proposals"]:
        state = "已套用" if p.get("applied") else ("SOUL 已被改過" if p.get("stale") else "待決定")
        print(f"\n[建議] {p['subject']}({state})\n{p['rationale']}\n{p['diff']}")
    return 0


def _spec(args: argparse.Namespace) -> int:
    from contextlib import closing

    from . import spec

    cfg = config.load(args.board)
    if not spec.enabled(cfg):
        print(f"teamkit: 看板 {args.board} 沒有設定 spec_files", file=sys.stderr)
        return 2
    changes = spec.sync(args.board, cfg)
    state = spec.load_state(args.board)
    with closing(board_ops.connect(args.board)) as conn:
        found = spec.sweep(args.board, cfg, conn)
    data = {"version": spec.version(state), "rules": {r: v["hash"] for r, v in state["rules"].items()},
            "changed": sorted(state["history"]), "new_changes": changes, "leftovers": found}
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(f"規格版本 {data['version']}:{len(data['rules'])} 條，改過 {len(data['changed'])} 條")
        for line in found:
            print(f"- {line}")
        print("沒有舊版本殘留" if not found else f"共 {len(found)} 處要處理")
    return 1 if found else 0


def _init(args: argparse.Namespace) -> int:
    try:
        plan = setup.plan_init(args.board, args.preset, args.prefix, args.workdir, force_soul=args.force_soul,
                               enable_default=not args.no_default_home, superpowers=args.superpowers,
                               checks=args.checks, spec_files=args.spec,
                               tick_minutes=args.tick_minutes if args.enable_tick else None)
    except ValueError as exc:
        print(f"teamkit: {exc}", file=sys.stderr)
        return 2
    if not _run_plan(plan, args.yes):
        return 0
    tick = (f"  3. tick 已排進系統 crontab(crontab -l 查看)\n" if args.enable_tick else
            f"  3. 定時跑 hermes teamkit tick --board {args.board}(或重跑 init 加 --enable-tick)\n")
    print(f"\n完成。接著:\n  1. 每個 profile 設定 model、fallback_providers 與 .env\n"
          f"  2. hermes teamkit doctor --board {args.board}\n{tick}"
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
        lines.append(f"  成員: {', '.join(data['roles'])}")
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
