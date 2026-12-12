# web-bug-03-add-to-cart-ui — frontend / UI bug (JavaScript)

Clicking **Add to cart** posts to `/api/cart/add` correctly — the
API works, the cart on the server updates — but the cart count on
the page stays at **0**: `addToCart` in `static/app.js` never calls
`updateCartCount` after the fetch.

- Failing test:
  `tests/test_e2e.py::test_add_to_cart_updates_count` (Playwright:
  click `[data-testid="add-to-cart-1"]`, expect `#cart-count` to
  become `1` and `#cart-total` to become `10.00`)
- Reproducer: Playwright E2E test only — **no API test can see
  this bug**, because the backend is correct.
- Expected: after the click, `#cart-count` shows `1` and
  `#cart-total` shows `10.00`.

## Honest limitation

If Playwright / Chromium is not installed in this environment,
the E2E test is skipped and the agent reports **COULD NOT
REPRODUCE** for this bug instead of claiming a fix — it will not
pretend the API tests verified a UI fix. Install the browser and
re-run:

```bash
pip install playwright
playwright install chromium
PYTHONPATH=src python -m agent run --bug web-bug-03-add-to-cart-ui --mock-model
```
