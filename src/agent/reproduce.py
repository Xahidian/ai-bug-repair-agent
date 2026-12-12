"""Reproduce a failing test.

Runs pytest in a disposable copy of the target repo and captures the
failure. If the test passes, reproduction failed and the run stops —
the agent never invents a bug.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_TIMEOUT = 120  # seconds per test run


@dataclass
class TestResult:
    """Outcome of one pytest run."""

    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    passed: bool
    failed_tests: list[str] = field(default_factory=list)
    assertion: str = ""
    stack_trace: str = ""


_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+)')


def run_tests(
    cmd: list[str],
    cwd: Path,
    timeout: int = DEFAULT_TIMEOUT,
) -> TestResult:
    """Run a test command and capture its output.

    ``cmd`` is a list, never a shell string — the model never gets a
    raw shell, and neither does this function.
    """
    start = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out, err, code = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        code = 124
    duration = time.monotonic() - start
    combined = out + "\n" + err
    return TestResult(
        exit_code=code,
        stdout=out,
        stderr=err,
        duration_s=duration,
        passed=code == 0,
        failed_tests=_failed_tests(combined),
        assertion=_assertion(combined),
        stack_trace=_stack_trace(combined),
    )


def reproduce(
    test_node: str,
    repo_root: Path,
    timeout: int = DEFAULT_TIMEOUT,
) -> TestResult:
    """Run one pytest node, e.g. ``tests/test_shop.py::test_total``."""
    cmd = [sys.executable, "-m", "pytest", "-q", test_node]
    return run_tests(cmd, cwd=repo_root, timeout=timeout)


def _failed_tests(text: str) -> list[str]:
    """Test node ids after a FAILED line, e.g. ``FAILED tests/...``."""
    found = re.findall(r"FAILED\s+(\S+)", text)
    return found


def _assertion(text: str) -> str:
    """Shortest assertion line, e.g. ``assert 59.9 == 49.9``."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("assert ") or stripped.startswith("AssertionError"):
            return stripped
    # Fallback: the last non-empty line of the failure summary.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _stack_trace(text: str) -> str:
    """Last 50 lines — enough for localisation, truncated by design."""
    lines = text.splitlines()
    return "\n".join(lines[-50:])


def extract_stack_frames(text: str) -> list[dict[str, str | int]]:
    """Parse ``File "path", line N`` pairs, in order, top frame first."""
    frames: list[dict[str, str | int]] = []
    for match in _FRAME_RE.finditer(text):
        frames.append({"path": match.group(1), "line": int(match.group(2))})
    return frames
