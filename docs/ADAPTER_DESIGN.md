# Project adapter — point the agent at any web app (draft, v0.3)

Prepared 10 Dec 2026, after Zahid asked whether the agent can work on
any web application (10 Dec 2026, 10:48 UTC). Status: **draft for his
decision — no code in `src/` changed yet**, per the Crew Handbook rule
"plan first, then act" and "the agent proposes, a human reviews".

## Answer in one line

Not yet on any web app. v0.2 works on the mini Flask webshop because
five things are hard-coded for it. A per-project adapter — one small
`project.yaml` per repo — swaps those five things without touching
the pipeline (reproduce → localise → propose → apply → validate →
feedback → report) or the Repair Crew hooks.

## The five hard-coded assumptions (checked in the code, 10 Dec 2026)

| # | Assumption | Where it lives | What breaks on another stack |
|---|------------|----------------|------------------------------|
| 1 | Tests run with `pytest -q <node>` | `src/agent/reproduce.py: reproduce()` — `cmd = [sys.executable, "-m", "pytest", "-q", test_node]`; `src/agent/verify.py: verify_fix()` — same pytest call for failing + regression tests | Django (`manage.py test`), Jest/Vitest (`npm test`), Spring (`mvn test`) all use a different runner and node-id format |
| 2 | Backend routes are Flask `@app.route / @app.get / @app.post` | `src/agent/web.py: route_handlers()` — only `route/get/post/put/delete/patch` attributes, first arg must be a string constant | Django `urls.py` / DRF routers, FastAPI decorators, Express `app.get()` — endpoint → handler mapping returns `{}` and localisation falls back to stack-trace scoring only |
| 3 | Backend code is Python, parsed with `ast` | `src/agent/localise.py: build_index()` (via `web.py: rank_web_suspects()`), `web.py: route_handlers()` uses `ast.parse` | JS/TS backend, Java, etc. need a different parser/slicer; the existing JS slicer (`web.py: js_functions()`, regex + brace matching) already covers frontend JS only |
| 4 | The target is a seeded demo: `examples/<target>` copied, bug seeded from `examples/<bug-id>/bug.yaml` | `src/agent/cli.py: run_pipeline()` — `load_bug()`, `seed_bug()`, `shutil.copytree(root / "examples" / bug.get("target", "target"))` | A real repo has no `bug.yaml`, no seed step, and no `examples/` copy — the agent needs a repo path, a failing test id, and an install step instead |
| 5 | No install / build / serve step | Nothing in `cli.py` installs dependencies or starts the app; the Flask demo needs none beyond `pip install flask` | Django needs `pip install -r requirements.txt` (+ migrations / test DB); React needs `npm install` (+ build); E2E needs the app actually running |

What does **not** need to change: the pipeline order, the max-3-rounds
feedback loop, the Gatekeeper/Inspector/Referee rules (no test edits,
no secrets, no FIXED without passing tests), the mock-model mode, or
the report format (`reports/<bug-id>.md`, `eval/runs.jsonl`).

## The adapter: one `project.yaml` per repo

```yaml
# project.yaml — one per target repo, kept at that repo's root (or
# passed with --project). Lists only, never a shell string: the
# model never gets a raw shell (see reproduce.py: run_tests).
name: webshop-mini
language: python            # python | javascript | typescript | java ...
framework: flask            # flask | django | fastapi | express | react ...
repo: ./examples/webshop-mini   # path to the target checkout
install:                    # run once, in a disposable copy, before reproduce
  - [python, -m, pip, install, -r, requirements.txt]
test:                       # how to run ONE failing test; {test} is substituted
  - [python, -m, pytest, -q, "{test}"]
regression:                 # optional; defaults to the test command with the regression file(s)
  - [python, -m, pytest, -q, "{test}"]
serve: null                 # optional; command that starts the app for E2E, e.g. [python, app.py]
routes: flask               # flask | django | fastapi | express | none
parser: python-ast          # python-ast | js-regex (already in web.py) | none
```

New CLI shape (proposed, not built): `python -m agent run
--project <path/to/project.yaml> --test <failing-test-id>
[--regression <test-file>] [--mock-model]`. The seeded-demo path
(`--bug <id>`) stays exactly as it is, so all 46 existing tests keep
passing and Experiment 2 (GPU, `docs/EXPERIMENT_WEB.md`) is unaffected.

## Worked example 1 — webshop-mini through the adapter (validation test)

Same bug, same result expected — this is how the adapter is proven
before it ever touches a real repo:

```yaml
name: webshop-mini
language: python
framework: flask
repo: ./examples/webshop-mini
install: []
test: [python, -m, pytest, -q, "{test}"]
routes: flask
parser: python-ast
# bug: web-bug-01-cart-total
# test: tests/test_api.py::test_cart_total_two_items
# regression: tests/test_api.py
# expected: FIXED, round 1, mock model — same as the seeded run today
```

If this run does **not** reproduce the seeded result, the adapter is
wrong, not the bug. Fix the adapter, re-run, record both tables.

## Worked example 2 — a Django + React app (template)

```yaml
name: example-django-react-app
language: python         # backend; frontend is javascript
framework: django
repo: ./path/to/app
install:
  - [python, -m, pip, install, -r, requirements.txt]
  - [npm, install]
test: [python, manage.py, test, "{test}"]
regression: tests/
routes: django    # NEW — needs a Django route mapper (urls.py / DRF routers)
parser: python-ast
```

What the adapter still **cannot** do, even after this work (honest
scope, same limits as v0.2): no tests → no reproduce → no run; a bug
needing a DB migration, auth/session state, or a multi-file change is
out of scope; a bug only visible in production is out of scope.
Django route mapping is the one genuinely new code piece — estimate:
one small module (~100 lines, same size as `route_handlers()`), plus
tests, before any real Django bug is attempted.

## Suggested order

1. Build the adapter + `project.yaml` loader, validate on
   webshop-mini (Worked example 1 — must match the seeded result).
2. Add a Django route mapper, with a test on a real Django URLconf.
3. Only then: one real-app bug, mock model first, then a real
   open model on GPU.
4. Record it in `eval/results.md` — never upgrade plausible to
   correct on visible tests alone.
