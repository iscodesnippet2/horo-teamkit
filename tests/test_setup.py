import itertools

import pytest
import hermes_yaml as yaml

from hermes_teamkit import config, setup

_n = itertools.count()


@pytest.mark.parametrize("preset", sorted(setup.PRESETS))
def test_every_role_renders(preset):
    spec = setup.PRESETS[preset]
    for role in spec["roles"]:
        text = setup.render_soul(preset, role, f"x-{role}", "brd", "x-owner", ["x-owner"])
        assert f"x-{role}" in text and "{" not in text
        assert "## 記憶" in text
    owner = setup.render_soul(preset, spec["owner"], "x-owner", "brd", "x-owner", ["x-owner"])
    assert ("## 路徑與關卡" in owner) == spec["research"]
    assert owner.index("## 界線") > owner.index("## 推進與例外")
    assert "不跑測試" not in owner and "重跑" in owner


def test_init_applies_then_is_idempotent():
    from hermes_cli.profiles import get_profile_dir

    slug, prefix = f"init{next(_n)}", f"i{next(_n)}-"
    plan = setup.plan_init(slug, "dev", prefix, None)
    for step in plan.steps:
        step.apply()
    assert setup.plan_init(slug, "dev", prefix, None).steps == []
    cfg = config.load(slug)
    assert cfg["owner"] == f"{prefix}orchestrator" and cfg["reviewer"] == f"{prefix}reviewer"
    pcfg = yaml.safe_load((get_profile_dir(f"{prefix}developer") / "config.yaml").read_text())
    assert pcfg["agent"]["max_turns"] == 250 and "teamkit" in pcfg["plugins"]["enabled"]
    assert pcfg["_config_version"] >= 12
    assert (get_profile_dir(f"{prefix}reviewer") / "skills" / "devops" / "sdlc-review" / "SKILL.md").is_file()
    dcfg = yaml.safe_load((get_profile_dir("default") / "config.yaml").read_text())
    assert dcfg["kanban"]["auto_decompose"] is False


def test_existing_soul_kept_unless_forced():
    from hermes_cli.profiles import get_profile_dir

    slug, prefix = f"init{next(_n)}", f"k{next(_n)}-"
    for step in setup.plan_init(slug, "dev", prefix, None).steps:
        step.apply()
    soul = get_profile_dir(f"{prefix}qa") / "SOUL.md"
    soul.write_text("hand written")
    kept = setup.plan_init(slug, "dev", prefix, None)
    for step in kept.steps:
        step.apply()
    assert soul.read_text() == "hand written"
    for step in setup.plan_init(slug, "dev", prefix, None, force_soul=True).steps:
        step.apply()
    assert soul.read_text() != "hand written"
    assert list(soul.parent.glob("SOUL.md.bak-teamkit-*"))


def _apply(plan):
    for step in plan.steps:
        step.apply()


def test_add_role_like_existing_role_survives_reinit():
    from hermes_cli.profiles import get_profile_dir

    slug, prefix = f"init{next(_n)}", f"a{next(_n)}-"
    _apply(setup.plan_init(slug, "research", prefix, None))
    extra = f"{prefix}explorer-b"
    _apply(setup.plan_add_role(slug, extra, "explorer"))
    soul = (get_profile_dir(extra) / "SOUL.md").read_text()
    assert soul.startswith(f"你是 {extra}。執行一條路徑")
    pcfg = yaml.safe_load((get_profile_dir(extra) / "config.yaml").read_text())
    assert "teamkit" in pcfg["plugins"]["enabled"]
    assert extra in config.load(slug)["roles"]
    assert setup.plan_add_role(slug, extra, "explorer").steps == []
    _apply(setup.plan_init(slug, "research", prefix, None))
    assert extra in config.load(slug)["roles"]
    assert not any(f.level == "FAIL" for f in setup.doctor(slug))


def test_add_custom_role_needs_its_own_head():
    slug, prefix = f"init{next(_n)}", f"c{next(_n)}-"
    _apply(setup.plan_init(slug, "dev", prefix, None))
    name = f"{prefix}writer"
    _apply(setup.plan_add_role(slug, name, creator=True))
    assert name in config.load(slug)["card_creators"]
    assert any(f.level == "FAIL" and "TODO" in f.message for f in setup.doctor(slug))


