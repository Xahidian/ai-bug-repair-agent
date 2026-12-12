"""The Repair Crew — deterministic hooks for the AI Bug-Repair Agent.

Textbook: AI for QA Engineers, Ch. 9 (Memory, Search and Hooks) and
Ch. 12 (Verification and Quality Gates).

    Hard rules go into hooks, soft rules into AGENTS.md.
    An instruction file is a recommendation; a hook is a
    deterministic check.

So this module is *not* prompts. It is code that runs at fixed
events and can say NO. Each hook is personified as a member of the
Repair Crew, because a recruiter (and a future you, at 2 a.m.)
remembers a character faster than a config flag:

    Librarian   — SessionStart  — remembers, so the agent need not re-read
    Gatekeeper  — PreToolUse    — blocks test edits, main, secrets, huge patches
    Inspector   — PostToolUse   — checks the code still parses after an edit
    Referee     — Stop          — no FIXED without passing tests
    Archivist   — PreCompact    — writes the 5-line handoff, or it didn't happen

Creative twist: every hook leaves a *stamp* — a one-line verdict
in the run report, e.g. ``[Gatekeeper ✓] patch touches 1 file, 0 test files``.
A run with no stamps is a run with no evidence.

All hooks are pure, deterministic, stdlib-only, and testable with
no model, no network, and no Ollama. They never call the LLM.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .fix import MAX_PATCH_FILES, MAX_PATCH_LINES, file_parses, parse_diff_files

# ---------------------------------------------------------------------------
# Core types
# ---------------------------------------------------------------------------

SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|password|secret|token)\s*=\s*['\"][^'\"]{4,}"),
    re.compile(r"sk-[A-Za-z0-9]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
)


@dataclass
class HookResult:
    """One hook's verdict. ``allowed=False`` means: stop, do not proceed."""

    hook: str          # e.g. "Gatekeeper"
    event: str         # e.g. "PreToolUse"
    allowed: bool
    message: str

    @property
    def stamp(self) -> str:
        mark = "✓" if self.allowed else "✗ BLOCKED"
        return f"[{self.hook} {mark}] {self.message}"


@dataclass
class CrewMember:
    """A hook, with a job title and a catchphrase for AGENTS.md / `crew`."""

    name: str
    event: str
    role: str
    catchphrase: str
    motto: str


CREW: list[CrewMember] = [
    CrewMember(
        "Librarian", "SessionStart",
        "Memory keeper",
        "I remember, so you don't have to re-read everything.",
        "Context is expensive. Memory is cheap — if you write it down.",
    ),
    CrewMember(
        "Gatekeeper", "PreToolUse",
        "Bouncer at the door",
        "No test edits. No main. No secrets. Pass, or stop.",
        "A prompt is a suggestion. A gate is a fact.",
    ),
    CrewMember(
        "Inspector", "PostToolUse",
        "Code inspector",
        "Show me it parses, then we'll talk.",
        "If it doesn't parse, it doesn't go to the tests.",
    ),
    CrewMember(
        "Referee", "Stop",
        "Final whistle",
        "No whistle, no win. Tests decide.",
        "Done is a test result, not a feeling.",
    ),
    CrewMember(
        "Archivist", "PreCompact",
        "Handoff writer",
        "If it's not written down, it didn't happen.",
        "The next run starts where this one ended — in five lines.",
    ),
]


