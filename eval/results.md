# Evaluation — AI Bug-Repair Agent v0.1

**No results yet.** This table is a template only. Fill it only
after a real run, from the report in `reports/<bug>.md` and the
JSONL log in `eval/runs.jsonl`. Never claim a bug was fixed unless
a test actually ran and passed.

Definitions (from the research design):
- **pass@1** — the first (greedy, T=0) patch passes FAIL_TO_PASS and
  breaks no PASS_TO_PASS test.
- **pass@3** — at least one of 3 sampled patches passes (only if
  greedy fails).
- **Plausible** — passes the visible test suite.
- **Correct** — passes a held-out test the agent never saw, and/or
  manual review. Plausible is **not** correct; report both.
- **FL Top-1** — was the true faulty function ranked first?

| Bug | Reproduced? | FL Top-1? | Rounds | pass@1 | pass@3 | Plausible? | Correct? | Files / lines changed | Tokens in/out | Time | Model | Verdict |
|-----|-------------|-----------|--------|--------|--------|------------|----------|-----------------------|---------------|------|-------|---------|
| bug-01-boundary | | | | | | | | | | | | |
| bug-02-logic | | | | | | | | | | | | |
| bug-03-validation | | | | | | | | | | | | |
| **TOTAL (n=3)** | | | | | | | | | | | | |

## v0.2-web — WebShop Mini (template only, no results yet)

Same definitions as above. `Reproducer` is `pytest-api` for
01/02 and `playwright-e2e` for 03; `Verification` must match
the reproducer — a FIXED for 03 with API-only verification
does not count. Fill only after a real run on a machine with
Chromium installed (without a browser binary, 03 reports
COULD NOT REPRODUCE by design).

| Bug | Reproduced? | Reproducer | FL Top-1? | Rounds | pass@1 | pass@3 | Plausible? | Correct? | Files / lines changed | Tokens in/out | Time | Model | Verdict | Verification |
|-----|-------------|------------|-----------|--------|--------|--------|------------|----------|-----------------------|---------------|------|-------|---------|--------------|
| web-bug-01-cart-total | | | | | | | | | | | | | |
| web-bug-02-checkout-validation | | | | | | | | | | | | | |
| web-bug-03-add-to-cart-ui | | | | | | | | | | | | | |
| **TOTAL (n=3)** | | | | | | | | | | | | | |

Ablations (same bugs, one variable changed — run only after the
baseline above is filled in):
- No-FL baseline (issue + failing test only) vs SBFL/AST + LLM ranking
- Structured CoT (1 sentence on retry) vs direct patch
- k=1 vs k=3 sampling
- Local SLM (Qwen2.5-Coder 14B) vs 7B

Failure table — for every unresolved bug, one line saying why
(wrong location / wrong fix / test timeout / patch did not apply /
looped). The failure table is the most valuable part of a v0.1.
