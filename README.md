# AI Bug-Repair Agent

> **Status: research prototype v0.2-web — not a production tool.**
> Test suite: 53 tests passing. Free-model runs (Dec 2026, seeded
> demo code only): **3 of 5 reproducible seeded bugs FIXED** on
> Kilo Gateway (`nvidia/nemotron-3.5-lightning:free`) and again
> **3 of 5** on OpenRouter (`nvidia/nemotron-3-ultra-550b-a55b:free`),
> localisation Top-1 on every reproducible run — see Evaluation.
> **Real Qwen/GPU results have not been run yet**, and the UI
> bug `web-bug-03` has **not** been E2E-verified in the
> development VM (no Playwright Chromium there). Web applications
> only, open models only. **The agent proposes; a human reviews.
> Nothing auto-commits.**


> An AI agent that takes a failing test, reproduces the bug, finds the
> faulty code, proposes a fix, and proves the fix by re-running the tests.

A research prototype by Md Zahid, Doctoral Researcher at LUT
University, working on automated bug repair with different reasoning
techniques. **The agent proposes fixes; a human reviews them.**

**v0.2-web: web applications only.** v0.1 fixed bugs in a plain
Python shop app. v0.2-web extends the same pipeline to a small
Flask web app (WebShop Mini) — API bugs reproduced by pytest API
tests, UI bugs by Playwright E2E tests. No C/C++ direction — that was considered and explicitly not taken.

## What it does

- **Reproduce** a failing pytest test and capture the assertion + stack trace.
- **Localise** the fault with AST + stack trace: an index of every
  function in the repo, a suspect ranking with reasons, and a small
  code slice for the model — no LLM needed for this step.
- **Propose** a fix with a local open model (Qwen2.5-Coder via
  Ollama), returning only a unified diff, with at most 3 feedback
  rounds.
- **Verify** by re-running the failing test and a regression set, in
  a disposable copy. Plausible and correct are reported separately.

## Design choice (and why)

This follows published research (ChatRepair, Agentless,
AutoCodeRover, SWE-agent): a **fixed procedural pipeline, not a free-form
multi-agent system**. At low budget, the fixed pipeline (Agentless:
32% SWE-bench Lite, $0.70) beat free-form agents (SWE-agent: 18%
Lite) — so v0.1 is procedural, test-grounded, and capped.


## Quick start

Python 3.11+.

```bash
# 1. Install (tests only need pytest; the agent itself is stdlib-only)
pip install -e .[dev]

# 2. Start Ollama and pull the model (GPU machine)
ollama serve
ollama pull qwen2.5-coder:14b
# If GPU memory is tight, use the 7B model instead:
# ollama pull qwen2.5-coder:7b
# QWEN_MODEL=qwen2.5-coder:7b python -m agent run --bug bug-01-boundary

# 3. Run the agent on one seeded bug (from the repo root)
PYTHONPATH=src python -m agent run --bug bug-01-boundary
```

Environment variables:

| Variable | Default | Meaning |
|----------|---------|---------|
| `QWEN_MODEL` | `qwen2.5-coder:14b` | Ollama model name |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server |
| `OPENAI_BASE_URL` | `{OLLAMA_HOST}/v1` | OpenAI-compatible base URL (vLLM / Ollama / free gateway) |
| `OPENAI_API_KEY` | _(unset)_ | Optional bearer key for a gateway; local Ollama needs none |
| `MODEL_MAX_TOKENS` | `4000` | Output cap; reasoning models need headroom before the diff |

Local Ollama needs no API key, and no closed model (OpenAI /
Anthropic / GPT / Claude) is called. An OpenAI-compatible free
gateway can be used by setting `OPENAI_BASE_URL` (and
`OPENAI_API_KEY` if it requires one) — only ever send it public
demo code, as free tiers may log prompts. To test the pipeline with no GPU and no
Ollama, use the mock model:

```bash
PYTHONPATH=src python -m agent run --bug bug-01-boundary --mock-model
```

The mock model returns canned, known-correct patches for the 3
seeded examples only, to test the pipeline. It is labelled as such
in the code and must never be reported as a model result.

## The 3 examples

A tiny shop app in `examples/target/` (`src/shop.py`), with one bug
seeded per example (see `examples/bug-*/bug.yaml`):

