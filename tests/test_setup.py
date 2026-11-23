import itertools

import pytest
import yaml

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
