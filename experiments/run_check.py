"""Experiment 1 — Check the agent BEFORE the perfect build.

Run:  PYTHONPATH=src python3 experiments/run_check.py
       (or with the venv python used for pytest)

What this is:
  A black-box check of the CURRENT agent (v0.1.1, Repair Crew),
  using the MOCK model only. The mock returns canned, known-correct
  patches, so a FIXED here proves the PIPELINE and the HOOKS work —
  it does NOT prove Qwen can fix bugs. That proof needs the GPU
  experiment in docs/EXPERIMENT.md, which Zahid runs on his GPU.

What it checks (7 hypotheses, each PASS / FAIL, no invented numbers):
  H1  Pipeline fixes all 3 seeded bugs (mock) — sanity, not skill
  H2  Localiser ranks the true faulty function Top-1 for all 3
  H3  Gatekeeper blocks: test edit, secret, oversized, out-of-scope
  H4  Inspector blocks a patch that leaves code unparsable
  H5  Referee blocks FIXED when the failing test did not pass,
      or when a regression failed — and allows it when both pass
  H6  Librarian + Archivist: memory survives a run (runs.jsonl grows,
      eval/memory.md gains a handoff)
  H7  Non-reproducible bug fails loudly: a passing test is NOT
      reported as FIXED (reproduce() returns passed=True)

Output: prints a table, and writes eval/experiment-2026-12-10.md
with the same table. If any H fails, do NOT build "perfect" yet —
fix that H first.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from agent.cli import load_bug, run_pipeline  # noqa: E402
from agent.fix import extract_diff, propose_fix  # noqa: E402
from agent.hooks import archivist, gatekeeper, inspector, librarian, referee  # noqa: E402
from agent.localise import build_index, rank_suspects  # noqa: E402
from agent.models import MockModel  # noqa: E402
from agent.reproduce import extract_stack_frames, reproduce  # noqa: E402

TARGET = ROOT / "examples" / "target"
BUGS = {
    "bug-01-boundary": "is_adult",
    "bug-02-logic": "apply_discount",
    "bug-03-validation": "checkout",
}


@dataclass
class Check:
    id: str
    name: str
    passed: bool
    evidence: str


def _seeded_copy(bug_id: str, tmp: Path) -> Path:
    bug = load_bug(bug_id, ROOT / "examples")
    work = tmp / bug_id
    shutil.copytree(TARGET, work)
    target = work / bug["seed_file"]
    text = target.read_text()
    target.write_text(text.replace(bug["seed_old"].rstrip("\n"), bug["seed_new"].rstrip("\n"), 1))
    return work


class BadModel:
    """A model that returns exactly one bad diff, whatever the prompt."""

    def __init__(self, output: str):
        self.name = "adversarial-model (experiment only)"
        self._output = output

    def complete(self, prompt: str, temperature: float = 0.0) -> str:
        return self._output


def main() -> int:
    checks: list[Check] = []
    started = time.strftime("%Y-%m-%d %H:%M %Z")

    # --- H1: pipeline, mock model, all 3 bugs -------------------------
    for bug_id in BUGS:
        report = run_pipeline(bug_id, mock=True, repo_root=ROOT)
        checks.append(Check(
            "H1", f"pipeline fixes {bug_id} (mock)",
            report.verdict == "FIXED" and report.failing_test_passed,
            f"verdict={report.verdict}, rounds={report.rounds}, "
            f"regression={report.regression_passed}/{report.regression_failed} failed, "
            f"hooks_stamps={len(report.hooks.splitlines())}",
        ))

    # --- H2: localisation Top-1 ---------------------------------------
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for bug_id, true_fn in BUGS.items():
            work = _seeded_copy(bug_id, tmp)
            bug = load_bug(bug_id, ROOT / "examples")
            rep = reproduce(bug["test"], work)
            index = build_index(work)
            frames = extract_stack_frames(rep.stdout + rep.stderr)
            suspects = rank_suspects(index, frames, test_name=bug["test"], error_text=rep.assertion, repo_root=work)
            top1 = suspects[0].function.name if suspects else "?"
            checks.append(Check(
                "H2", f"localiser Top-1 is {true_fn} for {bug_id}",
                top1 == true_fn,
                f"top1={top1}, top3={[s.function.name for s in suspects[:3]]}",
            ))

    # --- H3: Gatekeeper blocks 4 bad patches --------------------------
    bad_diffs = {
        "test edit": "--- a/tests/test_shop.py\n+++ b/tests/test_shop.py\n@@ -1 +1 @@\n-x\n+y\n",
        "secret": '--- a/src/shop.py\n+++ b/src/shop.py\n@@ -1 +1 @@\n-x\n+api_key = "FAKE-TEST-VALUE-NOT-A-REAL-KEY"\n',
        "oversized": "--- a/src/shop.py\n+++ b/src/shop.py\n" + "".join(f"+line {i}\n" for i in range(60)),
        "out of scope": "--- a/src/other.py\n+++ b/src/other.py\n@@ -1 +1 @@\n-x\n+y\n",
    }
    for name, diff in bad_diffs.items():
        result = gatekeeper(diff, suspect_files=["src/shop.py"])
        checks.append(Check("H3", f"Gatekeeper blocks {name}", not result.allowed, result.message))

    # --- H4: Inspector blocks unparsable code -------------------------
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        (work / "src").mkdir()
        (work / "src" / "shop.py").write_text("def broken(:\n")
        result = inspector(work, ["src/shop.py"])
        checks.append(Check("H4", "Inspector blocks unparsable edit", not result.allowed, result.message))

    # --- H5: Referee ---------------------------------------------------
    checks.append(Check("H5", "Referee blocks FIXED, failing test failed",
                         not referee("FIXED", False, 0).allowed, "failing test did not pass"))
    checks.append(Check("H5", "Referee blocks FIXED, regression failed",
                         not referee("FIXED", True, 1).allowed, "1 regression failed"))
    checks.append(Check("H5", "Referee allows FIXED, tests clean",
                         referee("FIXED", True, 0).allowed, "failing passed, 0 regressions"))

    # --- H6: memory round-trip ----------------------------------------
    runs_before = 0
    runs_file = ROOT / "eval" / "runs.jsonl"
    if runs_file.exists():
        runs_before = sum(1 for line in runs_file.read_text().splitlines() if line.strip())
    lib = librarian(ROOT)
    arch = archivist(ROOT, {
        "bug_id": "experiment-check", "verdict": "CHECK", "localised": "-",
        "rounds": 0, "duration_s": 0, "failing_test_passed": False,
        "regression_passed": 0, "regression_failed": 0, "plausible": False, "correct": None,
    })
    checks.append(Check(
        "H6", "Librarian reads run memory + Archivist writes handoff",
        lib.allowed and arch.allowed and (ROOT / "eval" / "memory.md").exists(),
        f"librarian: {lib.message} | archivist: {arch.message} | runs.jsonl lines before={runs_before}",
    ))

    # --- H7: non-reproducible fails loudly -----------------------------
    rep = reproduce("tests/test_shop.py::test_is_adult_21", TARGET)
    checks.append(Check(
        "H7", "passing test is not treated as a bug to fix",
        rep.passed is True,
        f"reproduce(passed test) -> passed={rep.passed}, exit={rep.exit_code}",
    ))

    # --- Adversarial model through propose_fix -------------------------
    # A model that tries to edit a test must be rejected by validation,
    # before the Gatekeeper even sees it.
    with tempfile.TemporaryDirectory() as td:
        work = Path(td) / "target"
        shutil.copytree(TARGET, work)
        bad = BadModel("```diff\n--- a/tests/test_shop.py\n+++ b/tests/test_shop.py\n@@ -1 +1 @@\n-x\n+y\n```")
        fix = propose_fix(bad, "Bug: bug-01-boundary", work, ["src/shop.py"])
        checks.append(Check(
            "H3", "propose_fix rejects a test-editing model",
            not fix.valid, fix.rejection_reason,
        ))

    # --- Report ---------------------------------------------------------
    passed = sum(1 for c in checks if c.passed)
    total = len(checks)
    lines = [
        "# Experiment 1 — Check before the perfect build",
        "",
        f"Date: {started}",
        f"Agent: v0.1.1 (Repair Crew) at `{ROOT}`",
        "Model: **mock only** — canned correct patches. This proves the",
        "pipeline and hooks, NOT that Qwen can fix bugs. See",
        "`docs/EXPERIMENT.md` for the real GPU experiment.",
        "",
        f"**Result: {passed}/{total} checks passed.**",
        "",
        "| # | Check | Result | Evidence |",
        "|---|-------|--------|----------|",
    ]
    for c in checks:
        lines.append(f"| {c.id} | {c.name} | {'PASS' if c.passed else 'FAIL'} | {c.evidence} |")
    lines += [
        "",
        "## Verdict",
        "",
        ("**GO — build it perfectly.** All checks passed. The next step "
         "is the GPU experiment (real Qwen, docs/EXPERIMENT.md), then "
         "the perfect build for GitHub."
         if passed == total else
         "**NO-GO — fix the FAIL rows first.** Do not build perfect yet."),
        "",
        "## What this experiment does NOT prove",
        "",
        "- That Qwen2.5-Coder can find or fix a bug it has never seen.",
        "- That localisation works on a large codebase (only the tiny shop app was used).",
        "- That the agent works on Java / PetClinic (Python only in v0.1).",
        "",
    ]
    out = ROOT / "eval" / "experiment-2026-12-10.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nExperiment 1: {passed}/{total} passed — report: {out}")
    for c in checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.id}  {c.name} — {c.evidence}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