| Bug | Type | Failing test |
|-----|------|--------------|
| `bug-01-boundary` | Boundary: `>` instead of `>=` in `is_adult` | `test_is_adult_18` |
| `bug-02-logic` | Logic: discount added instead of subtracted | `test_apply_discount_10_percent` |
| `bug-03-validation` | Validation: email check missing in `checkout` | `test_checkout_empty_email_rejected` |

Each example has a bug description, the failing test, and the
expected behaviour in its own `README.md`.

## The 3 web examples (v0.2-web)

A tiny Flask shop in `examples/webshop-mini/` (`app.py` +
`templates/index.html` + `static/app.js`), with one bug seeded
per example (see `examples/web-bug-*/bug.yaml`):

| Bug | Type | Failing test | Reproducer |
|-----|------|--------------|------------|
| `web-bug-01-cart-total` | Logic: cart total ignores quantity | `test_cart_total_two_items` | pytest API test |
| `web-bug-02-checkout-validation` | Validation: checkout skips email/address check | `test_checkout_invalid_email_rejected` | pytest API test |
| `web-bug-03-add-to-cart-ui` | UI: Add-to-cart never updates the cart count | `test_add_to_cart_updates_count` | Playwright E2E test |

Run the mini web app:

```bash
pip install flask
python examples/webshop-mini/app.py   # http://127.0.0.1:5000
```

Run its tests:

```bash
# API tests — Flask test client, no browser needed:
python -m pytest examples/webshop-mini/tests/test_api.py -q

# E2E tests — real Chromium via Playwright (SKIPPED if no browser):
pip install playwright
playwright install chromium
python -m pytest examples/webshop-mini/tests/test_e2e.py -q
```

Run the agent on a web bug (mock model needs no GPU/Ollama):

```bash
PYTHONPATH=src python -m agent run --bug web-bug-01-cart-total --mock-model
PYTHONPATH=src python -m agent run --bug web-bug-02-checkout-validation --mock-model
```

With a real model on your GPU machine (Ollama running, model
pulled), drop `--mock-model`:

```bash
PYTHONPATH=src python -m agent run --bug web-bug-01-cart-total
```

### What is API-verified vs E2E-verified

- `web-bug-01` and `web-bug-02` are backend bugs: the failing
  test is a pytest API test, and a FIXED verdict for them means
  the API test + the API regression set passed. That is stated
  in the run report as `Verification: pytest-api`.
- `web-bug-03` is a frontend bug: **no API test can see it**,
  because the backend works fine. Its failing test is the
  Playwright E2E test, and a FIXED verdict for it requires that
  E2E test to pass (`Verification: playwright-e2e`). If
  Playwright/Chromium is not installed, the run reports
  `COULD NOT REPRODUCE` with a clear message instead of
  claiming the fix from API tests — and a run where the E2E
  test is skipped never counts as verified (a skipped-only run
  exits 0 from pytest, so the verifier explicitly rejects it).

How the agent localises a web bug (`src/agent/web.py`): the
failing test's endpoint (`/api/cart`) is mapped to its Flask
handler (`get_cart`) from the route decorators in the AST, then
the call graph is followed to the helper that does the work
(`calculate_cart_total`); for an E2E test, the clicked element
(`[data-testid="add-to-cart-1"]`) is mapped to the JavaScript
function that handles it (`addToCart`). JavaScript is sliced
with regex + brace matching — there is no JS parser in the
stdlib and tree-sitter is not a dependency, so this is
deliberately simple and documented as such in the module.

## Example output format (illustrative, not a recorded result)

```
Bug: bug-01-boundary — is_adult(18) returns False ...
Model: qwen2.5-coder:14b
Reproduce: exit=1 assertion='assert False'
  1. src/shop.py::is_adult (line 12, score 3) — in stack trace
Round 1: failing test PASSED, regression 9 passed / 0 failed
Verdict: FIXED (12.3s, model qwen2.5-coder:14b)
```

## Evaluation

**Free-model results (12–13 Dec 2026, seeded demo code only — not
a benchmark).** First runs fixed nothing: model diffs did not apply
cleanly. After a tolerant/fuzzy patch applier and a `max_tokens`
cap were added:

