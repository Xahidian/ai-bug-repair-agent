You are fixing a bug. Return ONLY a unified diff (```diff ... ```), no explanation outside the diff.
Bug: {bug_id} — {description}
Failing test: {test_name}
Failure: {failure}
Suspect locations:
{suspects}
Relevant code:
{code}
{extra_context}Rules: change the smallest amount of code that fixes the cause; do not edit tests; do not rename public methods; do not hard-code test values.
{previous_attempt}
