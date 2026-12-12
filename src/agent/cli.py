"""CLI: python -m agent run --bug <id> [--model local] [--mock-model]

Fixed pipeline: reproduce -> localise -> propose -> apply -> validate
-> feedback (max 3 rounds) -> report. Exit codes: 0 = fix verified,
1 = fix failed verification, 2 = could not reproduce / invalid input,
3 = model error. Runs in a disposable copy, never on the main checkout.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .fix import build_prompt, propose_fix
from .hooks import HookLog, archivist, gatekeeper, inspector, librarian, referee
from .localise import build_index, rank_suspects
from .models import DEFAULT_MODEL, MockModel, OllamaModel
from .reproduce import extract_stack_frames, reproduce
from .verify import verify_fix
from .web import (
    build_web_suspects,
    endpoints_in_test,
    extract_test_function_source,
    reproduce_web,
    web_prompt_context,
)

MAX_ROUNDS = 3
BASE = Path(__file__).resolve().parent.parent.parent  # repo root when installed / run from src


@dataclass
class RunReport:
    """One run, logged as JSONL and as a Markdown report."""

    bug_id: str
    model: str
    reproduced: bool
    localised: str
    rounds: int
    patch_applied: bool
    failing_test_passed: bool
    regression_passed: int
    regression_failed: int
    plausible: bool
    correct: bool | None  # None = held-out test not run / not available
    duration_s: float
    verdict: str  # FIXED / NOT FIXED / COULD NOT REPRODUCE
    hooks: str = ""  # Repair Crew stamps, one per line, in order
    reproducer: str = "pytest"  # v0.2-web: "pytest-api" | "playwright-e2e" | ...
    verification: str = "pytest"  # v0.2-web: what actually verified the fix


def load_bug(bug_id: str, examples_dir: Path) -> dict:
    """Load examples/<bug_id>/bug.yaml (a tiny hand-rolled parser).

    bug.yaml is deliberately simple — key: value lines only, plus a
    ``seed_old`` / ``seed_new`` pair — so the agent needs no YAML
    dependency.
    """
    path = examples_dir / bug_id / "bug.yaml"
    if not path.exists():
        raise SystemExit(f"unknown bug id: {bug_id} (no {path})")
    data: dict[str, str] = {}
    key: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if line.startswith("  ") and key in {"seed_old", "seed_new"}:
            data[key] = data.get(key, "") + line[2:] + "\n"
            continue
        if ":" in line:
            key, _, value = line.partition(":")
            data[key.strip()] = value.strip()
    return data


def seed_bug(workdir: Path, bug: dict) -> None:
    """Apply the seeded bug to the disposable copy (string replacement)."""
    target = workdir / bug["seed_file"]
    text = target.read_text(encoding="utf-8")
    old = bug["seed_old"].rstrip("\n")
    if old not in text:
        raise SystemExit(f"seed bug does not apply: {bug['seed_old']!r} not in {bug['seed_file']}")
    target.write_text(text.replace(old, bug["seed_new"].rstrip("\n"), 1), encoding="utf-8")


def run_pipeline(
    bug_id: str,
    model_name: str = DEFAULT_MODEL,
    mock: bool = False,
    dry_run: bool = False,
    repo_root: Path | None = None,
) -> RunReport:
    """Run the full pipeline for one seeded bug. Returns the report."""
    root = repo_root or BASE
    examples_dir = root / "examples"
    bug = load_bug(bug_id, examples_dir)
    model = MockModel() if mock else OllamaModel(name=model_name)
    model_label = model.name
    start = time.monotonic()
    print(f"Bug: {bug_id} — {bug['description']}")
    print(f"Model: {model_label}")
    # Repair Crew, SessionStart: the Librarian remembers past runs.
    hook_log = HookLog()
    print(hook_log.add(librarian(root)).stamp)

    if dry_run:
        print("[dry-run] would: copy examples/target, seed the bug, reproduce, localise, propose, validate")
        return RunReport(bug_id, model_label, False, "", 0, False, False, 0, 0, False, None, 0.0, "DRY RUN")

    workdir = Path(tempfile.mkdtemp(prefix=f"agent-{bug_id}-"))
    try:
        # Never copy __pycache__: a stale .pyc (same-second mtime) can
        # make Python run the old bytecode after a patch — Experiment 1
        # caught this as flaky bug-02 runs (round 1 failed, round 2 passed,
        # same patch). Fresh bytecode only, in every disposable copy.
        _ignore_pycache = shutil.ignore_patterns("__pycache__", "*.pyc")
        is_web = bug.get("target") == "webshop-mini"
        reproducer_kind = bug.get("reproducer", "api") if is_web else "api"
        reproducer = "pytest"
        verification = "pytest"
        shutil.copytree(
            root / "examples" / bug.get("target", "target"),
            workdir, dirs_exist_ok=True, ignore=_ignore_pycache,
        )
        seed_bug(workdir, bug)
        failing_test = bug["test"]
        regression = [bug["regression"]] if bug.get("regression") else []

        # 1. Reproduce. Web bugs use their configured reproducer:
        # a pytest API test, or a Playwright E2E test for UI bugs.
        if is_web:
            web_rep = reproduce_web(
                failing_test, workdir,
                kind=reproducer_kind, e2e_test=bug.get("e2e_test", ""),
            )
            rep = web_rep.result
            reproducer = web_rep.reproducer
            verification = (
                "playwright-e2e" if web_rep.e2e_available and reproducer_kind == "e2e"
                else "pytest-api"
            )
            print(f"Reproduce ({reproducer}): exit={rep.exit_code} assertion={rep.assertion!r}")
            if reproducer_kind == "e2e" and not web_rep.e2e_available:
                # No browser here: a UI bug cannot be reproduced, and
                # the API tests cannot see it either. Stop honestly —
                # never claim a UI fix from API tests alone.
                print(f"  {web_rep.e2e_note}")
                return _finish(
                    bug_id, model_label, start, False, "", 0, False,
                    "COULD NOT REPRODUCE", hook_log=hook_log,
                    reproducer=reproducer, verification="e2e unavailable",
                )
        else:
            rep = reproduce(failing_test, workdir)
            print(f"Reproduce: exit={rep.exit_code} assertion={rep.assertion!r}")
        if rep.passed:
            return _finish(
                bug_id, model_label, start, False, "", 0, False,
                "COULD NOT REPRODUCE", hook_log=hook_log,
                reproducer=reproducer, verification=verification,
            )

        # 2. Localise. v0.1: stack trace + AST index. Web bugs: also
        # map the endpoint in the failing test to its Flask handler
        # (and, for E2E tests, the clicked element to its JS function).
        extra_context = ""
        if is_web:
            test_path = workdir / failing_test.split("::")[0]
            test_source = test_path.read_text(encoding="utf-8") if test_path.exists() else ""
            suspects = build_web_suspects(workdir, failing_test, test_source, rep)
            js_slice = next(
                (s.code_slice for s in suspects if s.function.path.endswith(".js")), ""
            )
            handler = next(
                (s.function.name for s in suspects if not s.function.path.endswith(".js")), ""
            )
            extra_context = web_prompt_context(
                endpoints_in_test(extract_test_function_source(test_source, failing_test)),
                handler, js_slice,
            )
        else:
            index = build_index(workdir)
            frames = extract_stack_frames(rep.stdout + rep.stderr)
            suspects = rank_suspects(index, frames, test_name=failing_test, error_text=rep.assertion, repo_root=workdir)
        for i, s in enumerate(suspects, 1):
            print(f"  {i}. {s.function.path}::{s.function.name} (line {s.function.start_line}, score {s.score}) — {'; '.join(s.reasons)}")
        localised = suspects[0].function.name if suspects else ""
        suspect_files = sorted({s.function.path for s in suspects})

        # 3-6. Propose -> apply -> validate, with feedback (max 3 rounds).
        previous_patch = ""
        previous_failure = ""
        for round_no in range(1, MAX_ROUNDS + 1):
            temperature = 0.0 if round_no == 1 else 0.8
            prompt = build_prompt(
                bug_id, bug["description"], failing_test,
                f"{rep.assertion}\n{rep.stack_trace}",
                suspects, previous_patch, previous_failure,
                extra_context=extra_context,
            )
            try:
                fix = propose_fix(model, prompt, workdir, suspect_files, temperature=temperature)
            except RuntimeError as exc:
                print(f"Model error: {exc}")
                return _finish(bug_id, model_label, start, True, localised, round_no - 1, False, "MODEL ERROR", hook_log=hook_log, reproducer=reproducer, verification=verification)
            if not fix.valid:
                print(f"Round {round_no}: patch rejected — {fix.rejection_reason}")
                previous_patch, previous_failure = fix.diff, fix.rejection_reason
                continue
            # Repair Crew, PreToolUse: the Gatekeeper checks the patch
            # *before* it is applied — a second, independent gate.
            gate = hook_log.add(gatekeeper(fix.diff, suspect_files))
            print(gate.stamp)
            if not gate.allowed:
                previous_patch, previous_failure = fix.diff, gate.message
                continue
            # Validate on a fresh copy so a failed patch never pollutes the next round.
            check_dir = Path(tempfile.mkdtemp(prefix=f"agent-{bug_id}-check-"))
            try:
                shutil.copytree(workdir, check_dir, dirs_exist_ok=True, ignore=_ignore_pycache)
                ver = verify_fix(fix.diff, check_dir, failing_test, regression)
                # Repair Crew, PostToolUse: the Inspector checks the
                # patched code still parses, after the edit.
                print(hook_log.add(inspector(check_dir, fix.files_changed)).stamp)
            finally:
                shutil.rmtree(check_dir, ignore_errors=True)
            print(
                f"Round {round_no}: failing test {'PASSED' if ver.failing_test_passed else 'FAILED'}, "
                f"regression {ver.regression_passed} passed / {ver.regression_failed} failed"
            )
            if ver.verified:
                return _finish(
                    bug_id, model_label, start, True, localised, round_no, True,
                    "FIXED", failing_passed=True,
                    reg_passed=ver.regression_passed, reg_failed=ver.regression_failed,
                    patch=fix.diff, hook_log=hook_log,
                    reproducer=reproducer, verification=verification,
                )
            previous_patch = fix.diff
            previous_failure = (
                ver.failing_result.stdout + ver.failing_result.stderr
                if ver.failing_result
                else "verification failed"
            )
        return _finish(bug_id, model_label, start, True, localised, MAX_ROUNDS, False, "NOT FIXED", hook_log=hook_log, reproducer=reproducer, verification=verification)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _finish(
    bug_id: str,
    model: str,
    start: float,
    reproduced: bool,
    localised: str,
    rounds: int,
    patch_applied: bool,
    verdict: str,
    failing_passed: bool = False,
    reg_passed: int = 0,
    reg_failed: int = 0,
    patch: str = "",
    hook_log: HookLog | None = None,
    reproducer: str = "pytest",
    verification: str = "pytest",
) -> RunReport:
    # Repair Crew, Stop: the Referee can downgrade a FIXED verdict
    # that has no test evidence behind it — never the other way round.
    if hook_log is not None:
        check = hook_log.add(referee(verdict, failing_passed, reg_failed))
        print(check.stamp)
        if not check.allowed and verdict == "FIXED":
            verdict = "NOT FIXED"
    duration = time.monotonic() - start
    plausible = failing_passed and reg_failed == 0
    # "Correct" needs a held-out test the agent never saw. v0.1 has
    # none per bug, so it stays None — never claim correct from
    # plausible alone. See eval/results.md.
    report = RunReport(
        bug_id=bug_id,
        model=model,
        reproduced=reproduced,
        localised=localised,
        rounds=rounds,
        patch_applied=patch_applied,
        failing_test_passed=failing_passed,
        regression_passed=reg_passed,
        regression_failed=reg_failed,
        plausible=plausible,
        correct=None,
        duration_s=round(duration, 1),
        verdict=verdict,
        hooks=str(hook_log) if hook_log is not None else "",
        reproducer=reproducer,
        verification=verification,
    )
    # Repair Crew, PreCompact: the Archivist writes the handoff
    # before this run's context is forgotten.
    if hook_log is not None:
        print(hook_log.add(archivist(BASE, asdict(report))).stamp)
        report.hooks = str(hook_log)
    _write_report(report, patch)
    print(f"Verdict: {verdict} ({duration:.1f}s, model {model})")
    return report


def _write_report(report: RunReport, patch: str) -> None:
    """Append one JSONL line to eval/runs.jsonl and a Markdown report."""
    root = BASE
    runs_file = root / "eval" / "runs.jsonl"
    runs_file.parent.mkdir(parents=True, exist_ok=True)
    with runs_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(asdict(report)) + "\n")
    reports_dir = root / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    md = (
        f"# Run: {report.bug_id}\n\n"
        f"- Verdict: **{report.verdict}**\n"
        f"- Model: {report.model}\n"
        f"- Reproduced: {report.reproduced}\n"
        f"- Reproducer: {report.reproducer} | Verification: {report.verification}\n"
        f"- Localised: {report.localised}\n"
        f"- Rounds: {report.rounds}\n"
        f"- Failing test passed: {report.failing_test_passed}\n"
        f"- Regression: {report.regression_passed} passed / {report.regression_failed} failed\n"
        f"- Plausible: {report.plausible} | Correct (held-out): {report.correct}\n"
        f"- Duration: {report.duration_s}s\n\n"
        "## Repair Crew — hooks\n\n"
        f"{report.hooks or '_No hook stamps — this run predates the Crew._'}\n\n"
        "## Patch\n\n"
        f"```diff\n{patch}\n```\n"
    )
    (reports_dir / f"{report.bug_id}.md").write_text(md, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(prog="agent", description="AI Bug-Repair Agent v0.2-web")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the agent on one seeded bug")
    run.add_argument("--bug", required=True, help="bug id, e.g. bug-01-boundary")
    run.add_argument("--model", default=os.environ.get("QWEN_MODEL", DEFAULT_MODEL),
                     help="Ollama model name (default: env QWEN_MODEL or qwen2.5-coder:14b)")
    run.add_argument("--mock-model", action="store_true",
                     help="use the canned mock model (tests the pipeline, no GPU/Ollama needed)")
    run.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    sub.add_parser("crew", help="meet the Repair Crew — the five hooks")
    args = parser.parse_args(argv)

    if args.command == "crew":
        from .hooks import crew_card

        print(crew_card())
        return 0
    if args.command == "run":
        report = run_pipeline(args.bug, model_name=args.model, mock=args.mock_model, dry_run=args.dry_run)
        return {"FIXED": 0, "DRY RUN": 0, "NOT FIXED": 1, "COULD NOT REPRODUCE": 2, "MODEL ERROR": 3}[report.verdict]
    return 2


if __name__ == "__main__":
    sys.exit(main())
