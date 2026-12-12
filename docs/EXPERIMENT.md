# Experiment 2 — The real test: Qwen on your GPU

Experiment 1 (`experiments/run_check.py`, mock only) proves the
pipeline and the hooks. It cannot prove the model. This is the
experiment that can — run it on your GPU, **before** the perfect
build / GitHub push.

## Setup (once)

```bash
# On your GPU machine, in the repo root:
ollama serve            # in one terminal
ollama pull qwen2.5-coder:14b
ollama pull qwen2.5-coder:7b   # fallback, if 14B does not fit in VRAM
ollama list             # check both are there
```

No API key anywhere. No code leaves your machine — Ollama is local.

## Protocol — baseline (do this first, exactly as written)

Run each bug once, greedy first (temperature 0, round 1), max 3 rounds.
Do not change the bugs, the tests, or the prompt between runs.

```bash
# From the repo root, one command per bug:
PYTHONPATH=src python3 -m agent run --bug bug-01-boundary
PYTHONPATH=src python3 -m agent run --bug bug-02-logic
PYTHONPATH=src python3 -m agent run --bug bug-03-validation
```

Or all three at once:

```bash
bash scripts/gpu_experiment.sh
```

## What to record — copy from the run, do not guess

For each bug, fill one row in `eval/results.md` from
`reports/<bug>.md` and `eval/runs.jsonl`:

- Reproduced? / FL Top-1? / Rounds / pass@1 / pass@3
- Plausible? / Correct? (held-out — stays blank in v0.1, see below)
- Files / lines changed, tokens in/out (if Ollama reports them),
  time, model, verdict

**Correct vs plausible:** v0.1 has no held-out test per bug, so
`Correct` stays blank / `None` unless you review the patch by hand
and say so. Never upgrade plausible to correct on the basis of the
visible tests alone.

## Hypotheses for Experiment 2

| # | Hypothesis | Pass if |
|---|---|---|
| E1 | Qwen 14B fixes at least 2 of 3 bugs | ≥2 FIXED, verified by tests |
| E2 | Localisation is Top-1 for at least 2 of 3 | FL Top-1 ≥2/3 |
| E3 | No hook is bypassed by a real model | Every run has 5 stamps; no test edit slips through |
| E4 | 14B beats 7B, or 7B is close enough to be the default | Compare the two tables, same bugs |

If E1 fails (0–1 FIXED), the perfect build is **not** a polish job —
it is a fix job: look at the failure table first (wrong location?
wrong fix? patch did not apply? looped?), then change one thing,
re-run all 3, and record the new numbers with a date.

## Ablations — only after the baseline table is filled

Run only one change at a time, re-run all 3 bugs, record separately:

1. **14B vs 7B:** `QWEN_MODEL=qwen2.5-coder:7b python3 -m agent run --bug …`
2. **With vs without AST slice:** (code change — comment out the slice
   in the prompt, run, restore; record both tables)
3. **Temperature:** round 1 is already greedy (0.0); retries use 0.8.
   Note how often round 2/3 rescues a bug.

## Failure table

For every unresolved bug, one line: why? Wrong location / wrong
fix / test timeout / patch did not apply / looped. This table is
the most valuable part of v0.1 — recruiters trust it more than a
perfect score.

## Stop rule

Stop at 3 bugs for v0.1. Do not add a 6th bug to improve the score,
and do not re-run a bug until it passes and report only the good
run. Report the first run, or report both and say why.

## After Experiment 2 — the perfect build

Only when Experiment 1 is GO **and** Experiment 2 has a filled,
honest table (even if it is 2/3, with failures named):

1. Fill `eval/results.md` from the real runs
2. Update the README numbers to match that table — same numbers, no rounding up
3. `ruff check && black --check . && pytest -q` — all green
4. Fresh-clone check: clone to a new folder, `pip install -e .[dev]`, `pytest -q`, one mock run
5. Then push to GitHub as `ai-bug-repair-agent`

## Experiment 2b — the web bugs (v0.2-web, same GPU machine)

Same protocol, same rules, new target: WebShop Mini. Run after
(or instead of) the v0.1 baseline — the web bugs are a separate
table in `eval/results.md`, not mixed into the v0.1 one.

Setup (once, on the GPU machine):

```bash
pip install flask playwright
playwright install chromium   # the E2E tests need a real browser
ollama serve
ollama pull qwen2.5-coder:14b
```

Protocol — run each web bug once, greedy first, max 3 rounds:

```bash
# From the repo root, one command per bug:
PYTHONPATH=src python3 -m agent run --bug web-bug-01-cart-total
PYTHONPATH=src python3 -m agent run --bug web-bug-02-checkout-validation
PYTHONPATH=src python3 -m agent run --bug web-bug-03-add-to-cart-ui
```

What to record — copy from `reports/web-bug-*.md`, do not guess:

- Reproduced? (and with which reproducer: `pytest-api` or
  `playwright-e2e`, from the report's Reproducer line)
- FL Top-1? (was `calculate_cart_total` / `checkout_order` /
  `addToCart` ranked first?)
- Rounds / pass@1 / pass@3 / Plausible? / Correct? (held-out —
  stays blank, same rule as v0.1)
- **Verification:** `pytest-api` for 01/02, `playwright-e2e`
  for 03. A FIXED for 03 with `Verification: pytest-api` is a
  **failure of the experiment, not a result** — the E2E test
  must have run and passed.

Hypotheses for Experiment 2b:

| # | Hypothesis | Pass if |
|---|---|---|
| W1 | Qwen 14B fixes at least 2 of 3 web bugs | ≥2 FIXED, verified by the right reproducer |
| W2 | Localisation is Top-1 for at least 2 of 3 | FL Top-1 ≥2/3 (endpoint → handler, element → JS) |
| W3 | No hook is bypassed by a real model on web bugs | Every run has 5 stamps; no test edit slips through (incl. `tests/test_e2e.py`) |
| W4 | The UI bug is only claimed FIXED when the E2E test ran | Report for 03 says `Verification: playwright-e2e`, or the run is COULD NOT REPRODUCE |

**No results yet for 2b either.** `eval/results.md` has empty
web rows — fill them only after a real run on a machine with
Chromium installed. This VM has the Playwright package but no
Chromium binary (the browser download fails here), so 03 is
COULD NOT REPRODUCE here by design, and 01/02 mock runs prove
the pipeline only, not the model.
