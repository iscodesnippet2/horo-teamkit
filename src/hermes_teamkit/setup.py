from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Optional

import hermes_yaml as yaml

from . import board as board_ops
from . import config

PLUGIN = "teamkit"
HOST = "horo-next"
HOST_SERIES = "0.23."


def host_version() -> Optional[str]:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(HOST)
    except PackageNotFoundError:
        return None


def host_problem() -> Optional[str]:
    found = host_version()
    if found is None:
        return f"找不到 {HOST} 套件的版本資訊；teamkit 只在 {HOST} {HOST_SERIES}x 上測過"
    if not found.startswith(HOST_SERIES):
        return f"{HOST} 是 {found};teamkit 只在 {HOST_SERIES}x 上測過"
    return None

PRESETS: dict[str, dict[str, Any]] = {
    "dev": {"owner": "orchestrator", "reviewer": "reviewer",
            "roles": ["orchestrator", "architect", "developer", "reviewer", "qa", "ops"], "research": False,
            "merge": True},
    "research": {"owner": "pi", "reviewer": "critic",
                 "roles": ["pi", "analyst", "engineer", "explorer", "critic", "replicator"], "research": True,
                 "merge": True},
    "trio": {"owner": "planner", "reviewer": "verifier", "roles": ["planner", "coder", "verifier"], "research": False,
             "merge": False},
}

PROFILE_SETTINGS: tuple[tuple[tuple[str, ...], Any], ...] = (
    (("agent", "max_turns"), 250),
    (("approvals", "single_query_mode"), "deny"),
    (("memory", "memory_enabled"), True),
    (("memory", "user_profile_enabled"), False),
)


def _template(*parts: str) -> str:
    return resources.files("hermes_teamkit").joinpath("templates", *parts).read_text(encoding="utf-8")


PLACEHOLDER = "TODO:"
MERGE_RULE = "改程式的卡用 `workspace=worktree`,後面串一張合併卡，需要這個改動的後續卡串在合併卡後。"
DIR_RULE = "改程式的卡用 `workspace=dir:<看板工作目錄>`,同一個目錄的卡依序串起來，不平行。"


SUPERPOWERS_SKILLS = ("verify-before-done", "card-plans")
SUPERPOWERS_LINES = {
    "owner": "拆卡前載入 `teamkit:card-plans`,照它把計畫寫進卡片；回報完成前載入 `teamkit:verify-before-done`。",
    "reviewer": "給出通過或退件前載入 `teamkit:verify-before-done`,在受審的 commit 上自己重跑。",
    "worker": "送審或完成前載入 `teamkit:verify-before-done`。",
}


def role_kind(role: Optional[str], owner: Optional[str], reviewer: Optional[str]) -> str:
    if role is not None and role == owner:
        return "owner"
    if role is not None and role == reviewer:
        return "reviewer"
    return "worker"


def with_superpowers(soul: str, kind: str, on: bool) -> str:
    block = f"## 方法\n\n{SUPERPOWERS_LINES[kind]}\n"
    body = soul.replace("\n\n" + block, "\n").replace(block, "")
    return body.rstrip() + "\n\n" + block if on else body


TICK_HEAD = "## 排程\n"


def tick_marker(board: str) -> str:
    return f"# horo-teamkit tick: {board}"


def hermes_bin() -> str:
    import sys

    found = shutil.which("hermes")
    if found:
        return found
    if Path(sys.argv[0]).name == "hermes":
        return str(Path(sys.argv[0]).resolve())
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    for candidate in (Path.home() / ".local/bin/hermes", home / "hermes-agent/.hermes/bin/hermes"):
        if os.access(candidate, os.X_OK):
            return str(candidate)
    raise ValueError("找不到 hermes 執行檔；把它加進 PATH 再跑")


def tick_line(board: str, minutes: int, owner: str) -> str:
    import shlex

    from hermes_cli.profiles import get_profile_dir

    log = config.board_path(board) / "teamkit-tick.log"
    return (f"*/{minutes} * * * * HERMES_HOME={shlex.quote(str(get_profile_dir('default')))} "
            f"{shlex.quote(hermes_bin())} --profile {shlex.quote(owner)} teamkit tick --board {shlex.quote(board)} "
            f">> {shlex.quote(str(log))} 2>&1")


