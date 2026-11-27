# Security policy

horo-teamkit is a plugin for [horo-next](https://pypi.org/project/horo-next/)
(Hermes Agent). It runs a team of Hermes profiles on one kanban board.

## Reporting a vulnerability

- **In Hermes Agent / horo-next itself**: report it to that project.
- **In horo-teamkit** (the plugin code, the web UI, the release workflow, a
  dependency version chosen here): open a private advisory at
  <https://github.com/iscodesnippet2/horo-teamkit/security/advisories/new>.

## Supported versions

Only the latest release.

## What every release is checked for

A release is built and published only by the `release` workflow, with no step
done by hand. It stops before publishing if any of these fails:

- **No dependencies.** horo-teamkit is a plugin: it runs inside an existing
  horo-next install and uses only what horo-next already ships (its YAML
  library included). The wheel declares no dependencies, so installing it
  never adds, upgrades or downgrades a package. Vulnerability audits and
  cooldowns for that set belong to
  [horo-next's own release](https://github.com/iscodesnippet2/horo-next).
- **The host is left as it was.** The wheel is installed into a clean
  horo-next venv on every supported Python (3.11–3.13); the installed package
  list must be identical before and after, apart from horo-teamkit itself.
- **The wheel is tested** there, against the installed copy.

The supported horo-next series is checked at run time: loading the plugin and
`teamkit doctor` both warn on any other version.

PyPI uploads use [Trusted Publishing](https://docs.pypi.org/trusted-publishers/):
no upload token exists, and PyPI verifies that each file came from this
repository's `release` workflow. The `pypi` environment requires a reviewer.

## Trust model

- **The rules are governance, not a security boundary.** The hooks (review
  routing, who may open cards, protected-branch commits) run only inside
  profiles that enable teamkit, and the commit check only sees `git commit` in
  `terminal` commands. A profile without teamkit, a script, or a person at the
  shell is not restricted. Use OS permissions and git hosting rules for
  anything that must hold.
- **SOUL.md changes need a person.** A 360-review proposal is only written to
  the board's reports folder; nothing applies it until someone runs
  `teamkit review apply` or presses 套用 in the web UI. Each apply backs the old
  SOUL.md up first and refuses if it changed since the proposal.
- **Review content is model output.** Reviews and proposals are written by the
  team's own agents and may be wrong or manipulated by what those agents read.
  Read the diff before applying.

## Network behaviour

The plugin makes no outbound connections. `teamkit ui` serves a local web page:

- It binds to `127.0.0.1` by default and prints a URL with a random token
  generated at each start. Every request needs that token (query, the
  `HttpOnly; SameSite=Strict` cookie it sets, or `X-Teamkit-Token`).
- POST requests from another origin are refused.
- The page loads nothing from outside.
- `--host` can bind another interface. The page is plain HTTP, so the token
  then crosses the network in the clear; do that only on a trusted network.
