from __future__ import annotations

import logging
from importlib import resources
from pathlib import Path

from . import cli, hooks, setup, tools

__version__ = "0.1.0"

TOOLSET = "teamkit"
SKILLS = ("card-writing", "owner-ops", "research-gates")


def register(ctx) -> None:
    problem = setup.host_problem()
    if problem:
        logging.getLogger(__name__).warning("teamkit: %s", problem)
    for name, schema in tools.SCHEMAS.items():
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=tools.HANDLERS[name])
    ctx.register_hook("pre_tool_call", hooks.pre_tool_call)
    ctx.register_hook("kanban_task_blocked", hooks.on_task_blocked)
    ctx.register_cli_command("teamkit", "多 profile 看板團隊工具", cli.setup_parser, cli.handle)
    root = Path(str(resources.files("hermes_teamkit").joinpath("skills")))
    for skill in SKILLS:
        ctx.register_skill(skill, root / skill / "SKILL.md")