def crew_card() -> str:
    """Pretty-print the crew — used by `python -m agent crew`."""
    lines = ["The Repair Crew — five hooks, five jobs, no exceptions.\n"]
    for member in CREW:
        lines.append(f"  {member.name:<11} {member.event:<13} {member.role}")
        lines.append(f"  {'':<11} “{member.catchphrase}”")
        lines.append(f"  {'':<11} {member.motto}\n")
    lines.append("  Hard rules live here, in code. Soft rules live in AGENTS.md.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 1. Librarian — SessionStart
# ---------------------------------------------------------------------------

def librarian(repo_root: Path) -> HookResult:
    """Load the run memory before any work starts.

    Reads ``eval/runs.jsonl`` (if it exists) and reports, in one line,
    how many runs came before and what the last verdict was — so the
    agent starts with history, not a blank page. Never blocks.
    """
    runs_file = Path(repo_root) / "eval" / "runs.jsonl"
    if not runs_file.exists():
        return HookResult(
            "Librarian", "SessionStart", True,
            "no previous runs — fresh notebook, first page",
        )
    try:
        runs = [
            json.loads(line) for line in runs_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except (json.JSONDecodeError, OSError):
        return HookResult(
            "Librarian", "SessionStart", True,
            "run memory is unreadable — starting fresh, flagging it",
        )
    if not runs:
        return HookResult(
            "Librarian", "SessionStart", True, "run memory is empty — fresh start",
        )
    last = runs[-1]
    fixed = sum(1 for r in runs if r.get("verdict") == "FIXED")
    return HookResult(
        "Librarian", "SessionStart", True,
        f"{len(runs)} previous run(s), {fixed} FIXED; "
        f"last: {last.get('bug_id')} → {last.get('verdict')}",
    )


# ---------------------------------------------------------------------------
# 2. Gatekeeper — PreToolUse
# ---------------------------------------------------------------------------

def gatekeeper(diff: str, suspect_files: list[str] | None = None) -> HookResult:
    """Block a patch *before* it is applied. Checks, in order:

    1. no diff at all  2. touches a test file  3. touches too many
    files  4. changes too many lines  5. smuggles a secret
    """
    if not diff or not diff.strip():
        return HookResult("Gatekeeper", "PreToolUse", False, "no diff — nothing to apply")
    files = parse_diff_files(diff)
    if not files:
        return HookResult("Gatekeeper", "PreToolUse", False, "diff has no file headers")
    if any("test" in Path(f).name or "/tests/" in f or f.startswith("tests/") for f in files):
        return HookResult(
            "Gatekeeper", "PreToolUse", False,
            f"patch touches test files: {files} — tests are evidence, not clay",
        )
    if len(files) > MAX_PATCH_FILES:
        return HookResult(
            "Gatekeeper", "PreToolUse", False,
            f"patch touches {len(files)} files (max {MAX_PATCH_FILES})",
        )
    lines_changed = sum(
        1 for line in diff.splitlines()
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    )
    if lines_changed > MAX_PATCH_LINES:
        return HookResult(
            "Gatekeeper", "PreToolUse", False,
            f"patch changes {lines_changed} lines (max {MAX_PATCH_LINES}) — fix the cause, not the file",
        )
    if suspect_files:
        outsiders = [f for f in files if f not in suspect_files]
        if outsiders:
            return HookResult(
                "Gatekeeper", "PreToolUse", False,
                f"patch touches files outside the suspect list: {outsiders}",
            )
    for pattern in SECRET_PATTERNS:
        if pattern.search(diff):
            return HookResult(
                "Gatekeeper", "PreToolUse", False,
                "patch looks like it contains a secret — tokens live in env vars, never in code",
            )
    return HookResult(
        "Gatekeeper", "PreToolUse", True,
        f"patch touches {len(files)} file(s), {lines_changed} line(s), 0 test files",
    )


# ---------------------------------------------------------------------------
# 3. Inspector — PostToolUse
# ---------------------------------------------------------------------------

def inspector(workdir: Path, changed_files: list[str]) -> HookResult:
    """After an edit, check every changed file still parses.

    This is the hook the textbook calls PostToolUse: run the check
    after every edit, mechanically, instead of asking the model
    whether it thinks the code is fine.
    """
    if not changed_files:
        return HookResult("Inspector", "PostToolUse", True, "no files changed — nothing to inspect")
    bad: list[str] = []
    for rel in changed_files:
        target = Path(workdir) / rel
        if not target.exists():
            bad.append(f"{rel} (missing)")
            continue
        # .py via ast, .js via a brace-balance check (see fix.file_parses).
        if not file_parses(target):
            bad.append(rel)
    if bad:
        return HookResult(
            "Inspector", "PostToolUse", False,
            f"these files no longer parse after the edit: {bad}",
        )
    return HookResult(
        "Inspector", "PostToolUse", True,
        f"{len(changed_files)} file(s) parse cleanly after the edit",
    )


# ---------------------------------------------------------------------------
# 4. Referee — Stop
# ---------------------------------------------------------------------------

def referee(verdict: str, failing_test_passed: bool, regression_failed: int) -> HookResult:
    """Block a FIXED verdict that has no test evidence behind it.

    The textbook's Stop hook: don't let the agent say "done"
    without running the tests. Here the whistle only blows when
    the failing test passed *and* nothing regressed.
    """
    if verdict != "FIXED":
        return HookResult(
            "Referee", "Stop", True,
            f"verdict is {verdict} — no win claimed, no whistle needed",
        )
    if not failing_test_passed:
        return HookResult(
            "Referee", "Stop", False,
            "FIXED claimed, but the failing test did not pass — whistle blown, verdict downgraded",
        )
    if regression_failed:
        return HookResult(
            "Referee", "Stop", False,
            f"FIXED claimed, but {regression_failed} regression test(s) failed — whistle blown",
        )
    return HookResult(
        "Referee", "Stop", True,
        "failing test passed, 0 regressions — FIXED stands",
    )


# ---------------------------------------------------------------------------
# 5. Archivist — PreCompact
# ---------------------------------------------------------------------------

def archivist(repo_root: Path, report: dict) -> HookResult:
    """Write the 5-line handoff before the context is compacted away.

    Saves to ``eval/memory.md`` (append-only, newest first in the
    file's head is *not* assumed — the file is a log). The next
    Librarian run reads ``eval/runs.jsonl``; a human reads this.
    """
    memory_file = Path(repo_root) / "eval" / "memory.md"
    memory_file.parent.mkdir(parents=True, exist_ok=True)
    bug_id = report.get("bug_id", "?")
    verdict = report.get("verdict", "?")
    localised = report.get("localised", "?")
    rounds = report.get("rounds", "?")
    duration = report.get("duration_s", "?")
    entry = (
        f"## {bug_id} — {verdict}\n"
        f"- Localised: {localised}\n"
        f"- Rounds: {rounds} | Duration: {duration}s\n"
        f"- Failing test passed: {report.get('failing_test_passed')} | "
        f"Regression: {report.get('regression_passed')} passed / "
        f"{report.get('regression_failed')} failed\n"
        f"- Plausible: {report.get('plausible')} | Correct (held-out): {report.get('correct')}\n\n"
    )
    existing = memory_file.read_text(encoding="utf-8") if memory_file.exists() else ""
    if not existing.startswith("# Run memory"):
        existing = "# Run memory — 5 lines per run, newest last\n\n" + existing
    memory_file.write_text(existing + entry, encoding="utf-8")
    return HookResult(
        "Archivist", "PreCompact", True,
        f"handoff for {bug_id} written to eval/memory.md — the next run starts here",
    )


# ---------------------------------------------------------------------------
# Registry — run the crew in textbook order
# ---------------------------------------------------------------------------

@dataclass
class HookLog:
    """All stamps from one run, in order."""

    stamps: list[str] = field(default_factory=list)

    def add(self, result: HookResult) -> HookResult:
        self.stamps.append(result.stamp)
        return result

    def __str__(self) -> str:
        return "\n".join(self.stamps)