def read_crontab() -> str:
    import subprocess

    out = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else ""


def write_crontab(text: str) -> None:
    import subprocess

    subprocess.run(["crontab", "-"], input=text, text=True, check=True)


def with_tick(crontab: str, board: str, line: str) -> str:
    marker, kept, skip = tick_marker(board), [], False
    for row in crontab.splitlines():
        if skip:
            skip = False
            continue
        if row.strip() == marker:
            skip = True
            continue
        kept.append(row)
    return "\n".join(kept + [marker, line]) + "\n"


def tick_block(board: str, minutes: int, line: str) -> str:
    log = config.board_path(board) / "teamkit-tick.log"
    return (f"{TICK_HEAD}\n系統 crontab 每 {minutes} 分鐘跑一次 teamkit tick(`crontab -l` 裡 `{tick_marker(board)}` 的下一行):\n\n"
            f"```\n{line}\n```\n\n輸出寫到 `{log}`。閒置、停住、崩潰與規格殘留的 owner 卡都靠它開；"
            "沒收到預期的 owner 卡時先看這個 log。排程的增刪改是設定變更，由指示者決定。\n")


def with_tick_block(soul: str, block: str) -> str:
    head, sep, tail = soul.partition(TICK_HEAD)
    if sep:
        nxt = tail.find("\n## ")
        soul = head.rstrip() + ("\n\n" + tail[nxt + 1:] if nxt >= 0 else "")
    return soul.rstrip() + "\n\n" + block


def render_soul(preset: str, role: Optional[str], name: str, board: str, owner: str, creators: list[str],
                superpowers: bool = False) -> str:
    spec = PRESETS[preset]
    research = spec["research"]
    fields = {"name": name, "board": board, "owner": owner, "creators": "、".join(f"`{c}`" for c in creators),
              "workspace_rule": MERGE_RULE if spec.get("merge") else DIR_RULE}
    kind = role_kind(role, spec["owner"], spec["reviewer"])
    if role == spec["owner"]:
        text = _template("owner.md").format(**fields)
        if research:
            extra = _template("research", "pi-extra.md")
            head, sep, tail = text.partition("\n## 界線")
            text = head.rstrip() + "\n" + extra + "\n" + sep.lstrip("\n") + tail if sep else text + extra
        return with_superpowers(text, kind, superpowers)
    head = (_template(preset, f"{role}.md") if role else _template("custom.md")).format(**fields).rstrip()
    shared = _template("shared.md").format(
        **fields,
        verdicts="SUPPORTED、REFUTED、INCONCLUSIVE 或 ISSUES" if research else "PASS 或 ISSUES",
        extra_metadata="、`ledger_ids`、`foundation_version`" if research else "",
        memory_extra="不記探索的發現或結論，那些寫進帳本。" if research else "",
    )
    return with_superpowers(head + "\n\n" + shared, kind, superpowers)


