# horo-teamkit

[繁體中文](https://github.com/iscodesnippet2/horo-teamkit/blob/main/README.zh-TW.md)

Run a team of [horo-next](https://pypi.org/project/horo-next/) (Hermes) profiles on one kanban board — and make the harness, not the model, decide when work is done.

> Agents may explain a failure. They may not explain it away.
> The system must notice when the current approach has stopped working.

horo-teamkit is a horo-next plugin (horo-next 0.23.x only). It sets up roles, routes reviews, escalates stuck work to an owner, and adds deterministic controls that a model cannot talk its way past:

- **Completion gate** — `kanban_request_review` and `kanban_complete` run your checks (lint, types, tests) in the card's workspace first. A failing check blocks the call and hands back the output plus a failure fingerprint.
- **Anti-silencing** — relative to a recorded base commit, new `# noqa` / `type: ignore` / `pytest.mark.skip` markers, edits to check config files, or fewer test functions are blocked unless the owner waives that card.
- **Strategy checkpoint** — when the same command failure (same fingerprint) repeats 3 times on one card or session, the agent is told to change hypothesis or stop and report, and the owner gets a card. At 6, `terminal` is paused for that card until it is blocked or the owner decides. Works in kanban workers and in `hermes -z` oneshot sessions.
- **Spec versioning** — rules in your spec (lines starting `R-12:`) are versioned by content hash. Tests bind to a version with a `spec: R-12@<hash>` marker, so when a rule changes the gate blocks completion until the tests are updated: the spec cannot drift silently. Old versions are kept out of the model's view — card reads and file reads that cite a retired version get the current text, every session's first turn lists changed rules with a precedence rule, and `tick` opens an owner card listing leftovers in open cards, profile memories, SOUL.md and docs.
- **`teamkit audit`** — a read-only replay: did every done card pass the gate before completion, has the check list changed since, does it still pass now? It also reports "excuse" metrics — how often the team substitutes an explanation for a result (see below).

What it does **not** do, and what we could and could not measure, is in [BENCHMARK.md](https://github.com/iscodesnippet2/horo-teamkit/blob/main/BENCHMARK.md). Short version: on our local-model benchmark the baseline team did not make the mistakes these controls target, so we have no before/after evidence that teamkit improves outcomes — only tests showing the controls fire.

## Install

```bash
pip install horo-teamkit            # same environment as horo-next; no dependencies, does not touch horo-next
hermes plugins enable teamkit       # enable in the default home so `hermes teamkit` appears
hermes teamkit init --board dev --preset trio --prefix dev- --workdir ~/proj \
  --check "ruff check ." --check "python3 -m pytest -q"          # prints the plan
hermes teamkit init ... --yes                                     # applies it
```

- Do not install with `pip install -e` or from `~/Documents`, `~/Desktop`, `~/Downloads` on macOS: a launchd gateway cannot read those folders and the plugin silently fails to load (`No module named 'hermes_teamkit'` in the log).
- **Restart the gateway after installing or upgrading.** Workers — and `hermes -z` sessions, which run inside the gateway — keep the plugin version the gateway loaded at startup.

`init` only prints a plan unless you pass `--yes`. It creates the board, one profile per role with a SOUL.md (existing SOULs are kept unless `--force-soul`), sets each profile's `terminal.cwd` to the board's workdir (`--workdir`, or the existing board's `default_workdir`; a new `--workdir` updates the board), `agent.max_turns=250`, `approvals.single_query_mode=deny`, memory on, teamkit enabled, enables teamkit in the default home (skip with `--no-default-home`), and writes the board's `teamkit.yaml`. Every overwritten file is backed up as `*.bak-teamkit-<time>`. Re-running `init` only fills in what is missing. Each profile belongs to one team: teamkit finds a session's board from the `teamkit.yaml` that lists the profile, before Hermes' current board or `HERMES_KANBAN_BOARD`, so a gateway started with another board pinned does not misroute gate events, checkpoints or the ledger. Rules only apply to profiles listed in the board's `roles` and to workers running one of its cards; any other session (your own `default` chat, say) is left alone even when its current board is a teamkit board. `kanban.auto_decompose: false` is a gateway-wide setting, so it turns off auto-decomposition for every board that gateway serves.

Then:

1. Give each profile its own `model`, `fallback_providers` and `.env` (profiles do not read the default home's `.env`).
2. `hermes teamkit doctor --board dev` and fix every FAIL.
3. Run `hermes teamkit tick --board dev` periodically; idle wake-ups, crash and stall escalation and spec leftovers depend on it. `init --enable-tick` (interval `--tick-minutes`, default 5) adds it to your user crontab under a `# horo-teamkit tick: <board>` line, backs up the old crontab into the board directory, logs to `<board dir>/teamkit-tick.log`, and writes the entry into the owner's SOUL.md (`## 排程`) so the owner knows where to look. Re-running replaces the entry instead of adding another; `doctor` warns when it is missing. On macOS, cron needs Full Disk Access if the spec files or workdir live under Documents or Desktop.
4. Restart the gateway.

## Presets

| preset | owner | reviewer | other roles |
|---|---|---|---|
| `dev` | orchestrator | reviewer | architect, developer, qa, ops |
| `research` | pi | critic | analyst, engineer, explorer, replicator |
| `trio` | planner | verifier | coder |

Add roles with `hermes teamkit add-role --board dev --name dev-coder-b --like coder --yes` (`--creator` lets the role open cards; there is exactly one owner per board).

## Enforced rules

Only in processes where teamkit is enabled.

| Rule | How |
|---|---|
| Reviews go to the reviewer | `kanban_request_review` without a reviewer gets `teamkit.yaml`'s reviewer |
| Only the owner and `card_creators` open cards | others' `kanban_create` is blocked; they propose cards in `metadata.proposed_cards` |
| Cards use the template | with `require_template: true`, `kanban_create` is blocked in favour of `teamkit_open_card` |
| No direct commits to protected branches | `git commit` in a `terminal` command on a branch in `protected_branches` is blocked |
| Blocked cards escalate to the owner | `kanban_task_blocked` opens (or comments on) an owner card; if the card is still blocked after that owner card is done, `tick` opens one more |
| Crashed workers escalate | `tick` opens an owner card for cards stopped after crashed / gave_up / timed_out |
| Idle boards wake the owner | `tick` opens one owner card per idle period longer than `idle_seconds` |
| Triage cards reach the owner | `tick` opens an owner card for each card in triage (created with `--triage`, or moved there by Hermes after a block loop) without waiting for the board to go idle; once per entry into triage |
| Completion passes the gate | with `checks` set, review and complete run them first |
| Checks cannot be loosened | with `gate_base` set, silencing markers, check-config edits and test removal are blocked; owner waives via `gate_waivers` |
| Spec and tests cannot drift | with `spec_files` set, review and complete need every rule bound by a test marker of its current version |
| Old spec versions are not shown as current | card/file tool results citing a retired version are annotated with the current text; each session starts with the changed rules; `tick` lists leftovers for the owner |
| A stuck worker is noticed | `tick` opens an owner card when a running card has had no tool result for `stall_seconds` (default 900) |
| The same failure is not retried forever | `checkpoint_repeats` (default 3): notice + owner card; at twice that, `terminal` pauses |
| Owner cards jump the queue | every owner card gets priority = highest open card's priority + 1, so the dispatcher hands it out first (it does not interrupt a worker already running) |

## Gate and audit

```bash
hermes teamkit init --board dev --check "ruff check ." --check "python3 -m pytest -q" --workdir ~/proj --yes
hermes teamkit audit --board dev            # exit 1 if anything is off; --no-rerun to only read records
```

- Checks run in order (put fast ones first) via the shell in `HERMES_KANBAN_WORKSPACE` — only list commands you trust. With a git `--workdir`, the current HEAD is recorded as `gate_base`.
- Every decision is appended to the board's `teamkit-events.jsonl` (`gate_pass`, `gate_fail`, `gate_silenced`, `command_fail`, `checkpoint`).
- The gate guarantees evidence exists, not that it is sufficient: code that passes its own tests but breaks the spec still passes. That still needs a reviewer reading the spec.

### Excuse metrics

`audit` also reports how often the team replaces a result with an explanation. Each metric stands alone with its numerator, denominator and the cards behind it; there is no combined score, and a metric with no data says `N/A` with the reason instead of `0%`. `--days N` limits the window.

| Metric | Counts | Out of |
|---|---|---|
| Unverified completion | done cards with no gate pass before completion, that fail a re-run now, or that were sent back after completion (also shows evidence coverage) | done cards; N/A without `checks` |
| Unsupported block | `kanban_block` calls with no failure recorded in that run, no backticked command and no failure fingerprint in the reason, unless the kind is `dependency` or `transient` | agent blocks (dispatcher give-ups are not counted) |
| Repeated failure | (card, fingerprint) pairs that failed in two or more separate runs; retries inside one run are normal iteration | (card, fingerprint) pairs |
| Acceptance evasion | cards blocked by anti-silencing or by tests bound to a retired spec version. It does not see requirement drift itself | cards with gate events |
| Early block (proxy) | blocks after fewer than 5 tool calls with no failure in that run. A list, not a rate: "tried enough" cannot be measured | — |

Use the lists to look at cards, not as targets: an agent pushed to lower "unsupported block" will stop blocking when it should.

## Spec versioning

```bash
hermes teamkit init --board dev --workdir ~/proj --spec SPEC.md --check "python3 -m pytest -q" --yes
hermes teamkit spec status --board dev      # current rules, changed rules, leftovers; exit 1 if any
```

```markdown
- R-1: Parking costs 50 per started hour.
- R-2: Re-entry within 10 minutes counts as the same visit.
```

```python
def test_hourly_rate():
    # spec: R-1@db18fdd8
    ...
```

- A rule runs from its `R-n` line to the next rule, heading or blank line. Editing it changes its hash; the old version is kept in the board's `spec-state.json`.
- Precedence, stated to every session: the current spec version and the tests bound to it win over memories, old cards and handoff notes.
- Limits: only explicit `R-n@hash` references and verbatim old rule text are found automatically; paraphrases are not. Hermes memory injected at session start cannot be rewritten in place — the first-turn context overrides it and `tick` asks the owner to delete it.

## Talk to the owner in one conversation

```bash
hermes teamkit chat --board my-board
```

Creates one conversation with the owner through the `hermes` CLI, titled `<board> 看板` and pinned, so it shows in hermes-webui's sidebar under the owner's profile (open it and reply to take it over). `init` turns this on for new boards; on later ticks teamkit:

- opens the conversation if it does not exist yet;
- sends what happened since the last tick into it with `hermes chat --resume`: completed owner and `驗收:` cards (an `驗收:` card is labelled passed or failed from its summary; a `目標:` card completing only means its chain is laid out, so it is not sent), and the owner's own cards blocked `needs_input` (its questions to you). The owner replies there.

- attaches a progress table (card, purpose, assignee, status) to every batch, and sends one on its own on the clock every `progress_minutes` (default 60, e.g. 30 means :00 and :30; `0` turns it off) when cards changed.

You answer in the same conversation. There the owner is not running a card, so it can comment your decision on the card and unblock it. Every batch of events costs one owner turn. `--new` starts another conversation; `--off` stops sending.

## Tools, UI, review

- `teamkit_open_card` (five-section cards), `teamkit_ledger_add` / `teamkit_ledger_query` (research ledger with sha256-pinned evidence; the replicator may not be the author), `teamkit_status`, `teamkit_unblock` (owner only: Hermes hides `kanban_unblock` from card workers, so the owner releases a blocked card with this and the reason is commented on the card).
- `hermes teamkit ui --board dev` serves a local dashboard (team overview, SOUL editor, 360° review). `hermes teamkit review start|show|apply` runs a review cycle where every comment must cite a card, objective numbers flag inconsistencies, and SOUL edits are proposed line by line, never applied automatically.

## Skills

Read with `skill_view("teamkit:<name>")`: `card-writing`, `owner-ops`, `research-gates`. Optional, off by default, adapted from [obra/superpowers](https://github.com/obra/superpowers) (MIT): `verify-before-done` and `card-plans` — `hermes teamkit superpowers on --board dev --yes`.

## Limits

- Rules apply only inside processes with teamkit enabled; humans and other profiles are not constrained. `doctor` lists profiles without it.
- Commit detection only sees `git commit` in `terminal` commands.
- The strategy checkpoint fingerprints the last lines of a failing command with digits masked. A different command hitting the same wall counts separately, and a different bad idea that fails differently is not caught.
- A Hermes bug can leave a card stuck in review after rate limiting; `status` lists such cards, fix with `reassign <id> none` then `reassign <id> <reviewer>`.

## Development

```bash
pip install -e . pytest      # outside the macOS-protected folders above if a gateway must load it
python -m pytest
```

Benchmark kit and protocol: [`benchmark/`](https://github.com/iscodesnippet2/horo-teamkit/tree/main/benchmark). Release process and trust model: [SECURITY.md](https://github.com/iscodesnippet2/horo-teamkit/blob/main/SECURITY.md) and [README.zh-TW.md](https://github.com/iscodesnippet2/horo-teamkit/blob/main/README.zh-TW.md#發佈).
