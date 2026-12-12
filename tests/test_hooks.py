"""Tests for the Repair Crew (hooks). No model, no network, no Ollama."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from agent.hooks import (
    CREW,
    HookLog,
    archivist,
    crew_card,
    gatekeeper,
    inspector,
    librarian,
    referee,
)

GOOD_DIFF = (
    "--- a/src/shop.py\n+++ b/src/shop.py\n"
    "@@ -10,3 +10,3 @@\n def is_adult(age: int) -> bool:\n"
    "-    return age > 18\n+    return age >= 18\n"
)
TEST_DIFF = (
    "--- a/tests/test_shop.py\n+++ b/tests/test_shop.py\n"
    "@@ -1 +1 @@\n-x\n+y\n"
)


def test_crew_has_five_members_with_events():
    assert [m.name for m in CREW] == ["Librarian", "Gatekeeper", "Inspector", "Referee", "Archivist"]
    assert {m.event for m in CREW} == {"SessionStart", "PreToolUse", "PostToolUse", "Stop", "PreCompact"}
    assert all(m.catchphrase for m in CREW)


def test_crew_card_names_everyone():
    card = crew_card()
    for name in ["Librarian", "Gatekeeper", "Inspector", "Referee", "Archivist"]:
        assert name in card


def test_librarian_fresh_repo(tmp_path):
    result = librarian(tmp_path)
    assert result.allowed is True
    assert "fresh" in result.message


def test_librarian_remembers_previous_runs(tmp_path):
    (tmp_path / "eval").mkdir()
    (tmp_path / "eval" / "runs.jsonl").write_text(
        '{"bug_id": "bug-01-boundary", "verdict": "FIXED"}\n'
        '{"bug_id": "bug-02-logic", "verdict": "NOT FIXED"}\n'
    )
    result = librarian(tmp_path)
    assert result.allowed is True
    assert "2 previous" in result.message
    assert "1 FIXED" in result.message


def test_gatekeeper_allows_good_patch():
    result = gatekeeper(GOOD_DIFF, suspect_files=["src/shop.py"])
    assert result.allowed is True
    assert "0 test files" in result.message
    assert result.stamp.startswith("[Gatekeeper ✓]")


def test_gatekeeper_blocks_test_edits():
    result = gatekeeper(TEST_DIFF)
    assert result.allowed is False
    assert "test" in result.message


def test_gatekeeper_blocks_secrets():
    diff = GOOD_DIFF + "+api_key = 'FAKE-TEST-VALUE-NOT-A-REAL-KEY'\n"
    # Secret check runs on the diff text; use a diff that carries one.
    sneaky = "--- a/src/shop.py\n+++ b/src/shop.py\n@@ -1 +1 @@\n-x\n+api_key = \"FAKE-TEST-VALUE-NOT-A-REAL-KEY\"\n"
    result = gatekeeper(sneaky, suspect_files=["src/shop.py"])
    assert result.allowed is False
    assert "secret" in result.message


def test_inspector_blocks_unparsable_edit(tmp_path):
    bad = tmp_path / "src"
    bad.mkdir()
    (bad / "shop.py").write_text("def broken(:\n")
    result = inspector(tmp_path, ["src/shop.py"])
    assert result.allowed is False


def test_referee_blocks_fixed_without_evidence():
    assert referee("FIXED", False, 0).allowed is False
    assert referee("FIXED", True, 1).allowed is False
    assert referee("FIXED", True, 0).allowed is True
    assert referee("NOT FIXED", False, 0).allowed is True


def test_archivist_writes_five_line_handoff(tmp_path):
    report = {
        "bug_id": "bug-01-boundary", "verdict": "FIXED", "localised": "is_adult",
        "rounds": 1, "duration_s": 12.3, "failing_test_passed": True,
        "regression_passed": 9, "regression_failed": 0,
        "plausible": True, "correct": None,
    }
    result = archivist(tmp_path, report)
    assert result.allowed is True
    text = (tmp_path / "eval" / "memory.md").read_text()
    assert "bug-01-boundary — FIXED" in text
    assert "is_adult" in text


def test_hook_log_collects_stamps_in_order():
    log = HookLog()
    log.add(gatekeeper(GOOD_DIFF))
    log.add(referee("FIXED", True, 0))
    assert len(log.stamps) == 2
    assert log.stamps[0].startswith("[Gatekeeper")
    assert log.stamps[1].startswith("[Referee")
