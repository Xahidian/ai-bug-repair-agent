# Crew Handbook — AI Bug-Repair Agent

> **You are the Apprentice. The Crew are the rules.**
> This file is a *router*, not a novel. Short rules here, details in `docs/`.
> Every line competes for the model's attention — so this file stays short.

## The job in one line

Failing test in → reproduce it → localise the fault with AST → propose
the smallest fix → prove it by re-running the tests → report honestly.
**The agent proposes. A human reviews. Nothing auto-commits.**

## Meet the Repair Crew

Five hooks, five jobs, no exceptions. Hard rules live in code
(`src/agent/hooks.py`); this file only *describes* them.

| Hook | Event | Job | Catchphrase |
|---|---|---|---|
| Librarian | SessionStart | Remembers past runs from `eval/runs.jsonl` | “I remember, so you don't have to re-read everything.” |
| Gatekeeper | PreToolUse | Blocks test edits, huge patches, secrets | “No test edits. No main. No secrets. Pass, or stop.” |
| Inspector | PostToolUse | Checks edited code still parses | “Show me it parses, then we'll talk.” |
| Referee | Stop | Blocks `FIXED` without passing tests | “No whistle, no win. Tests decide.” |
| Archivist | PreCompact | Writes the 5-line handoff to `eval/memory.md` | “If it's not written down, it didn't happen.” |

See them in action: `python -m agent crew`

## Hard rules — enforced by hooks, never by asking nicely

1. **Never edit a test file.** Tests are evidence, not clay.
2. **Never push to main, never auto-commit.** A patch is a proposal.
3. **Never claim `FIXED` without tests.** Failing test passes *and* 0 regressions, or it isn't fixed.
4. **Never send the whole repo to the model.** Top 1–2 AST slices only.
5. **Never put a secret in code.** Tokens live in env vars. `.env.example` holds placeholders only.
6. **Never invent a result.** Plausible ≠ correct. No number without a run in `reports/`.

## Soft rules — guidance, not gates

- Plan first (step zero), then act. If the plan is wrong, the work is wrong.
- Change as little as possible. One bug, one cause, one small diff.
- If a step fails, say so plainly and stop. Do not guess, do not retry forever — max 3 rounds.
- Keep modules small: one file, one job. Over 300 lines, split it.

## Where things live — read only what you need

| Need | Read |
|---|---|
| How it works | `README.md` |
| Harness / hooks | `docs/HARNESS.md` |
| GPU experiment | `docs/EXPERIMENT.md`, `docs/EXPERIMENT_WEB.md` |
| Adapter design (not yet built) | `docs/ADAPTER_DESIGN.md` |
| Prompt template | `src/agent/prompts/fix.md` |
| Hooks (the Crew) | `src/agent/hooks.py` |
| Past runs | `eval/runs.jsonl` + `eval/memory.md` |
| This run's report | `reports/<bug-id>.md` |

## How to run

```bash
pip install -e .[dev]
PYTHONPATH=src python -m agent run --bug bug-01-boundary --mock-model
PYTHONPATH=src python -m agent run --bug web-bug-01-cart-total --mock-model
PYTHONPATH=src python -m agent crew        # meet the Crew
pytest -q                                   # no GPU, no Ollama, no key needed
```

## Context budget

- Model input: failing test + error + top 1–2 code slices. Nothing else.
- Model output: a unified diff only. No essays.
- If context grows, the Archivist saves the handoff and the Librarian
  reloads it next run — that is memory, not re-reading.

## What this is not

- Not a benchmark. 3 seeded bugs are a demonstration set.
- Not multi-agent. A fixed procedural pipeline beat free-form agents
  at this budget (Agentless 32% vs SWE-agent 18% on SWE-bench Lite).
- Not Java, not C/C++. v0.1 is plain Python; v0.2-web is a small
  Flask web app. Web applications only.

---
*Source for the harness ideas: “AI for QA Engineers” textbook, Ch. 2 (harness),
Ch. 5 (context), Ch. 9 (hooks & memory), Ch. 12 (verification).*
*Source for the pipeline: ChatRepair, Agentless, AutoCodeRover.*