def _get(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _set(data: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    for key in path[:-1]:
        nxt = data.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            data[key] = nxt
        data = nxt
    data[path[-1]] = value


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def backup(path: Path, stamp: str) -> Optional[Path]:
    if not path.exists():
        return None
    target = path.with_name(f"{path.name}.bak-teamkit-{stamp}")
    shutil.copy2(path, target)
    return target


def plugin_enabled(cfg: dict[str, Any]) -> bool:
    enabled = _get(cfg, ("plugins", "enabled")) or []
    disabled = _get(cfg, ("plugins", "disabled")) or []
    return PLUGIN in enabled and PLUGIN not in disabled


def config_changes(cfg: dict[str, Any], *, profile_settings: bool, default_home: bool,
                   workdir: Optional[str] = None) -> list[tuple[tuple[str, ...], Any]]:
    changes: list[tuple[tuple[str, ...], Any]] = []
    if profile_settings:
        changes += [(path, value) for path, value in PROFILE_SETTINGS if _get(cfg, path) != value]
    if workdir and _get(cfg, ("terminal", "cwd")) != workdir:
        changes.append((("terminal", "cwd"), workdir))
    if not plugin_enabled(cfg):
        enabled = [p for p in (_get(cfg, ("plugins", "enabled")) or []) if p != PLUGIN] + [PLUGIN]
        changes.append((("plugins", "enabled"), enabled))
        if PLUGIN in (_get(cfg, ("plugins", "disabled")) or []):
            changes.append((("plugins", "disabled"), [p for p in _get(cfg, ("plugins", "disabled")) if p != PLUGIN]))
    if default_home and _get(cfg, ("kanban", "auto_decompose")) is not False:
        changes.append((("kanban", "auto_decompose"), False))
    return changes


@dataclass
class Step:
    describe: str
    apply: Callable[[], Any]


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add(self, describe: str, apply: Callable[[], Any]) -> None:
        self.steps.append(Step(describe, apply))


def board_workdir(board: str) -> Optional[str]:
    from hermes_cli.kanban_db import read_board_metadata

    return read_board_metadata(board).get("default_workdir") or None


def gate_base(workdir: str) -> Optional[str]:
    import subprocess

    out = subprocess.run(["git", "-C", workdir, "rev-parse", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() or None if out.returncode == 0 else None


def plan_init(board: str, preset: str, prefix: str, workdir: Optional[str], *, force_soul: bool = False,
              enable_default: bool = True, superpowers: Optional[bool] = None,
              checks: Optional[list[str]] = None, spec_files: Optional[list[str]] = None,
              tick_minutes: Optional[int] = None) -> Plan:
    from hermes_cli.kanban_db import board_exists
    from hermes_cli.profiles import get_profile_dir, profile_exists

    spec = PRESETS[preset]
    names = {role: f"{prefix}{role}" for role in spec["roles"]}
    owner, reviewer = names[spec["owner"]], names[spec["reviewer"]]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    plan = Plan()
    current_cfg = config.load(board) if board_exists(board) else None
    if superpowers is None:
        superpowers = bool((current_cfg or {}).get("superpowers"))

    workdir = str(Path(workdir).expanduser().resolve()) if workdir else None
    if not board_exists(board):
        def make_board() -> None:
            from hermes_cli.kanban_db_boards import create_board

            create_board(board, default_workdir=workdir)
        plan.add(f"建立看板 {board}" + (f"(default_workdir={workdir})" if workdir else ""), make_board)
    else:
        current_workdir = board_workdir(board)
        if workdir and workdir != current_workdir:
            def set_workdir() -> None:
                from hermes_cli.kanban_db_boards import write_board_metadata

                write_board_metadata(board, default_workdir=workdir)
            plan.add(f"看板 {board} 的 default_workdir: {current_workdir or '(未設)'} → {workdir}", set_workdir)
        workdir = workdir or current_workdir

    block = None
    if tick_minutes is not None:
        if not 1 <= tick_minutes <= 59:
            raise ValueError("--tick-minutes 要在 1 到 59 之間")
        line = tick_line(board, tick_minutes, owner)
        block = tick_block(board, tick_minutes, line)
        crontab = read_crontab()
        if with_tick(crontab, board, line) != crontab:
            def install_tick() -> None:
                current = read_crontab()
                if current:
                    saved = config.board_path(board) / f"crontab.bak-{stamp}"
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_text(current, encoding="utf-8")
                write_crontab(with_tick(current, board, line))
            plan.add(f"在系統 crontab 加入每 {tick_minutes} 分鐘的 teamkit tick(先備份現有 crontab)", install_tick)

    for role, name in names.items():
        if not profile_exists(name):
            def make_profile(name: str = name) -> None:
                from hermes_cli.profiles import create_profile, seed_profile_skills

                seed_profile_skills(create_profile(name, no_alias=True), quiet=True)
            plan.add(f"建立 profile {name}", make_profile)
        pdir = get_profile_dir(name)
        soul_path = pdir / "SOUL.md"
        soul = render_soul(preset, role, name, board, owner, [owner], superpowers)
        current = soul_path.read_text(encoding="utf-8") if soul_path.is_file() else ""
        kept = current
        if block and name == owner:
            soul = with_tick_block(soul, block)
            if current.strip():
                kept = with_tick_block(current, block)
        if current.strip() != soul.strip() and (not current.strip() or force_soul):
            def write_soul(path: Path = soul_path, text: str = soul) -> None:
                path.parent.mkdir(parents=True, exist_ok=True)
                backup(path, stamp)
                path.write_text(text, encoding="utf-8")
            plan.add(f"寫入 {name}/SOUL.md" + ("(覆寫，先備份)" if current.strip() else ""), write_soul)
        else:
            if kept.strip() != current.strip():
                def write_block(path: Path = soul_path, text: str = kept) -> None:
                    backup(path, stamp)
                    path.write_text(text, encoding="utf-8")
                plan.add(f"更新 {name}/SOUL.md 的「## 排程」段(先備份)", write_block)
            if kept.strip() != soul.strip():
                plan.notes.append(f"保留 {name}/SOUL.md:和目前的範本不同，要覆寫加 --force-soul")
        changes = config_changes(read_yaml(pdir / "config.yaml"), profile_settings=True, default_home=False,
                                 workdir=workdir)
        if changes or not profile_exists(name):
            plan.add(f"更新 {name}/config.yaml: " + ", ".join(".".join(p) for p, _ in
                                                              (changes or list(PROFILE_SETTINGS))),
                     _config_writer(name, stamp, profile_settings=True, default_home=False, workdir=workdir))

    if enable_default:
        changes = config_changes(read_yaml(get_profile_dir("default") / "config.yaml"),
                                 profile_settings=False, default_home=True)
        if changes:
            plan.add("更新預設 home 的 config.yaml(dispatcher 要載入 teamkit): " +
                     ", ".join(".".join(p) for p, _ in changes),
                     _config_writer("default", stamp, profile_settings=False, default_home=True))

    roles = list((current_cfg or {}).get("roles") or [])
    roles += [n for n in names.values() if n not in roles]
    desired = {**config.DEFAULTS, **(current_cfg or {}), "preset": preset, "roles": roles,
               "owner": owner, "reviewer": reviewer, "research": spec["research"], "superpowers": superpowers}
    desired["card_creators"] = sorted(set(desired.get("card_creators") or []) | {owner})
    if checks is not None:
        desired["checks"] = list(checks)
        if workdir and not desired.get("gate_base"):
            desired["gate_base"] = gate_base(workdir)
    if spec_files:
        desired["spec_files"] = list(spec_files)
        if workdir:
            desired["spec_root"] = workdir
    if tick_minutes is not None:
        desired["tick_minutes"] = tick_minutes
    if current_cfg is None:
        desired["conversation"] = True
    if current_cfg is not None and bool(current_cfg.get("superpowers")) != superpowers:
        plan.notes.append(f"已有內容的 SOUL.md 不會改；用 hermes teamkit superpowers {'on' if superpowers else 'off'} "
                          f"--board {board} 加上或拿掉「## 方法」段")
    if current_cfg != desired:
        plan.add(f"寫入 {board}/teamkit.yaml(owner={owner}, reviewer={reviewer})", lambda: config.save(board, desired))
    return plan


def plan_add_role(board: str, name: str, like: Optional[str] = None, *, creator: bool = False,
                  force_soul: bool = False) -> Plan:
    from hermes_cli.profiles import get_profile_dir, profile_exists

    cfg = config.load(board)
    if cfg is None:
        raise ValueError(f"看板 {board} 沒有 teamkit.yaml;先跑 hermes teamkit init")
    spec = PRESETS[cfg["preset"]]
    if like is not None:
        if like == spec["owner"]:
            raise ValueError(f"一個看板只有一個 owner;--like 不能是 {like}")
        if like not in spec["roles"]:
            choices = ", ".join(r for r in spec["roles"] if r != spec["owner"])
            raise ValueError(f"preset {cfg['preset']} 沒有角色 {like};可用: {choices}")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    creators = sorted(config.creators(cfg) | ({name} if creator else set()))
    plan = Plan()
    if not profile_exists(name):
        def make_profile() -> None:
            from hermes_cli.profiles import create_profile, seed_profile_skills

            seed_profile_skills(create_profile(name, no_alias=True), quiet=True)
        plan.add(f"建立 profile {name}", make_profile)
    soul_path = get_profile_dir(name) / "SOUL.md"
    soul = render_soul(cfg["preset"], like, name, board, cfg["owner"], creators, bool(cfg.get("superpowers")))
    current = soul_path.read_text(encoding="utf-8") if soul_path.is_file() else ""
    exists = profile_exists(name) and bool(current.strip())
    if current.strip() != soul.strip() and (not exists or force_soul):
        def write_soul() -> None:
            soul_path.parent.mkdir(parents=True, exist_ok=True)
            backup(soul_path, stamp)
            soul_path.write_text(soul, encoding="utf-8")
        source = f"照 {like} 的範本" if like else "只有共用區塊，開頭要自己填"
        plan.add(f"寫入 {name}/SOUL.md({source})", write_soul)
    elif current.strip() != soul.strip():
        plan.notes.append(f"保留 {name}/SOUL.md:和範本不同，要覆寫加 --force-soul")
    workdir = board_workdir(board)
    changes = config_changes(read_yaml(get_profile_dir(name) / "config.yaml"), profile_settings=True, default_home=False,
                             workdir=workdir)
    if changes or not profile_exists(name):
        plan.add(f"更新 {name}/config.yaml: " + ", ".join(".".join(p) for p, _ in (changes or list(PROFILE_SETTINGS))),
                 _config_writer(name, stamp, profile_settings=True, default_home=False, workdir=workdir))
    desired = {**cfg, "roles": list(cfg["roles"]) + ([name] if name not in cfg["roles"] else [])}
    if creator:
        desired["card_creators"] = sorted(set(cfg.get("card_creators") or []) | {name})
    if desired != cfg:
        plan.add(f"登記到 {board}/teamkit.yaml" + ("(可開卡)" if creator else ""), lambda: config.save(board, desired))
    return plan


def plan_superpowers(board: str, on: bool) -> Plan:
    from hermes_cli.profiles import get_profile_dir

    cfg = config.load(board)
    if cfg is None:
        raise ValueError(f"看板 {board} 沒有 teamkit.yaml;先跑 hermes teamkit init")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    plan = Plan()
    for name in cfg["roles"]:
        path = get_profile_dir(name) / "SOUL.md"
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if not current.strip():
            plan.notes.append(f"{name}/SOUL.md 是空的，略過")
            continue
        kind = role_kind(name, cfg["owner"], cfg["reviewer"])
        text = with_superpowers(current, kind, on)
        if text == current:
            if not on and SUPERPOWERS_LINES[kind] in current:
                plan.notes.append(f"{name}/SOUL.md 的「## 方法」段被改過，要自己拿掉")
            continue
        def write(path: Path = path, text: str = text) -> None:
            backup(path, stamp)
            path.write_text(text, encoding="utf-8")
        plan.add(f"{'加上' if on else '拿掉'} {name}/SOUL.md 的「## 方法」段(先備份)", write)
    if bool(cfg.get("superpowers")) != on:
        plan.add(f"{board}/teamkit.yaml: superpowers={str(on).lower()}",
                 lambda: config.save(board, {**cfg, "superpowers": on}))
    return plan


def _config_writer(name: str, stamp: str, *, profile_settings: bool, default_home: bool,
                   workdir: Optional[str] = None) -> Callable[[], None]:
    def write() -> None:
        from hermes_cli.profiles import get_profile_dir

        path = get_profile_dir(name) / "config.yaml"
        data = read_yaml(path)
        changes = config_changes(data, profile_settings=profile_settings, default_home=default_home, workdir=workdir)
        if not changes:
            return
        backup(path, stamp)
        if "_config_version" not in data:
            from hermes_cli.config import DEFAULT_CONFIG

            data["_config_version"] = DEFAULT_CONFIG["_config_version"]
        for key, value in changes:
            _set(data, key, value)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return write


@dataclass
class Finding:
    level: str
    message: str


def doctor(board: str, now: Optional[float] = None) -> list[Finding]:
    from hermes_cli.kanban_db import board_exists
    from hermes_cli.profiles import get_profile_dir, profile_exists

    now = time.time() if now is None else now
    out: list[Finding] = []
    if not board_exists(board):
        return [Finding("FAIL", f"看板 {board} 不存在；先跑 hermes teamkit init")]
    cfg = config.load(board)
    if cfg is None:
        return [Finding("FAIL", f"{config.config_path(board)} 不存在；先跑 hermes teamkit init")]
    out.append(Finding("OK", f"teamkit.yaml: owner={cfg['owner']} reviewer={cfg['reviewer']} preset={cfg['preset']}"
                             f" superpowers={'on' if cfg.get('superpowers') else 'off'}"))
    problem = host_problem()
    out.append(Finding("WARN", problem) if problem else Finding("OK", f"{HOST} {host_version()}"))
    for name in cfg["roles"]:
        if not profile_exists(name):
            out.append(Finding("FAIL", f"{name}: profile 不存在"))
            continue
        pdir = get_profile_dir(name)
        pcfg = read_yaml(pdir / "config.yaml")
        soul = (pdir / "SOUL.md").read_text(encoding="utf-8") if (pdir / "SOUL.md").is_file() else ""
        problems = []
        if not soul.strip():
            problems.append("SOUL.md 是空的")
        elif PLACEHOLDER in soul:
            problems.append("SOUL.md 開頭還是 TODO,要寫這個角色的職責")
        method = SUPERPOWERS_LINES[role_kind(name, cfg["owner"], cfg["reviewer"])] in soul
        if cfg.get("superpowers") and soul.strip() and not method:
            problems.append(f"superpowers 已啟用但 SOUL.md 沒有「## 方法」段(hermes teamkit superpowers on --board {board})")
        elif not cfg.get("superpowers") and method:
            problems.append(f"superpowers 已關閉但 SOUL.md 還叫它載入那些 skill(hermes teamkit superpowers off --board {board})")
        if not plugin_enabled(pcfg):
            problems.append("沒有啟用 teamkit plugin")
        for path, value in PROFILE_SETTINGS:
            if _get(pcfg, path) != value:
                problems.append(f"{'.'.join(path)}={_get(pcfg, path)!r}(建議 {value!r})")
        if not _get(pcfg, ("model", "default")):
            problems.append("沒有設定 model.default")
        if not _get(pcfg, ("fallback_providers",)):
            problems.append("沒有 fallback_providers")
        if not (pdir / ".env").is_file():
            problems.append("沒有 .env(profile 不讀預設 home 的 .env)")
        workdir = board_workdir(board)
        if workdir and _get(pcfg, ("terminal", "cwd")) != workdir:
            problems.append(f"terminal.cwd={_get(pcfg, ('terminal', 'cwd'))!r}(看板工作目錄是 {workdir!r})")
        level = "FAIL" if any("plugin" in p or "SOUL" in p for p in problems) else ("WARN" if problems else "OK")
        out.append(Finding(level, f"{name}: " + ("; ".join(problems) if problems else "設定齊全")))
    dcfg = read_yaml(get_profile_dir("default") / "config.yaml")
    if not plugin_enabled(dcfg):
        out.append(Finding("FAIL", "預設 home 沒有啟用 teamkit:dispatcher 端的 block 不會升級給 owner"))
    if _get(dcfg, ("kanban", "auto_decompose")) is not False:
        out.append(Finding("WARN", "kanban.auto_decompose 沒關：重複 block 的卡可能被自動拆給任何 profile"))
    if cfg.get("tick_minutes") and tick_marker(board) not in read_crontab().splitlines():
        out.append(Finding("WARN", f"teamkit.yaml 設了 tick_minutes,但系統 crontab 沒有 `{tick_marker(board)}`;"
                                   f"重跑 init --enable-tick 補上"))
    last = board_ops.last_tick(board)
    if last is None:
        out.append(Finding("WARN", f"還沒跑過 hermes teamkit tick --board {board}:閒置不會叫醒 owner"))
    elif now - last > 2 * cfg["idle_seconds"]:
        out.append(Finding("WARN", f"上次 tick 是 {int((now - last) / 60)} 分鐘前，排程可能停了"))
    return out
