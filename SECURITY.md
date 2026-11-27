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

- **Known vulnerabilities: none allowed.** The resolved dependency set for
  Linux / CPython 3.12 is checked against [OSV](https://osv.dev) with
  `pip-audit --strict`.
- **14-day cooldown for third-party packages.** Dependencies resolve only to
  releases at least 14 days old. A just-published release is where a
  compromised maintainer account shows up first; a required version inside
  the cooldown holds the release until it ages out. horo-next is the one
  exception: it is first-party, published by
  [its own release workflow](https://github.com/iscodesnippet2/horo-next) with
  its own OSV and Sonatype audit. Its dependencies still get the cooldown.
- **The wheel is installed and tested** in clean environments on every
  supported Python (3.11–3.13). On 3.12 it is installed with the exact hashed
  dependency set that ships with the release.

## What every release publishes

Attached to each [GitHub release](https://github.com/iscodesnippet2/horo-teamkit/releases):

| File | Contents |
|---|---|
| `requirements-X.Y.Z.txt` | The resolved dependency set for Linux / CPython 3.12 |
| `requirements-X.Y.Z-hashes.txt` | The same set with hashes, for `pip install --require-hashes` |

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
