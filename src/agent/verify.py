"""Verify a fix: apply the patch to a disposable copy, re-run tests.

A fix counts as verified ONLY if the failing test passes AND no
related test that passed before now fails. Plausible (passes the
visible tests) and correct (passes the held-out test too) are
reported separately — see eval/results.md.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from .fix import apply_diff_to_text
from .reproduce import TestResult, run_tests


@dataclass
class Verification:
    """Outcome of verifying one patch."""

    failing_test_passed: bool
    regression_passed: int
    regression_failed: int
    regression_total: int
    verified: bool
    failing_result: TestResult | None = None
    regression_result: TestResult | None = None


def verify_fix(
    diff: str,
    workdir: Path,
    failing_test: str,
    regression_tests: list[str],
    timeout: int = 120,
) -> Verification:
    """Apply ``diff`` in ``workdir`` (already a disposable copy), then test."""
    from .fix import parse_diff_files

    for rel in parse_diff_files(diff):
        target = workdir / rel
        patched = apply_diff_to_text(target.read_text(encoding="utf-8"), diff)
        if patched is None:
            return Verification(False, 0, 0, 0, False)
        target.write_text(patched, encoding="utf-8")

    failing = run_tests([sys.executable, "-m", "pytest", "-q", failing_test], cwd=workdir, timeout=timeout)
    # A run where every test was SKIPPED exits 0 — but nothing was
    # verified. That is the Playwright case: the E2E test is skipped
    # when no browser is installed, so a UI fix must NOT count as
    # verified on a skip. Only a run with >= 1 passed test counts.
    failing_output = failing.stdout + failing.stderr
    if failing.passed and " skipped" in failing_output and " passed" not in failing_output:
        failing = TestResult(
            exit_code=failing.exit_code,
            stdout=failing.stdout,
            stderr=failing.stderr,
            duration_s=failing.duration_s,
            passed=False,
            failed_tests=failing.failed_tests,
            assertion="failing test was skipped (nothing ran) — not verified",
            stack_trace=failing.stack_trace,
        )
    regression = TestResult(exit_code=0, stdout="", stderr="", duration_s=0.0, passed=True)
    passed = failed = 0
    if regression_tests:
        regression = run_tests(
            [sys.executable, "-m", "pytest", "-q", *regression_tests],
            cwd=workdir,
            timeout=timeout,
        )
        # Count passed/failed from pytest's short summary, if present.
        import re

        m = re.search(r"(\d+) passed", regression.stdout + regression.stderr)
        passed = int(m.group(1)) if m else (0 if not regression.passed else len(regression_tests))
        m2 = re.search(r"(\d+) failed", regression.stdout + regression.stderr)
        failed = int(m2.group(1)) if m2 else 0
    verified = failing.passed and failed == 0
    return Verification(
        failing_test_passed=failing.passed,
        regression_passed=passed,
        regression_failed=failed,
        regression_total=passed + failed,
        verified=verified,
        failing_result=failing,
        regression_result=regression,
    )
