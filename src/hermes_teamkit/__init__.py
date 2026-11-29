from __future__ import annotations

import logging
from importlib import resources
from pathlib import Path

from . import cli, config, hooks, setup, tools

__version__ = "0.3.0.dev0"

TOOLSET = "teamkit"
SKILLS = ("card-writing", "owner-ops", "research-gates")


def superpowers_on() -> bool:
    try:
        from hermes_cli.kanban_db import get_current_board

        cfg = config.load(get_current_board())
        return bool(cfg and cfg.get("superpowers") and config.current_profile() in cfg["roles"])
    except Exception:
        return False


def register(ctx) -> None:
    problem = setup.host_problem()
    if problem:
        logging.getLogger(__name__).warning("teamkit: %s", problem)
    for name, schema in tools.SCHEMAS.items():
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=tools.HANDLERS[name])
    ctx.register_hook("pre_tool_call", hooks.pre_tool_call)
    ctx.register_hook("transform_tool_result", hooks.on_tool_result)
    ctx.register_hook("pre_llm_call", hooks.pre_llm_call)
    ctx.register_hook("kanban_task_blocked", hooks.on_task_blocked)
    ctx.register_cli_command("teamkit", "多 profile 看板團隊工具", cli.setup_parser, cli.handle)
    root = Path(str(resources.files("hermes_teamkit").joinpath("skills")))
    for skill in SKILLS + (setup.SUPERPOWERS_SKILLS if superpowers_on() else ()):
        ctx.register_skill(skill, root / skill / "SKILL.md")
