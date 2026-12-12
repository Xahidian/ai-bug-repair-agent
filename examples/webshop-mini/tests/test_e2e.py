"""Playwright E2E tests for WebShop Mini.

These drive a real browser against the real running app, so they
are the only tests that can see a frontend (JavaScript) bug —
web-bug-03 breaks ``test_add_to_cart_updates_count`` and no API
test can see it.

They are SKIPPED, not failed, when Playwright or a Chromium
browser is not installed in this environment:

    pip install playwright
    playwright install chromium

In that case the API tests in ``test_api.py`` are the reproducer
instead, and any report must say the fix was API-verified only —
never claim Playwright verification that did not run.
"""

import os
import sys
import threading
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright", reason="Playwright not installed")
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).parent.parent))

from app import app


def _chromium_executable() -> Path | None:
    """Find a Playwright Chromium binary, or None if none is installed."""
    candidates = []
    browsers_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if browsers_path:
        candidates.append(Path(browsers_path))
    candidates.append(Path.home() / ".cache" / "ms-playwright")
    for base in candidates:
        for exe in base.glob("chromium-*/chrome-linux/chrome"):
            return exe
        for exe in base.glob(
            "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium"
        ):
            return exe
    return None


def _browser_available() -> str | None:
    """None if a browser can launch, else the reason it cannot."""
    if _chromium_executable() is None:
        return (
            "no Playwright Chromium browser installed "
            "(run: pip install playwright && playwright install chromium)"
        )
    return None


@pytest.fixture(scope="module")
def server():
    """Run the Flask app on an ephemeral localhost port for the module."""
    from werkzeug.serving import make_server

    httpd = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_add_to_cart_updates_count(server):
    """Clicking Add to cart updates the cart count on the page.

    web-bug-03 breaks this: the click handler POSTs fine, but the
    cart count on the page never changes.
    """
    reason = _browser_available()
    if reason:
        pytest.skip(reason)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(server)
        expect(page.locator("#cart-count")).to_have_text("0")
        page.click('[data-testid="add-to-cart-1"]')
        expect(page.locator("#cart-count")).to_have_text("1")
        expect(page.locator("#cart-total")).to_have_text("10.00")
        browser.close()


def test_checkout_invalid_email_shows_error(server):
    """An invalid email shows an error and places no order."""
    reason = _browser_available()
    if reason:
        pytest.skip(reason)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(server)
        page.fill("#email", "not-an-email")
        page.fill("#address", "1 Main St")
        page.click('[data-testid="checkout-submit"]')
        expect(page.locator("#checkout-result")).to_have_text(
            "Enter a valid email address and a delivery address."
        )
        browser.close()