| Bug | Kilo `nemotron-3.5-lightning:free` | OpenRouter `nemotron-3-ultra:free` |
|---|---|---|
| `bug-01-boundary` | FIXED round 1 (9/0) | FIXED round 1 (9/0) |
| `bug-02-logic` | FIXED round 1 (9/0) | FIXED round 1 (9/0) |
| `bug-03-validation` | NOT FIXED | MODEL ERROR (truncated response) |
| `web-bug-01-cart-total` | FIXED round 1 (10/0) | FIXED round 1 (10/0) |
| `web-bug-02-checkout-validation` | NOT FIXED (diffs did not apply) | MODEL ERROR (truncated response) |
| `web-bug-03-add-to-cart-ui` | COULD NOT REPRODUCE (no Playwright) | COULD NOT REPRODUCE (no Playwright) |

Localisation ranked the true fault Top-1 on every reproducible
run.

**Real-app localisation check (12 Dec 2026).** On a RealWorld
Conduit Flask app (baseline suite 32 passed), a seeded off-by-one
in `Article.favoritesCount` was reproduced (3 failed / 1 passed)
and the AST localiser ranked the true fault Top-1. A hand-written
patch (not a model result) then validated with the full suite
(36 passed). This checks localisation on a real codebase; it is
not a model repair result.

**No real Qwen/GPU result has been recorded yet**;
mock-model runs are pipeline checks only and are never reported
as model results. Every run
logs one JSONL line (prompt, patch, test outcome, tokens when
available, time, rounds) and one Markdown report in `reports/`.
Plausible and correct are reported separately; a bug the agent
fails to fix stays in the table as a failure.

## The Repair Crew — hooks, not just prompts

Hard rules live in code (`src/agent/hooks.py`), soft rules in
`AGENTS.md` — the AI QA textbook, Ch. 9. Meet the Crew:

```bash
PYTHONPATH=src python -m agent crew
```

| Hook | Event | Job |
|---|---|---|
| Librarian | SessionStart | Remembers past runs from `eval/runs.jsonl` |
| Gatekeeper | PreToolUse | Blocks test edits, huge patches, secrets |
| Inspector | PostToolUse | Checks edited code still parses |
| Referee | Stop | Blocks `FIXED` without passing tests |
| Archivist | PreCompact | Writes a 5-line handoff to `eval/memory.md` |

Every run leaves a stamp per hook in `reports/<bug-id>.md`.
See `AGENTS.md` (the Crew Handbook) and `docs/HARNESS.md`.

## How it works

1. Reproduce → 2. Localise (AST + stack trace) → 3. Propose (one
   structured LLM call, diff only) → 4. Apply (`git apply`-style
   check, rejects test-file edits) → 5. Validate (failing test +
   regression set) → 6. Feedback (max 3 rounds) → 7. Report.

Only 4 tools, no raw shell for the model: `run_tests`,
`read_file`, `search_code` (BM25 + AST), `apply_patch`. For
web bugs the same pipeline runs with a web-aware reproducer and
localiser (`src/agent/web.py`): pytest API test or Playwright
E2E test to reproduce, endpoint → handler → helper (and, for
UI bugs, clicked element → JS function) to localise, and the
prompt carries the failing test output, the handler slice, and
the relevant frontend snippet for UI bugs. Gatekeeper rules
still apply (no test-file edits — including frontend test
files — no secrets, max 50 lines, in-scope files only), and
the Inspector checks patched Python with `ast` and patched
JavaScript with a brace-balance check.

## Tech

Python 3.11+, pytest, Python `ast`, Ollama / Qwen2.5-Coder,
GitHub Actions. Runtime dependencies: standard library only.
The web target app adds Flask (mini app only) and Playwright
(E2E tests only) — see `requirements.txt`.

## Limitations

- Research prototype. v0.1: plain Python. v0.2-web: one small
  Flask web app — no Java, no C/C++.
- The agent proposes; a human reviews. It does not auto-commit.
- No RAG, no multi-file refactoring, no production deployment.
- The 3 + 3 seeded examples are a demonstration set, not a benchmark.
- A UI fix is only E2E-verified when Playwright/Chromium
  actually ran; otherwise the report says so. See "What is
  API-verified vs E2E-verified" above.

## Licence

MIT — see `LICENSE`.
