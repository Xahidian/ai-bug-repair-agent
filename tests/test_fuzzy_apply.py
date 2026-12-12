"""Tolerant patch application: real-model diffs with wrong line
numbers / indentation drift must apply; ambiguous hunks must not."""

from agent.fix import apply_diff_to_text, extract_diff

ORIGINAL = (
    "def is_adult(age: int) -> bool:\n"
    '    """True for adults: age 18 and over."""\n'
    "    return age > 18\n"
    "\n"
    "def other():\n"
    "    return 1\n"
)


def test_exact_still_works():
    diff = (
        "--- a/src/shop.py\n+++ b/src/shop.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def is_adult(age: int) -> bool:\n"
        '-    """True for adults: age 18 and over."""\n'
        "-    return age > 18\n"
        "+    return age >= 18\n"
    )
    # Exact path: docstring line is removed by this diff, as written.
    result = apply_diff_to_text(ORIGINAL, diff)
    assert result is not None and "return age >= 18" in result


def test_wrong_line_numbers_apply():
    diff = (
        "--- a/src/shop.py\n+++ b/src/shop.py\n"
        "@@ -40,3 +40,3 @@\n"
        " def is_adult(age: int) -> bool:\n"
        "-    return age > 18\n"
        "+    return age >= 18\n"
    )
    # Context in diff is not consecutive in file (docstring between),
    # so this exercises removed-line-only location.
    result = apply_diff_to_text(ORIGINAL, diff)
    assert result == ORIGINAL.replace("age > 18", "age >= 18")


def test_indentation_drift_reindented():
    diff = (
        "--- a/src/shop.py\n+++ b/src/shop.py\n"
        "@@ -1,3 +1,3 @@\n"
        "def is_adult(age: int) -> bool:\n"
        "-return age > 18\n"
        "+return age >= 18\n"
    )
    result = apply_diff_to_text(ORIGINAL, diff)
    assert result == ORIGINAL.replace("age > 18", "age >= 18")


def test_ambiguous_removed_line_rejected():
    original = "x = 1\ny = 2\nx = 1\n"
    diff = "--- a/f.py\n+++ b/f.py\n@@ -9,1 +9,1 @@\n-x = 1\n+x = 3\n"
    assert apply_diff_to_text(original, diff) is None


def test_context_disambiguates():
    original = "a = 0\nx = 1\nb = 0\nx = 1\n"
    diff = "--- a/f.py\n+++ b/f.py\n@@ -9,2 +9,2 @@\n b = 0\n-x = 1\n+x = 3\n"
    assert apply_diff_to_text(original, diff) == "a = 0\nx = 1\nb = 0\nx = 3\n"


def test_missing_removed_line_rejected():
    diff = "--- a/f.py\n+++ b/f.py\n@@ -1,1 +1,1 @@\n-ZZZ\n+B\n"
    assert apply_diff_to_text(ORIGINAL, diff) is None


def test_extract_diff_fallbacks():
    raw = "--- a/f.py\n+++ b/f.py\n@@ -1,1 +1,1 @@\n-a\n+b\n"
    assert extract_diff(raw) == raw.strip()
    assert extract_diff("```\n" + raw + "```") == raw.strip()
    assert extract_diff("") == ""
    assert extract_diff("no diff here") == ""
