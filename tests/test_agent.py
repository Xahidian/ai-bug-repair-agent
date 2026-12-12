"""Unit tests for the AI Bug-Repair Agent v0.1.

No real LLM calls anywhere in this file. The pipeline test uses
MockModel (canned patches for the 3 seeded examples). Every test
passes with no GPU, no Ollama, and no API key.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from agent.fix import (
    apply_diff_to_text,
    build_prompt,
    extract_diff,
    validate_patch,
)
from agent.localise import (
    ast_diff,
    build_index,
    rank_suspects,
    slice_function,
)
from agent.models import MockModel
from agent.reproduce import reproduce, run_tests
from agent.verify import verify_fix

TARGET = ROOT / "examples" / "target"


# --- reproduce -------------------------------------------------------

def test_reproduce_passing_test():
    result = reproduce("tests/test_shop.py::test_is_adult_21", TARGET)
    assert result.passed is True
    assert result.failed_tests == []


def test_reproduce_failing_test(tmp_path):
    # Seed the boundary bug into a copy, then reproduce it.
    import shutil

    work = tmp_path / "target"
    shutil.copytree(TARGET, work)
    shop = work / "src" / "shop.py"
    shop.write_text(shop.read_text().replace("return age >= 18", "return age > 18"))
    result = reproduce("tests/test_shop.py::test_is_adult_18", work)
    assert result.passed is False
    assert result.exit_code != 0
    assert "test_is_adult_18" in " ".join(result.failed_tests) or result.failed_tests


def test_run_tests_timeout_is_recorded(tmp_path):
    result = run_tests([sys.executable, "-c", "import time; time.sleep(5)"], cwd=tmp_path, timeout=1)
    assert result.exit_code == 124


# --- localise (AST) --------------------------------------------------

def test_build_index_finds_functions():
    index = build_index(TARGET)
    assert "is_adult" in index.functions
    assert "apply_discount" in index.functions
    assert "checkout" in index.functions
    assert index.files_skipped == []


def test_slice_function_returns_only_that_function():
    index = build_index(TARGET)
    func = index.functions["is_adult"][0]
    source = (TARGET / "src" / "shop.py").read_text()
    sliced = slice_function(source, func)
    assert "def is_adult" in sliced
    assert "def apply_discount" not in sliced
    assert "age >= 18" in sliced


def test_rank_suspects_puts_true_function_first(tmp_path):
    import shutil

    work = tmp_path / "target"
    shutil.copytree(TARGET, work)
    shop = work / "src" / "shop.py"
    shop.write_text(shop.read_text().replace("return age >= 18", "return age > 18"))
    result = reproduce("tests/test_shop.py::test_is_adult_18", work)
    from agent.reproduce import extract_stack_frames

    index = build_index(work)
    frames = extract_stack_frames(result.stdout + result.stderr)
    suspects = rank_suspects(index, frames, test_name="test_is_adult_18", error_text="is_adult", repo_root=work)
    assert suspects, "expected at least one suspect"
    assert suspects[0].function.name == "is_adult"
    assert suspects[0].code_slice.strip().startswith("def is_adult")


def test_unparsable_file_is_skipped(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("def broken(:\n")
    from agent.localise import parse_file

    assert parse_file(bad, tmp_path) == []


# --- fix / diff ------------------------------------------------------

def test_extract_diff():
    output = "Here is the fix:\n```diff\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-x\n+y\n```\nDone."
    assert extract_diff(output).startswith("--- a/x.py")


def test_build_prompt_contains_test_error_and_code():
    index = build_index(TARGET)
    func = index.functions["is_adult"][0]
    from agent.localise import Suspect

    prompt = build_prompt(
        "bug-01-boundary", "boundary bug", "tests/test_shop.py::test_is_adult_18",
        "assert False", [Suspect(function=func, score=3, reasons=["in stack trace"], code_slice="def is_adult(age): ...")],
    )
    assert "bug-01-boundary" in prompt
    assert "test_is_adult_18" in prompt
    assert "assert False" in prompt
    assert "is_adult" in prompt


def test_validate_patch_rejects_test_file_edits(tmp_path):
    diff = "```diff\n--- a/tests/test_shop.py\n+++ b/tests/test_shop.py\n@@ -1 +1 @@\n-x\n+y\n```"
    # validate_patch takes a raw diff, not the fence.
    raw = extract_diff(diff)
    result = validate_patch(raw, TARGET, ["src/shop.py"])
    assert result.valid is False
    assert "test" in result.rejection_reason


def test_validate_patch_rejects_oversized_patch(tmp_path):
    diff = "--- a/src/shop.py\n+++ b/src/shop.py\n" + "".join(f"+line {i}\n" for i in range(60))
    result = validate_patch(diff, TARGET, ["src/shop.py"])
    assert result.valid is False


def test_apply_diff_to_text():
    original = "a\nb\nc\n"
    diff = "--- a/f.py\n+++ b/f.py\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n"
    assert apply_diff_to_text(original, diff) == "a\nB\nc\n"
    assert apply_diff_to_text(original, "--- a/f.py\n+++ b/f.py\n@@ -1,3 +1,3 @@\n a\n-ZZZ\n+B\n c\n") is None


def test_ast_diff_detects_operator_change():
    before = "def f(x):\n    return x + 1\n"
    after = "def f(x):\n    return x * 1\n"
    info = ast_diff(before, after)
    assert info.parses is True
    assert "f" in info.functions_changed
    assert ast_diff(before, "def f(x):\n    return x + ").parses is False


# --- verify ----------------------------------------------------------

def test_verify_good_patch_fixes_bug(tmp_path):
    import shutil

    work = tmp_path / "target"
    shutil.copytree(TARGET, work)
    shop = work / "src" / "shop.py"
    shop.write_text(shop.read_text().replace("return age >= 18", "return age > 18"))
    patch = MockModel().complete("Bug: bug-01-boundary")
    from agent.fix import extract_diff

    ver = verify_fix(extract_diff(patch), work, "tests/test_shop.py::test_is_adult_18", ["tests/test_shop.py"])
    assert ver.failing_test_passed is True
    assert ver.verified is True
    assert ver.regression_failed == 0


def test_verify_bad_patch_is_not_fixed(tmp_path):
    import shutil

    work = tmp_path / "target"
    shutil.copytree(TARGET, work)
    shop = work / "src" / "shop.py"
    shop.write_text(shop.read_text().replace("return age >= 18", "return age > 18"))
    bad = "--- a/src/shop.py\n+++ b/src/shop.py\n@@ -10,3 +10,3 @@\n def is_adult(age: int) -> bool:\n     \"\"\"True for adults: age 18 and over.\"\"\"\n-    return age > 18\n+    return age > 99\n"
    ver = verify_fix(bad, work, "tests/test_shop.py::test_is_adult_18", ["tests/test_shop.py"])
    assert ver.verified is False
    assert ver.failing_test_passed is False


# --- end-to-end (mock model) -----------------------------------------

@pytest.mark.parametrize("bug_id", ["bug-01-boundary", "bug-02-logic", "bug-03-validation"])
def test_pipeline_with_mock_model_fixes_bug(bug_id, monkeypatch):
    from agent.cli import run_pipeline

    monkeypatch.chdir(ROOT)
    report = run_pipeline(bug_id, mock=True, repo_root=ROOT)
    assert report.verdict == "FIXED", f"{bug_id} was not fixed by the mock pipeline"
    assert report.reproduced is True
    assert report.failing_test_passed is True
    assert report.regression_failed == 0


def test_pipeline_dry_run_changes_nothing():
    from agent.cli import run_pipeline

    report = run_pipeline("bug-01-boundary", mock=True, dry_run=True, repo_root=ROOT)
    assert report.verdict == "DRY RUN"
