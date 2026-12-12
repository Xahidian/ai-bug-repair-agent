# Experiment 2-web — The real test for the web agent: Qwen on your GPU

Companion to `docs/EXPERIMENT.md` (which covers only the v0.1 Python
bugs). This one covers the v0.2-web bugs — the scope you chose on
10 Dec 2026: **web applications only, no C/C++**.

Run it **before** the GitHub push, so the repo goes up with real
numbers instead of mock-only results. If the numbers are bad, the
push is a fix job, not a polish job.

## Setup (once, on your GPU machine, in the repo root)

```bash
ollama serve            # in one terminal
ollama pull qwen2.5-coder:14b
ollama pull qwen2.5-coder:7b   # fallback, if 14B does not fit in VRAM
pip install flask playwright
playwright install chromium   # required for web-bug-03 (Playwright E2E)
```

No API key anywhere. No code leaves your machine — Ollama is local.

## Protocol — baseline (do this first, exactly as written)

Run each web bug once, greedy first (temperature 0, round 1), max 3 rounds.
Do not change the bugs, the tests, or the prompt between runs.

```bash
# All three at once:
bash scripts/gpu_experiment_web.sh

# Or one at a time:
PYTHONPATH=src python3 -m agent run --bug web-bug-01-cart-total
PYTHONPATH=src python3 -m agent run --bug web-bug-02-checkout-validation
PYTHONPATH=src python3 -m agent run --bug web-bug-03-add-to-cart-ui
```

| Bug | Type | Reproducer | Verification must match |
|-----|------|------------|-------------------------|
| web-bug-01-cart-total | Backend: cart total ignores quantity | pytest API | pytest API |
| web-bug-02-checkout-validation | Backend: email/address validation skipped | pytest API | pytest API |
| web-bug-03-add-to-cart-ui | Frontend JS: click handler never updates cart count | Playwright E2E | Playwright E2E — a FIXED for 03 with API-only verification does **not** count |

If Chromium is missing, 03 ends **COULD NOT REPRODUCE** — record
that, do not work around it, and install Chromium before re-running 03.

## What to record — copy from the run, do not guess

For each bug, fill one row in the v0.2-web table in `eval/results.md`
from `reports/web-bug-*.md` and `eval/runs.jsonl`:

- Reproduced? / FL Top-1? / Rounds / pass@1 / pass@3
- Plausible? / Correct? (held-out — stays blank unless you review the patch by hand)
- Files / lines changed, tokens in/out (if Ollama reports them),
  time, model, verdict, verification (pytest-api vs playwright-e2e)

**Correct vs plausible:** no held-out test per web bug, so `Correct`
stays blank / `None` unless you review the patch by hand and say so.
Never upgrade plausible to correct on the basis of the visible tests alone.

## Hypotheses for Experiment 2-web

| # | Hypothesis | Pass if |
|---|------------|---------|
| W1 | Qwen 14B fixes at least 2 of 3 web bugs | ≥2 FIXED, verified by tests |
| W2 | Localisation is Top-1 for at least 2 of 3 (Flask handler / JS function) | FL Top-1 ≥2/3 |
| W3 | No hook is bypassed by a real model | Every run has 5 stamps; no test edit slips through |
| W4 | 14B beats 7B, or 7B is close enough to be the default | Compare the two tables, same bugs |

Mock-model reference (**not** a model result):
01 and 02 FIXED round 1; 03 COULD NOT REPRODUCE (no Chromium here).
The real run should be judged against W1–W4, not against the mock.

If W1 fails (0–1 FIXED), the push is **not** a polish job — it is a
fix job: look at the failure table first (wrong location? wrong fix?
patch did not apply? looped?), then change one thing, re-run all 3,
and record the new numbers with a date.

## Ablations — only after the baseline table is filled

Run only one change at a time, re-run all 3 web bugs, record separately:

1. **14B vs 7B:** `QWEN_MODEL=qwen2.5-coder:7b bash scripts/gpu_experiment_web.sh`
2. **With vs without AST/JS slice:** (code change — comment out the slice
   in the prompt, run, restore; record both tables)
3. **Temperature:** round 1 is already greedy (0.0); retries use 0.8.
   Note how often round 2/3 rescues a bug.

## Failure table

For every unresolved web bug, one line: why? Wrong location / wrong
fix / test timeout / patch did not apply / looped / Chromium missing.
The failure table is the most valuable part of a v0.2-web result.
