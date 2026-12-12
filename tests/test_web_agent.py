"""Tests for the v0.2-web extension: web reproducer, web localisation,
Gatekeeper on frontend test files, and mock end-to-end fixes.

No real LLM calls anywhere in this file. The pipeline tests use
MockModel (canned patches for the seeded web bugs). The Playwright
E2E path is tested for graceful degradation when no browser is
installed — it must report "unavailable" and never crash, and must
never claim a UI fix was E2E-verified.
"""

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from agent.fix import extract_diff, validate_patch
from agent.hooks import gatekeeper
from agent.models import MockModel
from agent.web import (
    build_web_suspects,
    extract_test_function_source,
    js_functions,
    playwright_available,
    reproduce_web,
    route_handlers,
    slice_js_function,
)

WEBSHOP = ROOT / "examples" / "webshop-mini"


def seed_web_bug(work: Path, bug_id: str) -> dict:
    """Copy webshop-mini to ``work`` and seed ``bug_id`` into it."""
    from agent.cli import load_bug, seed_bug

    shutil.copytree(WEBSHOP, work)
    bug = load_bug(bug_id, ROOT / "examples")
    seed_bug(work, bug)
    return bug


# --- Playwright availability -------------------------------------------


def test_playwright_availability_is_honest():
    available, reason = playwright_available()
    # This VM has the playwright package but no Chromium binary.
    # Either outcome is fine — what matters is the pair is consistent.
    assert isinstance(available, bool)
    if available:
        assert reason == ""
    else:
        assert "Chromium" in reason or "Playwright" in reason


def test_e2e_reproducer_fails_gracefully_without_browser(tmp_path):
    """No browser -> clear message, no crash, no fake pass."""
    work = tmp_path / "webshop"
    bug = seed_web_bug(work, "web-bug-03-add-to-cart-ui")
    web_rep = reproduce_web(
        bug["test"], work, kind="e2e", e2e_test=bug.get("e2e_test", "")
    )
    available, _ = playwright_available()
    if not available:
        assert web_rep.e2e_available is False
        assert web_rep.result.passed is False
        assert "Playwright" in web_rep.result.assertion
        assert "unavailable" in web_rep.reproducer
    else:
        # A machine WITH a browser reproduces the real UI failure.
        assert web_rep.result.passed is False


# --- web reproducer (API) -----------------------------------------------


def test_web_reproducer_api_reproduces_cart_bug(tmp_path):
    work = tmp_path / "webshop"
    bug = seed_web_bug(work, "web-bug-01-cart-total")
    web_rep = reproduce_web(bug["test"], work, kind="api")
    assert web_rep.reproducer == "pytest-api"
    assert web_rep.result.passed is False
    assert "test_cart_total_two_items" in " ".join(web_rep.result.failed_tests)


def test_web_reproducer_api_passes_on_clean_app(tmp_path):
    work = tmp_path / "webshop"
    shutil.copytree(WEBSHOP, work)
    web_rep = reproduce_web(
        "tests/test_api.py::test_cart_total_two_items", work, kind="api"
    )
    assert web_rep.result.passed is True


# --- web localisation ----------------------------------------------------


def test_route_handlers_map_endpoints():
    source = (WEBSHOP / "app.py").read_text()
    routes = route_handlers(source)
    assert routes["/api/cart"] == "get_cart"
    assert routes["/api/cart/add"] == "add_to_cart"
    assert routes["/api/checkout"] == "checkout_order"
    assert routes["/api/products"] == "list_products"


def test_extract_test_function_source_is_just_one_test():
    source = (WEBSHOP / "tests" / "test_api.py").read_text()
    sliced = extract_test_function_source(
        source, "tests/test_api.py::test_checkout_invalid_email_rejected"
    )
    assert "def test_checkout_invalid_email_rejected" in sliced
    assert "/api/checkout" in sliced
    assert "/api/cart" not in sliced
    assert "def test_checkout_ok" not in sliced


def test_web_localisation_cart_bug_top1(tmp_path):
    work = tmp_path / "webshop"
    bug = seed_web_bug(work, "web-bug-01-cart-total")
    web_rep = reproduce_web(bug["test"], work, kind="api")
    test_source = (work / "tests" / "test_api.py").read_text()
    suspects = build_web_suspects(work, bug["test"], test_source, web_rep.result)
    assert suspects, "expected suspects for the cart bug"
    assert suspects[0].function.name == "calculate_cart_total"
    assert "calculate_cart_total" in suspects[0].code_slice
    assert any("endpoint" in r or "handler" in r for s in suspects for r in s.reasons)