def test_add_role_rejects_owner_and_unknown_templates():
    slug, prefix = f"init{next(_n)}", f"r{next(_n)}-"
    _apply(setup.plan_init(slug, "dev", prefix, None))
    with pytest.raises(ValueError):
        setup.plan_add_role(slug, f"{prefix}x", "orchestrator")
    with pytest.raises(ValueError):
        setup.plan_add_role(slug, f"{prefix}x", "explorer")
    with pytest.raises(ValueError):
        setup.plan_add_role("no-such-board", f"{prefix}x", "qa")


def test_doctor_fails_when_plugin_disabled():
    from hermes_cli.profiles import get_profile_dir

    slug, prefix = f"init{next(_n)}", f"d{next(_n)}-"
    for step in setup.plan_init(slug, "research", prefix, None).steps:
        step.apply()
    path = get_profile_dir(f"{prefix}explorer") / "config.yaml"
    data = yaml.safe_load(path.read_text())
    data["plugins"]["enabled"] = []
    path.write_text(yaml.safe_dump(data))
    findings = setup.doctor(slug)
    assert any(f.level == "FAIL" and f"{prefix}explorer" in f.message for f in findings)


def test_host_version_check(monkeypatch):
    monkeypatch.setattr(setup, "host_version", lambda: "0.23.0")
    assert setup.host_problem() is None
    monkeypatch.setattr(setup, "host_version", lambda: "0.24.1")
    assert "0.24.1" in setup.host_problem()
    monkeypatch.setattr(setup, "host_version", lambda: None)
    assert "找不到" in setup.host_problem()


def test_superpowers_off_by_default_and_toggles():
    from hermes_cli.profiles import get_profile_dir

    slug, prefix = f"init{next(_n)}", f"s{next(_n)}-"
    for step in setup.plan_init(slug, "trio", prefix, None).steps:
        step.apply()
    souls = {r: get_profile_dir(f"{prefix}{r}") / "SOUL.md" for r in ("planner", "coder", "verifier")}
    plain = {r: p.read_text() for r, p in souls.items()}
    assert config.load(slug)["superpowers"] is False
    assert not any("## 方法" in t for t in plain.values())

    for step in setup.plan_superpowers(slug, True).steps:
        step.apply()
    assert config.load(slug)["superpowers"] is True
    assert "teamkit:card-plans" in souls["planner"].read_text()
    assert "在受審的 commit 上自己重跑" in souls["verifier"].read_text()
    assert "送審或完成前" in souls["coder"].read_text()
    assert setup.plan_superpowers(slug, True).steps == []
    assert setup.plan_init(slug, "trio", prefix, None).steps == []
    assert not [f for f in setup.doctor(slug) if "superpowers" in f.message and f.level != "OK"]

    for step in setup.plan_superpowers(slug, False).steps:
        step.apply()
    assert {r: p.read_text() for r, p in souls.items()} == plain
    assert config.load(slug)["superpowers"] is False


def test_superpowers_at_init_matches_toggle():
    soul = setup.render_soul("trio", "coder", "x-coder", "brd", "x-planner", ["x-planner"], superpowers=True)
    plain = setup.render_soul("trio", "coder", "x-coder", "brd", "x-planner", ["x-planner"])
    assert soul == setup.with_superpowers(plain, "worker", True)
    assert setup.with_superpowers(soul, "worker", False) == plain


def test_superpowers_skills_register_only_when_on(board, cfg, as_profile, monkeypatch):
    import hermes_teamkit

    class Ctx:
        def __init__(self):
            self.skills = []

        def __getattr__(self, name):
            return lambda *a, **k: self.skills.append(a[0]) if name == "register_skill" else None

    monkeypatch.setenv("HERMES_KANBAN_BOARD", board)
    as_profile("t-worker")
    ctx = Ctx()
    hermes_teamkit.register(ctx)
    assert "verify-before-done" not in ctx.skills

    config.save(board, {**cfg, "superpowers": True})
    ctx = Ctx()
    hermes_teamkit.register(ctx)
    assert {"verify-before-done", "card-plans"} <= set(ctx.skills)

    as_profile("someone-else")
    ctx = Ctx()
    hermes_teamkit.register(ctx)
    assert "verify-before-done" not in ctx.skills


