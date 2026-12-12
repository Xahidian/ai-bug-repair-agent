# The Harness — a creative layer on a procedural agent

## The idea

The v0.1 agent was already a *harness* — everything around the model
that turns a chat into a task carried through to the end — but it was
invisible. This layer makes it visible, memorable, and enforceable,
without changing the pipeline.

Textbook mapping — *AI for QA Engineers*:

| Textbook idea | Where it lives here |
|---|---|
| Harness = context + prompts + tools + memory + isolation (Ch. 2) | `cli.py` pipeline + `hooks.py` + disposable work copy |
| Context is the main lever / cost (Ch. 5) | AST slices only; Librarian reloads memory instead of re-reading |
| Hard rules in hooks, soft rules in AGENTS.md (Ch. 9) | `hooks.py` blocks; `AGENTS.md` guides |
| Hooks: PreToolUse, PostToolUse, Stop, PreCompact, SessionStart (Ch. 9) | Gatekeeper, Inspector, Referee, Archivist, Librarian |
| Verification defines done (Ch. 12) | Referee + `verify.py`: failing test + 0 regressions, or not FIXED |
| Evals in CI replace stage-gate QA (Ch. 0/13) | `eval/results.md` table + GitHub Actions (`pytest`, `ruff`, `black`) |

## Why personify the hooks?

A config flag is forgotten. A character is remembered — by you, by a
recruiter reading the repo, and by the next agent that opens
`AGENTS.md`. Each Crew member has one job, one event, and one
catchphrase. That is the creative layer: it costs no tokens at run
time (hooks are code, not prompts), and it makes the hard rules
legible at a glance.

## The five stamps

Every run now leaves five stamps in its report, in order:

```
[Librarian ✓] 3 previous run(s), 2 FIXED; last: bug-02-logic → FIXED
[Gatekeeper ✓] patch touches 1 file(s), 4 line(s), 0 test files
[Inspector ✓] 1 file(s) parse cleanly after the edit
[Referee ✓] failing test passed, 0 regressions — FIXED stands
[Archivist ✓] handoff for bug-01-boundary written to eval/memory.md
```

A run with no stamps is a run with no evidence. A blocked hook
leaves an `✗ BLOCKED` stamp and the run stops — loudly, in plain
language, with the reason.

## What changed in code

- **New:** `src/agent/hooks.py` — all five hooks, pure + deterministic.
- **New:** `AGENTS.md` — the Crew Handbook, a short router.
- **New:** `docs/HARNESS.md` — this file.
- **New:** `tests/test_hooks.py` — 10 tests, no model needed.
- **Wired in:** `src/agent/cli.py` — Librarian at start, Gatekeeper
  before applying a patch, Inspector after applying it, Referee
  before any FIXED verdict, Archivist when the report is written.
  Plus `python -m agent crew` to meet the Crew.
- **Unchanged:** the pipeline order, the AST localiser, the model
  interface, the 3 seeded bugs, and the honesty rules in
  `04-testing-and-evaluation.md`.

## Try it

```bash
PYTHONPATH=src python -m agent crew
PYTHONPATH=src python -m agent run --bug bug-01-boundary --mock-model
cat reports/bug-01-boundary.md   # look for the Hooks section
cat eval/memory.md               # the Archivist's 5-line handoffs
pytest -q tests/test_hooks.py
```