def test_web_localisation_checkout_bug_top1(tmp_path):
    work = tmp_path / "webshop"
    bug = seed_web_bug(work, "web-bug-02-checkout-validation")
    web_rep = reproduce_web(bug["test"], work, kind="api")
    test_source = (work / "tests" / "test_api.py").read_text()
    suspects = build_web_suspects(work, bug["test"], test_source, web_rep.result)
    assert suspects, "expected suspects for the checkout bug"
    assert suspects[0].function.name == "checkout_order"
    # The fix location IS checkout_order (the skipped call site).
    # validate_checkout is unreachable in the SEEDED code — the bug
    # removed the call — so it is correctly absent from the call
    # graph; but the commented-out call is visible in the slice the
    # model gets, which is what matters for the fix.
    assert "validate_checkout" in suspects[0].code_slice


def test_js_slicing_finds_add_to_cart():
    source = (WEBSHOP / "static" / "app.js").read_text()
    names = [f["name"] for f in js_functions(source)]
    assert "addToCart" in names
    assert "updateCartCount" in names
    assert "submitCheckout" in names
    sliced = slice_js_function(source, "addToCart")
    assert "async function addToCart" in sliced
    assert "updateCartCount(data.total_items)" in sliced
    assert "submitCheckout" not in sliced


def test_web_localisation_ui_bug_finds_js_function(tmp_path):
    """The E2E test's clicked element maps to the JS handler.

    Needs no browser: localisation works from the test source and
    the JS file alone.
    """
    work = tmp_path / "webshop"
    bug = seed_web_bug(work, "web-bug-03-add-to-cart-ui")
    test_source = (work / "tests" / "test_e2e.py").read_text()
    from agent.reproduce import TestResult

    fake_rep = TestResult(
        exit_code=1,
        stdout="",
        stderr="",
        duration_s=0.0,
        passed=False,
        assertion="expect(locator('#cart-count')).to_have_text('1') failed",
    )
    suspects = build_web_suspects(work, bug["test"], test_source, fake_rep)
    assert suspects, "expected JS suspects for the UI bug"
    js_names = [s.function.name for s in suspects if s.function.path.endswith(".js")]
    assert "addToCart" in js_names, f"addToCart missing from top suspects: {js_names}"
    assert "updateCartCount" in js_names


# --- Gatekeeper / patch validation on frontend files ----------------------


def test_gatekeeper_blocks_frontend_test_file_edit():
    diff = "--- a/tests/test_e2e.py\n+++ b/tests/test_e2e.py\n" "@@ -1 +1 @@\n-x\n+y\n"
    result = gatekeeper(diff, ["static/app.js"])
    assert result.allowed is False
    assert "test" in result.message


def test_validate_patch_accepts_js_fix(tmp_path):
    """A JS-only patch validates (brace check, not a Python ast parse)."""
    work = tmp_path / "webshop"
    seed_web_bug(work, "web-bug-03-add-to-cart-ui")
    patch = MockModel().complete("Bug: web-bug-03-add-to-cart-ui")
    result = validate_patch(extract_diff(patch), work, ["static/app.js"])
    assert result.valid is True, result.rejection_reason
    assert result.files_changed == ["static/app.js"]


def test_validate_patch_rejects_unbalanced_js(tmp_path):
    work = tmp_path / "webshop"
    shutil.copytree(WEBSHOP, work)
    diff = (
        "--- a/static/app.js\n+++ b/static/app.js\n"
        "@@ -16,5 +16,5 @@\n"
        "   if (!response.ok) return;\n"
        "   const data = await response.json();\n"
        "-  updateCartCount(data.total_items);\n"
        "+  updateCartCount(data.total_items);\n"
        "+  if (true) {\n"
        "   updateCartTotal(data.total);\n"
    )
    result = validate_patch(diff, work, ["static/app.js"])
    assert result.valid is False
    assert "brace" in result.rejection_reason


# --- end-to-end (mock model) ----------------------------------------------


@pytest.mark.parametrize(
    "bug_id", ["web-bug-01-cart-total", "web-bug-02-checkout-validation"]
)
def test_pipeline_with_mock_model_fixes_web_bug(bug_id, monkeypatch):
    from agent.cli import run_pipeline

    monkeypatch.chdir(ROOT)
    report = run_pipeline(bug_id, mock=True, repo_root=ROOT)
    assert report.verdict == "FIXED", f"{bug_id} was not fixed by the mock pipeline"
    assert report.reproduced is True
    assert report.failing_test_passed is True
    assert report.regression_failed == 0
    assert report.reproducer == "pytest-api"
    assert report.verification == "pytest-api"


def test_pipeline_ui_bug_without_browser_is_not_faked(monkeypatch):
    """No browser here: the UI bug must be COULD NOT REPRODUCE,
    never a fake FIXED from the API tests."""
    from agent.cli import run_pipeline

    available, _ = playwright_available()
    if available:
        pytest.skip("browser is installed here — E2E path is exercised for real")
    monkeypatch.chdir(ROOT)
    report = run_pipeline("web-bug-03-add-to-cart-ui", mock=True, repo_root=ROOT)
    assert report.verdict == "COULD NOT REPRODUCE"
    assert "unavailable" in report.reproducer
    assert report.failing_test_passed is False