def test_init_workdir_goes_into_profiles_and_existing_board(tmp_path):
    from hermes_cli.kanban_db import read_board_metadata
    from hermes_cli.kanban_db_boards import create_board
    from hermes_cli.profiles import get_profile_dir

    slug, prefix = f"wd{next(_n)}", f"w{next(_n)}-"
    create_board(slug)
    _apply(setup.plan_init(slug, "trio", prefix, str(tmp_path)))
    assert read_board_metadata(slug)["default_workdir"] == str(tmp_path.resolve())
    for role in setup.PRESETS["trio"]["roles"]:
        pcfg = yaml.safe_load((get_profile_dir(prefix + role) / "config.yaml").read_text(encoding="utf-8"))
        assert pcfg["terminal"]["cwd"] == str(tmp_path.resolve())
    assert setup.plan_init(slug, "trio", prefix, None).steps == []
    _apply(setup.plan_add_role(slug, f"{prefix}extra", like="coder"))
    extra = yaml.safe_load((get_profile_dir(f"{prefix}extra") / "config.yaml").read_text(encoding="utf-8"))
    assert extra["terminal"]["cwd"] == str(tmp_path.resolve())


def test_enable_tick_installs_one_cron_entry_and_documents_it_in_owner_soul(monkeypatch, tmp_path):
    from hermes_cli.profiles import get_profile_dir

    store = {"tab": "MAILTO=me\n"}
    monkeypatch.setattr(setup, "read_crontab", lambda: store["tab"])
    monkeypatch.setattr(setup, "write_crontab", lambda text: store.update(tab=text))
    monkeypatch.setattr(setup, "hermes_bin", lambda: "/opt/my tools/hermes")
    slug, prefix = f"tk{next(_n)}", f"k{next(_n)}-"
    _apply(setup.plan_init(slug, "trio", prefix, str(tmp_path), tick_minutes=5))
    lines = store["tab"].splitlines()
    assert lines[:2] == ["MAILTO=me", setup.tick_marker(slug)]
    assert lines[2].startswith("*/5 ") and f"'/opt/my tools/hermes' --profile {prefix}planner teamkit tick" in lines[2]
    assert list(config.board_path(slug).glob("crontab.bak-*"))
    owner = (get_profile_dir(f"{prefix}planner") / "SOUL.md").read_text(encoding="utf-8")
    assert owner.count("## 排程") == 1 and lines[2] in owner
    assert "## 排程" not in (get_profile_dir(f"{prefix}coder") / "SOUL.md").read_text(encoding="utf-8")
    assert setup.plan_init(slug, "trio", prefix, None, tick_minutes=5).steps == []

    _apply(setup.plan_init(slug, "trio", prefix, None, tick_minutes=10))
    assert store["tab"].count(setup.tick_marker(slug)) == 1 and "*/10 " in store["tab"] and "*/5 " not in store["tab"]
    owner = (get_profile_dir(f"{prefix}planner") / "SOUL.md").read_text(encoding="utf-8")
    assert owner.count("## 排程") == 1 and "*/10 " in owner and "*/5 " not in owner
    assert not any("crontab" in f.message for f in setup.doctor(slug))
    store["tab"] = ""
    assert any(f.level == "WARN" and "crontab" in f.message for f in setup.doctor(slug))
    with pytest.raises(ValueError):
        setup.plan_init(slug, "trio", prefix, None, tick_minutes=0)


def test_hermes_bin_found_without_path(monkeypatch, tmp_path):
    from hermes_teamkit import setup

    home = tmp_path / "home"
    launcher = home / ".hermes/hermes-agent/.hermes/bin/hermes"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setattr("sys.argv", ["-c"])
    assert setup.hermes_bin() == str(launcher)
